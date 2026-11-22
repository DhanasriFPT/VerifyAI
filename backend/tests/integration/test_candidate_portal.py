"""Candidate portal: invitation -> consent -> information -> documents -> submission.

Covers consent gating (service and database), credential/UAN protections, upload validation,
versioning and immutability, staff access rules, isolation and audit.
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from tests import files
from tests.conftest import login
from tests.integration.test_cases import hr_with_case, notifier, post
from verifyai.core.config import Settings
from verifyai.modules.audit.models import AuditLog
from verifyai.modules.candidate_portal.consent import CURRENT_NOTICE
from verifyai.modules.candidate_portal.models import ConsentRecord
from verifyai.modules.cases.models import CaseInvitation
from verifyai.modules.documents.models import CandidateDocument, DocumentVersion

pytestmark = pytest.mark.integration

API = "/api/v1/candidate"
UAN = "100200300400"
REQUIRED = ["IDENTITY_DOCUMENT", "EXPERIENCE_LETTER", "DEGREE_CERTIFICATE"]

PROFILE = {
    "full_name": "Synthetic Candidate",
    "date_of_birth": "1995-04-12",
    "phone": "+91 90000 00000",
    "address_line1": "1 Example Street",
    "city": "Bengaluru",
    "state": "Karnataka",
    "postal_code": "560001",
    "country": "India",
}
EMPLOYMENT = {
    "employer_name": "Example Systems Pvt Ltd",
    "employee_id": "EX-1001",
    "designation": "Software Engineer",
    "start_date": "2019-07-01",
    "end_date": "2023-06-30",
    "location": "Pune",
}
EDUCATION = {
    "institution": "Example Institute of Technology",
    "university": "Example University",
    "degree": "B.Tech",
    "specialization": "Computer Science",
    "registration_number": "EIT/2015/0042",
    "graduation_year": 2019,
}


@dataclass
class Portal:
    """A candidate's browser: its own cookie jar, separate from any staff session."""

    client: TestClient
    case: dict[str, Any]
    tenant: Any
    token: str

    def h(self) -> dict[str, str]:
        csrf = self.client.cookies.get("verifyai_candidate_csrf")
        return {"X-CSRF-Token": csrf} if csrf else {}

    def get(self, path: str) -> Any:
        return self.client.get(f"{API}{path}")

    def post(self, path: str, json: Any = None) -> Any:
        return self.client.post(f"{API}{path}", json=json, headers=self.h())

    def put(self, path: str, json: Any) -> Any:
        return self.client.put(f"{API}{path}", json=json, headers=self.h())

    def delete(self, path: str) -> Any:
        return self.client.delete(f"{API}{path}", headers=self.h())

    def upload(
        self, document_type: str | None, data: bytes, name: str = "doc.pdf",
        mime: str = "application/pdf", path: str = "/documents", **fields: str,
    ) -> Any:  # fmt: skip
        form = {**fields, **({"document_type": document_type} if document_type else {})}
        return self.client.post(
            f"{API}{path}", data=form, files={"file": (name, data, mime)}, headers=self.h()
        )

    def consent(self) -> Any:
        return self.post(
            "/consent",
            {"notice_version": CURRENT_NOTICE.version, "purpose": CURRENT_NOTICE.purpose,
             "accepted": True},
        )  # fmt: skip

    def complete_information(self) -> None:
        assert self.put("/profile", {**PROFILE, "uan": UAN}).status_code == 200
        emp = self.post("/employments", EMPLOYMENT)
        assert emp.status_code == 201, emp.text
        assert self.post("/educations", EDUCATION).status_code == 201
        r = self.post("/information/complete")
        assert r.status_code == 200, r.text
        assert r.json()["stage"] == "DOCUMENTS"

    def upload_required(self) -> None:
        for i, t in enumerate(REQUIRED):
            r = self.upload(t, files.pdf(f"Synthetic {t} {i}"), name=f"{t.lower()}.pdf")
            assert r.status_code == 201, r.text


def _token(app: FastAPI) -> str:
    match = re.search(r"/candidate/invitation/([A-Za-z0-9_-]+)", notifier(app).sent[-1].body)
    assert match
    return match.group(1)


