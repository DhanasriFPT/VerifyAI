import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useLocation } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AppRoutes } from '../../../app/App';
import { ME_ANALYST, ME_AUDITOR, ME_HR, axeViolations, renderWithProviders, signedInAs } from '../../../test/utils';
import type { CellMatch, ComparisonRun, MatrixCell, PreliminaryReview, ReportView, ReviewWorkspace } from '../../discrepancies/api';
import type { CaseDetail } from '../api';

afterEach(() => vi.unstubAllGlobals());

const CASE: CaseDetail = {
  id: 'c1',
  case_reference: 'BGV-2026-00125',
  status: 'ANALYST_REVIEW',
  preliminary_outcome: 'REVIEW_REQUIRED',
  candidate_id: 'cand-1',
  candidate_code: 'CAND-00125',
  candidate_name: 'Synthetic Rahul Mehta',
  assigned_hr: { id: 'u2', full_name: 'Synthetic HR' },
  assigned_analyst: { id: 'u3', full_name: 'Synthetic Analyst' },
  due_date: '2026-12-02',
  created_at: '2026-11-18T10:00:00Z',
  status_changed_at: '2026-11-18T10:00:00Z',
  candidate: {
    id: 'cand-1', candidate_code: 'CAND-00125', full_name: 'Synthetic Rahul Mehta', email: 'rahul@synthetic-candidate.example.com',
    phone: null, position: 'QA Engineer', department: 'Engineering', location: 'Hyderabad', expected_joining_date: null,
  },
  required_evidence: [{ document_type: 'EXPERIENCE_LETTER', area: 'EMPLOYMENT', label: 'Experience letter' }],
  invitation: { state: 'ACCEPTED', sent_at: '2026-11-18T10:05:00Z', expires_at: '2026-11-21T10:05:00Z', sent_to: 'rahul@synthetic-candidate.example.com' },
  cancellation_reason: null,
  cancelled_at: null,
  consent: { state: 'GIVEN', notice_version: 'v1', purpose: 'Preliminary BGV', given_at: '2026-11-18T10:10:00Z', withdrawn_at: null },
  information_completed_at: '2026-11-18T10:20:00Z',
  submitted_at: '2026-11-18T10:30:00Z',
  allowed_actions: [],
  version: 4,
};

const cell = (column: string, value: string | null, match: CellMatch): MatrixCell => ({
  column, value, match, normalized: null, mappings: [], document_id: column === 'candidate' ? null : 'd1',
  field_id: column === 'candidate' ? null : 'f1', review_status: column === 'candidate' ? null : 'APPROVED',
});

const RUN: ComparisonRun = {
  id: 'run1', run_no: 1, ruleset_version: 'prelim-rules-v1', trigger: 'EXTRACTION_REVIEW_COMPLETED', outcome: 'REVIEW_REQUIRED',
  summary: { findings: 1, incomplete: 0, review_required: 1, by_code: { DESIGNATION_MISMATCH: 1 } },
  input_digest: 'a'.repeat(64), triggered_by_name: 'Synthetic Analyst', created_at: '2026-11-19T10:00:00Z',
  sections: [{
    key: 'employment:e1', title: 'Employment 1: ABC Tech', subject_type: 'EMPLOYMENT', subject_id: 'e1',
    columns: [
      { key: 'candidate', label: 'Candidate declared', source: 'CANDIDATE_DECLARED', document_id: null, document_type: null },
      { key: 'd1', label: 'Experience letter', source: 'DOCUMENT', document_id: 'd1', document_type: 'EXPERIENCE_LETTER' },
    ],
    rows: [
      { key: 'employer', label: 'Employer', result: 'NO_MISMATCH_DETECTED', codes: [], cells: [cell('candidate', 'ABC Tech', 'BASELINE'), cell('d1', 'ABC Tech', 'EXACT')] },
      { key: 'designation', label: 'Designation', result: 'REVIEW_REQUIRED', codes: ['DESIGNATION_MISMATCH'], cells: [cell('candidate', 'Senior QA Engineer', 'BASELINE'), cell('d1', 'QA Engineer', 'MISMATCH')] },
    ],
  }],
  discrepancies: [{
    id: 'x1', code: 'DESIGNATION_MISMATCH', impact: 'REVIEW_REQUIRED', subject_type: 'EMPLOYMENT', subject_id: 'e1',
    field_name: 'designation', rule_id: 'EMP.DESIGNATION.v1', title: 'Designation differs',
    explanation: 'Candidate declared Senior QA Engineer; Experience letter shows QA Engineer.',
    evidence: [
      { source: 'CANDIDATE_DECLARED', label: 'Candidate declared', value: 'Senior QA Engineer', field_name: 'designation', entity_type: 'EMPLOYMENT', entity_id: 'e1', document_id: null, document_type: null, field_id: null, page: null, evidence_text: null, review_status: null },
      { source: 'DOCUMENT', label: 'Experience letter', value: 'QA Engineer', field_name: 'designation', entity_type: null, entity_id: null, document_id: 'd1', document_type: 'EXPERIENCE_LETTER', field_id: 'f1', page: 1, evidence_text: 'Designation: QA Engineer', review_status: 'APPROVED' },
    ],
  }],
};

