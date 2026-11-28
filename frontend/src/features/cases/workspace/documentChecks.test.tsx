import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import type { DocumentIntelligenceSummary } from '../../review/api';
import type { StaffDocument } from '../api';
import { DocumentChecks } from './DocumentChecks';
import { documentStages } from './documentStages';

function doc(scanEngine: string): StaffDocument {
  return {
    id: 'd1',
    document_type: 'EXPERIENCE_LETTER',
    label: 'Experience letter',
    area: 'EMPLOYMENT',
    employment_id: null,
    education_id: null,
    removed_at: null,
    current_version: {
      id: 'v1',
      version_no: 1,
      original_filename: 'letter.pdf',
      content_type: 'application/pdf',
      size_bytes: 1024,
      sha256: 'a'.repeat(64),
      scan_status: 'CLEAN',
      scan_engine: scanEngine,
      uploaded_at: '2026-11-20T10:00:00Z',
      uploaded_by_type: 'CANDIDATE',
    },
    versions: [],
  } as unknown as StaffDocument;
}

const READ: DocumentIntelligenceSummary = {
  document_id: 'd1',
  document_type: 'EXPERIENCE_LETTER',
  label: 'Experience letter',
  original_filename: 'letter.pdf',
  version_no: 1,
  analysis_id: 'a1',
  analysis_status: 'COMPLETED',
  quality: 'READABLE',
  classified_type: 'EXPERIENCE_LETTER',
  classification_confidence: 0.9,
  type_mismatch: false,
  fields_total: 6,
  fields_found: 5,
  fields_reviewed: 5,
} as DocumentIntelligenceSummary;

const byLabel = (stages: ReturnType<typeof documentStages>, label: string) => stages.find((s) => s.label === label);

describe('documentStages', () => {
  it('never shows the development scanner as a real malware pass', () => {
    const stages = documentStages(doc('dev-signature-scanner/1'), READ, 'ANALYST_REVIEW', true);
    expect(byLabel(stages, 'Malware scan')?.state).toBe('limited');
    expect(byLabel(stages, 'Malware scan')?.detail).toMatch(/not real malware/);
    expect(byLabel(stages, 'Malware scan')?.state).not.toBe('done');
  });

  it('reports a real scanner result when one is configured', () => {
    const stages = documentStages(doc('clamav/1.4'), READ, 'ANALYST_REVIEW', true);
    expect(byLabel(stages, 'Malware scan')?.state).toBe('done');
  });

  it('shows checks that have not run as waiting or not performed, never as passed', () => {
    const stages = documentStages(doc('clamav/1.4'), READ, 'ANALYST_REVIEW', true);
    // Without a screening run, the screening checks are still waiting.
    expect(byLabel(stages, 'Metadata analysis')?.state).toBe('waiting');
    expect(byLabel(stages, 'Digital-signature analysis')?.state).toBe('waiting');
    expect(byLabel(stages, 'Image-forensics screening')?.state).toBe('waiting');
    expect(byLabel(stages, 'SHA-256 fingerprint')?.detail).toMatch(/does not show the file is authentic/);
  });

  it('shows reading in progress while the case is processing, and hides results from HR', () => {
    expect(byLabel(documentStages(doc('clamav/1.4'), undefined, 'AI_PROCESSING', true), 'OCR and field extraction')?.state).toBe('running');
    expect(byLabel(documentStages(doc('clamav/1.4'), READ, 'ANALYST_REVIEW', false), 'OCR and field extraction')?.state).toBe('restricted');
    expect(byLabel(documentStages(doc('clamav/1.4'), undefined, 'EXTRACTION_REVIEW', true), 'Cross-document comparison')?.state).toBe('waiting');
  });
});

describe('DocumentChecks', () => {
  it('summarises and expands every stage with a text state', async () => {
    render(<DocumentChecks label="Experience letter" stages={documentStages(doc('dev-signature-scanner/1'), READ, 'ANALYST_REVIEW', true)} />);
    expect(screen.getByText(/6 done · 1 need attention/)).toBeInTheDocument();
    expect(screen.queryByText(/not performed/)).toBeNull(); // every stage now exists
    await userEvent.click(screen.getByText('Show checks'));
    const list = screen.getByRole('list', { name: 'Processing checks for Experience letter' });
    expect(within(list).getAllByRole('listitem')).toHaveLength(12);
    expect(within(list).getByText(/Malware scan/).closest('li')).toHaveTextContent('Limited check');
  });
});
