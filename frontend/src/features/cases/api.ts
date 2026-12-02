import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { PreliminaryOutcome } from '../../design-system';
import { apiFetch } from '../../lib/api';
import type { CaseStatus } from './caseStatus';

export type EvidenceType =
  | 'IDENTITY_DOCUMENT'
  | 'RESUME'
  | 'OFFER_LETTER'
  | 'EXPERIENCE_LETTER'
  | 'RELIEVING_LETTER'
  | 'PAYSLIP'
  | 'DEGREE_CERTIFICATE'
  | 'MARKSHEET'
  | 'UAN_EPFO_EVIDENCE';

export type EvidenceArea = 'IDENTITY' | 'EMPLOYMENT' | 'EDUCATION' | 'UAN';
export type CaseAction = 'invite' | 'resend_invitation' | 'edit_requirements' | 'assign' | 'cancel';
export type InvitationState = 'NOT_SENT' | 'SEND_PENDING' | 'SENT' | 'SEND_FAILED' | 'ACCEPTED' | 'EXPIRED' | 'REVOKED' | 'ACTIVE' | 'USED';
/** ACCEPTED_BY_PROVIDER = a mail server accepted it; CAPTURED_DEV = local development mailbox only (never delivered). */
export type DeliveryStatus = 'PENDING' | 'ACCEPTED_BY_PROVIDER' | 'CAPTURED_DEV' | 'DELIVERED' | 'FAILED' | 'UNKNOWN' | 'NOT_APPLICABLE';
export type EmailMode = 'DEVELOPMENT' | 'PROVIDER';

export interface InvitationSummary {
  state: InvitationState;
  sent_at: string | null;
  expires_at: string | null;
  sent_to: string | null;
  delivery_status?: DeliveryStatus | null;
  delivery_mode?: EmailMode | 'MANUAL' | null;
}

export interface UserRef {
  id: string;
  full_name: string;
}

export interface EvidenceOption {
  document_type: EvidenceType;
  area: EvidenceArea;
  label: string;
}

export interface CaseSummary {
  id: string;
  case_reference: string;
  status: CaseStatus;
  preliminary_outcome: PreliminaryOutcome | null;
  candidate_id: string;
  candidate_code: string;
  candidate_name: string;
  assigned_hr: UserRef | null;
  assigned_analyst: UserRef | null;
  due_date: string | null;
  created_at: string;
  status_changed_at: string;
}

export interface CaseDetail extends CaseSummary {
  candidate: {
    id: string;
    candidate_code: string;
    full_name: string;
    email: string;
    phone: string | null;
    position: string | null;
    department: string | null;
    location: string | null;
    expected_joining_date: string | null;
    /** Zoho People employee ID when the candidate was imported from Zoho People. */
    zoho_employee_id?: string | null;
  };
  required_evidence: EvidenceOption[];
  invitation: InvitationSummary;
  cancellation_reason: string | null;
  cancelled_at: string | null;
  consent: ConsentSummary | null;
  information_completed_at: string | null;
  submitted_at: string | null;
  allowed_actions: CaseAction[];
  version: number;
}

export interface ConsentSummary {
  state: 'GIVEN' | 'WITHDRAWN';
  notice_version: string;
  purpose: string;
  given_at: string;
  withdrawn_at: string | null;
}

export interface StaffDocumentVersion {
  id: string;
  version_no: number;
  original_filename: string;
  content_type: string;
  size_bytes: number;
  sha256: string;
  scan_status: string;
  /** Scanner that checked the file; dev-signature-scanner/* is a development stand-in only. */
  scan_engine?: string | null;
  scanned_at?: string | null;
  uploaded_at: string;
  uploaded_by_type: string;
}

export interface StaffDocument {
  id: string;
  document_type: EvidenceType;
  area: EvidenceArea;
  label: string;
  employment_id: string | null;
  education_id: string | null;
  created_at: string;
  removed_at: string | null;
  current_version: StaffDocumentVersion;
  versions: StaffDocumentVersion[];
}

export interface CandidateSubmission {
  consent_history: ConsentSummary[];
  profile: {
    full_name: string;
    other_names: string | null;
    date_of_birth: string;
    phone: string;
    address_line1: string;
    address_line2: string | null;
    city: string;
    state: string;
    postal_code: string;
    country: string;
    uan_masked: string | null;
    updated_at: string;
  } | null;
  employments: Array<{
    id: string;
    employer_name: string;
    employee_id: string | null;
    designation: string;
    start_date: string;
    end_date: string | null;
    location: string | null;
  }>;
  educations: Array<{
    id: string;
    institution: string;
    university: string | null;
    degree: string;
    specialization: string | null;
    registration_number: string | null;
    graduation_year: number;
  }>;
  information_completed_at: string | null;
  submitted_at: string | null;
  /** The candidate's latest answer about the details HR holds. */
  record_review?: { confirmed: boolean; note: string | null; reviewed_at: string } | null;
}

