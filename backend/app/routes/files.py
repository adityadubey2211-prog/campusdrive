import uuid
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status

from ..config import settings
from ..database import get_connection
from ..models import FileResponse, FileUpdateRequest
from ..security import get_current_user
from ..storage import delete_stored_file, get_download_url, read_local_file_bytes, upload_file_bytes

router = APIRouter(prefix="/files", tags=["Files"])

ALLOWED_EXTENSIONS = {
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".txt", ".csv", ".md", ".json",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg",
    ".zip", ".tar", ".gz",
}


def _classify_file(content_type: str, filename: str) -> str:
    ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
    if content_type.startswith("image/") or ext in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}:
        return "image"
    if content_type == "application/pdf" or ext == ".pdf":
        return "pdf"
    if ext in {".doc", ".docx", ".txt", ".md"}:
        return "document"
    if ext in {".xls", ".xlsx", ".csv"}:
        return "spreadsheet"
    if ext in {".ppt", ".pptx"}:
        return "presentation"
    if ext in {".zip", ".tar", ".gz"}:
        return "archive"
    return "other"


def _serialize_file(row, folder_names: dict[str, str]) -> FileResponse:
    folder_id = row["folder_id"]
    download_url = get_download_url(
        row["storage_key"],
        row["storage_provider"],
        row["name"],
    )
    return FileResponse(
        id=row["id"],
        name=row["name"],
        content_type=row["content_type"],
        file_category=row["file_category"],
        size_bytes=int(row["size_bytes"]),
        organization_id=row["organization_id"],
        folder_id=folder_id,
        folder_name=folder_names.get(folder_id) if folder_id else None,
        uploaded_by=row["uploaded_by"],
        uploaded_by_name=row["uploaded_by_name"],
        is_shared=bool(row["is_shared"]),
        created_at=row["created_at"],
        download_url=download_url,
    )


@router.get("", response_model=List[FileResponse])
async def list_files(
    search: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    folder_id: Optional[str] = Query(default=None),
    shared: Optional[bool] = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    current_user: dict = Depends(get_current_user),
):
    org_id = current_user["organization_id"]
    clauses = ["organization_id = ?"]
    params: list = [org_id]

    if search:
        clauses.append("LOWER(name) LIKE ?")
        params.append(f"%{search.strip().lower()}%")
    if category and category != "all":
        clauses.append("file_category = ?")
        params.append(category)
    if folder_id == "root":
        clauses.append("folder_id IS NULL")
    elif folder_id:
        clauses.append("folder_id = ?")
        params.append(folder_id)
    if shared is not None:
        clauses.append("is_shared = ?")
        params.append(1 if shared else 0)

    sql = f"SELECT * FROM files WHERE {' AND '.join(clauses)} ORDER BY created_at DESC LIMIT ?"
    params.append(limit)

    conn = get_connection()
    try:
        rows = conn.execute(sql, tuple(params)).fetchall()
        folder_rows = conn.execute(
            "SELECT id, name FROM folders WHERE organization_id = ?", (org_id,)
        ).fetchall()
        folder_names = {r["id"]: r["name"] for r in folder_rows}
    finally:
        conn.close()

    return [_serialize_file(row, folder_names) for row in rows]


