import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { ME_ANALYST, axeViolations, renderWithProviders, signedInAs } from '../../test/utils';
import type { ComparisonRun, MatrixSection, PreliminaryReview } from './api';
import { EvidenceChecks } from './EvidenceChecks';
import { EvidenceMatrix } from './EvidenceMatrix';
import { PreliminaryReviewPage } from './PreliminaryReviewPage';
import { confidenceText } from './presentation';

const cell = (column: string, value: string | null, match: string, extra: Record<string, unknown> = {}) => ({
  column, value, match, normalized: null, mappings: [], document_id: column === 'candidate' ? null : column,
  field_id: column === 'candidate' ? null : `f-${column}`, review_status: column === 'candidate' ? null : 'APPROVED',
  confidence: column === 'candidate' ? null : 0.95, ...extra,
});

const SECTION = {
  key: 'education:e1',
  title: 'Education 1: B.Tech',
  subject_type: 'EDUCATION',
  subject_id: 'e1',
  columns: [
    { key: 'candidate', label: 'Candidate declared', source: 'CANDIDATE_DECLARED', document_id: null, document_type: null },
    { key: 'd1', label: 'Degree certificate', source: 'DOCUMENT', document_id: 'd1', document_type: 'DEGREE_CERTIFICATE' },
    { key: 'd2', label: 'Resume', source: 'DOCUMENT', document_id: 'd2', document_type: 'RESUME' },
  ],
  rows: [
    { key: 'degree', label: 'Degree', result: 'NO_MISMATCH_DETECTED', codes: [],
      reason: 'The values agree after normalising the format (for example abbreviations).', cells: [
        cell('candidate', 'B.Tech', 'BASELINE'),
        cell('d1', 'Bachelor of Technology', 'NORMALIZED', { mappings: ['DEGREE_ABBREVIATION'] }),
        cell('d2', 'B.Tech', 'EXACT', { confidence: 0.65 }),
      ] },
    { key: 'graduationYear', label: 'Graduation year', result: 'REVIEW_REQUIRED', codes: ['GRADUATION_YEAR_MISMATCH'],
      reason: 'Candidate declared “2021”; Degree certificate shows “2020”.', cells: [
        cell('candidate', '2021', 'BASELINE'),
        cell('d1', '2020', 'MISMATCH'),
        cell('d2', null, 'NOT_APPLICABLE'),
      ] },
    { key: 'specialization', label: 'Specialization', result: 'NOT_COMPARED', codes: [],
      reason: 'There was no document value to compare.', cells: [
        cell('candidate', 'Computer Science', 'BASELINE'),
        cell('d1', null, 'NOT_APPLICABLE'),
        cell('d2', null, 'NOT_APPLICABLE'),
      ] },
  ],
} as MatrixSection;

describe('Evidence matrix as a list of checks (spec layout)', () => {
  it('shows Check, Candidate value, Document value, Source, Confidence, Status and Reason', async () => {
    const { container } = renderWithProviders(<EvidenceChecks section={SECTION} />);
    const table = screen.getByRole('table');
    expect(within(table).getAllByRole('columnheader').map((h) => h.textContent)).toEqual([
      'Check', 'Candidate value', 'Document value', 'Source', 'Confidence', 'Status', 'Reason',
    ]);
    const rows = within(table).getAllByRole('row').slice(1);
    expect(rows).toHaveLength(4); // degree x2 documents, graduation year x1, specialization (no document)
    const [certDegree, resumeDegree, year, spec] = rows as [HTMLElement, HTMLElement, HTMLElement, HTMLElement];
    expect(within(certDegree).getByText('Match after normalising')).toBeVisible();
    expect(within(certDegree).getByText(/after normalising: degree abbreviation/i)).toBeVisible();
    expect(within(resumeDegree).getByText('Resume')).toBeVisible();
    expect(within(resumeDegree).getByText('Medium (65%)')).toBeVisible();
    expect(within(resumeDegree).getByText('Match')).toBeVisible();
    expect(within(year).getByText('High (95%)')).toBeVisible();
    expect(within(year).getByText('Discrepancy')).toBeVisible();
    expect(within(year).getByText('Candidate declared “2021”; Degree certificate shows “2020”.')).toBeVisible();
    expect(within(spec).getByText('No document')).toBeVisible();
    expect(within(spec).getByText('Not compared')).toBeVisible();
    expect(container.textContent).not.toMatch(/verified|fraud|fake|genuine|passed|failed/i);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('confidence bands, analyst corrections and older runs without confidence', () => {
    expect(confidenceText({ confidence: 0.9, review_status: 'APPROVED' })).toBe('High (90%)');
    expect(confidenceText({ confidence: 0.58, review_status: 'APPROVED' })).toBe('Low (58%)');
    expect(confidenceText({ confidence: 0.4, review_status: 'EDITED' })).toBe('Corrected by analyst');
    expect(confidenceText({ review_status: 'APPROVED' })).toBe('—');
  });

  it('the table by source shows confidence and the reason per row', () => {
    renderWithProviders(<EvidenceMatrix caseId="c1" section={SECTION} />);
    const year = screen.getByRole('row', { name: /Graduation year/ });
    expect(within(year).getByText('Confidence: High (95%)')).toBeInTheDocument();
    expect(within(year).getByText('Candidate declared “2021”; Degree certificate shows “2020”.')).toBeInTheDocument();
  });
});

describe('Preliminary review page view toggle', { timeout: 30000 }, () => {
  it('switches between the table by source and the list of checks', async () => {
    const run = {
      id: 'run1', run_no: 1, ruleset_version: 'prelim-rules-v2', trigger: 'EXTRACTION_REVIEW_COMPLETED',
      outcome: 'REVIEW_REQUIRED', summary: { findings: 1, incomplete: 0, review_required: 1, by_code: {} },
      input_digest: 'a'.repeat(64), triggered_by_name: 'Synthetic Analyst', created_at: '2026-11-30T10:00:00Z',
      sections: [SECTION], discrepancies: [],
    } as ComparisonRun;
    const data = {
      case_status: 'PRELIMINARY_REVIEW', preliminary_outcome: 'REVIEW_REQUIRED', can_complete_extraction_review: false,
      can_rerun: false, pending_values: 0, run, review: null,
    } as PreliminaryReview;
    signedInAs(ME_ANALYST, { '/cases/c1/preliminary-review': { status: 200, body: data } });
    renderWithProviders(
      <Routes>
        <Route path="/cases/:caseId/preliminary-review" element={<PreliminaryReviewPage />} />
      </Routes>,
      { route: '/cases/c1/preliminary-review' },
    );
    const toggle = await screen.findByRole('group', { name: 'Evidence view' });
    expect(within(toggle).getByRole('button', { name: 'Table by source' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('region', { name: 'Education 1: B.Tech comparison' })).toBeInTheDocument();
    await userEvent.click(within(toggle).getByRole('button', { name: 'List of checks' }));
    expect(screen.getByRole('region', { name: 'Education 1: B.Tech checks' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Education 1: B.Tech comparison' })).not.toBeInTheDocument();
  });
});
