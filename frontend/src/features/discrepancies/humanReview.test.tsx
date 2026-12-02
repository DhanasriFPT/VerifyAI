import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ME_ANALYST, ME_HR, axeViolations, renderWithProviders, signedInAs } from '../../test/utils';
import type { Discrepancy, Report, ReportContent, ReviewWorkspace } from './api';
import { DiscrepancyList } from './DiscrepancyList';
import { PreliminaryReportPage } from './PreliminaryReportPage';

afterEach(() => vi.unstubAllGlobals());

const DISC: Discrepancy = {
  id: 'd1', code: 'DESIGNATION_MISMATCH', impact: 'REVIEW_REQUIRED', subject_type: 'EMPLOYMENT', subject_id: 'e1',
  field_name: 'designation', rule_id: 'EMP.DESIGNATION.v1', title: 'Designation differs',
  explanation: 'Candidate declared “Senior QA Engineer”; Experience letter shows “QA Engineer”.',
  evidence: [{ source: 'CANDIDATE_DECLARED', label: 'Candidate declared', value: 'Senior QA Engineer', field_name: 'designation',
    entity_type: 'EMPLOYMENT', entity_id: 'e1', document_id: null, document_type: null, field_id: null, page: null,
    evidence_text: null, review_status: null }],
};

const AI_TEXT = 'The candidate-declared designation and employment period differ from the information extracted from the submitted experience letter and UAN/EPFO evidence. Human review is required.';

const workspace = (over: Partial<ReviewWorkspace> = {}): ReviewWorkspace => ({
  can_act: true,
  discrepancies: [{
    discrepancy_id: 'd1', state: 'OPEN', resolution: null, history: [], clarification_request_ids: [],
    explanation: { text: AI_TEXT, source: 'AI', provider: 'mock', model_id: 'mock-deterministic-v1', prompt_version: 'disc-explain-v1', fallback_reason: null, created_at: '2026-11-19T10:00:00Z' },
  }],
  section_explanations: {}, clarifications: [], open_count: 1, follow_up_count: 0, reviewed_outcome: 'REVIEW_REQUIRED', latest_report: null,
  ...over,
});

function renderList(review: ReviewWorkspace, routes = {}) {
  const spy = signedInAs(ME_ANALYST, routes);
  const view = renderWithProviders(<main><DiscrepancyList caseId="c1" items={[DISC]} review={review} /></main>);
  return { spy, ...view };
}

describe('DiscrepancyList human review', () => {
  it('shows the labelled AI explanation and records a decision with a note', async () => {
    const { spy, container } = renderList(workspace(), {
      'POST /cases/c1/discrepancies/d1/resolutions': { status: 200, body: workspace().discrepancies[0] },
    });
    expect(screen.getByText(AI_TEXT)).toBeInTheDocument();
    expect(screen.getByText('AI-generated')).toBeInTheDocument();
    expect(screen.getByText('Awaiting decision')).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);

    await userEvent.click(screen.getByRole('button', { name: 'Accept finding: Designation differs' }));
    const dialog = screen.getByRole('dialog', { name: 'Accept finding: Designation differs' });
    // Accepting offers only the reasons that keep the difference open as a follow-up.
    expect(within(dialog).getAllByRole('radio').map((r) => r.getAttribute('value'))).toEqual([
      'REQUIRES_AUTHORITATIVE_VERIFICATION', 'INSUFFICIENT_EVIDENCE',
    ]);
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save decision' }));
    expect(within(dialog).getByText('Choose a resolution.')).toBeInTheDocument();
    expect(within(dialog).getByText(/note of at least 10 characters/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('radio', { name: /Requires authoritative verification/ }));
    await userEvent.type(within(dialog).getByLabelText(/^Note/), 'Confirm the title with the employer.');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save decision' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    const call = spy.mock.calls.find(([u]) => String(u).endsWith('/discrepancies/d1/resolutions'));
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({
      resolution: 'REQUIRES_AUTHORITATIVE_VERIFICATION', note: 'Confirm the title with the employer.', expected_version: 0,
    });
  });

  it('shows the decision history and template wording', () => {
    const r = (v: number, label: string) => ({ id: `r${v}`, version_no: v, resolution: 'NO_MATERIAL_DIFFERENCE' as const, label, note: `Note ${v} text`, resolved_by_name: 'Synthetic Analyst', created_at: '2026-11-19T10:00:00Z' });
    renderList(workspace({
      discrepancies: [{
        discrepancy_id: 'd1', state: 'RESOLVED', resolution: r(2, 'Acceptable explanation'), history: [r(2, 'Acceptable explanation'), r(1, 'No material difference')],
        clarification_request_ids: ['q1'],
        explanation: { text: AI_TEXT, source: 'TEMPLATE', provider: 'verifyai', model_id: 'template-v1', prompt_version: 'disc-explain-v1', fallback_reason: 'language_policy', created_at: '2026-11-19T10:00:00Z' },
      }],
    }));
    expect(screen.getByText('Standard wording')).toBeInTheDocument();
    expect(screen.getByText('Resolved by analyst')).toBeInTheDocument();
    expect(screen.getByText('Decision: Acceptable explanation')).toBeInTheDocument();
    expect(screen.getByText('Earlier decisions (1)')).toBeInTheDocument();
    expect(screen.getByText('Clarification requested')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Request more information/ })).not.toBeInTheDocument();
  });

  it('requests clarification with a message', async () => {
    const { spy } = renderList(workspace(), { 'POST /cases/c1/clarifications': { status: 201, body: [] } });
    await userEvent.click(screen.getByRole('button', { name: 'Request more information: Designation differs' }));
    const dialog = screen.getByRole('dialog', { name: 'Request clarification from the candidate' });
    expect(within(dialog).getByRole('checkbox', { name: /Designation differs/ })).toBeChecked();
    await userEvent.type(within(dialog).getByLabelText(/Message to the candidate/), 'Please explain the designation shown.');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Send request' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    const call = spy.mock.calls.find(([u]) => String(u).endsWith('/clarifications'));
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ discrepancy_ids: ['d1'], message: 'Please explain the designation shown.' });
  });

  it('read-only reviewers see no actions', () => {
    renderList(workspace({ can_act: false }));
    expect(screen.queryByRole('button', { name: /Accept finding|Reject finding|Add comment|Escalate/ })).not.toBeInTheDocument();
  });
});

