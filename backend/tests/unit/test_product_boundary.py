"""Guards the product boundary in source code.

VerifyAI only has three preliminary outcomes and must never encode pass/fail, fraud, fake,
rejection or hiring decisions in code, enums or UI copy.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCAN_DIRS = [ROOT / "backend" / "src", ROOT / "backend" / "alembic", ROOT / "frontend" / "src"]
EXTENSIONS = {".py", ".ts", ".tsx", ".sql", ".json", ".html", ".css"}
# The language-policy module legitimately lists the prohibited phrases.
ALLOWLIST = {
    ROOT / "backend" / "src" / "verifyai" / "ai" / "language_policy.py",
    # The specification's mandated screening statements, which name the forbidden conclusions
    # only to deny them ("does not establish that a document is ... fraudulent").
    ROOT / "backend" / "src" / "verifyai" / "modules" / "screening" / "statements.py",
}

FORBIDDEN_IDENTIFIERS = re.compile(
    r"\b(BGV_PASSED|BGV_FAILED|CANDIDATE_FAILED|CANDIDATE_PASSED|FRAUD(_DETECTED)?|FAKE|"
    r"FORGED|REJECTED|APPROVED_FOR_HIRE|NOT_HIREABLE|VERIFIED|RISK_SCORE|TRUST_SCORE)\b"
)
FORBIDDEN_UI_PHRASES = re.compile(
    r"(bgv passed|candidate failed|fraud|fake document|genuine document|approved for hire|"
    r"high[- ]risk candidate|trust score|risk score)",
    re.IGNORECASE,
)


def _is_test_file(p: Path) -> bool:
    # Tests legitimately name the prohibited terms in order to assert their absence.
    return ".test." in p.name or ".spec." in p.name or p.parent.name == "test"


def _files() -> list[Path]:
    """Shipped source only (not tests, not dependencies)."""
    return [
        p
        for d in SCAN_DIRS
        if d.exists()
        for p in d.rglob("*")
        if p.suffix in EXTENSIONS
        and p not in ALLOWLIST
        and "node_modules" not in p.parts
        and not _is_test_file(p)
    ]


def test_scan_includes_frontend_and_excludes_tests() -> None:
    files = _files()
    assert any("frontend" in p.parts for p in files)
    assert not any(_is_test_file(p) for p in files)


def test_scan_covers_source_files() -> None:
    assert len(_files()) > 10


def test_no_forbidden_outcome_identifiers() -> None:
    hits = [
        f"{p.relative_to(ROOT)}: {m.group(0)}"
        for p in _files()
        for m in FORBIDDEN_IDENTIFIERS.finditer(p.read_text(encoding="utf-8", errors="ignore"))
    ]
    assert not hits, hits


def test_no_forbidden_user_facing_phrases() -> None:
    hits = [
        f"{p.relative_to(ROOT)}: {m.group(0)}"
        for p in _files()
        for m in FORBIDDEN_UI_PHRASES.finditer(p.read_text(encoding="utf-8", errors="ignore"))
    ]
    assert not hits, hits
