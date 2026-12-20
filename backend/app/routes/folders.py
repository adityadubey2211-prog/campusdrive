import uuid
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from ..database import get_connection
from ..models import FolderCreateRequest, FolderRenameRequest, FolderResponse
from ..security import get_current_user

router = APIRouter(prefix="/folders", tags=["Folders"])


@router.get("", response_model=List[FolderResponse])
async def list_folders(
    parent_id: Optional[str] = Query(default=None),
    all_folders: bool = Query(default=False, alias="all"),
    current_user: dict = Depends(get_current_user),
):
    org_id = current_user["organization_id"]
    conn = get_connection()
    try:
        if all_folders:
            folders = conn.execute(
                "SELECT * FROM folders WHERE organization_id = ? ORDER BY name ASC",
                (org_id,),
            ).fetchall()
        elif parent_id:
            folders = conn.execute(
                "SELECT * FROM folders WHERE organization_id = ? AND parent_id = ? ORDER BY name ASC",
                (org_id, parent_id),
            ).fetchall()
        else:
            folders = conn.execute(
                "SELECT * FROM folders WHERE organization_id = ? AND parent_id IS NULL ORDER BY name ASC",
                (org_id,),
            ).fetchall()

        counts = conn.execute(
            """
            SELECT folder_id, COUNT(*) AS cnt
            FROM files
            WHERE organization_id = ? AND folder_id IS NOT NULL
            GROUP BY folder_id
            """,
            (org_id,),
        ).fetchall()
        count_map = {row["folder_id"]: row["cnt"] for row in counts}
    finally:
        conn.close()

    return [
        FolderResponse(
            id=f["id"],
            name=f["name"],
            organization_id=f["organization_id"],
            parent_id=f["parent_id"],
            created_by=f["created_by"],
            created_by_name=f["created_by_name"],
            created_at=f["created_at"],
            file_count=int(count_map.get(f["id"], 0)),
        )
        for f in folders
    ]


@router.post("", response_model=FolderResponse, status_code=status.HTTP_201_CREATED)
async def create_folder(
    payload: FolderCreateRequest,
    current_user: dict = Depends(get_current_user),
):
    org_id = current_user["organization_id"]
    folder_id = uuid.uuid4().hex
    now = datetime.now(timezone.utc).isoformat()
    name = payload.name.strip()

    conn = get_connection()
    try:
        if payload.parent_id:
            parent = conn.execute(
                "SELECT id FROM folders WHERE id = ? AND organization_id = ?",
                (payload.parent_id, org_id),
            ).fetchone()
            if not parent:
                raise HTTPException(status_code=404, detail="Parent folder not found.")

        conn.execute(
            """
            INSERT INTO folders (id, name, organization_id, parent_id, created_by, created_by_name, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                folder_id,
                name,
                org_id,
                payload.parent_id,
                current_user["id"],
                current_user["full_name"],
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return FolderResponse(
        id=folder_id,
        name=name,
        organization_id=org_id,
        parent_id=payload.parent_id,
        created_by=current_user["id"],
        created_by_name=current_user["full_name"],
        created_at=now,
        file_count=0,
    )


@router.patch("/{folder_id}", response_model=FolderResponse)
async def rename_folder(
    folder_id: str,
    payload: FolderRenameRequest,
    current_user: dict = Depends(get_current_user),
):
    org_id = current_user["organization_id"]
    new_name = payload.name.strip()

    conn = get_connection()
    try:
        folder = conn.execute(
            "SELECT * FROM folders WHERE id = ? AND organization_id = ?",
            (folder_id, org_id),
        ).fetchone()
        if not folder:
            raise HTTPException(status_code=404, detail="Folder not found.")

        conn.execute(
            "UPDATE folders SET name = ? WHERE id = ? AND organization_id = ?",
            (new_name, folder_id, org_id),
        )
        conn.commit()
        file_count = conn.execute(
            "SELECT COUNT(*) FROM files WHERE organization_id = ? AND folder_id = ?",
            (org_id, folder_id),
        ).fetchone()[0]
    finally:
        conn.close()

    return FolderResponse(
        id=folder["id"],
        name=new_name,
        organization_id=folder["organization_id"],
        parent_id=folder["parent_id"],
        created_by=folder["created_by"],
        created_by_name=folder["created_by_name"],
        created_at=folder["created_at"],
        file_count=int(file_count),
    )


@router.delete("/{folder_id}", status_code=status.HTTP_200_OK)
async def delete_folder(
    folder_id: str,
    current_user: dict = Depends(get_current_user),
):
    org_id = current_user["organization_id"]
    conn = get_connection()
    try:
        folder = conn.execute(
            "SELECT * FROM folders WHERE id = ? AND organization_id = ?",
            (folder_id, org_id),
        ).fetchone()
        if not folder:
            raise HTTPException(status_code=404, detail="Folder not found.")

        conn.execute(
            "UPDATE files SET folder_id = NULL WHERE organization_id = ? AND folder_id = ?",
            (org_id, folder_id),
        )
        conn.execute(
            "UPDATE folders SET parent_id = ? WHERE organization_id = ? AND parent_id = ?",
            (folder["parent_id"], org_id, folder_id),
        )
        conn.execute(
            "DELETE FROM folders WHERE id = ? AND organization_id = ?",
            (folder_id, org_id),
        )
        conn.commit()
    finally:
        conn.close()

    return {"message": "Folder deleted successfully.", "id": folder_id}
