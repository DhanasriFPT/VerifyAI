"""Milestone 9: BGV analyst review - accept / reject a finding, comment, escalate.

Builds on the existing human-review workflow (resolutions, clarification requests = "request
more information"). Synthetic data only.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.integration import test_document_intelligence as _intelligence
from tests.integration.test_candidate_portal import audit_rows, sql_fails
from tests.integration.test_document_intelligence import staff
from tests.integration.test_human_review import (
    API,
    compared,
    disc,
    post,
    resolve,
    review_of,
    workspace,
)

pytestmark = pytest.mark.integration

case_ready = _intelligence.case_ready  # shared fixture: a submitted, analysed case


def note(
    client: Any, cid: str, did: str, kind: str, text: str = "Checked the payslip dates."
) -> Any:
    return post(client, f"/{cid}/discrepancies/{did}/notes", {"kind": kind, "note": text})


def test_review_shows_finding_evidence_values_confidence_and_reason(
    case_ready,
    make_client,
) -> None:
    _ctx, analyst, cid = compared(case_ready, make_client)
    view = workspace(analyst, cid)
    d = disc(view, "DESIGNATION_MISMATCH")
    assert d["title"] and d["explanation"]  # AI finding + reason
    docs = [e for e in d["evidence"] if e["source"] == "DOCUMENT"]
    assert docs and all(e["value"] for e in docs)  # extracted values
    assert all(0 <= e["confidence"] <= 1 for e in docs)  # confidence of each extracted value
    declared = [e for e in d["evidence"] if e["source"] == "CANDIDATE_DECLARED"]
    assert declared and all(e["confidence"] is None for e in declared)
    r = review_of(view, d["id"])
    assert r["notes"] == [] and r["escalated"] is False and r["can_decide"] is True
    assert view["review"]["escalated_count"] == 0


def test_accept_and_reject_finding(case_ready, make_client, owner_engine) -> None:
    _ctx, analyst, cid = compared(case_ready, make_client)
    view = workspace(analyst, cid)
    designation = disc(view, "DESIGNATION_MISMATCH")["id"]
    institution = disc(view, "INSTITUTION_MISMATCH")["id"]

    accepted = resolve(analyst, cid, designation, "REQUIRES_AUTHORITATIVE_VERIFICATION")
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["resolution"]["finding_decision"] == "STANDS"
    assert accepted.json()["state"] == "FOLLOW_UP"

    rejected = resolve(analyst, cid, institution, "NO_MATERIAL_DIFFERENCE")
    assert rejected.json()["resolution"]["finding_decision"] == "CLEARED"
    assert rejected.json()["state"] == "RESOLVED"

    view = workspace(analyst, cid)
    assert view["review"]["open_count"] == 0
    # The accepted finding keeps the case in review; nothing ever reads as "verified".
    assert view["review"]["reviewed_outcome"] == "REVIEW_REQUIRED"
    rows = [a for a in audit_rows(owner_engine, cid) if a.action == "discrepancy.resolved"]
    assert {a.details["finding_decision"] for a in rows} == {"STANDS", "CLEARED"}


def test_comment_is_internal_neutral_and_audited_without_text(
    case_ready,
    make_client,
    owner_engine,
) -> None:
    _ctx, analyst, cid = compared(case_ready, make_client)
    did = disc(workspace(analyst, cid), "DESIGNATION_MISMATCH")["id"]
    secret = "Spoke to HR about the designation history."
    r = note(analyst, cid, did, "COMMENT", secret)
    assert r.status_code == 201, r.text
    body = r.json()
    assert [n["kind"] for n in body["notes"]] == ["COMMENT"]
    assert body["notes"][0]["note"] == secret and body["notes"][0]["created_by_name"]
    assert body["state"] == "OPEN"  # a comment is not a decision

    assert note(analyst, cid, did, "COMMENT", "short").status_code == 422
    assert note(analyst, cid, did, "COMMENT", "The candidate looks fake to me.").status_code == 422

    audit = [a for a in audit_rows(owner_engine, cid) if a.action == "discrepancy.commented"]
    assert len(audit) == 1
    assert audit[0].details["note_length"] == len(secret)
    assert secret not in str(audit[0].details)

    # Internal: the candidate never receives comments (no clarification was created).
    assert analyst.get(f"{API}/{cid}/clarifications").json() == []


def test_escalation_needs_an_administrator_decision(
    case_ready,
    make_client,
    owner_engine,
) -> None:
    ctx, analyst, cid = compared(case_ready, make_client)
    view = workspace(analyst, cid)
    did = disc(view, "DESIGNATION_MISMATCH")["id"]
    other = disc(view, "INSTITUTION_MISMATCH")["id"]
    resolve(analyst, cid, other, "NO_MATERIAL_DIFFERENCE")

    r = note(analyst, cid, did, "ESCALATION", "Dates overlap with another employment record.")
    assert r.status_code == 201, r.text
    assert r.json()["escalated"] is True and r.json()["state"] == "ESCALATED"
    assert r.json()["can_decide"] is False
    assert (
        note(analyst, cid, did, "ESCALATION", "Escalating a second time here.").status_code == 409
    )

    view = workspace(analyst, cid)
    assert view["review"]["escalated_count"] == 1
    assert view["review"]["open_count"] == 1
    # A draft report can be generated, but it cannot be approved before the admin decides.
    draft = post(analyst, f"/{cid}/report")
    assert draft.status_code == 201, draft.text
    assert draft.json()["report"]["can_approve"] is False
    item = next(
        i for i in draft.json()["report"]["content"]["open_discrepancies"] if i["id"] == did
    )
    assert item["state"] == "ESCALATED"

    denied = resolve(analyst, cid, did, "NO_MATERIAL_DIFFERENCE")
    assert denied.status_code == 403
    rows = audit_rows(owner_engine, cid)
    assert any(
        a.action == "authz.permission_denied" and a.details["rule"] == "escalated_requires_admin"
        for a in rows
    )
    assert any(a.action == "discrepancy.escalated" for a in rows)

    admin = staff(make_client, ctx["tenant"].email("ADMIN"))
    assert review_of(workspace(admin, cid), did)["can_decide"] is True
    decided = resolve(admin, cid, did, "REQUIRES_AUTHORITATIVE_VERIFICATION")
    assert decided.status_code == 200, decided.text
    assert decided.json()["escalated"] is False and decided.json()["state"] == "FOLLOW_UP"
    cleared = [a for a in audit_rows(owner_engine, cid) if a.action == "discrepancy.resolved"]
    assert cleared[-1].details["cleared_escalation"] is True

    view = workspace(analyst, cid)
    assert view["review"]["escalated_count"] == 0 and view["review"]["open_count"] == 0
    assert review_of(view, did)["can_decide"] is True  # the analyst may act again afterwards
    final = post(analyst, f"/{cid}/report")
    assert final.status_code == 201 and final.json()["report"]["can_approve"] is True


def test_notes_authorization_and_write_once(
    case_ready,
    make_client,
    make_tenant,
    owner_engine,
) -> None:
    ctx, analyst, cid = compared(case_ready, make_client)
    did = disc(workspace(analyst, cid), "DESIGNATION_MISMATCH")["id"]
    assert note(ctx["hr"], cid, did, "COMMENT").status_code == 403
    auditor = staff(make_client, ctx["tenant"].email("AUDITOR"))
    assert note(auditor, cid, did, "COMMENT").status_code == 403
    other = staff(make_client, ctx["other_analyst"])
    assert note(other, cid, did, "ESCALATION").status_code == 403
    outsider = staff(make_client, make_tenant(("BGV_ANALYST",)).email("BGV_ANALYST"))
    assert note(outsider, cid, did, "COMMENT").status_code == 404
    assert note(analyst, cid, did, "DECISION").status_code == 422

    assert note(analyst, cid, did, "COMMENT").status_code == 201
    # Auditors read comments; they cannot add them.
    assert review_of(workspace(auditor, cid), did)["notes"][0]["kind"] == "COMMENT"
    sql_fails(owner_engine, "write-once",
              "UPDATE discrepancy_review_notes SET note = 'changed text here' WHERE case_id = :i",
              {"i": cid})  # fmt: skip
    sql_fails(owner_engine, "write-once",
              "DELETE FROM discrepancy_review_notes WHERE case_id = :i", {"i": cid})  # fmt: skip
