"""Phase 4 screening providers: PDF digital signatures (pyHanko) and experimental image forensics.

Signatures are validated offline: only certificates in the locally configured trust store are
trusted, nothing is fetched (no OCSP/CRL/AIA requests) and no government or issuer service is
contacted. A scanned image of a handwritten signature is not a digital signature and is never
described as one. An unsigned document is normal.
"""

from __future__ import annotations

import io
import logging
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from verifyai.modules.documents.validation import JPEG, PDF, PNG
from verifyai.modules.screening import forensics
from verifyai.modules.screening.domain import (
    Artifact,
    CheckResult,
    CheckStatus,
    DocumentAnalysisProvider,
    Finding,
    ScreeningInput,
    Severity,
)
from verifyai.modules.screening.providers import _version

# pyHanko logs validation failures with certificate subject names (which can name a person).
for _noisy in ("pyhanko", "pyhanko_certvalidator", "pyhanko.sign", "asyncio"):
    logging.getLogger(_noisy).setLevel(logging.CRITICAL)

MAX_SIGNATURES = 5


@lru_cache(maxsize=4)
def load_trust_roots(directory: str | None) -> tuple[Any, ...]:
    """Certificates (.pem/.crt/.cer/.der) from the locally configured trust-store folder."""
    if not directory:
        return ()
    from asn1crypto import pem
    from asn1crypto import x509 as ax

    roots = []
    for path in sorted(Path(directory).glob("*")):
        if path.suffix.lower() not in (".pem", ".crt", ".cer", ".der"):
            continue
        data = path.read_bytes()
        if pem.detect(data):
            for _, _, der in pem.unarmor(data, multiple=True):
                roots.append(ax.Certificate.load(der))
        else:
            roots.append(ax.Certificate.load(data))
    return tuple(roots)


