import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { axeViolations, mockFetch, renderWithProviders } from '../../../test/utils';
import type { StaffDocument } from '../api';
import type { DocumentScreening, ScreeningCheck, ScreeningFinding, ScreeningRun } from '../screeningApi';
import { documentStages } from './documentStages';
import { ScreeningPanel } from './ScreeningPanel';

const RUN: ScreeningRun = {
  id: 'r1',
  document_id: 'd1',
  version_id: 'v1',
  run_no: 1,
  trigger: 'PROCESSING',
  status: 'COMPLETED',
  overall_result: 'MANUAL_REVIEW_REQUIRED',
  meaning: 'The automated checks found characteristics a person should look at before relying on this document.',
  config_version: 'screening-v1',
  started_at: '2026-11-22T10:00:00Z',
  completed_at: '2026-11-22T10:00:01Z',
  requested_by_name: null,
  checks: [
    { provider: 'metadata', tool: 'pypdf', tool_version: '5.1', status: 'COMPLETED', result_code: 'METADATA_EDITING_SOFTWARE_DETECTED', summary: '', facts: {}, warnings: ['ExifTool is not installed; basic metadata read instead.'], errors: [], started_at: '', completed_at: '', finding_count: 1 },
    { provider: 'pdf_structure', tool: 'pypdf', tool_version: '5.1', status: 'COMPLETED', result_code: 'DIGITAL_SIGNATURE_NOT_PRESENT', summary: '', facts: { revisions: 2 }, warnings: [], errors: [], started_at: '', completed_at: '', finding_count: 1 },
    { provider: 'file_hash', tool: 'hashlib', tool_version: 'sha256', status: 'COMPLETED', result_code: 'HASH_VERIFIED' /* legacy code from earlier runs */, summary: '', facts: {}, warnings: [], errors: [], started_at: '', completed_at: '', finding_count: 0 },
  ],
  findings: [
    {
      id: 'f2', provider: 'pdf_structure', code: 'PDF_INCREMENTAL_UPDATES', severity: 'INFORMATIONAL', title: 'Saved more than once',
      explanation: 'The PDF contains 2 saved revisions.', recommended_action: 'Compare if other indicators exist.', method: 'PDF structure (pypdf)',
      limitations: 'Structural facts only.', evidence: { revisions: 2 }, page: null, region: null, tool: 'pypdf', tool_version: '5.1',
    },
    {
      id: 'f1', provider: 'metadata', code: 'METADATA_EDITING_SOFTWARE_DETECTED', severity: 'LOW', title: 'Editing software in metadata',
      explanation: "The metadata names 'photoshop'.", recommended_action: 'Compare the document with other evidence.', method: 'File metadata (pypdf)',
      limitations: 'Metadata is an indicator only.', evidence: { software: 'Adobe Photoshop 25.1' }, page: null, region: null, tool: 'pypdf', tool_version: '5.1',
    },
  ],
};

const HASH_CHECK = RUN.checks.find((c) => c.provider === 'file_hash') as ScreeningCheck;

const SCREENING: DocumentScreening = { document_id: 'd1', label: 'Experience letter', run_count: 1, latest: RUN };

