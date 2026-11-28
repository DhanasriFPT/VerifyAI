"""Document screening through the real API and database (synthetic files only)."""

from __future__ import annotations

import io
from typing import Any

import pytest
from PIL import Image
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.conftest import csrf_headers, login
from tests.integration.test_candidate_portal import REQUIRED, Portal, accepted
from tests.integration.test_cases import actions, hr_with_case, post
from verifyai.demo.synthetic_image import to_jpeg
from verifyai.demo.synthetic_pdf import synthetic_pdf
from verifyai.demo.synthetic_signed import DemoSigner, copied_region_scan, sign

pytestmark = pytest.mark.integration

API = "/api/v1"
PDF = "application/pdf"


def _letter(name: str, **pdf: Any) -> bytes:
    return synthetic_pdf(
        [["Experience Certificate", f"Employee Name: {name}", "Designation: QA Engineer"]], **pdf
    )


def _submitted_case(
    make_client: Any, t: Any, files: dict[str, bytes | tuple[bytes, str, str]]
) -> dict[str, Any]:
    """HR creates a case, the candidate uploads the given files (others are plain) and submits."""
    hr = make_client()
    case = hr_with_case(hr, t, required_evidence=REQUIRED)
    post(hr, f"{API}/cases/{case['id']}/invitation-link")
    url = hr.get(f"{API}/cases/{case['id']}/invitation-link").json()["invitation_url"]
    portal = accepted(Portal(make_client(), case, t, url.rsplit("/", 1)[1]))
    assert portal.consent().status_code == 201
    portal.complete_information()
    for i, doc_type in enumerate(REQUIRED):
        given = files.get(doc_type) or synthetic_pdf([[f"Synthetic {doc_type} {i} {case['id']}"]])
        data, name, mime = (
            given if isinstance(given, tuple) else (given, f"{doc_type.lower()}.pdf", PDF)
        )
        r = portal.upload(doc_type, data, name=name, mime=mime)
        assert r.status_code == 201, r.text
    assert portal.post("/submit").status_code == 200  # read and screened inline in tests
    return case


def _screening(c: Any, case_id: str) -> dict[str, Any]:
    r = c.get(f"{API}/cases/{case_id}/screening")
    assert r.status_code == 200, r.text
    data: dict[str, Any] = r.json()
    return data


def _doc(screening: dict[str, Any], label: str) -> dict[str, Any]:
    return next(d for d in screening["documents"] if d["label"] == label)


def test_documents_are_screened_after_reading(
    make_client: Any, make_tenant: Any, owner_engine: Any
) -> None:
    t = make_tenant(("HR_RECRUITER", "BGV_ANALYST"))
    edited = _letter("Synthetic Person", info={"Producer": "Adobe Photoshop 25.1"}, revisions=2)
    case = _submitted_case(make_client, t, {"EXPERIENCE_LETTER": edited})
    analyst = login(make_client(), t.email("BGV_ANALYST"))
    s = _screening(analyst, case["id"])
    assert "do not establish that a document is authentic" in s["disclaimer"]
    letter = _doc(s, "Experience letter")
    run = letter["latest"]
    assert letter["run_count"] == 1 and run["run_no"] == 1 and run["trigger"] == "PROCESSING"
    assert run["overall_result"] == "MANUAL_REVIEW_REQUIRED"  # editing software alone: LOW
    assert run["meaning"].startswith("The automated checks found characteristics a person")
    checks = {c["provider"]: c for c in run["checks"]}
    assert set(checks) == {
        "file_validation",
        "malware_scan",
        "file_hash",
        "ocr",
        "metadata",
        "pdf_structure",
        "digital_signature",
        "image_forensics",
        "qr_barcode",
        "template_comparison",
    }
    assert checks["malware_scan"]["result_code"] == "MALWARE_SCAN_NOT_AVAILABLE"  # dev scanner
    assert checks["file_hash"]["result_code"] == "HASH_MATCHES_UPLOAD"
    assert checks["pdf_structure"]["result_code"] == "DIGITAL_SIGNATURE_NOT_PRESENT"
    assert checks["pdf_structure"]["facts"]["revisions"] == 2
    assert checks["digital_signature"]["result_code"] == "DIGITAL_SIGNATURE_NOT_PRESENT"
    assert checks["image_forensics"]["status"] == "SKIPPED"  # digital PDF: no pixel forensics
    assert run["artifacts"] == []
    codes = {f["code"]: f["severity"] for f in run["findings"]}
    assert codes["METADATA_EDITING_SOFTWARE_DETECTED"] == "LOW"
    assert codes["PDF_INCREMENTAL_UPDATES"] == "INFORMATIONAL"
    finding = next(f for f in run["findings"] if f["code"] == "METADATA_EDITING_SOFTWARE_DETECTED")
    assert finding["tool"] == "pypdf" and finding["limitations"] and finding["recommended_action"]
    # A plain synthetic document carries no indicators.
    plain = _doc(s, "Degree certificate")["latest"]
    assert plain["overall_result"] == "NO_SUSPICIOUS_INDICATORS_DETECTED"
    assert "does not establish that the document is authentic" in plain["meaning"]
    assert "document.screened" in actions(owner_engine, case["id"])


