"""Preliminary report: built deterministically from stored data, approved by an analyst.

The content is assembled from the case, consent, documents, the latest comparison run (matrix and
discrepancies), human resolutions, clarifications and the stored AI explanations (labelled as
AI-generated or template wording). Nothing in it is decided by AI.

* Generating a report (a new write-once version) requires ``reviews:manage`` and being the
  assigned analyst or an administrator, during preliminary or analyst review.
* Approval requires the same actor rule, the case in ANALYST_REVIEW, the latest version, a human
  decision on every discrepancy, and content identical to what the case data produces now
  (otherwise the report is out of date and must be regenerated). Approval stores the reviewed
  outcome on the case and hands it over for authoritative verification
  (READY_FOR_AUTHORITATIVE_VERIFICATION).
* Reading: people with ``discrepancies:read`` see the latest version (draft or approved); others
  with ``reports:read`` (HR) see approved reports only.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from verifyai.core.errors import (
    ConflictError,
    InvalidStateError,
    NotFoundError,
    UnprocessableError,
)
from verifyai.core.masking import mask_identifiers
from verifyai.modules.agents.report_section import ai_analysis
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import (
    ActorType,
    AuditAction,
    AuditEvent,
    AuditOutcome,
)
from verifyai.modules.candidate_portal.models import ConsentRecord
from verifyai.modules.cases.domain import (
    EVIDENCE_CATALOGUE,
    CaseStatus,
    EvidenceType,
    PreliminaryOutcome,
)
from verifyai.modules.cases.models import BgvCase, Candidate
from verifyai.modules.discrepancies import review as rv
from verifyai.modules.discrepancies.evidence import unchecked_fields
from verifyai.modules.discrepancies.models import ComparisonRun, Discrepancy
from verifyai.modules.discrepancies.review_domain import (
    FOLLOW_UP,
    REPORT_DISCLAIMER,
    RESOLUTION_LABELS,
    STANDARD_HUMAN_VERIFICATION,
    ReportStatus,
    ResolutionType,
    ReviewState,
    review_state,
)
from verifyai.modules.discrepancies.review_models import (
    ClarificationAttachment,
    PreliminaryReport,
    ReportApproval,
)
from verifyai.modules.discrepancies.review_schemas import ReportApprovalIn, ReportOut, ReportView
from verifyai.modules.discrepancies.rules import LOW_CONFIDENCE_THRESHOLD
from verifyai.modules.documents.models import CandidateDocument, DocumentVersion
from verifyai.modules.identity.models import User
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.identity.service import Principal
from verifyai.modules.intelligence.domain import FIELD_SPECS, ReviewStatus
from verifyai.modules.intelligence.models import DocumentAnalysis, ExtractedField
from verifyai.modules.intelligence.service import _case, can_review

REPORT_TITLE = "Preliminary background verification report"
APPROVAL_STATEMENT = (
    "I have reviewed this preliminary report and the evidence it references. It is based on "
    "candidate-provided information and submitted evidence, is not authoritative background "
    "verification and is not a hiring decision."
)
AUTOMATIC_NOTICE = (
    "The document values were accepted automatically and not individually checked by a person. A "
    "document can be misread: compare every difference with the original document."
)
MISSING_CODES = ("MISSING_DOCUMENT", "MISSING_FIELD")
UAN_CODES = ("UAN_EMPLOYER_MISMATCH", "UAN_PERIOD_MISMATCH")


def _iso(v: Any) -> str | None:
    return v.isoformat() if v is not None else None


def _digest(content: dict[str, Any]) -> str:
    payload = json.dumps(content, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def _user_name(db: Session, uid: uuid.UUID | None) -> str | None:
    if uid is None:
        return None
    return db.execute(select(User.full_name).where(User.id == uid)).scalar()


# --- content -------------------------------------------------------------------------------------


def _documents(db: Session, case_id: uuid.UUID) -> tuple[list[dict[str, Any]], dict[str, str]]:
    attached = set(
        db.execute(
            select(ClarificationAttachment.document_id).where(
                ClarificationAttachment.case_id == case_id
            )
        ).scalars()
    )
    docs = db.execute(
        select(CandidateDocument)
        .where(CandidateDocument.case_id == case_id, CandidateDocument.removed_at.is_(None))
        .order_by(CandidateDocument.created_at, CandidateDocument.id)
    ).scalars()
    out, refs = [], {}
    for i, doc in enumerate(docs, start=1):
        version = db.execute(
            select(DocumentVersion)
            .where(DocumentVersion.document_id == doc.id)
            .order_by(DocumentVersion.version_no.desc())
            .limit(1)
        ).scalar_one_or_none()
        if version is None:
            continue
        analysis = db.execute(
            select(DocumentAnalysis)
            .where(DocumentAnalysis.version_id == version.id)
            .order_by(DocumentAnalysis.run_no.desc())
            .limit(1)
        ).scalar_one_or_none()
        ref = f"D{i}"
        refs[str(doc.id)] = ref
        et = EvidenceType(doc.document_type)
        out.append({
            "ref": ref, "document_id": str(doc.id), "document_type": et.value,
            "label": EVIDENCE_CATALOGUE[et][1], "filename": version.original_filename,
            "version_no": version.version_no, "uploaded_at": _iso(version.uploaded_at),
            "sha256": version.sha256,
            "quality": analysis.quality if analysis else None,
            "received_as": "CLARIFICATION" if doc.id in attached else "SUBMISSION",
        })  # fmt: skip
    return out, refs


def _low_confidence_fields(
    db: Session, case_id: uuid.UUID, doc_refs: dict[str, str]
) -> list[dict[str, Any]]:
    rows = db.execute(
        select(ExtractedField, DocumentAnalysis.version_id)
        .join(DocumentAnalysis, DocumentAnalysis.id == ExtractedField.analysis_id)
        .where(
            ExtractedField.case_id == case_id,
            ExtractedField.value.is_not(None),
            ExtractedField.confidence < 0.75,
        )
        .order_by(ExtractedField.document_id, ExtractedField.field_name)
    ).all()
    out = []
    for f, _ in rows:
        ref = doc_refs.get(str(f.document_id))
        if ref is None:
            continue  # an earlier version or a removed document
        spec = FIELD_SPECS.get(f.field_name)
        out.append({
            "document_ref": ref, "field": spec.label if spec else f.field_name,
            "confidence": round(f.confidence, 2), "review_status": f.review_status,
            "below_comparison_threshold": f.confidence < LOW_CONFIDENCE_THRESHOLD,
        })  # fmt: skip
    return out


class _Evidence:
    """Numbers each distinct evidence reference (E1, E2, ...) across the report."""

    def __init__(self, doc_refs: dict[str, str]) -> None:
        self.doc_refs = doc_refs
        self.items: list[dict[str, Any]] = []
        self._keys: dict[str, str] = {}

    def ref(self, e: dict[str, Any]) -> str:
        key = json.dumps(
            [e.get("source"), e.get("entity_id"), e.get("document_id"), e.get("field_id"),
             e.get("field_name"), e.get("value"), e.get("document_type")],
            default=str,
        )  # fmt: skip
        if key not in self._keys:
            ref = f"E{len(self.items) + 1}"
            self._keys[key] = ref
            self.items.append({
                "ref": ref, "source": e.get("source"), "label": e.get("label"),
                "value": mask_identifiers(e["value"]) if e.get("value") else None,
                "field": e.get("field_name"),
                "document_ref": self.doc_refs.get(str(e.get("document_id"))),
                "page": e.get("page"),
                "source_text": mask_identifiers(e["evidence_text"])
                if e.get("evidence_text") else None,
                "review_status": e.get("review_status"),
            })  # fmt: skip
        return self._keys[key]


def _automatic_review(
    db: Session, case_id: uuid.UUID, doc_refs: dict[str, str]
) -> dict[str, Any] | None:
    """Values the system accepted or left out and no person checked (None: there are none)."""
    fields = unchecked_fields(db, case_id)
    if not fields:
        return None
    unclear = []
    for f in fields:
        if f.review_status == ReviewStatus.AUTO_EXCLUDED.value:
            spec = FIELD_SPECS.get(f.field_name)
            unclear.append({"document_ref": doc_refs.get(str(f.document_id)),
                            "field": spec.label if spec else f.field_name})  # fmt: skip
    return {"notice": AUTOMATIC_NOTICE, "accepted": len(fields) - len(unclear), "unclear": unclear}


def _section_rows(section: dict[str, Any]) -> list[dict[str, Any]]:
    labels = {c["key"]: c["label"] for c in section["columns"]}
    return [
        {
            "field": row["label"], "result": row["result"],
            "values": [
                {"source": labels.get(c["column"], c["column"]), "value": c["value"],
                 "match": c["match"]}
                for c in row["cells"] if c["match"] != "NOT_APPLICABLE"
            ],
        }
        for row in section["rows"]
    ]  # fmt: skip


def build_content(db: Session, case: BgvCase, run: ComparisonRun) -> dict[str, Any]:
    candidate = db.get(Candidate, case.candidate_id)
    assert candidate is not None
    consent = db.execute(
        select(ConsentRecord)
        .where(ConsentRecord.case_id == case.id)
        .order_by(ConsentRecord.given_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    documents, doc_refs = _documents(db, case.id)
    evidence = _Evidence(doc_refs)
    items = rv.run_discrepancies(db, run.id)
    history = rv.resolutions_by_discrepancy(db, [d.id for d in items])
    notes = rv.notes_by_discrepancy(db, [d.id for d in items])
    per_d, per_s = rv.latest_explanations(db, run.id)
    names = rv._names(db, {r.resolved_by for rs in history.values() for r in rs})
    outcome, open_count, follow_up = rv.reviewed_outcome_for(db, run)

    def ai(e: Any) -> dict[str, Any] | None:
        if e is None:
            return None
        return {"text": e.text, "generated_by": e.source, "model": f"{e.provider}:{e.model_id}",
                "prompt_version": e.prompt_version}  # fmt: skip

    def item(d: Discrepancy) -> dict[str, Any]:
        h = history.get(d.id, [])
        cur = h[0] if h else None
        res = ResolutionType(cur.resolution) if cur else None
        return {
            "id": str(d.id), "code": d.code, "title": d.title, "impact": d.impact,
            "subject_type": d.subject_type, "field": d.field_name, "rule_id": d.rule_id,
            "finding": d.explanation, "ai_explanation": ai(per_d.get(d.id)),
            "state": review_state(
                res, escalated=rv.is_escalated(notes.get(d.id, []), len(h))
            ).value,
            "resolution": {
                "type": cur.resolution, "label": RESOLUTION_LABELS[ResolutionType(cur.resolution)],
                "note": cur.note, "decided_by": names.get(cur.resolved_by),
                "decided_at": _iso(cur.created_at), "version_no": cur.version_no,
            } if cur else None,
            "evidence_refs": [evidence.ref(e) for e in d.evidence],
        }  # fmt: skip

    all_items = [item(d) for d in items]
    section_of = {str(d.id): rv.section_key_for(d) for d in items}
    sections = run.matrix

    def review_of(prefix: str) -> list[dict[str, Any]]:
        out = []
        for s in sections:
            if not s["key"].startswith(prefix):
                continue
            ids = [i["id"] for i in all_items if section_of[i["id"]] == s["key"]]
            out.append({
                "title": s["title"], "rows": _section_rows(s), "discrepancy_ids": ids,
                "ai_summary": ai(per_s.get(s["key"])),
            })  # fmt: skip
        return out

    uan_docs = [d for d in documents if d["document_type"] == EvidenceType.UAN_EPFO_EVIDENCE.value]
    uan_rows = []
    for s in sections:
        uan_cols = [c for c in s["columns"] if c.get("document_type") == "UAN_EPFO_EVIDENCE"]
        if not uan_cols:
            continue
        keys = {c["key"] for c in uan_cols}
        for row in s["rows"]:
            cells = [c for c in row["cells"] if c["column"] in keys or c["column"] == "candidate"]
            if any(c["column"] in keys and c["match"] != "NOT_APPLICABLE" for c in cells):
                uan_rows.append({
                    "field": f"{s['title']}: {row['label']}", "result": row["result"],
                    "values": [{"source": "Candidate declared" if c["column"] == "candidate"
                                else "UAN/EPFO evidence", "value": c["value"], "match": c["match"]}
                               for c in cells],
                })  # fmt: skip

    follow_up_items = [i for i in all_items if i["state"] != ReviewState.RESOLVED.value]
    requirements = list(STANDARD_HUMAN_VERIFICATION)
    for i in follow_up_items:
        why = i["resolution"]["label"] if i["resolution"] else "No decision recorded yet"
        requirements.append(f"{i['title']} ({why}).")

    clarifications = []
    for c in rv.clarifications_out(db, case.id):
        clarifications.append({
            "message": c.message, "requested_at": _iso(c.created_at),
            "discrepancy_ids": [str(x) for x in c.discrepancy_ids], "status": c.status,
            "response": c.response_text, "responded_at": _iso(c.responded_at),
            "attachments": [doc_refs.get(str(a.document_id)) for a in c.attachments],
        })  # fmt: skip

    content: dict[str, Any] = {
        "title": REPORT_TITLE,
        "disclaimer": REPORT_DISCLAIMER,
        "outcome": outcome.value,
        "candidate": {
            "name": candidate.full_name, "candidate_code": candidate.candidate_code,
            "position": candidate.position, "department": candidate.department,
        },
        "case": {
            "reference": case.case_reference,
            "assigned_analyst": _user_name(db, case.assigned_analyst_id),
            "assigned_hr": _user_name(db, case.assigned_hr_id),
            "created_at": _iso(case.created_at), "submitted_at": _iso(case.submitted_at),
            "comparison_run": run.run_no, "ruleset_version": run.ruleset_version,
            "comparison_outcome": run.outcome,
        },
        "consent": {
            "state": consent.state, "notice_version": consent.notice_version,
            "purpose": consent.purpose, "given_at": _iso(consent.given_at),
            "withdrawn_at": _iso(consent.withdrawn_at),
        } if consent else None,
        "documents_received": documents,
        "identity_review": review_of("identity"),
        "employment_review": review_of("employment:"),
        "education_review": review_of("education:"),
        "uan_review": {
            "documents": [d["ref"] for d in uan_docs], "rows": uan_rows,
            "discrepancy_ids": [i["id"] for i in all_items if i["code"] in UAN_CODES],
            "note": "Candidate-provided UAN/EPFO evidence was reviewed; it was not checked "
                    "with EPFO.",
        },
        "open_discrepancies": [i for i in all_items if i["state"] != ReviewState.RESOLVED.value],
        "resolved_discrepancies": [
            i for i in all_items if i["state"] == ReviewState.RESOLVED.value
        ],
        "missing_information": [
            {"id": i["id"], "title": i["title"], "finding": i["finding"], "state": i["state"]}
            for i in all_items if i["code"] in MISSING_CODES
        ],
        "low_confidence_fields": _low_confidence_fields(db, case.id, doc_refs),
        "human_verification_requirements": requirements,
        "clarifications": clarifications,
        "evidence_references": evidence.items,
        "counts": {"discrepancies": len(all_items), "open": open_count,
                   "follow_up": follow_up, "resolved": len(all_items) - open_count - follow_up},
        "ai_disclosure": (
            "Structured discrepancies come from deterministic comparison rules "
            f"({run.ruleset_version}). Explanations marked as AI-generated were written by an AI "
            "model from the discrepancy codes only and were checked against the product language "
            "policy. All decisions in this report were made by people."
        ),
    }  # fmt: skip
    automatic = _automatic_review(db, case.id, doc_refs)
    if automatic is not None:
        content["automatic_review"] = automatic
        content["ai_disclosure"] = content["ai_disclosure"].replace(
            "All decisions in this report were made by people.",
            "The document values were accepted automatically. Decisions on findings are made by "
            "people.",
        )
    # Added only when the AI agents were run, so other reports stay exactly as they were.
    analysis = ai_analysis(
        db, case, total=len(all_items), open_count=open_count, follow_up=follow_up
    )
    if analysis is not None:
        content["ai_analysis"] = analysis
    return content


# --- commands and queries ------------------------------------------------------------------------


def _latest(
    db: Session, case_id: uuid.UUID, *, approved_only: bool = False
) -> PreliminaryReport | None:
    stmt = select(PreliminaryReport).where(PreliminaryReport.case_id == case_id)
    if approved_only:
        stmt = stmt.join(ReportApproval, ReportApproval.report_id == PreliminaryReport.id)
    return db.execute(
        stmt.order_by(PreliminaryReport.version_no.desc()).limit(1)
    ).scalar_one_or_none()


def _report_out(db: Session, actor: Principal, case: BgvCase, rep: PreliminaryReport) -> ReportOut:
    approval = db.execute(
        select(ReportApproval).where(ReportApproval.report_id == rep.id)
    ).scalar_one_or_none()
    latest = _latest(db, case.id)
    is_latest = latest is not None and latest.id == rep.id
    run = rv.latest_run(db, case.id)
    is_current = bool(
        run is not None and run.id == rep.run_id
        and _digest(build_content(db, case, run)) == rep.content_sha256
    )  # fmt: skip
    _, open_count, _ = rv.reviewed_outcome_for(db, run) if run else (None, 0, 0)
    return ReportOut(
        id=rep.id, version_no=rep.version_no,
        status=ReportStatus.APPROVED if approval else ReportStatus.DRAFT,
        outcome=PreliminaryOutcome(rep.outcome), content=rep.content,
        content_sha256=rep.content_sha256, generated_by_name=_user_name(db, rep.generated_by),
        created_at=rep.created_at,
        approved_by_name=_user_name(db, approval.approved_by) if approval else None,
        approved_at=approval.created_at if approval else None,
        approval_statement=approval.statement if approval else None,
        is_latest=is_latest, is_current=is_current,
        can_approve=(
            approval is None and is_latest and is_current and open_count == 0
            and can_review(actor, case) and CaseStatus(case.status) in rv.ACTIVE_REVIEW
        ),
        case_status=CaseStatus(case.status),
    )  # fmt: skip


def view(db: Session, actor: Principal, case_id: uuid.UUID, ip: str | None) -> ReportView:
    case = _case(db, case_id)
    staff_reviewer = Permission.DISCREPANCIES_READ in actor.permissions
    rep = _latest(db, case.id, approved_only=not staff_reviewer)
    run = rv.latest_run(db, case.id)
    _, open_count, _ = rv.reviewed_outcome_for(db, run) if run else (None, 0, 0)
    if rep is not None:
        audit.record(
            db,
            rv._event(actor, AuditAction.REPORT_VIEWED, case.id, ip,
                      {"report_id": str(rep.id), "version_no": rep.version_no},
                      entity_type="preliminary_report", entity_id=rep.id),
        )  # fmt: skip
    return ReportView(
        report=_report_out(db, actor, case, rep) if rep else None,
        can_generate=staff_reviewer and can_review(actor, case)
        and CaseStatus(case.status) in rv.ACTIVE_REVIEW and run is not None,
        open_count=open_count,
    )  # fmt: skip


def generate(db: Session, actor: Principal, case_id: uuid.UUID, ip: str | None) -> ReportView:
    case = _case(db, case_id, lock=True)
    rv.require_actor(db, actor, case, ip, "generate_report")
    rv.require_active_review(case, "Generating the report")
    run = rv.latest_run(db, case.id)
    if run is None:
        raise InvalidStateError("Run the comparison first.")
    rv.ensure_analyst_review(db, actor, case, ip)
    _store(db, actor, case, run, ip)
    return view(db, actor, case.id, ip)


def draft(db: Session, case: BgvCase, run: ComparisonRun) -> None:
    """A draft written by the system. It stays a draft until a person approves it."""
    _store(db, None, case, run, None)


def _store(
    db: Session, actor: Principal | None, case: BgvCase, run: ComparisonRun, ip: str | None
) -> None:
    content = build_content(db, case, run)
    version_no = (
        db.execute(
            select(func.max(PreliminaryReport.version_no)).where(
                PreliminaryReport.case_id == case.id
            )
        ).scalar()
        or 0
    ) + 1
    rep = PreliminaryReport(
        organization_id=case.organization_id, case_id=case.id, run_id=run.id,
        version_no=version_no, outcome=content["outcome"], content=content,
        content_sha256=_digest(content),
        generated_by=actor.user_id if actor else None,
    )  # fmt: skip
    db.add(rep)
    db.flush()
    audit.record(
        db,
        AuditEvent(
            action=AuditAction.REPORT_GENERATED, outcome=AuditOutcome.SUCCESS,
            organization_id=case.organization_id,
            actor_type=ActorType.USER if actor else ActorType.SYSTEM,
            actor_id=actor.user_id if actor else None, entity_type="preliminary_report",
            entity_id=str(rep.id), case_id=case.id, ip_address=ip,
            details={"report_id": str(rep.id), "version_no": version_no, "outcome": rep.outcome,
                     "run_id": str(run.id), "content_sha256": rep.content_sha256,
                     "open": content["counts"]["open"]},
        ),
    )  # fmt: skip


def approve(
    db: Session, actor: Principal, case_id: uuid.UUID, report_id: uuid.UUID,
    body: ReportApprovalIn, ip: str | None,
) -> ReportView:  # fmt: skip
    case = _case(db, case_id, lock=True)
    rv.require_actor(db, actor, case, ip, "approve_report")
    # A report drafted by the system can be approved without any earlier human action.
    if CaseStatus(case.status) not in rv.ACTIVE_REVIEW:
        raise InvalidStateError("A report can only be approved during analyst review.")
    rep = db.get(PreliminaryReport, report_id)
    latest = _latest(db, case.id)
    if rep is None or rep.case_id != case.id:
        raise NotFoundError("Report not found")
    if latest is None or latest.id != rep.id:
        raise ConflictError("A newer version of this report exists. Review the latest version.")
    if db.execute(select(ReportApproval.id).where(ReportApproval.report_id == rep.id)).first():
        raise ConflictError("This report has already been approved.")
    if body.content_sha256 != rep.content_sha256:
        raise ConflictError("The report you reviewed is not this version. Reload and try again.")
    run = rv.latest_run(db, case.id)
    assert run is not None
    _, open_count, _ = rv.reviewed_outcome_for(db, run)
    if open_count:
        raise UnprocessableError(
            f"{open_count} discrepancy(ies) still need a decision before the report can be "
            "approved."
        )
    if run.id != rep.run_id or _digest(build_content(db, case, run)) != rep.content_sha256:
        raise ConflictError(
            "The case changed after this report was generated. Generate a new version first."
        )
    db.add(
        ReportApproval(
            organization_id=case.organization_id, case_id=case.id, report_id=rep.id,
            outcome=rep.outcome, content_sha256=rep.content_sha256,
            statement=APPROVAL_STATEMENT, approved_by=actor.user_id,
        )
    )  # fmt: skip
    rv.ensure_analyst_review(db, actor, case, ip)
    previous = case.preliminary_outcome
    case.preliminary_outcome = rep.outcome
    db.flush()
    audit.record(
        db,
        rv._event(actor, AuditAction.REPORT_APPROVED, case.id, ip,
                  {"report_id": str(rep.id), "version_no": rep.version_no,
                   "outcome": rep.outcome, "previous_outcome": previous,
                   "content_sha256": rep.content_sha256,
                   "follow_up": sum(1 for i in rep.content["open_discrepancies"]
                                    if i["resolution"] and i["resolution"]["type"]
                                    in {f.value for f in FOLLOW_UP})},
                  entity_type="preliminary_report", entity_id=rep.id),
    )  # fmt: skip
    rv.transition(
        db, actor, case, CaseStatus.READY_FOR_AUTHORITATIVE_VERIFICATION, ip, "report_approved"
    )
    db.flush()
    return view(db, actor, case.id, ip)
