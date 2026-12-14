"""Secure chart upload validation and temporary in-memory storage.

Phase 3B Stage 1. All uploads are validated before storage.
Storage is process-local, in-memory only, with TTL expiry.
"""
import io
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Optional

import pymupdf
from PIL import Image

MAX_FILE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_IMAGE_WIDTH = 4096
MAX_IMAGE_HEIGHT = 4096
MAX_IMAGE_PIXELS = MAX_IMAGE_WIDTH * MAX_IMAGE_HEIGHT
MAX_PDF_PAGES = 10
MAX_UPLOADS_PER_USER = 20
MAX_TOTAL_STORAGE_BYTES = 100 * 1024 * 1024  # 100 MB
TTL_SECONDS = 24 * 3600  # 24 hours

Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

MAGIC_BYTES = {
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"\xff\xd8\xff": "image/jpeg",
    b"%PDF-": "application/pdf",
}

ALLOWED_MIME_TYPES = frozenset(MAGIC_BYTES.values())


class UploadValidationError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def detect_mime_type(data: bytes) -> str:
    if len(data) == 0:
        raise UploadValidationError("Uploaded file is empty")
    for magic, mime in MAGIC_BYTES.items():
        if data.startswith(magic):
            return mime
    raise UploadValidationError(
        "Unsupported file format. Only PNG, JPEG, and PDF are allowed."
    )


def validate_image(data: bytes) -> None:
    try:
        img = Image.open(io.BytesIO(data))
        img.verify()
    except Image.DecompressionBombError:
        raise UploadValidationError(
            "Image exceeds maximum pixel count (decompression bomb protection)"
        )
    except Exception:
        raise UploadValidationError("Malformed or corrupt image file")
    try:
        img = Image.open(io.BytesIO(data))
        width, height = img.size
    except Exception:
        raise UploadValidationError("Cannot read image dimensions")
    if width > MAX_IMAGE_WIDTH or height > MAX_IMAGE_HEIGHT:
        raise UploadValidationError(
            f"Image dimensions {width}x{height} exceed maximum "
            f"{MAX_IMAGE_WIDTH}x{MAX_IMAGE_HEIGHT}"
        )
    if width * height > MAX_IMAGE_PIXELS:
        raise UploadValidationError(
            f"Image pixel count {width * height} exceeds maximum {MAX_IMAGE_PIXELS}"
        )


def validate_pdf(data: bytes) -> int:
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
        if doc.needs_pass:
            doc.close()
            raise UploadValidationError("Encrypted PDFs are not allowed")
        page_count = doc.page_count
        doc.close()
    except Exception:
        raise UploadValidationError("Malformed or corrupt PDF file")
    if page_count < 1:
        raise UploadValidationError("PDF contains no pages")
    if page_count > MAX_PDF_PAGES:
        raise UploadValidationError(
            f"PDF has {page_count} pages, maximum allowed is {MAX_PDF_PAGES}"
        )
    return page_count


def validate_upload(data: bytes) -> tuple:
    if len(data) == 0:
        raise UploadValidationError("Uploaded file is empty")
    if len(data) > MAX_FILE_SIZE_BYTES:
        raise UploadValidationError(
            f"File size {len(data)} bytes exceeds maximum {MAX_FILE_SIZE_BYTES} bytes"
        )
    mime_type = detect_mime_type(data)
    page_count = 1
    if mime_type in ("image/png", "image/jpeg"):
        validate_image(data)
    elif mime_type == "application/pdf":
        page_count = validate_pdf(data)
    return mime_type, page_count


@dataclass
class UploadEntry:
    upload_id: str
    user_id: int
    data: bytes
    mime_type: str
    file_size: int
    page_count: int
    created_at: float
    expires_at: float

    def is_expired(self, now: Optional[float] = None) -> bool:
        if now is None:
            now = time.time()
        return now >= self.expires_at


class ChartUploadStorage:
    def __init__(self):
        self._storage: dict = {}
        self._lock = threading.RLock()

    def _cleanup_expired(self, now: Optional[float] = None) -> None:
        if now is None:
            now = time.time()
        with self._lock:
            expired = [uid for uid, e in self._storage.items() if e.is_expired(now)]
            for uid in expired:
                del self._storage[uid]

    def _get_user_upload_count(self, user_id: int) -> int:
        now = time.time()
        with self._lock:
            return sum(
                1 for e in self._storage.values()
                if e.user_id == user_id and not e.is_expired(now)
            )

    def _get_total_storage_bytes(self) -> int:
        now = time.time()
        with self._lock:
            return sum(
                e.file_size for e in self._storage.values() if not e.is_expired(now)
            )

    def store(self, user_id: int, data: bytes) -> UploadEntry:
        mime_type, page_count = validate_upload(data)
        now = time.time()
        self._cleanup_expired(now)
        with self._lock:
            if self._get_user_upload_count(user_id) >= MAX_UPLOADS_PER_USER:
                raise UploadValidationError(
                    f"Maximum {MAX_UPLOADS_PER_USER} active uploads per user exceeded"
                )
            if self._get_total_storage_bytes() + len(data) > MAX_TOTAL_STORAGE_BYTES:
                raise UploadValidationError(
                    f"Total storage limit {MAX_TOTAL_STORAGE_BYTES} bytes exceeded"
                )
            upload_id = str(uuid.uuid4())
            entry = UploadEntry(
                upload_id=upload_id, user_id=user_id, data=data,
                mime_type=mime_type, file_size=len(data), page_count=page_count,
                created_at=now, expires_at=now + TTL_SECONDS,
            )
            self._storage[upload_id] = entry
            return entry

    def retrieve(self, upload_id: str, user_id: int) -> UploadEntry:
        now = time.time()
        self._cleanup_expired(now)
        with self._lock:
            entry = self._storage.get(upload_id)
            if entry is None:
                raise UploadValidationError("Upload not found", status_code=404)
            if entry.is_expired(now):
                del self._storage[upload_id]
                raise UploadValidationError("Upload has expired", status_code=404)
            if entry.user_id != user_id:
                raise UploadValidationError("Upload not found", status_code=404)
            return entry

    def delete(self, upload_id: str, user_id: int) -> None:
        now = time.time()
        self._cleanup_expired(now)
        with self._lock:
            entry = self._storage.get(upload_id)
            if entry is None:
                raise UploadValidationError("Upload not found", status_code=404)
            if entry.user_id != user_id:
                raise UploadValidationError("Upload not found", status_code=404)
            del self._storage[upload_id]

    def cleanup_expired(self) -> int:
        before = len(self._storage)
        self._cleanup_expired()
        return before - len(self._storage)

    @property
    def active_count(self) -> int:
        now = time.time()
        return sum(1 for e in self._storage.values() if not e.is_expired(now))

    @property
    def total_bytes(self) -> int:
        return self._get_total_storage_bytes()


_storage_instance: Optional[ChartUploadStorage] = None


def get_chart_upload_storage() -> ChartUploadStorage:
    global _storage_instance
    if _storage_instance is None:
        _storage_instance = ChartUploadStorage()
    return _storage_instance
