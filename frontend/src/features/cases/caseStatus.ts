/** Case workflow statuses from the approved specification. */
export type CaseStatus =
  | 'DRAFT'
  | 'INVITED'
  | 'CONSENT_PENDING'
  | 'INFORMATION_PENDING'
  | 'DOCUMENTS_PENDING'
  | 'AI_PROCESSING'
  | 'EXTRACTION_REVIEW'
  | 'PRELIMINARY_REVIEW'
  | 'CLARIFICATION_REQUIRED'
  | 'ANALYST_REVIEW'
  | 'READY_FOR_AUTHORITATIVE_VERIFICATION'
  | 'PRELIMINARY_REVIEW_COMPLETED'
  | 'CANCELLED';

export const CASE_STATUS_LABELS: Record<CaseStatus, string> = {
  DRAFT: 'Draft',
  INVITED: 'Invited',
  CONSENT_PENDING: 'Awaiting consent',
  INFORMATION_PENDING: 'Awaiting information',
  DOCUMENTS_PENDING: 'Awaiting documents',
  AI_PROCESSING: 'AI processing',
  EXTRACTION_REVIEW: 'Extraction review',
  PRELIMINARY_REVIEW: 'Preliminary review',
  CLARIFICATION_REQUIRED: 'Clarification required',
  ANALYST_REVIEW: 'Analyst review',
  READY_FOR_AUTHORITATIVE_VERIFICATION: 'Ready for human verification',
  PRELIMINARY_REVIEW_COMPLETED: 'Preliminary review completed',
  CANCELLED: 'Cancelled',
};
