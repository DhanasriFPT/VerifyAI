"""Preliminary comparison end to end: completing extraction review, the deterministic rules on
reviewed values, evidence matrix, authorization, consent, immutability, tenant isolation, audit."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.conftest import csrf_headers
from tests.integration import test_document_intelligence as _intelligence
from tests.integration.test_candidate_portal import audit_rows, sql_fails
from tests.integration.test_document_intelligence import analysis_of, by_name, review, staff
from verifyai.modules.discrepancies.models import ComparisonRun, Discrepancy

pytestmark = pytest.mark.integration

case_ready = _intelligence.case_ready  # shared fixture: a submitted, analysed case

API = "/api/v1/cases"


def complete(client: TestClient, cid: str) -> Any:
    return client.post(f"{API}/{cid}/extraction-review/complete", headers=csrf_headers(client))


def rerun(client: TestClient, cid: str) -> Any:
    return client.post(f"{API}/{cid}/preliminary-review/run", headers=csrf_headers(client))


def approve_all(
    client: TestClient, cid: str, edits: dict[tuple[str, str], str] | None = None
) -> None:
    """Records a decision for every extracted value; ``edits`` corrects selected fields."""
    edits = edits or {}
    for doc in client.get(f"{API}/{cid}/intelligence").json()["documents"]:
        detail = analysis_of(client, cid, doc["document_type"])
        for f in detail["fields"]:
            key = (doc["document_type"], f["field_name"])
            if key in edits:
                r = review(client, cid, f, action="EDIT", value=edits[key],
                           reason="Synthetic correction from the original")  # fmt: skip
            elif f["value"] is not None:
                r = review(client, cid, f, action="APPROVE")
            else:
                continue
            assert r.status_code == 200, r.text


# The synthetic degree certificate's header line reads "Example State University" while the
# candidate declared "Example University" - a genuine difference for the rules to report.
UNIVERSITY_FIX = {("DEGREE_CERTIFICATE", "university"): "Example University"}


def rows_of(view: dict[str, Any], prefix: str) -> dict[str, dict[str, Any]]:
    section = next(s for s in view["run"]["sections"] if s["key"].startswith(prefix))
    return {r["key"]: r for r in section["rows"]}


def test_extraction_review_must_be_finished_first(case_ready, make_client) -> None:
    ctx = case_ready()
    cid = ctx["case"]["id"]
    analyst = staff(make_client, ctx["tenant"].email("BGV_ANALYST"))
    view = analyst.get(f"{API}/{cid}/preliminary-review").json()
    assert view["case_status"] == "EXTRACTION_REVIEW" and view["run"] is None
    assert view["can_complete_extraction_review"] is True and view["can_rerun"] is False
    assert view["pending_values"] > 0 and view["preliminary_outcome"] is None

    r = complete(analyst, cid)
    assert r.status_code == 422 and "still need a review decision" in r.json()["detail"]
    assert rerun(analyst, cid).status_code == 409  # only during preliminary review
    assert analyst.get(f"{API}/{cid}").json()["status"] == "EXTRACTION_REVIEW"


def test_reviewed_values_are_compared_and_outcome_set(
    case_ready, make_client, owner_engine
) -> None:
    ctx = case_ready()
    cid = ctx["case"]["id"]
    analyst = staff(make_client, ctx["tenant"].email("BGV_ANALYST"))
    approve_all(analyst, cid, UNIVERSITY_FIX)
    assert analyst.get(f"{API}/{cid}/preliminary-review").json()["pending_values"] == 0

    r = complete(analyst, cid)
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["case_status"] == "PRELIMINARY_REVIEW"
    assert view["preliminary_outcome"] == "NO_MISMATCH_DETECTED"
    run = view["run"]
    assert (run["run_no"], run["trigger"], run["ruleset_version"]) == (
        1,
        "EXTRACTION_REVIEW_COMPLETED",
        "prelim-rules-v2",
    )
    assert run["discrepancies"] == [] and len(run["input_digest"]) == 64
    assert {s["key"].split(":")[0] for s in run["sections"]} == {"identity", "employment",
                                                                "education"}  # fmt: skip

    emp = rows_of(view, "employment")
    assert emp["employer"]["result"] == "NO_MISMATCH_DETECTED"
    assert emp["designation"]["cells"][1]["value"] == "Software Engineer"
    edu = rows_of(view, "education")
    degree_cell = edu["degree"]["cells"][1]
    assert degree_cell["match"] == "NORMALIZED"
    assert degree_cell["mappings"] == ["DEGREE_ABBREVIATION"]
    # The analyst's corrected value is what was compared.
    uni = edu["university"]["cells"][1]
    assert (uni["value"], uni["review_status"], uni["match"]) == ("Example University", "EDITED",
                                                                 "EXACT")  # fmt: skip

    case = analyst.get(f"{API}/{cid}").json()
    assert case["status"] == "PRELIMINARY_REVIEW"
    assert case["preliminary_outcome"] == "NO_MISMATCH_DETECTED"

    rows = audit_rows(owner_engine, cid)
    actions = [r.action for r in rows]
    assert "extraction_review.completed" in actions
    change = [r for r in rows if r.action == "case.status_changed"][-1]
    assert (change.actor_type, change.details["to"]) == ("USER", "PRELIMINARY_REVIEW")
    done = next(r for r in rows if r.action == "comparison.completed")
    assert done.actor_type == "SYSTEM" and done.details["outcome"] == "NO_MISMATCH_DETECTED"
    assert done.details["ruleset_version"] == "prelim-rules-v2"
    # Audit details carry codes and counts only, never compared values.
    assert "Synthetic Candidate" not in str(done.details)
    assert "Example" not in str(done.details)


def test_differences_are_reported_with_evidence(case_ready, make_client, owner_engine) -> None:
    ctx = case_ready()
    cid = ctx["case"]["id"]
    analyst = staff(make_client, ctx["tenant"].email("BGV_ANALYST"))
    approve_all(analyst, cid, {("EXPERIENCE_LETTER", "designation"): "Senior Software Engineer"})
    view = complete(analyst, cid).json()
    assert view["preliminary_outcome"] == "REVIEW_REQUIRED"
    found = {d["code"]: d for d in view["run"]["discrepancies"]}
    assert set(found) == {"DESIGNATION_MISMATCH", "INSTITUTION_MISMATCH"}

    designation = found["DESIGNATION_MISMATCH"]
    assert designation["impact"] == "REVIEW_REQUIRED"
    sources = {e["source"]: e for e in designation["evidence"]}
    assert sources["CANDIDATE_DECLARED"]["value"] == "Software Engineer"
    doc_ref = sources["DOCUMENT"]
    assert doc_ref["value"] == "Senior Software Engineer" and doc_ref["review_status"] == "EDITED"
    letter = analysis_of(analyst, cid, "EXPERIENCE_LETTER")
    assert doc_ref["document_id"] == letter["document"]["id"]
    assert doc_ref["field_id"] == by_name(letter)["designation"]["id"]
    assert rows_of(view, "employment")["designation"]["result"] == "REVIEW_REQUIRED"
    # Deterministic assessment (cross-document rules): severity, action, values, sources.
    assert designation["severity"] == "LOW"
    assert designation["recommended_action"] == "MANUAL_REVIEW_REQUIRED"
    details = designation["details"]
    assert details["compared"] == "DECLARED_VS_DOCUMENT" and details["result"] == "MISMATCH"
    assert details["left"]["value"] == "Software Engineer"
    assert details["right"]["value"] == "Senior Software Engineer"
    assert details["sources"][0]["document_id"] == letter["document"]["id"]
    assert found["INSTITUTION_MISMATCH"]["severity"] == "MEDIUM"

    # Every stored discrepancy references evidence.
    with Session(owner_engine) as db:
        stored = list(db.execute(select(Discrepancy).where(Discrepancy.case_id == cid)).scalars())
        assert len(stored) == 2 and all(len(d.evidence) >= 1 for d in stored)

    # A re-run is a new, separate run computed from the same inputs.
    again = rerun(analyst, cid)
    assert again.status_code == 200, again.text
    run2 = again.json()["run"]
    assert run2["run_no"] == 2 and run2["trigger"] == "RERUN"
    assert run2["input_digest"] == view["run"]["input_digest"]
    assert [d["code"] for d in run2["discrepancies"]] == [
        d["code"] for d in view["run"]["discrepancies"]
    ]
    with Session(owner_engine) as db:
        assert len(list(db.execute(select(ComparisonRun).where(ComparisonRun.case_id == cid))
                        .scalars())) == 2  # fmt: skip
    # The comparison never changed the original AI value.
    assert by_name(analysis_of(analyst, cid, "EXPERIENCE_LETTER"))["designation"]["value"] == (
        "Software Engineer"
    )


def test_authorization(case_ready, make_client, make_tenant, owner_engine) -> None:
    ctx = case_ready()
    cid, t = ctx["case"]["id"], ctx["tenant"]
    analyst = staff(make_client, t.email("BGV_ANALYST"))
    approve_all(analyst, cid, UNIVERSITY_FIX)

    hr = ctx["hr"]
    assert hr.get(f"{API}/{cid}/preliminary-review").status_code == 403  # no discrepancies:read
    assert complete(hr, cid).status_code == 403

    auditor = staff(make_client, t.email("AUDITOR"))
    view = auditor.get(f"{API}/{cid}/preliminary-review").json()
    assert view["can_complete_extraction_review"] is False
    assert complete(auditor, cid).status_code == 403

    unassigned = staff(make_client, ctx["other_analyst"])
    assert complete(unassigned, cid).status_code == 403
    denied = [r for r in audit_rows(owner_engine, cid) if r.action == "authz.permission_denied"]
    assert denied[-1].details["attempted"] == "complete_extraction_review"

    outsider = staff(make_client, make_tenant(("BGV_ANALYST",)).email("BGV_ANALYST"))
    assert outsider.get(f"{API}/{cid}/preliminary-review").status_code == 404
    assert complete(outsider, cid).status_code == 404

    admin = staff(make_client, t.email("ADMIN"))
    assert complete(admin, cid).status_code == 200
    assert complete(admin, cid).status_code == 409  # already completed
    assert rerun(unassigned, cid).status_code == 403
    assert auditor.get(f"{API}/{cid}/preliminary-review").json()["run"]["run_no"] == 1
    viewed = [r for r in audit_rows(owner_engine, cid) if r.action == "preliminary_review.viewed"]
    assert viewed


def test_requires_active_consent(case_ready, make_client) -> None:
    ctx = case_ready()
    cid = ctx["case"]["id"]
    analyst = staff(make_client, ctx["tenant"].email("BGV_ANALYST"))
    approve_all(analyst, cid, UNIVERSITY_FIX)
    assert ctx["portal"].post("/consent/withdraw").status_code == 200
    r = complete(analyst, cid)
    assert r.status_code == 409 and r.json()["type"].endswith("consent_required")
    view = analyst.get(f"{API}/{cid}/preliminary-review").json()
    assert view["case_status"] == "EXTRACTION_REVIEW" and view["run"] is None  # rolled back


def test_comparison_history_is_write_once(case_ready, make_client, owner_engine) -> None:
    ctx = case_ready()
    cid = ctx["case"]["id"]
    analyst = staff(make_client, ctx["tenant"].email("BGV_ANALYST"))
    approve_all(analyst, cid)
    assert complete(analyst, cid).status_code == 200
    sql_fails(owner_engine, "write-once",
              "UPDATE comparison_runs SET outcome = 'NO_MISMATCH_DETECTED' WHERE case_id = :i",
              {"i": cid})  # fmt: skip
    sql_fails(owner_engine, "write-once", "DELETE FROM comparison_runs WHERE case_id = :i",
              {"i": cid})  # fmt: skip
    sql_fails(owner_engine, "write-once",
              "UPDATE discrepancies SET impact = 'REVIEW_REQUIRED' WHERE case_id = :i",
              {"i": cid})  # fmt: skip
    sql_fails(owner_engine, "write-once", "DELETE FROM discrepancies WHERE case_id = :i",
              {"i": cid})  # fmt: skip
    # A discrepancy without evidence cannot be stored at all.
    sql_fails(
        owner_engine, "evidence_required",
        "INSERT INTO discrepancies (organization_id, case_id, run_id, position, code, impact,"
        " subject_type, rule_id, title, explanation, evidence)"
        " SELECT organization_id, case_id, id, 99, 'NAME_MISMATCH', 'REVIEW_REQUIRED', 'CASE',"
        " 'r', 't', 'e', '[]'::jsonb FROM comparison_runs WHERE case_id = :i",
        {"i": cid},
    )  # fmt: skip
    # Only the three approved outcomes are storable.
    sql_fails(
        owner_engine, "outcome",
        "INSERT INTO comparison_runs (organization_id, case_id, run_no, ruleset_version, trigger,"
        " outcome, summary, matrix, input_digest, triggered_by)"
        " SELECT organization_id, case_id, 50, 'x', 'RERUN', 'PASSED', '{}', '[]', 'd',"
        " triggered_by FROM comparison_runs WHERE case_id = :i",
        {"i": cid},
    )  # fmt: skip
