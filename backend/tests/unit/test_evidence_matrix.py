"""Zoho Milestone 8: the evidence matrix carries a confidence per document value and a plain
reason per check (spec layout: Check / Candidate value / Document value / Source / Confidence /
Status / Reason). Synthetic data only."""

from __future__ import annotations

from tests.unit.test_discrepancy_rules import degree, doc, fld, letter, row, run
from verifyai.ai.language_policy import find_violations
from verifyai.modules.cases.domain import EvidenceType as E
from verifyai.modules.discrepancies.rules import CellMatch, RowResult


def test_document_cells_carry_confidence_and_declared_cells_do_not() -> None:
    r = run(letter(), degree())
    start = row(r, "employment:", "startDate")
    declared, letter_cell = start.cells
    assert declared.match == CellMatch.BASELINE and declared.confidence is None
    assert letter_cell.confidence == 0.95
    low = doc(E.EXPERIENCE_LETTER, {**{k: v.value for k, v in letter().fields.items()},
                                    "designation": fld("designation", "QA Engineer", conf=0.7)},
              emp="emp-1")  # fmt: skip
    cell = row(run(low), "employment:", "designation").cells[1]
    assert cell.confidence == 0.7 and cell.match == CellMatch.MISMATCH


def test_every_row_has_a_neutral_reason() -> None:
    r = run(letter(designation="QA Engineer"), degree(degree="B.Tech"))
    rows = [x for s in r.sections for x in s.rows]
    assert rows and all(x.reason for x in rows)
    for x in rows:
        assert find_violations(x.reason) == [], x.reason
    diff = row(r, "employment:", "designation")
    assert diff.result == RowResult.REVIEW_REQUIRED
    assert diff.reason == (
        "Candidate declared “Senior QA Engineer”; Experience letter shows “QA Engineer”."
    )
    same = row(r, "employment:", "employer")
    assert same.result == RowResult.NO_MISMATCH_DETECTED
    assert (
        same.reason == "The values agree after normalising the format (for example abbreviations)."
    )
    exact = row(r, "employment:", "employeeId")
    assert exact.reason == "The document values agree with the candidate's declared value."


def test_matrix_snapshot_is_json_ready_with_the_new_fields() -> None:
    m = run(letter()).matrix()
    cell = next(c for s in m for x in s["rows"] for c in x["cells"] if c["column"] != "candidate")
    assert isinstance(cell["confidence"], float)
    assert all(isinstance(x["reason"], str) for s in m for x in s["rows"])
