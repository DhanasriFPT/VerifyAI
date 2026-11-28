import { formatDate } from '../../lib/format';
import type { CaseDetail } from './api';
import type { CaseStatus } from './caseStatus';

/** The case journey (spec: Candidate Created -> ... -> Preliminary Report). */
export const CASE_STEPS = [
  { label: 'Candidate created', hint: 'Case created for the candidate' },
  { label: 'Consent provided', hint: 'Candidate reviewed the notice and gave consent' },
  { label: 'Details submitted', hint: 'Personal, employment and education details' },
  { label: 'Documents uploaded', hint: 'Supporting documents uploaded and submitted' },
  { label: 'Document processing', hint: 'Documents read automatically (OCR and extraction)' },
  { label: 'Checks completed', hint: 'Extracted values confirmed and comparison rules run' },
  { label: 'Human review', hint: 'A person decides every finding' },
  { label: 'Preliminary report', hint: 'Report approved by an analyst' },
] as const;

/** Index of the step each status is on (CASE_STEPS.length = all done; -1 = cancelled). */
const STEP_OF: Record<CaseStatus, number> = {
  DRAFT: 1,
  INVITED: 1,
  CONSENT_PENDING: 1,
  INFORMATION_PENDING: 2,
  DOCUMENTS_PENDING: 3,
  AI_PROCESSING: 4,
  EXTRACTION_REVIEW: 5,
  PRELIMINARY_REVIEW: 6,
  CLARIFICATION_REQUIRED: 6,
  ANALYST_REVIEW: 6,
  READY_FOR_AUTHORITATIVE_VERIFICATION: 8,
  PRELIMINARY_REVIEW_COMPLETED: 8,
  CANCELLED: -1,
};

export function caseStepIndex(status: CaseStatus): number {
  return STEP_OF[status];
}

/** Completed steps for a status (cancelled cases have none). */
export function caseStepsDone(status: CaseStatus): number {
  if (status === 'CANCELLED') return 0;
  return Math.min(STEP_OF[status], CASE_STEPS.length);
}

/** Steps with the dates the case records ("Completed 20 Nov 2026"), where known. */
export function caseStepsWithDates(c: CaseDetail): Array<{ label: string; hint: string; meta?: string }> {
  const dates: Array<string | null | undefined> = [
    c.created_at,
    c.consent?.given_at,
    c.information_completed_at,
    c.submitted_at,
  ];
  return CASE_STEPS.map((s, i) => ({ ...s, meta: dates[i] ? formatDate(dates[i]) : undefined }));
}
