import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { AppRoutes } from '../../app/App';
import {
  axeViolations,
  EMPTY_QUEUES,
  ME_ANALYST,
  ME_HR,
  renderWithProviders,
  signedInAs,
  SUMMARY,
} from '../../test/utils';

const QUEUES = {
  my_queue: [
    {
      case_id: 'c1',
      case_reference: 'BGV-A-0002',
      candidate_name: 'Rahul Mehta',
      status: 'ANALYST_REVIEW',
      preliminary_outcome: 'REVIEW_REQUIRED',
      assigned_analyst_name: 'Synthetic Analyst',
      status_changed_at: new Date(Date.now() - 4 * 86_400_000).toISOString(),
    },
  ],
  unassigned: [
    {
      case_id: 'c2',
      case_reference: 'BGV-A-0008',
      candidate_name: 'Vikram Joshi',
      status: 'EXTRACTION_REVIEW',
      preliminary_outcome: null,
      assigned_analyst_name: null,
      status_changed_at: new Date().toISOString(),
    },
  ],
  awaiting_candidate: [],
};

const OVERVIEW = {
  recent_cases: [],
  document_quality: null,
  open_discrepancies: null,
  processing_status: null,
  attention_cases: [{ ...QUEUES.my_queue[0], reason: 'REVIEW_REQUIRED', due_date: '2026-12-02' }],
  reviewer_activity: [
    {
      occurred_at: new Date(Date.now() - 5 * 60_000).toISOString(),
      action: 'report.approved',
      actor_name: 'Synthetic Analyst',
      case_id: 'c1',
      case_reference: 'BGV-A-0002',
    },
  ],
};

describe('Dashboard', () => {
  it('shows the six key metrics from the API as shortcuts to the case list', async () => {
    signedInAs(ME_ANALYST);
    renderWithProviders(<AppRoutes />, { route: '/' });
    const metrics = await screen.findByRole('region', { name: 'Key metrics' });
    const expected: Array<[string, number, string]> = [
      ['Total cases', SUMMARY.total_cases, '/cases'],
      ['Processing', SUMMARY.ai_processing, '/cases?status=AI_PROCESSING'],
      ['No mismatch detected', SUMMARY.no_mismatch_detected, '/cases?view=open&outcome=NO_MISMATCH_DETECTED'],
      ['Review required', SUMMARY.review_required, '/cases?view=open&outcome=REVIEW_REQUIRED'],
      ['Incomplete', SUMMARY.incomplete, '/cases?view=open&outcome=INCOMPLETE'],
    ];
    for (const [label, value, href] of expected) {
      const link = await within(metrics).findByRole('link', { name: `${label}: ${value}. View cases` });
      expect(link).toHaveAttribute('href', href);
    }
    expect(within(metrics).getByText('Documents requiring review')).toBeVisible();
    expect(within(metrics).getByText(String(SUMMARY.documents_requiring_review))).toBeVisible();
  });

  it('lists next actions for an analyst from real counts', async () => {
    signedInAs(ME_ANALYST);
    renderWithProviders(<AppRoutes />, { route: '/' });
    const list = await screen.findByRole('list', { name: 'Next actions' });
    expect(within(list).getByRole('link', { name: 'Confirm extracted values in 1 case' })).toHaveAttribute(
      'href',
      '/cases?status=EXTRACTION_REVIEW',
    );
    expect(within(list).getByRole('link', { name: 'Decide findings in 3 open cases' })).toBeVisible();
    expect(within(list).getByRole('link', { name: /5 documents need a reviewer/ })).toHaveAttribute('href', '/reviews');
  });

  it('lists HR next actions and never requests analyst queues', async () => {
    const spy = signedInAs(ME_HR);
    renderWithProviders(<AppRoutes />, { route: '/' });
    const list = await screen.findByRole('list', { name: 'Next actions' });
    expect(within(list).getByRole('link', { name: '2 candidates have not given consent yet' })).toHaveAttribute(
      'href',
      '/cases?status=INVITED&status=CONSENT_PENDING',
    );
    expect(spy.mock.calls.some(([url]) => String(url).includes('/dashboard/queues'))).toBe(false);
  });

  it('says when nothing needs action', async () => {
    const zero = Object.fromEntries(Object.keys(SUMMARY).map((k) => [k, 0]));
    signedInAs(ME_HR, { '/dashboard/summary': { status: 200, body: zero } });
    renderWithProviders(<AppRoutes />, { route: '/' });
    expect(await screen.findByText(/all caught up/)).toBeVisible();
  });

  it('shows an error state with retry when metrics fail', async () => {
    signedInAs(ME_HR, { '/dashboard/summary': { status: 500, body: { status: 500 } } });
    renderWithProviders(<AppRoutes />, { route: '/' });
    const message = await screen.findByText('Case metrics could not be loaded');
    const card = message.closest('section') as HTMLElement;
    expect(within(card).getByRole('button', { name: 'Try again' })).toBeVisible();
  });

  it('shows cases requiring attention with the reason, and reviewer activity', async () => {
    signedInAs(ME_ANALYST, { '/dashboard/overview': { status: 200, body: OVERVIEW } });
    const { container } = renderWithProviders(<AppRoutes />, { route: '/' });
    const attention = await screen.findByRole('list', { name: 'Cases requiring attention' });
    expect(within(attention).getByRole('link', { name: 'Rahul Mehta' })).toHaveAttribute('href', '/cases/c1');
    expect(within(attention).getByText('Findings to review')).toBeVisible();
    const activity = await screen.findByRole('list', { name: 'Recent reviewer activity' });
    expect(within(activity).getByText(/approved a report/)).toBeVisible();
    expect(within(activity).getByText(/5 min ago/)).toBeVisible();
    expect(screen.getByRole('img', { name: /Cases by outcome\. No mismatch detected: 4 cases/ })).toBeVisible();
    await waitFor(async () => expect(await axeViolations(container)).toEqual([]), { timeout: 5000 });
  });
});