const DISCLAIMER =
  'This report is based on candidate-provided information and submitted supporting evidence. It is an AI-assisted preliminary review and is not authoritative background verification.';

const CONTENT: ReportContent = {
  title: 'Preliminary background verification report', disclaimer: DISCLAIMER, outcome: 'REVIEW_REQUIRED',
  candidate: { name: 'Synthetic Candidate', candidate_code: 'CAND-00001', position: 'QA Engineer', department: null },
  case: { reference: 'BGV-2026-00001', assigned_analyst: 'Synthetic Analyst', assigned_hr: 'Synthetic HR', created_at: '2026-11-01T00:00:00Z', submitted_at: '2026-11-02T00:00:00Z', comparison_run: 1, ruleset_version: 'prelim-rules-v1', comparison_outcome: 'REVIEW_REQUIRED' },
  consent: { state: 'GIVEN', notice_version: '2026-11', purpose: 'bgv', given_at: '2026-11-01T00:00:00Z', withdrawn_at: null },
  documents_received: [{ ref: 'D1', document_type: 'EXPERIENCE_LETTER', label: 'Experience letter', filename: 'letter.pdf', version_no: 1, uploaded_at: '2026-11-02T00:00:00Z', quality: 'READABLE', received_as: 'SUBMISSION' }],
  identity_review: [], employment_review: [{ title: 'Employment 1: ABC Ltd', rows: [{ field: 'Designation', result: 'REVIEW_REQUIRED', values: [{ source: 'Candidate declared', value: 'Senior QA Engineer', match: 'BASELINE' }] }], discrepancy_ids: ['d1'], ai_summary: { text: AI_TEXT, generated_by: 'AI', model: 'mock:mock', prompt_version: 'disc-explain-v1' } }],
  education_review: [], uan_review: { documents: [], rows: [], discrepancy_ids: [], note: 'Candidate-provided UAN/EPFO evidence was reviewed; it was not checked with EPFO.' },
  open_discrepancies: [{ id: 'd1', code: 'DESIGNATION_MISMATCH', title: 'Designation differs', impact: 'REVIEW_REQUIRED', field: 'designation', rule_id: 'EMP.DESIGNATION.v1', finding: 'Candidate declared one title; the letter shows another.', ai_explanation: null, state: 'FOLLOW_UP', resolution: { type: 'REQUIRES_AUTHORITATIVE_VERIFICATION', label: 'Requires authoritative verification', note: 'Confirm with employer.', decided_by: 'Synthetic Analyst', decided_at: '2026-11-03T00:00:00Z', version_no: 1 }, evidence_refs: ['E1', 'E2'] }],
  resolved_discrepancies: [], missing_information: [], low_confidence_fields: [],
  human_verification_requirements: ['Confirm each employment directly with the employer.', 'Designation differs (Requires authoritative verification).'],
  clarifications: [], evidence_references: [{ ref: 'E1', source: 'CANDIDATE_DECLARED', label: 'Candidate declared', value: 'Senior QA Engineer', field: 'designation', document_ref: null, page: null, source_text: null, review_status: null }],
  counts: { discrepancies: 1, open: 0, follow_up: 1, resolved: 0 },
  ai_disclosure: 'Structured discrepancies come from deterministic comparison rules. All decisions in this report were made by people.',
};