@router.post("/upload", response_model=FileResponse, status_code=status.HTTP_201_CREATED)
async def upload_file(
    file: UploadFile = File(...),
    folder_id: Optional[str] = Form(default=None),
    is_shared: bool = Form(default=False),
    current_user: dict = Depends(get_current_user),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename is required.")

    ext = ("." + file.filename.rsplit(".", 1)[-1].lower()) if "." in file.filename else ""
    if ext and ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File type '{ext}' is not supported.",
        )

    content = await file.read()
    size_bytes = len(content)
    if size_bytes == 0:
        raise HTTPException(status_code=400, detail="Cannot upload an empty file.")
    if size_bytes > settings.max_file_size_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds maximum size of {settings.MAX_FILE_SIZE_MB} MB.",
        )

    org_id = current_user["organization_id"]
    folder_names: dict[str, str] = {}
    clean_folder_id = folder_id if folder_id else None

    conn = get_connection()
    try:
        if clean_folder_id:
            folder = conn.execute(
                "SELECT id, name FROM folders WHERE id = ? AND organization_id = ?",
                (clean_folder_id, org_id),
            ).fetchone()
            if not folder:
                raise HTTPException(status_code=404, detail="Target folder not found.")
            folder_names[clean_folder_id] = folder["name"]

        content_type = file.content_type or "application/octet-stream"
        storage_key, storage_provider = upload_file_bytes(
            content=content,
            filename=file.filename,
            content_type=content_type,
            organization_id=org_id,
        )

        file_id = uuid.uuid4().hex
        file_category = _classify_file(content_type, file.filename)
        now = datetime.now(timezone.utc).isoformat()

        conn.execute(
            """
            INSERT INTO files (
                id, name, content_type, file_category, size_bytes,
                storage_key, storage_provider, organization_id, folder_id,
                uploaded_by, uploaded_by_name, is_shared, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                file_id,
                file.filename,
                content_type,
                file_category,
                size_bytes,
                storage_key,
                storage_provider,
                org_id,
                clean_folder_id,
                current_user["id"],
                current_user["full_name"],
                1 if is_shared else 0,
                now,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
    finally:
        conn.close()

    return _serialize_file(row, folder_names)


@router.get("/{file_id}", response_model=FileResponse)
async def get_file(file_id: str, current_user: dict = Depends(get_current_user)):
    org_id = current_user["organization_id"]
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM files WHERE id = ? AND organization_id = ?",
            (file_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="File not found.")

        folder_names: dict[str, str] = {}
        if row["folder_id"]:
            folder = conn.execute(
                "SELECT id, name FROM folders WHERE id = ? AND organization_id = ?",
                (row["folder_id"], org_id),
            ).fetchone()
            if folder:
                folder_names[folder["id"]] = folder["name"]
    finally:
        conn.close()

    return _serialize_file(row, folder_names)


@router.get("/{file_id}/download")
async def download_file(file_id: str, current_user: dict = Depends(get_current_user)):
    org_id = current_user["organization_id"]
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM files WHERE id = ? AND organization_id = ?",
            (file_id, org_id),
        ).fetchone()
    finally:
        conn.close()

    if not row:
        raise HTTPException(status_code=404, detail="File not found.")

    provider = row["storage_provider"]
    if provider == "local":
        data = read_local_file_bytes(row["storage_key"])
        return Response(
            content=data,
            media_type=row["content_type"],
            headers={"Content-Disposition": f'attachment; filename="{row["name"]}"'},
        )

    url = get_download_url(row["storage_key"], provider, row["name"])
    if not url:
        raise HTTPException(status_code=500, detail="Could not generate download URL.")
    return {"download_url": url}


@router.patch("/{file_id}", response_model=FileResponse)
async def update_file(
    file_id: str,
    payload: FileUpdateRequest,
    current_user: dict = Depends(get_current_user),
):
    org_id = current_user["organization_id"]
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM files WHERE id = ? AND organization_id = ?",
            (file_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="File not found.")

        updates = []
        params: list = []
        if payload.name is not None:
            updates.append("name = ?")
            params.append(payload.name.strip())
        if payload.is_shared is not None:
            updates.append("is_shared = ?")
            params.append(1 if payload.is_shared else 0)
        if payload.folder_id is not None:
            if payload.folder_id == "":
                updates.append("folder_id = NULL")
            else:
                folder = conn.execute(
                    "SELECT id FROM folders WHERE id = ? AND organization_id = ?",
                    (payload.folder_id, org_id),
                ).fetchone()
                if not folder:
                    raise HTTPException(status_code=404, detail="Target folder not found.")
                updates.append("folder_id = ?")
                params.append(payload.folder_id)

        if updates:
            params.extend([file_id, org_id])
            conn.execute(
                f"UPDATE files SET {', '.join(updates)} WHERE id = ? AND organization_id = ?",
                tuple(params),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM files WHERE id = ? AND organization_id = ?",
                (file_id, org_id),
            ).fetchone()

        folder_names: dict[str, str] = {}
        if row["folder_id"]:
            folder = conn.execute(
                "SELECT id, name FROM folders WHERE id = ? AND organization_id = ?",
                (row["folder_id"], org_id),
            ).fetchone()
            if folder:
                folder_names[folder["id"]] = folder["name"]
    finally:
        conn.close()

    return _serialize_file(row, folder_names)


@router.delete("/{file_id}", status_code=status.HTTP_200_OK)
async def delete_file(file_id: str, current_user: dict = Depends(get_current_user)):
    org_id = current_user["organization_id"]
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM files WHERE id = ? AND organization_id = ?",
            (file_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="File not found.")

        if current_user["role"] != "admin" and row["uploaded_by"] != current_user["id"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can only delete files that you uploaded.",
            )

        delete_stored_file(row["storage_key"], row["storage_provider"])
        conn.execute(
            "DELETE FROM files WHERE id = ? AND organization_id = ?",
            (file_id, org_id),
        )
        conn.commit()
    finally:
        conn.close()

    return {"message": "File deleted successfully.", "id": file_id}
