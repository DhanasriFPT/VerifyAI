"""Synthetic DEMO/TEST files for the Phase 4 checks: digitally signed PDFs and "scans" with
planted image indicators.

* ``DemoSigner`` - a throw-away, self-signed certificate named "VerifyAI Demo Signer
  (SYNTHETIC)". It is not issued by any authority; it is trusted only when an administrator puts
  its certificate in VerifyAI's local trust-store folder.
* ``sign`` / ``modify_after_signing`` / ``tamper`` - signed, signed-then-changed and
  byte-damaged variants of a synthetic PDF.
* ``copied_region_scan`` / ``pasted_patch_scan`` - synthetic page images with a duplicated stamp
  or a pasted clean patch.

Every document carries the "DEMO / SYNTHETIC DOCUMENT" banner. No real people, organisations,
logos or identifiers. Development and tests only.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from verifyai.demo.synthetic_image import render

SIGNER_NAME = "VerifyAI Demo Signer (SYNTHETIC)"


@dataclass(frozen=True)
class DemoSigner:
    key_pem: bytes
    cert_pem: bytes

    @classmethod
    def create(cls, days: int = 3650) -> DemoSigner:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name(
            [
                x509.NameAttribute(NameOID.COMMON_NAME, SIGNER_NAME),
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, "DEMO / SYNTHETIC"),
            ]
        )
        now = datetime.now(UTC)
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=days))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    content_commitment=True,
                    key_cert_sign=True,
                    crl_sign=False,
                    key_encipherment=False,
                    data_encipherment=False,
                    key_agreement=False,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .sign(key, hashes.SHA256())
        )
        key_pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        return cls(key_pem, cert.public_bytes(serialization.Encoding.PEM))

    @classmethod
    def load_or_create(cls, folder: Path) -> DemoSigner:
        """Keep one demo signer per development machine (key and certificate in ``folder``)."""
        key, cert = folder / "demo-signer.key.pem", folder / "demo-signer.pem"
        if key.exists() and cert.exists():
            return cls(key.read_bytes(), cert.read_bytes())
        signer = cls.create()
        folder.mkdir(parents=True, exist_ok=True)
        key.write_bytes(signer.key_pem)
        cert.write_bytes(signer.cert_pem)
        return signer

    def _pyhanko(self) -> Any:
        from asn1crypto import keys, pem
        from asn1crypto import x509 as ax
        from pyhanko.sign import signers
        from pyhanko_certvalidator.registry import SimpleCertificateStore

        cert = ax.Certificate.load(pem.unarmor(self.cert_pem)[2])
        key = keys.PrivateKeyInfo.load(pem.unarmor(self.key_pem)[2])
        return signers.SimpleSigner(
            signing_cert=cert,
            signing_key=key,
            cert_registry=SimpleCertificateStore.from_certs([cert]),  # type: ignore[no-untyped-call]
        )


def sign(pdf: bytes, signer: DemoSigner, field: str = "DemoSignature") -> bytes:
    """A PDF with one cryptographic signature covering the whole file."""
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import signers

    writer = IncrementalPdfFileWriter(io.BytesIO(pdf), strict=False)
    meta = signers.PdfSignatureMetadata(field_name=field)
    out = signers.sign_pdf(writer, meta, signer=signer._pyhanko())
    return bytes(out.getvalue())


def modify_after_signing(signed: bytes, text: str = "Designation: Senior Manager") -> bytes:
    """Add page content in a later revision - a change the signature does not allow."""
    from pyhanko.pdf_utils import generic
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter

    writer = IncrementalPdfFileWriter(io.BytesIO(signed), strict=False)
    escaped = text.replace("(", "\\(").replace(")", "\\)")
    stream = generic.StreamObject(stream_data=f"BT 72 300 Td ({escaped}) Tj ET".encode())
    writer.add_stream_to_page(0, writer.add_object(stream))  # type: ignore[no-untyped-call]
    buf = io.BytesIO()
    writer.write(buf)  # type: ignore[no-untyped-call]
    return buf.getvalue()


def tamper(signed: bytes, find: bytes = b"Engineer", replace: bytes = b"Engineeq") -> bytes:
    """Change bytes inside the signed range (same length), so the signature no longer matches."""
    assert len(find) == len(replace) and find in signed
    return signed.replace(find, replace, 1)


def _stamp(page: Image.Image, x: int, y: int) -> None:
    d = ImageDraw.Draw(page)
    d.ellipse((x, y, x + 220, y + 220), outline="#1D4ED8", width=6)
    d.text((x + 40, y + 95), "SYNTHETIC SEAL", fill="#1D4ED8")
    for k in range(8):
        d.line((x + 20 + k * 22, y + 160, x + 40 + k * 22, y + 190), fill="#1D4ED8", width=3)


def _grain(img: Image.Image, sigma: float = 4.0, seed: int = 3) -> Image.Image:
    import numpy as np

    a = np.asarray(img, dtype=np.float64)
    a = a + np.random.default_rng(seed).normal(0, sigma, a.shape)
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def plain_scan(lines: list[str]) -> Image.Image:
    """A synthetic 'scanned' page with even sensor grain and one stamp."""
    page = render(lines)
    _stamp(page, 800, 1350)
    return _grain(page)


def copied_region_scan(lines: list[str]) -> Image.Image:
    """A stamp copied from one place on the page to another."""
    page = render(lines)
    _stamp(page, 120, 1300)
    page.paste(page.crop((100, 1280, 380, 1560)), (760, 1290))
    return _grain(page)


def pasted_patch_scan(lines: list[str], text: str = "Last Working Day: 31-12-2025") -> Image.Image:
    """A grainy scan with a noise-free patch pasted over one line."""
    page = _grain(render(lines))
    patch = Image.new("RGB", (460, 170), "#FBFAF6")
    ImageDraw.Draw(patch).text((10, 60), text, fill="#1F2933")
    page.paste(patch, (110, 640))
    return page