export function documentContentUrl(caseId: string, doc: StaffDocument, versionId = doc.current_version.id) {
  return `/api/v1/cases/${caseId}/documents/${doc.id}/versions/${versionId}/content`;
}

export function useCaseDocuments(caseId: string | undefined, enabled: boolean) {
  return useQuery({
    queryKey: ['cases', 'documents', caseId],
    queryFn: ({ signal }) => apiFetch<StaffDocument[]>(`/cases/${caseId}/documents`, { signal }),
    enabled: !!caseId && enabled,
  });
}

export function useCaseSubmission(caseId: string | undefined, enabled: boolean) {
  return useQuery({
    queryKey: ['cases', 'submission', caseId],
    queryFn: ({ signal }) => apiFetch<CandidateSubmission>(`/cases/${caseId}/submission`, { signal }),
    enabled: !!caseId && enabled,
  });
}

export interface ActivityItem {
  id: string;
  occurred_at: string;
  action: string;
  actor_type: 'USER' | 'CANDIDATE' | 'SYSTEM' | 'AI';
  actor_name: string | null;
  /** Role codes of a staff actor (empty for candidate, system and AI events). */
  actor_roles?: string[];
  outcome: string;
  details: Record<string, unknown>;
}

export interface CaseOptions {
  evidence_types: EvidenceOption[];
  analysts: UserRef[];
  hr_recruiters: UserRef[];
  /** DEVELOPMENT = invitation emails are captured locally and never reach the candidate. */
  email_mode: EmailMode;
  invitation_ttl_hours: number;
}

export interface CaseCreateInput {
  candidate_id: string;
  due_date: string;
  required_evidence: EvidenceType[];
  assigned_analyst_id: string | null;
  assigned_hr_id: string | null;
}

export interface CaseFilters {
  /** One status or several (any of). */
  status?: string | string[];
  /** Preliminary outcome(s); NOT_STARTED = no outcome yet. */
  outcome?: string[];
  q?: string;
  assignedToMe?: boolean;
}

export function useCases(filters: CaseFilters) {
  const params = new URLSearchParams({ limit: '100' });
  for (const st of ([] as string[]).concat(filters.status ?? [])) params.append('status', st);
  for (const o of filters.outcome ?? []) params.append('outcome', o);
  if (filters.q) params.set('q', filters.q);
  if (filters.assignedToMe) params.set('assigned_to_me', 'true');
  return useQuery({
    queryKey: ['cases', 'list', filters],
    queryFn: ({ signal }) =>
      apiFetch<{ items: CaseSummary[]; next_cursor: string | null }>(`/cases?${params}`, { signal }),
  });
}

export function useCase(id: string | undefined) {
  return useQuery({
    queryKey: ['cases', 'detail', id],
    queryFn: ({ signal }) => apiFetch<CaseDetail>(`/cases/${id}`, { signal }),
    enabled: !!id,
  });
}

export function useCaseActivity(id: string | undefined) {
  return useQuery({
    queryKey: ['cases', 'activity', id],
    queryFn: ({ signal }) => apiFetch<ActivityItem[]>(`/cases/${id}/activity`, { signal }),
    enabled: !!id,
  });
}

export function useCaseOptions(enabled = true) {
  return useQuery({
    queryKey: ['cases', 'options'],
    queryFn: ({ signal }) => apiFetch<CaseOptions>('/cases/options', { signal }),
    enabled,
    staleTime: 60_000,
  });
}

export function useCreateCase() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: CaseCreateInput) => apiFetch<CaseDetail>('/cases', { method: 'POST', body }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['cases'] });
      void qc.invalidateQueries({ queryKey: ['candidates'] });
      void qc.invalidateQueries({ queryKey: ['dashboard'] });
    },
  });
}

/** A case command (invite, cancel, ...). Refreshes the case, its activity, lists and metrics. */
export function useCaseCommand<TBody = undefined>(caseId: string, path: string, method: 'POST' | 'PUT' = 'POST') {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: TBody) => apiFetch<CaseDetail>(`/cases/${caseId}/${path}`, { method, body }),
    onSuccess: (detail) => {
      qc.setQueryData(['cases', 'detail', caseId], detail);
      void qc.invalidateQueries({ queryKey: ['cases', 'activity', caseId] });
      void qc.invalidateQueries({ queryKey: ['cases', 'list'] });
      void qc.invalidateQueries({ queryKey: ['candidates'] });
      void qc.invalidateQueries({ queryKey: ['dashboard'] });
    },
    // A failed command can still have recorded something (e.g. a failed invitation send).
    onError: () => {
      void qc.invalidateQueries({ queryKey: ['cases', 'detail', caseId] });
      void qc.invalidateQueries({ queryKey: ['cases', 'activity', caseId] });
    },
  });
}