describe('ScreeningPanel', () => {
  it('shows the result, the meaning and expandable findings with full detail', async () => {
    mockFetch(() => ({ status: 404, body: {} }));
    const { container } = renderWithProviders(
      <ScreeningPanel caseId="c1" documentId="d1" label="Experience letter" screening={SCREENING} canRerun={false} />,
    );
    const panel = screen.getByRole('region', { name: 'Automated screening for Experience letter' });
    expect(within(panel).getByText('Manual review required')).toBeVisible();
    expect(within(panel).getByText(/a person should look at/)).toBeVisible();
    const list = within(panel).getByRole('list', { name: 'Screening findings for Experience letter' });
    expect(within(list).getAllByRole('listitem')).toHaveLength(1); // informational notes are folded away
    await userEvent.click(within(list).getByText('Editing software in metadata'));
    expect(within(list).getByText('File metadata (pypdf)')).toBeVisible();
    expect(within(list).getByText('Metadata is an indicator only.')).toBeVisible();
    expect(within(list).getByText('Compare the document with other evidence.')).toBeVisible();
    expect(within(list).getByText(/software: Adobe Photoshop 25.1/)).toBeVisible();
    expect(within(panel).getByText('1 informational note')).toBeVisible();
    await userEvent.click(within(panel).getByText('Checks performed (3)'));
    expect(within(panel).getByText(/fingerprint matches the upload/)).toBeVisible();
    expect(within(panel).getByText(/no digital signature \(normal\)/)).toBeVisible();
    expect(within(panel).queryByRole('button', { name: /Run screening again/ })).toBeNull();
    expect(container.textContent).not.toMatch(/\b(authentic|genuine|fake|fraud\w*|verified|passed)\b/i);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('runs the screening again and opens the history', async () => {
    const spy = mockFetch((url, init) => {
      if (url.endsWith('/screening/rerun') && init.method === 'POST') return { status: 201, body: { ...RUN, run_no: 2, trigger: 'RERUN' } };
      if (url.endsWith('/screening/runs')) return { status: 200, body: [{ ...RUN, run_no: 2, trigger: 'RERUN', requested_by_name: 'Synthetic Analyst' }, RUN] };
      return { status: 404, body: {} };
    });
    renderWithProviders(<ScreeningPanel caseId="c1" documentId="d1" label="Experience letter" screening={SCREENING} canRerun />);
    await userEvent.click(screen.getByRole('button', { name: 'Run screening again for Experience letter' }));
    await waitFor(() => expect(spy.mock.calls.some(([u]) => String(u).endsWith('/cases/c1/documents/d1/screening/rerun'))).toBe(true));
    await userEvent.click(screen.getByRole('button', { name: 'Screening history for Experience letter' }));
    const runs = await screen.findByRole('list', { name: 'Screening runs for Experience letter' });
    expect(within(runs).getAllByRole('listitem')).toHaveLength(2);
    expect(within(runs).getByText(/run again by a reviewer by Synthetic Analyst/)).toBeVisible();
  });

  it('loads screening visuals only when opened, with the mandatory label', async () => {
    mockFetch(() => ({ status: 404, body: {} }));
    const artifacts = [
      { id: 'a1', provider: 'image_forensics', name: 'overlay-page-1', kind: 'REGION_OVERLAY' as const, page: 1, url: '/api/v1/cases/c1/screening/artifacts/a1' },
      { id: 'a2', provider: 'image_forensics', name: 'ela-page-1', kind: 'ELA_HEATMAP' as const, page: 1, url: '/api/v1/cases/c1/screening/artifacts/a2' },
    ];
    const { container } = renderWithProviders(
      <ScreeningPanel caseId="c1" documentId="d1" label="Identity document" screening={{ ...SCREENING, label: 'Identity document', latest: { ...RUN, artifacts } }} canRerun={false} />,
    );
    expect(container.querySelector('img')).toBeNull(); // nothing fetched until a reviewer opens it
    await userEvent.click(screen.getByText('Screening visuals (2)'));
    const list = await screen.findByRole('list', { name: 'Screening visuals for Identity document' });
    const images = within(list).getAllByRole('img');
    expect(images.map((i) => i.getAttribute('src'))).toEqual(artifacts.map((a) => a.url));
    expect(images[0]).toHaveAccessibleName(/Marked areas, page 1 of Identity document\. Automated forensic-screening indicator\. Human interpretation is required\./);
    expect(within(list).getAllByText('Automated forensic-screening indicator. Human interpretation is required.')).toHaveLength(2);
    expect(within(list).getByText(/Error-level map \(visual aid only, not a finding\)/)).toBeVisible();
    expect(container.textContent).not.toMatch(/\b(authentic|genuine|fake|fraud\w*|verified|passed|proof)\b/i);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says when a document has not been screened yet', () => {
    mockFetch(() => ({ status: 404, body: {} }));
    renderWithProviders(<ScreeningPanel caseId="c1" documentId="d1" label="Payslip" screening={undefined} canRerun={false} />);
    expect(screen.getByText(/Not screened yet/)).toBeVisible();
  });
});

describe('documentStages with screening', () => {
  const doc = {
    id: 'd1', document_type: 'EXPERIENCE_LETTER', label: 'Experience letter', area: 'EMPLOYMENT', removed_at: null, versions: [],
    current_version: { id: 'v1', version_no: 1, original_filename: 'x.pdf', content_type: 'application/pdf', size_bytes: 1, sha256: 'a'.repeat(64), scan_status: 'CLEAN', scan_engine: 'dev-signature-scanner/1', uploaded_at: '2026-11-22T10:00:00Z', uploaded_by_type: 'CANDIDATE' },
  } as unknown as StaffDocument;
  const stage = (run: ScreeningRun | null, label: string) => documentStages(doc, undefined, 'ANALYST_REVIEW', true, run).find((s) => s.label === label);

  it('uses real screening results instead of "not performed"', () => {
    expect(stage(RUN, 'Metadata analysis')?.state).toBe('attention');
    expect(stage(RUN, 'Digital-signature analysis')?.detail).toMatch(/No digital signature present. This is normal/);
    expect(stage(RUN, 'Digital-signature analysis')?.state).toBe('done');
    // An earlier run without the forensics check says so; it is never shown as passed.
    expect(stage(RUN, 'Image-forensics screening')?.state).toBe('not-performed');
    expect(stage(null, 'Metadata analysis')?.state).toBe('waiting');
  });

  const withCheck = (provider: string, result_code: string, status: ScreeningCheck['status'] = 'COMPLETED', findings = RUN.findings) => ({
    ...RUN,
    findings,
    checks: [...RUN.checks, { ...HASH_CHECK, provider, result_code, status }],
  });

  it('describes digital-signature results without overstating them', () => {
    const valid = stage(withCheck('digital_signature', 'DIGITAL_SIGNATURE_VALID'), 'Digital-signature analysis');
    expect(valid?.state).toBe('done');
    expect(valid?.detail).toMatch(/local trust store\. This does not show the content is true/);
    const untrusted = stage(withCheck('digital_signature', 'DIGITAL_SIGNATURE_INTACT_NOT_TRUSTED'), 'Digital-signature analysis');
    expect(untrusted?.detail).toMatch(/not in the local trust store/);
    expect(stage(withCheck('digital_signature', 'DIGITAL_SIGNATURE_INVALID'), 'Digital-signature analysis')?.state).toBe('attention');
    const image = stage(withCheck('digital_signature', 'NOT_A_PDF', 'SKIPPED'), 'Digital-signature analysis');
    expect(image?.detail).toMatch(/picture of a handwritten signature is not a digital signature/);
  });

  it('shows forensic screening as experimental indicators', () => {
    const marked = withCheck('image_forensics', 'FORENSICS_INDICATORS_FOUND', 'COMPLETED', [
      { ...(RUN.findings[1] as ScreeningFinding), id: 'f9', provider: 'image_forensics', code: 'FORENSIC_DUPLICATED_REGION', severity: 'LOW', page: 1, region: { x: 1, y: 2, w: 3, h: 4 } },
    ]);
    expect(stage(marked, 'Image-forensics screening')?.state).toBe('attention');
    expect(stage(marked, 'Image-forensics screening')?.detail).toMatch(/never show that a document was altered/);
    expect(stage(withCheck('image_forensics', 'FORENSICS_NO_INDICATOR'), 'Image-forensics screening')?.detail).toMatch(/cannot rule out/);
    expect(stage(withCheck('image_forensics', 'FORENSICS_NOT_APPLICABLE', 'SKIPPED'), 'Image-forensics screening')?.detail).toMatch(/Not applicable/);
  });

  it('flags duplicates and integrity problems on the fingerprint stage', () => {
    const dup = { ...RUN, checks: [{ ...HASH_CHECK, result_code: 'DUPLICATE_DETECTED' }] };
    expect(stage(dup, 'SHA-256 fingerprint')?.state).toBe('attention');
    const changed = { ...RUN, checks: [{ ...HASH_CHECK, result_code: 'STORED_FILE_CHANGED' }] };
    expect(stage(changed, 'SHA-256 fingerprint')?.state).toBe('failed');
  });
});

describe('Phase 5 screening results', () => {
  const doc = {
    id: 'd1', document_type: 'EXPERIENCE_LETTER', label: 'Experience letter', area: 'EMPLOYMENT', removed_at: null, versions: [],
    current_version: { id: 'v1', version_no: 1, original_filename: 'x.pdf', content_type: 'application/pdf', size_bytes: 1, sha256: 'a'.repeat(64), scan_status: 'CLEAN', scan_engine: 'clamav/1', uploaded_at: '2026-11-22T10:00:00Z', uploaded_by_type: 'CANDIDATE' },
  } as unknown as StaffDocument;
  const base = RUN.checks.find((c) => c.provider === 'file_hash') as ScreeningCheck;
  const run = (checks: Partial<ScreeningCheck>[], findings = RUN.findings): ScreeningRun => ({
    ...RUN,
    findings,
    checks: [...RUN.checks, ...checks.map((c) => ({ ...base, ...c }) as ScreeningCheck)],
  });
  const stage = (r: ScreeningRun, label: string) => documentStages(doc, undefined, 'ANALYST_REVIEW', true, r).find((s) => s.label === label);

  it('describes QR decoding and template comparison without verdicts', () => {
    const decoded = run([{ provider: 'qr_barcode', result_code: 'QR_DECODED' }]);
    expect(stage(decoded, 'QR code / barcode decoding')?.detail).toBe('QR code decoded. No authoritative issuer verification was performed.');
    expect(stage(run([{ provider: 'template_comparison', result_code: 'NO_REFERENCE_TEMPLATE', status: 'SKIPPED' }]), 'Reference-template comparison')?.state).toBe('not-performed');
    const consistent = stage(run([{ provider: 'template_comparison', result_code: 'TEMPLATE_CONSISTENT' }]), 'Reference-template comparison');
    expect(consistent?.detail).toMatch(/does not show the document is authentic/);
    const differs = run([{ provider: 'template_comparison', result_code: 'TEMPLATE_DIFFERENCES_FOUND' }], [
      { ...(RUN.findings[1] as ScreeningFinding), id: 'f7', provider: 'template_comparison', code: 'TEMPLATE_REGION_DIFFERENT', severity: 'LOW' },
    ]);
    expect(stage(differs, 'Reference-template comparison')?.state).toBe('attention');
    expect(stage(run([{ provider: 'template_comparison', result_code: 'TEMPLATE_NOT_APPLICABLE' }]), 'Reference-template comparison')?.detail).toMatch(/not an indicator/);
    expect(stage(run([{ provider: 'qr_barcode', result_code: 'QR_DECODER_NOT_AVAILABLE', status: 'NOT_AVAILABLE' }]), 'QR code / barcode decoding')?.state).toBe('limited');
  });

  it('lists matching, different and not comparable template items', async () => {
    mockFetch(() => ({ status: 404, body: {} }));
    const facts = {
      template: { id: 't1', name: 'Northwind experience letter', version_no: 2 },
      regions: [
        { label: 'Company emblem', kind: 'LOGO', result: 'DIFFERENT', note: 'Similar content appears at a different position on the page.' },
        { label: 'Company seal', kind: 'STAMP', result: 'MATCHING', note: 'Consistent with the reference area.' },
      ],
      labels: [{ label: 'Employee ID', kind: 'PRINTED_LABEL', result: 'UNSUPPORTED', note: 'No text layer (scan or photo); printed labels are not compared.' }],
      fonts: null,
    };
    const r = run([{ provider: 'template_comparison', result_code: 'TEMPLATE_DIFFERENCES_FOUND', facts }]);
    const { container } = renderWithProviders(
      <ScreeningPanel caseId="c1" documentId="d1" label="Experience letter" screening={{ ...SCREENING, latest: r }} canRerun={false} />,
    );
    await userEvent.click(screen.getByText(/Reference-template comparison: Northwind experience letter \(version 2\)/));
    const list = screen.getByRole('list', { name: 'Template comparison for Experience letter' });
    expect(within(list).getAllByRole('listitem')).toHaveLength(3);
    expect(within(list).getByText('Different')).toBeVisible();
    expect(within(list).getByText('Matching')).toBeVisible();
    expect(within(list).getByText('Not comparable')).toBeVisible();
    expect(container.textContent).not.toMatch(/\b(authentic|genuine|fake|fraud\w*|verified|passed)\b/i);
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe('evidenceText', () => {
  it('renders nested evidence as readable text', async () => {
    const { evidenceText } = await import('../screeningPresentation');
    expect(evidenceText({ x: 0.12, y: 0.01, w: 0.25, h: 0.07 })).toBe('area at 12% from left, 1% from top (25% × 7% of the page)');
    expect(evidenceText([{ field: 'employeeId', qr_value: 'NW-5999', document_value: 'NW-5120', result: 'DIFFERENT' }])).toBe(
      'field: employeeId, qr value: NW-5999, document value: NW-5120, result: DIFFERENT',
    );
    expect(evidenceText(['a', 'b'])).toBe('a; b');
    expect(evidenceText(null)).toBe('-');
  });
});
