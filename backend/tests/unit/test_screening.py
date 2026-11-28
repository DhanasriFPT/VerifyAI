"""Document screening providers and overall result (local, synthetic files only)."""

from __future__ import annotations

import hashlib
import io
import socket
import subprocess
from datetime import UTC, datetime
from typing import Any

import pytest
from PIL import Image

from verifyai.demo.synthetic_pdf import synthetic_pdf
from verifyai.modules.screening.domain import (
    CheckResult,
    CheckStatus,
    Duplicate,
    Finding,
    ScreeningInput,
    ScreeningResult,
    Severity,
    overall_result,
)
from verifyai.modules.screening.providers import (
    ExifTool,
    FileHashProvider,
    FileValidationProvider,
    MalwareScanProvider,
    MetadataProvider,
    OCRProvider,
    PDFAnalysisProvider,
    default_providers,
    parse_meta_date,
)

PDF = "application/pdf"


def _inp(data: bytes, content_type: str = PDF, **kw: Any) -> ScreeningInput:
    base: dict[str, Any] = {
        "data": data, "content_type": content_type, "filename": "synthetic.pdf",
        "document_type": "EXPERIENCE_LETTER", "stored_sha256": hashlib.sha256(data).hexdigest(),
        "size_bytes": len(data), "scan_status": "CLEAN", "scan_engine": "dev-signature-scanner/1",
        "scanned_at": datetime(2026, 11, 20, tzinfo=UTC),
    }  # fmt: skip
    base.update(kw)
    return ScreeningInput(**base)


def _meta(data: bytes, content_type: str = PDF, **kw: Any) -> CheckResult:
    return MetadataProvider(ExifTool(path="definitely-not-installed-exiftool")).safe_run(
        _inp(data, content_type, **kw)
    )


def _codes(r: CheckResult) -> dict[str, Severity]:
    return {f.code: f.severity for f in r.findings}


PLAIN = synthetic_pdf([["Experience Certificate", "Employee Name: Synthetic Person"]])


# --- overall result ---------------------------------------------------------------------------


def _check(
    *severities: Severity, status: CheckStatus = CheckStatus.COMPLETED, code: str = "X"
) -> CheckResult:
    findings = [Finding("F", s, "t", "e", "a", "m", "l") for s in severities]
    return CheckResult("p", "t", "1", status, code, "s", findings=findings)


@pytest.mark.parametrize(
    ("severities", "expected"),
    [
        ((), ScreeningResult.NO_SUSPICIOUS_INDICATORS_DETECTED),
        ((Severity.INFORMATIONAL,), ScreeningResult.NO_SUSPICIOUS_INDICATORS_DETECTED),
        ((Severity.INFORMATIONAL, Severity.LOW), ScreeningResult.MANUAL_REVIEW_REQUIRED),
        ((Severity.MEDIUM,), ScreeningResult.SUSPICIOUS_INDICATORS_DETECTED),
        ((Severity.HIGH,), ScreeningResult.SUSPICIOUS_INDICATORS_DETECTED),
    ],
)
def test_overall_result_follows_the_worst_severity(
    severities: tuple[Severity, ...], expected: ScreeningResult
) -> None:
    assert overall_result([_check(*severities)]) == expected


def test_overall_result_without_any_completed_check_is_not_available() -> None:
    assert (
        overall_result([_check(status=CheckStatus.NOT_AVAILABLE)])
        == ScreeningResult.ANALYSIS_NOT_AVAILABLE
    )


def test_unreadable_document_gives_insufficient_evidence() -> None:
    assert overall_result([_check(code="OCR_UNREADABLE")]) == ScreeningResult.INSUFFICIENT_EVIDENCE


# --- file validation, malware, hash -----------------------------------------------------------


def test_file_validation_passes_stored_file_and_flags_damage() -> None:
    assert FileValidationProvider().safe_run(_inp(PLAIN)).result_code == "FILE_VALID"
    broken = FileValidationProvider().safe_run(_inp(PLAIN[:-40]))  # truncated: no %%EOF
    assert broken.result_code == "FILE_VALIDATION_FAILED"
    assert _codes(broken) == {"FILE_VALIDATION_FAILED": Severity.MEDIUM}


