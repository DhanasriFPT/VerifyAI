import { PRELIMINARY_STATUS_PRESENTATION, type PreliminaryOutcome, type TimelineItem } from '../../design-system';
import type { ActivityItem, EvidenceArea, EvidenceType, InvitationState } from './api';
import { CASE_STATUS_LABELS, type CaseStatus } from './caseStatus';

export const AREA_LABELS: Record<EvidenceArea, string> = {
  IDENTITY: 'Identity',
  EMPLOYMENT: 'Employment',
  EDUCATION: 'Education',
  UAN: 'UAN / EPFO (candidate-provided)',
};

export const EVIDENCE_LABELS: Record<EvidenceType, string> = {
  IDENTITY_DOCUMENT: 'Identity document',
  RESUME: 'Resume',
  OFFER_LETTER: 'Offer letter',
  EXPERIENCE_LETTER: 'Experience letter',
  RELIEVING_LETTER: 'Relieving letter',
  PAYSLIP: 'Payslip',
  DEGREE_CERTIFICATE: 'Degree certificate',
  MARKSHEET: 'Marksheet',
  UAN_EPFO_EVIDENCE: 'Candidate-provided UAN/EPFO evidence',
};

export const INVITATION_LABELS: Record<InvitationState, string> = {
  NOT_SENT: 'Not sent',
  SEND_PENDING: 'Sending',
  SENT: 'Sent, awaiting candidate',
  SEND_FAILED: 'Could not be sent',
  ACCEPTED: 'Opened by candidate',
  EXPIRED: 'Expired',
  REVOKED: 'Revoked',
  ACTIVE: 'Link active (shared by HR)',
  USED: 'Used (information submitted)',
};

function statusLabel(value: unknown): string {
  return typeof value === 'string' && value in CASE_STATUS_LABELS ? CASE_STATUS_LABELS[value as CaseStatus] : String(value);
}

function evidenceList(value: unknown): string {
  return Array.isArray(value) ? value.map((v) => EVIDENCE_LABELS[v as EvidenceType] ?? String(v)).join(', ') : '';
}