const REPORT: Report = {
  id: 'rep1', version_no: 1, status: 'DRAFT', outcome: 'REVIEW_REQUIRED', content: CONTENT, content_sha256: 'a'.repeat(64),
  generated_by_name: 'Synthetic Analyst', created_at: '2026-11-03T00:00:00Z', approved_by_name: null, approved_at: null,
  approval_statement: null, is_latest: true, is_current: true, can_approve: true, case_status: 'ANALYST_REVIEW',
};

function renderReport(me: typeof ME_ANALYST, body: unknown, routes = {}) {
  const spy = signedInAs(me, { '/cases/c1/report': { status: 200, body }, ...routes });
  const view = renderWithProviders(
    <main>
      <Routes>
        <Route path="/cases/:caseId/report" element={<PreliminaryReportPage />} />
      </Routes>
    </main>,
    { route: '/cases/c1/report' },
  );
  return { spy, ...view };
}

describe('PreliminaryReportPage', () => {
  it('shows every required section, the disclaimer and the draft state', async () => {
    const { container } = renderReport(ME_ANALYST, { report: REPORT, can_generate: true, open_count: 0 });
    expect(await screen.findByRole('heading', { name: 'Preliminary background verification report', level: 1 })).toBeInTheDocument();
    for (const name of [
      'Candidate', 'Case', 'Consent', 'Documents received', 'Identity document review', 'Employment review', 'Education review',
      'UAN evidence review', 'Open discrepancies', 'Resolved discrepancies', 'Missing information', 'Low-confidence fields',
      'Human-verification requirements', 'Evidence references',
    ]) {
      expect(screen.getByRole('heading', { name, level: 2 })).toBeInTheDocument();
    }
    expect(screen.getAllByText(DISCLAIMER)).toHaveLength(2);
    expect(screen.getByText('Draft - not approved')).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/fraud|fake|genuine|passed|failed|rejected/i);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('requires explicit confirmation before approval', async () => {
    const approved = { ...REPORT, status: 'APPROVED', approved_by_name: 'Synthetic Analyst', approved_at: '2026-11-04T00:00:00Z', can_approve: false };
    const { spy } = renderReport(ME_ANALYST, { report: REPORT, can_generate: true, open_count: 0 }, {
      'POST /cases/c1/report/rep1/approve': { status: 200, body: { report: approved, can_generate: false, open_count: 0 } },
    });
    await userEvent.click(await screen.findByRole('button', { name: 'Approve report' }));
    const dialog = screen.getByRole('dialog', { name: 'Approve report version 1?' });
    const submit = within(dialog).getByRole('button', { name: 'Approve report' });
    expect(submit).toBeDisabled();
    await userEvent.click(within(dialog).getByRole('checkbox', { name: /I have reviewed this report/ }));
    await userEvent.click(submit);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    const call = spy.mock.calls.find(([u]) => String(u).endsWith('/report/rep1/approve'));
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ content_sha256: 'a'.repeat(64), confirm: true });
  });

  it('HR without an approved report sees an empty state and no actions', async () => {
    renderReport(ME_HR, { report: null, can_generate: false, open_count: 0 });
    expect(await screen.findByText('No report available')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Generate/ })).not.toBeInTheDocument();
  });

  it('an out-of-date draft explains that a new version is needed', async () => {
    renderReport(ME_ANALYST, { report: { ...REPORT, is_current: false, can_approve: false }, can_generate: true, open_count: 0 });
    expect(await screen.findByText(/Generate a new version before approving/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Generate new version' })).toBeInTheDocument();
  });
});