describe('Reviewer activity', () => {
  it('groups consecutive identical actions into one line', async () => {
    const item = (minutes: number) => ({
      occurred_at: new Date(Date.now() - minutes * 60_000).toISOString(),
      action: 'field.reviewed',
      actor_name: 'Synthetic Analyst',
      case_id: 'c1',
      case_reference: 'BGV-A-0002',
    });
    signedInAs(ME_ANALYST, {
      '/dashboard/overview': { status: 200, body: { ...OVERVIEW, reviewer_activity: [item(1), item(2), item(3)] } },
    });
    renderWithProviders(<AppRoutes />, { route: '/' });
    const activity = await screen.findByRole('list', { name: 'Recent reviewer activity' });
    expect(within(activity).getAllByRole('listitem')).toHaveLength(1);
    expect(within(activity).getByText(/reviewed 3 extracted values/)).toBeVisible();
  });
});

describe('Human Review queues', () => {
  it('lists queue items with case status and preliminary status (including Not started)', async () => {
    signedInAs(ME_ANALYST, { '/dashboard/queues': { status: 200, body: QUEUES } });
    renderWithProviders(<AppRoutes />, { route: '/reviews' });
    const mine = await screen.findByRole('table', { name: 'My queue' });
    expect(within(mine).getByText('Rahul Mehta')).toBeVisible();
    expect(within(mine).getByText('Analyst review')).toBeVisible();
    expect(within(mine).getByText('Review required')).toBeVisible();
    expect(within(mine).getByText('4 days')).toBeVisible();

    await userEvent.click(screen.getByRole('tab', { name: 'Unassigned 1' }));
    const unassigned = await screen.findByRole('table', { name: 'Unassigned cases awaiting analyst review' });
    expect(within(unassigned).getByText('Not started')).toBeVisible();
    expect(within(unassigned).getByText('Unassigned')).toBeVisible();
  });

  it('shows empty states for empty queues', async () => {
    signedInAs(ME_ANALYST, { '/dashboard/queues': { status: 200, body: EMPTY_QUEUES } });
    renderWithProviders(<AppRoutes />, { route: '/reviews' });
    expect(await screen.findByText('Nothing assigned to you right now')).toBeVisible();
  });

  it('Human Review page has no axe violations', async () => {
    signedInAs(ME_ANALYST, { '/dashboard/queues': { status: 200, body: QUEUES } });
    const { container } = renderWithProviders(<AppRoutes />, { route: '/reviews' });
    await screen.findByRole('table', { name: 'My queue' });
    await waitFor(async () => expect(await axeViolations(container)).toEqual([]));
  });
});
