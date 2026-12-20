import re
import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status

from ..config import settings
from ..database import get_connection
from ..models import AuthResponse, LoginRequest, RegisterRequest, UserResponse
from ..security import create_access_token, get_current_user, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or f"org-{uuid.uuid4().hex[:6]}"


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def register(payload: RegisterRequest):
    email = payload.email.lower().strip()
    now = datetime.now(timezone.utc).isoformat()

    conn = get_connection()
    try:
        existing_user = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if existing_user:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists.",
            )

        base_slug = _slugify(payload.organization_name)
        slug = base_slug
        if conn.execute("SELECT id FROM organizations WHERE slug = ?", (slug,)).fetchone():
            slug = f"{base_slug}-{uuid.uuid4().hex[:5]}"

        org_id = uuid.uuid4().hex
        user_id = uuid.uuid4().hex
        full_name = payload.full_name.strip()
        org_name = payload.organization_name.strip()
        pw_hash = hash_password(payload.password)

        conn.execute(
            """
            INSERT INTO organizations (id, name, slug, storage_limit_bytes, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (org_id, org_name, slug, settings.DEFAULT_ORG_STORAGE_LIMIT_BYTES, now),
        )
        conn.execute(
            """
            INSERT INTO users (id, full_name, email, password_hash, role, organization_id, created_at)
            VALUES (?, ?, ?, ?, 'admin', ?, ?)
            """,
            (user_id, full_name, email, pw_hash, org_id, now),
        )
        conn.commit()
    finally:
        conn.close()

    token = create_access_token({"sub": user_id, "org_id": org_id, "role": "admin"})
    return AuthResponse(
        access_token=token,
        user=UserResponse(
            id=user_id,
            email=email,
            full_name=full_name,
            role="admin",
            organization_id=org_id,
            created_at=now,
        ),
    )


@router.post("/login", response_model=AuthResponse)
async def login(payload: LoginRequest):
    email = payload.email.lower().strip()
    conn = get_connection()
    try:
        user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    finally:
        conn.close()

    if not user or not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    token = create_access_token(
        {"sub": user["id"], "org_id": user["organization_id"], "role": user["role"]}
    )
    return AuthResponse(
        access_token=token,
        user=UserResponse(
            id=user["id"],
            email=user["email"],
            full_name=user["full_name"],
            role=user["role"],
            organization_id=user["organization_id"],
            created_at=user["created_at"],
        ),
    )


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: dict = Depends(get_current_user)):
    return UserResponse(**current_user)