def test_rerun_creates_a_new_run_and_keeps_history(
    make_client: Any, make_tenant: Any, owner_engine: Any
) -> None:
    t = make_tenant(("HR_RECRUITER", "BGV_ANALYST"))
    case = _submitted_case(make_client, t, {})
    analyst = login(make_client(), t.email("BGV_ANALYST"))
    doc_id = _doc(_screening(analyst, case["id"]), "Experience letter")["document_id"]
    r = analyst.post(
        f"{API}/cases/{case['id']}/documents/{doc_id}/screening/rerun",
        headers=csrf_headers(analyst),
    )
    assert r.status_code == 201, r.text
    assert (
        r.json()["run_no"] == 2 and r.json()["trigger"] == "RERUN" and r.json()["requested_by_name"]
    )
    history = analyst.get(f"{API}/cases/{case['id']}/documents/{doc_id}/screening/runs").json()
    assert [h["run_no"] for h in history] == [2, 1]
    assert "document.screening_requested" in actions(owner_engine, case["id"])
    # Write-once: earlier runs cannot be changed or removed, even directly in the database.
    with pytest.raises(DBAPIError), owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE document_screening_runs SET overall_result = 'ANALYSIS_NOT_AVAILABLE' "
                "WHERE document_id = :d"
            ),
            {"d": doc_id},
        )
    with pytest.raises(DBAPIError), owner_engine.begin() as conn:
        conn.execute(
            text("DELETE FROM document_screening_findings WHERE document_id = :d"), {"d": doc_id}
        )


def test_identical_file_in_another_case_is_flagged(make_client: Any, make_tenant: Any) -> None:
    t = make_tenant(("HR_RECRUITER", "BGV_ANALYST"))
    shared = _letter("Synthetic Shared Person")
    first = _submitted_case(make_client, t, {"EXPERIENCE_LETTER": shared})
    second = _submitted_case(make_client, t, {"EXPERIENCE_LETTER": shared})
    analyst = login(make_client(), t.email("BGV_ANALYST"))
    run = _doc(_screening(analyst, second["id"]), "Experience letter")["latest"]
    finding = next(f for f in run["findings"] if f["code"] == "SAME_FILE_IN_OTHER_CASE")
    assert finding["severity"] == "MEDIUM" and finding["evidence"]["other_cases"] == [
        first["case_reference"]
    ]
    assert run["overall_result"] == "SUSPICIOUS_INDICATORS_DETECTED"
    assert "does not establish that the document is fraudulent" in run["meaning"]


def test_screening_access_is_restricted(make_client: Any, make_tenant: Any) -> None:
    t = make_tenant(("HR_RECRUITER", "BGV_ANALYST"))
    case = _submitted_case(make_client, t, {})
    hr = login(make_client(), t.email("HR_RECRUITER"))
    assert hr.get(f"{API}/cases/{case['id']}/screening").status_code == 403
    other = make_tenant(("BGV_ANALYST",))
    outsider = login(make_client(), other.email("BGV_ANALYST"))
    assert outsider.get(f"{API}/cases/{case['id']}/screening").status_code == 404
    analyst = login(make_client(), t.email("BGV_ANALYST"))
    doc_id = _screening(analyst, case["id"])["documents"][0]["document_id"]
    r = hr.post(
        f"{API}/cases/{case['id']}/documents/{doc_id}/screening/rerun", headers=csrf_headers(hr)
    )
    assert r.status_code == 403
    assert make_client().get(f"{API}/cases/{case['id']}/screening").status_code == 401


