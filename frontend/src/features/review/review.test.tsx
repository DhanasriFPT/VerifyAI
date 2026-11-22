import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AppRoutes } from '../../app/App';
import { axeViolations, ME_ANALYST, ME_AUDITOR, renderWithProviders, signedInAs } from '../../test/utils';
import type { DocumentAnalysisDetail, ExtractedField } from './api';

function field(overrides: Partial<ExtractedField>): ExtractedField {
  return {
    id: 'f-x', document_id: 'doc-1', field_name: 'x', label: 'X', kind: 'TEXT', value: null,
    normalized_value: null, confidence: 0, page: null, evidence_text: null, bounding_box: null,
    model_version: 'mock:mock-deterministic-v1/doc-extract-v1', flags: [], review_status: 'PENDING',
    reviewed_value: null, reviewed_normalized_value: null, reviewed_by_name: null, reviewed_at: null,
    version: 1, history: [], ...overrides,
  };
}

const DESIGNATION = field({
  id: 'f-des', field_name: 'designation', label: 'Designation', value: 'Software Engineer',
  normalized_value: 'Software Engineer', confidence: 0.94, page: 1,
  evidence_text: 'Designation: Software Engineer', bounding_box: { x: 0.1, y: 0.2, width: 0.3, height: 0.02 },
});
const EMPLOYER = field({
  id: 'f-emp', field_name: 'employerName', label: 'Employer', value: 'Northw1nd Ana1ytics Pvt Ltd',
  confidence: 0.27, page: 1, evidence_text: 'Northw1nd Ana1ytics Pvt Ltd', flags: ['low_source_text_confidence'],
});
const EMPLOYEE_ID = field({ id: 'f-id', field_name: 'employeeId', label: 'Employee ID' });

function detail(overrides: Partial<DocumentAnalysisDetail> = {}): DocumentAnalysisDetail {
  return {
    case_status: 'EXTRACTION_REVIEW',
    can_review: true,
    document: {
      id: 'doc-1', document_type: 'EXPERIENCE_LETTER', label: 'Experience letter', version_id: 'ver-1',
      version_no: 1, original_filename: 'experience.pdf', content_type: 'application/pdf', size_bytes: 1200,
    },
    analysis: {
      id: 'an-1', status: 'COMPLETED', declared_type: 'EXPERIENCE_LETTER', quality: 'READABLE',
      quality_confidence: 0.95, quality_reasons: [], quality_summary: 'The document text is readable.',
      classified_type: 'EXPERIENCE_LETTER', classification_confidence: 0.9,
      classification_rationale: "The wording (for example 'experience certificate') is typical of an experience letter.",
      type_mismatch: false, extraction_type: 'EXPERIENCE_LETTER', ocr_engine: 'pdf-text-layer/pypdf', ocr_status: 'OK',
      ocr_language: 'en', ocr_confidence: 0.98, page_count: 1, provider: 'mock', model_id: 'mock-deterministic-v1',
      prompt_versions: { extraction: 'doc-extract-v1' }, errors: [], created_at: '2026-11-18T12:00:00Z',
    },
    pages: [{
      page_no: 1, text: '', language: 'en', confidence: 0.98, width: 612, height: 792,
      lines: [
        { text: 'Northw1nd Ana1ytics Pvt Ltd', confidence: 0.5, bbox: null },
        { text: 'Designation: Software Engineer', confidence: 0.99, bbox: null },
      ],
    }],
    fields: [DESIGNATION, EMPLOYER, EMPLOYEE_ID],
    ...overrides,
  };
}

const URL_BASE = '/cases/case-1/documents/doc-1/analysis';
const ROUTE = '/cases/case-1/documents/doc-1/review';

beforeEach(() => {
  URL.createObjectURL = vi.fn(() => 'blob:synthetic');
  URL.revokeObjectURL = vi.fn();
});

