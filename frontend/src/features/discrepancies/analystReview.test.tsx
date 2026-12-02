import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ME_ANALYST, axeViolations, renderWithProviders, signedInAs } from '../../test/utils';
import type { Discrepancy, DiscrepancyReview, ReviewWorkspace } from './api';
import { DiscrepancyList } from './DiscrepancyList';

afterEach(() => vi.unstubAllGlobals());

const DISC: Discrepancy = {
  id: 'd1', code: 'GRADUATION_YEAR_MISMATCH', impact: 'REVIEW_REQUIRED', subject_type: 'EDUCATION', subject_id: 'e1',
  field_name: 'graduationYear', rule_id: 'EDU.YEAR.v1', title: 'Graduation year differs',
  explanation: 'Candidate declared “2019”; Resume shows “2020”.',
  evidence: [
    { source: 'CANDIDATE_DECLARED', label: 'Candidate declared', value: '2019', field_name: 'graduationYear', entity_type: 'EDUCATION',
      entity_id: 'e1', document_id: null, document_type: null, field_id: null, page: null, evidence_text: null, review_status: null, confidence: null },
    { source: 'DOCUMENT', label: 'Resume', value: '2020', field_name: 'graduationYear', entity_type: null, entity_id: null,
      document_id: 'doc1', document_type: 'RESUME', field_id: 'f1', page: 1, evidence_text: 'B.Tech, 2020', review_status: 'APPROVED', confidence: 0.65 },
  ],
};

const item = (over: Partial<DiscrepancyReview> = {}): DiscrepancyReview => ({
  discrepancy_id: 'd1', state: 'OPEN', resolution: null, history: [], explanation: null, clarification_request_ids: [],
  notes: [], escalated: false, can_decide: true, ...over,
});

const workspace = (r: DiscrepancyReview = item()): ReviewWorkspace => ({
  can_act: true, discrepancies: [r], section_explanations: {}, clarifications: [], open_count: 1, follow_up_count: 0,
  escalated_count: r.escalated ? 1 : 0, reviewed_outcome: 'REVIEW_REQUIRED', latest_report: null,
});

function renderList(review: ReviewWorkspace, routes = {}) {
  const spy = signedInAs(ME_ANALYST, routes);
  const view = renderWithProviders(<main><DiscrepancyList caseId="c1" items={[DISC]} review={review} /></main>);
  return { spy, ...view };
}

const bodyOf = (spy: ReturnType<typeof signedInAs>, suffix: string) =>
  JSON.parse(String(spy.mock.calls.find(([u]) => String(u).endsWith(suffix))?.[1]?.body));

