from fastapi import APIRouter, Depends, HTTPException, status

from ..database import get_connection
from ..models import OrganizationResponse, OrganizationUpdateRequest
from ..security import get_current_user, require_admin

router = APIRouter(prefix="/organizations", tags=["Organizations"])


@router.get("/current", response_model=OrganizationResponse)
async def get_current_organization(current_user: dict = Depends(get_current_user)):
    org_id = current_user["organization_id"]
    conn = get_connection()
    try:
        org = conn.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
        if not org:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found.")

        total_files = conn.execute(
            "SELECT COUNT(*) FROM files WHERE organization_id = ?", (org_id,)
        ).fetchone()[0]
        total_folders = conn.execute(
            "SELECT COUNT(*) FROM folders WHERE organization_id = ?", (org_id,)
        ).fetchone()[0]
        total_members = conn.execute(
            "SELECT COUNT(*) FROM users WHERE organization_id = ?", (org_id,)
        ).fetchone()[0]
        storage_used = conn.execute(
            "SELECT COALESCE(SUM(size_bytes), 0) FROM files WHERE organization_id = ?", (org_id,)
        ).fetchone()[0]
    finally:
        conn.close()

    return OrganizationResponse(
        id=org["id"],
        name=org["name"],
        slug=org["slug"],
        storage_limit_bytes=int(org["storage_limit_bytes"]),
        storage_used_bytes=int(storage_used),
        total_files=int(total_files),
        total_folders=int(total_folders),
        total_members=int(total_members),
        created_at=org["created_at"],
    )


@router.patch("/current", response_model=OrganizationResponse)
async def update_current_organization(
    payload: OrganizationUpdateRequest,
    current_user: dict = Depends(require_admin),
):
    org_id = current_user["organization_id"]
    conn = get_connection()
    try:
        cur = conn.execute(
            "UPDATE organizations SET name = ? WHERE id = ?",
            (payload.name.strip(), org_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found.")
    finally:
        conn.close()

    return await get_current_organization(current_user)
