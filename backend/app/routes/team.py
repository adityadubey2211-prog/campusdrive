from typing import List

from fastapi import APIRouter, Depends, HTTPException, status

from ..database import get_connection
from ..models import TeamMemberUpdateRequest, UserResponse
from ..security import get_current_user, require_admin

router = APIRouter(prefix="/team", tags=["Team"])


@router.get("/members", response_model=List[UserResponse])
async def list_team_members(current_user: dict = Depends(get_current_user)):
    org_id = current_user["organization_id"]
    conn = get_connection()
    try:
        users = conn.execute(
            "SELECT id, email, full_name, role, organization_id, created_at FROM users WHERE organization_id = ? ORDER BY created_at ASC",
            (org_id,),
        ).fetchall()
    finally:
        conn.close()

    return [
        UserResponse(
            id=u["id"],
            email=u["email"],
            full_name=u["full_name"],
            role=u["role"],
            organization_id=u["organization_id"],
            created_at=u["created_at"],
        )
        for u in users
    ]


@router.patch("/members/{member_id}", response_model=UserResponse)
async def update_member_role(
    member_id: str,
    payload: TeamMemberUpdateRequest,
    current_user: dict = Depends(require_admin),
):
    org_id = current_user["organization_id"]
    conn = get_connection()
    try:
        member = conn.execute(
            "SELECT id, email, full_name, role, organization_id, created_at FROM users WHERE id = ? AND organization_id = ?",
            (member_id, org_id),
        ).fetchone()
        if not member:
            raise HTTPException(status_code=404, detail="Team member not found.")

        if member["id"] == current_user["id"] and payload.role != "admin":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="You cannot remove your own admin privileges.",
            )

        conn.execute(
            "UPDATE users SET role = ? WHERE id = ? AND organization_id = ?",
            (payload.role, member_id, org_id),
        )
        conn.commit()
    finally:
        conn.close()

    return UserResponse(
        id=member["id"],
        email=member["email"],
        full_name=member["full_name"],
        role=payload.role,
        organization_id=member["organization_id"],
        created_at=member["created_at"],
    )