def test_development_scanner_is_reported_as_not_available_never_clean() -> None:
    r = MalwareScanProvider().safe_run(_inp(PLAIN))
    assert (r.status, r.result_code) == (CheckStatus.NOT_AVAILABLE, "MALWARE_SCAN_NOT_AVAILABLE")
    real = MalwareScanProvider().safe_run(_inp(PLAIN, scan_engine="ClamAV 1.4.1 sigs 27470 (x)"))
    assert (real.status, real.result_code, real.tool) == (
        CheckStatus.COMPLETED,
        "MALWARE_SCAN_CLEAN",
        "ClamAV",
    )


def test_hash_integrity_and_duplicates() -> None:
    ok = FileHashProvider().safe_run(_inp(PLAIN))
    assert ok.result_code == "HASH_MATCHES_UPLOAD" and not ok.findings
    changed = FileHashProvider().safe_run(_inp(PLAIN, stored_sha256="0" * 64))
    assert _codes(changed) == {"STORED_FILE_CHANGED": Severity.HIGH}
    dupes = (
        Duplicate("d2", "c1", "BGV-1", "Payslip", True),
        Duplicate("d3", "c2", "BGV-2", "Payslip", False),
    )
    r = FileHashProvider().safe_run(_inp(PLAIN, duplicates=dupes))
    assert _codes(r) == {
        "DUPLICATE_FILE_IN_CASE": Severity.LOW,
        "SAME_FILE_IN_OTHER_CASE": Severity.MEDIUM,
    }
    assert all("does not show either is authentic" in f.limitations for f in r.findings)


# --- OCR ---------------------------------------------------------------------------------------


def test_ocr_reports_reading_confidence_not_authenticity() -> None:
    assert OCRProvider().safe_run(_inp(PLAIN)).status == CheckStatus.SKIPPED
    ocr = {
        "status": "COMPLETED",
        "quality": "LOW_QUALITY",
        "ocr_engine": "rapidocr/3",
        "ocr_status": "OK",
        "ocr_confidence": 0.61,
        "page_count": 1,
        "ocr_language": "en",
    }
    r = OCRProvider().safe_run(_inp(PLAIN, ocr=ocr))
    assert r.result_code == "OCR_LOW_QUALITY" and "text_reading_confidence" in r.facts
    assert "authenticity" not in r.facts and "confidence" not in r.facts
    assert "not authenticity" in r.findings[0].limitations
    failed = OCRProvider().safe_run(_inp(PLAIN, ocr={**ocr, "status": "FAILED"}))
    assert failed.result_code == "OCR_FAILED"


# --- metadata -----------------------------------------------------------------------------------


def test_missing_metadata_is_informational_only() -> None:
    r = _meta(PLAIN)
    assert r.result_code == "METADATA_MISSING"
    assert _codes(r) == {"METADATA_MISSING": Severity.INFORMATIONAL}
    assert overall_result([r]) == ScreeningResult.NO_SUSPICIOUS_INDICATORS_DETECTED
    assert r.warnings  # says ExifTool is not installed rather than pretending


def test_editing_software_alone_is_low_severity() -> None:
    data = synthetic_pdf([["Letter"]], info={"Producer": "Adobe Photoshop 25.1"})
    r = _meta(data)
    assert r.result_code == "METADATA_EDITING_SOFTWARE_DETECTED"
    assert _codes(r) == {"METADATA_EDITING_SOFTWARE_DETECTED": Severity.LOW}
    assert overall_result([r]) == ScreeningResult.MANUAL_REVIEW_REQUIRED  # never "suspicious" alone


def test_office_software_is_not_flagged() -> None:
    data = synthetic_pdf([["Letter"]], info={"Producer": "Microsoft Word for Microsoft 365",
                                             "CreationDate": "D:20240105101500Z"})  # fmt: skip
    assert _meta(data).result_code == "METADATA_NO_INDICATOR"


