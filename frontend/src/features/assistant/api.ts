import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '../../lib/api';

export interface EvidenceCitation {
  id: string;
  kind: 'DOCUMENT' | 'REQUIREMENT' | 'FIELD' | 'DISCREPANCY' | 'EVIDENCE' | 'CLARIFICATION' | 'VERIFICATION';
  label: string;
  document_id: string | null;
  field_id: string | null;
  discrepancy_id: string | null;
}

export interface AssistantAnswer {
  id: string;
  question: string;
  status: 'ANSWERED' | 'NO_EVIDENCE' | 'REFUSED';
  intent: string;
  message: string;
  claims: Array<{ text: string; evidence: EvidenceCitation[] }>;
  generated_by: 'AI' | 'TEMPLATE' | 'NONE';
  model: string;
  prompt_version: string;
  dropped_claims: number;
  asked_by_name: string | null;
  created_at: string;
  disclaimer: string;
}

export const EXAMPLE_QUESTIONS = [
  'What documents are missing?',
  'Why is employment under review?',
  'Show employment date mismatches.',
  'Which extracted values have low confidence?',
  'What information did AI extract from the experience letter?',
  'What requires human verification?',
];

const key = (caseId: string) => ['cases', 'assistant', caseId];

export function useAssistantHistory(caseId: string) {
  return useQuery({
    queryKey: key(caseId),
    queryFn: ({ signal }) => apiFetch<AssistantAnswer[]>(`/cases/${caseId}/assistant/history`, { signal }),
  });
}

export function useAsk(caseId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { question: string; discrepancyId?: string }) =>
      apiFetch<AssistantAnswer>(`/cases/${caseId}/assistant/ask`, {
        method: 'POST',
        body: { question: v.question, discrepancy_id: v.discrepancyId ?? null },
      }),
    onSuccess: (answer) => {
      qc.setQueryData<AssistantAnswer[]>(key(caseId), (old) => [answer, ...(old ?? [])]);
      void qc.invalidateQueries({ queryKey: ['cases', 'activity', caseId] });
    },
  });
}
