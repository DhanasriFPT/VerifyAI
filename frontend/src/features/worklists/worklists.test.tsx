import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { AppRoutes } from '../../app/App';
import { axeViolations, ME_ANALYST, ME_HR, renderWithProviders, signedInAs } from '../../test/utils';
import type { Me } from '../auth/types';
import type { DiscrepanciesOverview, DocumentsOverview } from './api';

const DOCS: DocumentsOverview = {
  summary: { total: 2, needs_attention: 1, reading_issues: 0, not_screened: 0, by_type: { 'Experience letter': 1, 'Degree certificate': 1 } },
  items: [
    {
      document_id: 'd1', case_id: 'c1', case_reference: 'BGV-2026-00190', candidate_name: 'Meera Iyer', case_status: 'ANALYST_REVIEW',
      document_type: 'EXPERIENCE_LETTER', document_label: 'Experience letter', filename: 'northwind-letter.pdf', content_type: 'application/pdf',
      size_bytes: 62000, version_no: 1, uploaded_at: '2026-11-25T10:00:00Z', uploaded_by: 'CANDIDATE', scan: 'DEVELOPMENT_SCANNER',
      reading_status: 'COMPLETED', reading_quality: 'READABLE', screening_result: 'SUSPICIOUS_INDICATORS_DETECTED', screening_indicators: 2,
      screened_at: '2026-11-25T10:01:00Z',
    },
    {
      document_id: 'd2', case_id: 'c1', case_reference: 'BGV-2026-00190', candidate_name: 'Meera Iyer', case_status: 'ANALYST_REVIEW',
      document_type: 'DEGREE_CERTIFICATE', document_label: 'Degree certificate', filename: 'degree.pdf', content_type: 'application/pdf',
      size_bytes: 3000, version_no: 2, uploaded_at: '2026-11-25T09:00:00Z', uploaded_by: 'CANDIDATE', scan: 'CLEAN',
      reading_status: 'COMPLETED', reading_quality: 'LOW_QUALITY', screening_result: null, screening_indicators: 0, screened_at: null,
    },
  ],
};

const FINDINGS: DiscrepanciesOverview = {
  summary: { total: 2, open: 1, follow_up: 0, resolved: 1, by_severity: { MEDIUM: 1, LOW: 1 }, by_title: { 'Employment end date differs': 1 } },
  items: [
    {
      id: 'x1', case_id: 'c1', case_reference: 'BGV-2026-00190', candidate_name: 'Meera Iyer', case_status: 'ANALYST_REVIEW',
      code: 'EMPLOYMENT_END_DATE_MISMATCH', title: 'Employment end date differs', field_name: 'endDate', rule_id: 'EMP.END_DATE.v1',
      severity: 'MEDIUM', impact: 'REVIEW_REQUIRED', recommended_action: 'MANUAL_REVIEW_REQUIRED',
      difference: 'The document date is 184 day(s) earlier.', state: 'OPEN', resolution: null, detected_at: '2026-11-25T10:05:00Z', decided_at: null,
    },
    {
      id: 'x2', case_id: 'c1', case_reference: 'BGV-2026-00190', candidate_name: 'Meera Iyer', case_status: 'ANALYST_REVIEW',
      code: 'MISSING_FIELD', title: 'Expected information not found in a document', field_name: 'employerName', rule_id: 'EMP.EMPLOYER.v1.MISSING_FIELD',
      severity: 'LOW', impact: 'INCOMPLETE', recommended_action: 'CHECK_EXTRACTED_VALUE', difference: null, state: 'RESOLVED',
      resolution: 'EXPLAINED', detected_at: '2026-11-25T10:05:00Z', decided_at: '2026-11-25T11:00:00Z',
    },
  ],
};