def test_date_indicators() -> None:
    data = synthetic_pdf([["Letter"]], info={
        "CreationDate": "D:20240105101500+05'30'", "ModDate": "D:20231201090000Z",
    })  # fmt: skip
    r = _meta(data, issue_date="2023-06-30")
    codes = _codes(r)
    assert codes["METADATA_DATE_INCONSISTENCY"] == Severity.LOW  # modified before created
    assert codes["METADATA_CREATED_AFTER_ISSUE_DATE"] == Severity.LOW  # caveat: re-issue / scan
    assert codes["METADATA_TIMEZONE_DIFFERS"] == Severity.INFORMATIONAL
    assert r.result_code == "METADATA_DATE_INCONSISTENCY"
    assert all(f.severity in (Severity.INFORMATIONAL, Severity.LOW) for f in r.findings)


def test_image_metadata_with_pillow() -> None:
    img = Image.new("RGB", (40, 40), "white")
    exif = Image.Exif()
    exif[305] = "GIMP 2.10.36"
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif)
    r = _meta(buf.getvalue(), "image/jpeg")
    assert (r.tool, r.result_code) == ("Pillow", "METADATA_EDITING_SOFTWARE_DETECTED")


def test_exiftool_is_used_when_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_run(args: list[str], **kw: Any) -> subprocess.CompletedProcess[bytes]:
        calls.append(args)
        out = (
            b"13.10"
            if args[1] == "-ver"
            else b'[{"Software": "Canva", "CreateDate": "2024:01:05 10:00:00"}]'
        )
        assert kw.get("shell") is not True and kw.get("timeout")
        return subprocess.CompletedProcess(args, 0, out, b"")

    monkeypatch.setattr(
        "verifyai.modules.screening.providers.shutil.which", lambda p: "C:/tools/exiftool.exe"
    )
    monkeypatch.setattr("verifyai.modules.screening.providers.subprocess.run", fake_run)
    r = MetadataProvider(ExifTool()).safe_run(_inp(PLAIN))
    assert (r.tool, r.tool_version, r.result_code) == (
        "ExifTool",
        "13.10",
        "METADATA_EDITING_SOFTWARE_DETECTED",
    )
    assert calls[1][-1] != "" and "-" in calls[1]  # the file goes to stdin, never a temp path


def test_parse_meta_date_formats() -> None:
    dt, tz = parse_meta_date("D:20240105101500+05'30'")
    assert dt == datetime(2024, 1, 5, 4, 45, tzinfo=UTC) and tz == "+05:30"
    assert parse_meta_date("2024:01:05 10:15:00")[0] == datetime(2024, 1, 5, 10, 15, tzinfo=UTC)
    assert parse_meta_date("not a date") == (None, None)


# --- PDF structure -----------------------------------------------------------------------------


def test_unsigned_pdf_is_not_an_indicator() -> None:
    r = PDFAnalysisProvider().safe_run(_inp(PLAIN))
    assert r.result_code == "DIGITAL_SIGNATURE_NOT_PRESENT"
    assert r.findings == [] and r.facts["page_count"] == 1 and r.facts["revisions"] == 1
    assert overall_result([r]) == ScreeningResult.NO_SUSPICIOUS_INDICATORS_DETECTED


def test_pdf_revisions_and_signature_presence() -> None:
    saved_twice = synthetic_pdf([["Letter"]], info={"Producer": "Synthetic"}, revisions=3)
    r = PDFAnalysisProvider().safe_run(_inp(saved_twice))
    assert (
        _codes(r) == {"PDF_INCREMENTAL_UPDATES": Severity.INFORMATIONAL}
        and r.facts["revisions"] == 3
    )
    # A structurally valid synthetic file carrying a signature byte-range marker.
    signed = synthetic_pdf([["Letter", "/ByteRange [0 1 2 3]"]])
    assert (
        PDFAnalysisProvider().safe_run(_inp(signed)).result_code
        == "DIGITAL_SIGNATURE_PRESENT_NOT_VALIDATED"
    )
    assert (
        PDFAnalysisProvider().safe_run(_inp(b"\x89PNG", "image/png")).status == CheckStatus.SKIPPED
    )


