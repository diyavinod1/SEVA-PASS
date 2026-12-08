"""
SEVA PASS — Private Supporting Document Storage Service
Validates file types, magic bytes, and sizes; stores files in a private
Supabase Storage bucket (when configured in Supabase mode) or a private local
directory (outside any web root), never exposing public URLs.
"""

import hashlib
import os
import re
import uuid
from pathlib import Path
from typing import Tuple

import httpx
from fastapi import HTTPException

from app.config import settings

ALLOWED_MIME_TYPES = {
    "application/pdf": [".pdf"],
    "image/jpeg": [".jpg", ".jpeg"],
    "image/png": [".png"],
    "image/webp": [".webp"],
}


def _sanitize_filename(filename: str) -> str:
    base = os.path.basename(filename or "document")
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    return cleaned[:120] or "document"


def validate_upload_bytes(filename: str, content_type: str, data: bytes) -> Tuple[str, str, str]:
    """
    Validates file size, extension, MIME type, and magic bytes.
    Returns: (safe_filename, normalized_content_type, sha256_hex)
    """
    if not data or len(data) == 0:
        raise HTTPException(status_code=400, detail="Uploaded document file is empty.")

    if len(data) > settings.MAX_UPLOAD_SIZE_BYTES:
        max_mb = settings.MAX_UPLOAD_SIZE_BYTES / (1024 * 1024)
        raise HTTPException(
            status_code=400,
            detail=f"File exceeds maximum allowed size of {max_mb:.1f} MB."
        )

    safe_name = _sanitize_filename(filename)
    ext = os.path.splitext(safe_name)[1].lower()
    mime = (content_type or "").split(";")[0].strip().lower()

    if mime not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{mime}'. Allowed types: PDF, JPEG, PNG, WEBP."
        )

    if ext not in ALLOWED_MIME_TYPES[mime]:
        raise HTTPException(
            status_code=400,
            detail=f"File extension '{ext}' does not match declared MIME type '{mime}'."
        )

    # Magic-byte verification to prevent MIME spoofing
    if mime == "application/pdf" and not data.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="Invalid PDF file header.")
    elif mime == "image/jpeg" and not data.startswith(b"\xff\xd8\xff"):
        raise HTTPException(status_code=400, detail="Invalid JPEG image header.")
    elif mime == "image/png" and not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise HTTPException(status_code=400, detail="Invalid PNG image header.")
    elif mime == "image/webp" and not (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
        raise HTTPException(status_code=400, detail="Invalid WEBP image header.")

    sha256_hex = hashlib.sha256(data).hexdigest()
    return safe_name, mime, sha256_hex


def store_private_document(
    application_id: str,
    doc_id: str,
    safe_filename: str,
    content_type: str,
    data: bytes,
) -> Tuple[str, str]:
    """
    Stores document bytes in private storage.
    Returns: (storage_backend, storage_path)
    """
    object_key = f"exemption-applications/{application_id}/{doc_id}_{safe_filename}"

    use_supabase_storage = (
        settings.DB_MODE in ("supabase", "postgres")
        and settings.is_supabase_configured()
    )

    if use_supabase_storage:
        bucket = settings.SUPABASE_STORAGE_BUCKET
        url = f"{settings.SUPABASE_URL.rstrip('/')}/storage/v1/object/{bucket}/{object_key}"
        headers = {
            "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
            "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}",
            "Content-Type": content_type,
            "x-upsert": "false",
        }
        try:
            with httpx.Client(timeout=15.0) as client:
                res = client.post(url, headers=headers, content=data)
            if res.status_code in (200, 201):
                return "supabase_private", object_key
            raise RuntimeError(f"Supabase Storage upload returned HTTP {res.status_code}: {res.text}")
        except Exception as exc:
            if settings.ENVIRONMENT.lower() == "production":
                raise HTTPException(
                    status_code=502,
                    detail=f"Private document storage unavailable: {str(exc)}"
                )
            # In non-production dev when bucket isn't provisioned yet, fall back to local private disk
            print(f"[Storage] Dev fallback to local private disk ({exc})")

    # Local private storage (never served as static files)
    target_dir = settings.PRIVATE_UPLOAD_DIR / application_id
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / f"{doc_id}_{safe_filename}"
    target_path.write_bytes(data)
    return "local_private", str(target_path)


def fetch_private_document(storage_backend: str, storage_path: str) -> bytes:
    """
    Retrieves raw bytes of a privately stored document after backend authorization succeeds.
    """
    if storage_backend == "supabase_private":
        bucket = settings.SUPABASE_STORAGE_BUCKET
        url = f"{settings.SUPABASE_URL.rstrip('/')}/storage/v1/object/authenticated/{bucket}/{storage_path}"
        headers = {
            "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
            "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}",
        }
        with httpx.Client(timeout=15.0) as client:
            res = client.get(url, headers=headers)
        if res.status_code != 200:
            raise HTTPException(
                status_code=404,
                detail="Document object could not be retrieved from private cloud storage."
            )
        return res.content

    file_path = Path(storage_path)
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="Stored document file not found.")
    return file_path.read_bytes()


def create_signed_doc_token(
    application_id: str,
    doc_id: str,
    requester_id: str,
    ttl_seconds: int = 120,
) -> str:
    """Create a short-lived HMAC-SHA256 token scoped to one document and requester."""
    import hmac
    import time

    exp = int(time.time()) + max(15, min(ttl_seconds, 300))
    payload = f"{application_id}:{doc_id}:{requester_id}:{exp}"
    sig = hmac.new(
        settings.JWT_SECRET.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{exp}.{requester_id}.{sig}"


def verify_signed_doc_token(token: str, application_id: str, doc_id: str) -> str:
    """Verify a short-lived signed document token; returns requester_id or raises HTTP 403."""
    import hmac
    import time

    try:
        exp_str, requester_id, sig = token.split(".", 2)
        exp = int(exp_str)
    except Exception:
        raise HTTPException(status_code=403, detail="Invalid signed document token.")

    if int(time.time()) > exp:
        raise HTTPException(status_code=403, detail="Signed document link has expired.")

    payload = f"{application_id}:{doc_id}:{requester_id}:{exp}"
    expected = hmac.new(
        settings.JWT_SECRET.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, sig):
        raise HTTPException(status_code=403, detail="Invalid signed document signature.")
    return requester_id
