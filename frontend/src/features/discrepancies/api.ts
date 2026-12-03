import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { PreliminaryOutcome } from '../../design-system';
import { apiFetch } from '../../lib/api';
import type { CaseStatus } from '../cases/caseStatus';

export type RowResult = 'NO_MISMATCH_DETECTED' | 'REVIEW_REQUIRED' | 'INCOMPLETE' | 'NOT_COMPARED';
export type CellMatch = 'BASELINE' | 'EXACT' | 'NORMALIZED' | 'MISMATCH' | 'MISSING' | 'NOT_APPLICABLE';
export type Impact = 'REVIEW_REQUIRED' | 'INCOMPLETE';
export type EvidenceSource = 'CANDIDATE_DECLARED' | 'DOCUMENT' | 'REQUIREMENT';

export interface EvidenceRef {
  source: EvidenceSource;
  label: string;
  value: string | null;
  field_name: string | null;
  entity_type: string | null;
  entity_id: string | null;
  document_id: string | null;
  document_type: string | null;
  field_id: string | null;
  page: number | null;
  evidence_text: string | null;
  review_status: string | null;
  /** Extraction confidence 0..1 of a document value (absent in older runs). */
  confidence?: number | null;
}

export interface Discrepancy {
  id: string;
  code: string;
  impact: Impact;
  subject_type: 'CASE' | 'PROFILE' | 'EMPLOYMENT' | 'EDUCATION' | 'DOCUMENT';
  subject_id: string | null;
  field_name: string | null;
  rule_id: string;
  title: string;
  explanation: string;
  evidence: EvidenceRef[];
  /** Deterministic assessment (absent on runs made before it existed). Never a verdict. */
  severity?: 'INFORMATIONAL' | 'LOW' | 'MEDIUM' | 'HIGH' | null;
  recommended_action?: string | null;
  details?: RuleDetails | null;
}

export interface RuleDetails {
  assessment_version: string;
  compared?: 'DECLARED_VS_DOCUMENT' | 'DOCUMENT_VS_DOCUMENT';
  left?: { label: string; value: string | null; normalized: string | null };
  right?: { label: string; value: string | null; normalized: string | null };
  result?: 'MISMATCH';
  difference?: string | null;
  sources?: { document_id: string | null; document_type: string | null; label: string; field_id: string | null; page: number | null; region: Record<string, number> | null }[];
}

export interface MatrixCell {
  column: string;
  value: string | null;
  match: CellMatch;
  normalized: string | null;
  mappings: string[];
  document_id: string | null;
  field_id: string | null;
  review_status: string | null;
  /** Extraction confidence 0..1 of a document value (absent in older runs). */
  confidence?: number | null;
}

export interface MatrixRow {
  key: string;
  label: string;
  result: RowResult;
  codes: string[];
  cells: MatrixCell[];
  /** Why the row has its result, in plain words (absent in older runs). */
  reason?: string;
}

export interface MatrixColumn {
  key: string;
  label: string;
  source: EvidenceSource;
  document_id: string | null;
  document_type: string | null;
}

export interface MatrixSection {
  key: string;
  title: string;
  subject_type: string;
  subject_id: string | null;
  columns: MatrixColumn[];
  rows: MatrixRow[];
}

export interface ComparisonRun {
  id: string;
  run_no: number;
  ruleset_version: string;
  trigger: 'EXTRACTION_REVIEW_COMPLETED' | 'RERUN' | 'AUTOMATIC';
  outcome: PreliminaryOutcome;
  summary: { findings: number; incomplete: number; review_required: number; by_code: Record<string, number> };
  input_digest: string;
  triggered_by_name: string | null;
  created_at: string;
  sections: MatrixSection[];
  discrepancies: Discrepancy[];
}

export interface PreliminaryReview {
  case_status: CaseStatus;
  preliminary_outcome: PreliminaryOutcome | null;
  can_complete_extraction_review: boolean;
  can_rerun: boolean;
  pending_values: number;
  run: ComparisonRun | null;
  review: ReviewWorkspace | null;
}

