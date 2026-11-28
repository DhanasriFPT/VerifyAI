"""Document screening vocabulary and the provider contract.

Screening is automated, preliminary and local. It never draws a conclusion about a document:
providers report *indicators* with a severity, and a person decides what they mean. Severity
describes how much attention an indicator deserves; it is not a probability or a score.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from verifyai.modules.screening.statements import NO_SUSPICIOUS_INDICATORS, SUSPICIOUS_INDICATORS

CONFIG_VERSION = "screening-v1"


class Severity(StrEnum):
    INFORMATIONAL = "INFORMATIONAL"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


SEVERITY_ORDER = {Severity.INFORMATIONAL: 0, Severity.LOW: 1, Severity.MEDIUM: 2, Severity.HIGH: 3}


class ScreeningResult(StrEnum):
    NO_SUSPICIOUS_INDICATORS_DETECTED = "NO_SUSPICIOUS_INDICATORS_DETECTED"
    SUSPICIOUS_INDICATORS_DETECTED = "SUSPICIOUS_INDICATORS_DETECTED"
    MANUAL_REVIEW_REQUIRED = "MANUAL_REVIEW_REQUIRED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    ANALYSIS_NOT_AVAILABLE = "ANALYSIS_NOT_AVAILABLE"


RESULT_MEANING: dict[ScreeningResult, str] = {
    ScreeningResult.NO_SUSPICIOUS_INDICATORS_DETECTED: NO_SUSPICIOUS_INDICATORS,
    ScreeningResult.SUSPICIOUS_INDICATORS_DETECTED: SUSPICIOUS_INDICATORS,
    ScreeningResult.MANUAL_REVIEW_REQUIRED: (
        "The automated checks found characteristics a person should look at before relying on "
        "this document."
    ),
    ScreeningResult.INSUFFICIENT_EVIDENCE: (
        "The document could not be read well enough for the automated checks to be meaningful."
    ),
    ScreeningResult.ANALYSIS_NOT_AVAILABLE: "The automated checks could not be run on this file.",
}


class CheckStatus(StrEnum):
    COMPLETED = "COMPLETED"
    NOT_AVAILABLE = "NOT_AVAILABLE"  # the tool is not installed/configured here
    SKIPPED = "SKIPPED"  # does not apply (e.g. PDF checks on an image) or nothing to check yet
    FAILED = "FAILED"


class RunStatus(StrEnum):
    COMPLETED = "COMPLETED"
    COMPLETED_WITH_ERRORS = "COMPLETED_WITH_ERRORS"
    FAILED = "FAILED"


class RunTrigger(StrEnum):
    PROCESSING = "PROCESSING"
    RERUN = "RERUN"
    BACKFILL = "BACKFILL"


def now() -> datetime:
    return datetime.now(UTC)


@dataclass
class Finding:
    """One indicator for a person to interpret. Never a verdict."""

    code: str
    severity: Severity
    title: str
    explanation: str
    recommended_action: str
    method: str
    limitations: str
    evidence: dict[str, Any] = field(default_factory=dict)
    page: int | None = None
    region: dict[str, float] | None = None


@dataclass
class Artifact:
    """A generated visual (e.g. a region overlay). Stored encrypted, served only to authorised
    users, labelled "Automated forensic-screening indicator. Human interpretation is required."."""

    name: str
    kind: str  # REGION_OVERLAY | ELA_HEATMAP | TEMPLATE_OVERLAY
    page: int
    data: bytes
    content_type: str = "image/png"


@dataclass(frozen=True)
class TemplateRef:
    """An active internal reference template version (the organisation's own sample)."""

    id: str
    name: str
    version_no: int
    issuer_name: str | None
    image: bytes  # PNG of page 1 of the sample
    regions: tuple[dict[str, Any], ...] = ()
    expected_labels: tuple[str, ...] = ()
    label_positions: dict[str, list[float]] = field(default_factory=dict)
    fonts: tuple[str, ...] = ()


@dataclass
class CheckResult:
    provider: str
    tool: str
    tool_version: str
    status: CheckStatus
    result_code: str
    summary: str
    findings: list[Finding] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    artifacts: list[Artifact] = field(default_factory=list)
    started_at: datetime = field(default_factory=now)
    completed_at: datetime | None = None

    def as_json(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("findings")
        d.pop("artifacts")
        d["artifact_count"] = len(self.artifacts)
        d["status"] = self.status.value
        d["started_at"] = self.started_at.isoformat()
        d["completed_at"] = (self.completed_at or now()).isoformat()
        d["finding_count"] = len(self.findings)
        return d


@dataclass(frozen=True)
class Duplicate:
    document_id: str
    case_id: str
    case_reference: str
    label: str
    same_case: bool


@dataclass(frozen=True)
class ScreeningInput:
    """Everything a provider may look at. Providers never touch the database or the network."""

    data: bytes
    content_type: str
    filename: str
    document_type: str
    stored_sha256: str
    size_bytes: int
    scan_status: str
    scan_engine: str
    scanned_at: datetime | None
    duplicates: tuple[Duplicate, ...] = ()
    # Latest automated reading of this version (None = not read yet).
    ocr: dict[str, Any] | None = None
    # Issue date on the document as extracted (and possibly corrected by a reviewer), ISO.
    issue_date: str | None = None
    max_pages: int = 50
    # Extracted values of this version (reviewed value when a person corrected it).
    fields: dict[str, str] = field(default_factory=dict)
    # Active reference templates for this document type in the organisation.
    templates: tuple[TemplateRef, ...] = ()


class DocumentAnalysisProvider(ABC):
    """One independent screening check. Must not raise: failures become a FAILED result."""

    name: str

    @abstractmethod
    def run(self, inp: ScreeningInput) -> CheckResult: ...

    def safe_run(self, inp: ScreeningInput) -> CheckResult:
        started = now()
        try:
            result = self.run(inp)
        except Exception as exc:  # a broken check must not stop the others
            result = CheckResult(
                self.name,
                self.name,
                "-",
                CheckStatus.FAILED,
                f"{self.name.upper()}_FAILED",
                "The check could not complete.",
                errors=[type(exc).__name__],
            )
        result.started_at = started
        result.completed_at = now()
        return result


def overall_result(checks: list[CheckResult]) -> ScreeningResult:
    """Severity-led summary of the checks (no scores, no probabilities)."""
    findings = [f for c in checks for f in c.findings]
    worst = max((SEVERITY_ORDER[f.severity] for f in findings), default=-1)
    if worst >= SEVERITY_ORDER[Severity.MEDIUM]:
        return ScreeningResult.SUSPICIOUS_INDICATORS_DETECTED
    if worst == SEVERITY_ORDER[Severity.LOW]:
        return ScreeningResult.MANUAL_REVIEW_REQUIRED
    ran = [c for c in checks if c.status == CheckStatus.COMPLETED]
    if not ran:
        return ScreeningResult.ANALYSIS_NOT_AVAILABLE
    if any(c.result_code in ("OCR_UNREADABLE", "OCR_FAILED") for c in checks):
        return ScreeningResult.INSUFFICIENT_EVIDENCE
    return ScreeningResult.NO_SUSPICIOUS_INDICATORS_DETECTED
