import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ME_ANALYST, ME_AUDITOR, axeViolations, renderWithProviders, signedInAs } from '../../test/utils';
import type { ComparisonRun, MatrixSection, PreliminaryReview } from './api';
import { EvidenceMatrix } from './EvidenceMatrix';
import { PreliminaryReviewCard } from './PreliminaryReviewCard';
import { PreliminaryReviewPage } from './PreliminaryReviewPage';

afterEach(() => vi.unstubAllGlobals());

const cell = (column: string, value: string | null, match: string, extra: Record<string, unknown> = {}) => ({
  column, value, match, normalized: null, mappings: [], document_id: column === 'candidate' ? null : column,
  field_id: column === 'candidate' ? null : `f-${column}`, review_status: column === 'candidate' ? null : 'APPROVED', ...extra,
});

const SECTION: MatrixSection = {
  key: 'employment:e1',
  title: 'Employment 1: ABC Technologies Pvt Ltd',
  subject_type: 'EMPLOYMENT',
  subject_id: 'e1',
  columns: [
    { key: 'candidate', label: 'Candidate declared', source: 'CANDIDATE_DECLARED', document_id: null, document_type: null },
    { key: 'd1', label: 'Experience letter', source: 'DOCUMENT', document_id: 'd1', document_type: 'EXPERIENCE_LETTER' },
    { key: 'd2', label: 'Candidate-provided UAN/EPFO evidence', source: 'DOCUMENT', document_id: 'd2', document_type: 'UAN_EPFO_EVIDENCE' },
  ],
  rows: [
    { key: 'employer', label: 'Employer', result: 'NO_MISMATCH_DETECTED', codes: [], cells: [
      cell('candidate', 'ABC Technologies Pvt Ltd', 'BASELINE'),
      cell('d1', 'ABC Technologies Private Limited', 'NORMALIZED', { mappings: ['COMPANY_SUFFIX'] }),
      cell('d2', 'ABC Technologies Pvt Ltd', 'EXACT'),
    ] },
    { key: 'designation', label: 'Designation', result: 'REVIEW_REQUIRED', codes: ['DESIGNATION_MISMATCH'], cells: [
      cell('candidate', 'Senior QA Engineer', 'BASELINE'),
      cell('d1', 'QA Engineer', 'MISMATCH', { review_status: 'EDITED' }),
      cell('d2', null, 'NOT_APPLICABLE'),
    ] },
    { key: 'endDate', label: 'End date', result: 'INCOMPLETE', codes: ['MISSING_FIELD'], cells: [
      cell('candidate', '2024-12-20', 'BASELINE'),
      cell('d1', null, 'MISSING'),
      cell('d2', '2024-12', 'NORMALIZED', { mappings: ['DATE_MONTH_PRECISION'] }),
    ] },
  ],
} as MatrixSection;

const RUN: ComparisonRun = {
  id: 'run1', run_no: 1, ruleset_version: 'prelim-rules-v1', trigger: 'EXTRACTION_REVIEW_COMPLETED',
  outcome: 'REVIEW_REQUIRED', summary: { findings: 1, incomplete: 0, review_required: 1, by_code: { DESIGNATION_MISMATCH: 1 } },
  input_digest: 'a'.repeat(64), triggered_by_name: 'Synthetic Analyst', created_at: '2026-11-19T10:00:00Z',
  sections: [SECTION],
  discrepancies: [{
    id: 'x1', code: 'DESIGNATION_MISMATCH', impact: 'REVIEW_REQUIRED', subject_type: 'EMPLOYMENT', subject_id: 'e1',
    field_name: 'designation', rule_id: 'EMP.DESIGNATION.v1', title: 'Designation differs',
    explanation: 'Candidate declared “Senior QA Engineer”; Experience letter shows “QA Engineer”.',
    evidence: [
      { source: 'CANDIDATE_DECLARED', label: 'Candidate declared', value: 'Senior QA Engineer', field_name: 'designation',
        entity_type: 'EMPLOYMENT', entity_id: 'e1', document_id: null, document_type: null, field_id: null, page: null,
        evidence_text: null, review_status: null },
      { source: 'DOCUMENT', label: 'Experience letter', value: 'QA Engineer', field_name: 'designation',
        entity_type: null, entity_id: null, document_id: 'd1', document_type: 'EXPERIENCE_LETTER', field_id: 'f1', page: 1,
        evidence_text: 'Designation: QA Engineer', review_status: 'APPROVED' },
    ],
  }],
};

