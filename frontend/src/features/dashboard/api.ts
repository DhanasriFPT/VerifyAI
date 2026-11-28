import { useQuery } from '@tanstack/react-query';
import type { PreliminaryOutcome } from '../../design-system';
import { apiFetch } from '../../lib/api';
import type { CaseStatus } from '../cases/caseStatus';

export interface DashboardSummary {
  total_cases: number;
  awaiting_consent: number;
  awaiting_documents: number;
  ai_processing: number;
  extraction_review: number;
  review_required: number;
  clarification_pending: number;
  ready_for_human_verification: number;
  completed_preliminary_reviews: number;
  /** Open cases by preliminary outcome (closed and cancelled cases excluded). */
  no_mismatch_detected: number;
  incomplete: number;
  /** Current documents of open cases with values awaiting review or a reading-quality issue. */
  documents_requiring_review: number;
}

export interface QueueItem {
  case_id: string;
  case_reference: string;
  candidate_name: string;
  status: CaseStatus;
  /** null = preliminary review not started. */
  preliminary_outcome: PreliminaryOutcome | null;
  assigned_analyst_name: string | null;
  status_changed_at: string;
}

export interface AnalystQueues {
  my_queue: QueueItem[];
  unassigned: QueueItem[];
  awaiting_candidate: QueueItem[];
}

export function useDashboardSummary() {
  return useQuery({
    queryKey: ['dashboard', 'summary'],
    queryFn: ({ signal }) => apiFetch<DashboardSummary>('/dashboard/summary', { signal }),
  });
}

export function useAnalystQueues(enabled: boolean) {
  return useQuery({
    queryKey: ['dashboard', 'queues'],
    queryFn: ({ signal }) => apiFetch<AnalystQueues>('/dashboard/queues', { signal }),
    enabled,
  });
}

export interface QualityIssue {
  case_id: string;
  case_reference: string;
  document_id: string;
  document_label: string;
  quality: 'LOW_QUALITY' | 'INCOMPLETE' | 'UNREADABLE';
}

export type AttentionReason = 'REVIEW_REQUIRED' | 'INCOMPLETE' | 'CLARIFICATION_PENDING' | 'EXTRACTION_REVIEW' | 'OVERDUE';

export interface AttentionCase extends QueueItem {
  reason: AttentionReason;
  due_date: string | null;
}

export interface ReviewerActivity {
  occurred_at: string;
  action: string;
  actor_name: string | null;
  case_id: string;
  case_reference: string;
}

export interface DashboardOverview {
  recent_cases: QueueItem[] | null;
  document_quality: { counts: Record<string, number>; issues: QualityIssue[] } | null;
  open_discrepancies: { total: number; cases: number; by_code: Record<string, number> } | null;
  processing_status: {
    cases_queued: number;
    oldest_queued_minutes: number | null;
    analyses_last_7_days_completed: number;
    analyses_last_7_days_with_errors: number;
    analyses_last_7_days_failed: number;
    documents_awaiting_analysis: number;
  } | null;
  attention_cases?: AttentionCase[] | null;
  reviewer_activity?: ReviewerActivity[] | null;
}

export function useDashboardOverview() {
  return useQuery({
    queryKey: ['dashboard', 'overview'],
    queryFn: ({ signal }) => apiFetch<DashboardOverview>('/dashboard/overview', { signal }),
  });
}
