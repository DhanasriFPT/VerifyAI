"""Server-side validation of uploaded candidate files.

Checks run in this order and the first failure rejects the file:

1. size (non-empty, at most the configured maximum);
2. file extension is on the allowlist (.pdf, .png, .jpg, .jpeg);
3. the declared MIME type is allowed and agrees with the extension;
4. the file signature (magic bytes) matches the extension - the declared type is never trusted;
5. basic structural checks: complete PNG/PDF, no password-protected or active-content PDFs.

Client-side checks are only for user feedback; this module is the enforcement point.
"""

from __future__ import annotations

import hashlib
import io
import re
import unicodedata
from dataclasses import dataclass

from verifyai.core.masking import mask_text

PDF, PNG, JPEG = "application/pdf", "image/png", "image/jpeg"

EXTENSION_TYPES: dict[str, str] = {".pdf": PDF, ".png": PNG, ".jpg": JPEG, ".jpeg": JPEG}
# Declared types browsers commonly send for each canonical type.
DECLARED_ALIASES: dict[str, frozenset[str]] = {
    PDF: frozenset({"application/pdf", "application/x-pdf"}),
    PNG: frozenset({"image/png"}),
    JPEG: frozenset({"image/jpeg", "image/jpg", "image/pjpeg"}),
}

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"
_PDF_MAGIC = b"%PDF-"
# Active content or attachments inside a PDF. Compressed object streams can hide these names,
# which is why the malware scan runs as well.
_PDF_ACTIVE = re.compile(rb"/(JavaScript|JS|Launch|EmbeddedFile|RichMedia)(?![A-Za-z])")
_PDF_ENCRYPTED = re.compile(rb"/Encrypt(?![A-Za-z])")


class UploadRejectedError(Exception):
    """The file failed validation. ``code`` is safe to store in audit details."""

    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class ValidatedFile:
    display_name: str
    content_type: str
    size_bytes: int
    sha256: str


def detect_type(data: bytes) -> str | None:
    """Content type from the file signature, or None if it is not an allowed type."""
    if data.startswith(_PNG_MAGIC):
        return PNG
    if data.startswith(_JPEG_MAGIC):
        return JPEG
    # PDF readers accept the header within the first 1 KiB; we require it at the start to keep
    # polyglot files (e.g. an image or script with a PDF header later on) out.
    if data.startswith(_PDF_MAGIC):
        return PDF
    return None


def safe_display_name(filename: str | None, content_type: str) -> str:
    """Display-only file name: no path parts or control characters, identifiers masked.

    It is never used to build a storage path.
    """
    raw = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    raw = unicodedata.normalize("NFC", raw)
    cleaned = "".join(ch for ch in raw if ch.isprintable() and ch not in '<>:"|?*').strip(" .")
    cleaned = mask_text(cleaned)  # e.g. a UAN or phone number in the file name
    if not cleaned:
        cleaned = "document" + {PDF: ".pdf", PNG: ".png", JPEG: ".jpg"}[content_type]
    if len(cleaned) > 120:
        stem, dot, ext = cleaned.rpartition(".")
        cleaned = (stem[: 115 - len(ext)] + dot + ext) if dot else cleaned[:120]
    return cleaned


def _extension(filename: str | None) -> str:
    name = (filename or "").rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    dot = name.rfind(".")
    return name[dot:].lower() if dot > 0 else ""


def _pdf_page_count(data: bytes) -> int:
    from pypdf import PdfReader  # local import keeps start-up light

    return len(PdfReader(io.BytesIO(data), strict=False).pages)


def validate_upload(
    filename: str | None, declared_type: str | None, data: bytes, max_bytes: int,
    max_pages: int | None = None,
) -> ValidatedFile:  # fmt: skip
    size = len(data)
    if size == 0:
        raise UploadRejectedError("empty_file", "The file is empty.")
    if size > max_bytes:
        raise UploadRejectedError(
            "file_too_large",
            f"The file is larger than {max_bytes // (1024 * 1024)} MB.",
            status_code=413,
        )

    ext = _extension(filename)
    expected = EXTENSION_TYPES.get(ext)
    if expected is None:
        raise UploadRejectedError(
            "extension_not_allowed", "File type not allowed. Upload a PDF, PNG, JPG or JPEG file."
        )

    declared = (declared_type or "").split(";", 1)[0].strip().lower()
    if declared not in DECLARED_ALIASES[expected]:
        raise UploadRejectedError(
            "mime_mismatch", "The file type does not match its extension. Upload the original file."
        )

    detected = detect_type(data)
    if detected != expected:
        raise UploadRejectedError(
            "signature_mismatch",
            "The file contents do not match a PDF, PNG or JPEG file. Upload the original file.",
        )

    if detected == PNG and b"IEND" not in data[-64:]:
        raise UploadRejectedError("corrupt_file", "The image appears to be incomplete or damaged.")
    if detected == PDF:
        if b"%%EOF" not in data[-2048:]:
            raise UploadRejectedError(
                "corrupt_file", "The PDF appears to be incomplete or damaged."
            )
        if _PDF_ENCRYPTED.search(data):
            raise UploadRejectedError(
                "pdf_password_protected",
                "This PDF is password-protected. Upload an unprotected copy. "
                "Never send us the password.",
            )
        if _PDF_ACTIVE.search(data):
            raise UploadRejectedError(
                "pdf_active_content",
                "This PDF contains scripts or embedded files and cannot be accepted. "
                "Upload a plain PDF or a scan of the document.",
            )
        if max_pages is not None:
            try:
                pages = _pdf_page_count(data)
            except Exception as exc:
                raise UploadRejectedError(
                    "corrupt_file", "The PDF appears to be incomplete or damaged."
                ) from exc
            if pages == 0:
                raise UploadRejectedError("corrupt_file", "The PDF has no pages.")
            if pages > max_pages:
                raise UploadRejectedError(
                    "too_many_pages",
                    f"The PDF has {pages} pages; the limit is {max_pages}. Upload only the "
                    "pages of this document.",
                )

    return ValidatedFile(
        display_name=safe_display_name(filename, detected),
        content_type=detected,
        size_bytes=size,
        sha256=hashlib.sha256(data).hexdigest(),
    )
