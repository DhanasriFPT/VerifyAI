import { screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ME_ANALYST, axeViolations, renderWithProviders, signedInAs } from '../../test/utils';
import { AgentHistory } from './AgentHistory';

afterEach(() => vi.unstubAllGlobals());

const RUN = {
  id: 'r1', analysis_no: 1, name: 'Education Agent', operation: 'RETRY', status: 'ERROR', output: 'This agent could not finish.',
  agent_version: 'education-agent-v1', model: null, error: 'ValueError', requested_by: 'Synthetic Analyst',
  completed_at: '2026-12-02T10:00:00Z', evidence: [{ document_id: 'd', field_id: 'f' }],
};
const HUMAN = {
  finding_id: 'f1', analysis_no: 1, check: 'GRADUATION_YEAR', action: 'DECISION', decision: 'CLEARED', decision_label: 'No material difference',
  override: true, reviewer: 'Synthetic Analyst', reason: 'Typing mistake.', recorded_at: '2026-12-02T11:00:00Z',
};

function show(body: unknown) {
  signedInAs(ME_ANALYST, { '/cases/c1/agents/history': { status: 200, body } });
  return renderWithProviders(<main><AgentHistory caseId="c1" /></main>);
}

describe('AI history', () => {
  it('shows each run and each human decision with reviewer and reason', async () => {
    const { container } = show({ runs: [RUN], human: [HUMAN, { ...HUMAN, action: 'COMMENT', decision: null, decision_label: null, override: false }] });
    const people = await screen.findByRole('list', { name: 'Human decisions on AI findings' });
    expect(within(people).getByText('Human override')).toBeInTheDocument();
    expect(within(people).getAllByText('Typing mistake.')).toHaveLength(2);
    const runs = screen.getByRole('list', { name: 'Agent runs' });
    expect(within(runs).getByText(/retried by Synthetic Analyst/)).toHaveTextContent('education-agent-v1 · fixed rules · 1 evidence reference(s) · error type ValueError');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says when nothing has run', async () => {
    show({ runs: [], human: [] });
    expect(await screen.findByText('The AI agents have not run yet')).toBeInTheDocument();
  });
});
