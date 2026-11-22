import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { DashboardPage } from '../dashboard/DashboardPage';
import { ME_ANALYST, ME_HR, axeViolations, renderWithProviders, signedInAs } from '../../test/utils';
import type { AssistantAnswer } from './api';
import { CaseAssistantPage } from './CaseAssistantPage';

afterEach(() => vi.unstubAllGlobals());

const ANSWER: AssistantAnswer = {
  id: 'a1', question: 'Show employment date mismatches.', status: 'ANSWERED', intent: 'DATE_MISMATCH',
  message: 'Employment date differences found by the comparison rules:',
  claims: [{
    text: 'Employment start date differs (Employment 1; review required): Candidate declared “2022-01-01”; Experience letter shows “01-03-2022”.',
    evidence: [{ id: 'DISCREPANCY-2', kind: 'DISCREPANCY', label: 'Employment start date differs (Employment 1)', document_id: null, field_id: null, discrepancy_id: 'd2' }],
  }],
  generated_by: 'AI', model: 'mock:mock-deterministic-v1', prompt_version: 'case-assistant-v1', dropped_claims: 0,
  asked_by_name: 'Synthetic Analyst', created_at: '2026-11-19T10:00:00Z',
  disclaimer: 'Answers are generated from this case’s evidence only.',
};

function renderAssistant(routes: Record<string, { status: number; body?: unknown }>, route = '/cases/c1/assistant') {
  const spy = signedInAs(ME_ANALYST, {
    '/cases/c1': { status: 200, body: { id: 'c1', case_reference: 'BGV-2026-00070', candidate: { full_name: 'Bharat Demo' } } },
    ...routes,
  });
  const view = renderWithProviders(
    <main>
      <Routes>
        <Route path="/cases/:caseId/assistant" element={<CaseAssistantPage />} />
      </Routes>
    </main>,
    { route },
  );
  return { spy, ...view };
}

describe('CaseAssistantPage', () => {
  it('asks an example question and shows claims with their evidence', async () => {
    const { spy, container } = renderAssistant({
      '/cases/c1/assistant/history': { status: 200, body: [] },
      'POST /cases/c1/assistant/ask': { status: 200, body: ANSWER },
    });
    expect(await screen.findByText('No questions yet')).toBeInTheDocument();
    expect(screen.getByText(/does not make hiring recommendations/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Show employment date mismatches.' }));
    const answer = await screen.findByRole('article', { name: 'Answer: Show employment date mismatches.' });
    expect(within(answer).getByText(/Experience letter shows “01-03-2022”/)).toBeInTheDocument();
    expect(within(answer).getByRole('link', { name: /\[DISCREPANCY-2\]/ })).toHaveAttribute('href', '/cases/c1/preliminary-review');
    expect(within(answer).getByText('AI-generated, evidence-cited')).toBeInTheDocument();
    const call = spy.mock.calls.find(([u]) => String(u).endsWith('/assistant/ask'));
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ question: 'Show employment date mismatches.', discrepancy_id: null });
    expect(await axeViolations(container)).toEqual([]);
  });

  it('shows the no-evidence message and refusals', async () => {
    renderAssistant({
      '/cases/c1/assistant/history': {
        status: 200,
        body: [
          { ...ANSWER, id: 'a2', question: 'What documents are missing?', status: 'NO_EVIDENCE', claims: [], message: 'The requested evidence is not available.' },
          { ...ANSWER, id: 'a3', question: 'Should we hire this candidate?', status: 'REFUSED', claims: [], generated_by: 'NONE', message: 'VerifyAI does not make hiring recommendations or judge the candidate.' },
        ],
      },
    });
    expect(await screen.findByText('The requested evidence is not available.')).toBeInTheDocument();
    expect(screen.getByText('Not something VerifyAI answers')).toBeInTheDocument();
    expect(screen.getByText('No AI used')).toBeInTheDocument();
  });

  it('pre-selects a discrepancy passed from the review page', async () => {
    const { spy } = renderAssistant(
      { '/cases/c1/assistant/history': { status: 200, body: [] }, 'POST /cases/c1/assistant/ask': { status: 200, body: ANSWER } },
      '/cases/c1/assistant?discrepancy=d1',
    );
    expect(await screen.findByLabelText(/Your question/)).toHaveValue('What evidence supports this discrepancy?');
    await userEvent.click(screen.getByRole('button', { name: 'Ask' }));
    await waitFor(() => expect(spy.mock.calls.some(([u]) => String(u).endsWith('/assistant/ask'))).toBe(true));
    const call = spy.mock.calls.find(([u]) => String(u).endsWith('/assistant/ask'));
    expect(JSON.parse(String(call?.[1]?.body)).discrepancy_id).toBe('d1');
  });

  it('shows the permission message from the server', async () => {
    renderAssistant({
      '/cases/c1/assistant/history': { status: 403, body: { status: 403, title: 'Forbidden', detail: "Only the case's assigned analyst or an administrator can use the assistant for this case" } },
    });
    expect(await screen.findByText(/assigned analyst or an administrator/)).toBeInTheDocument();
  });
});

