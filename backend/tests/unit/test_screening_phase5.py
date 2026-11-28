"""Phase 5: local QR/barcode decoding, reference-template comparison and cross-document rule
assessment. Synthetic data only (the fictional "Northwind Analytics (SYNTHETIC)" issuer)."""

from __future__ import annotations

import io
import re
import socket
from typing import Any

import pytest
from PIL import Image

from tests.unit.test_screening import _inp
from verifyai.demo import synthetic_templates as st
from verifyai.demo.synthetic_image import to_jpeg, to_png
from verifyai.modules.discrepancies.enrichment import Action, assess
from verifyai.modules.discrepancies.rules import (
    DiscrepancyCode,
    EvidenceRef,
    EvidenceSource,
    Finding,
    Impact,
    SubjectType,
)
from verifyai.modules.screening import codes, pages
from verifyai.modules.screening.domain import CheckStatus, Severity, TemplateRef
from verifyai.modules.screening.providers import default_providers
from verifyai.modules.screening.providers_phase5 import QRCodeProvider, TemplateComparisonProvider
from verifyai.modules.screening.statements import QR_DECODED_STATEMENT
from verifyai.modules.screening.template_compare import TEMPLATE_LABEL
from verifyai.modules.templates.service import analyze_sample

PDF = "application/pdf"
NAME, EMP_ID = "Synthetic Person", "NW-4410"
LINES = st.experience_lines(NAME, EMP_ID, "Data Analyst", "02-08-2021", "31-03-2025")
FIELDS = {"candidateName": NAME, "employeeId": EMP_ID, "employerName": st.ISSUER}
GOOD_QR = st.qr_payload(NAME, EMP_ID)


@pytest.fixture(scope="module")
def template() -> TemplateRef:
    sample = st.letterhead_pdf(
        st.experience_lines("Sample Employee", "NW-0001", "Analyst", "01-01-2020", "31-12-2022"),
        qr_text=st.qr_payload("Sample Employee", "NW-0001"),
    )
    a = analyze_sample(sample, PDF)
    return TemplateRef(
        id="t1",
        name="Northwind experience letter",
        version_no=2,
        issuer_name=st.ISSUER,
        image=a.image,
        regions=tuple(st.template_regions()),
        expected_labels=tuple(st.EXPECTED_LABELS),
        label_positions=pages.label_positions(sample, PDF, st.EXPECTED_LABELS),
        fonts=tuple(a.fonts),
    )


def _compare(data: bytes, template: TemplateRef, ct: str = PDF, **kw: Any) -> Any:
    return TemplateComparisonProvider().safe_run(
        _inp(data, ct, templates=(template,), fields=kw.pop("fields", FIELDS), **kw)
    )


def _qr(data: bytes, ct: str = PDF, fields: dict[str, str] | None = None) -> Any:
    return QRCodeProvider().safe_run(_inp(data, ct, fields=FIELDS if fields is None else fields))


def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*a: object, **k: object) -> None:
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


# --- QR / barcode --------------------------------------------------------------------------------


def test_decoded_code_is_reported_with_the_mandated_statement() -> None:
    r = _qr(st.letterhead_pdf(LINES, qr_text=GOOD_QR))
    assert r.status == CheckStatus.COMPLETED and r.result_code == "QR_DECODED"
    code = r.facts["codes"][0]
    assert code["format"] == "QR Code" and code["value"] == GOOD_QR and code["data_type"] == "TEXT"
    assert {m["field"]: m["result"] for m in code["field_matches"]} == {
        "employeeId": "MATCH",
        "candidateName": "MATCH",
    }
    assert r.findings[0].code == "QR_DECODED" and r.findings[0].severity == Severity.INFORMATIONAL
    assert r.findings[0].explanation == QR_DECODED_STATEMENT
    assert (
        QR_DECODED_STATEMENT
        == "QR code decoded. No authoritative issuer verification was performed."
    )


