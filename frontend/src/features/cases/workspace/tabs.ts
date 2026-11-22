import type { Me, Permission } from '../../auth/types';
import { hasPermission } from '../../auth/useAuth';
import type { CaseDetail } from '../api';

export type WorkspaceTab =
  | 'report'
  | 'evidence'
  | 'discrepancies'
  | 'documents'
  | 'ai-review'
  | 'clarifications'
  | 'activity'
  | 'details';

export interface TabDef {
  id: WorkspaceTab;
  label: string;
  /**
   * Shown only to users holding this permission. UX only: every request is authorised again
   * by the API, which also decides what data the tab receives.
   */
  permission: Permission;
}

/** Fixed order of the case workspace. */
export const TABS: readonly TabDef[] = [
  // HR receives approved reports only (enforced by the API).
  { id: 'report', label: 'Preliminary Report', permission: 'reports:read' },
  { id: 'evidence', label: 'Evidence Matrix', permission: 'discrepancies:read' },
  { id: 'discrepancies', label: 'Discrepancies', permission: 'discrepancies:read' },
  { id: 'documents', label: 'Documents', permission: 'cases:read' },
  // The AI workspace and the clarification workflow belong to the review roles (analyst, admin).
  { id: 'ai-review', label: 'AI Review', permission: 'reviews:read' },
  { id: 'clarifications', label: 'Clarifications', permission: 'reviews:read' },
  { id: 'activity', label: 'Activity', permission: 'cases:read' },
  { id: 'details', label: 'Case Details', permission: 'cases:read' },
];

export function isWorkspaceTab(value: string | null): value is WorkspaceTab {
  return TABS.some((t) => t.id === value);
}

export function visibleTabs(me: Me | null | undefined): TabDef[] {
  return TABS.filter((t) => hasPermission(me, t.permission));
}

/** Statuses in which candidate evidence has been submitted and processing has started. */
const SUBMITTED = new Set(['AI_PROCESSING', 'EXTRACTION_REVIEW']);

/**
 * Default tab: the Preliminary Report once a case has been processed; otherwise Documents when
 * the candidate has submitted, or Case Details for a new case.
 */
export function defaultTab(c: CaseDetail, allowed: readonly TabDef[]): WorkspaceTab {
  const can = (id: WorkspaceTab) => allowed.some((t) => t.id === id);
  const processed = c.preliminary_outcome !== null || (c.submitted_at !== null && !SUBMITTED.has(c.status));
  if (processed && can('report')) return 'report';
  if (c.submitted_at && can('documents')) return 'documents';
  return can('details') ? 'details' : (allowed[0]?.id ?? 'details');
}

/** The required report disclaimer wording. */
export const REPORT_DISCLAIMER =
  'This report is generated from candidate-provided information and supporting evidence. It is an AI-assisted preliminary review and is not authoritative background verification.';