class DigitalSignatureProvider(DocumentAnalysisProvider):
    """Cryptographic PDF signatures: integrity, changes after signing, certificate validity
    period, trust (local store only) and timestamps."""

    name = "digital_signature"
    LIMITS = (
        "A valid signature shows the signed bytes are unchanged and were signed with a key whose "
        "certificate is in VerifyAI's local trust store. It does not show that the content is "
        "true, and no issuer or authority was contacted."
    )

    def __init__(self, trust_roots: tuple[Any, ...] = ()) -> None:
        self.trust_roots = trust_roots

    def run(self, inp: ScreeningInput) -> CheckResult:
        version = _version("pyHanko")
        if inp.content_type != PDF:
            return CheckResult(
                self.name,
                "pyHanko",
                version,
                CheckStatus.SKIPPED,
                "NOT_A_PDF",
                "Only PDF files can carry a cryptographic signature.",
            )
        from pyhanko.pdf_utils.reader import PdfFileReader
        from pyhanko.sign.validation import validate_pdf_signature
        from pyhanko_certvalidator import ValidationContext

        reader = PdfFileReader(io.BytesIO(inp.data), strict=False)
        sigs = list(reader.embedded_signatures)[:MAX_SIGNATURES]
        if not sigs:
            return CheckResult(
                self.name,
                "pyHanko",
                version,
                CheckStatus.COMPLETED,
                "DIGITAL_SIGNATURE_NOT_PRESENT",
                "No cryptographic signature in the file. This is normal for most documents.",
                facts={"signaturePresent": False},
            )
        findings: list[Finding] = []
        details: list[dict[str, Any]] = []
        worst = "DIGITAL_SIGNATURE_VALID"
        method = "Cryptographic signature validation (pyHanko, offline, local trust store)"
        for sig in sigs:
            vc = ValidationContext(trust_roots=list(self.trust_roots), allow_fetching=False)
            st = validate_pdf_signature(sig, vc)
            intact = bool(st.intact and st.valid)
            level = str(getattr(st.modification_level, "name", st.modification_level))
            coverage = str(getattr(st.coverage, "name", st.coverage))
            modified = level not in ("NONE",) or coverage not in ("ENTIRE_FILE",)
            illegal = not bool(getattr(st, "docmdp_ok", True))
            cert = st.signing_cert
            validity = cert["tbs_certificate"]["validity"] if cert is not None else None
            at = getattr(st, "signer_reported_dt", None) or datetime.now(UTC)
            cert_valid = bool(
                validity is not None
                and validity["not_before"].native <= at <= validity["not_after"].native
            )
            ts = getattr(st, "timestamp_validity", None)
            ts_valid = (
                None
                if ts is None
                else bool(getattr(ts, "intact", False) and getattr(ts, "valid", False))
            )
            props = {
                "field": sig.field_name,
                "signaturePresent": True,
                "cryptographicallyIntact": intact,
                "modifiedAfterSigning": modified and intact,
                "illegalModifications": illegal,
                "certificateValid": cert_valid,
                "certificateTrusted": bool(st.trusted),
                "timestampValid": ts_valid,
                "signingTime": at.isoformat(),
                "summary": st.summary(),
                "warnings": []
                if bool(st.trusted)
                else ["Signer certificate is not in the local trust store."],
            }
            details.append(props)
            if not intact:
                worst = "DIGITAL_SIGNATURE_INVALID"
                findings.append(
                    Finding(
                        "DIGITAL_SIGNATURE_INVALID",
                        Severity.HIGH,
                        "Signature does not match the file",
                        "The cryptographic signature does not match the signed bytes. The file was "
                        "changed after signing or the signature is damaged.",
                        "Ask for the original signed file; confirm with the issuer through an "
                        "authorised channel.",
                        method,
                        self.LIMITS,
                        {"signature_field": sig.field_name},
                    )
                )
            elif illegal:
                worst = "DIGITAL_SIGNATURE_INVALID"
                findings.append(
                    Finding(
                        "DIGITAL_SIGNATURE_MODIFIED_AFTER_SIGNING",
                        Severity.HIGH,
                        "Signed document was modified afterward",
                        "The signature itself is intact, but the document was changed in a later "
                        "revision in a way the signature does not allow.",
                        "Compare the signed revision with the current one; ask for the original.",
                        method,
                        self.LIMITS,
                        {"signature_field": sig.field_name, "change_level": level},
                    )
                )
            else:
                if modified:
                    findings.append(
                        Finding(
                            "DIGITAL_SIGNATURE_ALLOWED_CHANGES",
                            Severity.INFORMATIONAL,
                            "Permitted changes after signing",
                            "Content was added after signing that the signature allows (for "
                            "example "
                            "form filling, annotations or further signatures).",
                            "No action needed on its own.",
                            method,
                            self.LIMITS,
                            {"signature_field": sig.field_name, "change_level": level},
                        )
                    )
                if not st.trusted:
                    if worst == "DIGITAL_SIGNATURE_VALID":
                        worst = "DIGITAL_SIGNATURE_INTACT_NOT_TRUSTED"
                    findings.append(
                        Finding(
                            "DIGITAL_SIGNATURE_NOT_TRUSTED",
                            Severity.INFORMATIONAL,
                            "Signer not in the local trust store",
                            "The signature matches the file, but the signer's certificate is not "
                            "in "
                            "VerifyAI's local trust store, so who signed it is not confirmed.",
                            "If the issuer is known, an administrator can add its certificate to "
                            "the "
                            "local trust store.",
                            method,
                            self.LIMITS,
                            {"signature_field": sig.field_name},
                        )
                    )
                if not cert_valid:
                    findings.append(
                        Finding(
                            "DIGITAL_SIGNATURE_CERTIFICATE_PERIOD",
                            Severity.LOW,
                            "Signed outside the certificate's validity period",
                            "The signing time reported in the file is outside the certificate's "
                            "validity period.",
                            "Check the signing date with other evidence.",
                            method,
                            self.LIMITS,
                            {"signature_field": sig.field_name},
                        )
                    )
        return CheckResult(
            self.name,
            "pyHanko",
            version,
            CheckStatus.COMPLETED,
            worst,
            f"{len(sigs)} cryptographic signature(s) validated offline.",
            findings=findings,
            facts={
                "signaturePresent": True,
                "signatures": details,
                "trust_store_certificates": len(self.trust_roots),
            },
        )


# --- image forensics -----------------------------------------------------------------------------


