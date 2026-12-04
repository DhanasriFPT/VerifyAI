"""Audit service. All writes go through the ``append_audit_log`` database function, which
serialises per-organization, computes the hash chain and enforces the tenant context."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from verifyai.core.logging import request_id_var
from verifyai.core.masking import sanitize


class ActorType(StrEnum):
    USER = "USER"
    CANDIDATE = "CANDIDATE"
    SYSTEM = "SYSTEM"
    AI = "AI"


class AuditOutcome(StrEnum):
    SUCCESS = "SUCCESS"
    FAILURE = "FAILURE"
    DENIED = "DENIED"


class AuditAction(StrEnum):
    LOGIN_SUCCEEDED = "auth.login_succeeded"
    LOGIN_FAILED = "auth.login_failed"
    LOGIN_LOCKED = "auth.account_locked"
    LOGOUT = "auth.logout"
    USER_CREATED = "user.created"
    # Organization registration, staff invitations, account status and password reset.
    # Raw tokens and passwords are never recorded.
    ORGANIZATION_REGISTERED = "organization.registered"
    USER_INVITED = "user.invited"
    USER_INVITATION_RESENT = "user.invitation_resent"
    USER_INVITATION_ACCEPTED = "user.invitation_accepted"
    USER_DISABLED = "user.disabled"
    USER_ENABLED = "user.enabled"
    ACCOUNT_TOKEN_REJECTED = "auth.account_token_rejected"  # noqa: S105 - action name
    PASSWORD_RESET_REQUESTED = "auth.password_reset_requested"  # noqa: S105
    PASSWORD_RESET_COMPLETED = "auth.password_reset_completed"  # noqa: S105
    PERMISSION_DENIED = "authz.permission_denied"
    AUDIT_CHAIN_VERIFIED = "audit.chain_verified"
    SEED_CREATED = "system.seed_created"
    SEED_CORRECTED = "system.seed_corrected"
    CANDIDATE_CREATED = "candidate.created"
    CANDIDATE_VIEWED = "candidate.viewed"
    CASE_CREATED = "case.created"
    CASE_VIEWED = "case.viewed"
    CASE_REQUIREMENTS_SET = "case.requirements_set"
    CASE_ASSIGNED = "case.assigned"
    # Superseded by INVITATION_SENT / INVITATION_RESENT (kept: older audit rows use it).
    CASE_INVITATION_SENT = "case.invitation_sent"
    CASE_INVITATION_REVOKED = "case.invitation_revoked"
    # Invitation lifecycle and email delivery. Raw tokens are never recorded.
    INVITATION_CREATED = "invitation.created"
    INVITATION_SEND_REQUESTED = "invitation.send_requested"
    INVITATION_SENT = "invitation.sent"
    INVITATION_SEND_FAILED = "invitation.send_failed"
    INVITATION_RESENT = "invitation.resent"
    INVITATION_OPENED = "invitation.opened"
    INVITATION_ACCEPTED = "invitation.accepted"
    INVITATION_EXPIRED = "invitation.expired"
    # Manually shared candidate links (Generate Candidate Link).
    INVITATION_REGENERATED = "invitation.regenerated"
    INVITATION_REVOKED = "invitation.revoked"
    INVITATION_USED = "invitation.used"
    CASE_STATUS_CHANGED = "case.status_changed"
    CASE_CANCELLED = "case.cancelled"
    # Candidate portal
    # Superseded by INVITATION_ACCEPTED (kept: older audit rows use it).
    CANDIDATE_INVITATION_ACCEPTED = "candidate.invitation_accepted"
    CANDIDATE_INVITATION_REJECTED = "candidate.invitation_rejected"
    CANDIDATE_SESSIONS_REVOKED = "candidate.sessions_revoked"
    CANDIDATE_LOGOUT = "candidate.logout"
    CONSENT_GIVEN = "consent.given"
    CONSENT_WITHDRAWN = "consent.withdrawn"
    CANDIDATE_PROFILE_SAVED = "candidate.profile_saved"
    CANDIDATE_EMPLOYMENT_ADDED = "candidate.employment_added"
    CANDIDATE_EMPLOYMENT_UPDATED = "candidate.employment_updated"
    CANDIDATE_EMPLOYMENT_REMOVED = "candidate.employment_removed"
    CANDIDATE_EDUCATION_ADDED = "candidate.education_added"
    CANDIDATE_EDUCATION_UPDATED = "candidate.education_updated"
    CANDIDATE_EDUCATION_REMOVED = "candidate.education_removed"
    CANDIDATE_INFORMATION_COMPLETED = "candidate.information_completed"
    CANDIDATE_SUBMITTED = "candidate.submitted"
    CANDIDATE_SUBMISSION_VIEWED = "candidate.submission_viewed"
    CANDIDATE_RECORD_REVIEWED = "candidate.record_reviewed"
    # Documents
    DOCUMENT_UPLOADED = "document.uploaded"
    DOCUMENT_VERSION_ADDED = "document.version_added"
    DOCUMENT_UPLOAD_REJECTED = "document.upload_rejected"
    DOCUMENT_REMOVED = "document.removed"
    DOCUMENT_LIST_VIEWED = "document.list_viewed"
    DOCUMENT_DOWNLOADED = "document.downloaded"
    # Document intelligence
    PROCESSING_REQUESTED = "processing.requested"
    PROCESSING_COMPLETED = "processing.completed"
    PROCESSING_FAILED = "processing.failed"
    PROCESSING_BLOCKED_NO_CONSENT = "processing.blocked_no_consent"
    DOCUMENT_ANALYZED = "document.analyzed"
    # Automated document screening (local checks; never a verdict).
    DOCUMENT_SCREENED = "document.screened"
    DOCUMENT_SCREENING_REQUESTED = "document.screening_requested"
    SCREENING_ARTIFACT_VIEWED = "screening.artifact_viewed"
    TEMPLATE_CREATED = "template.created"
    TEMPLATE_RETIRED = "template.retired"
    # External integrations (Zoho People). Never records tokens, codes or Zoho responses.
    INTEGRATION_CONNECT_STARTED = "integration.connect_started"
    INTEGRATION_CONNECTED = "integration.connected"
    INTEGRATION_TESTED = "integration.tested"
    INTEGRATION_DISCONNECTED = "integration.disconnected"
    INTEGRATION_MAPPING_UPDATED = "integration.mapping_updated"
    INTEGRATION_FIELDS_LISTED = "integration.fields_listed"
    INTEGRATION_EMPLOYEES_PREVIEWED = "integration.employees_previewed"
    INTEGRATION_EMPLOYEES_IMPORTED = "integration.employees_imported"
    INTEGRATION_CANDIDATE_LINKED = "integration.candidate_linked"
    CANDIDATE_UPDATED_FROM_INTEGRATION = "candidate.updated_from_integration"
    INTEGRATION_STATUS_MAPPING_UPDATED = "integration.status_mapping_updated"
    INTEGRATION_STATUS_PUSHED = "integration.status_pushed"
    INTEGRATION_STATUS_SYNC_RUN = "integration.status_sync_run"
    INTEGRATION_WEBHOOK_KEY_ISSUED = "integration.webhook_key_issued"
    INTEGRATION_WEBHOOK_KEY_REVOKED = "integration.webhook_key_revoked"
    INTEGRATION_WEBHOOK_RECEIVED = "integration.webhook_received"
    ANALYSIS_VIEWED = "analysis.viewed"
    FIELD_REVIEWED = "field.reviewed"
    # Preliminary comparison (deterministic rules)
    FIELDS_AUTO_ACCEPTED = "fields.accepted_automatically"
    EXTRACTION_REVIEW_COMPLETED = "extraction_review.completed"
    COMPARISON_COMPLETED = "comparison.completed"
    PRELIMINARY_REVIEW_VIEWED = "preliminary_review.viewed"
    # AI agents (recommendations only): agent, version, status, counts and references.
    AGENT_ANALYSIS_VIEWED = "agent.analysis_viewed"
    AGENT_RUN = "agent.run"
    # Human review and preliminary report
    EXPLANATIONS_GENERATED = "explanations.generated"
    DISCREPANCY_RESOLVED = "discrepancy.resolved"
    DISCREPANCY_COMMENTED = "discrepancy.commented"
    DISCREPANCY_ESCALATED = "discrepancy.escalated"
    CLARIFICATION_REQUESTED = "clarification.requested"
    CLARIFICATION_VIEWED = "clarification.viewed"
    CLARIFICATION_EVIDENCE_UPLOADED = "clarification.evidence_uploaded"
    CLARIFICATION_RESPONDED = "clarification.responded"
    REPORT_GENERATED = "report.generated"
    REPORT_VIEWED = "report.viewed"
    REPORT_APPROVED = "report.approved"
    # Case assistant
    ASSISTANT_ANSWERED = "assistant.answered"
    # VerifyAI Assistant (chat). Never the text of a question or answer.
    CHAT_STARTED = "chat.started"
    CHAT_ANSWERED = "chat.answered"
    CHAT_ARCHIVED = "chat.archived"
    CHAT_FEEDBACK = "chat.feedback"
    # Guides the assistant may quote.
    KNOWLEDGE_ADDED = "knowledge.added"
    KNOWLEDGE_APPROVED = "knowledge.approved"
    KNOWLEDGE_RETIRED = "knowledge.retired"


@dataclass(frozen=True)
class AuditEvent:
    action: AuditAction
    outcome: AuditOutcome
    actor_type: ActorType
    organization_id: uuid.UUID | None = None
    actor_id: uuid.UUID | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    case_id: uuid.UUID | None = None
    ip_address: str | None = None
    details: dict[str, Any] | None = None


def record(db: Session, event: AuditEvent) -> uuid.UUID:
    """Append an audit event inside the caller's transaction (it commits or rolls back with it)."""
    result = db.execute(
        text(
            "SELECT append_audit_log(:org, :actor_type, :actor_id, :action, :entity_type,"
            " :entity_id, :case_id, :outcome, :request_id, :ip, CAST(:details AS jsonb))"
        ),
        {
            "org": event.organization_id,
            "actor_type": event.actor_type.value,
            "actor_id": event.actor_id,
            "action": event.action.value,
            "entity_type": event.entity_type,
            "entity_id": event.entity_id,
            "case_id": event.case_id,
            "outcome": event.outcome.value,
            "request_id": request_id_var.get(),
            "ip": event.ip_address,
            "details": json.dumps(sanitize(event.details or {})),
        },
    )
    return uuid.UUID(str(result.scalar_one()))


@dataclass(frozen=True)
class ChainVerification:
    checked: int
    first_broken_seq: int | None

    @property
    def valid(self) -> bool:
        return self.first_broken_seq is None


def verify_chain(db: Session) -> ChainVerification:
    """Verify the hash chain of the organization in the current tenant context."""
    row = db.execute(text("SELECT checked, first_broken_seq FROM verify_audit_chain()")).one()
    return ChainVerification(checked=int(row.checked), first_broken_seq=row.first_broken_seq)
