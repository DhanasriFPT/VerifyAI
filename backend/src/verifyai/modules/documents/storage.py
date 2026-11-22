"""Encrypted, write-once document storage.

Files are encrypted with AES-256-GCM before they reach the storage backend; the authentication
tag also detects tampering. Storage keys are built only from server-generated UUIDs (never from
user-supplied names) and an existing object is never overwritten.

The local backend is for development and single-node deployments. Production should use object
storage with its own server-side encryption and object lock behind the same interface.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
import stat
import uuid
from abc import ABC, abstractmethod
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from verifyai.core.config import Settings

ENCRYPTION_SCHEME = "AES-256-GCM"
_MAGIC = b"VAIDOC1"
_NONCE_BYTES = 12


class StorageIntegrityError(Exception):
    """Stored object failed authentication (tampered, truncated or wrong key)."""


def storage_key_for(org_id: uuid.UUID, case_id: uuid.UUID, version_id: uuid.UUID) -> str:
    """Server-generated key. Kept short (hex ids) to stay well within Windows path limits."""
    return f"{org_id.hex}/{case_id.hex}/{version_id.hex}.bin"


def decode_key(encoded: str) -> bytes:
    try:
        key = base64.urlsafe_b64decode(encoded.strip() + "=" * (-len(encoded.strip()) % 4))
    except (binascii.Error, ValueError) as exc:
        raise ValueError("VERIFYAI_DOCUMENT_ENCRYPTION_KEY must be URL-safe base64") from exc
    if len(key) != 32:
        raise ValueError("VERIFYAI_DOCUMENT_ENCRYPTION_KEY must decode to 32 bytes")
    return key


def generate_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode("ascii").rstrip("=")


class DocumentStorage(ABC):
    key_id: str

    @abstractmethod
    def put(self, key: str, data: bytes) -> None:
        """Encrypt and store ``data`` under ``key``. Fails if ``key`` already exists."""

    @abstractmethod
    def get(self, key: str) -> bytes:
        """Return the decrypted bytes stored under ``key``."""


class EncryptedLocalStorage(DocumentStorage):
    def __init__(self, root: Path, key: bytes) -> None:
        self.root = root.resolve()
        self._aead = AESGCM(key)
        self.key_id = hashlib.sha256(b"verifyai-document-key:" + key).hexdigest()[:16]

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root) or ".." in key.split("/"):
            raise ValueError("invalid storage key")
        return path

    def put(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        nonce = os.urandom(_NONCE_BYTES)
        blob = _MAGIC + nonce + self._aead.encrypt(nonce, data, key.encode("utf-8"))
        # "xb": exclusive create - an existing original is never overwritten.
        with open(path, "xb") as fh:
            fh.write(blob)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(path, stat.S_IREAD)

    def get(self, key: str) -> bytes:
        blob = self._path(key).read_bytes()
        if not blob.startswith(_MAGIC) or len(blob) < len(_MAGIC) + _NONCE_BYTES + 16:
            raise StorageIntegrityError("unrecognised stored object")
        nonce = blob[len(_MAGIC) : len(_MAGIC) + _NONCE_BYTES]
        try:
            return self._aead.decrypt(
                nonce, blob[len(_MAGIC) + _NONCE_BYTES :], key.encode("utf-8")
            )
        except InvalidTag as exc:
            raise StorageIntegrityError("stored object failed authentication") from exc


def build_storage(settings: Settings) -> DocumentStorage:
    if settings.document_encryption_key is None:
        raise RuntimeError(
            "VERIFYAI_DOCUMENT_ENCRYPTION_KEY is not set. Generate one with "
            "`python -m verifyai.cli generate-document-key` and keep it out of version control."
        )
    key = decode_key(settings.document_encryption_key.get_secret_value())
    return EncryptedLocalStorage(Path(settings.document_storage_dir), key)