@pytest.fixture
def invited(app: FastAPI, client: TestClient, make_client, make_tenant) -> Any:
    """Factory: HR creates and invites a case; returns an un-accepted candidate Portal."""

    def _make(required: list[str] | None = None, tenant: Any = None) -> Portal:
        t = tenant or make_tenant(("HR_RECRUITER", "BGV_ANALYST", "AUDITOR"))
        hr = make_client()
        case = hr_with_case(hr, t, required_evidence=required or REQUIRED)
        assert post(hr, f"/api/v1/cases/{case['id']}/invite").status_code == 200
        return Portal(make_client(), case, t, _token(app))

    return _make


def accepted(portal: Portal) -> Portal:
    r = portal.client.post(f"{API}/invitations/accept", json={"token": portal.token})
    assert r.status_code == 200, r.text
    return portal


def staff(make_client, tenant: Any, role: str) -> TestClient:
    c: TestClient = make_client()
    return login(c, tenant.email(role))


def sql_fails(
    engine: Engine, match: str, sql: str, params: dict[str, Any], org: uuid.UUID | None = None
) -> None:
    """Run ``sql`` directly against the database and assert it is refused."""
    with pytest.raises(DBAPIError, match=match), engine.begin() as conn:
        if org is not None:
            conn.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": str(org)})
        conn.execute(text(sql), params)


def audit_rows(owner_engine: Engine, case_id: str) -> list[AuditLog]:
    with Session(owner_engine) as db:
        return list(
            db.execute(
                select(AuditLog).where(AuditLog.case_id == case_id).order_by(AuditLog.seq)
            ).scalars()
        )


# --- invitation & sessions -------------------------------------------------------------------


def test_accepting_invitation_starts_a_case_scoped_session(invited, owner_engine) -> None:
    portal = invited()
    r = portal.client.post(f"{API}/invitations/accept", json={"token": portal.token})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["stage"] == "CONSENT" and body["status"] == "CONSENT_PENDING"
    assert body["case_reference"] == portal.case["case_reference"]
    assert body["consent"] is None and body["can_edit"] is False
    assert portal.client.cookies.get("verifyai_candidate_session")
    assert portal.get("/me").json()["case_reference"] == portal.case["case_reference"]

    # Single use: the same link cannot start a second session.
    again = portal.client.post(f"{API}/invitations/accept", json={"token": portal.token})
    assert again.status_code == 410 and again.json()["reason"] == "already_used"

    rows = audit_rows(owner_engine, portal.case["id"])
    accepted_row = next(r for r in rows if r.action == "invitation.accepted")
    assert accepted_row.actor_type == "CANDIDATE"
    assert any(r.action == "candidate.invitation_rejected" for r in rows)
    assert portal.token not in str([r.details for r in rows])


