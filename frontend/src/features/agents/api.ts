import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '../../lib/api';
import type { EvidenceSource } from '../discrepancies/api';

export type AgentType = 'DOCUMENT' | 'IDENTITY' | 'EDUCATION' | 'EMPLOYMENT' | 'DISCREPANCY' | 'REVIEW_PRIORITY' | 'REPORT';
export type AgentStatus = 'COMPLETED' | 'INSUFFICIENT_EVIDENCE' | 'SKIPPED' | 'ERROR';
export type FindingLabel = 'MATCH' | 'MINOR_VARIATION' | 'DISCREPANCY' | 'MISSING_EVIDENCE' | 'INSUFFICIENT_INFORMATION';

export interface AgentEvidence {
  source: EvidenceSource;
  label: string;
  value: string | null;
  reference: {
    document_id?: string;
    page?: number;
    evidence_text?: string;
    review_status?: string;
    confidence?: number;
  };
}

export interface AgentFinding {
  id: string;
  check: string;
  label: FindingLabel;
  field_name: string | null;
  subject_type: string | null;
  subject_id: string | null;
  explanation: string;
  recommendation: string | null;
  confidence: number | null;
  /** The comparison finding that carries the human decisions (null: information only). */
  discrepancy_id: string | null;
  evidence: AgentEvidence[];
}

export interface AgentRun {
  id: string;
  analysis_no: number;
  status: AgentStatus;
  summary: string;
  output: Record<string, unknown>;
  error: string | null;
  agent_version: string;
  model: string | null;
  started_at: string;
  completed_at: string;
  /** The case information changed after this run. */
  outdated: boolean;
  /** Early result: some values were not yet checked by a person. */
  provisional?: boolean;
  findings: AgentFinding[];
}

export interface AgentInfo {
  agent: AgentType;
  name: string;
  available: boolean;
  decision: 'RUN' | 'INSUFFICIENT_EVIDENCE' | 'WAITING_FOR_REVIEW';
  reason: string;
  can_retry: boolean;
  run: AgentRun | null;
}

export interface AgentAnalysis {
  notice: string;
  can_run: boolean;
  values_unchecked?: boolean;
  agents: AgentInfo[];
}

export const agentsKey = (caseId: string) => ['cases', 'agents', caseId] as const;

export function useAgentAnalysis(caseId: string, enabled = true) {
  return useQuery({
    queryKey: agentsKey(caseId),
    queryFn: ({ signal }) => apiFetch<AgentAnalysis>(`/cases/${caseId}/agents`, { signal }),
    enabled,
  });
}

/** Running or retrying returns the new analysis; the history, timeline and report may change. */
function useAgentCommand<TVars>(caseId: string, path: (vars: TVars) => string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: TVars) => apiFetch<AgentAnalysis>(`/cases/${caseId}/agents/${path(vars)}`, { method: 'POST' }),
    onSuccess: (data) => {
      qc.setQueryData(agentsKey(caseId), data);
      void qc.invalidateQueries({ queryKey: [...agentsKey(caseId), 'history'] });
      void qc.invalidateQueries({ queryKey: ['cases', 'activity', caseId] });
      void qc.invalidateQueries({ queryKey: ['cases', 'report', caseId] });
    },
  });
}

export function useRunAgents(caseId: string) {
  return useAgentCommand<null>(caseId, () => 'run');
}

export function useRetryAgent(caseId: string) {
  return useAgentCommand<AgentType>(caseId, (agent) => `${agent}/retry`);
}