describe('BGV analyst review (Milestone 9)', { timeout: 30000 }, () => {
  it('shows the finding, evidence, extracted values, confidence and reason with all five actions', async () => {
    const { container } = renderList(workspace());
    const card = screen.getByRole('article', { name: 'Graduation year differs' });
    expect(within(card).getByText('AI-assisted finding and reason')).toBeInTheDocument();
    expect(within(card).getByText(DISC.explanation)).toBeInTheDocument();
    expect(within(card).getByText('Evidence and extracted values')).toBeInTheDocument();
    expect(within(card).getByText('Extraction confidence: Medium (65%)')).toBeInTheDocument();
    for (const name of ['Accept finding', 'Reject finding', 'Request more information', 'Add comment', 'Escalate']) {
      expect(within(card).getByRole('button', { name: `${name}: Graduation year differs` })).toBeInTheDocument();
    }
    expect(container.textContent).not.toMatch(/verified|fraud|fake|genuine|passed|failed/i);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('rejects a finding with a reason and a note', async () => {
    const { spy } = renderList(workspace(), { 'POST /cases/c1/discrepancies/d1/resolutions': { status: 200, body: item() } });
    await userEvent.click(screen.getByRole('button', { name: 'Reject finding: Graduation year differs' }));
    const dialog = screen.getByRole('dialog', { name: 'Reject finding: Graduation year differs' });
    expect(within(dialog).queryByRole('radio', { name: /Requires authoritative verification/ })).not.toBeInTheDocument();
    // Additional evidence cannot be chosen when none was received.
    expect(within(dialog).getByRole('radio', { name: /Additional evidence received/ })).toBeDisabled();
    await userEvent.click(within(dialog).getByRole('radio', { name: /AI extraction corrected/ }));
    await userEvent.type(within(dialog).getByLabelText(/^Note/), 'The resume line was read from the wrong column.');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save decision' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(bodyOf(spy, '/discrepancies/d1/resolutions')).toEqual({
      resolution: 'AI_EXTRACTION_CORRECTED', note: 'The resume line was read from the wrong column.', expected_version: 0,
    });
  });

  it('adds an internal comment and escalates', async () => {
    const { spy } = renderList(workspace(), { 'POST /cases/c1/discrepancies/d1/notes': { status: 201, body: item() } });
    await userEvent.click(screen.getByRole('button', { name: 'Add comment: Graduation year differs' }));
    let dialog = screen.getByRole('dialog', { name: 'Add comment: Graduation year differs' });
    expect(within(dialog).getByText(/never shown to the candidate/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save comment' }));
    expect(within(dialog).getByText('Write at least 10 characters.')).toBeInTheDocument();
    await userEvent.type(within(dialog).getByLabelText(/^Comment/), 'Asked HR for the transcript.');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save comment' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(bodyOf(spy, '/discrepancies/d1/notes')).toEqual({ kind: 'COMMENT', note: 'Asked HR for the transcript.' });

    await userEvent.click(screen.getByRole('button', { name: 'Escalate: Graduation year differs' }));
    dialog = screen.getByRole('dialog', { name: 'Escalate: Graduation year differs' });
    await userEvent.type(within(dialog).getByLabelText(/^Reason for escalation/), 'Two documents give different years.');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Escalate to administrator' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    const calls = spy.mock.calls.filter(([u]) => String(u).endsWith('/discrepancies/d1/notes'));
    expect(JSON.parse(String(calls.at(-1)?.[1]?.body))).toEqual({ kind: 'ESCALATION', note: 'Two documents give different years.' });
  });

  it('an escalated finding waits for an administrator and shows the notes', () => {
    renderList(workspace(item({
      state: 'ESCALATED', escalated: true, can_decide: false,
      notes: [
        { id: 'n2', kind: 'ESCALATION', label: 'Escalated', note: 'Two documents give different years.', created_by_name: 'Synthetic Analyst', created_at: '2026-12-01T10:00:00Z' },
        { id: 'n1', kind: 'COMMENT', label: 'Comment', note: 'Asked HR for the transcript.', created_by_name: 'Synthetic Analyst', created_at: '2026-12-01T09:00:00Z' },
      ],
    })));
    expect(screen.getByText('Escalated to administrator')).toBeInTheDocument();
    expect(screen.getByText('Escalated: an administrator records the decision.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Accept finding|Reject finding|^Escalate:/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Add comment: Graduation year differs' })).toBeInTheDocument();
    const notes = screen.getByRole('list', { name: 'Comments and escalations' });
    expect(within(notes).getAllByRole('listitem')).toHaveLength(2);
    expect(within(notes).getByText('Two documents give different years.')).toBeInTheDocument();
  });

  it('shows whether the analyst accepted or rejected the finding', () => {
    const res = { id: 'r1', version_no: 1, resolution: 'REQUIRES_AUTHORITATIVE_VERIFICATION' as const, label: 'Requires authoritative verification',
      finding_decision: 'STANDS' as const, note: 'Confirm with the university.', resolved_by_name: 'Synthetic Admin', created_at: '2026-12-01T11:00:00Z' };
    renderList(workspace(item({ state: 'FOLLOW_UP', resolution: res, history: [res] })));
    expect(screen.getByText(/Finding accepted/)).toBeInTheDocument();
    expect(screen.getByText('Decision: Requires authoritative verification')).toBeInTheDocument();
  });
});
