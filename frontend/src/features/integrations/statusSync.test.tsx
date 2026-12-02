import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { axeViolations, ME_ADMIN, ME_HR, renderWithProviders, signedInAs } from '../../test/utils';
import { ZohoStatusPanel } from '../cases/workspace/ZohoStatusPanel';
import type { CaseStatusSync, StatusMapping, StatusRun, ZohoConnection } from './api';
import { StatusSyncCard } from './StatusSyncCard';

afterEach(() => vi.unstubAllGlobals());

const TARGETS = [
  { key: 'bgv_case_id', label: 'BGV case ID', required: true, help: '' },
  { key: 'bgv_status', label: 'BGV status', required: true, help: '' },
  { key: 'review_status', label: 'Review status', required: true, help: '' },
  { key: 'completed_date', label: 'Completed date', required: true, help: '' },
  { key: 'result_type', label: 'Result type', required: false, help: '' },
];

const UNMAPPED: StatusMapping = {
  version_no: null, form_name: 'employee', fields: {}, date_format: 'dd-MMM-yyyy',
  date_formats: ['dd-MMM-yyyy', 'yyyy-MM-dd'], targets: TARGETS, result_type: 'AI-Assisted Preliminary BGV Result',
  updated_by_name: null, updated_at: null,
};

const FIELDS = { bgv_case_id: 'BGV_Case_ID', bgv_status: 'BGV_Status', review_status: 'BGV_Review_Status', completed_date: 'BGV_Completed_Date' };
const MAPPED: StatusMapping = { ...UNMAPPED, version_no: 1, fields: FIELDS, updated_by_name: 'Synthetic Admin', updated_at: '2026-12-01T10:00:00Z' };

const CONN: ZohoConnection = {
  provider: 'ZOHO_PEOPLE', configured: true, missing_settings: [], environment_token_available: false, status: 'CONNECTED',
  credential_source: 'OAUTH', accounts_server: 'https://accounts.zoho.in', api_base_url: 'https://people.zoho.in',
  redirect_uri: null, scopes: 'ZOHOPEOPLE.forms.READ,ZOHOPEOPLE.forms.UPDATE', requested_scopes: 'ZOHOPEOPLE.forms.READ,ZOHOPEOPLE.forms.UPDATE',
  connected_by_name: 'Synthetic Admin', connected_at: '2026-12-01T09:00:00Z', last_tested_at: null, last_test_ok: null, last_error: null,
  last_sync_at: null,
};

const VALUES = [
  { key: 'bgv_case_id', label: 'BGV case ID', zoho_field: 'BGV_Case_ID', value: 'BGV-2026-00001' },
  { key: 'bgv_status', label: 'BGV status', zoho_field: 'BGV_Status', value: 'CLEAR_PRELIMINARY' },
  { key: 'review_status', label: 'Review status', zoho_field: 'BGV_Review_Status', value: 'COMPLETED' },
  { key: 'completed_date', label: 'Completed date', zoho_field: 'BGV_Completed_Date', value: '01-Dec-2026' },
];

const READY: CaseStatusSync = {
  case_id: 'c1', case_reference: 'BGV-2026-00001', external_employee_id: 'ZP-1001', state: 'READY',
  message: 'The status in Zoho People is not up to date.', can_sync: true, mapping_version: 1, values: VALUES, last_push: null,
};

const bodyOf = (spy: ReturnType<typeof signedInAs>, suffix: string) =>
  JSON.parse(String(spy.mock.calls.filter(([u]) => String(u).endsWith(suffix)).at(-1)?.[1]?.body));

