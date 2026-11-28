"""Phase 4 screening: offline digital-signature validation and experimental image forensics.

Synthetic files only: a throw-away self-signed demo certificate and generated page images.
"""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from tests.unit.test_screening import _inp
from verifyai.demo.synthetic_image import render, to_jpeg, to_png, to_scanned_pdf
from verifyai.demo.synthetic_pdf import synthetic_pdf
from verifyai.demo.synthetic_signed import (
    DemoSigner,
    copied_region_scan,
    modify_after_signing,
    pasted_patch_scan,
    plain_scan,
    sign,
    tamper,
)
from verifyai.modules.screening import forensics
from verifyai.modules.screening.domain import CheckStatus, Severity
from verifyai.modules.screening.providers import default_providers
from verifyai.modules.screening.providers_advanced import (
    DigitalSignatureProvider,
    ImageForensicsProvider,
    load_trust_roots,
)

LETTER = synthetic_pdf([["Experience Certificate", "Designation: QA Engineer"]])
LINES = [
    "Northwind Analytics Pvt Ltd", "Experience Certificate", "Employee Name: Synthetic Person",
    "Designation: Data Analyst", "Date of Joining: 02-08-2021", "Last Working Day: 31-03-2025",
]  # fmt: skip


@pytest.fixture(scope="module")
def signer() -> DemoSigner:
    return DemoSigner.create()


@pytest.fixture(scope="module")
def signed(signer: DemoSigner) -> bytes:
    return sign(LETTER, signer)


@pytest.fixture(scope="module")
def trust_dir(signer: DemoSigner, tmp_path_factory: pytest.TempPathFactory) -> str:
    d = tmp_path_factory.mktemp("trust")
    (d / "demo-signer.pem").write_bytes(signer.cert_pem)
    (d / "readme.txt").write_text("not a certificate")
    return str(d)


def _sig(data: bytes, trust_dir: str | None = None) -> Any:
    return DigitalSignatureProvider(load_trust_roots(trust_dir)).safe_run(_inp(data))


# --- digital signatures --------------------------------------------------------------------------


def test_trust_store_loads_only_certificates(trust_dir: str) -> None:
    assert len(load_trust_roots(trust_dir)) == 1
    assert load_trust_roots(None) == ()


def test_unsigned_pdf_is_normal_not_an_indicator() -> None:
    r = _sig(LETTER)
    assert r.status == CheckStatus.COMPLETED
    assert r.result_code == "DIGITAL_SIGNATURE_NOT_PRESENT" and not r.findings
    assert r.facts == {"signaturePresent": False}


def test_signature_from_trusted_certificate_is_valid(signed: bytes, trust_dir: str) -> None:
    r = _sig(signed, trust_dir)
    assert r.result_code == "DIGITAL_SIGNATURE_VALID" and not r.findings
    s = r.facts["signatures"][0]
    assert s["cryptographicallyIntact"] and s["certificateTrusted"] and s["certificateValid"]
    assert not s["modifiedAfterSigning"] and not s["illegalModifications"]


def test_intact_signature_outside_trust_store_is_informational(signed: bytes) -> None:
    r = _sig(signed)
    assert r.result_code == "DIGITAL_SIGNATURE_INTACT_NOT_TRUSTED"
    assert {f.code: f.severity for f in r.findings} == {
        "DIGITAL_SIGNATURE_NOT_TRUSTED": Severity.INFORMATIONAL
    }
    assert r.facts["signatures"][0]["warnings"]


def test_change_after_signing_is_high(signed: bytes, trust_dir: str) -> None:
    r = _sig(modify_after_signing(signed), trust_dir)
    assert r.result_code == "DIGITAL_SIGNATURE_INVALID"
    f = r.findings[0]
    assert f.code == "DIGITAL_SIGNATURE_MODIFIED_AFTER_SIGNING" and f.severity == Severity.HIGH
    assert r.facts["signatures"][0]["illegalModifications"]


def test_damaged_signed_bytes_are_invalid(signed: bytes, trust_dir: str) -> None:
    r = _sig(tamper(signed), trust_dir)
    assert r.result_code == "DIGITAL_SIGNATURE_INVALID"
    assert [(f.code, f.severity) for f in r.findings] == [
        ("DIGITAL_SIGNATURE_INVALID", Severity.HIGH)
    ]
    assert r.facts["signatures"][0]["cryptographicallyIntact"] is False


def test_images_have_no_digital_signature_check() -> None:
    r = DigitalSignatureProvider().safe_run(_inp(to_png(render(["x"])), "image/png"))
    assert r.status == CheckStatus.SKIPPED and r.result_code == "NOT_A_PDF"


