import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ME_ANALYST, axeViolations, renderWithProviders, signedInAs } from '../../test/utils';
import type { Discrepancy, DiscrepancyReview, ReviewWorkspace } from '../discrepancies/api';
import { AgentFindings } from './AgentFindings';
import type { AgentAnalysis, AgentFinding, AgentRun } from './api';

afterEach(() => vi.unstubAllGlobals());

const FINDING: AgentFinding = {
  id: 'f1', check: 'GRADUATION_YEAR', label: 'DISCREPANCY', field_name: 'graduationYear', subject_type: 'EDUCATION', subject_id: 'e1',
  explanation: 'Candidate declared “2021”; Degree certificate shows “2020”.', recommendation: 'MANUAL_REVIEW_REQUIRED', confidence: 0.9,
  discrepancy_id: 'd1',
  evidence: [
    { source: 'CANDIDATE_DECLARED', label: 'Candidate declared', value: '2021', reference: {} },
    { source: 'DOCUMENT', label: 'Degree certificate', value: '2020',
      reference: { document_id: 'doc1', page: 1, evidence_text: 'Year of Passing: 2020', review_status: 'APPROVED', confidence: 0.9 } },
  ],
};
const INFO: AgentFinding = {
  ...FINDING, id: 'f2', check: 'SUPPORTING_DOCUMENT', label: 'MISSING_EVIDENCE', explanation: 'No document was provided.', recommendation: null,
  confidence: null, discrepancy_id: null, evidence: [{ source: 'CANDIDATE_DECLARED', label: 'Candidate declared', value: 'M.Tech', reference: {} }],
};
const DISC = {
  id: 'd1', code: 'GRADUATION_YEAR_MISMATCH', impact: 'REVIEW_REQUIRED', subject_type: 'EDUCATION', subject_id: 'e1', field_name: 'graduationYear',
  rule_id: 'EDU.YEAR.v1', title: 'Graduation year differs', explanation: FINDING.explanation, evidence: [],
} as Discrepancy;

const review = (over: Partial<DiscrepancyReview> = {}): DiscrepancyReview => ({
  discrepancy_id: 'd1', state: 'OPEN', resolution: null, history: [], explanation: null, clarification_request_ids: [], notes: [],
  escalated: false, can_decide: true, ...over,
});
const workspace = (r = review(), can_act = true): ReviewWorkspace => ({
  can_act, discrepancies: [r], section_explanations: {}, clarifications: [], open_count: 1, follow_up_count: 0, escalated_count: 0,
  reviewed_outcome: 'REVIEW_REQUIRED', latest_report: null,
});
const run = (over: Partial<AgentRun> = {}): AgentRun => ({
  id: 'r1', analysis_no: 1, status: 'COMPLETED', summary: '1 discrepancy.', output: {}, error: null, agent_version: 'discrepancy-agent-v1',
  model: null, started_at: '2026-12-02T10:00:00Z', completed_at: '2026-12-02T10:00:00Z', outdated: false, findings: [FINDING, INFO], ...over,
});
const analysis = (r: AgentRun | null): AgentAnalysis => ({
  notice: 'AI-Assisted Preliminary Review. Not an official government or third-party BGV verification.',
  can_run: true,
  agents: [{ agent: 'DISCREPANCY', name: 'Discrepancy Agent', available: true, decision: 'RUN', reason: '', can_retry: false, run: r }],
});

function show(r: AgentRun | null, ws = workspace(), routes = {}) {
  const spy = signedInAs(ME_ANALYST, { '/cases/c1/agents': { status: 200, body: analysis(r) }, ...routes });
  const view = renderWithProviders(<main><AgentFindings caseId="c1" workspace={ws} discrepancies={[DISC]} /></main>);
  return { spy, ...view };
}

describe('AI agent findings for the analyst', { timeout: 30000 }, () => {
  it('shows finding, evidence, original document, both values, reason, confidence and all actions', async () => {
    const { container } = show(run());
    const card = await screen.findByRole('article', { name: 'Graduation year' });
    for (const term of ['Candidate value', 'Extracted value', 'Reason', 'Confidence']) expect(within(card).getByText(term)).toBeInTheDocument();
    expect(within(card).getByText('2021')).toBeInTheDocument();
    expect(within(card).getByText('2020')).toBeInTheDocument();
    expect(within(card).getByText(FINDING.explanation)).toBeInTheDocument();
    expect(within(card).getByText(/90%/)).toBeInTheDocument();
    expect(within(card).getByRole('link', { name: /Open original document/ })).toHaveAttribute('href', '/cases/c1/documents/doc1/review');
    for (const a of ['Accept finding', 'Reject finding', 'Request more information', 'Add comment', 'Escalate'])
      expect(within(card).getByRole('button', { name: `${a}: Graduation year differs` })).toBeInTheDocument();
    expect(screen.getByText(/A person makes every decision/)).toBeInTheDocument();
    expect(container).not.toHaveTextContent(/fraud|genuine|fake|officially verified/i);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('records the decision through the existing review workflow', async () => {
    const { spy } = show(run(), workspace(), { 'POST /cases/c1/discrepancies/d1/resolutions': { status: 200, body: review() } });
    await userEvent.click(await screen.findByRole('button', { name: 'Accept finding: Graduation year differs' }));
    const dialog = screen.getByRole('dialog');
    await userEvent.click(within(dialog).getByRole('radio', { name: /Requires authoritative verification/ }));
    await userEvent.type(within(dialog).getByLabelText(/^Note/), 'The certificate shows another year.');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save decision' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    const call = spy.mock.calls.find(([u]) => String(u).endsWith('/discrepancies/d1/resolutions'));
    expect(JSON.parse(String(call?.[1]?.body))).toMatchObject({ resolution: 'REQUIRES_AUTHORITATIVE_VERIFICATION' });
  });

  it('an information-only finding has no actions', async () => {
    show(run());
    const card = await screen.findByRole('article', { name: 'Supporting document' });
    expect(within(card).getByText('For information only. No decision is needed.')).toBeInTheDocument();
    expect(within(card).getByText('Not applicable')).toBeInTheDocument();
    expect(within(card).queryByRole('button')).not.toBeInTheDocument();
  });

  it('shows the recorded human decision, and no actions to people who cannot act', async () => {
    const res = { id: 'x', version_no: 1, resolution: 'NO_MATERIAL_DIFFERENCE' as const, label: 'No material difference',
      finding_decision: 'CLEARED' as const, note: 'Typing mistake.', resolved_by_name: 'Synthetic Analyst', created_at: '2026-12-02T11:00:00Z' };
    show(run(), workspace(review({ state: 'RESOLVED', resolution: res, history: [res] }), false));
    const card = await screen.findByRole('article', { name: 'Graduation year' });
    expect(within(card).getByText(/Typing mistake/)).toBeInTheDocument();
    expect(within(card).queryByRole('button')).not.toBeInTheDocument();
  });

  it('explains when there is no analysis, nothing was found, or it is out of date', async () => {
    const first = show(null);
    expect(await screen.findByText('The AI agents have not run yet')).toBeInTheDocument();
    first.unmount();
    const second = show(run({ findings: [] }));
    expect(await screen.findByText('No differences or missing documents were found')).toBeInTheDocument();
    second.unmount();
    show(run({ outdated: true, findings: [{ ...FINDING, discrepancy_id: 'old' }] }));
    expect(await screen.findByText(/Run the AI analysis again/)).toBeInTheDocument();
    expect(screen.getByText('This finding is from an earlier comparison.')).toBeInTheDocument();
  });
});