def test_invalid_expired_and_superseded_links(invited, owner_engine, make_client) -> None:
    portal = invited()
    bogus = portal.client.post(f"{API}/invitations/accept", json={"token": "x" * 43})
    assert bogus.status_code == 410 and bogus.json()["reason"] == "invalid"
    assert (
        portal.client.post(f"{API}/invitations/accept", json={"token": "short"}).status_code == 422
    )

    with Session(owner_engine) as db:
        db.execute(
            update(CaseInvitation)
            .where(CaseInvitation.case_id == portal.case["id"])
            .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
        db.commit()
    r = portal.client.post(f"{API}/invitations/accept", json={"token": portal.token})
    assert r.status_code == 410 and r.json()["reason"] == "expired"


def test_resent_link_supersedes_old_one_and_works_after_acceptance(
    app: FastAPI, invited, make_client
) -> None:
    portal = accepted(invited())
    hr = staff(make_client, portal.tenant, "HR_RECRUITER")
    detail = hr.get(f"/api/v1/cases/{portal.case['id']}").json()
    assert "resend_invitation" in detail["allowed_actions"]  # candidate still has steps to do
    assert post(hr, f"/api/v1/cases/{portal.case['id']}/invite").status_code == 200
    new_token = _token(app)
    second = make_client()
    r = second.post(f"{API}/invitations/accept", json={"token": new_token})
    assert r.status_code == 200 and r.json()["status"] == "CONSENT_PENDING"


def test_staff_and_candidate_sessions_are_not_interchangeable(invited, make_client) -> None:
    portal = accepted(invited())
    hr = staff(make_client, portal.tenant, "HR_RECRUITER")
    assert hr.get(f"{API}/me").status_code == 401
    assert portal.client.get("/api/v1/cases").status_code == 401
    assert portal.client.get(f"/api/v1/cases/{portal.case['id']}").status_code == 401


def test_candidate_writes_require_csrf(invited) -> None:
    portal = accepted(invited())
    r = portal.client.post(
        f"{API}/consent",
        json={"notice_version": CURRENT_NOTICE.version, "purpose": CURRENT_NOTICE.purpose,
              "accepted": True},
    )  # fmt: skip
    assert r.status_code == 403 and r.json()["type"].endswith("csrf_failed")


def test_logout_and_cancellation_end_candidate_sessions(invited, make_client) -> None:
    portal = accepted(invited())
    assert portal.post("/logout").status_code == 204
    assert portal.get("/me").status_code == 401

    other = accepted(invited())
    hr = staff(make_client, other.tenant, "HR_RECRUITER")
    r = post(hr, f"/api/v1/cases/{other.case['id']}/cancel", {"reason": "Synthetic: withdrawn"})
    assert r.status_code == 200
    assert other.get("/me").status_code == 401


# --- consent -----------------------------------------------------------------------------------


def test_no_collection_before_consent(invited) -> None:
    portal = accepted(invited())
    r = portal.put("/profile", PROFILE)
    assert r.status_code == 409 and r.json()["type"].endswith("consent_required")
    assert portal.post("/employments", EMPLOYMENT).status_code == 409
    assert portal.upload("IDENTITY_DOCUMENT", files.pdf()).status_code == 409
    assert portal.post("/submit").status_code == 409


def test_consent_records_notice_version_purpose_and_timestamps(invited, owner_engine) -> None:
    portal = accepted(invited())
    notice = portal.get("/consent/notice").json()
    assert notice["version"] == CURRENT_NOTICE.version
    assert notice["purpose"] == "PRELIMINARY_BACKGROUND_VERIFICATION"
    assert "Synthetic" in notice["organization_name"]

    stale = portal.post(
        "/consent", {"notice_version": "1999-01", "purpose": notice["purpose"], "accepted": True}
    )
    assert stale.status_code == 409
    refused = portal.post(
        "/consent",
        {"notice_version": notice["version"], "purpose": notice["purpose"], "accepted": False},
    )
    assert refused.status_code == 422

    r = portal.consent()
    assert r.status_code == 201, r.text
    assert r.json()["state"] == "GIVEN" and r.json()["withdrawn_at"] is None
    assert portal.consent().status_code == 409  # already given
    me = portal.get("/me").json()
    assert me["stage"] == "INFORMATION" and me["status"] == "INFORMATION_PENDING" and me["can_edit"]

    with Session(owner_engine) as db:
        rec = db.execute(
            select(ConsentRecord).where(ConsentRecord.case_id == portal.case["id"])
        ).scalar_one()
        assert rec.notice_version == CURRENT_NOTICE.version
        assert rec.notice_sha256 == CURRENT_NOTICE.sha256
        assert rec.purpose == CURRENT_NOTICE.purpose and rec.state == "GIVEN"
        assert rec.given_at is not None and rec.withdrawn_at is None


def test_withdrawal_stops_collection_and_processing(invited, make_client, app_engine) -> None:
    portal = accepted(invited())
    portal.consent()
    portal.complete_information()
    portal.upload_required()

    w = portal.post("/consent/withdraw")
    assert w.status_code == 200 and w.json()["state"] == "WITHDRAWN" and w.json()["withdrawn_at"]
    assert portal.post("/consent/withdraw").status_code == 409
    me = portal.get("/me").json()
    assert me["stage"] == "CONSENT_WITHDRAWN" and not me["can_edit"]
    sub = portal.post("/submit")
    assert sub.status_code == 409 and sub.json()["type"].endswith("consent_required")
    assert portal.put("/profile", PROFILE).status_code == 409
    assert portal.upload("RESUME", files.pdf("resume")).status_code == 409

    # Staff see the withdrawal on the case.
    hr = staff(make_client, portal.tenant, "HR_RECRUITER")
    consent = hr.get(f"/api/v1/cases/{portal.case['id']}").json()["consent"]
    assert consent["state"] == "WITHDRAWN" and consent["withdrawn_at"]

    # The database also refuses to queue the case for AI processing without consent.
    sql_fails(
        app_engine, "requires active candidate consent",
        "UPDATE bgv_cases SET status = 'AI_PROCESSING' WHERE id = :id",
        {"id": portal.case["id"]}, org=portal.tenant.org_id,
    )  # fmt: skip

    # The candidate may consent again while the case is still collecting information.
    assert portal.consent().status_code == 201
    assert portal.post("/submit").status_code == 200


def test_database_blocks_ai_processing_without_any_consent(
    make_tenant, make_case, owner_engine
) -> None:
    t = make_tenant(("HR_RECRUITER",))
    case_id = make_case(t, "DOCUMENTS_PENDING")
    sql_fails(
        owner_engine, "requires active candidate consent",
        "UPDATE bgv_cases SET status = 'AI_PROCESSING' WHERE id = :id", {"id": case_id},
    )  # fmt: skip


def test_consent_records_are_append_only(invited, owner_engine) -> None:
    portal = accepted(invited())
    portal.consent()
    cid = portal.case["id"]
    for sql in (
        "UPDATE consent_records SET notice_version = 'tampered' WHERE case_id = :id",
        "UPDATE consent_records SET given_at = now() - interval '1 year' WHERE case_id = :id",
        "DELETE FROM consent_records WHERE case_id = :id",
    ):
        sql_fails(owner_engine, "consent records", sql, {"id": cid})
    portal.post("/consent/withdraw")
    sql_fails(
        owner_engine, "consent records",
        "UPDATE consent_records SET state = 'GIVEN', withdrawn_at = NULL WHERE case_id = :id",
        {"id": cid},
    )  # fmt: skip


# --- information -------------------------------------------------------------------------------


def test_full_candidate_workflow(invited, make_client, owner_engine) -> None:
    portal = accepted(invited())
    portal.consent()

    early = portal.post("/information/complete")
    assert early.status_code == 422
    assert set(early.json()["missing"]) == {
        "personal_information", "employment_history", "education_history",
    }  # fmt: skip
    assert portal.upload("IDENTITY_DOCUMENT", files.pdf()).status_code == 409  # info first

    portal.complete_information()
    emp_id = portal.get("/employments").json()[0]["id"]
    # Multiple employers.
    second_body = {**EMPLOYMENT, "employer_name": "Second Example Ltd", "start_date": "2023-08-01"}
    second = portal.post("/employments", {**second_body, "end_date": None})
    assert second.status_code == 201 and second.json()["end_date"] is None
    assert len(portal.get("/employments").json()) == 2
    upd = portal.put(f"/employments/{emp_id}", {**EMPLOYMENT, "designation": "Senior Engineer"})
    assert upd.status_code == 200 and upd.json()["version"] == 2
    assert portal.delete(f"/employments/{second.json()['id']}").status_code == 204
    assert len(portal.get("/employments").json()) == 1

    # Documents, one linked to the employer.
    missing = portal.post("/submit")
    assert missing.status_code == 422
    assert "document:IDENTITY_DOCUMENT" in missing.json()["missing"]
    r = portal.upload("EXPERIENCE_LETTER", files.pdf("exp"), employment_id=emp_id)
    assert r.status_code == 201 and r.json()["employment_id"] == emp_id
    assert portal.delete(f"/employments/{emp_id}").status_code == 409  # linked document
    assert (
        portal.upload("IDENTITY_DOCUMENT", files.png(), name="id.png", mime="image/png").status_code
        == 201
    )
    assert (
        portal.upload(
            "DEGREE_CERTIFICATE", files.jpeg(), name="deg.jpg", mime="image/jpeg"
        ).status_code
        == 201
    )
    checklist = {c["document_type"]: c for c in portal.get("/me").json()["checklist"]}
    assert (
        checklist["EXPERIENCE_LETTER"]["required"]
        and checklist["EXPERIENCE_LETTER"]["uploaded_count"] == 1
    )
    assert not checklist["PAYSLIP"]["required"]

    done = portal.post("/submit")
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["stage"] == "SUBMITTED" and body["status"] == "AI_PROCESSING"
    assert body["submitted_at"] and not body["can_edit"]
    assert portal.put("/profile", PROFILE).status_code == 409
    assert portal.post("/submit").status_code == 409

    hr = staff(make_client, portal.tenant, "HR_RECRUITER")
    detail = hr.get(f"/api/v1/cases/{portal.case['id']}").json()
    # Submission queues the case; document intelligence (Milestone 4) then hands it to review.
    assert detail["status"] == "EXTRACTION_REVIEW" and detail["submitted_at"]
    assert detail["consent"]["state"] == "GIVEN"
    assert "resend_invitation" not in detail["allowed_actions"]

    actions = [r.action for r in audit_rows(owner_engine, portal.case["id"])]
    for expected in (
        "invitation.accepted", "consent.given", "candidate.profile_saved",
        "candidate.employment_added", "candidate.employment_updated",
        "candidate.employment_removed", "candidate.education_added",
        "candidate.information_completed", "document.uploaded", "candidate.submitted",
    ):  # fmt: skip
        assert expected in actions, expected
    statuses = [
        (r.details["from"], r.details["to"])
        for r in audit_rows(owner_engine, portal.case["id"])
        if r.action == "case.status_changed"
    ]
    assert statuses[-5:] == [
        ("INVITED", "CONSENT_PENDING"), ("CONSENT_PENDING", "INFORMATION_PENDING"),
        ("INFORMATION_PENDING", "DOCUMENTS_PENDING"), ("DOCUMENTS_PENDING", "AI_PROCESSING"),
        ("AI_PROCESSING", "EXTRACTION_REVIEW"),
    ]  # fmt: skip


def test_history_not_required_when_evidence_does_not_need_it(invited) -> None:
    portal = accepted(invited(required=["IDENTITY_DOCUMENT", "RESUME"]))
    portal.consent()
    assert portal.put("/profile", PROFILE).status_code == 200
    r = portal.post("/information/complete")
    assert r.status_code == 200 and r.json()["stage"] == "DOCUMENTS"


def test_uan_is_masked_and_never_logged(invited, make_client, owner_engine, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    portal = accepted(invited())
    portal.consent()
    r = portal.put("/profile", {**PROFILE, "uan": "1002-0030-0400"})
    assert r.status_code == 200
    assert r.json()["uan_masked"] == "XXXXXXXX0400" and "uan" not in r.json()
    assert portal.get("/profile").json()["uan_masked"] == "XXXXXXXX0400"
    # Omitting the UAN keeps it; null removes it.
    assert portal.put("/profile", PROFILE).json()["uan_masked"] == "XXXXXXXX0400"

    analyst = staff(make_client, portal.tenant, "BGV_ANALYST")
    sub = analyst.get(f"/api/v1/cases/{portal.case['id']}/submission")
    assert sub.status_code == 200 and sub.json()["profile"]["uan_masked"] == "XXXXXXXX0400"
    assert UAN not in sub.text

    assert portal.put("/profile", {**PROFILE, "uan": None}).json()["uan_masked"] is None
    rows = audit_rows(owner_engine, portal.case["id"])
    assert UAN not in str([r.details for r in rows])
    saved = [r.details for r in rows if r.action == "candidate.profile_saved"]
    assert "uan" in saved[0]["fields"] and saved[-1] == {"fields": ["uan"]}
    assert UAN not in caplog.text and "1002-0030-0400" not in caplog.text


@pytest.mark.parametrize(
    "field", ["epfo_password", "uan_password", "otp", "aadhaar_otp", "bank_pin", "portal_password"]
)
def test_credentials_cannot_be_submitted(invited, owner_engine, field: str) -> None:
    portal = accepted(invited())
    portal.consent()
    r = portal.put("/profile", {**PROFILE, field: "S3cret-123456"})
    assert r.status_code == 422
    assert "S3cret-123456" not in r.text
    assert r.json()["errors"][0]["type"] == "extra_forbidden"
    assert portal.get("/profile").json() is None  # nothing stored
    rows = audit_rows(owner_engine, portal.case["id"])
    assert "S3cret-123456" not in str([r.details for r in rows])


def test_upload_rejects_unexpected_form_fields(invited) -> None:
    portal = accepted(invited())
    portal.consent()
    portal.complete_information()
    r = portal.upload("IDENTITY_DOCUMENT", files.pdf(), epfo_password="S3cret-123456")
    assert r.status_code == 422 and r.json()["fields"] == ["epfo_password"]
    assert "S3cret-123456" not in r.text


# --- documents -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "mime", "data", "status", "reason"),
    [
        ("tool.exe", "application/pdf", b"MZ" + b"\x00" * 64, 422, "extension_not_allowed"),
        ("cv.pdf", "image/png", files.pdf(), 422, "mime_mismatch"),
        ("cv.pdf", "application/pdf", files.png(), 422, "signature_mismatch"),
        ("cv.pdf", "application/pdf", b"", 422, "empty_file"),
        ("cv.pdf", "application/pdf", files.pdf(extra=b"<</Encrypt 9 0 R>>\n"), 422,
         "pdf_password_protected"),
        ("cv.pdf", "application/pdf", files.eicar_pdf(), 422, "malware_detected"),
    ],
)  # fmt: skip
def test_upload_validation_rejects_and_audits(
    invited, owner_engine, name: str, mime: str, data: bytes, status: int, reason: str
) -> None:
    portal = accepted(invited())
    portal.consent()
    portal.complete_information()
    r = portal.upload("RESUME", data, name=name, mime=mime)
    assert r.status_code == status, r.text
    assert r.json()["reason"] == reason
    assert portal.get("/documents").json() == []
    with Session(owner_engine) as db:
        assert not db.execute(
            select(CandidateDocument).where(CandidateDocument.case_id == portal.case["id"])
        ).first()
    rejected = [r for r in audit_rows(owner_engine, portal.case["id"])
                if r.action == "document.upload_rejected"]  # fmt: skip
    assert rejected and rejected[-1].details["reason"] == reason
    assert rejected[-1].outcome == "FAILURE"


def test_oversized_upload_is_refused_before_reading(
    app: FastAPI, invited, settings: Settings
) -> None:
    portal = accepted(invited())
    portal.consent()
    portal.complete_information()
    big = files.pdf(extra=b"0" * (settings.document_max_bytes + 1))
    r = portal.upload("RESUME", big)
    assert r.status_code == 413 and r.json()["reason"] == "file_too_large"


def test_versioning_preserves_original_files(
    app: FastAPI, invited, owner_engine, app_engine, settings: Settings
) -> None:
    portal = accepted(invited())
    portal.consent()
    portal.complete_information()
    v1, v2 = files.pdf("first"), files.pdf("second")
    doc = portal.upload("RESUME", v1, name="cv.pdf").json()
    assert (
        portal.upload(None, v1, path=f"/documents/{doc['id']}/versions").status_code == 409
    )  # dup
    r = portal.upload(None, v2, name="cv-updated.pdf", path=f"/documents/{doc['id']}/versions")
    assert r.status_code == 201, r.text
    body = r.json()
    assert [v["version_no"] for v in body["versions"]] == [2, 1]
    assert body["current_version"]["original_filename"] == "cv-updated.pdf"

    storage = app.state.document_storage
    with Session(owner_engine) as db:
        versions = list(
            db.execute(
                select(DocumentVersion)
                .where(DocumentVersion.document_id == doc["id"])
                .order_by(DocumentVersion.version_no)
            ).scalars()
        )
    assert [storage.get(v.storage_key) for v in versions] == [v1, v2]  # both originals kept
    for v in versions:
        raw = (Path(settings.document_storage_dir) / v.storage_key).read_bytes()
        assert b"%PDF" not in raw  # encrypted at rest
        assert v.encryption == "AES-256-GCM" and v.scan_status == "CLEAN"

    # Removing a document keeps its versions; versions are write-once in the database.
    assert portal.delete(f"/documents/{doc['id']}").status_code == 204
    assert portal.get("/documents").json() == []
    sql_fails(
        owner_engine, "write-once",
        "UPDATE document_versions SET sha256 = 'x' WHERE document_id = :d", {"d": doc["id"]},
    )  # fmt: skip
    # The runtime role has no DELETE privilege on versions at all.
    sql_fails(
        app_engine, "permission denied",
        "DELETE FROM document_versions WHERE document_id = :d", {"d": doc["id"]},
        org=portal.tenant.org_id,
    )  # fmt: skip


def test_staff_document_access_rules_and_access_log(
    invited, make_client, make_tenant, owner_engine
) -> None:
    portal = accepted(invited())
    portal.consent()
    portal.complete_information()
    original = files.pdf("synthetic identity")
    doc = portal.upload("IDENTITY_DOCUMENT", original, name="id card.pdf").json()
    version_id = doc["current_version"]["id"]
    base = f"/api/v1/cases/{portal.case['id']}"
    content = f"{base}/documents/{doc['id']}/versions/{version_id}/content"

    hr = staff(make_client, portal.tenant, "HR_RECRUITER")
    listing = hr.get(f"{base}/documents")
    assert listing.status_code == 200 and listing.json()[0]["label"] == "Identity document"
    assert hr.get(content).status_code == 403  # metadata only for HR
    assert hr.get(f"{base}/submission").status_code == 403

    analyst = staff(make_client, portal.tenant, "BGV_ANALYST")
    r = analyst.get(content)
    assert r.status_code == 200 and r.content == original
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("attachment;")
    assert "sandbox" in r.headers["content-security-policy"]
    assert r.headers["x-content-sha256"] == doc["current_version"]["sha256"]

    auditor = staff(make_client, portal.tenant, "AUDITOR")
    sub = auditor.get(f"{base}/submission")
    assert sub.status_code == 200
    assert sub.json()["employments"][0]["employer_name"] == EMPLOYMENT["employer_name"]
    assert sub.json()["consent_history"][0]["state"] == "GIVEN"

    # Other tenants cannot see anything.
    outsider = staff(make_client, make_tenant(("BGV_ANALYST",)), "BGV_ANALYST")
    assert outsider.get(f"{base}/documents").status_code == 404
    assert outsider.get(content).status_code == 404
    # Mismatched ids are not found.
    wrong = f"{base}/documents/{uuid.uuid4()}/versions/{version_id}/content"
    assert analyst.get(wrong).status_code == 404

    actions = [(r.action, r.actor_type) for r in audit_rows(owner_engine, portal.case["id"])]
    assert ("document.list_viewed", "USER") in actions
    assert ("document.downloaded", "USER") in actions
    assert ("candidate.submission_viewed", "USER") in actions
    assert ("document.uploaded", "CANDIDATE") in actions


def test_candidates_cannot_reach_other_cases(invited, make_tenant) -> None:
    t = make_tenant(("HR_RECRUITER", "BGV_ANALYST", "AUDITOR"))
    a, b = accepted(invited(tenant=t)), accepted(invited(tenant=t))
    for p in (a, b):
        p.consent()
        p.complete_information()
    b_emp = b.get("/employments").json()[0]["id"]
    b_doc = b.upload("RESUME", files.pdf("b resume")).json()
    assert a.put(f"/employments/{b_emp}", EMPLOYMENT).status_code == 404
    assert a.delete(f"/employments/{b_emp}").status_code == 404
    assert (
        a.upload(None, files.pdf("x"), path=f"/documents/{b_doc['id']}/versions").status_code == 404
    )
    assert a.delete(f"/documents/{b_doc['id']}").status_code == 404
    linked = a.upload("EXPERIENCE_LETTER", files.pdf("y"), employment_id=b_emp)
    assert linked.status_code == 422
    assert a.get("/documents").json() == []
