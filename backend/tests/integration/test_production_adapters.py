"""The production adapters inside real request flows: a failed email is recorded (case unchanged),
and clamd verdicts (infected / unreachable) are enforced on candidate uploads."""

from __future__ import annotations

import re

import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests import files
from tests.integration.test_candidate_portal import Portal, accepted, audit_rows
from tests.integration.test_cases import hr_with_case, notifier, post
from tests.unit.test_production_adapters import FakeClamd, free_port, serve
from verifyai.core.notifications import SmtpNotifier
from verifyai.modules.cases.models import CaseInvitation
from verifyai.modules.documents.scanning import EICAR_SIGNATURE, ClamdScanner

pytestmark = pytest.mark.integration


def test_failed_email_keeps_the_case_in_draft_and_records_the_failure(
    app: FastAPI, make_client, make_tenant, owner_engine
) -> None:
    t = make_tenant(("HR_RECRUITER",))
    hr = make_client()
    case = hr_with_case(hr, t)
    app.state.notifier = SmtpNotifier(
        "127.0.0.1", free_port(), "none", "noreply@verifyai.example.com", None, None, 2
    )
    r = post(hr, f"/api/v1/cases/{case['id']}/invite")
    assert r.status_code == 502 and r.json()["type"].endswith("invitation_send_failed")
    assert hr.get(f"/api/v1/cases/{case['id']}").json()["status"] == "DRAFT"
    with Session(owner_engine) as db:
        [inv] = db.execute(
            select(CaseInvitation).where(CaseInvitation.case_id == case["id"])
        ).scalars()
        assert inv.status == "SEND_FAILED" and inv.delivery_status == "FAILED"
    actions = [a.action for a in audit_rows(owner_engine, case["id"])]
    assert "invitation.send_failed" in actions and "invitation.sent" not in actions


def _portal(app: FastAPI, make_client, make_tenant) -> Portal:
    t = make_tenant(("HR_RECRUITER",))
    hr = make_client()
    case = hr_with_case(hr, t)
    assert post(hr, f"/api/v1/cases/{case['id']}/invite").status_code == 200
    token = re.search(r"invitation/([A-Za-z0-9_-]+)", notifier(app).sent[-1].body)[1]  # type: ignore[index]
    portal = accepted(Portal(make_client(), case, t, token))
    assert portal.consent().status_code == 201
    portal.complete_information()
    return portal


def test_clamd_verdicts_are_enforced_on_upload(app: FastAPI, make_client, make_tenant) -> None:
    portal = _portal(app, make_client, make_tenant)
    with serve(FakeClamd) as port:
        app.state.malware_scanner = ClamdScanner("127.0.0.1", port, timeout=5)
        ok = portal.upload("EXPERIENCE_LETTER", files.pdf("Synthetic clean letter"))
        assert ok.status_code == 201, ok.text
        assert ok.json()["current_version"]["scan_status"] == "CLEAN"
        bad = portal.upload("PAYSLIP", files.pdf(extra=b"% " + EICAR_SIGNATURE + b"\n"),
                            name="payslip.pdf")  # fmt: skip
        assert bad.status_code == 422 and bad.json()["reason"] == "malware_detected"
    # Scanner down: the upload is refused, nothing is stored.
    app.state.malware_scanner = ClamdScanner("127.0.0.1", free_port(), timeout=2)
    down = portal.upload("IDENTITY_DOCUMENT", files.pdf("Synthetic identity"), name="id.pdf")
    assert down.status_code == 503 and down.json()["type"].endswith("scanner_unavailable")
    assert [d["document_type"] for d in portal.get("/documents").json()] == ["EXPERIENCE_LETTER"]