const OVERVIEW = {
  recent_cases: [{ case_id: 'c1', case_reference: 'BGV-2026-00070', candidate_name: 'Bharat Demo', status: 'PRELIMINARY_REVIEW', preliminary_outcome: 'REVIEW_REQUIRED', assigned_analyst_name: 'Synthetic Analyst', status_changed_at: '2026-11-19T10:00:00Z' }],
  document_quality: { counts: { READABLE: 7, LOW_QUALITY: 1, INCOMPLETE: 0, UNREADABLE: 0, NOT_ANALYSED: 0 }, issues: [{ case_id: 'c1', case_reference: 'BGV-2026-00070', document_id: 'doc1', document_label: 'Payslip', quality: 'LOW_QUALITY' }] },
  open_discrepancies: { total: 5, cases: 1, by_code: { UAN_PERIOD_MISMATCH: 2, DESIGNATION_MISMATCH: 1 } },
  processing_status: { cases_queued: 0, oldest_queued_minutes: null, analyses_last_7_days_completed: 8, analyses_last_7_days_with_errors: 0, analyses_last_7_days_failed: 0, documents_awaiting_analysis: 0 },
};

describe('Final dashboard', () => {
  it('shows every metric and the analyst panels', async () => {
    const { container } = (() => {
      signedInAs(ME_ANALYST, { '/dashboard/overview': { status: 200, body: OVERVIEW } });
      return renderWithProviders(<main><DashboardPage /></main>);
    })();
    for (const label of ['Total Cases', 'Awaiting Consent', 'Awaiting Documents', 'AI Processing', 'Extraction Review', 'Review Required', 'Clarification Pending', 'Ready for Human Verification', 'Completed Preliminary Reviews']) {
      expect(await screen.findByText(label)).toBeInTheDocument();
    }
    for (const title of ['Recent cases', 'Open discrepancies', 'Document quality issues', 'Processing status', 'Analyst queues']) {
      expect(await screen.findByRole('heading', { name: title })).toBeInTheDocument();
    }
    expect(screen.getByRole('link', { name: 'BGV-2026-00070 · Payslip' })).toHaveAttribute('href', '/cases/c1/documents/doc1/review');
    expect(within(screen.getByRole('list', { name: 'Open discrepancies by type' })).getByText('UAN/EPFO period mismatch')).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('HR sees only the panels the API returns', async () => {
    signedInAs(ME_HR, { '/dashboard/overview': { status: 200, body: { ...OVERVIEW, document_quality: null, open_discrepancies: null, processing_status: null } } });
    renderWithProviders(<main><DashboardPage /></main>);
    expect(await screen.findByRole('heading', { name: 'Recent cases' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Open discrepancies' })).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Processing status' })).not.toBeInTheDocument();
  });
});
