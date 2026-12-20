from datetime import datetime
from typing import Literal, Optional
from pydantic import BaseModel, EmailStr, Field


# ---------- Auth ----------
class RegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(..., min_length=6, max_length=128)
    organization_name: str = Field(..., min_length=2, max_length=100)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserResponse(BaseModel):
    id: str
    email: EmailStr
    full_name: str
    role: Literal["admin", "member"]
    organization_id: str
    created_at: datetime


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


# ---------- Organization ----------
class OrganizationResponse(BaseModel):
    id: str
    name: str
    slug: str
    storage_limit_bytes: int
    storage_used_bytes: int
    total_files: int
    total_folders: int
    total_members: int
    created_at: datetime


class OrganizationUpdateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)


# ---------- Folders ----------
class FolderCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    parent_id: Optional[str] = None


class FolderRenameRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)


class FolderResponse(BaseModel):
    id: str
    name: str
    organization_id: str
    parent_id: Optional[str]
    created_by: str
    created_by_name: str
    created_at: datetime
    file_count: int = 0


# ---------- Files ----------
class FileUpdateRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=200)
    folder_id: Optional[str] = None
    is_shared: Optional[bool] = None


class FileResponse(BaseModel):
    id: str
    name: str
    content_type: str
    file_category: str
    size_bytes: int
    organization_id: str
    folder_id: Optional[str]
    folder_name: Optional[str] = None
    uploaded_by: str
    uploaded_by_name: str
    is_shared: bool
    created_at: datetime
    download_url: Optional[str] = None


# ---------- Team ----------
class TeamMemberUpdateRequest(BaseModel):
    role: Literal["admin", "member"]