describe('Zoho status sync (Milestone 10)', { timeout: 30000 }, () => {
  it('shows HR exactly what is sent and sends it', async () => {
    const sent: CaseStatusSync = {
      ...READY, state: 'UP_TO_DATE', message: 'Zoho People already has this status.',
      last_push: { result: 'SENT', at: '2026-12-01T11:00:00Z', by_name: 'Synthetic HR', values: {}, error: null },
    };
    const spy = signedInAs(ME_HR, {
      'GET /integrations/zoho/cases/c1/status': { status: 200, body: READY },
      'POST /integrations/zoho/cases/c1/status/sync': { status: 200, body: sent },
    });
    const { container } = renderWithProviders(<main><ZohoStatusPanel caseId="c1" /></main>);
    const table = await screen.findByRole('table', { name: 'Values sent to Zoho People' });
    expect(within(table).getAllByRole('row')).toHaveLength(5);
    expect(within(table).getByText('CLEAR_PRELIMINARY')).toBeInTheDocument();
    expect(screen.getByText(/never an official verification/)).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/verified|fraud|fake|genuine|passed/i);
    expect(await axeViolations(container)).toEqual([]);

    await userEvent.click(screen.getByRole('button', { name: 'Send status to Zoho' }));
    await waitFor(() => expect(screen.getByText('Up to date in Zoho')).toBeInTheDocument());
    expect(bodyOf(spy, '/status/sync')).toEqual({ force: false });
    expect(screen.getByText(/Last attempt: sent .* by Synthetic HR/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Send again' }));
    await waitFor(() => expect(bodyOf(spy, '/status/sync')).toEqual({ force: true }));
  });

  it('explains why a case cannot be sent', async () => {
    signedInAs(ME_HR, {
      'GET /integrations/zoho/cases/c1/status': {
        status: 200,
        body: { ...READY, state: 'SUPERSEDED', can_sync: false, values: [], message: 'The candidate has a newer case. Only the newest case is sent to Zoho People.' },
      },
    });
    renderWithProviders(<main><ZohoStatusPanel caseId="c1" /></main>);
    expect(await screen.findByText('Newer case exists')).toBeInTheDocument();
    expect(screen.getByText(/Only the newest case is sent/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Send/ })).not.toBeInTheDocument();
  });

  it('lets an administrator choose the status fields', async () => {
    const spy = signedInAs(ME_ADMIN, {
      'GET /integrations/zoho/status-mapping': { status: 200, body: UNMAPPED },
      'PUT /integrations/zoho/status-mapping': { status: 200, body: MAPPED },
    });
    const { container } = renderWithProviders(<main><StatusSyncCard c={CONN} canManage /></main>);
    expect(await screen.findByText(/Status sync is off/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Sync changed cases' })).toBeDisabled();
    expect(await axeViolations(container)).toEqual([]);

    await userEvent.click(screen.getByRole('button', { name: 'Choose status fields' }));
    for (const [key, name] of Object.entries(FIELDS)) {
      await userEvent.type(container.querySelector(`#status-${key}`) as HTMLInputElement, name);
    }
    await userEvent.click(screen.getByRole('button', { name: 'Save status fields' }));
    await waitFor(() => expect(screen.getByText(/Version 1, saved by Synthetic Admin/)).toBeInTheDocument());
    expect(bodyOf(spy, '/status-mapping')).toEqual({ fields: FIELDS, date_format: 'dd-MMM-yyyy' });
  });

  it('runs a sync of changed cases and reports the result', async () => {
    const run: StatusRun = {
      summary: { checked: 3, sent: 1, unchanged: 1, failed: 1, remaining: 0 },
      items: [
        { case_id: 'c1', case_reference: 'BGV-2026-00001', result: 'SENT', bgv_status: 'PENDING', review_status: 'NOT_STARTED', error: null },
        { case_id: 'c2', case_reference: 'BGV-2026-00002', result: 'FAILED', bgv_status: 'IN_PROGRESS', review_status: 'NOT_STARTED', error: 'Zoho People returned an error. (Zoho code 7012)' },
      ],
      stopped_early: false,
      message: 'Sent 1 case status(es) to Zoho People.',
    };
    signedInAs(ME_ADMIN, {
      'GET /integrations/zoho/status-mapping': { status: 200, body: MAPPED },
      'POST /integrations/zoho/status-sync': { status: 200, body: run },
    });
    renderWithProviders(<main><StatusSyncCard c={CONN} canManage /></main>);
    await userEvent.click(await screen.findByRole('button', { name: 'Sync changed cases' }));
    const table = await screen.findByRole('table', { name: 'Statuses sent in this run' });
    expect(within(table).getByText('Zoho People returned an error. (Zoho code 7012)')).toBeInTheDocument();
    expect(screen.getByText(/Checked 3 · sent 1 · already up to date 1 · not sent 1/)).toBeInTheDocument();
  });

  it('asks for the update permission on a read-only connection', async () => {
    signedInAs(ME_ADMIN, { 'GET /integrations/zoho/status-mapping': { status: 200, body: MAPPED } });
    renderWithProviders(<main><StatusSyncCard c={{ ...CONN, scopes: 'ZOHOPEOPLE.forms.READ' }} canManage /></main>);
    expect(await screen.findByText(/can only read records/)).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Sync changed cases' })).toBeDisabled();
  });
});