describe('Extraction review page', () => {
  it('shows the document, AI summary and fields with confidence, flags and source', async () => {
    signedInAs(ME_ANALYST, {
      [URL_BASE]: { status: 200, body: detail() },
      '/cases/case-1/documents/doc-1/versions/ver-1/content': { status: 200, body: {} },
    });
    const { container } = renderWithProviders(<AppRoutes />, { route: ROUTE });
    expect(await screen.findByRole('heading', { name: 'Review extraction: Experience letter', level: 1 })).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'AI-generated: Document reading summary' })).toBeInTheDocument();
    expect(screen.getByText('Readable')).toBeInTheDocument();
    expect(await screen.findByTitle('Experience letter: experience.pdf')).toBeInTheDocument();
    expect(screen.getByText(/Extraction confidence: High \(94%\)/)).toBeInTheDocument();
    expect(screen.getByText(/Low confidence: check this value/)).toBeInTheDocument();
    expect(screen.getByText(/source text is partly garbled/)).toBeInTheDocument();
    expect(screen.getAllByText('Not available in document').length).toBe(1);
    expect(document.body.textContent).not.toMatch(/\b(genuine|verified|fake|fraud)\b/i);

    await userEvent.click(screen.getByRole('button', { name: 'Show Designation in extracted text' }));
    const page = await screen.findByRole('region', { name: 'Page 1 text' });
    expect(within(page).getByText('Designation: Software Engineer').tagName).toBe('MARK');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('approves with the field version and cannot approve an empty value', async () => {
    const spy = signedInAs(ME_ANALYST, {
      [URL_BASE]: { status: 200, body: detail() },
      'POST /cases/case-1/fields/f-des/review': { status: 200, body: { ...DESIGNATION, review_status: 'APPROVED' } },
    });
    renderWithProviders(<AppRoutes />, { route: ROUTE });
    await userEvent.click(await screen.findByRole('button', { name: 'Approve Designation' }));
    await waitFor(() => expect(spy.mock.calls.some(([u]) => String(u).endsWith('/fields/f-des/review'))).toBe(true));
    const call = spy.mock.calls.find(([u]) => String(u).endsWith('/fields/f-des/review'));
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ action: 'APPROVE', value: null, reason: null, expected_version: 1 });
    expect(screen.getByRole('button', { name: 'Approve Employee ID' })).toBeDisabled();
  });

  it('edits with a reason and keeps the original AI value visible', async () => {
    const spy = signedInAs(ME_ANALYST, {
      [URL_BASE]: { status: 200, body: detail() },
      'POST /cases/case-1/fields/f-emp/review': { status: 200, body: EMPLOYER },
    });
    renderWithProviders(<AppRoutes />, { route: ROUTE });
    await userEvent.click(await screen.findByRole('button', { name: 'Edit Employer' }));
    const dialog = await screen.findByRole('dialog', { name: /Correct the extracted value: Employer/ });
    expect(within(dialog).getByText('Northw1nd Ana1ytics Pvt Ltd')).toBeInTheDocument();
    const input = within(dialog).getByLabelText(/Corrected value/);
    await userEvent.clear(input);
    await userEvent.type(input, 'Northwind Analytics Pvt Ltd');
    await userEvent.type(within(dialog).getByLabelText(/Reason/), 'OCR misread the letterhead');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save correction' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    const call = spy.mock.calls.find(([u]) => String(u).endsWith('/fields/f-emp/review'));
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({
      action: 'EDIT', value: 'Northwind Analytics Pvt Ltd', reason: 'OCR misread the letterhead', expected_version: 1,
    });
  });

  it('shows corrections with original value and history', async () => {
    const edited = field({
      ...EMPLOYER, review_status: 'EDITED', reviewed_value: 'Northwind Analytics Pvt Ltd', version: 2,
      history: [{
        id: 'h1', action: 'EDIT', from_status: 'PENDING', to_status: 'EDITED', original_ai_value: 'Northw1nd Ana1ytics Pvt Ltd',
        previous_value: 'Northw1nd Ana1ytics Pvt Ltd', corrected_value: 'Northwind Analytics Pvt Ltd',
        reason: 'OCR misread the letterhead', reviewer_id: 'u3', reviewer_name: 'Synthetic Analyst', created_at: '2026-11-18T12:30:00Z',
      }],
    });
    signedInAs(ME_ANALYST, { [URL_BASE]: { status: 200, body: detail({ fields: [edited] }) } });
    renderWithProviders(<AppRoutes />, { route: ROUTE });
    expect(await screen.findByText('Corrected by analyst')).toBeInTheDocument();
    expect(screen.getByText('Northwind Analytics Pvt Ltd', { selector: 'p' })).toBeInTheDocument();
    expect(screen.getByText('Original AI value: Northw1nd Ana1ytics Pvt Ltd')).toBeInTheDocument();
    const history = screen.getByRole('list', { name: 'Employer review history' });
    expect(within(history).getByText(/Synthetic Analyst/)).toBeInTheDocument();
    expect(within(history).getByText(/Reason: OCR misread the letterhead/)).toBeInTheDocument();
  });

  it('is read-only for viewers who cannot review, and flags a type mismatch', async () => {
    const base = detail();
    const analysis = base.analysis;
    if (!analysis) throw new Error('fixture has an analysis');
    signedInAs(ME_AUDITOR, {
      [URL_BASE]: {
        status: 200,
        body: { ...base, can_review: false, analysis: { ...analysis, classified_type: 'PAYSLIP', type_mismatch: true } },
      },
    });
    renderWithProviders(<AppRoutes />, { route: ROUTE });
    expect(await screen.findByText('Document type differs from what was uploaded')).toBeInTheDocument();
    expect(screen.getByText(/Only the case's assigned analyst or an administrator/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^(Approve|Edit|Reject)/ })).toBeNull();
  });
});
