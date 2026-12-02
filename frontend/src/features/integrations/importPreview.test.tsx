import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { AppRoutes } from '../../app/App';
import { axeViolations, ME_ADMIN, ME_ANALYST, ME_HR, renderWithProviders, signedInAs } from '../../test/utils';
import type { Me } from '../auth/types';
import type { EmployeePreview, FieldMapping, ImportResponse, PreviewRow, ZohoConnection } from './api';

const ROW: PreviewRow = {
  zoho_record_id: '900001',
  external_employee_id: 'ZP-1001',
  full_name: 'Synthetic Employee 1',
  email: 'synthetic.employee1@example.com',
  phone: '+91 90000 10001',
  department: 'Engineering',
  designation: 'Software Engineer',
  joining_date: '2021-01-15',
  location: null,
  employment_status: 'Active',
  ready: true,
  action: 'CREATE',
  issues: [],
  warnings: [],
  existing_candidate: null,
};

const PREVIEW: EmployeePreview = {
  items: [
    ROW,
    {
      ...ROW,
      zoho_record_id: '900002',
      external_employee_id: 'ZP-1002',
      full_name: 'Synthetic Employee 2',
      email: null,
      ready: false,
      action: 'BLOCKED',
      issues: ['Email is missing.'],
    },
    {
      ...ROW,
      zoho_record_id: '900003',
      external_employee_id: 'ZP-1003',
      full_name: 'Synthetic Employee 3',
      email: 'synthetic.employee3@example.com',
      action: 'LINK',
      existing_candidate: { id: 'cand-3', candidate_code: 'CAND-00003', match: 'EMAIL' },
    },
    {
      ...ROW,
      zoho_record_id: '900004',
      external_employee_id: 'ZP-1004',
      full_name: 'Synthetic Employee 4',
      email: 'synthetic.employee4@example.com',
      action: 'UPDATE',
      warnings: ['The email in Zoho differs from the email in VerifyAI. The email is not changed.'],
      existing_candidate: { id: 'cand-4', candidate_code: 'CAND-00004', match: 'ZOHO_ID' },
    },
  ],
  start: 1,
  limit: 50,
  next_start: 51,
  mapping_version: 2,
  missing_source_fields: ['location'],
  summary: { fetched: 4, ready: 3, with_issues: 1, already_in_verifyai: 2, already_linked: 1 },
  note: null,
};

const MAPPING: FieldMapping = {
  version_no: null,
  form_name: 'employee',
  fields: { external_employee_id: 'EmployeeID', first_name: 'FirstName', last_name: 'LastName', email: 'EmailID' },
  date_format: 'dd-MMM-yyyy',
  date_formats: ['dd-MMM-yyyy', 'dd/MM/yyyy'],
  targets: [
    { key: 'external_employee_id', label: 'Zoho employee ID', required: true, help: '' },
    { key: 'first_name', label: 'First name', required: false, help: '' },
    { key: 'last_name', label: 'Last name', required: false, help: '' },
    { key: 'email', label: 'Email', required: true, help: '' },
    { key: 'location', label: 'Location', required: false, help: '' },
  ],
  updated_by_name: null,
  updated_at: null,
};

const CONNECTED: ZohoConnection = {
  provider: 'ZOHO_PEOPLE',
  configured: true,
  missing_settings: [],
  environment_token_available: false,
  status: 'CONNECTED',
  credential_source: 'OAUTH',
  accounts_server: 'https://accounts.zoho.in',
  api_base_url: 'https://people.zoho.in',
  redirect_uri: null,
  scopes: 'ZOHOPEOPLE.forms.READ',
  requested_scopes: 'ZOHOPEOPLE.forms.READ',
  connected_by_name: 'Synthetic Admin',
  connected_at: '2026-11-30T10:00:00Z',
  last_tested_at: null,
  last_test_ok: null,
  last_error: null,
  last_sync_at: null,
};

type Spy = { mock: { calls: unknown[][] } };

function bodies(spy: Spy, path: string, method = 'POST') {
  return spy.mock.calls
    .filter(([u, i]) => String(u).endsWith(path) && (i as RequestInit | undefined)?.method === method)
    .map(([, i]) => JSON.parse(String((i as RequestInit).body)) as Record<string, unknown>);
}