def test_too_many_pages_is_rejected_at_upload(make_client: Any, make_tenant: Any, app: Any) -> None:
    app.state.settings = app.state.settings.model_copy(update={"document_max_pages": 2})
    t = make_tenant(("HR_RECRUITER",))
    hr = make_client()
    case = hr_with_case(hr, t, required_evidence=REQUIRED)
    post(hr, f"{API}/cases/{case['id']}/invitation-link")
    url = hr.get(f"{API}/cases/{case['id']}/invitation-link").json()["invitation_url"]
    portal = accepted(Portal(make_client(), case, t, url.rsplit("/", 1)[1]))
    assert portal.consent().status_code == 201
    portal.complete_information()
    long_pdf = synthetic_pdf([[f"Page {i}"] for i in range(3)])
    r = portal.upload("EXPERIENCE_LETTER", long_pdf, name="long.pdf")
    assert r.status_code == 422 and "limit is 2" in r.json()["detail"]


def test_signatures_and_forensic_visuals(
    make_client: Any, make_tenant: Any, app: Any, owner_engine: Any, tmp_path: Any
) -> None:
    signer = DemoSigner.create()
    (tmp_path / "demo-signer.pem").write_bytes(signer.cert_pem)
    app.state.settings = app.state.settings.model_copy(
        update={"signature_trust_store_dir": str(tmp_path)}
    )
    t = make_tenant(("HR_RECRUITER", "BGV_ANALYST"))
    scan = to_jpeg(copied_region_scan(["Synthetic Identity Card", "Name: Synthetic Person"]), 90)
    case = _submitted_case(
        make_client,
        t,
        {
            "EXPERIENCE_LETTER": sign(_letter("Synthetic Signed Person"), signer),
            "IDENTITY_DOCUMENT": (scan, "identity.jpg", "image/jpeg"),
        },
    )
    analyst = login(make_client(), t.email("BGV_ANALYST"))
    s = _screening(analyst, case["id"])
    letter = {c["provider"]: c for c in _doc(s, "Experience letter")["latest"]["checks"]}
    assert letter["digital_signature"]["result_code"] == "DIGITAL_SIGNATURE_VALID"
    assert letter["digital_signature"]["facts"]["signatures"][0]["certificateTrusted"] is True

    ident = _doc(s, "Identity document")["latest"]
    finding = next(f for f in ident["findings"] if f["code"] == "FORENSIC_DUPLICATED_REGION")
    assert finding["severity"] == "LOW" and finding["page"] == 1 and finding["region"]
    assert ident["overall_result"] == "MANUAL_REVIEW_REQUIRED"
    kinds = {a["kind"]: a for a in ident["artifacts"]}
    assert set(kinds) == {"REGION_OVERLAY", "ELA_HEATMAP"}

    r = analyst.get(kinds["REGION_OVERLAY"]["url"])
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-content-type-options"] == "nosniff"
    with Image.open(io.BytesIO(r.content)) as img:
        assert "Human interpretation is required" in img.info["Description"]
    assert "screening.artifact_viewed" in actions(owner_engine, case["id"])

    url = kinds["REGION_OVERLAY"]["url"]
    hr = login(make_client(), t.email("HR_RECRUITER"))
    assert hr.get(url).status_code == 403
    outsider = login(make_client(), make_tenant(("BGV_ANALYST",)).email("BGV_ANALYST"))
    assert outsider.get(url).status_code == 404
    assert make_client().get(url).status_code == 401
    # An artifact id only works under its own case.
    other = _submitted_case(make_client, t, {})
    assert analyst.get(url.replace(case["id"], other["id"])).status_code == 404
    # Write-once, even directly in the database.
    with pytest.raises(DBAPIError), owner_engine.begin() as conn:
        conn.execute(
            text("DELETE FROM document_screening_artifacts WHERE case_id = :c"), {"c": case["id"]}
        )
