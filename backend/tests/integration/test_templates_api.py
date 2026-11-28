"""Internal reference templates and their use in screening, through the real API and database.
Synthetic data only."""

from __future__ import annotations

import io
import json
from typing import Any

import pytest
from PIL import Image
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from tests.conftest import csrf_headers, login
from tests.integration.test_screening_api import _doc, _screening, _submitted_case
from verifyai.demo import synthetic_templates as st
from verifyai.modules.audit.models import AuditLog

pytestmark = pytest.mark.integration

API = "/api/v1"
PDF = "application/pdf"
SAMPLE = st.letterhead_pdf(
    st.experience_lines("Sample Employee", "NW-0001", "Analyst", "01-01-2020", "31-12-2022"),
    qr_text=st.qr_payload("Sample Employee", "NW-0001"),
)


def _meta(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "name": "Northwind experience letter",
        "document_type": "EXPERIENCE_LETTER",
        "issuer_name": st.ISSUER,
        "source": "SYNTHETIC_DEMO",
        "source_note": "Demo sample",
        "not_from_government_source": True,
        "regions": st.template_regions(),
        "expected_labels": st.EXPECTED_LABELS,
    }
    base.update(over)
    return base


def _create(c: Any, meta: dict[str, Any], data: bytes = SAMPLE) -> Any:
    return c.post(
        f"{API}/templates",
        data={"metadata": json.dumps(meta, default=str)},
        files={"file": ("northwind-sample.pdf", data, PDF)},
        headers=csrf_headers(c),
    )


def _template_actions(owner_engine: Any, org_id: Any) -> list[str]:
    with Session(owner_engine) as db:
        return list(
            db.execute(
                select(AuditLog.action)
                .where(
                    AuditLog.organization_id == org_id, AuditLog.entity_type == "reference_template"
                )
                .order_by(AuditLog.seq)
            ).scalars()
        )


def test_templates_are_versioned_and_audited(
    make_client: Any, make_tenant: Any, owner_engine: Any
) -> None:
    t = make_tenant(("BGV_ANALYST", "HR_RECRUITER", "AUDITOR"))
    analyst = login(make_client(), t.email("BGV_ANALYST"))

    r = analyst.post(
        f"{API}/templates/analyze",
        files={"file": ("s.pdf", SAMPLE, PDF)},
        headers=csrf_headers(analyst),
    )
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["has_text_layer"] and a["suggested_labels"][:2] == ["Employee Name", "Employee ID"]
    assert a["image_data_url"].startswith("data:image/png;base64,")
    assert a["suggested_regions"][0]["kind"] == "QR_CODE"

    r = _create(analyst, _meta())
    assert r.status_code == 201, r.text
    v1 = r.json()
    assert v1["version_no"] == 1 and v1["status"] == "ACTIVE" and len(v1["regions"]) == 5
    assert v1["source_label"] == "Synthetic template created for demonstration"
    assert v1["fonts"] == ["Helvetica", "Helvetica-Bold"]

    img = analyst.get(v1["image_url"])
    assert img.status_code == 200 and img.headers["cache-control"] == "no-store"
    assert Image.open(io.BytesIO(img.content)).size == (v1["image_width"], v1["image_height"])

    r = _create(analyst, _meta(template_key=v1["template_key"], name="Northwind experience letter"))
    assert r.status_code == 201, r.text
    v2 = r.json()
    assert v2["version_no"] == 2 and [v["status"] for v in v2["versions"]] == ["ACTIVE", "RETIRED"]
    listed = analyst.get(f"{API}/templates").json()
    assert [(x["id"], x["version_count"]) for x in listed] == [(v2["id"], 2)]

    r = analyst.post(f"{API}/templates/{v2['id']}/retire", headers=csrf_headers(analyst))
    assert r.status_code == 200 and r.json()["status"] == "RETIRED"
    assert analyst.get(f"{API}/templates").json() == []
    assert len(analyst.get(f"{API}/templates?include_retired=true").json()) == 1
    assert _template_actions(owner_engine, t.org_id) == [
        "template.created",
        "template.created",
        "template.retired",
    ]

    # Templates can never be deleted or rewritten by the application role.
    with pytest.raises(DBAPIError), owner_engine.begin() as conn:
        conn.execute(text("SET LOCAL ROLE verifyai_app"))
        conn.execute(text("DELETE FROM reference_templates WHERE id = :i"), {"i": v1["id"]})


