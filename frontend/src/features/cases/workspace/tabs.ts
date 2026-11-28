import type { Me, Permission } from '../../auth/types';
import { hasPermission } from '../../auth/useAuth';
import type { CaseDetail } from '../api';

export type WorkspaceTab =
  | 'overview'
  | 'details'
  | 'documents'
  | 'ai-review'
  | 'report'
  | 'evidence'
  | 'discrepancies'
  | 'human-review'
  | 'activity';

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
  { id: 'overview', label: 'Overview', permission: 'cases:read' },
  { id: 'details', label: 'Candidate Details', permission: 'cases:read' },
  { id: 'documents', label: 'Documents', permission: 'cases:read' },
  // Automated reading of the documents (classification, OCR, extraction) for review roles.
  { id: 'ai-review', label: 'Document Analysis', permission: 'reviews:read' },
  // HR receives approved reports only (enforced by the API).
  { id: 'report', label: 'Preliminary Report', permission: 'reports:read' },
  { id: 'evidence', label: 'Evidence Matrix', permission: 'discrepancies:read' },
  // Findings come from deterministic comparison rules; AI only writes the explanations.
  { id: 'discrepancies', label: 'Findings', permission: 'discrepancies:read' },
  { id: 'human-review', label: 'Human Review', permission: 'reviews:read' },
  { id: 'activity', label: 'Activity', permission: 'cases:read' },
];

/** Earlier tab ids that still open the right tab from old links. */
const ALIASES: Record<string, WorkspaceTab> = { clarifications: 'human-review' };

export function normalizeTab(value: string | null): string | null {
  return value !== null && value in ALIASES ? ALIASES[value] ?? value : value;
}

export function isWorkspaceTab(value: string | null): value is WorkspaceTab {
  return TABS.some((t) => t.id === value);
}

export function visibleTabs(me: Me | null | undefined): TabDef[] {
  return TABS.filter((t) => hasPermission(me, t.permission));
}

/** Default tab: the Overview, which says what needs attention and links to the right place. */
export function defaultTab(_c: CaseDetail, allowed: readonly TabDef[]): WorkspaceTab {
  return allowed.some((t) => t.id === 'overview') ? 'overview' : (allowed[0]?.id ?? 'overview');
}

/** The required report disclaimer wording. */
export const REPORT_DISCLAIMER =
  'This report is generated from candidate-provided information and supporting evidence. It is an AI-assisted preliminary review and is not authoritative background verification.';