describe('Import from Zoho (preview)', { timeout: 30000 }, () => {
  it('HR opens it from Candidates and sees what an import would do', async () => {
    const spy = signedInAs(ME_HR as Me, { 'POST /integrations/zoho/employees/preview': { status: 200, body: PREVIEW } });
    const { container } = renderWithProviders(<AppRoutes />, { route: '/candidates' });
    await userEvent.click(await screen.findByRole('link', { name: 'Import from Zoho' }));

    const table = await screen.findByRole('table', { name: 'Zoho People employees (preview)' });
    const rows = within(table).getAllByRole('row').slice(1);
    expect(within(rows[0] as HTMLElement).getByText('New candidate')).toBeVisible();
    expect(within(rows[1] as HTMLElement).getByText('Cannot be imported')).toBeVisible();
    expect(within(rows[1] as HTMLElement).getByText('Email is missing.')).toBeVisible();
    expect(within(rows[1] as HTMLElement).queryByRole('checkbox')).not.toBeInTheDocument(); // cannot be selected
    expect(within(rows[2] as HTMLElement).getByRole('link', { name: 'Same email as CAND-00003' })).toHaveAttribute('href', '/candidates/cand-3');
    expect(within(rows[3] as HTMLElement).getByText('Already imported')).toBeVisible();
    expect(within(rows[3] as HTMLElement).getByRole('link', { name: 'Imported as CAND-00004' })).toBeVisible();
    expect(within(rows[3] as HTMLElement).getByText(/The email is not changed/)).toBeVisible();
    expect(screen.getByText(/Nothing changes until you select employees and import them/)).toBeVisible();
    expect(screen.getByText(/Zoho did not return these mapped fields: Location/)).toBeVisible();
    expect(screen.getByRole('button', { name: 'Import selected (0)' })).toBeDisabled();
    expect(bodies(spy, '/employees/preview')).toEqual([{ start: 1, limit: 50 }]); // loaded once
    expect(container.textContent).not.toMatch(/\bverified\b/i);
    expect(await axeViolations(container)).toEqual([]);

    await userEvent.click(screen.getByRole('button', { name: /Next page/ }));
    await waitFor(() => expect(bodies(spy, '/employees/preview').at(-1)).toEqual({ start: 51, limit: 50 }));
    await userEvent.click(await screen.findByRole('button', { name: /Previous page/ }));
    await waitFor(() => expect(bodies(spy, '/employees/preview').at(-1)).toEqual({ start: 1, limit: 50 }));
  });

  it('searches Zoho by employee ID', async () => {
    const spy = signedInAs(ME_HR as Me, {
      'POST /integrations/zoho/employees/preview': { status: 200, body: { ...PREVIEW, items: [ROW], next_start: null } },
    });
    renderWithProviders(<AppRoutes />, { route: '/candidates/import-zoho' });
    await screen.findByRole('table', { name: 'Zoho People employees (preview)' });
    await userEvent.selectOptions(screen.getByLabelText('Find by'), 'employee_id');
    await userEvent.type(screen.getByLabelText('Search Zoho People'), 'ZP-1001{Enter}');
    await waitFor(() => expect(bodies(spy, '/employees/preview').at(-1)).toEqual({ search_by: 'employee_id', search: 'ZP-1001', limit: 50 }));
    expect(await screen.findByRole('button', { name: 'Show all employees' })).toBeVisible();
  });

  it('explains when Zoho is not connected', async () => {
    signedInAs(ME_HR as Me, {
      'POST /integrations/zoho/employees/preview': {
        status: 409,
        body: { status: 409, title: 'x', detail: 'Zoho People is not connected. Ask an administrator to connect it under Integrations.', reason: 'not_connected' },
      },
    });
    renderWithProviders(<AppRoutes />, { route: '/candidates/import-zoho' });
    expect(await screen.findByText('Zoho People is not connected')).toBeVisible();
    expect(screen.getByText(/Ask an administrator to connect it/)).toBeVisible();
  });

  it('is not offered to roles without the import permission', async () => {
    signedInAs(ME_ANALYST as Me);
    renderWithProviders(<AppRoutes />, { route: '/candidates' });
    await screen.findByRole('heading', { name: 'Candidates' });
    expect(screen.queryByRole('link', { name: 'Import from Zoho' })).not.toBeInTheDocument();
  });
});

