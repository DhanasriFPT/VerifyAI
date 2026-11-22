"""Document validation, malware-scan abstraction and encrypted write-once storage."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from pydantic import ValidationError

from tests import files
from verifyai.core.config import Settings
from verifyai.modules.documents.scanning import DevSignatureScanner, ScanVerdict, build_scanner
from verifyai.modules.documents.storage import (
    EncryptedLocalStorage,
    StorageIntegrityError,
    decode_key,
    generate_key,
    storage_key_for,
)
from verifyai.modules.documents.validation import (
    UploadRejectedError,
    detect_type,
    safe_display_name,
    validate_upload,
)

MAX = 1024 * 1024


def _reason(name: str, mime: str, data: bytes, max_bytes: int = MAX) -> str:
    with pytest.raises(UploadRejectedError) as exc:
        validate_upload(name, mime, data, max_bytes)
    return exc.value.code


@pytest.mark.parametrize(
    ("name", "mime", "data", "expected"),
    [
        ("letter.pdf", "application/pdf", files.pdf(), "application/pdf"),
        ("scan.PNG", "image/png", files.png(), "image/png"),
        ("photo.jpg", "image/jpeg", files.jpeg(), "image/jpeg"),
        ("photo.jpeg", "image/jpg", files.jpeg(), "image/jpeg"),
    ],
)
def test_accepts_allowed_types(name: str, mime: str, data: bytes, expected: str) -> None:
    result = validate_upload(name, mime, data, MAX)
    assert result.content_type == expected
    assert result.size_bytes == len(data)
    assert result.sha256 == hashlib.sha256(data).hexdigest()


def test_size_limits() -> None:
    assert _reason("a.pdf", "application/pdf", b"") == "empty_file"
    big = files.pdf(extra=b"0" * 2048)
    with pytest.raises(UploadRejectedError) as exc:
        validate_upload("a.pdf", "application/pdf", big, len(big) - 1)
    assert exc.value.code == "file_too_large" and exc.value.status_code == 413


@pytest.mark.parametrize("name", ["setup.exe", "cv.docx", "page.html", "archive.zip", "noext", ""])
def test_rejects_extensions_outside_allowlist(name: str) -> None:
    assert _reason(name, "application/pdf", files.pdf()) == "extension_not_allowed"


def test_declared_mime_must_match_extension() -> None:
    assert _reason("a.pdf", "image/png", files.pdf()) == "mime_mismatch"
    assert _reason("a.pdf", "", files.pdf()) == "mime_mismatch"
    assert _reason("a.png", "application/octet-stream", files.png()) == "mime_mismatch"


def test_signature_must_match_regardless_of_declared_type() -> None:
    # A PNG renamed to .pdf, HTML/script content, and an executable header are all refused.
    assert _reason("a.pdf", "application/pdf", files.png()) == "signature_mismatch"
    assert _reason("a.png", "image/png", files.jpeg()) == "signature_mismatch"
    assert _reason("a.pdf", "application/pdf", b"<html><script>x</script>") == "signature_mismatch"
    assert _reason("a.jpg", "image/jpeg", b"MZ\x90\x00" + b"\x00" * 64) == "signature_mismatch"
    # The PDF header must be at the very start (no polyglots with a header further in).
    assert _reason("a.pdf", "application/pdf", b"junk" + files.pdf()) == "signature_mismatch"
    assert detect_type(b"GIF89a") is None


def test_structural_pdf_and_png_checks() -> None:
    assert _reason("a.pdf", "application/pdf", files.pdf()[:-10]) == "corrupt_file"
    assert _reason("a.png", "image/png", files.png()[:-12]) == "corrupt_file"
    encrypted = files.pdf(extra=b"5 0 obj<</Filter/Standard>>endobj\ntrailer<</Encrypt 5 0 R>>\n")
    assert _reason("a.pdf", "application/pdf", encrypted) == "pdf_password_protected"
    for payload in (b"/JavaScript (app.alert(1))", b"/JS (x)", b"/Launch", b"/EmbeddedFile"):
        data = files.pdf(extra=b"6 0 obj<<" + payload + b">>endobj\n")
        assert _reason("a.pdf", "application/pdf", data) == "pdf_active_content"


def test_password_protected_message_never_asks_for_the_password() -> None:
    encrypted = files.pdf(extra=b"trailer<</Encrypt 5 0 R>>\n")
    with pytest.raises(UploadRejectedError) as exc:
        validate_upload("payslip.pdf", "application/pdf", encrypted, MAX)
    assert "Never send us the password" in exc.value.message


def test_display_name_is_sanitised_and_masks_identifiers() -> None:
    assert safe_display_name("../../etc/passwd.pdf", "application/pdf") == "passwd.pdf"
    assert safe_display_name("C:\\Users\\x\\cv.pdf", "application/pdf") == "cv.pdf"
    masked = safe_display_name("UAN 100200300400 evidence.pdf", "application/pdf")
    assert "100200300400" not in masked and "0400" in masked
    assert safe_display_name("\x00\x1f", "image/png") == "document.png"
    assert len(safe_display_name("a" * 300 + ".pdf", "application/pdf")) <= 120


def test_dev_scanner_flags_eicar_only() -> None:
    scanner = DevSignatureScanner()
    assert scanner.scan(files.pdf()).verdict == ScanVerdict.CLEAN
    result = scanner.scan(files.eicar_pdf())
    assert result.verdict == ScanVerdict.INFECTED and result.signature == "EICAR-Test-File"


def test_dev_scanner_refused_in_production() -> None:
    # Refused when the configuration is loaded ...
    with pytest.raises(ValidationError, match="MALWARE_SCANNER"):
        Settings(environment="production", database_url="postgresql://x", cookie_secure=True)
    # ... and again by the factory if validation were bypassed.
    unchecked = Settings.model_construct(
        environment="production", malware_scanner="dev", database_url="postgresql://x"
    )
    with pytest.raises(RuntimeError, match="development scanner"):
        build_scanner(unchecked)


def _storage(tmp_path: Path) -> EncryptedLocalStorage:
    return EncryptedLocalStorage(tmp_path, decode_key(generate_key()))


def test_storage_round_trip_is_encrypted_and_write_once(tmp_path: Path) -> None:
    import uuid

    storage = _storage(tmp_path)
    key = storage_key_for(uuid.uuid4(), uuid.uuid4(), uuid.uuid4())
    data = files.pdf("Synthetic secret text")
    storage.put(key, data)
    raw = (tmp_path / key).read_bytes()
    assert b"Synthetic secret text" not in raw and not raw.startswith(b"%PDF")
    assert storage.get(key) == data
    with pytest.raises(FileExistsError):  # originals are never overwritten
        storage.put(key, files.png())
    assert storage.get(key) == data


def test_storage_detects_tampering_and_wrong_key(tmp_path: Path) -> None:
    storage = _storage(tmp_path)
    storage.put("a/b.bin", files.png())
    path = tmp_path / "a" / "b.bin"
    path.chmod(0o600)
    blob = bytearray(path.read_bytes())
    blob[-1] ^= 0x01
    path.write_bytes(bytes(blob))
    with pytest.raises(StorageIntegrityError):
        storage.get("a/b.bin")
    other = _storage(tmp_path)
    other.put("c/d.bin", files.png())
    with pytest.raises(StorageIntegrityError):
        _storage(tmp_path).get("c/d.bin")  # different key


def test_storage_rejects_path_traversal_and_bad_keys(tmp_path: Path) -> None:
    storage = _storage(tmp_path / "root")
    with pytest.raises(ValueError, match="invalid storage key"):
        storage.put("../escape.bin", b"x")
    with pytest.raises(ValueError, match="base64"):
        decode_key("not base64 !!!")
    with pytest.raises(ValueError, match="32 bytes"):
        decode_key("c2hvcnQ")
