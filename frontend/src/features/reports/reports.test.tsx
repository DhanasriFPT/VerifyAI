import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { AppRoutes } from '../../app/App';
import { axeViolations, ME_ANALYST, renderWithProviders, signedInAs } from '../../test/utils';

const SUMMARY = {
  total_cases: 12,
  processing: 1,
  reports: 3,
  no_mismatch_detected: 1,
  review_required: 1,
  incomplete: 1,
  approved: 2,
  awaiting_approval: 1,
  findings_by_type: [
    { code: 'GRADUATION_YEAR_MISMATCH', title: 'Graduation year differs', count: 2 },
    { code: 'MISSING_DOCUMENT', title: 'Required document not provided', count: 1 },
  ],
};

function row(over: Record<string, unknown>) {
  return {
    report_id: 'r1',
    case_id: 'c1',
    case_reference: 'BGV-A-0101',
    candidate_name: 'Aarav Sharma',
    candidate_code: 'CAND-0101',
    case_status: 'READY_FOR_AUTHORITATIVE_VERIFICATION',
    outcome: 'NO_MISMATCH_DETECTED',
    report_status: 'APPROVED',
    version_no: 1,
    findings: 0,
    open_findings: 0,
    case_created_at: '2026-11-19T08:00:00Z',
    report_generated_at: '2026-11-19T09:00:00Z',
    approved_at: '2026-11-19T09:05:00Z',
    last_updated_at: '2026-11-19T09:05:00Z',
    is_synthetic: true,
    ...over,
  };
}

const ITEMS = [
  row({}),
  row({
    report_id: 'r2', case_id: 'c2', case_reference: 'BGV-A-0102', candidate_name: 'Pooja Bhat',
    outcome: 'REVIEW_REQUIRED', report_status: 'DRAFT', findings: 1, open_findings: 1,
    case_status: 'ANALYST_REVIEW', approved_at: null,
  }),
];

describe('Reports page', () => {
  it('shows metrics, the outcome distribution and report rows from the API', async () => {
    const fetchSpy = signedInAs(ME_ANALYST, { '/reports': { status: 200, body: { summary: SUMMARY, items: ITEMS } } });
    const { container } = renderWithProviders(<AppRoutes />, { route: '/reports' });
    expect(await screen.findByRole('heading', { name: 'Reports', level: 1 })).toBeVisible();
    const metrics = screen.getByRole('region', { name: 'Report metrics' });
    await within(metrics).findByText('12');
    expect(within(metrics).getByText('Total BGV Cases')).toBeVisible();
    expect(within(metrics).getByText('Processing')).toBeVisible();
    const dist = screen.getByRole('list', { name: 'Reports by preliminary outcome' });
    expect(within(dist).getAllByText('(33%)')).toHaveLength(3);
    expect(screen.getByRole('img', { name: /Reports by outcome\. No mismatch detected: 1 report \(33%\)/ })).toBeVisible();
    const bars = screen.getByRole('list', { name: 'Findings by type' });
    expect(within(bars).getByText('Graduation year differs')).toBeVisible();
    expect(within(bars).getByText('(67%)')).toBeVisible();

    const table = screen.getByRole('table', { name: 'Preliminary reports' });
    expect(within(table).getByText('Pooja Bhat')).toBeVisible();
    expect(within(table).getByText('Draft (v1)')).toBeVisible();
    expect(within(table).getByText('Approved (v1)')).toBeVisible();
    expect(within(table).getByText('1 without decision')).toBeVisible();
    expect(within(table).getByRole('link', { name: 'View report for Pooja Bhat, BGV-A-0102' })).toHaveAttribute(
      'href',
      '/cases/c2/report',
    );
    // Never "verified" / "passed" language.
    expect(container.textContent).not.toMatch(/\b(verified|passed)\b/i);
    expect(fetchSpy.mock.calls.some(([u]) => String(u).endsWith('/api/v1/reports'))).toBe(true);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('sends the outcome filter to the API', async () => {
    const fetchSpy = signedInAs(ME_ANALYST, { '/reports': { status: 200, body: { summary: SUMMARY, items: ITEMS } } });
    renderWithProviders(<AppRoutes />, { route: '/reports' });
    await screen.findByRole('table', { name: 'Preliminary reports' });
    await userEvent.selectOptions(screen.getByLabelText('Outcome'), 'INCOMPLETE');
    await waitFor(() =>
      expect(fetchSpy.mock.calls.some(([u]) => String(u).includes('/reports?outcome=INCOMPLETE'))).toBe(true),
    );
  });

  it('explains when there are no reports yet', async () => {
    signedInAs(ME_ANALYST, {
      '/reports': { status: 200, body: { summary: { ...SUMMARY, reports: 0, findings_by_type: [] }, items: [] } },
    });
    renderWithProviders(<AppRoutes />, { route: '/reports' });
    expect(await screen.findByText('No reports found')).toBeVisible();
    expect(screen.getByText('No findings in these reports.')).toBeVisible();
  });
});
