import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '../../lib/api';

/** Mirrors backend modules/screening (local automated screening; never a verdict). */
export type ScreeningResult =
  | 'NO_SUSPICIOUS_INDICATORS_DETECTED'
  | 'SUSPICIOUS_INDICATORS_DETECTED'
  | 'MANUAL_REVIEW_REQUIRED'
  | 'INSUFFICIENT_EVIDENCE'
  | 'ANALYSIS_NOT_AVAILABLE';

export type Severity = 'INFORMATIONAL' | 'LOW' | 'MEDIUM' | 'HIGH';

export interface ScreeningCheck {
  provider: string;
  tool: string;
  tool_version: string;
  status: 'COMPLETED' | 'NOT_AVAILABLE' | 'SKIPPED' | 'FAILED';
  result_code: string;
  summary: string;
  facts: Record<string, unknown>;
  warnings: string[];
  errors: string[];
  started_at: string;
  completed_at: string;
  finding_count: number;
}

export interface ScreeningFinding {
  id: string;
  provider: string;
  code: string;
  severity: Severity;
  title: string;
  explanation: string;
  recommended_action: string;
  method: string;
  limitations: string;
  evidence: Record<string, unknown>;
  page: number | null;
  region: Record<string, number> | null;
  tool: string;
  tool_version: string;
}

/** A generated visual (region overlay or error-level heatmap); fetched with the session. */
export interface ScreeningArtifact {
  id: string;
  provider: string;
  name: string;
  kind: 'REGION_OVERLAY' | 'ELA_HEATMAP' | 'TEMPLATE_OVERLAY';
  page: number;
  url: string;
}

export interface ScreeningRun {
  id: string;
  document_id: string;
  version_id: string;
  run_no: number;
  trigger: 'PROCESSING' | 'RERUN' | 'BACKFILL';
  status: 'COMPLETED' | 'COMPLETED_WITH_ERRORS' | 'FAILED';
  overall_result: ScreeningResult;
  meaning: string;
  config_version: string;
  started_at: string;
  completed_at: string;
  requested_by_name: string | null;
  checks: ScreeningCheck[];
  findings: ScreeningFinding[];
  artifacts?: ScreeningArtifact[];
}

export interface DocumentScreening {
  document_id: string;
  label: string;
  run_count: number;
  latest: ScreeningRun | null;
}

export interface CaseScreening {
  disclaimer: string;
  documents: DocumentScreening[];
}

export function useCaseScreening(caseId: string, enabled: boolean) {
  return useQuery({
    queryKey: ['cases', 'screening', caseId],
    queryFn: ({ signal }) => apiFetch<CaseScreening>(`/cases/${caseId}/screening`, { signal }),
    enabled,
  });
}

export function useScreeningHistory(caseId: string, documentId: string | null) {
  return useQuery({
    queryKey: ['cases', 'screening', caseId, 'history', documentId],
    queryFn: ({ signal }) => apiFetch<ScreeningRun[]>(`/cases/${caseId}/documents/${documentId}/screening/runs`, { signal }),
    enabled: documentId !== null,
  });
}

export function useRerunScreening(caseId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (documentId: string) =>
      apiFetch<ScreeningRun>(`/cases/${caseId}/documents/${documentId}/screening/rerun`, { method: 'POST' }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['cases', 'screening', caseId] });
      void qc.invalidateQueries({ queryKey: ['cases', 'activity', caseId] });
    },
  });
}

/** The check for one provider in a run, if present. */
export function checkOf(run: ScreeningRun | null | undefined, provider: string): ScreeningCheck | undefined {
  return run?.checks.find((c) => c.provider === provider);
}
