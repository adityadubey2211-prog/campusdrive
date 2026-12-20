import os
import uuid
from pathlib import Path
from typing import Tuple

import boto3
import cloudinary
import cloudinary.uploader
from botocore.config import Config
from fastapi import HTTPException, status

from .config import settings


def _configure_cloudinary() -> None:
    if not (settings.CLOUDINARY_CLOUD_NAME and settings.CLOUDINARY_API_KEY and settings.CLOUDINARY_API_SECRET):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Cloudinary storage credentials are not configured.",
        )
    cloudinary.config(
        cloud_name=settings.CLOUDINARY_CLOUD_NAME,
        api_key=settings.CLOUDINARY_API_KEY,
        api_secret=settings.CLOUDINARY_API_SECRET,
        secure=True,
    )


def _get_s3_client():
    if not (settings.AWS_ACCESS_KEY_ID and settings.AWS_SECRET_ACCESS_KEY and settings.AWS_S3_BUCKET):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="AWS S3 storage credentials are not configured.",
        )
    return boto3.client(
        "s3",
        aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
        aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
        region_name=settings.AWS_REGION,
    )


def _get_r2_client():
    if not (
        settings.R2_ACCOUNT_ID
        and settings.R2_ACCESS_KEY_ID
        and settings.R2_SECRET_ACCESS_KEY
        and settings.R2_BUCKET
    ):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Cloudflare R2 storage credentials are not configured.",
        )
    return boto3.client(
        "s3",
        endpoint_url=f"https://{settings.R2_ACCOUNT_ID}.r2.cloudflarestorage.com",
        aws_access_key_id=settings.R2_ACCESS_KEY_ID,
        aws_secret_access_key=settings.R2_SECRET_ACCESS_KEY,
        region_name="auto",
        config=Config(signature_version="s3v4"),
    )


def _get_object_storage_client(provider: str):
    if provider == "r2":
        return _get_r2_client(), settings.R2_BUCKET
    return _get_s3_client(), settings.AWS_S3_BUCKET


def upload_file_bytes(
    content: bytes,
    filename: str,
    content_type: str,
    organization_id: str,
) -> Tuple[str, str]:
    """
    Uploads file bytes to the configured storage backend.
    Returns (storage_key, storage_provider).
    """
    safe_ext = Path(filename).suffix.lower()
    unique_name = f"{uuid.uuid4().hex}{safe_ext}"
    provider = settings.STORAGE_PROVIDER.lower()

    if provider == "cloudinary":
        _configure_cloudinary()
        public_id = f"campusdrive/{organization_id}/{uuid.uuid4().hex}"
        resource_type = "image" if content_type.startswith("image/") else "raw"
        result = cloudinary.uploader.upload(
            content,
            public_id=public_id,
            resource_type=resource_type,
            overwrite=False,
        )
        return result["public_id"] + f"::{resource_type}::{result['secure_url']}", "cloudinary"

    if provider in {"s3", "r2"}:
        s3, bucket = _get_object_storage_client(provider)
        key = f"campusdrive/{organization_id}/{unique_name}"
        s3.put_object(
            Bucket=bucket,
            Key=key,
            Body=content,
            ContentType=content_type,
        )
        return key, provider

    # Default: local filesystem storage (isolated per organization directory)
    org_dir = Path(settings.LOCAL_UPLOAD_DIR) / organization_id
    org_dir.mkdir(parents=True, exist_ok=True)
    file_path = org_dir / unique_name
    file_path.write_bytes(content)
    return str(Path(organization_id) / unique_name), "local"


def read_local_file_bytes(storage_key: str) -> bytes:
    base_dir = Path(settings.LOCAL_UPLOAD_DIR).resolve()
    target_path = (base_dir / storage_key).resolve()
    if not str(target_path).startswith(str(base_dir)) or not target_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Stored file could not be found.",
        )
    return target_path.read_bytes()


def get_download_url(storage_key: str, storage_provider: str, original_name: str) -> str | None:
    if storage_provider == "cloudinary":
        parts = storage_key.split("::", 2)
        return parts[2] if len(parts) == 3 else None

    if storage_provider in {"s3", "r2"}:
        s3, bucket = _get_object_storage_client(storage_provider)
        return s3.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": bucket,
                "Key": storage_key,
                "ResponseContentDisposition": f'attachment; filename="{original_name}"',
            },
            ExpiresIn=300,
        )

    return None


def delete_stored_file(storage_key: str, storage_provider: str) -> None:
    if storage_provider == "cloudinary":
        _configure_cloudinary()
        parts = storage_key.split("::", 2)
        if len(parts) == 3:
            public_id, resource_type, _ = parts
            cloudinary.uploader.destroy(public_id, resource_type=resource_type)
        return

    if storage_provider in {"s3", "r2"}:
        s3, bucket = _get_object_storage_client(storage_provider)
        s3.delete_object(Bucket=bucket, Key=storage_key)
        return

    base_dir = Path(settings.LOCAL_UPLOAD_DIR).resolve()
    target_path = (base_dir / storage_key).resolve()
    if str(target_path).startswith(str(base_dir)) and target_path.exists():
        os.remove(target_path)