// --- Milestone 6: human review -------------------------------------------------------------------

export type ResolutionType =
  | 'CANDIDATE_DATA_CORRECTED'
  | 'AI_EXTRACTION_CORRECTED'
  | 'ADDITIONAL_EVIDENCE_RECEIVED'
  | 'ACCEPTABLE_EXPLANATION'
  | 'NO_MATERIAL_DIFFERENCE'
  | 'INSUFFICIENT_EVIDENCE'
  | 'REQUIRES_AUTHORITATIVE_VERIFICATION';
export type ReviewState = 'OPEN' | 'RESOLVED' | 'FOLLOW_UP' | 'ESCALATED';
/** STANDS: the difference stands (follow-up). CLEARED: the analyst cleared the finding. */
export type FindingDecision = 'STANDS' | 'CLEARED';
export type NoteKind = 'COMMENT' | 'ESCALATION';

export interface ReviewNote {
  id: string;
  kind: NoteKind;
  label: string;
  note: string;
  created_by_name: string | null;
  created_at: string;
}

export interface Explanation {
  text: string;
  source: 'AI' | 'TEMPLATE';
  provider: string;
  model_id: string;
  prompt_version: string;
  fallback_reason: string | null;
  created_at: string;
}

export interface Resolution {
  id: string;
  version_no: number;
  resolution: ResolutionType;
  label: string;
  finding_decision?: FindingDecision;
  note: string;
  resolved_by_name: string | null;
  created_at: string;
}

export interface DiscrepancyReview {
  discrepancy_id: string;
  state: ReviewState;
  resolution: Resolution | null;
  history: Resolution[];
  explanation: Explanation | null;
  clarification_request_ids: string[];
  /** Comments and escalations, newest first (internal; never shown to the candidate). */
  notes?: ReviewNote[];
  escalated?: boolean;
  /** The viewer may accept or reject the finding (escalated: administrators only). */
  can_decide?: boolean;
}

export interface Attachment {
  document_id: string;
  document_type: string;
  label: string;
  original_filename: string;
  version_id: string;
  uploaded_at: string;
}

export interface Clarification {
  id: string;
  discrepancy_ids: string[];
  message: string;
  requested_by_name: string | null;
  created_at: string;
  status: 'OPEN' | 'RESPONDED';
  response_text: string | null;
  responded_at: string | null;
  attachments: Attachment[];
}

export interface ReviewWorkspace {
  can_act: boolean;
  discrepancies: DiscrepancyReview[];
  section_explanations: Record<string, Explanation>;
  clarifications: Clarification[];
  open_count: number;
  follow_up_count: number;
  escalated_count?: number;
  reviewed_outcome: PreliminaryOutcome;
  latest_report: { id: string; version_no: number; status: 'DRAFT' | 'APPROVED'; outcome: PreliminaryOutcome; created_at: string } | null;
}

/** Any review command refreshes the workspace, case, activity and report. */
function useReviewCommand<TVars, TResult>(caseId: string, run: (vars: TVars) => Promise<TResult>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: run,
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: key(caseId) });
      void qc.invalidateQueries({ queryKey: ['cases', 'detail', caseId] });
      void qc.invalidateQueries({ queryKey: ['cases', 'activity', caseId] });
      void qc.invalidateQueries({ queryKey: ['cases', 'report', caseId] });
    },
  });
}

export function useGenerateExplanations(caseId: string) {
  return useReviewCommand(caseId, () =>
    apiFetch<{ generated: number; template_fallbacks: number }>(`/cases/${caseId}/preliminary-review/explanations`, { method: 'POST' }),
  );
}

export function useResolve(caseId: string) {
  return useReviewCommand(caseId, (v: { discrepancyId: string; resolution: ResolutionType; note: string; expectedVersion: number }) =>
    apiFetch<DiscrepancyReview>(`/cases/${caseId}/discrepancies/${v.discrepancyId}/resolutions`, {
      method: 'POST',
      body: { resolution: v.resolution, note: v.note, expected_version: v.expectedVersion },
    }),
  );
}

