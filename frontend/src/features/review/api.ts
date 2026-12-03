import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { FieldReviewStatus } from '../../design-system';
import { apiFetch } from '../../lib/api';
import type { CaseStatus } from '../cases/caseStatus';
import type { EvidenceType } from '../cases/api';

export type DocumentQuality = 'READABLE' | 'LOW_QUALITY' | 'UNREADABLE' | 'INCOMPLETE';
export type DocumentClass = EvidenceType | 'OTHER' | 'UNKNOWN';
export type ReviewAction = 'APPROVE' | 'EDIT' | 'REJECT' | 'UNAVAILABLE';
export type AnalysisStatus = 'COMPLETED' | 'COMPLETED_WITH_ERRORS' | 'FAILED';

export interface BoundingBox {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface FieldReview {
  id: string;
  action: ReviewAction;
  from_status: FieldReviewStatus;
  to_status: FieldReviewStatus;
  original_ai_value: string | null;
  previous_value: string | null;
  corrected_value: string | null;
  reason: string | null;
  reviewer_id: string;
  reviewer_name: string | null;
  created_at: string;
}

export interface ExtractedField {
  id: string;
  document_id: string;
  field_name: string;
  label: string;
  kind: string;
  /** Original AI value; never changed by reviews. */
  value: string | null;
  normalized_value: string | null;
  confidence: number;
  page: number | null;
  evidence_text: string | null;
  bounding_box: BoundingBox | null;
  model_version: string;
  flags: string[];
  review_status: FieldReviewStatus;
  reviewed_value: string | null;
  reviewed_normalized_value: string | null;
  reviewed_by_name: string | null;
  reviewed_at: string | null;
  version: number;
  history: FieldReview[];
}

export interface OcrPage {
  page_no: number;
  text: string;
  language: string;
  confidence: number;
  width: number | null;
  height: number | null;
  lines: Array<{ text: string; confidence: number; bbox: BoundingBox | null }>;
}

export interface Analysis {
  id: string;
  status: AnalysisStatus;
  declared_type: EvidenceType;
  quality: DocumentQuality;
  quality_confidence: number;
  quality_reasons: string[];
  quality_summary: string;
  classified_type: DocumentClass;
  classification_confidence: number;
  classification_rationale: string;
  type_mismatch: boolean;
  extraction_type: DocumentClass | null;
  ocr_engine: string;
  ocr_status: string;
  ocr_language: string;
  ocr_confidence: number;
  page_count: number;
  provider: string;
  model_id: string;
  prompt_versions: Record<string, string>;
  errors: Array<Record<string, string>>;
  created_at: string;
}

export interface DocumentAnalysisDetail {
  case_status: CaseStatus;
  can_review: boolean;
  document: {
    id: string;
    document_type: EvidenceType;
    label: string;
    version_id: string;
    version_no: number;
    original_filename: string;
    content_type: string;
    size_bytes: number;
  };
  analysis: Analysis | null;
  pages: OcrPage[];
  fields: ExtractedField[];
}

export interface DocumentIntelligenceSummary {
  document_id: string;
  document_type: EvidenceType;
  label: string;
  original_filename: string;
  version_no: number;
  analysis_id: string | null;
  analysis_status: AnalysisStatus | null;
  quality: DocumentQuality | null;
  classified_type: DocumentClass | null;
  classification_confidence: number | null;
  type_mismatch: boolean;
  fields_total: number;
  fields_found: number;
  fields_reviewed: number;
}

export interface CaseIntelligence {
  case_status: CaseStatus;
  can_review: boolean;
  documents: DocumentIntelligenceSummary[];
}

export function useCaseIntelligence(caseId: string, enabled: boolean) {
  return useQuery({
    queryKey: ['cases', 'intelligence', caseId],
    queryFn: ({ signal }) => apiFetch<CaseIntelligence>(`/cases/${caseId}/intelligence`, { signal }),
    enabled,
  });
}

export function useDocumentAnalysis(caseId: string | undefined, documentId: string | undefined) {
  return useQuery({
    queryKey: ['cases', 'analysis', caseId, documentId],
    queryFn: ({ signal }) =>
      apiFetch<DocumentAnalysisDetail>(`/cases/${caseId}/documents/${documentId}/analysis`, { signal }),
    enabled: !!caseId && !!documentId,
  });
}

export interface ReviewInput {
  field: ExtractedField;
  action: ReviewAction;
  value?: string;
  reason?: string;
}

/** Records a review decision, then refreshes the analysis, case summary and activity. */
export function useReviewField(caseId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ field, action, value, reason }: ReviewInput) =>
      apiFetch<ExtractedField>(`/cases/${caseId}/fields/${field.id}/review`, {
        method: 'POST',
        body: { action, value: value ?? null, reason: reason ?? null, expected_version: field.version },
      }),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ['cases', 'analysis', caseId] });
      void qc.invalidateQueries({ queryKey: ['cases', 'intelligence', caseId] });
      void qc.invalidateQueries({ queryKey: ['cases', 'activity', caseId] });
      // A correction in an automatically processed case compares again and drafts a new report.
      for (const k of ['agents', 'report', 'preliminary-review', 'detail'])
        void qc.invalidateQueries({ queryKey: ['cases', k, caseId] });
    },
  });
}

export const QUALITY_PRESENTATION: Record<DocumentQuality, { label: string; tone: 'ok' | 'review' | 'incomplete' | 'error' }> = {
  READABLE: { label: 'Readable', tone: 'ok' },
  LOW_QUALITY: { label: 'Low quality', tone: 'review' },
  INCOMPLETE: { label: 'Incomplete', tone: 'incomplete' },
  UNREADABLE: { label: 'Unreadable', tone: 'error' },
};

export const CLASS_LABELS: Record<DocumentClass, string> = {
  IDENTITY_DOCUMENT: 'Identity document',
  RESUME: 'Resume',
  OFFER_LETTER: 'Offer letter',
  EXPERIENCE_LETTER: 'Experience letter',
  RELIEVING_LETTER: 'Relieving letter',
  PAYSLIP: 'Payslip',
  DEGREE_CERTIFICATE: 'Degree certificate',
  MARKSHEET: 'Marksheet',
  UAN_EPFO_EVIDENCE: 'UAN/EPFO evidence',
  OTHER: 'Other document',
  UNKNOWN: 'Could not be determined',
};

export const FLAG_LABELS: Record<string, string> = {
  low_source_text_confidence: 'The source text is partly garbled. Check this value carefully against the document.',
  ungrounded_value_discarded: 'A value was suggested but not found in the document, so it was discarded.',
  value_not_in_evidence: 'A value was suggested that did not match its source text, so it was discarded.',
  not_extracted_unreadable: 'Not read because the document is unreadable.',
  extraction_unavailable: 'Automated extraction was unavailable for this document.',
  not_normalizable: 'The value could not be converted to a standard format.',
};

export const QUALITY_REASON_LABELS: Record<string, string> = {
  NO_TEXT: 'No text found',
  PARSE_FAILED: 'File could not be read',
  OCR_UNAVAILABLE: 'Image text reading is not available',
  TOO_LITTLE_TEXT: 'Very little text',
  LOW_TEXT_CONFIDENCE: 'Text partly garbled',
  MISSING_PAGES: 'Pages appear to be missing',
  CONTINUES_BEYOND_LAST_PAGE: 'Text continues beyond the last page',
};
