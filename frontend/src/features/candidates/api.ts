import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { PreliminaryOutcome } from '../../design-system';
import { apiFetch } from '../../lib/api';
import type { CaseStatus } from '../cases/caseStatus';

export interface CandidateInput {
  full_name: string;
  email: string;
  phone?: string | null;
  position: string;
  department?: string | null;
  location?: string | null;
  expected_joining_date?: string | null;
}

export interface Candidate {
  id: string;
  candidate_code: string;
  full_name: string;
  email: string;
  phone: string | null;
  position: string | null;
  department: string | null;
  location: string | null;
  expected_joining_date: string | null;
  created_at: string;
}

export interface CandidateListItem {
  id: string;
  candidate_code: string;
  full_name: string;
  email: string;
  position: string | null;
  department: string | null;
  location: string | null;
  case_count: number;
  latest_case_status: CaseStatus | null;
  created_at: string;
  zoho?: ExternalLink | null;
}

/** Where a candidate came from in an external HR system (Zoho People). */
export interface ExternalLink {
  provider: string;
  external_employee_id: string;
  link_method: 'CREATED' | 'LINKED_BY_EMAIL';
  last_result: 'CREATED' | 'LINKED' | 'UPDATED' | 'UNCHANGED';
  last_synced_at: string;
}

export interface CandidateDetail extends Candidate {
  cases: Array<{
    id: string;
    case_reference: string;
    status: CaseStatus;
    preliminary_outcome: PreliminaryOutcome | null;
    due_date: string | null;
    created_at: string;
    /** Not cancelled, completed or handed over for authoritative verification. */
    open?: boolean;
  }>;
  can_manage: boolean;
  external_links?: ExternalLink[];
}

export function useCandidates(q: string) {
  return useQuery({
    queryKey: ['candidates', 'list', q],
    queryFn: ({ signal }) =>
      apiFetch<{ items: CandidateListItem[]; next_cursor: string | null }>(
        `/candidates?limit=100${q ? `&q=${encodeURIComponent(q)}` : ''}`,
        { signal },
      ),
  });
}

export function useCandidate(id: string | undefined) {
  return useQuery({
    queryKey: ['candidates', 'detail', id],
    queryFn: ({ signal }) => apiFetch<CandidateDetail>(`/candidates/${id}`, { signal }),
    enabled: !!id,
  });
}

export function useCreateCandidate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: CandidateInput) => apiFetch<Candidate>('/candidates', { method: 'POST', body }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['candidates'] }),
  });
}
