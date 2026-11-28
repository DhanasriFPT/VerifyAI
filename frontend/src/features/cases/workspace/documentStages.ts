import { formatDateTime } from '../../../lib/format';
import type { DocumentIntelligenceSummary } from '../../review/api';
import type { StaffDocument } from '../api';
import type { CaseStatus } from '../caseStatus';
import { checkOf, type ScreeningRun } from '../screeningApi';

export type StageState = 'done' | 'running' | 'waiting' | 'attention' | 'failed' | 'limited' | 'not-performed' | 'restricted';

export interface Stage {
  label: string;
  state: StageState;
  detail: string;
}

const COMPARED = new Set<CaseStatus>([
  'PRELIMINARY_REVIEW',
  'CLARIFICATION_REQUIRED',
  'ANALYST_REVIEW',
  'READY_FOR_AUTHORITATIVE_VERIFICATION',
  'PRELIMINARY_REVIEW_COMPLETED',
]);

const QUALITY: Record<string, string> = {
  READABLE: 'Text read; quality readable',
  LOW_QUALITY: 'Text read with low quality; values need careful checking',
  INCOMPLETE: 'Pages or sections appear to be missing',
  UNREADABLE: 'No usable text could be read',
};

const SIGNATURE_STAGE: Record<string, Stage> = {
  DIGITAL_SIGNATURE_NOT_PRESENT: {
    label: 'Digital-signature analysis',
    state: 'done',
    detail: 'No digital signature present. This is normal for most documents and is not an indicator.',
  },
  DIGITAL_SIGNATURE_VALID: {
    label: 'Digital-signature analysis',
    state: 'done',
    detail: 'Digital signature valid: the signed file is unchanged and the signer is in the local trust store. This does not show the content is true.',
  },
  DIGITAL_SIGNATURE_INTACT_NOT_TRUSTED: {
    label: 'Digital-signature analysis',
    state: 'done',
    detail: 'The signature matches the file, but the signer is not in the local trust store, so who signed it is not confirmed.',
  },
  DIGITAL_SIGNATURE_INVALID: {
    label: 'Digital-signature analysis',
    state: 'attention',
    detail: 'Digital signature invalid: the file was changed after signing or the signature is damaged. See the screening findings.',
  },
};

/**
 * The processing stages of one document. Only checks that actually ran are shown as done; the
 * development malware scanner is shown as a limited check, and screening checks that are not
 * implemented yet are shown as "Not performed" (never as passed).
 */
