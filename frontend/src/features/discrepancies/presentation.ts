import type { StatusTone } from '../../design-system';
import type { CellMatch, Impact, RowResult } from './api';

/** Row results use the same neutral wording as the preliminary outcomes. */
export const ROW_RESULT: Record<RowResult, { label: string; tone: StatusTone }> = {
  NO_MISMATCH_DETECTED: { label: 'No mismatch detected', tone: 'ok' },
  REVIEW_REQUIRED: { label: 'Review required', tone: 'review' },
  INCOMPLETE: { label: 'Incomplete', tone: 'incomplete' },
  NOT_COMPARED: { label: 'Not compared', tone: 'neutral' },
};

/** Cell markers are always text (plus an icon), never colour alone. */
export const CELL_MATCH: Record<CellMatch, { label: string; tone: StatusTone } | null> = {
  BASELINE: null,
  EXACT: { label: 'Same', tone: 'ok' },
  NORMALIZED: { label: 'Possible match', tone: 'ok' },
  MISMATCH: { label: 'Differs', tone: 'review' },
  MISSING: { label: 'Not available', tone: 'incomplete' },
  NOT_APPLICABLE: null,
};

export const IMPACT: Record<Impact, { label: string; tone: StatusTone }> = {
  REVIEW_REQUIRED: { label: 'Review required', tone: 'review' },
  INCOMPLETE: { label: 'Incomplete', tone: 'incomplete' },
};

export const MAPPING_LABELS: Record<string, string> = {
  COMPANY_SUFFIX: 'company suffix',
  ORGANIZATION_ABBREVIATION: 'organisation abbreviation',
  DEGREE_ABBREVIATION: 'degree abbreviation',
  DEGREE_QUALIFIER: 'degree wording',
  SPECIALIZATION_ABBREVIATION: 'specialization abbreviation',
  DESIGNATION_ABBREVIATION: 'designation abbreviation',
  HONORIFIC: 'title (Mr/Ms/Dr)',
  DECLARED_OTHER_NAME: 'other name declared by the candidate',
  IDENTIFIER_SEPARATORS: 'separators',
  DATE_MONTH_PRECISION: 'month only',
  DATE_FORMAT: 'date format',
};

export const CODE_LABELS: Record<string, string> = {
  MISSING_DOCUMENT: 'Missing document',
  MISSING_FIELD: 'Missing field',
  LOW_EXTRACTION_CONFIDENCE: 'Low extraction confidence',
  NAME_MISMATCH: 'Name mismatch',
  EMPLOYER_NAME_MISMATCH: 'Employer name mismatch',
  EMPLOYEE_ID_MISMATCH: 'Employee ID mismatch',
  DESIGNATION_MISMATCH: 'Designation mismatch',
  EMPLOYMENT_START_DATE_MISMATCH: 'Start date mismatch',
  EMPLOYMENT_END_DATE_MISMATCH: 'End date mismatch',
  EMPLOYMENT_GAP: 'Employment gap',
  EMPLOYMENT_OVERLAP: 'Employment overlap',
  INSTITUTION_MISMATCH: 'Institution mismatch',
  DEGREE_MISMATCH: 'Degree mismatch',
  SPECIALIZATION_MISMATCH: 'Specialization mismatch',
  GRADUATION_YEAR_MISMATCH: 'Graduation year mismatch',
  UAN_EMPLOYER_MISMATCH: 'UAN/EPFO employer mismatch',
  UAN_PERIOD_MISMATCH: 'UAN/EPFO period mismatch',
  CROSS_DOCUMENT_MISMATCH: 'Cross-document mismatch',
};

export const REVIEW_STATUS_NOTE: Record<string, string> = {
  APPROVED: 'approved by analyst',
  EDITED: 'corrected by analyst',
};

export const REVIEW_STATE: Record<'OPEN' | 'RESOLVED' | 'FOLLOW_UP', { label: string; tone: StatusTone }> = {
  OPEN: { label: 'Awaiting decision', tone: 'neutral' },
  RESOLVED: { label: 'Resolved by analyst', tone: 'ok' },
  FOLLOW_UP: { label: 'Needs follow-up', tone: 'review' },
};

/** Resolution choices in the order an analyst usually considers them. */
export const RESOLUTION_OPTIONS: Array<{ value: string; label: string; description: string }> = [
  { value: 'NO_MATERIAL_DIFFERENCE', label: 'No material difference', description: 'The values describe the same thing (for example a formatting or naming variant).' },
  { value: 'ACCEPTABLE_EXPLANATION', label: 'Acceptable explanation', description: "The candidate's explanation accounts for the difference." },
  { value: 'ADDITIONAL_EVIDENCE_RECEIVED', label: 'Additional evidence received', description: 'Evidence sent in answer to a clarification request supports the declared value.' },
  { value: 'CANDIDATE_DATA_CORRECTED', label: 'Candidate data corrected', description: 'The candidate confirmed a correction to what they declared.' },
  { value: 'AI_EXTRACTION_CORRECTED', label: 'AI extraction corrected', description: 'The automated reading was wrong; the document supports the declared value.' },
  { value: 'INSUFFICIENT_EVIDENCE', label: 'Insufficient evidence', description: 'The evidence is not enough to complete this check. Stays open as a follow-up.' },
  { value: 'REQUIRES_AUTHORITATIVE_VERIFICATION', label: 'Requires authoritative verification', description: 'Must be confirmed with the issuing organisation. Stays open as a follow-up.' },
];

/** Recommended next step of a rule finding (deterministic assessment). */
export const ACTION_LABEL: Record<string, string> = {
  MANUAL_REVIEW_REQUIRED: 'Manual review required',
  REQUEST_CLARIFICATION: 'Ask the candidate for clarification',
  REQUEST_MISSING_DOCUMENT: 'Request the missing document',
  CHECK_EXTRACTED_VALUE: 'Check the value read from the document',
};

/** Generic rule titles name the field they are about ("Sources do not agree: employer name"). */
const GENERIC_CODES = new Set(['CROSS_DOCUMENT_MISMATCH', 'MISSING_FIELD', 'LOW_EXTRACTION_CONFIDENCE']);
export function findingTitle(d: { code: string; title: string; field_name: string | null }): string {
  if (!GENERIC_CODES.has(d.code) || !d.field_name) return d.title;
  const words = d.field_name.replace(/_/g, ' ').replace(/([a-z])([A-Z])/g, '$1 $2').toLowerCase();
  return `${d.title}: ${words}`;
}
