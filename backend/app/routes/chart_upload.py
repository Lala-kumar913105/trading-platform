"""Chart upload API routes (Phase 3B Stage 1)."""
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.services.chart_upload.storage import (
    get_chart_upload_storage,
    UploadValidationError,
    MAX_FILE_SIZE_BYTES,
)

router = APIRouter(prefix="/api/chart-upload", tags=["Chart Upload"])

CHUNK_SIZE = 64 * 1024  # 64 KB chunks


@router.post("/upload")
def upload_chart(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload a chart image (PNG, JPEG, PDF) for temporary storage."""
    storage = get_chart_upload_storage()

    # Read file in bounded chunks to prevent memory exhaustion
    chunks = []
    total_size = 0
    try:
        while True:
            chunk = file.file.read(CHUNK_SIZE)
            if not chunk:
                break
            total_size += len(chunk)
            if total_size > MAX_FILE_SIZE_BYTES:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail=f"File size exceeds maximum allowed {MAX_FILE_SIZE_BYTES} bytes"
                )
            chunks.append(chunk)
    except Exception:
        raise HTTPException(status_code=400, detail="Failed to read uploaded file")

    data = b"".join(chunks)

    try:
        entry = storage.store(user_id=current_user.id, data=data)
    except UploadValidationError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))

    return {
        "upload_id": entry.upload_id,
        "mime_type": entry.mime_type,
        "file_size": entry.file_size,
        "page_count": entry.page_count,
        "expires_at": entry.expires_at,
    }


@router.get("/{upload_id}")
def get_upload_info(
    upload_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get metadata for a stored upload."""
    storage = get_chart_upload_storage()
    try:
        entry = storage.retrieve(upload_id=upload_id, user_id=current_user.id)
    except UploadValidationError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))

    return {
        "upload_id": entry.upload_id,
        "mime_type": entry.mime_type,
        "file_size": entry.file_size,
        "page_count": entry.page_count,
        "created_at": entry.created_at,
        "expires_at": entry.expires_at,
    }


@router.delete("/{upload_id}")
def delete_upload(
    upload_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a stored upload."""
    storage = get_chart_upload_storage()
    try:
        storage.delete(upload_id=upload_id, user_id=current_user.id)
    except UploadValidationError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))

    return {"deleted": True, "upload_id": upload_id}
