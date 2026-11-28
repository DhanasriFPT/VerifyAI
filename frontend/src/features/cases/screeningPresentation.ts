import type { StatusTone } from '../../design-system';
import type { ScreeningResult, Severity } from './screeningApi';

export const RESULT: Record<ScreeningResult, { label: string; tone: StatusTone }> = {
  NO_SUSPICIOUS_INDICATORS_DETECTED: { label: 'No suspicious indicators detected', tone: 'ok' },
  SUSPICIOUS_INDICATORS_DETECTED: { label: 'Suspicious indicators detected', tone: 'review' },
  MANUAL_REVIEW_REQUIRED: { label: 'Manual review required', tone: 'review' },
  INSUFFICIENT_EVIDENCE: { label: 'Insufficient evidence', tone: 'incomplete' },
  ANALYSIS_NOT_AVAILABLE: { label: 'Analysis not available', tone: 'neutral' },
};

export const SEVERITY: Record<Severity, { label: string; tone: StatusTone; rank: number }> = {
  HIGH: { label: 'High', tone: 'error', rank: 3 },
  MEDIUM: { label: 'Medium', tone: 'review', rank: 2 },
  LOW: { label: 'Low', tone: 'incomplete', rank: 1 },
  INFORMATIONAL: { label: 'Informational', tone: 'neutral', rank: 0 },
};

export const PROVIDER_LABEL: Record<string, string> = {
  file_validation: 'File validation',
  malware_scan: 'Malware scan',
  file_hash: 'SHA-256 fingerprint',
  ocr: 'OCR',
  metadata: 'Metadata',
  pdf_structure: 'PDF structure',
  digital_signature: 'Digital signature',
  image_forensics: 'Image forensics (experimental)',
  qr_barcode: 'QR code / barcode',
  template_comparison: 'Reference template',
  storage: 'Storage',
};

export const TRIGGER_LABEL: Record<string, string> = {
  PROCESSING: 'after reading',
  RERUN: 'run again by a reviewer',
  BACKFILL: 'screened later',
};

/** Plain-language result of each check (codes from the API). Unknown codes fall back to a
 *  neutral rendering of the code. */
export const CHECK_RESULT: Record<string, string> = {
  FILE_VALID: 'file type and structure accepted',
  FILE_VALIDATION_FAILED: 'stored file fails the upload checks',
  MALWARE_SCAN_CLEAN: 'no threat reported',
  MALWARE_SCAN_NOT_AVAILABLE: 'real malware scan not available',
  HASH_MATCHES_UPLOAD: 'fingerprint matches the upload',
  HASH_VERIFIED: 'fingerprint matches the upload', // code used by earlier runs
  DUPLICATE_DETECTED: 'identical copy found elsewhere',
  STORED_FILE_CHANGED: 'stored file differs from the upload',
  OCR_COMPLETED: 'text read',
  OCR_LOW_QUALITY: 'text read with limited quality',
  OCR_UNREADABLE: 'text could not be read',
  OCR_FAILED: 'reading failed',
  OCR_NOT_RUN: 'not read yet',
  METADATA_NO_INDICATOR: 'no metadata indicator',
  METADATA_EDITING_SOFTWARE_DETECTED: 'editing software named in metadata',
  METADATA_DATE_INCONSISTENCY: 'metadata dates need a look',
  METADATA_MISSING: 'no metadata in the file',
  DIGITAL_SIGNATURE_NOT_PRESENT: 'no digital signature (normal)',
  DIGITAL_SIGNATURE_PRESENT_NOT_VALIDATED: 'digital signature present (see the signature check)',
  DIGITAL_SIGNATURE_VALID: 'digital signature valid (local trust store)',
  DIGITAL_SIGNATURE_INTACT_NOT_TRUSTED: 'signature matches the file; signer not in the local trust store',
  DIGITAL_SIGNATURE_INVALID: 'digital signature invalid',
  NOT_A_PDF: 'not a PDF',
  FORENSICS_NO_INDICATOR: 'no copied-region or noise indicator',
  FORENSICS_INDICATORS_FOUND: 'areas marked for a person to look at',
  FORENSICS_NOT_APPLICABLE: 'not applicable (digital PDF)',
  QR_DECODED: 'code decoded (no issuer verification performed)',
  QR_VALUES_DIFFER: 'code contents differ from the document',
  QR_NOT_FOUND: 'no readable code',
  QR_DECODER_NOT_AVAILABLE: 'decoder not installed',
  NOT_APPLICABLE: 'not applicable',
  TEMPLATE_CONSISTENT: 'consistent with the reference template in the compared areas',
  TEMPLATE_DIFFERENCES_FOUND: 'differences from the reference template',
  TEMPLATE_NOT_APPLICABLE: 'no matching reference template (not an indicator)',
  NO_REFERENCE_TEMPLATE: 'no reference template for this document type',
  STORAGE_UNREADABLE: 'stored file could not be read',
};

export function checkResultText(code: string, status: string): string {
  if (status === 'NOT_AVAILABLE' || status === 'FAILED' || status === 'SKIPPED') {
    return CHECK_RESULT[code] ?? status.replace(/_/g, ' ').toLowerCase();
  }
  return CHECK_RESULT[code] ?? code.replace(/_/g, ' ').toLowerCase();
}

/** Results that put a document on the "requires attention" list. */
export function needsAttention(result: ScreeningResult | undefined): boolean {
  return result === 'SUSPICIOUS_INDICATORS_DETECTED' || result === 'MANUAL_REVIEW_REQUIRED';
}

const isBox = (v: Record<string, unknown>) => ['x', 'y', 'w', 'h'].every((k) => typeof v[k] === 'number');
const pctOf = (n: unknown) => `${Math.round(Number(n) * 100)}%`;

/** Evidence values as plain text: lists, page areas and nested records stay readable. */
export function evidenceText(value: unknown): string {
  if (value === null || value === undefined) return '-';
  if (Array.isArray(value)) return value.map((v) => evidenceText(v)).join('; ');
  if (typeof value === 'object') {
    const rec = value as Record<string, unknown>;
    if (isBox(rec)) return `area at ${pctOf(rec.x)} from left, ${pctOf(rec.y)} from top (${pctOf(rec.w)} × ${pctOf(rec.h)} of the page)`;
    return Object.entries(rec)
      .filter(([, v]) => v !== null && v !== undefined)
      .map(([k, v]) => `${k.replace(/_/g, ' ')}: ${evidenceText(v)}`)
      .join(', ');
  }
  return String(value);
}
