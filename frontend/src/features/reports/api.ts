import { useQuery } from '@tanstack/react-query';
import type { PreliminaryOutcome } from '../../design-system';
import { apiFetch } from '../../lib/api';
import type { CaseStatus } from '../cases/caseStatus';

export type ReportStatus = 'DRAFT' | 'APPROVED';

/** Mirrors backend/src/verifyai/modules/reports/schemas.py. Cancelled cases are excluded. */
export interface FindingTypeCount {
  code: string;
  title: string;
  count: number;
}

export interface ReportsSummary {
  total_cases: number;
  processing: number;
  reports: number;
  no_mismatch_detected: number;
  review_required: number;
  incomplete: number;
  approved: number;
  awaiting_approval: number;
  findings_by_type: FindingTypeCount[];
}

export interface ReportListItem {
  report_id: string;
  case_id: string;
  case_reference: string;
  candidate_name: string;
  candidate_code: string;
  case_status: CaseStatus;
  outcome: PreliminaryOutcome;
  report_status: ReportStatus;
  version_no: number;
  findings: number;
  open_findings: number;
  case_created_at: string;
  report_generated_at: string;
  approved_at: string | null;
  last_updated_at: string;
  is_synthetic: boolean;
}

export interface ReportsOverview {
  summary: ReportsSummary;
  items: ReportListItem[];
}

export interface ReportFilters {
  outcome?: string;
  status?: string;
  q?: string;
}

export function useReports(filters: ReportFilters) {
  const params = new URLSearchParams();
  if (filters.outcome) params.set('outcome', filters.outcome);
  if (filters.status) params.set('status', filters.status);
  if (filters.q) params.set('q', filters.q);
  const qs = params.toString();
  return useQuery({
    queryKey: ['reports', 'list', filters],
    queryFn: ({ signal }) => apiFetch<ReportsOverview>(`/reports${qs ? `?${qs}` : ''}`, { signal }),
  });
}