def test_template_rules_and_access(make_client: Any, make_tenant: Any) -> None:
    t = make_tenant(("BGV_ANALYST", "HR_RECRUITER", "AUDITOR"))
    analyst = login(make_client(), t.email("BGV_ANALYST"))
    r = _create(analyst, _meta(not_from_government_source=False))
    assert r.status_code == 422 and "government" in r.json()["detail"]
    r = _create(
        analyst,
        _meta(regions=[{"label": "x", "kind": "LOGO", "x": 0.9, "y": 0.1, "w": 0.3, "h": 0.1}]),
    )
    assert r.status_code == 422
    r = _create(analyst, _meta(), data=b"MZ\x90\x00 not a document")
    assert r.status_code == 422
    created = _create(analyst, _meta()).json()

    hr = login(make_client(), t.email("HR_RECRUITER"))
    assert hr.get(f"{API}/templates").status_code == 403
    auditor = login(make_client(), t.email("AUDITOR"))
    assert auditor.get(f"{API}/templates").status_code == 200
    assert _create(auditor, _meta()).status_code == 403
    outsider = login(make_client(), make_tenant(("BGV_ANALYST",)).email("BGV_ANALYST"))
    assert outsider.get(f"{API}/templates/{created['id']}").status_code == 404
    assert outsider.get(created["image_url"]).status_code == 404
    assert outsider.get(f"{API}/templates").json() == []
    assert make_client().get(f"{API}/templates").status_code == 401


def test_screening_uses_the_template_and_decodes_codes(make_client: Any, make_tenant: Any) -> None:
    t = make_tenant(("HR_RECRUITER", "BGV_ANALYST"))
    analyst = login(make_client(), t.email("BGV_ANALYST"))
    assert _create(analyst, _meta()).status_code == 201
    lines = st.experience_lines(
        "Synthetic Person", "NW-4410", "QA Engineer", "02-08-2021", "31-03-2025"
    )
    letter = st.letterhead_pdf(
        lines, seal=False, qr_text=st.qr_payload("Synthetic Person", "NW-4410")
    )
    case = _submitted_case(make_client, t, {"EXPERIENCE_LETTER": letter})
    run = _doc(_screening(analyst, case["id"]), "Experience letter")["latest"]
    checks = {c["provider"]: c for c in run["checks"]}
    tc = checks["template_comparison"]
    assert tc["result_code"] == "TEMPLATE_DIFFERENCES_FOUND"
    assert tc["facts"]["template"]["name"] == "Northwind experience letter"
    seal = next(f for f in run["findings"] if f["code"] == "TEMPLATE_REGION_DIFFERENT")
    assert seal["evidence"]["area"] == "Company seal" and seal["severity"] == "LOW"
    assert checks["qr_barcode"]["result_code"] in ("QR_DECODED", "QR_VALUES_DIFFER")
    decoded = next(f for f in run["findings"] if f["code"] == "QR_DECODED")
    assert (
        decoded["explanation"]
        == "QR code decoded. No authoritative issuer verification was performed."
    )
    overlay = next(a for a in run["artifacts"] if a["kind"] == "TEMPLATE_OVERLAY")
    r = analyst.get(overlay["url"])
    assert (
        r.status_code == 200
        and "Differences are for human review"
        in Image.open(io.BytesIO(r.content)).info["Description"]
    )
    # Other document types have no template: the check is skipped, not failed.
    degree = _doc(_screening(analyst, case["id"]), "Degree certificate")["latest"]
    skipped = next(c for c in degree["checks"] if c["provider"] == "template_comparison")
    assert skipped["status"] == "SKIPPED" and skipped["result_code"] == "NO_REFERENCE_TEMPLATE"