export function useAddReviewNote(caseId: string) {
  return useReviewCommand(caseId, (v: { discrepancyId: string; kind: NoteKind; note: string }) =>
    apiFetch<DiscrepancyReview>(`/cases/${caseId}/discrepancies/${v.discrepancyId}/notes`, {
      method: 'POST',
      body: { kind: v.kind, note: v.note },
    }),
  );
}

export function useRequestClarification(caseId: string) {
  return useReviewCommand(caseId, (v: { discrepancyIds: string[]; message: string }) =>
    apiFetch<Clarification[]>(`/cases/${caseId}/clarifications`, {
      method: 'POST',
      body: { discrepancy_ids: v.discrepancyIds, message: v.message },
    }),
  );
}

export interface Report {
  id: string;
  version_no: number;
  status: 'DRAFT' | 'APPROVED';
  outcome: PreliminaryOutcome;
  content: ReportContent;
  content_sha256: string;
  generated_by_name: string | null;
  created_at: string;
  approved_by_name: string | null;
  approved_at: string | null;
  approval_statement: string | null;
  is_latest: boolean;
  is_current: boolean;
  can_approve: boolean;
  case_status: CaseStatus;
}

export interface ReportView {
  report: Report | null;
  can_generate: boolean;
  open_count: number;
}

export interface ReportRow {
  field: string;
  result: RowResult;
  values: Array<{ source: string; value: string | null; match: CellMatch }>;
}

export interface ReportSection {
  title: string;
  rows: ReportRow[];
  discrepancy_ids: string[];
  ai_summary: { text: string; generated_by: 'AI' | 'TEMPLATE'; model: string; prompt_version: string } | null;
}

export interface ReportItem {
  id: string;
  code: string;
  title: string;
  impact: Impact;
  field: string | null;
  rule_id: string;
  finding: string;
  ai_explanation: ReportSection['ai_summary'];
  state: ReviewState;
  resolution: { type: ResolutionType; label: string; note: string; decided_by: string | null; decided_at: string; version_no: number } | null;
  evidence_refs: string[];
}

interface AgentReportValues {
  subject: string | null;
  sources: Array<{ source: string; value: string | null }>;
}

export interface AgentReportCheck {
  check: string;
  status: string;
  explanation: string | null;
  values: AgentReportValues;
}

export interface AgentReportFinding {
  finding: string;
  classification: string;
  explanation: string;
  confidence: number | null;
  values: AgentReportValues;
}

interface AgentReportArea {
  status: string | null;
  summary: string;
  checks: AgentReportCheck[];
}

export interface ReportAiAnalysis {
  available: boolean;
  analysis_no: number;
  analysed_at: string;
  current: boolean;
  summary: string;
  human_review: {
    status: 'AWAITING_DECISIONS' | 'DECISIONS_RECORDED';
    findings: number;
    awaiting: number;
    follow_up: number;
    resolved: number;
  };
  sections: {
    title: string;
    notice: string;
    documents_reviewed: Array<{ document: string; readable: boolean; warnings: number }>;
    checks_performed: Array<{ agent: string; status: string | null; summary: string }>;
    identity_consistency: AgentReportArea;
    education_consistency: AgentReportArea;
    employment_consistency: AgentReportArea;
    discrepancies: AgentReportFinding[];
    missing_evidence: AgentReportFinding[];
    review_priority: { priority: string; reasons: string[]; note: string } | null;
    ai_explanation: string;
  } | null;
}