const WORKSPACE: ReviewWorkspace = {
  can_act: true,
  discrepancies: [{ discrepancy_id: 'x1', state: 'OPEN', resolution: null, history: [], explanation: null, clarification_request_ids: [] }],
  section_explanations: {},
  clarifications: [],
  open_count: 1,
  follow_up_count: 0,
  reviewed_outcome: 'REVIEW_REQUIRED',
  latest_report: null,
};

const REVIEW: PreliminaryReview = {
  case_status: 'ANALYST_REVIEW', preliminary_outcome: 'REVIEW_REQUIRED', can_complete_extraction_review: false,
  can_rerun: false, pending_values: 0, run: RUN, review: WORKSPACE,
};

const ROW = (result: string) => [{ field: 'Designation', result, values: [] }];
const REPORT: ReportView = {
  can_generate: false,
  open_count: 1,
  report: {
    id: 'r1', version_no: 1, status: 'DRAFT', outcome: 'REVIEW_REQUIRED', content_sha256: 'b'.repeat(64),
    generated_by_name: 'Synthetic Analyst', created_at: '2026-11-19T11:00:00Z', approved_by_name: null, approved_at: null,
    approval_statement: null, is_latest: true, is_current: true, can_approve: false, case_status: 'ANALYST_REVIEW',
    content: {
      title: 'Preliminary report', disclaimer: 'x', outcome: 'REVIEW_REQUIRED',
      candidate: { name: 'Synthetic Rahul Mehta', candidate_code: 'CAND-00125', position: 'QA Engineer', department: null },
      case: { reference: 'BGV-2026-00125', assigned_analyst: null, assigned_hr: null, created_at: '', submitted_at: null, comparison_run: 1, ruleset_version: 'prelim-rules-v1', comparison_outcome: 'REVIEW_REQUIRED' },
      consent: null, documents_received: [],
      identity_review: [{ title: 'Identity', rows: ROW('NO_MISMATCH_DETECTED') as never, discrepancy_ids: [], ai_summary: null }],
      employment_review: [{ title: 'Employment 1', rows: ROW('REVIEW_REQUIRED') as never, discrepancy_ids: ['x1'], ai_summary: null }],
      education_review: [],
      uan_review: { documents: [], rows: [], discrepancy_ids: [], note: '' },
      open_discrepancies: [{ id: 'x1', code: 'DESIGNATION_MISMATCH', title: 'Designation differs', impact: 'REVIEW_REQUIRED', field: 'designation', rule_id: 'r', finding: 'Designation differs between sources.', ai_explanation: null, state: 'OPEN', resolution: null, evidence_refs: ['E1'] }],
      resolved_discrepancies: [], missing_information: [], low_confidence_fields: [],
      human_verification_requirements: ['Confirm employment with the employer.'], clarifications: [], evidence_references: [],
      counts: { discrepancies: 1, open: 1, follow_up: 0, resolved: 0 }, ai_disclosure: 'AI was used.',
    },
  },
};

const ANALYSIS = {
  case_status: 'ANALYST_REVIEW', can_review: true,
  document: { id: 'd1', document_type: 'EXPERIENCE_LETTER', label: 'Experience letter', version_id: 'v1', version_no: 1, original_filename: 'experience-letter.pdf', content_type: 'application/pdf', size_bytes: 1000 },
  analysis: null, pages: [],
  fields: [{ id: 'f1', document_id: 'd1', field_name: 'designation', label: 'Designation', kind: 'text', value: 'QA Engineer', normalized_value: null, confidence: 0.94, page: 1, evidence_text: 'Designation: QA Engineer', bounding_box: null, model_version: 'm', flags: [], review_status: 'APPROVED', reviewed_value: null, reviewed_normalized_value: null, reviewed_by_name: null, reviewed_at: null, version: 1, history: [] }],
};

