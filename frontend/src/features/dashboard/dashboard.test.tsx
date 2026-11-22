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

function metric(label: string) {
  const term = screen.getAllByRole('term').find((t) => t.textContent === label);
  if (!term) throw new Error(`No metric labelled ${label}`);
  return term.closest('dl') as HTMLElement;
}

describe('Dashboard metrics', () => {
  it('shows all seven metrics with values from the API', async () => {
    signedInAs(ME_HR);
    renderWithProviders(<AppRoutes />, { route: '/' });
    await screen.findByText('12');
    const expected: Array<[string, number]> = [
      ['Total Cases', SUMMARY.total_cases],
      ['Awaiting Consent', SUMMARY.awaiting_consent],
      ['Awaiting Documents', SUMMARY.awaiting_documents],
      ['AI Processing', SUMMARY.ai_processing],
      ['Review Required', SUMMARY.review_required],
      ['Ready for Human Verification', SUMMARY.ready_for_human_verification],
      ['Completed Preliminary Reviews', SUMMARY.completed_preliminary_reviews],
    ];
    for (const [label, value] of expected) {
      expect(within(metric(label)).getByText(String(value))).toBeVisible();
    }
  });

  it('shows an error state with retry when metrics fail', async () => {
    signedInAs(ME_HR, { '/dashboard/summary': { status: 500, body: { status: 500 } } });
    renderWithProviders(<AppRoutes />, { route: '/' });
    expect(await screen.findByText('Case metrics could not be loaded')).toBeVisible();
    expect(screen.getByRole('button', { name: 'Try again' })).toBeVisible();
  });

  it('HR does not see or request analyst queues', async () => {
    const spy = signedInAs(ME_HR);
    renderWithProviders(<AppRoutes />, { route: '/' });
    await screen.findByText('12');
    expect(screen.queryByRole('heading', { name: 'Analyst queues' })).not.toBeInTheDocument();
    expect(spy.mock.calls.some(([url]) => String(url).includes('/dashboard/queues'))).toBe(false);
  });
});

describe('Analyst queues', () => {
  it('lists queue items with case status and preliminary status (including Not started)', async () => {
    signedInAs(ME_ANALYST, { '/dashboard/queues': { status: 200, body: QUEUES } });
    renderWithProviders(<AppRoutes />, { route: '/' });
    expect(await screen.findByRole('heading', { name: 'Analyst queues' })).toBeVisible();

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
    renderWithProviders(<AppRoutes />, { route: '/' });
    expect(await screen.findByText('Nothing assigned to you right now')).toBeVisible();
  });

  it('dashboard has no axe violations', async () => {
    signedInAs(ME_ANALYST, { '/dashboard/queues': { status: 200, body: QUEUES } });
    const { container } = renderWithProviders(<AppRoutes />, { route: '/' });
    await screen.findByRole('table', { name: 'My queue' });
    await waitFor(async () => expect(await axeViolations(container)).toEqual([]));
  });
});
