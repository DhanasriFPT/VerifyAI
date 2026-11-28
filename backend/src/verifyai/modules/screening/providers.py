"""Phase 3 screening providers: file validation, malware-scan record, SHA-256 integrity and
duplicates, OCR reading quality, metadata and PDF structure.

Every provider works on bytes already in memory and returns structured findings. Nothing is sent
to any external service; optional local tools (ExifTool) are run as separate processes with fixed
arguments, no shell, the file on stdin and a timeout. Missing tools are reported as
NOT_AVAILABLE - never as a passed check.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import re
import shutil
import subprocess
from datetime import UTC, date, datetime, timedelta
from typing import Any

from verifyai.modules.documents.validation import (
    JPEG,
    PDF,
    PNG,
    UploadRejectedError,
    validate_upload,
)
from verifyai.modules.screening.domain import (
    CheckResult,
    CheckStatus,
    DocumentAnalysisProvider,
    Finding,
    ScreeningInput,
    Severity,
)

_EXT = {PDF: ".pdf", PNG: ".png", JPEG: ".jpg"}


def _version(module: str) -> str:
    try:
        from importlib.metadata import version

        return version(module)
    except Exception:
        return "unknown"


# --- 9.1 file validation ---------------------------------------------------------------------


class FileValidationProvider(DocumentAnalysisProvider):
    """Re-checks the stored file with the same rules as the upload (magic bytes, structure)."""

    name = "file_validation"

    def run(self, inp: ScreeningInput) -> CheckResult:
        try:
            validate_upload(
                f"file{_EXT.get(inp.content_type, '')}",
                inp.content_type,
                inp.data,
                max_bytes=max(inp.size_bytes, 1),
            )
        except UploadRejectedError as exc:
            return CheckResult(
                self.name,
                "VerifyAI validator",
                "1",
                CheckStatus.COMPLETED,
                "FILE_VALIDATION_FAILED",
                "The stored file no longer passes the upload checks.",
                findings=[
                    Finding(
                        "FILE_VALIDATION_FAILED",
                        Severity.MEDIUM,
                        "Stored file fails validation",
                        f"The file now fails the check '{exc.code}'.",
                        "Ask the candidate for the original file.",
                        "Magic-byte, MIME and structure checks",
                        "Checks file format only.",
                        {"check": exc.code},
                    )
                ],
            )
        return CheckResult(
            self.name,
            "VerifyAI validator",
            "1",
            CheckStatus.COMPLETED,
            "FILE_VALID",
            "File type confirmed from its content (not from the name or the browser), size and "
            "structure accepted.",
            facts={"detected_type": inp.content_type, "size_bytes": inp.size_bytes},
        )


# --- 9.2 malware scan ------------------------------------------------------------------------


class MalwareScanProvider(DocumentAnalysisProvider):
    """Reports the scan done at upload (only scanned files are stored)."""

    name = "malware_scan"

    def run(self, inp: ScreeningInput) -> CheckResult:
        facts = {
            "engine": inp.scan_engine,
            "scanned_at": inp.scanned_at.isoformat() if inp.scanned_at else None,
        }
        if inp.scan_engine.startswith("dev-"):
            return CheckResult(
                self.name,
                inp.scan_engine,
                "-",
                CheckStatus.NOT_AVAILABLE,
                "MALWARE_SCAN_NOT_AVAILABLE",
                "Only the development test scanner ran. It detects a standard test file, not "
                "malware. Configure ClamAV for real scanning.",
                facts=facts,
            )
        if inp.scan_status != "CLEAN":
            return CheckResult(
                self.name,
                inp.scan_engine,
                "-",
                CheckStatus.NOT_AVAILABLE,
                "MALWARE_SCAN_NOT_AVAILABLE",
                "No scan result is recorded for this file.",
                facts=facts,
            )
        tool, _, ver = inp.scan_engine.partition(" ")
        return CheckResult(
            self.name,
            tool or "ClamAV",
            ver or "-",
            CheckStatus.COMPLETED,
            "MALWARE_SCAN_CLEAN",
            f"No threat reported by {inp.scan_engine}.",
            facts=facts,
        )


# --- 9.3 SHA-256 ------------------------------------------------------------------------------


class FileHashProvider(DocumentAnalysisProvider):
    """Integrity of the stored file and exact-duplicate detection. A matching hash means the
    files are identical; it says nothing about authenticity."""

    name = "file_hash"

    def run(self, inp: ScreeningInput) -> CheckResult:
        digest = hashlib.sha256(inp.data).hexdigest()
        findings: list[Finding] = []
        limitation = (
            "A SHA-256 match shows two files are identical. It does not show either is authentic."
        )
        if digest != inp.stored_sha256:
            findings.append(
                Finding(
                    "STORED_FILE_CHANGED",
                    Severity.HIGH,
                    "Stored file differs from the uploaded file",
                    "The file in storage no longer matches the fingerprint recorded at upload.",
                    "Do not rely on this copy. Investigate storage integrity and ask for the "
                    "original.",
                    "SHA-256 comparison",
                    limitation,
                    {"recorded": inp.stored_sha256[:16] + "...", "computed": digest[:16] + "..."},
                )
            )
        # One finding per kind, however many copies exist (lists the first few references).
        same = [d for d in inp.duplicates if d.same_case]
        other = [d for d in inp.duplicates if not d.same_case]
        if same:
            labels = sorted({d.label for d in same})
            findings.append(
                Finding(
                    "DUPLICATE_FILE_IN_CASE",
                    Severity.LOW,
                    "Same file uploaded more than once",
                    "This exact file was also uploaded in this case as "
                    + ", ".join(f"'{x}'" for x in labels)
                    + ".",
                    "Check whether the candidate attached the same file by mistake.",
                    "SHA-256 comparison",
                    limitation,
                    {"other_documents": labels},
                )
            )
        if other:
            refs = sorted({d.case_reference for d in other})
            shown = ", ".join(refs[:5]) + (f" and {len(refs) - 5} more" if len(refs) > 5 else "")
            findings.append(
                Finding(
                    "SAME_FILE_IN_OTHER_CASE",
                    Severity.MEDIUM,
                    "Identical file in another case",
                    f"This exact file was also submitted in {len(refs)} other "
                    f"{'case' if len(refs) == 1 else 'cases'}: {shown}.",
                    "Compare the cases. It may be an upload mistake or the same document used "
                    "for more than one person.",
                    "SHA-256 comparison",
                    limitation,
                    {"other_cases": refs[:20], "case_count": len(refs)},
                )
            )
        code = (
            "STORED_FILE_CHANGED"
            if digest != inp.stored_sha256
            else ("DUPLICATE_DETECTED" if inp.duplicates else "HASH_MATCHES_UPLOAD")
        )
        return CheckResult(
            self.name,
            "hashlib",
            "sha256",
            CheckStatus.COMPLETED,
            code,
            "Fingerprint recomputed and compared with the value recorded at upload.",
            findings=findings,
            facts={"sha256": digest, "duplicates": len(inp.duplicates)},
        )


# --- 9.4 OCR ------------------------------------------------------------------------------------


class OCRProvider(DocumentAnalysisProvider):
    """Summarises the automated reading (OCR engine, text-reading confidence, quality). The
    confidence is about reading the text - never about authenticity."""

    name = "ocr"

    def run(self, inp: ScreeningInput) -> CheckResult:
        o = inp.ocr
        if o is None:
            return CheckResult(
                self.name,
                "-",
                "-",
                CheckStatus.SKIPPED,
                "OCR_NOT_RUN",
                "The document has not been read yet.",
            )
        facts = {
            "engine": o.get("ocr_engine"),
            "ocr_status": o.get("ocr_status"),
            "text_reading_confidence": o.get("ocr_confidence"),
            "page_count": o.get("page_count"),
            "quality": o.get("quality"),
            "language": o.get("ocr_language"),
        }
        engine = str(o.get("ocr_engine") or "-")
        tool, _, ver = engine.partition("/")
        if o.get("status") == "FAILED" or o.get("ocr_status") in ("FAILED", "UNSUPPORTED"):
            return CheckResult(
                self.name,
                tool,
                ver or "-",
                CheckStatus.COMPLETED,
                "OCR_FAILED",
                "The text could not be read automatically.",
                facts=facts,
            )
        quality = o.get("quality")
        findings: list[Finding] = []
        code = "OCR_COMPLETED"
        if quality == "UNREADABLE":
            code = "OCR_UNREADABLE"
        elif quality in ("LOW_QUALITY", "INCOMPLETE"):
            code = "OCR_LOW_QUALITY"
            findings.append(
                Finding(
                    "OCR_LOW_QUALITY",
                    Severity.INFORMATIONAL,
                    "Reading quality is limited",
                    "Part of the text was hard to read or pages appear to be missing, so extracted "
                    "values need careful checking against the original.",
                    "Compare the extracted values with the original document.",
                    f"OCR ({engine})",
                    "Text-reading confidence describes reading only, not authenticity.",
                    {"quality": quality, "text_reading_confidence": o.get("ocr_confidence")},
                )
            )
        return CheckResult(
            self.name,
            tool,
            ver or "-",
            CheckStatus.COMPLETED,
            code,
            f"Text read with {engine}.",
            findings=findings,
            facts=facts,
        )


# --- 9.6 metadata ------------------------------------------------------------------------------

# Image editors and online PDF editors. Office suites and scanners are not listed: producing a
# letter in a word processor or scanning it is normal.
EDITORS = re.compile(
    r"photoshop|lightroom|gimp|illustrator|inkscape|canva|paint\.net|pixelmator|affinity|"
    r"coreldraw|corel photo|pdfescape|sejda|smallpdf|ilovepdf|pdf-?xchange editor|"
    r"foxit phantom|nitro pro|pdfelement|pdf candy|pdffiller|dochub",
    re.IGNORECASE,
)
_PDF_DATE = re.compile(
    r"^D:(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?([Zz+-])?(\d{2})?'?(\d{2})?"
)
_EXIF_DATE = re.compile(
    r"^(\d{4}):(\d{2}):(\d{2})[ T](\d{2}):(\d{2}):(\d{2})(?:([+-])(\d{2}):(\d{2})|Z)?"
)


def parse_meta_date(raw: str | None) -> tuple[datetime | None, str | None]:
    """(datetime, timezone offset) from PDF ("D:20230105101500+05'30'") or EXIF/ExifTool
    ("2023:01:05 10:15:00+05:30") dates. Naive dates are treated as UTC."""
    if not raw:
        return None, None
    s = str(raw).strip()
    if m := _PDF_DATE.match(s):
        y, mo, d, h, mi, se = (
            int(m[i] or default)
            for i, default in zip(range(1, 7), ("0", "1", "1", "0", "0", "0"), strict=True)
        )
        tz = None
        if m[7] in ("+", "-") and m[8]:
            tz = f"{m[7]}{m[8]}:{m[9] or '00'}"
        elif m[7] in ("Z", "z"):
            tz = "+00:00"
    elif m := _EXIF_DATE.match(s):
        y, mo, d, h, mi, se = (int(m[i]) for i in range(1, 7))
        tz = f"{m[7]}{m[8]}:{m[9]}" if m[7] else ("+00:00" if s.endswith("Z") else None)
    else:
        return None, None
    try:
        dt = datetime(y, mo, d, h, mi, se, tzinfo=UTC)
    except ValueError:
        return None, None
    if tz:
        sign = 1 if tz[0] == "+" else -1
        dt = dt - sign * timedelta(hours=int(tz[1:3]), minutes=int(tz[4:6]))
    return dt, tz


def _pdf_metadata(data: bytes) -> dict[str, Any]:
    from pypdf import PdfReader

    info: dict[str, Any] = dict(PdfReader(io.BytesIO(data)).metadata or {})

    def get(key: str) -> str | None:
        value = info.get(key)
        return str(value) if value is not None else None

    return {
        "producer": get("/Producer"),
        "creator": get("/Creator"),
        "created_raw": get("/CreationDate"),
        "modified_raw": get("/ModDate"),
    }


def _image_metadata(data: bytes) -> dict[str, Any]:
    from PIL import Image

    with Image.open(io.BytesIO(data)) as img:
        exif = img.getexif()
        sub = exif.get_ifd(0x8769) if exif else {}
        info = img.info or {}
        offset = sub.get(36880) or sub.get(36881)
        created = sub.get(36867) or sub.get(36868) or info.get("Creation Time")
        return {
            "software": exif.get(305) or info.get("Software"),
            "created_raw": f"{created}{offset or ''}" if created else None,
            "modified_raw": f"{exif.get(306)}{offset or ''}" if exif.get(306) else None,
            "device": " ".join(str(x) for x in (exif.get(271), exif.get(272)) if x) or None,
        }


class ExifTool:
    """Optional local ExifTool (a separate program). Absent -> not used."""

    def __init__(self, path: str = "exiftool", timeout: float = 20) -> None:
        self.exe = shutil.which(path)
        self.timeout = timeout

    @property
    def available(self) -> bool:
        return self.exe is not None

    def version(self) -> str:
        if not self.exe:
            return "-"
        out = subprocess.run(  # noqa: S603 - fixed arguments, no shell
            [self.exe, "-ver"], capture_output=True, timeout=self.timeout, check=False
        )
        return out.stdout.decode(errors="replace").strip() or "unknown"

    def read(self, data: bytes) -> dict[str, Any]:
        assert self.exe is not None
        out = subprocess.run(  # noqa: S603 - fixed arguments, no shell, file on stdin
            [
                self.exe,
                "-j",
                "-",
                "-Software",
                "-Producer",
                "-Creator",
                "-CreatorTool",
                "-CreateDate",
                "-ModifyDate",
                "-DateTimeOriginal",
                "-Make",
                "-Model",
            ],
            input=data,
            capture_output=True,
            timeout=self.timeout,
            check=False,
        )
        rows = json.loads(out.stdout or b"[]")
        r = rows[0] if rows else {}
        return {
            "software": r.get("Software") or r.get("CreatorTool"),
            "producer": r.get("Producer"),
            "creator": r.get("Creator"),
            "created_raw": r.get("DateTimeOriginal") or r.get("CreateDate"),
            "modified_raw": r.get("ModifyDate"),
            "device": " ".join(str(r[k]) for k in ("Make", "Model") if r.get(k)) or None,
        }


class MetadataProvider(DocumentAnalysisProvider):
    """Editing-software and date indicators from file metadata. Metadata alone never makes a
    document suspicious: editing tools are used legitimately for scanning, compression,
    redaction, accessibility, rotation and conversion."""

    name = "metadata"
    LIMITS = (
        "Metadata can be missing, stripped or changed by ordinary software (scanning, conversion, "
        "compression). It is an indicator only and never establishes that a document was altered."
    )

    def __init__(self, exiftool: ExifTool | None = None) -> None:
        self.exiftool = exiftool or ExifTool()

    def run(self, inp: ScreeningInput) -> CheckResult:
        if self.exiftool.available:
            tool, ver = "ExifTool", self.exiftool.version()
            meta = self.exiftool.read(inp.data)
        elif inp.content_type == PDF:
            tool, ver = "pypdf", _version("pypdf")
            meta = _pdf_metadata(inp.data)
        else:
            tool, ver = "Pillow", _version("Pillow")
            meta = _image_metadata(inp.data)
        warnings = (
            []
            if self.exiftool.available
            else ["ExifTool is not installed; basic metadata read instead."]
        )
        created, created_tz = parse_meta_date(meta.get("created_raw"))
        modified, modified_tz = parse_meta_date(meta.get("modified_raw"))
        software = " / ".join(
            str(v) for v in (meta.get("software"), meta.get("producer"), meta.get("creator")) if v
        )
        facts = {
            "software": software or None,
            "device": meta.get("device"),
            "created": created.isoformat() if created else None,
            "modified": modified.isoformat() if modified else None,
        }
        findings: list[Finding] = []
        method = f"File metadata ({tool})"
        if not software and not created and not modified:
            findings.append(
                Finding(
                    "METADATA_MISSING",
                    Severity.INFORMATIONAL,
                    "No file metadata",
                    "The file carries no creation software or dates. Many tools remove metadata, "
                    "so this is common and not an indicator by itself.",
                    "No action needed on its own.",
                    method,
                    self.LIMITS,
                )
            )
        if software and (m := EDITORS.search(software)):
            findings.append(
                Finding(
                    "METADATA_EDITING_SOFTWARE_DETECTED",
                    Severity.LOW,
                    "Editing software in metadata",
                    f"The metadata names '{m.group(0)}', a program that can edit documents or "
                    "images. It is also used for legitimate scanning, cropping, compression "
                    "and redaction.",
                    "Compare the document with other evidence; ask the candidate how the file was "
                    "produced if other indicators exist.",
                    method,
                    self.LIMITS,
                    {"software": software[:200]},
                )
            )
        if created and modified and modified < created - timedelta(minutes=1):
            findings.append(
                Finding(
                    "METADATA_DATE_INCONSISTENCY",
                    Severity.LOW,
                    "Modified before created",
                    "The metadata says the file was modified before it was created.",
                    "Treat the dates with caution; compare with the issue date on the document.",
                    method,
                    self.LIMITS,
                    {
                        "created": created.date().isoformat(),
                        "modified": modified.date().isoformat(),
                    },
                )
            )
        today = datetime.now(UTC) + timedelta(days=1)
        if (created and created > today) or (modified and modified > today):
            findings.append(
                Finding(
                    "METADATA_DATE_INCONSISTENCY",
                    Severity.LOW,
                    "Metadata date in the future",
                    "A metadata date lies in the future, which ordinary software does not produce.",
                    "Treat the dates with caution.",
                    method,
                    self.LIMITS,
                )
            )
        if created_tz and modified_tz and created_tz != modified_tz:
            findings.append(
                Finding(
                    "METADATA_TIMEZONE_DIFFERS",
                    Severity.INFORMATIONAL,
                    "Different time zones",
                    "The creation and modification dates use different time zones. This often "
                    "happens when a file is opened on another computer.",
                    "No action needed on its own.",
                    method,
                    self.LIMITS,
                    {"created_tz": created_tz, "modified_tz": modified_tz},
                )
            )
        if inp.issue_date and created:
            try:
                issued = date.fromisoformat(inp.issue_date[:10])
            except ValueError:
                issued = None
            if issued and created.date() > issued + timedelta(days=30):
                findings.append(
                    Finding(
                        "METADATA_CREATED_AFTER_ISSUE_DATE",
                        Severity.LOW,
                        "File created well after the stated issue date",
                        f"The file was created on {created.date().isoformat()}, more than 30 days "
                        f"after the issue date on the document ({issued.isoformat()}). Re-issued "
                        "letters and later scans of an original also look like this.",
                        "Ask whether this is a scan or a re-issued copy of the original.",
                        method,
                        self.LIMITS,
                        {
                            "issue_date": issued.isoformat(),
                            "file_created": created.date().isoformat(),
                        },
                    )
                )
        codes = {f.code for f in findings}
        code = next(
            (
                c
                for c in (
                    "METADATA_DATE_INCONSISTENCY",
                    "METADATA_CREATED_AFTER_ISSUE_DATE",
                    "METADATA_EDITING_SOFTWARE_DETECTED",
                    "METADATA_MISSING",
                )
                if c in codes
            ),
            "METADATA_NO_INDICATOR",
        )
        if code == "METADATA_CREATED_AFTER_ISSUE_DATE":
            code = "METADATA_DATE_INCONSISTENCY"
        return CheckResult(
            self.name,
            tool,
            ver,
            CheckStatus.COMPLETED,
            code,
            "File metadata read and checked for editing software and dates.",
            findings=findings,
            facts=facts,
            warnings=warnings,
        )


# --- 9.5 PDF structure ---------------------------------------------------------------------------


class PDFAnalysisProvider(DocumentAnalysisProvider):
    """PDF structure with pypdf (BSD licence; PyMuPDF is not used because it is AGPL-licensed).
    An unsigned PDF is normal and never an indicator."""

    name = "pdf_structure"
    LIMITS = (
        "Structural facts only; they describe how the file was saved, not whether it is genuine."
    )

    def run(self, inp: ScreeningInput) -> CheckResult:
        if inp.content_type != PDF:
            return CheckResult(
                self.name,
                "pypdf",
                _version("pypdf"),
                CheckStatus.SKIPPED,
                "NOT_A_PDF",
                "Applies to PDF files only.",
            )
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(inp.data))
        pages = len(reader.pages)
        text_chars = images = annotations = 0
        for page in reader.pages[: inp.max_pages]:
            # An unreadable text layer or image list simply counts as zero.
            with contextlib.suppress(Exception):
                text_chars += len(page.extract_text() or "")
            with contextlib.suppress(Exception):
                images += len(page.images)
            annots = page.get("/Annots")
            annotations += len(annots.get_object()) if annots is not None else 0
        fields = reader.get_fields() or {}
        signature_fields = [n for n, f in fields.items() if f.get("/FT") == "/Sig"]
        signed = bool(signature_fields) or b"/ByteRange" in inp.data
        revisions = max(1, inp.data.count(b"%%EOF"))
        facts = {
            "page_count": pages,
            "text_characters": text_chars,
            "embedded_images": images,
            "encrypted": reader.is_encrypted,
            "form_fields": len(fields) - len(signature_fields),
            "annotations": annotations,
            "signature_present": signed,
            "revisions": revisions,
            "pdf_header": inp.data[:8].decode("latin-1", "replace").strip(),
        }
        method = "PDF structure (pypdf)"
        findings: list[Finding] = []
        if revisions > 1:
            findings.append(
                Finding(
                    "PDF_INCREMENTAL_UPDATES",
                    Severity.INFORMATIONAL,
                    "Saved more than once",
                    f"The PDF contains {revisions} saved revisions. This is normal after filling "
                    "forms, signing or annotating, and also happens when content is edited.",
                    "If other indicators exist, compare the document with the original.",
                    method,
                    self.LIMITS,
                    {"revisions": revisions},
                )
            )
        if facts["form_fields"]:
            findings.append(
                Finding(
                    "PDF_FORM_FIELDS_PRESENT",
                    Severity.INFORMATIONAL,
                    "Fillable form fields",
                    "The PDF has fillable fields, so some values could be typed into the file.",
                    "Check that typed values match the rest of the evidence.",
                    method,
                    self.LIMITS,
                    {"form_fields": facts["form_fields"]},
                )
            )
        if pages and text_chars == 0:
            findings.append(
                Finding(
                    "PDF_NO_TEXT_LAYER",
                    Severity.INFORMATIONAL,
                    "Scanned PDF (no text layer)",
                    "The PDF contains page images only; the text was read with OCR.",
                    "No action needed on its own.",
                    method,
                    self.LIMITS,
                )
            )
        code = (
            "DIGITAL_SIGNATURE_PRESENT_NOT_VALIDATED" if signed else "DIGITAL_SIGNATURE_NOT_PRESENT"
        )
        return CheckResult(
            self.name,
            "pypdf",
            _version("pypdf"),
            CheckStatus.COMPLETED,
            code,
            "PDF structure read: pages, text, images, forms, annotations, signatures and saved "
            "revisions.",
            findings=findings,
            facts=facts,
        )


def default_providers(
    trust_store_dir: str | None = None, forensics_max_pages: int = 3
) -> list[DocumentAnalysisProvider]:
    from verifyai.modules.screening.providers_advanced import (
        DigitalSignatureProvider,
        ImageForensicsProvider,
        load_trust_roots,
    )
    from verifyai.modules.screening.providers_phase5 import (
        QRCodeProvider,
        TemplateComparisonProvider,
    )

    return [
        FileValidationProvider(),
        MalwareScanProvider(),
        FileHashProvider(),
        OCRProvider(),
        MetadataProvider(),
        PDFAnalysisProvider(),
        DigitalSignatureProvider(load_trust_roots(trust_store_dir)),
        ImageForensicsProvider(forensics_max_pages),
        QRCodeProvider(),
        TemplateComparisonProvider(),
    ]