const IMPORTED: ImportResponse = {
  items: [
    {
      external_employee_id: 'ZP-1001',
      full_name: 'Synthetic Employee 1',
      result: 'CREATED',
      candidate: { id: 'cand-1', candidate_code: 'CAND-00001', match: 'ZOHO_ID' },
      changed_fields: ['full_name'],
      messages: [],
    },
    {
      external_employee_id: 'ZP-1003',
      full_name: 'Synthetic Employee 3',
      result: 'SKIPPED',
      candidate: { id: 'cand-3', candidate_code: 'CAND-00003', match: 'EMAIL' },
      changed_fields: [],
      messages: ['CAND-00003 has the same email. Confirm linking to import this employee.'],
    },
    {
      external_employee_id: 'ZP-1004',
      full_name: 'Synthetic Employee 4',
      result: 'UPDATED',
      candidate: { id: 'cand-4', candidate_code: 'CAND-00004', match: 'ZOHO_ID' },
      changed_fields: ['position'],
      messages: [],
    },
  ],
  summary: { selected: 3, created: 1, linked: 0, updated: 1, unchanged: 0, skipped: 1, not_found: 0 },
  mapping_version: 2,
};

describe('Import from Zoho (import)', { timeout: 30000 }, () => {
  it('imports the selected employees after confirmation and shows the result', async () => {
    const spy = signedInAs(ME_HR as Me, {
      'POST /integrations/zoho/employees/preview': { status: 200, body: PREVIEW },
      'POST /integrations/zoho/employees/import': { status: 200, body: IMPORTED },
    });
    const { container } = renderWithProviders(<AppRoutes />, { route: '/candidates/import-zoho' });
    await screen.findByRole('table', { name: 'Zoho People employees (preview)' });
    await userEvent.click(screen.getByLabelText('Select all employees that can be imported on this page'));
    expect(screen.getByRole('button', { name: 'Import selected (3)' })).toBeEnabled();
    await userEvent.click(screen.getByLabelText('Select Synthetic Employee 3'));
    expect(screen.getByRole('button', { name: 'Import selected (2)' })).toBeEnabled();
    await userEvent.click(screen.getByLabelText('Select Synthetic Employee 3'));
    await userEvent.click(screen.getByRole('button', { name: 'Import selected (3)' }));

    const dialog = await screen.findByRole('dialog', { name: 'Import 3 employees?' });
    expect(within(dialog).getByText('creates 1 new candidate')).toBeVisible();
    expect(within(dialog).getByText(/updates 1 candidate imported before/)).toBeVisible();
    expect(within(dialog).getByText(/1 employee has the same email as an existing candidate/)).toBeVisible();
    expect(within(dialog).getByLabelText('Link them to the existing candidates')).not.toBeChecked();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Import' }));

    await waitFor(() =>
      expect(bodies(spy, '/employees/import')).toEqual([
        { start: 1, limit: 50, employee_ids: ['ZP-1001', 'ZP-1003', 'ZP-1004'], confirm_email_links: false },
      ]),
    );
    const result = await screen.findByRole('table', { name: 'Zoho import result' });
    expect(screen.getByText(/1 created, 0 linked, 1 updated, 0 unchanged, 1 not imported/)).toBeVisible();
    expect(within(result).getByRole('link', { name: 'CAND-00001' })).toHaveAttribute('href', '/candidates/cand-1');
    expect(within(result).getByText('Not imported')).toBeVisible();
    expect(within(result).getByText('Updated: position')).toBeVisible();
    expect(within(result).getByRole('link', { name: 'Start preliminary BGV for Synthetic Employee 1' })).toHaveAttribute('href', '/cases/new?candidateId=cand-1');
    expect(within(result).queryByRole('link', { name: /Start preliminary BGV for Synthetic Employee 3/ })).not.toBeInTheDocument(); // skipped
    await waitFor(() => expect(bodies(spy, '/employees/preview')).toHaveLength(2)); // refreshed after the import
    expect(container.textContent).not.toMatch(/\bverified\b/i);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('sends the link confirmation only when HR ticks it', async () => {
    const spy = signedInAs(ME_HR as Me, {
      'POST /integrations/zoho/employees/preview': { status: 200, body: PREVIEW },
      'POST /integrations/zoho/employees/import': { status: 200, body: { ...IMPORTED, items: [], summary: { linked: 1 } } },
    });
    renderWithProviders(<AppRoutes />, { route: '/candidates/import-zoho' });
    await screen.findByRole('table', { name: 'Zoho People employees (preview)' });
    await userEvent.click(screen.getByLabelText('Select Synthetic Employee 3'));
    await userEvent.click(screen.getByRole('button', { name: 'Import selected (1)' }));
    const dialog = await screen.findByRole('dialog', { name: 'Import 1 employee?' });
    await userEvent.click(within(dialog).getByLabelText('Link them to the existing candidates'));
    await userEvent.click(within(dialog).getByRole('button', { name: 'Import' }));
    await waitFor(() =>
      expect(bodies(spy, '/employees/import')).toEqual([{ start: 1, limit: 50, employee_ids: ['ZP-1003'], confirm_email_links: true }]),
    );
  });
});

describe('Candidates imported from Zoho', { timeout: 30000 }, () => {
  it('shows the Zoho employee ID in the candidate list', async () => {
    signedInAs(ME_HR as Me, {
      '/candidates': {
        status: 200,
        body: {
          items: [
            {
              id: 'cand-1',
              candidate_code: 'CAND-00001',
              full_name: 'Synthetic Employee 1',
              email: 'synthetic.employee1@example.com',
              position: 'Software Engineer',
              department: 'Engineering',
              location: null,
              case_count: 0,
              latest_case_status: null,
              created_at: '2026-11-30T10:00:00Z',
              zoho: {
                provider: 'ZOHO_PEOPLE',
                external_employee_id: 'ZP-1001',
                link_method: 'CREATED',
                last_result: 'CREATED',
                last_synced_at: '2026-11-30T10:00:00Z',
              },
            },
          ],
          next_cursor: null,
        },
      },
    });
    renderWithProviders(<AppRoutes />, { route: '/candidates' });
    const table = await screen.findByRole('table', { name: 'Candidates' });
    expect(within(table).getByRole('columnheader', { name: 'Zoho ID' })).toBeVisible();
    expect(within(table).getByText('ZP-1001')).toBeVisible();
  });
});

describe('Zoho field mapping', { timeout: 30000 }, () => {
  it('shows suggested names and lets an admin load Zoho field names and save', async () => {
    const saved: FieldMapping = { ...MAPPING, version_no: 1, fields: { ...MAPPING.fields, location: 'Work_location' }, updated_by_name: 'Synthetic Admin' };
    const spy = signedInAs(ME_ADMIN as Me, {
      '/integrations/zoho': { status: 200, body: CONNECTED },
      '/integrations/zoho/history': { status: 200, body: [] },
      'GET /integrations/zoho/field-mapping': { status: 200, body: MAPPING },
      'PUT /integrations/zoho/field-mapping': { status: 200, body: saved },
      'POST /integrations/zoho/fields': { status: 200, body: ['EmailID', 'EmployeeID', 'FirstName', 'Work_location'] },
    });
    renderWithProviders(<AppRoutes />, { route: '/integrations/zoho' });
    const table = await screen.findByRole('table', { name: 'Zoho People field mapping' });
    expect(within(table).getByText('EmailID')).toBeVisible();
    expect(screen.getByText(/suggested Zoho field names, not yet confirmed/)).toBeVisible();
    expect(screen.getByRole('link', { name: /Preview employees/ })).toHaveAttribute('href', '/candidates/import-zoho');

    await userEvent.click(screen.getByRole('button', { name: /Edit mapping/ }));
    await userEvent.click(screen.getByRole('button', { name: /Load field names from Zoho/ }));
    expect(await screen.findByText('4 Zoho fields found. Pick them from the suggestions in each box.')).toBeVisible();
    await userEvent.type(screen.getByLabelText('Location'), 'Work_location');
    await userEvent.selectOptions(screen.getByLabelText('Date format used in Zoho'), 'dd/MM/yyyy');
    await userEvent.click(screen.getByRole('button', { name: 'Save mapping' }));
    await waitFor(() =>
      expect(bodies(spy, '/field-mapping', 'PUT')).toEqual([{ fields: { ...MAPPING.fields, location: 'Work_location' }, date_format: 'dd/MM/yyyy' }]),
    );
    expect(await screen.findByText(/Version 1, saved by Synthetic Admin/)).toBeVisible();
  });
});
