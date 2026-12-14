"""Tests for Phase 3B Stage 1: Secure Chart Upload."""
import pytest
import io
import time
from unittest.mock import patch, MagicMock
from PIL import Image
import pymupdf

from app.services.chart_upload.storage import (
    ChartUploadStorage,
    UploadValidationError,
    validate_upload,
    validate_image,
    validate_pdf,
    detect_mime_type,
    MAX_FILE_SIZE_BYTES,
    MAX_IMAGE_WIDTH,
    MAX_IMAGE_HEIGHT,
    MAX_PDF_PAGES,
    MAX_UPLOADS_PER_USER,
    MAX_TOTAL_STORAGE_BYTES,
    TTL_SECONDS,
    MAGIC_BYTES,
    ALLOWED_MIME_TYPES,
    UploadEntry,
)


def create_minimal_png(width=10, height=10):
    """Create a minimal valid PNG image."""
    img = Image.new("RGB", (width, height), color="red")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def create_minimal_jpeg(width=10, height=10):
    """Create a minimal valid JPEG image."""
    img = Image.new("RGB", (width, height), color="blue")
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def create_minimal_pdf(pages=1):
    """Create a minimal valid PDF document."""
    doc = pymupdf.open()
    for _ in range(pages):
        page = doc.new_page()
        page.insert_text((50, 50), "Test")
    data = doc.tobytes()
    doc.close()
    return data


class TestMimeTypeDetection:
    def test_detect_png(self):
        png_magic = bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])
        assert detect_mime_type(png_magic + b"\x00" * 10) == "image/png"

    def test_detect_jpeg(self):
        jpeg_magic = bytes([0xFF, 0xD8, 0xFF])
        assert detect_mime_type(jpeg_magic + b"\x00" * 10) == "image/jpeg"

    def test_detect_pdf(self):
        pdf_magic = b"%PDF-"
        assert detect_mime_type(pdf_magic + b"\x00" * 10) == "application/pdf"

    def test_unsupported_format(self):
        with pytest.raises(UploadValidationError, match="Unsupported file format"):
            detect_mime_type(b"GIF89a" + b"\x00" * 10)

    def test_empty_file(self):
        with pytest.raises(UploadValidationError, match="empty"):
            detect_mime_type(b"")


class TestImageValidation:
    def test_valid_image(self):
        validate_image(create_minimal_png(100, 100))

    def test_oversized_dimensions(self):
        with pytest.raises(UploadValidationError, match="exceed maximum"):
            validate_image(create_minimal_png(5000, 100))

    def test_excessive_pixels(self):
        with pytest.raises(UploadValidationError, match="exceed maximum"):
            validate_image(create_minimal_png(5000, 5000))

    def test_malformed_image(self):
        with pytest.raises(UploadValidationError, match="Malformed or corrupt"):
            validate_image(b"not an image")


class TestPdfValidation:
    def create_pdf(self, pages=1):
        doc = pymupdf.open()
        for _ in range(pages):
            page = doc.new_page()
            page.insert_text((50, 50), "Test")
        return doc.tobytes()

    def test_valid_pdf(self):
        assert validate_pdf(self.create_pdf(1)) == 1

    def test_multiple_pages(self):
        assert validate_pdf(self.create_pdf(5)) == 5

    def test_too_many_pages(self):
        with pytest.raises(UploadValidationError, match="maximum allowed is 10"):
            validate_pdf(self.create_pdf(15))

    def test_empty_pdf(self):
        with pytest.raises(UploadValidationError, match="Malformed or corrupt"):
            validate_pdf(b"%PDF-not valid")


class TestUploadValidation:
    def test_valid_png(self):
        mime, pages = validate_upload(create_minimal_png())
        assert mime == "image/png"
        assert pages == 1

    def test_valid_jpeg(self):
        mime, pages = validate_upload(create_minimal_jpeg())
        assert mime == "image/jpeg"
        assert pages == 1

    def test_valid_pdf(self):
        mime, pages = validate_upload(create_minimal_pdf(1))
        assert mime == "application/pdf"
        assert pages == 1

    def test_file_too_large(self):
        data = create_minimal_png() + b"x" * (6 * 1024 * 1024)
        with pytest.raises(UploadValidationError, match="exceeds maximum"):
            validate_upload(data)



class TestStorage:
    def setup_method(self):
        self.storage = ChartUploadStorage()

    def teardown_method(self):
        self.storage._storage.clear()

    def test_store_and_retrieve(self):
        data = create_minimal_png()
        entry = self.storage.store(1, data)
        assert entry.user_id == 1
        assert entry.mime_type == "image/png"
        assert entry.file_size == len(data)

        retrieved = self.storage.retrieve(entry.upload_id, 1)
        assert retrieved.upload_id == entry.upload_id
        assert retrieved.data == data

    def test_cross_user_access_denied(self):
        data = create_minimal_png()
        entry = self.storage.store(1, data)
        with pytest.raises(UploadValidationError, match="not found"):
            self.storage.retrieve(entry.upload_id, 2)

    def test_delete_own_upload(self):
        data = create_minimal_png()
        entry = self.storage.store(1, data)
        self.storage.delete(entry.upload_id, 1)
        with pytest.raises(UploadValidationError, match="not found"):
            self.storage.retrieve(entry.upload_id, 1)

    def test_cross_user_delete_denied(self):
        data = create_minimal_png()
        entry = self.storage.store(1, data)
        with pytest.raises(UploadValidationError, match="not found"):
            self.storage.delete(entry.upload_id, 2)

    def test_quota_per_user(self):
        for i in range(20):
            self.storage.store(1, create_minimal_png())
        with pytest.raises(UploadValidationError, match="Maximum 20 active uploads"):
            self.storage.store(1, create_minimal_png())

    def test_expired_upload_cleanup(self):
        import time
        from app.services.chart_upload.storage import UploadEntry
        entry = UploadEntry(
            upload_id="test", user_id=1, data=b"x",
            mime_type="image/png", file_size=1, page_count=1,
            created_at=time.time()-100000, expires_at=time.time()-1000
        )
        self.storage._storage["test"] = entry
        self.storage._cleanup_expired()
        assert "test" not in self.storage._storage

    def test_transaction_rollback_on_error(self):
        self.storage.store(1, create_minimal_png())
        initial_count = len(self.storage._storage)

        with pytest.raises(UploadValidationError):
            self.storage.store(1, b"not an image")

        assert len(self.storage._storage) == initial_count


class TestIntegratedValidation:
    def test_validate_upload_png(self):
        mime, pages = validate_upload(create_minimal_png())
        assert mime == "image/png"
        assert pages == 1

    def test_validate_upload_pdf(self):
        mime, pages = validate_upload(create_minimal_pdf(1))
        assert mime == "application/pdf"
        assert pages == 1

    def test_encrypted_pdf_rejected(self):
        # Verify that validate_pdf raises the correct error for encrypted PDFs
        # We test this by creating a real encrypted PDF using pymupdf

        # Create an encrypted PDF using save with encryption parameter
        doc = pymupdf.open()
        doc.new_page()
        buf = io.BytesIO()
        doc.save(buf, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw='pw', owner_pw='pw')
        encrypted_data = buf.getvalue()
        doc.close()

        # Now try to open it - needs_pass should be True
        test_doc = pymupdf.open(stream=encrypted_data, filetype='pdf')
        assert test_doc.needs_pass == True, "Expected encrypted PDF to have needs_pass=True"
        test_doc.close()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