# --- boundaries ---------------------------------------------------------------------------------


def test_providers_make_no_network_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*a: Any, **k: Any) -> None:
        raise AssertionError("screening must not open network connections")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    data = synthetic_pdf([["Letter"]], info={"Producer": "Adobe Photoshop"}, revisions=2)
    results = [p.safe_run(_inp(data)) for p in default_providers()]
    assert all(r.status != CheckStatus.FAILED for r in results), [
        (r.provider, r.errors) for r in results
    ]


def test_a_broken_provider_becomes_a_failed_check() -> None:
    class Boom(MetadataProvider):
        def run(self, inp: ScreeningInput) -> CheckResult:
            raise RuntimeError("boom")

    r = Boom().safe_run(_inp(PLAIN))
    assert r.status == CheckStatus.FAILED and r.errors == ["RuntimeError"]


def test_no_result_or_code_claims_a_conclusion() -> None:
    import re

    forbidden = re.compile(
        r"\b(ORIGINAL|AUTHENTIC|GENUINE|VERIFIED|FAKE|FRAUD\w*|PASSED|FAILED_CHECK)\b"
    )
    data = synthetic_pdf([["Letter"]], info={"Producer": "Adobe Photoshop"}, revisions=2)
    for r in (p.safe_run(_inp(data)) for p in default_providers()):
        assert not forbidden.search(r.result_code)
        assert all(not forbidden.search(f.code) for f in r.findings)
    assert not any(forbidden.search(v.value) for v in ScreeningResult)


def test_tesseract_engine_runs_locally_without_a_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    from verifyai.modules.intelligence import ocr

    tsv = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        "5\t1\t1\t1\t1\t1\t10\t10\t80\t20\t91\tDesignation:\n"
        "5\t1\t1\t1\t1\t2\t100\t10\t90\t20\t88\tAnalyst\n"
    )
    calls: list[dict[str, Any]] = []

    def fake_run(args: list[str], **kw: Any) -> subprocess.CompletedProcess[bytes]:
        calls.append({"args": args, **kw})
        out = b"tesseract 5.4.0" if args[1] == "--version" else tsv.encode()
        return subprocess.CompletedProcess(args, 0, out, b"")

    monkeypatch.setattr("shutil.which", lambda p: "C:/tools/tesseract.exe")
    monkeypatch.setattr(subprocess, "run", fake_run)
    engine = ocr.TesseractOcrEngine()
    assert engine.name == "tesseract/5.4.0"
    page = engine.read_image(Image.new("RGB", (200, 40), "white"))
    assert page.lines[0].text == "Designation: Analyst" and 0.85 < page.confidence < 0.92
    read = calls[-1]
    assert read["args"][1:3] == ["stdin", "stdout"] and read["input"].startswith(b"\x89PNG")
    assert read.get("shell") is not True and read["timeout"]


def test_tesseract_missing_is_reported_clearly(monkeypatch: pytest.MonkeyPatch) -> None:
    from verifyai.modules.intelligence import ocr

    monkeypatch.setattr("shutil.which", lambda p: None)
    with pytest.raises(RuntimeError, match="not installed"):
        ocr.TesseractOcrEngine()


def test_many_copies_give_one_finding_per_kind() -> None:
    dupes = tuple(Duplicate(f"d{i}", f"c{i}", f"BGV-{i:03d}", "Payslip", False) for i in range(12))
    r = FileHashProvider().safe_run(_inp(PLAIN, duplicates=dupes))
    assert [f.code for f in r.findings] == ["SAME_FILE_IN_OTHER_CASE"]
    assert r.findings[0].evidence["case_count"] == 12
    assert "and 7 more" in r.findings[0].explanation
