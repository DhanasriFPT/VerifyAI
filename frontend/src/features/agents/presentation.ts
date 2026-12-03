import type { StatusTone } from '../../design-system';

/** How each kind of finding is shown (never a verdict about a document or a person). */
export const FINDING_LABEL: Record<string, { label: string; tone: StatusTone }> = {
  MATCH: { label: 'Values agree', tone: 'ok' },
  VARIATION_DETECTED: { label: 'Written differently', tone: 'review' },
  MINOR_VARIATION: { label: 'Written differently', tone: 'review' },
  DISCREPANCY: { label: 'Values differ', tone: 'review' },
  MISSING_EVIDENCE: { label: 'Document missing', tone: 'incomplete' },
  INSUFFICIENT_INFORMATION: { label: 'Not enough information', tone: 'incomplete' },
};

export const AGENT_STATUS: Record<string, { label: string; tone: StatusTone }> = {
  COMPLETED: { label: 'Completed', tone: 'ok' },
  INSUFFICIENT_EVIDENCE: { label: 'Not enough evidence', tone: 'incomplete' },
  SKIPPED: { label: 'Skipped', tone: 'neutral' },
  ERROR: { label: 'Could not finish', tone: 'error' },
};

/** "GRADUATION_YEAR" -> "Graduation year" */
export function checkName(code: string): string {
  const t = code.replace(/_/g, ' ').toLowerCase();
  return t.charAt(0).toUpperCase() + t.slice(1);
}

/** Orders review work only; it never rates a candidate. */
export const PRIORITY_LABEL: Record<string, string> = {
  LOW_REVIEW_PRIORITY: 'Low',
  MEDIUM_REVIEW_PRIORITY: 'Medium',
  HIGH_REVIEW_PRIORITY: 'High',
};