describe('Documents page', { timeout: 30000 }, () => {
  it('lists documents with reading and screening state and links to the case', async () => {
    const spy = signedInAs(ME_ANALYST as Me, { '/documents': { status: 200, body: DOCS } });
    const { container } = renderWithProviders(<AppRoutes />, { route: '/documents' });
    const table = await screen.findByRole('table', { name: 'Candidate documents' });
    const rows = within(table).getAllByRole('row').slice(1);
    expect(rows).toHaveLength(2);
    expect(within(rows[0] as HTMLElement).getByText('Suspicious indicators detected')).toBeVisible();
    expect(within(rows[0] as HTMLElement).getByText('2 indicators to review')).toBeVisible();
    expect(within(rows[0] as HTMLElement).getByText('Test scanner only')).toBeVisible();
    expect(within(rows[1] as HTMLElement).getByText('Low quality')).toBeVisible();
    expect(within(rows[1] as HTMLElement).getByText('Not screened yet')).toBeVisible();
    expect(within(rows[1] as HTMLElement).getByText(/version 2/)).toBeVisible();
    expect(within(rows[0] as HTMLElement).getByRole('link', { name: 'Open documents of BGV-2026-00190' })).toHaveAttribute('href', '/cases/c1?tab=documents');
    expect(container.textContent).not.toMatch(/\b(authentic document|genuine|fake|fraud\w*|verified|passed)\b/i);
    expect(await axeViolations(container)).toEqual([]);

    await userEvent.click(screen.getByRole('button', { name: /Needs attention/ }));
    await waitFor(() => expect(spy.mock.calls.some(([u]) => String(u).includes('/documents?view=attention'))).toBe(true));
    await userEvent.type(screen.getByLabelText('Search documents'), 'Meera{Enter}');
    await waitFor(() => expect(spy.mock.calls.some(([u]) => String(u).includes('q=Meera'))).toBe(true));
  });

  it('is not available to HR', async () => {
    signedInAs(ME_HR as Me);
    renderWithProviders(<AppRoutes />, { route: '/documents' });
    expect(await screen.findByText('You do not have access to this page')).toBeVisible();
  });
});

describe('Discrepancies page', { timeout: 30000 }, () => {
  it('shows open findings first with severity, difference and next step', async () => {
    const spy = signedInAs(ME_ANALYST as Me, { '/discrepancies': { status: 200, body: FINDINGS } });
    const { container } = renderWithProviders(<AppRoutes />, { route: '/discrepancies' });
    const table = await screen.findByRole('table', { name: 'Discrepancies' });
    expect(spy.mock.calls.some(([u]) => String(u).includes('/discrepancies?state=OPEN'))).toBe(true); // default: needs a decision
    const rows = within(table).getAllByRole('row').slice(1);
    expect(within(rows[0] as HTMLElement).getByText('Employment end date differs')).toBeVisible();
    expect(within(rows[0] as HTMLElement).getByText('The document date is 184 day(s) earlier.')).toBeVisible();
    expect(within(rows[0] as HTMLElement).getByText('Severity: Medium')).toBeVisible();
    expect(within(rows[0] as HTMLElement).getByText('Manual review required')).toBeVisible();
    expect(within(rows[0] as HTMLElement).getByText('Needs a decision')).toBeVisible();
    // Generic rule titles name the field.
    expect(within(rows[1] as HTMLElement).getByText('Expected information not found in a document: employer name')).toBeVisible();
    expect(within(rows[1] as HTMLElement).getByText('Decided')).toBeVisible();
    expect(within(rows[0] as HTMLElement).getByRole('link', { name: 'Open findings of BGV-2026-00190' })).toHaveAttribute('href', '/cases/c1?tab=discrepancies');
    expect(screen.getByRole('list', { name: 'Most common open findings' })).toHaveTextContent('Employment end date differs (1)');
    expect(await axeViolations(container)).toEqual([]);

    await userEvent.selectOptions(screen.getByLabelText('Severity'), 'MEDIUM');
    await waitFor(() => expect(spy.mock.calls.some(([u]) => String(u).includes('severity=MEDIUM'))).toBe(true));
  });
});