const view = (over: Partial<PreliminaryReview> = {}): PreliminaryReview => ({
  case_status: 'PRELIMINARY_REVIEW', preliminary_outcome: 'REVIEW_REQUIRED', can_complete_extraction_review: false,
  can_rerun: true, pending_values: 0, run: RUN, review: null, ...over,
});

function renderPage(me = ME_ANALYST, data: PreliminaryReview = view(), routes = {}) {
  const spy = signedInAs(me, { '/cases/c1/preliminary-review': { status: 200, body: data }, ...routes });
  const { container } = renderWithProviders(
    <main>
      <Routes>
        <Route path="/cases/:caseId/preliminary-review" element={<PreliminaryReviewPage />} />
      </Routes>
    </main>,
    { route: '/cases/c1/preliminary-review' },
  );
  return Object.assign(spy, { container });
}

describe('EvidenceMatrix', () => {
  it('shows declared and document values with a text result per field', async () => {
    const { container } = renderWithProviders(<EvidenceMatrix caseId="c1" section={SECTION} />);
    const table = screen.getByRole('table');
    expect(within(table).getAllByRole('columnheader').map((h) => h.textContent)).toEqual([
      'Field', 'Candidate declared', 'Experience letter', 'Candidate-provided UAN/EPFO evidence', 'Result',
    ]);
    const designation = screen.getByRole('row', { name: /Designation/ });
    expect(within(designation).getByText('Differs')).toBeInTheDocument();
    expect(within(designation).getByText('Review required')).toBeInTheDocument();
    expect(within(designation).getByText('Value corrected by analyst')).toBeInTheDocument();
    expect(within(designation).getByText('Not part of this document')).toBeInTheDocument();

    const employer = screen.getByRole('row', { name: /Employer/ });
    expect(within(employer).getByText('Possible match')).toBeInTheDocument();
    expect(within(employer).getByText('After normalising: company suffix')).toBeInTheDocument();
    expect(within(employer).getByText('No mismatch detected')).toBeInTheDocument();

    const end = screen.getByRole('row', { name: /End date/ });
    expect(within(end).getByText('Not available')).toBeInTheDocument();
    expect(within(end).getByText('Incomplete')).toBeInTheDocument();
    expect(within(end).getByText('After normalising: month only')).toBeInTheDocument();

    expect(screen.getByRole('link', { name: 'Experience letter' })).toHaveAttribute('href', '/cases/c1/documents/d1/review');
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe('PreliminaryReviewPage', () => {
  it('shows outcome, matrix and discrepancies with their evidence', async () => {
    const { container } = renderPage();
    expect(await screen.findByRole('heading', { name: 'Preliminary comparison', level: 1 })).toBeInTheDocument();
    expect(screen.getAllByText('Review required').length).toBeGreaterThan(0);
    expect(screen.getByText(/Rules prelim-rules-v1/)).toBeInTheDocument();
    const list = screen.getByRole('list', { name: 'Evidence for Designation differs' });
    expect(within(list).getByText('QA Engineer')).toBeInTheDocument();
    expect(within(list).getByText(/Source text: “Designation: QA Engineer” \(page 1\)/)).toBeInTheDocument();
    expect(within(list).getByRole('link', { name: 'Open experience letter' })).toHaveAttribute('href', '/cases/c1/documents/d1/review');
    expect(document.body.textContent).not.toMatch(/verified|fraud|fake|genuine|passed|failed/i);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('re-runs the comparison', async () => {
    const spy = renderPage(ME_ANALYST, view(), {
      'POST /cases/c1/preliminary-review/run': { status: 200, body: view({ run: { ...RUN, run_no: 2, trigger: 'RERUN' } }) },
    });
    await userEvent.click(await screen.findByRole('button', { name: 'Run comparison again' }));
    expect(await screen.findByText(/Run 2 ·/)).toBeInTheDocument();
    expect(spy.mock.calls.some(([u, i]) => String(u).endsWith('/preliminary-review/run') && i?.method === 'POST')).toBe(true);
  });

  it('read-only users cannot re-run', async () => {
    renderPage(ME_AUDITOR, view({ can_rerun: false }));
    await screen.findByRole('heading', { name: 'Evidence matrix' });
    expect(screen.queryByRole('button', { name: 'Run comparison again' })).not.toBeInTheDocument();
  });

  it('shows the no-discrepancy state without claiming verification', async () => {
    renderPage(ME_ANALYST, view({ preliminary_outcome: 'NO_MISMATCH_DETECTED', run: { ...RUN, outcome: 'NO_MISMATCH_DETECTED', discrepancies: [] } }));
    expect(await screen.findByText('No discrepancies found by the rules')).toBeInTheDocument();
    expect(screen.getByText(/Authoritative verification with the issuing organisations is still required/)).toBeInTheDocument();
  });

  it('before a run, offers to complete extraction review', async () => {
    renderPage(ME_ANALYST, view({ case_status: 'EXTRACTION_REVIEW', run: null, preliminary_outcome: null, can_rerun: false, can_complete_extraction_review: true, pending_values: 3 }));
    expect(await screen.findByText('3 extracted value(s) still need a review decision.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Complete extraction review' })).toBeDisabled();
  });
});

describe('PreliminaryReviewCard', () => {
  it('completes extraction review after confirmation', async () => {
    const before = view({ case_status: 'EXTRACTION_REVIEW', run: null, preliminary_outcome: null, can_rerun: false, can_complete_extraction_review: true });
    const spy = signedInAs(ME_ANALYST, {
      '/cases/c1/preliminary-review': { status: 200, body: before },
      'POST /cases/c1/extraction-review/complete': { status: 200, body: view() },
    });
    renderWithProviders(<PreliminaryReviewCard caseId="c1" caseStatus="EXTRACTION_REVIEW" />);
    await userEvent.click(await screen.findByRole('button', { name: 'Complete extraction review' }));
    const dialog = screen.getByRole('dialog', { name: 'Complete extraction review?' });
    expect(within(dialog).getByText(/fixed rules \(no AI\)/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Complete and compare' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(await screen.findByText('1 item(s) for human review.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open evidence matrix' })).toHaveAttribute('href', '/cases/c1/preliminary-review');
    expect(spy.mock.calls.some(([u, i]) => String(u).endsWith('/extraction-review/complete') && i?.method === 'POST')).toBe(true);
  });

  it('shows the server message when completion is refused', async () => {
    signedInAs(ME_ANALYST, {
      '/cases/c1/preliminary-review': { status: 200, body: view({ case_status: 'EXTRACTION_REVIEW', run: null, can_complete_extraction_review: true, can_rerun: false }) },
      'POST /cases/c1/extraction-review/complete': { status: 409, body: { status: 409, title: 'Consent required', detail: "The candidate's consent is not active, so their information cannot be compared." } },
    });
    renderWithProviders(<PreliminaryReviewCard caseId="c1" caseStatus="EXTRACTION_REVIEW" />);
    await userEvent.click(await screen.findByRole('button', { name: 'Complete extraction review' }));
    await userEvent.click(screen.getByRole('button', { name: 'Complete and compare' }));
    expect(await screen.findByText(/consent is not active/)).toBeInTheDocument();
  });

  it('is hidden before extraction review when no run exists', async () => {
    signedInAs(ME_ANALYST, { '/cases/c1/preliminary-review': { status: 200, body: view({ case_status: 'AI_PROCESSING', run: null }) } });
    const { container } = renderWithProviders(<PreliminaryReviewCard caseId="c1" caseStatus="AI_PROCESSING" />);
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
});