/** Human-readable timeline entry for a case audit event. */
export function toTimelineItem(item: ActivityItem): TimelineItem {
  const d = item.details;
  const base = { id: item.id, timestamp: item.occurred_at, actorType: item.actor_type, actorName: item.actor_name ?? undefined };
  switch (item.action) {
    case 'case.created':
      return { ...base, title: 'Case created', description: d.due_date ? `Due ${String(d.due_date)}` : undefined };
    case 'case.requirements_set': {
      const parts = [
        evidenceList(d.added) && `Added: ${evidenceList(d.added)}`,
        evidenceList(d.removed) && `Removed: ${evidenceList(d.removed)}`,
      ].filter(Boolean);
      return { ...base, title: 'Required evidence updated', description: parts.join('. ') || undefined };
    }
    case 'case.assigned':
      return { ...base, title: 'Assignment updated' };
    case 'case.invitation_sent':
      return { ...base, title: d.resend ? 'Invitation resent' : 'Invitation sent to candidate' };
    case 'invitation.sent':
    case 'invitation.resent': {
      const verb = item.action === 'invitation.resent' ? 'resent' : 'sent';
      return d.email_mode === 'DEVELOPMENT'
        ? { ...base, title: `Invitation email ${verb} (development mailbox)`, description: 'Captured locally. Not delivered to the candidate.' }
        : { ...base, title: `Invitation ${verb} to candidate`, description: 'Accepted for delivery by the email provider.' };
    }
    case 'invitation.send_failed':
      return { ...base, title: 'Invitation could not be sent', description: 'The email provider did not accept the message.' };
    case 'invitation.expired':
      return { ...base, title: 'Expired invitation link was used' };
    case 'case.invitation_revoked':
      return { ...base, title: 'Previous invitation revoked' };
    case 'case.status_changed':
      return { ...base, title: `Status changed: ${statusLabel(d.from)} → ${statusLabel(d.to)}` };
    case 'case.cancelled':
      return { ...base, title: 'Case cancelled', description: d.reason ? `Reason: ${String(d.reason)}` : undefined };
    case 'candidate.invitation_accepted':
    case 'invitation.accepted':
      return { ...base, title: 'Candidate opened the invitation link' };
    case 'candidate.invitation_rejected':
      return { ...base, title: 'Invitation link could not be used', description: d.reason ? `Reason: ${String(d.reason).replace(/_/g, ' ')}` : undefined };
    case 'candidate.logout':
      return { ...base, title: 'Candidate signed out' };
    case 'consent.given':
      return { ...base, title: 'Consent given', description: d.notice_version ? `Notice version ${String(d.notice_version)}` : undefined };
    case 'consent.withdrawn':
      return { ...base, title: 'Consent withdrawn' };
    case 'candidate.profile_saved':
      return { ...base, title: 'Personal information saved' };
    case 'candidate.employment_added':
      return { ...base, title: 'Employer added' };
    case 'candidate.employment_updated':
      return { ...base, title: 'Employer updated' };
    case 'candidate.employment_removed':
      return { ...base, title: 'Employer removed' };
    case 'candidate.education_added':
      return { ...base, title: 'Qualification added' };
    case 'candidate.education_updated':
      return { ...base, title: 'Qualification updated' };
    case 'candidate.education_removed':
      return { ...base, title: 'Qualification removed' };
    case 'candidate.information_completed':
      return { ...base, title: 'Candidate information completed' };
    case 'candidate.submitted':
      return { ...base, title: 'Candidate submitted information and documents' };
    case 'candidate.submission_viewed':
      return { ...base, title: 'Candidate information viewed' };
    case 'document.uploaded':
      return { ...base, title: `Document uploaded: ${evidenceList([d.document_type])}` };
    case 'document.version_added':
      return { ...base, title: `New document version: ${evidenceList([d.document_type])}`, description: d.version_no ? `Version ${String(d.version_no)}` : undefined };
    case 'document.upload_rejected':
      return { ...base, title: 'File not accepted', description: d.reason ? `Reason: ${String(d.reason).replace(/_/g, ' ')}` : undefined };
    case 'document.removed':
      return { ...base, title: `Document removed by candidate: ${evidenceList([d.document_type])}` };
    case 'document.list_viewed':
      return { ...base, title: 'Document list viewed' };
    case 'document.downloaded':
      return { ...base, title: 'Document downloaded', description: d.version_no ? `Version ${String(d.version_no)}` : undefined };
    case 'document.analyzed': {
      const quality = d.quality ? String(d.quality).replace(/_/g, ' ').toLowerCase() : 'unknown';
      return { ...base, title: 'Document read automatically (preliminary)', description: `Quality: ${quality}${d.fields_found !== undefined ? ` · ${String(d.fields_found)} of ${String(d.fields_total)} fields found` : ''}` };
    }
    case 'processing.completed':
      return { ...base, title: 'Automated reading finished; ready for human review' };
    case 'processing.requested':
      return { ...base, title: 'Automated reading requested' };
    case 'processing.failed':
      return { ...base, title: 'Automated reading failed' };
    case 'processing.blocked_no_consent':
      return { ...base, title: 'Automated reading not started: consent not active' };
    case 'field.reviewed':
      return { ...base, title: `Extracted field reviewed: ${String(d.field_name)}`, description: d.action ? `Decision: ${String(d.action).toLowerCase()}` : undefined };
    case 'fields.accepted_automatically':
      return { ...base, title: 'Extracted values accepted automatically', description: `${String(d.accepted)} accepted · ${String(d.not_clear)} could not be read clearly` };
    case 'extraction_review.completed':
      return { ...base, title: 'Extraction review completed' };
    case 'comparison.completed': {
      const outcome = typeof d.outcome === 'string' && d.outcome in PRELIMINARY_STATUS_PRESENTATION ? PRELIMINARY_STATUS_PRESENTATION[d.outcome as PreliminaryOutcome].label : String(d.outcome);
      return { ...base, title: 'Preliminary comparison run (fixed rules)', description: `Outcome: ${outcome}${d.findings !== undefined ? ` · ${String(d.findings)} item(s) for review` : ''}` };
    }
    case 'agent.run': {
      const name = String(d.agent ?? '').replace(/_/g, ' ').toLowerCase();
      const status = String(d.status ?? '').replace(/_/g, ' ').toLowerCase();
      return { ...base, title: `AI agent ${d.trigger === 'RETRY' ? 'retried' : 'run'}: ${name}`, description: `Result: ${status} (recommendation only)` };
    }
    case 'preliminary_review.viewed':
      return { ...base, title: 'Preliminary comparison viewed' };
    case 'explanations.generated':
      return { ...base, title: 'AI explanations written for discrepancies', description: d.template_fallbacks ? `${String(d.template_fallbacks)} used standard wording` : undefined };
    case 'discrepancy.resolved':
      return { ...base, title: `Discrepancy resolved: ${String(d.resolution ?? '').replace(/_/g, ' ').toLowerCase()}`, description: d.code ? `Code: ${String(d.code)}` : undefined };
    case 'clarification.requested':
      return { ...base, title: 'Clarification requested from the candidate' };
    case 'clarification.viewed':
      return { ...base, title: 'Candidate viewed the clarification request' };
    case 'clarification.evidence_uploaded':
      return { ...base, title: 'Candidate added evidence for a clarification' };
    case 'clarification.responded':
      return { ...base, title: 'Candidate responded to the clarification' };
    case 'report.generated':
      return { ...base, title: `Preliminary report generated (version ${String(d.version_no)})` };
    case 'report.viewed':
      return { ...base, title: 'Preliminary report viewed' };
    case 'report.approved':
      return { ...base, title: `Preliminary report approved (version ${String(d.version_no)})` };
    case 'assistant.answered':
      return { ...base, title: 'Case assistant question answered', description: d.status ? `Result: ${String(d.status).replace(/_/g, ' ').toLowerCase()} · ${String(d.evidence_cited ?? 0)} evidence item(s) cited` : undefined };
    case 'authz.permission_denied':
      return { ...base, title: 'Change blocked: not permitted' };
    case 'system.seed_created':
      return { ...base, title: 'Synthetic demo case created' };
    case 'system.seed_corrected':
      return { ...base, title: 'Synthetic demo data corrected' };
    default:
      return { ...base, title: item.action };
  }
}