export function documentStages(
  doc: StaffDocument,
  intel: DocumentIntelligenceSummary | undefined,
  caseStatus: CaseStatus,
  canOpen: boolean,
  screening?: ScreeningRun | null,
): Stage[] {
  const v = doc.current_version;
  const devScanner = (v.scan_engine ?? '').startsWith('dev-');
  const compared = COMPARED.has(caseStatus);

  let reading: Stage;
  if (!canOpen) reading = { label: 'OCR and field extraction', state: 'restricted', detail: 'Reading results are shown to BGV analysts and administrators.' };
  else if (intel?.analysis_status === 'COMPLETED')
    reading = {
      label: 'OCR and field extraction',
      state: intel.quality && intel.quality !== 'READABLE' ? 'attention' : 'done',
      detail: `${QUALITY[intel.quality ?? ''] ?? 'Text read'}. ${intel.fields_found} of ${intel.fields_total} expected fields found.`,
    };
  else if (intel?.analysis_status === 'COMPLETED_WITH_ERRORS')
    reading = { label: 'OCR and field extraction', state: 'attention', detail: 'Read with partial errors; values need careful checking.' };
  else if (intel?.analysis_status === 'FAILED')
    reading = { label: 'OCR and field extraction', state: 'failed', detail: 'The document could not be read automatically. A person can still review the original.' };
  else if (caseStatus === 'AI_PROCESSING') reading = { label: 'OCR and field extraction', state: 'running', detail: 'Reading the document now.' };
  else reading = { label: 'OCR and field extraction', state: 'waiting', detail: 'Starts after the candidate submits.' };

  const reviewed = intel ? intel.fields_reviewed >= intel.fields_found : false;

  // Screening results (a later stage of processing). Without a run they are "not performed".
  const meta = checkOf(screening, 'metadata');
  const pdf = checkOf(screening, 'pdf_structure');
  const hash = checkOf(screening, 'file_hash');
  const indicators = (provider: string) =>
    screening?.findings.filter((f) => f.provider === provider && f.severity !== 'INFORMATIONAL').length ?? 0;
  const metadataStage: Stage = !meta
    ? { label: 'Metadata analysis', state: canOpen ? 'waiting' : 'restricted', detail: canOpen ? 'Runs after the document is read.' : 'Screening results are shown to BGV analysts and administrators.' }
    : meta.status !== 'COMPLETED'
      ? { label: 'Metadata analysis', state: 'failed', detail: 'The metadata could not be read.' }
      : indicators('metadata')
        ? { label: 'Metadata analysis', state: 'attention', detail: `${indicators('metadata')} indicator(s) to review (${meta.tool}). Metadata alone never shows a document was altered.` }
        : { label: 'Metadata analysis', state: 'done', detail: `No metadata indicator (${meta.tool}).` };
  const sig = checkOf(screening, 'digital_signature');
  const pending = (label: string): Stage => ({
    label,
    state: canOpen ? 'waiting' : 'restricted',
    detail: canOpen ? 'Runs after the document is read.' : 'Screening results are shown to BGV analysts and administrators.',
  });
  const SIG = 'Digital-signature analysis';
  const signatureStage: Stage = sig
    ? sig.status === 'SKIPPED'
      ? { label: SIG, state: 'done', detail: 'Not applicable: only PDF files can carry a cryptographic signature. A picture of a handwritten signature is not a digital signature.' }
      : sig.status !== 'COMPLETED'
        ? { label: SIG, state: 'failed', detail: 'The signature could not be checked.' }
        : SIGNATURE_STAGE[sig.result_code] ?? { label: SIG, state: 'attention', detail: 'See the screening findings.' }
    : !pdf
      ? pending(SIG)
      : pdf.status === 'SKIPPED'
        ? { label: SIG, state: 'done', detail: 'Not applicable: images cannot carry a PDF digital signature.' }
        : pdf.result_code === 'DIGITAL_SIGNATURE_NOT_PRESENT'
          ? { label: SIG, state: 'done', detail: 'No digital signature present. This is normal for most documents and is not an indicator.' }
          : { label: SIG, state: 'not-performed', detail: 'A digital signature is present. Run screening again to validate it.' };
  const forensic = checkOf(screening, 'image_forensics');
  const FOR = 'Image-forensics screening';
  const forensicsStage: Stage = !forensic
    ? screening
      ? { label: FOR, state: 'not-performed', detail: 'Not part of this screening run. Run screening again to include it.' }
      : pending(FOR)
    : forensic.status === 'SKIPPED'
      ? { label: FOR, state: 'done', detail: 'Not applicable: digital PDFs with a text layer are not pixel-screened (scans and photos are).' }
      : forensic.status !== 'COMPLETED'
        ? { label: FOR, state: 'failed', detail: 'The images could not be screened.' }
        : indicators('image_forensics')
          ? { label: FOR, state: 'attention', detail: `${indicators('image_forensics')} experimental indicator(s) marked for a person to look at. They never show that a document was altered.` }
          : { label: FOR, state: 'done', detail: 'No copied-region or noise indicator found (experimental screening; it cannot rule out changes).' };
  const notInRun = (label: string): Stage =>
    screening ? { label, state: 'not-performed', detail: 'Not part of this screening run. Run screening again to include it.' } : pending(label);
  const qr = checkOf(screening, 'qr_barcode');
  const QR = 'QR code / barcode decoding';
  const qrStage: Stage = !qr
    ? notInRun(QR)
    : qr.status === 'NOT_AVAILABLE'
      ? { label: QR, state: 'limited', detail: 'The local decoder is not installed, so codes were not read.' }
      : qr.status !== 'COMPLETED'
        ? { label: QR, state: qr.status === 'SKIPPED' ? 'done' : 'failed', detail: qr.status === 'SKIPPED' ? 'Not applicable.' : 'Codes could not be read.' }
        : qr.result_code === 'QR_NOT_FOUND'
          ? { label: QR, state: 'done', detail: 'No readable QR code or barcode.' }
          : indicators('qr_barcode')
            ? { label: QR, state: 'attention', detail: 'Code decoded; its contents or address need a look (see findings). No authoritative issuer verification was performed.' }
            : { label: QR, state: 'done', detail: 'QR code decoded. No authoritative issuer verification was performed.' };
  const tmpl = checkOf(screening, 'template_comparison');
  const TPL = 'Reference-template comparison';
  const templateStage: Stage = !tmpl
    ? notInRun(TPL)
    : tmpl.status === 'SKIPPED'
      ? { label: TPL, state: 'not-performed', detail: 'No internal reference template exists for this document type.' }
      : tmpl.status !== 'COMPLETED'
        ? { label: TPL, state: 'failed', detail: 'The comparison could not be made.' }
        : tmpl.result_code === 'TEMPLATE_NOT_APPLICABLE'
          ? { label: TPL, state: 'done', detail: 'No reference template matches this issuer or layout. This is not an indicator.' }
          : indicators('template_comparison')
            ? { label: TPL, state: 'attention', detail: `${indicators('template_comparison')} difference(s) from the reference template for a person to look at. Layouts change legitimately; this never shows a document was altered.` }
            : { label: TPL, state: 'done', detail: 'Consistent with the reference template in the compared areas. This does not show the document is authentic.' };
  const hashStage: Stage = hash?.result_code === 'STORED_FILE_CHANGED'
    ? { label: 'SHA-256 fingerprint', state: 'failed', detail: 'The stored file no longer matches its recorded fingerprint.' }
    : hash?.result_code === 'DUPLICATE_DETECTED'
      ? { label: 'SHA-256 fingerprint', state: 'attention', detail: 'An identical copy of this file exists elsewhere (see screening findings).' }
      : { label: 'SHA-256 fingerprint', state: 'done', detail: `${v.sha256.slice(0, 16)}… (identifies this exact file; it does not show the file is authentic)` };

  return [
    { label: 'Uploaded', state: 'done', detail: `${formatDateTime(v.uploaded_at)} by ${v.uploaded_by_type === 'CANDIDATE' ? 'the candidate' : v.uploaded_by_type.toLowerCase()}` },
    { label: 'File validation', state: 'done', detail: 'File type, size and content signature accepted.' },
    devScanner
      ? { label: 'Malware scan', state: 'limited', detail: `Development test scanner only (${v.scan_engine}). It detects a standard test file, not real malware.` }
      : v.scan_status === 'CLEAN'
        ? { label: 'Malware scan', state: 'done', detail: `No threat reported by ${v.scan_engine ?? 'the scanner'}.` }
        : { label: 'Malware scan', state: 'waiting', detail: 'Scan result not recorded.' },
    hashStage,
    reading,
    metadataStage,
    signatureStage,
    forensicsStage,
    qrStage,
    templateStage,
    compared
      ? { label: 'Cross-document comparison', state: 'done', detail: 'Compared with the candidate’s declarations by the comparison rules.' }
      : { label: 'Cross-document comparison', state: 'waiting', detail: 'Runs after the extracted values are confirmed by a person.' },
    compared || (canOpen && reviewed && intel?.analysis_status)
      ? { label: 'Ready for review', state: 'done', detail: 'Available for human review.' }
      : { label: 'Ready for review', state: 'waiting', detail: 'After processing and value confirmation.' },
  ];
}

