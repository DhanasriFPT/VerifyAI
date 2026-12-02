import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError, apiFetch } from '../../lib/api';
import type { CaseStatus } from '../cases/caseStatus';
import type { EvidenceArea, EvidenceType } from '../cases/api';

/** Candidate sessions use their own CSRF cookie; they never share the staff session. */
const CANDIDATE_CSRF_COOKIE = 'verifyai_candidate_csrf';

function candidateFetch<T>(path: string, init: { method?: string; body?: unknown; signal?: AbortSignal } = {}) {
  return apiFetch<T>(`/candidate${path}`, { ...init, csrfCookie: CANDIDATE_CSRF_COOKIE });
}

export type PortalStage = 'CONSENT' | 'INFORMATION' | 'DOCUMENTS' | 'CLARIFICATION' | 'SUBMITTED' | 'CONSENT_WITHDRAWN' | 'CLOSED';

export interface Consent {
  state: 'GIVEN' | 'WITHDRAWN';
  notice_version: string;
  purpose: string;
  given_at: string;
  withdrawn_at: string | null;
}

export interface ChecklistItem {
  document_type: EvidenceType;
  area: EvidenceArea;
  label: string;
  required: boolean;
  uploaded_count: number;
}

export interface Overview {
  case_reference: string;
  organization_name: string;
  candidate_name: string;
  candidate_email: string;
  status: CaseStatus;
  stage: PortalStage;
  can_edit: boolean;
  consent: Consent | null;
  current_notice_version: string;
  profile_complete: boolean;
  employment_count: number;
  education_count: number;
  requires_employment: boolean;
  requires_education: boolean;
  information_completed_at: string | null;
  submitted_at: string | null;
  checklist: ChecklistItem[];
  max_upload_bytes: number;
  /** What the organisation's HR records hold about the candidate (read-only). */
  record_on_file?: RecordOnFile | null;
  /** The candidate's latest answer about those details. */
  record_review?: RecordReview | null;
}

export interface RecordOnFile {
  full_name: string;
  email: string;
  phone: string | null;
  position: string | null;
  department: string | null;
  location: string | null;
  expected_joining_date: string | null;
  source: 'HR_SYSTEM' | 'VERIFYAI';
  source_name: string | null;
}

export interface RecordReview {
  confirmed: boolean;
  note: string | null;
  reviewed_at: string;
}

export interface Notice {
  version: string;
  purpose: string;
  purpose_label: string;
  title: string;
  organization_name: string;
  sections: Array<{ heading: string; body: string }>;
  acknowledgement: string;
}

export interface ProfileInput {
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
  /** Write-only. Omit to keep the saved value; null removes it. */
  uan?: string | null;
}

export interface Profile extends Omit<ProfileInput, 'uan'> {
  uan_masked: string | null;
  updated_at: string;
}

export interface EmploymentInput {
  employer_name: string;
  employee_id: string | null;
  designation: string;
  start_date: string;
  end_date: string | null;
  location: string | null;
}

export interface Employment extends EmploymentInput {
  id: string;
  version: number;
}

export interface EducationInput {
  institution: string;
  university: string | null;
  degree: string;
  specialization: string | null;
  registration_number: string | null;
  graduation_year: number;
}

export interface Education extends EducationInput {
  id: string;
  version: number;
}

export interface DocumentVersion {
  id: string;
  version_no: number;
  original_filename: string;
  content_type: string;
  size_bytes: number;
  sha256: string;
  scan_status: string;
  uploaded_at: string;
  uploaded_by_type: string;
}

export interface CandidateDocument {
  id: string;
  document_type: EvidenceType;
  area: EvidenceArea;
  label: string;
  employment_id: string | null;
  education_id: string | null;
  created_at: string;
  removed_at: string | null;
  current_version: DocumentVersion;
  versions: DocumentVersion[];
}

const KEY = ['candidate'] as const;
export const OVERVIEW_KEY = [...KEY, 'me'] as const;

/** The candidate's overview, or null when there is no candidate session (401). */
export function useOverview(enabled = true) {
  return useQuery<Overview | null>({
    queryKey: OVERVIEW_KEY,
    queryFn: async ({ signal }) => {
      try {
        return await candidateFetch<Overview>('/me', { signal });
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) return null;
        throw err;
      }
    },
    retry: false,
    enabled,
  });
}

export type InvitationLinkState =
  | 'VALID'
  | 'INVALID'
  | 'EXPIRED'
  | 'REVOKED'
  | 'ALREADY_SUBMITTED'
  | 'ALREADY_USED'
  | 'CASE_NOT_OPEN'
  | 'ORGANIZATION_INACTIVE';

export interface InvitationCheck {
  state: InvitationLinkState;
  message: string | null;
  organization_name: string | null;
  expires_at: string | null;
}

/** Checks a link without using it. The token travels in the request body, never in an API URL. */
export function useInvitationCheck(token: string) {
  return useQuery({
    queryKey: ['candidate', 'invitation-check', token],
    queryFn: () => candidateFetch<InvitationCheck>('/invitations/status', { method: 'POST', body: { token } }),
    enabled: token.length > 0,
    retry: false,
    staleTime: Infinity,
  });
}