export interface ReportContent {
  title: string;
  disclaimer: string;
  outcome: PreliminaryOutcome;
  candidate: { name: string; candidate_code: string; position: string | null; department: string | null };
  case: {
    reference: string;
    assigned_analyst: string | null;
    assigned_hr: string | null;
    created_at: string;
    submitted_at: string | null;
    comparison_run: number;
    ruleset_version: string;
    comparison_outcome: PreliminaryOutcome;
  };
  consent: { state: string; notice_version: string; purpose: string; given_at: string; withdrawn_at: string | null } | null;
  documents_received: Array<{
    ref: string;
    document_type: string;
    label: string;
    filename: string;
    version_no: number;
    uploaded_at: string;
    quality: string | null;
    received_as: 'SUBMISSION' | 'CLARIFICATION';
  }>;
  identity_review: ReportSection[];
  employment_review: ReportSection[];
  education_review: ReportSection[];
  uan_review: { documents: string[]; rows: ReportRow[]; discrepancy_ids: string[]; note: string };
  open_discrepancies: ReportItem[];
  resolved_discrepancies: ReportItem[];
  missing_information: Array<{ id: string; title: string; finding: string; state: ReviewState }>;
  low_confidence_fields: Array<{ document_ref: string; field: string; confidence: number; review_status: string }>;
  human_verification_requirements: string[];
  clarifications: Array<{ message: string; requested_at: string; status: string; response: string | null; responded_at: string | null; attachments: Array<string | null> }>;
  evidence_references: Array<{
    ref: string;
    source: EvidenceSource;
    label: string | null;
    value: string | null;
    field: string | null;
    document_ref: string | null;
    page: number | null;
    source_text: string | null;
    review_status: string | null;
  }>;
  counts: { discrepancies: number; open: number; follow_up: number; resolved: number };
  ai_disclosure: string;
  /** Present only when the AI agents were run for the case. */
  ai_analysis?: ReportAiAnalysis;
  /** Only when values were accepted by the system and not checked by a person. */
  automatic_review?: { notice: string; accepted: number; unclear: Array<{ document_ref: string | null; field: string }> };
}

export function useReport(caseId: string | undefined, enabled = true) {
  return useQuery({
    queryKey: ['cases', 'report', caseId ?? ''],
    queryFn: ({ signal }) => apiFetch<ReportView>(`/cases/${caseId}/report`, { signal }),
    enabled: enabled && !!caseId,
  });
}

export function useGenerateReport(caseId: string) {
  return useReviewCommand(caseId, () => apiFetch<ReportView>(`/cases/${caseId}/report`, { method: 'POST' }));
}

export function useApproveReport(caseId: string) {
  return useReviewCommand(caseId, (v: { reportId: string; contentSha256: string }) =>
    apiFetch<ReportView>(`/cases/${caseId}/report/${v.reportId}/approve`, {
      method: 'POST',
      body: { content_sha256: v.contentSha256, confirm: true },
    }),
  );
}

const key = (caseId: string) => ['cases', 'preliminary-review', caseId];

export function usePreliminaryReview(caseId: string | undefined, enabled = true) {
  return useQuery({
    queryKey: key(caseId ?? ''),
    queryFn: ({ signal }) => apiFetch<PreliminaryReview>(`/cases/${caseId}/preliminary-review`, { signal }),
    enabled: enabled && !!caseId,
  });
}

/** Completes extraction review (runs the comparison) or re-runs it; refreshes the case views. */
export function useComparisonCommand(caseId: string, command: 'complete' | 'rerun') {
  const qc = useQueryClient();
  const path = command === 'complete' ? 'extraction-review/complete' : 'preliminary-review/run';
  return useMutation({
    mutationFn: () => apiFetch<PreliminaryReview>(`/cases/${caseId}/${path}`, { method: 'POST' }),
    onSuccess: (data) => qc.setQueryData(key(caseId), data),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ['cases', 'agents', caseId] }); // they run after a comparison
      void qc.invalidateQueries({ queryKey: ['cases', 'detail', caseId] });
      void qc.invalidateQueries({ queryKey: ['cases', 'intelligence', caseId] });
      void qc.invalidateQueries({ queryKey: ['cases', 'activity', caseId] });
      void qc.invalidateQueries({ queryKey: ['cases', 'list'] });
    },
  });
}