def _pages(inp: ScreeningInput, max_pages: int) -> tuple[list[Any], str]:
    """Raster pages to examine, or ([], reason) when pixel forensics does not apply."""
    from PIL import Image, ImageOps

    if inp.content_type in (PNG, JPEG):
        with Image.open(io.BytesIO(inp.data)) as img:
            return [ImageOps.exif_transpose(img).convert("RGB")], ""
    if inp.content_type != PDF:
        return [], "Unsupported file type."
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(inp.data))
    text = sum(len(p.extract_text() or "") for p in reader.pages[:max_pages])
    if text > 0:
        return [], "Digital PDF with a text layer; pixel forensics applies to scans and photos."
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(inp.data)
    out = []
    for i, page in enumerate(reader.pages[:max_pages]):
        # A scanner stores each page as one picture: examine its own pixels, because resampling
        # while rendering blurs exactly the fine detail these checks look at.
        pictures = [im.image for im in page.images if im.image is not None]
        largest = max(pictures, key=lambda im: im.width * im.height, default=None)
        if largest is not None and largest.width * largest.height >= 250_000:
            out.append(largest.convert("RGB"))
        else:
            out.append(pdf[i].render(scale=1.4).to_pil().convert("RGB"))
    return out, ""


class ImageForensicsProvider(DocumentAnalysisProvider):
    """Experimental, local pixel screening of scans and photos (NumPy + Pillow)."""

    name = "image_forensics"
    LIMITS = (
        "Experimental automated screening. Repeated logos, stamps and form layouts, scanning, "
        "compression and photo editing for legibility can produce the same signals. It never "
        "shows that a document was altered. Resolution, edge and text-boundary analysis are not "
        "performed; error-level analysis is shown as a visual aid only."
    )

    def __init__(self, max_pages: int = 3) -> None:
        self.max_pages = max_pages

    def run(self, inp: ScreeningInput) -> CheckResult:
        tool, version = "VerifyAI forensics (NumPy, Pillow)", f"numpy {_version('numpy')}"
        pages, reason = _pages(inp, self.max_pages)
        if not pages:
            return CheckResult(
                self.name, tool, version, CheckStatus.SKIPPED, "FORENSICS_NOT_APPLICABLE", reason
            )
        findings: list[Finding] = []
        artifacts: list[Artifact] = []
        method = "Block-similarity and noise-level screening"
        for page_no, raw in enumerate(pages, start=1):
            img = forensics.prepare(raw)
            indicators = forensics.copy_move(img) + forensics.noise_inconsistency(img)
            for ind in indicators:
                if ind.kind == "COPY_MOVE":
                    findings.append(
                        Finding(
                            "FORENSIC_DUPLICATED_REGION",
                            Severity.LOW,
                            "Possible copied region",
                            "Two areas of the page are nearly identical at one offset. Copying "
                            "part "
                            "of an image produces this; so does a logo or stamp printed twice.",
                            "Look at both marked areas on the original and decide whether the "
                            "repetition is expected.",
                            method,
                            self.LIMITS,
                            {**ind.details, "copy_region": ind.regions[1].as_dict()},
                            page=page_no,
                            region=ind.regions[0].as_dict(),
                        )
                    )
                else:
                    findings.append(
                        Finding(
                            "FORENSIC_NOISE_INCONSISTENCY",
                            Severity.LOW,
                            "Area with a different noise level",
                            "A plain area of the page has much less (or more) fine-grain noise "
                            "than "
                            "the rest of the scan, which can happen when content is pasted in. "
                            "Cleaning or retouching for legibility also does this.",
                            "Look at the marked area on the original.",
                            method,
                            self.LIMITS,
                            dict(ind.details),
                            page=page_no,
                            region=ind.regions[0].as_dict(),
                        )
                    )
            if indicators:
                artifacts.append(
                    Artifact(
                        f"overlay-page-{page_no}",
                        "REGION_OVERLAY",
                        page_no,
                        forensics.overlay(img, indicators),
                    )
                )
            if inp.content_type == JPEG:
                artifacts.append(
                    Artifact(
                        f"ela-page-{page_no}", "ELA_HEATMAP", page_no, forensics.ela_heatmap(img)
                    )
                )
        code = "FORENSICS_INDICATORS_FOUND" if findings else "FORENSICS_NO_INDICATOR"
        return CheckResult(
            self.name,
            tool,
            version,
            CheckStatus.COMPLETED,
            code,
            f"{len(pages)} page image(s) screened for copied regions and noise differences.",
            findings=findings,
            artifacts=artifacts,
            facts={"pages_examined": len(pages), "ela_visual": inp.content_type == JPEG},
        )