export function useAcceptInvitation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (token: string) => candidateFetch<Overview>('/invitations/accept', { method: 'POST', body: { token } }),
    onSuccess: (overview) => {
      qc.removeQueries({ queryKey: KEY });
      qc.setQueryData(OVERVIEW_KEY, overview);
    },
  });
}

export function useNotice(enabled: boolean) {
  return useQuery({
    queryKey: [...KEY, 'notice'],
    queryFn: ({ signal }) => candidateFetch<Notice>('/consent/notice', { signal }),
    enabled,
    staleTime: Infinity,
  });
}

export function useProfile() {
  return useQuery({ queryKey: [...KEY, 'profile'], queryFn: ({ signal }) => candidateFetch<Profile | null>('/profile', { signal }) });
}

export function useEmployments() {
  return useQuery({ queryKey: [...KEY, 'employments'], queryFn: ({ signal }) => candidateFetch<Employment[]>('/employments', { signal }) });
}

export function useEducations() {
  return useQuery({ queryKey: [...KEY, 'educations'], queryFn: ({ signal }) => candidateFetch<Education[]>('/educations', { signal }) });
}

export function useDocuments() {
  return useQuery({
    queryKey: [...KEY, 'documents'],
    queryFn: ({ signal }) => candidateFetch<CandidateDocument[]>('/documents', { signal }),
  });
}

/** A candidate action. Afterwards everything candidate-related is refreshed. */
export function useCandidateAction<TVars = void, TResult = unknown>(
  run: (vars: TVars) => Promise<TResult>,
) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: run,
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}

export const candidateApi = {
  consent: (notice: Notice) =>
    candidateFetch<Consent>('/consent', {
      method: 'POST',
      body: { notice_version: notice.version, purpose: notice.purpose, accepted: true },
    }),
  withdrawConsent: () => candidateFetch<Consent>('/consent/withdraw', { method: 'POST' }),
  saveProfile: (body: ProfileInput) => candidateFetch<Profile>('/profile', { method: 'PUT', body }),
  reviewRecord: (body: { confirmed: boolean; note?: string | null }) => candidateFetch<Overview>('/record-review', { method: 'POST', body }),
  addEmployment: (body: EmploymentInput) => candidateFetch<Employment>('/employments', { method: 'POST', body }),
  updateEmployment: ({ id, body }: { id: string; body: EmploymentInput }) =>
    candidateFetch<Employment>(`/employments/${id}`, { method: 'PUT', body }),
  removeEmployment: (id: string) => candidateFetch<undefined>(`/employments/${id}`, { method: 'DELETE' }),
  addEducation: (body: EducationInput) => candidateFetch<Education>('/educations', { method: 'POST', body }),
  updateEducation: ({ id, body }: { id: string; body: EducationInput }) =>
    candidateFetch<Education>(`/educations/${id}`, { method: 'PUT', body }),
  removeEducation: (id: string) => candidateFetch<undefined>(`/educations/${id}`, { method: 'DELETE' }),
  completeInformation: () => candidateFetch<Overview>('/information/complete', { method: 'POST' }),
  upload: ({ documentType, file, employmentId, educationId }: {
    documentType: EvidenceType;
    file: File;
    employmentId?: string;
    educationId?: string;
  }) => {
    const form = new FormData();
    form.append('document_type', documentType);
    if (employmentId) form.append('employment_id', employmentId);
    if (educationId) form.append('education_id', educationId);
    form.append('file', file);
    return candidateFetch<CandidateDocument>('/documents', { method: 'POST', body: form });
  },
  addVersion: ({ documentId, file }: { documentId: string; file: File }) => {
    const form = new FormData();
    form.append('file', file);
    return candidateFetch<CandidateDocument>(`/documents/${documentId}/versions`, { method: 'POST', body: form });
  },
  removeDocument: (id: string) => candidateFetch<undefined>(`/documents/${id}`, { method: 'DELETE' }),
  uploadClarificationEvidence: ({ documentType, file }: { documentType: EvidenceType; file: File }) => {
    const form = new FormData();
    form.append('document_type', documentType);
    form.append('file', file);
    return candidateFetch<CandidateClarification[]>('/clarifications/documents', { method: 'POST', body: form });
  },
  respondToClarification: (responseText: string) =>
    candidateFetch<CandidateClarification[]>('/clarifications/response', { method: 'POST', body: { response_text: responseText } }),
  submit: () => candidateFetch<Overview>('/submit', { method: 'POST' }),
  logout: () => candidateFetch<undefined>('/logout', { method: 'POST' }),
};

export interface CandidateClarification {
  id: string;
  message: string;
  created_at: string;
  status: 'OPEN' | 'RESPONDED';
  response_text: string | null;
  responded_at: string | null;
  attachments: Array<{ document_id: string; document_type: EvidenceType; label: string; original_filename: string; uploaded_at: string }>;
  can_respond: boolean;
}

/** The organisation's clarification questions (their message only). */
export function useClarifications(enabled = true) {
  return useQuery({
    queryKey: [...KEY, 'clarifications'],
    queryFn: ({ signal }) => candidateFetch<CandidateClarification[]>('/clarifications', { signal }),
    enabled,
  });
}
