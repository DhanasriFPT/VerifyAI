"""Synthetic DEMO/TEST report scenarios: each produces its designed outcome and findings through
the real API, the seed is idempotent, and reports keep the preliminary product language."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
from fastapi import FastAPI

from tests.conftest import TEST_PASSWORD, login
from verifyai.demo.report_scenarios import REPORT_SCENARIOS, check, run_report_scenario

pytestmark = pytest.mark.integration

BY_KEY = {s.key: s for s in REPORT_SCENARIOS}


def _run(app: FastAPI, t: Any, scenario: Any) -> Any:
    if not scenario.process:
        app.state.settings = app.state.settings.model_copy(
            update={"process_documents_inline": False}
        )
    return run_report_scenario(app, scenario, TEST_PASSWORD, hr_email=t.email("HR_RECRUITER"),
                               analyst_email=t.email("BGV_ANALYST"))  # fmt: skip


def test_scenario_mix_matches_the_demo_brief() -> None:
    outcomes = [s.expected_outcome for s in REPORT_SCENARIOS]
    assert outcomes.count("NO_MISMATCH_DETECTED") == 4
    assert outcomes.count("REVIEW_REQUIRED") == 4
    assert outcomes.count("INCOMPLETE") == 3
    assert outcomes.count(None) == 1  # left in processing
    assert len({s.email for s in REPORT_SCENARIOS}) == len(REPORT_SCENARIOS)
    assert all(s.email.endswith("@synthetic-candidate.example.com") for s in REPORT_SCENARIOS)
    assert all("DEMO/TEST DATA" in s.position for s in REPORT_SCENARIOS)


@pytest.mark.parametrize("scenario", REPORT_SCENARIOS, ids=lambda s: s.key)
def test_report_scenario_produces_designed_outcome(
    app: FastAPI, make_tenant: Any, scenario: Any
) -> None:
    t = make_tenant()
    r = _run(app, t, scenario)
    assert not r.skipped
    assert check(scenario, r) == []
    if scenario.process:
        assert r.report == ("DRAFT" if scenario.review == "DRAFT" else "APPROVED")
    else:
        assert r.status == "AI_PROCESSING" and r.report is None


def test_low_confidence_is_not_reported_as_a_mismatch(app: FastAPI, make_tenant: Any) -> None:
    t = make_tenant()
    r = _run(app, t, BY_KEY["R3"])
    assert r.outcome == "REVIEW_REQUIRED"
    assert not any(c.endswith("_MISMATCH") for c in r.codes)


def test_seed_is_idempotent(app: FastAPI, make_tenant: Any, make_client: Any) -> None:
    t = make_tenant()
    first = _run(app, t, BY_KEY["N1"])
    again = _run(app, t, BY_KEY["N1"])
    assert not first.skipped and again.skipped
    hr = login(make_client(), t.email("HR_RECRUITER"))
    found = hr.get(f"/api/v1/candidates?q={BY_KEY['N1'].email}").json()["items"]
    assert len(found) == 1


def test_report_uses_preliminary_language(app: FastAPI, make_tenant: Any, make_client: Any) -> None:
    t = make_tenant()
    r = _run(app, t, BY_KEY["N1"])
    analyst = login(make_client(), t.email("BGV_ANALYST"))
    report = analyst.get(f"/api/v1/cases/{r.case_id}/report").json()["report"]
    assert report["outcome"] == "NO_MISMATCH_DETECTED"
    text = json.dumps(report["content"])
    assert not re.search(r"\b(VERIFIED|PASSED|PASS|FAILED)\b", text)
    assert "not authoritative background verification" in report["content"]["disclaimer"]