def test_code_values_that_differ_from_the_document_need_review() -> None:
    r = _qr(st.letterhead_pdf(LINES, qr_text=st.qr_payload(NAME, "NW-9999")))
    assert r.result_code == "QR_VALUES_DIFFER"
    f = next(f for f in r.findings if f.code == "QR_VALUE_DIFFERS_FROM_DOCUMENT")
    assert f.severity == Severity.MEDIUM and "NW-9999" in f.explanation and f.region


def test_decoded_address_is_checked_but_never_opened(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_network(monkeypatch)
    r = _qr(st.letterhead_pdf(LINES, qr_text="http://198.51.100.7:8080/verify?empid=NW-4410"))
    url = r.facts["codes"][0]["url"]
    assert url["domain"] == "198.51.100.7" and url["structurally_safe"] is False
    concern = next(f for f in r.findings if f.code == "QR_URL_STRUCTURE_CONCERN")
    assert concern.severity == Severity.LOW
    assert {"Not encrypted (http, not https).", "Uses a non-standard port (8080)."} <= set(
        concern.evidence["concerns"]
    )
    assert r.facts["codes"][0]["field_matches"][0]["result"] == "MATCH"  # empid query value


def test_no_code_and_images_are_handled() -> None:
    assert _qr(st.letterhead_pdf(LINES)).result_code == "QR_NOT_FOUND"
    scan = to_png(st.scan_of(st.letterhead_pdf(LINES, qr_text=GOOD_QR)))
    assert _qr(scan, "image/png").result_code == "QR_DECODED"


@pytest.mark.parametrize(
    ("text", "kind", "safe"),
    [
        ("https://records.example.org/v?id=1", "URL", True),
        ("http://records.example.org/v", "URL", False),
        ("https://user@records.example.org/", "URL", False),
        ("https://xn--exmple-cua.org/", "URL", False),
        ("https://bit.ly/abc", "URL", False),
        ("javascript:alert(1)", "URI", False),
        ("1234567890", "NUMERIC", None),
        ("Name: X; ID: 1", "TEXT", None),
    ],
)
def test_url_structure_checks(text: str, kind: str, safe: bool | None) -> None:
    assert codes.data_type(text) == kind
    check = codes.check_url(text)
    assert (check.structurally_safe if check else None) is safe


def test_qr_payload_pairs() -> None:
    assert codes.pairs("Employee ID: NW-1; Name: A B") == {"employee id": "NW-1", "name": "A B"}
    assert codes.pairs("https://x.example/v?regno=DIT%2F1&year=2019") == {
        "regno": "DIT/1",
        "year": "2019",
    }


# --- reference templates -------------------------------------------------------------------------


def test_same_layout_is_consistent(template: TemplateRef) -> None:
    r = _compare(st.letterhead_pdf(LINES, qr_text=GOOD_QR), template)
    assert r.result_code == "TEMPLATE_CONSISTENT" and not r.findings
    assert r.facts["counts"] == {"MATCHING": 11, "DIFFERENT": 0, "UNSUPPORTED": 0}
    assert r.facts["template"] == {
        "id": "t1",
        "name": "Northwind experience letter",
        "version_no": 2,
    }
    kinds = {i["kind"] for i in r.facts["regions"]}
    assert kinds == {"LOGO", "STAMP", "SIGNATURE", "FIELD", "QR_CODE"}


@pytest.mark.parametrize(
    ("variant", "area"),
    [
        ({"logo_at": (72, 14)}, "Company emblem"),
        ({"seal": False}, "Company seal"),
        ({"signature_seed": None}, "Authorised signature"),
    ],
)
def test_differing_areas_are_marked(
    template: TemplateRef, variant: dict[str, Any], area: str
) -> None:
    r = _compare(st.letterhead_pdf(LINES, qr_text=GOOD_QR, **variant), template)
    assert r.result_code == "TEMPLATE_DIFFERENCES_FOUND"
    assert [(f.code, f.evidence["area"], f.severity) for f in r.findings] == [
        ("TEMPLATE_REGION_DIFFERENT", area, Severity.LOW)
    ]
    assert r.findings[0].region and r.findings[0].page == 1


def test_moved_emblem_reports_where_it_was_found(template: TemplateRef) -> None:
    r = _compare(st.letterhead_pdf(LINES, qr_text=GOOD_QR, logo_at=(72, 14)), template)
    emblem = next(i for i in r.facts["regions"] if i["label"] == "Company emblem")
    assert "different position" in emblem["note"] and emblem["found_at"]["x"] < 0.2


def test_reworded_label_and_missing_code(template: TemplateRef) -> None:
    lines = st.experience_lines(
        NAME, EMP_ID, "Data Analyst", "02-08-2021", "31-03-2025", end_label="Relieving Date"
    )
    r = _compare(st.letterhead_pdf(lines), template)
    codes_ = {f.code: f for f in r.findings}
    assert codes_["TEMPLATE_LABELS_DIFFERENT"].evidence["labels"] == ["Last Working Day"]
    assert codes_["TEMPLATE_REGION_DIFFERENT"].evidence["area"] == "QR code"


def test_scans_report_unsupported_comparisons(template: TemplateRef) -> None:
    scan = to_jpeg(st.scan_of(st.letterhead_pdf(LINES, qr_text=GOOD_QR)), 88)
    r = _compare(scan, template, "image/jpeg")
    assert r.result_code == "TEMPLATE_CONSISTENT"
    unsupported = [i for i in r.facts["labels"] if i["result"] == "UNSUPPORTED"]
    assert (
        len(unsupported) == len(st.EXPECTED_LABELS) and r.facts["fonts"]["result"] == "UNSUPPORTED"
    )


def test_other_issuer_is_not_compared(template: TemplateRef) -> None:
    other = st.letterhead_pdf(
        ["Experience Certificate", "Issued by Kestrel Data Labs"], logo_at=None
    )
    r = _compare(other, template, fields={"employerName": "Kestrel Data Labs"})
    assert r.result_code == "TEMPLATE_NOT_APPLICABLE" and not r.findings
    assert "not an indicator" in r.summary


def test_without_a_template_the_check_is_skipped() -> None:
    r = TemplateComparisonProvider().safe_run(_inp(st.letterhead_pdf(LINES)))
    assert r.status == CheckStatus.SKIPPED and r.result_code == "NO_REFERENCE_TEMPLATE"


def test_template_overlay_is_labelled(template: TemplateRef) -> None:
    r = _compare(st.letterhead_pdf(LINES, seal=False), template)
    (art,) = r.artifacts
    assert art.kind == "TEMPLATE_OVERLAY" and art.page == 1
    with Image.open(io.BytesIO(art.data)) as img:
        assert img.info["Description"] == TEMPLATE_LABEL
    assert "do not show that a document was altered" in TEMPLATE_LABEL


def test_phase5_wording_never_states_a_conclusion(template: TemplateRef) -> None:
    results = [
        _compare(st.letterhead_pdf(LINES, seal=False), template),
        _qr(st.letterhead_pdf(LINES, qr_text="http://198.51.100.7/x?empid=NW-1")),
    ]
    text = " ".join(
        [TemplateComparisonProvider.LIMITS, QRCodeProvider.LIMITS, TEMPLATE_LABEL]
        + [r.summary for r in results]
        + [f"{f.title} {f.explanation} {f.recommended_action}" for r in results for f in r.findings]
    ).lower()
    verdict = re.compile(r"\b(genuine|verified|fake|fraud\w*|passed|failed|original document)\b")
    assert not verdict.search(text), verdict.search(text)


def test_sample_analysis_suggests_labels_fonts_and_codes() -> None:
    a = analyze_sample(st.letterhead_pdf(LINES, qr_text=GOOD_QR), PDF)
    assert a.has_text_layer and a.suggested_labels[:2] == ["Employee Name", "Employee ID"]
    assert a.fonts == ["Helvetica", "Helvetica-Bold"] and a.codes[0]["format"] == "QR Code"


def test_default_providers_include_phase5_checks() -> None:
    names = [p.name for p in default_providers()]
    assert names[-2:] == ["qr_barcode", "template_comparison"]


# --- cross-document rule assessment --------------------------------------------------------------


def _finding(
    code: DiscrepancyCode, field: str, declared: str | None, document: str | None
) -> Finding:
    evidence = []
    if declared is not None:
        evidence.append(
            EvidenceRef(EvidenceSource.CANDIDATE_DECLARED, "Candidate declaration", declared, field)
        )
    if document is not None:
        evidence.append(
            EvidenceRef(
                EvidenceSource.DOCUMENT,
                "Experience letter",
                document,
                field,
                document_id="d1",
                document_type="EXPERIENCE_LETTER",
                field_id="f1",
                page=1,
            )
        )
    return Finding(
        code,
        Impact.REVIEW_REQUIRED,
        SubjectType.EMPLOYMENT,
        "e1",
        field,
        "x",
        tuple(evidence),
        "R-1",
    )


def test_end_date_example_from_the_specification() -> None:
    a = assess(
        _finding(
            DiscrepancyCode.EMPLOYMENT_END_DATE_MISMATCH, "endDate", "2023-12-31", "30-06-2023"
        ),
        {"f1": {"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.02}},
    )
    assert a.severity == "MEDIUM" and a.recommended_action == Action.MANUAL_REVIEW_REQUIRED
    d = a.details
    assert d["result"] == "MISMATCH" and d["compared"] == "DECLARED_VS_DOCUMENT"
    assert d["left"]["normalized"] == "2023-12-31" and d["right"]["normalized"] == "2023-06-30"
    assert d["difference"] == "The document date is 184 day(s) earlier."
    assert d["sources"][0]["page"] == 1 and d["sources"][0]["region"]["w"] == 0.3


def test_document_to_document_and_other_rules() -> None:
    f = Finding(
        DiscrepancyCode.CROSS_DOCUMENT_MISMATCH,
        Impact.REVIEW_REQUIRED,
        SubjectType.EMPLOYMENT,
        "e1",
        "employerName",
        "x",
        (
            EvidenceRef(
                EvidenceSource.DOCUMENT,
                "Experience letter",
                "Northwind Analytics Pvt Ltd",
                "employerName",
                document_id="d1",
            ),
            EvidenceRef(
                EvidenceSource.DOCUMENT,
                "Payslip",
                "Kestrel Data Labs",
                "employerName",
                document_id="d2",
            ),
        ),
        "R-X",
    )
    a = assess(f)
    assert a.details["compared"] == "DOCUMENT_VS_DOCUMENT" and a.severity == "MEDIUM"
    assert a.details["difference"] == "The values differ after normalisation."
    year = assess(
        _finding(DiscrepancyCode.GRADUATION_YEAR_MISMATCH, "graduationYear", "2019", "2021")
    )
    assert year.details["difference"] == "The document year differs by 2 year(s)."
    missing = assess(_finding(DiscrepancyCode.MISSING_DOCUMENT, "x", None, "y"))
    assert (
        missing.severity == "LOW" and missing.recommended_action == Action.REQUEST_MISSING_DOCUMENT
    )
    assert "result" not in missing.details
    gap = assess(_finding(DiscrepancyCode.EMPLOYMENT_GAP, "startDate", "2021-01-01", "2021-09-01"))
    assert gap.recommended_action == Action.REQUEST_CLARIFICATION


def test_every_rule_has_a_policy_and_no_high_severity() -> None:
    from verifyai.modules.discrepancies.enrichment import POLICY

    assert set(POLICY) == set(DiscrepancyCode)
    assert all(sev in ("LOW", "MEDIUM") for sev, _ in POLICY.values())