def test_signature_validation_never_fetches(
    signed: bytes, trust_dir: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import socket

    def refuse(*a: object, **k: object) -> None:
        raise AssertionError("network access attempted")

    # Any OCSP/CRL/AIA fetch needs a host-name lookup. (Local socket pairs used internally by
    # the asyncio event loop connect by address and are not network access.)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    assert _sig(signed).status == CheckStatus.COMPLETED
    assert _sig(signed, trust_dir).result_code == "DIGITAL_SIGNATURE_VALID"


# --- image forensics -----------------------------------------------------------------------------


def _forensics(data: bytes, content_type: str) -> Any:
    return ImageForensicsProvider().safe_run(_inp(data, content_type, filename="scan"))


def test_text_pdf_is_not_pixel_screened() -> None:
    r = _forensics(LETTER, "application/pdf")
    assert r.status == CheckStatus.SKIPPED and r.result_code == "FORENSICS_NOT_APPLICABLE"


@pytest.mark.parametrize("content_type", ["image/png", "image/jpeg"])
def test_plain_scan_has_no_indicator(content_type: str) -> None:
    img = plain_scan(LINES)
    data = to_png(img) if content_type == "image/png" else to_jpeg(img, 90)
    r = _forensics(data, content_type)
    assert r.result_code == "FORENSICS_NO_INDICATOR" and not r.findings
    # Error-level analysis is a visual aid for JPEGs only, never a finding.
    expected = ["ELA_HEATMAP"] if content_type == "image/jpeg" else []
    assert [a.kind for a in r.artifacts] == expected


def test_copied_stamp_is_marked_with_both_regions() -> None:
    r = _forensics(to_png(copied_region_scan(LINES)), "image/png")
    f = next(f for f in r.findings if f.code == "FORENSIC_DUPLICATED_REGION")
    assert f.severity == Severity.LOW and f.page == 1 and f.region and f.evidence["copy_region"]
    assert r.result_code == "FORENSICS_INDICATORS_FOUND"
    assert [a.kind for a in r.artifacts] == ["REGION_OVERLAY"]


def test_pasted_clean_patch_is_marked() -> None:
    r = _forensics(to_png(pasted_patch_scan(LINES)), "image/png")
    assert [f.code for f in r.findings] == ["FORENSIC_NOISE_INCONSISTENCY"]
    assert r.findings[0].severity == Severity.LOW


def test_scanned_pdf_pages_are_rendered_and_screened() -> None:
    r = _forensics(to_scanned_pdf([copied_region_scan(LINES)]), "application/pdf")
    assert r.status == CheckStatus.COMPLETED and r.facts["pages_examined"] == 1
    assert any(f.code == "FORENSIC_DUPLICATED_REGION" for f in r.findings)


def test_visuals_carry_the_mandatory_label() -> None:
    r = _forensics(to_jpeg(copied_region_scan(LINES), 90), "image/jpeg")
    assert {a.kind for a in r.artifacts} == {"REGION_OVERLAY", "ELA_HEATMAP"}
    for a in r.artifacts:
        with Image.open(io.BytesIO(a.data)) as img:
            assert img.format == "PNG"
            assert img.info["Description"] == forensics.OVERLAY_LABEL
    assert "Human interpretation is required" in forensics.OVERLAY_LABEL


def test_forensic_wording_never_states_a_conclusion() -> None:
    r = _forensics(to_png(copied_region_scan(LINES)), "image/png")
    text = " ".join(
        [r.summary, ImageForensicsProvider.LIMITS, DigitalSignatureProvider.LIMITS]
        + [f"{f.title} {f.explanation} {f.recommended_action}" for f in r.findings]
    ).lower()
    verdict = re.compile(r"\b(authentic|genuine|verified|fake|fraud\w*|passed|failed)\b")
    assert not verdict.search(text), verdict.search(text)


def test_default_providers_include_phase4_checks(trust_dir: str) -> None:
    names = [p.name for p in default_providers(trust_dir, 2)]
    assert {"digital_signature", "image_forensics"} <= set(names)


def test_forensics_page_limit() -> None:
    pages = [plain_scan(LINES)] * 3
    r = ImageForensicsProvider(max_pages=2).safe_run(_inp(to_scanned_pdf(pages), "application/pdf"))
    assert r.facts["pages_examined"] == 2


def test_demo_signer_is_reused(tmp_path: Path) -> None:
    a = DemoSigner.load_or_create(tmp_path)
    b = DemoSigner.load_or_create(tmp_path)
    assert a == b and b"BEGIN CERTIFICATE" in a.cert_pem


def test_a_large_clean_patch_is_still_marked() -> None:
    # Regression: the patch's own blocks must not make the page count as "uneven noise".
    page = pasted_patch_scan(LINES, text="Year of Passing: 2020")
    r = _forensics(to_png(page), "image/png")
    assert [f.code for f in r.findings] == ["FORENSIC_NOISE_INCONSISTENCY"]