const ROUTES = {
  '/cases/c1': { status: 200, body: CASE },
  '/cases/c1/preliminary-review': { status: 200, body: REVIEW },
  '/cases/c1/report': { status: 200, body: REPORT },
  '/cases/c1/documents': { status: 200, body: [] },
  '/cases/c1/activity': { status: 200, body: [] },
  '/cases/c1/intelligence': { status: 200, body: { case_status: 'ANALYST_REVIEW', can_review: true, documents: [] } },
  '/cases/c1/documents/d1/analysis': { status: 200, body: ANALYSIS },
};

function Probe() {
  const l = useLocation();
  return <output data-testid="location">{`${l.pathname}${l.search}`}</output>;
}

function open(me: typeof ME_ANALYST, route = '/cases/c1') {
  const spy = signedInAs(me, ROUTES);
  const utils = renderWithProviders(
    <>
      <AppRoutes />
      <Probe />
    </>,
    { route },
  );
  return { spy, ...utils };
}

const tabNames = () => screen.getAllByRole('tab').map((t) => t.textContent?.replace(/\d+.*$/, '').trim());
const location = () => screen.getByTestId('location').textContent;

describe('Case workspace', () => {
  it('opens on the Overview with what requires attention and a way to act on it', async () => {
    const { container } = open(ME_ANALYST);
    expect(await screen.findByRole('heading', { name: 'Synthetic Rahul Mehta', level: 1 })).toBeVisible();
    expect(screen.getByRole('tab', { name: 'Overview' })).toHaveAttribute('aria-selected', 'true');
    const attention = await screen.findByRole('list', { name: 'Requires attention' });
    expect(within(attention).getByText('1 finding requires manual review')).toBeVisible();
    expect(within(attention).getByText('Designation differs')).toBeVisible();
    expect(screen.getByRole('list', { name: 'Case progress' })).toBeVisible();
    expect(screen.getByRole('region', { name: 'Key dates' })).toBeVisible();
    await waitFor(async () => expect(await axeViolations(container)).toEqual([]), { timeout: 5000 });
    await userEvent.click(within(attention).getByRole('button', { name: /Review findings/ }));
    await waitFor(() => expect(location()).toBe('/cases/c1?tab=discrepancies'));
  });

  it('opens the Preliminary Report tab with real counters', async () => {
    const { container } = open(ME_ANALYST, '/cases/c1?tab=report');
    expect(await screen.findByRole('heading', { name: 'Synthetic Rahul Mehta', level: 1 })).toBeVisible();
    expect(screen.getByText('BGV-2026-00125')).toBeVisible();
    expect(await screen.findByRole('heading', { name: 'AI-Assisted Preliminary BGV Report' })).toBeVisible();
    expect(screen.getByRole('tab', { name: 'Preliminary Report' })).toHaveAttribute('aria-selected', 'true');
    expect(tabNames()).toEqual([
      'Overview', 'Candidate Details', 'Documents', 'Document Analysis', 'Preliminary Report', 'Evidence Matrix', 'Findings', 'Human Review', 'Activity',
    ]);
    const disc = await screen.findByRole('tab', { name: /Findings 1 Findings needing attention/ });
    expect(disc).toBeVisible();
    const areas = screen.getByRole('region', { name: 'Summary by verification area' });
    expect(within(areas).getAllByText('Review required')).toHaveLength(1);
    expect(within(areas).getAllByText('No mismatch detected')).toHaveLength(1);
    expect(screen.getByText(/It is an AI-assisted preliminary review and is not authoritative background verification/)).toBeVisible();
    expect(screen.queryByText(/\b(PASS|FAIL|FRAUD|risk score|reject)\b/i)).toBeNull();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('keeps the tab in the URL and shows the evidence matrix with filters and a source drawer', async () => {
    open(ME_ANALYST);
    await userEvent.click(await screen.findByRole('tab', { name: 'Evidence Matrix' }));
    await waitFor(() => expect(location()).toBe('/cases/c1?tab=evidence'));
    const table = await screen.findByRole('table');
    expect(within(table).getByRole('rowheader', { name: 'Employer' })).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: /Review Required/ }));
    expect(within(screen.getByRole('table')).queryByRole('rowheader', { name: 'Employer' })).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'View source: Designation in Experience letter' }));
    const drawer = await screen.findByRole('dialog', { name: 'Source: Designation' });
    expect(await within(drawer).findByText('Designation: QA Engineer')).toBeVisible();
    expect(within(drawer).getByText(/94% \(High\)/)).toBeVisible();
    await waitFor(() => expect(location()).toBe('/cases/c1?tab=evidence')); // never navigated away
  });

  it('opens a discrepancy in a side drawer', async () => {
    open(ME_ANALYST, '/cases/c1?tab=discrepancies');
    const list = await screen.findByRole('list', { name: 'Discrepancies' });
    expect(within(list).getByText('Senior QA Engineer')).toBeVisible();
    await userEvent.click(within(list).getByRole('button', { name: 'View evidence: Designation differs' }));
    const drawer = await screen.findByRole('dialog', { name: 'Designation differs' });
    expect(within(drawer).getByRole('list', { name: 'Evidence for Designation differs' })).toBeVisible();
  });

  it('supports arrow, Home and End keys with Enter to activate', async () => {
    open(ME_ANALYST, '/cases/c1?tab=report');
    const report = await screen.findByRole('tab', { name: 'Preliminary Report' });
    report.focus();
    await userEvent.keyboard('{ArrowRight}');
    expect(screen.getByRole('tab', { name: 'Evidence Matrix' })).toHaveFocus();
    await userEvent.keyboard('{End}');
    expect(screen.getByRole('tab', { name: 'Activity' })).toHaveFocus();
    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(location()).toBe('/cases/c1?tab=activity'));
    expect(screen.getByRole('tab', { name: 'Activity' })).toHaveAttribute('aria-selected', 'true');
    await userEvent.keyboard('{Home}');
    expect(screen.getByRole('tab', { name: 'Overview' })).toHaveFocus();
    const panel = screen.getByRole('tabpanel');
    expect(panel).toHaveAttribute('aria-labelledby', screen.getByRole('tab', { name: 'Activity' }).id);
  });

  it('old clarification links open the Human Review tab with decision progress', async () => {
    open(ME_ANALYST, '/cases/c1?tab=clarifications');
    expect(await screen.findByRole('tab', { name: /Human Review/ })).toHaveAttribute('aria-selected', 'true');
    expect(await screen.findByLabelText('Human review progress')).toBeVisible();
    expect(screen.getByRole('button', { name: /Decide findings/ })).toBeVisible();
  });

  it('header offers Start human review for analysts and shows the compact progress', async () => {
    open(ME_ANALYST);
    await screen.findByRole('heading', { name: 'Synthetic Rahul Mehta', level: 1 });
    expect(screen.getByText(/Step 7 of 8: Human review/)).toBeVisible();
    expect(screen.getByText('SM')).toBeInTheDocument(); // initials of "Synthetic Rahul Mehta"
    await userEvent.click(screen.getByRole('button', { name: 'Start human review' }));
    await waitFor(() => expect(location()).toBe('/cases/c1?tab=human-review'));
  });

  it('HR sees only permitted tabs and cannot open restricted ones by URL', async () => {
    const { spy } = open(ME_HR, '/cases/c1?tab=ai-review');
    expect(await screen.findByText(/The requested section is not available for your role/)).toBeVisible();
    expect(tabNames()).toEqual(['Overview', 'Candidate Details', 'Documents', 'Preliminary Report', 'Activity']);
    expect(screen.getByRole('tab', { name: 'Overview' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.queryByRole('button', { name: 'Start human review' })).toBeNull();
    const urls = spy.mock.calls.map(([u]) => String(u));
    expect(urls.some((u) => u.includes('/intelligence') || u.includes('/preliminary-review'))).toBe(false);
  });

  it('auditors get the read-only set of tabs', async () => {
    open(ME_AUDITOR);
    await screen.findByRole('heading', { name: 'Synthetic Rahul Mehta', level: 1 });
    expect(tabNames()).toEqual(['Overview', 'Candidate Details', 'Documents', 'Preliminary Report', 'Evidence Matrix', 'Findings', 'Activity']);
  });

  it('offers a section selector for small screens', async () => {
    open(ME_ANALYST);
    const select = await screen.findByLabelText('Case section');
    fireEvent.change(select, { target: { value: 'activity' } });
    await waitFor(() => expect(location()).toBe('/cases/c1?tab=activity'));
    expect(await screen.findByRole('group', { name: 'Filter activity by actor' })).toBeVisible();
  });
});
