import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { apiFetch } from '../../lib/api';
import type { ScreeningResult } from '../cases/screeningApi';

/** Mirrors backend modules/worklists (read-only, organisation-wide). */
export type DocumentsView = 'all' | 'attention' | 'reading' | 'not_screened';

export interface DocumentRow {
  document_id: string;
  case_id: string;
  case_reference: string;
  candidate_name: string;
  case_status: string;
  document_type: string;
  document_label: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  version_no: number;
  uploaded_at: string;
  uploaded_by: 'CANDIDATE' | 'USER';
  scan: 'CLEAN' | 'DEVELOPMENT_SCANNER';
  reading_status: string | null;
  reading_quality: string | null;
  screening_result: ScreeningResult | null;
  screening_indicators: number;
  screened_at: string | null;
}

export interface DocumentsOverview {
  summary: { total: number; needs_attention: number; reading_issues: number; not_screened: number; by_type: Record<string, number> };
  items: DocumentRow[];
}

export type ReviewState = 'OPEN' | 'FOLLOW_UP' | 'RESOLVED';

export interface DiscrepancyRow {
  id: string;
  case_id: string;
  case_reference: string;
  candidate_name: string;
  case_status: string;
  code: string;
  title: string;
  field_name: string | null;
  rule_id: string;
  severity: 'HIGH' | 'MEDIUM' | 'LOW' | 'INFORMATIONAL' | null;
  impact: string;
  recommended_action: string | null;
  difference: string | null;
  state: ReviewState;
  resolution: string | null;
  detected_at: string;
  decided_at: string | null;
}

export interface DiscrepanciesOverview {
  summary: {
    total: number;
    open: number;
    follow_up: number;
    resolved: number;
    by_severity: Record<string, number>;
    by_title: Record<string, number>;
  };
  items: DiscrepancyRow[];
}

const qs = (params: Record<string, string>) => {
  const p = new URLSearchParams(Object.entries(params).filter(([, v]) => v));
  const s = p.toString();
  return s ? `?${s}` : '';
};

export function useDocumentsList(filters: { view: DocumentsView; document_type: string; q: string }) {
  return useQuery({
    queryKey: ['worklists', 'documents', filters],
    queryFn: ({ signal }) =>
      apiFetch<DocumentsOverview>(`/documents${qs({ ...filters, view: filters.view === 'all' ? '' : filters.view })}`, { signal }),
    placeholderData: keepPreviousData,
  });
}

export function useDiscrepanciesList(filters: { state: string; severity: string; q: string }) {
  return useQuery({
    queryKey: ['worklists', 'discrepancies', filters],
    queryFn: ({ signal }) => apiFetch<DiscrepanciesOverview>(`/discrepancies${qs(filters)}`, { signal }),
    placeholderData: keepPreviousData,
  });
}
