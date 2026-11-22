/** The only preliminary outcomes VerifyAI may produce. Never "verified", "passed" or "failed". */
export type PreliminaryOutcome = 'NO_MISMATCH_DETECTED' | 'REVIEW_REQUIRED' | 'INCOMPLETE';

/** Display status: an outcome, or NOT_STARTED when no preliminary review has run yet. */
export type PreliminaryStatus = PreliminaryOutcome | 'NOT_STARTED';

export type StatusTone = 'ok' | 'review' | 'incomplete' | 'error' | 'neutral' | 'ai';

/** Precedence: INCOMPLETE > REVIEW_REQUIRED > NO_MISMATCH_DETECTED. */
export const OUTCOME_PRECEDENCE: readonly PreliminaryOutcome[] = [
  'INCOMPLETE',
  'REVIEW_REQUIRED',
  'NO_MISMATCH_DETECTED',
];

export const PRELIMINARY_STATUS_PRESENTATION: Record<
  PreliminaryStatus,
  { label: string; tone: StatusTone; description: string }
> = {
  NO_MISMATCH_DETECTED: {
    label: 'No mismatch detected',
    tone: 'ok',
    description:
      'Required checks were completed and VerifyAI detected no configured mismatch. Authoritative verification is still required.',
  },
  REVIEW_REQUIRED: {
    label: 'Review required',
    tone: 'review',
    description:
      'A discrepancy, ambiguity, unsupported claim or low-confidence extraction needs human review.',
  },
  INCOMPLETE: {
    label: 'Incomplete',
    tone: 'incomplete',
    description: 'Required information or evidence is missing, so the required checks cannot be completed.',
  },
  NOT_STARTED: {
    label: 'Not started',
    tone: 'neutral',
    description: 'The preliminary review has not run yet.',
  },
};

/** Kept for existing callers: presentation of the three outcomes only. */
export const OUTCOME_PRESENTATION: Record<PreliminaryOutcome, (typeof PRELIMINARY_STATUS_PRESENTATION)[PreliminaryOutcome]> = {
  NO_MISMATCH_DETECTED: PRELIMINARY_STATUS_PRESENTATION.NO_MISMATCH_DETECTED,
  REVIEW_REQUIRED: PRELIMINARY_STATUS_PRESENTATION.REVIEW_REQUIRED,
  INCOMPLETE: PRELIMINARY_STATUS_PRESENTATION.INCOMPLETE,
};

/** The API sends null when no preliminary review has run yet. */
export function toPreliminaryStatus(outcome: PreliminaryOutcome | null | undefined): PreliminaryStatus {
  return outcome ?? 'NOT_STARTED';
}
