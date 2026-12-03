import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ME_ANALYST, ME_HR, axeViolations, renderWithProviders, signedInAs } from '../../test/utils';
import { AiAnalysisCard } from './AiAnalysisCard';
import type { AgentAnalysis, AgentInfo, AgentRun, AgentStatus, AgentType } from './api';

afterEach(() => vi.unstubAllGlobals());

const NAMES: Record<AgentType, string> = {
  DOCUMENT: 'Document Agent', IDENTITY: 'Identity Agent', EDUCATION: 'Education Agent', EMPLOYMENT: 'Employment Agent',
  DISCREPANCY: 'Discrepancy Agent', REVIEW_PRIORITY: 'Review Priority Agent', REPORT: 'Report Agent',
};
const OUTPUT: Partial<Record<AgentType, Record<string, unknown>>> = {
  DOCUMENT: { documents: [{ submitted_as: 'DEGREE_CERTIFICATE', readable: false, warnings: [{ message: 'No usable text.' }] }] },
  EDUCATION: { checks: [{ check: 'GRADUATION_YEAR', status: 'DISCREPANCY' }] },
  DISCREPANCY: { counts: { DISCREPANCY: 2, MINOR_VARIATION: 0, MISSING_EVIDENCE: 1, INSUFFICIENT_INFORMATION: 0 } },
  REVIEW_PRIORITY: { review_priority: 'MEDIUM_REVIEW_PRIORITY', reasons: ['1 important difference was found.'], note: 'It does not rate the candidate.' },
};
const run = (a: AgentType, status: AgentStatus = 'COMPLETED', outdated = false): AgentRun => ({
  id: a, analysis_no: 1, status, summary: `${NAMES[a]} summary.`, output: status === 'COMPLETED' ? (OUTPUT[a] ?? {}) : {},
  error: status === 'ERROR' ? 'ValueError' : null, agent_version: 'v1', model: null, started_at: '2026-12-02T10:00:00Z',
  completed_at: '2026-12-02T10:00:00Z', outdated, findings: [],
});
const agent = (a: AgentType, over: Partial<AgentInfo> = {}): AgentInfo => ({
  agent: a, name: NAMES[a], available: true, decision: 'RUN', reason: '', can_retry: false, run: run(a), ...over,
});
const analysis = (over: Partial<Record<AgentType, Partial<AgentInfo>>> = {}, can_run = true): AgentAnalysis => ({
  notice: 'AI-Assisted Preliminary Review. Not an official government or third-party BGV verification.',
  can_run,
  agents: (Object.keys(NAMES) as AgentType[]).map((a) => agent(a, over[a])),
});

function show(body: AgentAnalysis, routes = {}, me: typeof ME_ANALYST = ME_ANALYST) {
  const go = vi.fn();
  const spy = signedInAs(me, { '/cases/c1/agents': { status: 200, body }, ...routes });
  const view = renderWithProviders(<main><AiAnalysisCard caseId="c1" go={go} /></main>);
  return { go, spy, ...view };
}
const row = async (name: string) => {
  const list = await screen.findByRole('list', { name: 'AI agents' });
  return within(list).getByText(name).closest('li') as HTMLElement;
};

describe('AI Analysis section', { timeout: 30000 }, () => {
  it('shows every agent, the overall result, the priority and both buttons', async () => {
    const { container, go } = show(analysis());
    for (const name of Object.values(NAMES)) expect(within(await row(name)).getByText('Completed')).toBeInTheDocument();
    const overall = screen.getByLabelText('Overall AI analysis');
    expect(overall).toHaveTextContent(/Discrepancies/);
    expect(overall).toHaveTextContent('2');
    expect(screen.getByText('Medium')).toBeInTheDocument();
    expect(screen.getByText(/does not rate the candidate/)).toBeInTheDocument();
    expect(screen.getByText(/Not an official government/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'View Evidence Matrix' }));
    await userEvent.click(screen.getByRole('button', { name: 'Review AI Findings' }));
    expect(go.mock.calls).toEqual([['evidence'], ['human-review']]);
    expect(container).not.toHaveTextContent(/verified|risk|hire|reject|fraud/i);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('shows the details of an agent', async () => {
    show(analysis());
    expect(within(await row('Education Agent')).getByText('Values differ')).toBeInTheDocument();
    expect(await row('Document Agent')).toHaveTextContent('Degree certificate: could not be read - No usable text.');
  });

  it('runs the analysis', async () => {
    const none = Object.fromEntries(Object.keys(NAMES).map((a) => [a, { run: null }]));
    const { spy } = show(analysis(none), { 'POST /cases/c1/agents/run': { status: 200, body: analysis() } });
    expect(within(await row('Report Agent')).getByText('Not run yet')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Run AI analysis' }));
    await waitFor(async () => expect(within(await row('Report Agent')).getByText('Completed')).toBeInTheDocument());
    expect(spy.mock.calls.some(([u, i]) => String(u).endsWith('/agents/run') && i?.method === 'POST')).toBe(true);
  });

  it('shows a failed agent and retries only that one', async () => {
    const failed = analysis({ EDUCATION: { run: run('EDUCATION', 'ERROR'), can_retry: true } });
    show(failed, { 'POST /cases/c1/agents/EDUCATION/retry': { status: 200, body: analysis() } });
    expect(within(await row('Education Agent')).getByText('Could not finish')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /^Retry/ })).toHaveLength(1);
    await userEvent.click(screen.getByRole('button', { name: 'Retry: Education Agent' }));
    await waitFor(async () => expect(within(await row('Education Agent')).getByText('Completed')).toBeInTheDocument());
  });

  it('explains waiting, missing evidence, outdated results and a refused run', async () => {
    show(
      analysis({
        IDENTITY: { run: null, decision: 'WAITING_FOR_REVIEW', reason: 'Waiting for a person to check the extracted values.' },
        EDUCATION: { run: run('EDUCATION', 'INSUFFICIENT_EVIDENCE', true) },
      }),
      { 'POST /cases/c1/agents/run': { status: 409, body: { title: 'Conflict', status: 409, detail: 'The AI analysis can only run while the case is being reviewed.' } } },
    );
    expect(within(await row('Identity Agent')).getByText('Waiting')).toBeInTheDocument();
    expect(within(await row('Education Agent')).getByText('Not enough evidence')).toBeInTheDocument();
    expect(screen.getByText(/changed after the last analysis/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Run again' }));
    expect(await screen.findByText(/only run while the case is being reviewed/)).toBeInTheDocument();
  });

  it('marks early results', async () => {
    const early = { ...run('DISCREPANCY'), provisional: true, findings: [{ id: 'f1', check: 'X', label: 'DISCREPANCY' as const, field_name: null, subject_type: null, subject_id: null, explanation: 'The years differ.', recommendation: null, confidence: null, discrepancy_id: null, evidence: [] }] };
    const { container } = show(analysis({ DISCREPANCY: { run: early } }));
    expect(await screen.findByText(/values not yet checked by a person/)).toBeInTheDocument();
    expect(screen.getByText('The years differ.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Review AI Findings' })).not.toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('has no run button for people who cannot run it, and is hidden without permission', async () => {
    const first = show(analysis({}, false));
    await row('Report Agent');
    expect(screen.queryByRole('button', { name: /Run/ })).not.toBeInTheDocument();
    first.unmount();
    const { spy } = show(analysis(), {}, ME_HR);
    await waitFor(() => expect(spy).toHaveBeenCalled());
    expect(screen.queryByText('AI Analysis')).not.toBeInTheDocument();
    expect(spy.mock.calls.some(([u]) => String(u).includes('/agents'))).toBe(false);
  });
});
