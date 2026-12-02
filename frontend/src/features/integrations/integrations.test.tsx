import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AppRoutes } from '../../app/App';
import { axeViolations, ME_ADMIN, ME_AUDITOR, ME_HR, renderWithProviders, signedInAs } from '../../test/utils';
import type { Me } from '../auth/types';
import { browser, type SyncLog, type ZohoConnection } from './api';

const BASE: ZohoConnection = {
  provider: 'ZOHO_PEOPLE',
  configured: true,
  missing_settings: [],
  environment_token_available: false,
  status: 'NOT_CONNECTED',
  credential_source: null,
  accounts_server: 'https://accounts.zoho.in',
  api_base_url: 'https://people.zoho.in',
  redirect_uri: 'http://127.0.0.1:5193/integrations/zoho/callback',
  scopes: null,
  requested_scopes: 'ZOHOPEOPLE.forms.READ',
  connected_by_name: null,
  connected_at: null,
  last_tested_at: null,
  last_test_ok: null,
  last_error: null,
  last_sync_at: null,
};

const CONNECTED: ZohoConnection = {
  ...BASE,
  status: 'CONNECTED',
  credential_source: 'OAUTH',
  scopes: 'ZOHOPEOPLE.forms.READ',
  connected_by_name: 'Synthetic Admin',
  connected_at: '2026-11-30T10:00:00Z',
};

const HISTORY: SyncLog[] = [
  {
    id: 'h1',
    kind: 'CONNECTION_TEST',
    status: 'SUCCEEDED',
    started_at: '2026-11-30T10:05:00Z',
    finished_at: '2026-11-30T10:05:01Z',
    triggered_by_name: 'Synthetic Admin',
    summary: { records_read: 1 },
    error: null,
  },
  {
    id: 'h2',
    kind: 'CONNECTION_TEST',
    status: 'FAILED',
    started_at: '2026-11-30T09:00:00Z',
    finished_at: '2026-11-30T09:00:01Z',
    triggered_by_name: 'Synthetic Admin',
    summary: {},
    error: 'Zoho People could not be reached. Try again later.',
  },
];

afterEach(() => vi.restoreAllMocks());

describe('Zoho People page', { timeout: 30000 }, () => {
  it('explains what the server needs when Zoho is not configured', async () => {
    signedInAs(ME_ADMIN as Me, {
      '/integrations/zoho': {
        status: 200,
        body: { ...BASE, configured: false, status: 'NOT_CONFIGURED', missing_settings: ['ZOHO_CLIENT_ID', 'ZOHO_CLIENT_SECRET'] },
      },
      '/integrations/zoho/history': { status: 200, body: [] },
    });
    const { container } = renderWithProviders(<AppRoutes />, { route: '/integrations/zoho' });
    expect(await screen.findByText('ZOHO_CLIENT_ID')).toBeVisible();
    expect(screen.getByText('ZOHO_CLIENT_SECRET')).toBeVisible();
    expect(screen.getAllByText('Not configured').length).toBeGreaterThan(0);
    expect(screen.getByRole('button', { name: 'Connect' })).toBeDisabled();
    expect(screen.queryByRole('link', { name: /Preview employees/ })).not.toBeInTheDocument(); // not connected yet
    expect(container.textContent).not.toMatch(/officially verified|\bverified\b/i);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('starts the Zoho consent flow', async () => {
    const assign = vi.spyOn(browser, 'assign').mockImplementation(() => undefined);
    const spy = signedInAs(ME_ADMIN as Me, {
      '/integrations/zoho': { status: 200, body: BASE },
      '/integrations/zoho/history': { status: 200, body: [] },
      'POST /integrations/zoho/connect': {
        status: 200,
        body: { authorization_url: 'https://accounts.zoho.in/oauth/v2/auth?state=s1', connection: BASE },
      },
    });
    renderWithProviders(<AppRoutes />, { route: '/integrations/zoho' });
    await userEvent.click(await screen.findByRole('button', { name: 'Connect' }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith('https://accounts.zoho.in/oauth/v2/auth?state=s1'));
    const call = spy.mock.calls.find(([u, i]) => String(u).endsWith('/integrations/zoho/connect') && i?.method === 'POST');
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ method: 'oauth' });
  });

  it('shows the connection, tests it and lists the sync history', async () => {
    signedInAs(ME_ADMIN as Me, {
      '/integrations/zoho': { status: 200, body: CONNECTED },
      '/integrations/zoho/history': { status: 200, body: HISTORY },
      'POST /integrations/zoho/test': {
        status: 200,
        body: { ok: true, message: 'Connected. VerifyAI can read employee records from Zoho People.', checked_at: '2026-11-30T10:06:00Z', connection: CONNECTED },
      },
    });
    const { container } = renderWithProviders(<AppRoutes />, { route: '/integrations/zoho' });
    expect(await screen.findByText('Zoho sign-in (OAuth consent)')).toBeVisible();
    expect(screen.getByText('ZOHOPEOPLE.forms.READ')).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Connect' })).not.toBeInTheDocument();

    const table = await screen.findByRole('table', { name: 'Zoho People sync history' });
    const rows = within(table).getAllByRole('row').slice(1);
    expect(rows).toHaveLength(2);
    expect(within(rows[0] as HTMLElement).getByText('Succeeded')).toBeVisible();
    expect(within(rows[1] as HTMLElement).getByText('Zoho People could not be reached. Try again later.')).toBeVisible();
    expect(await axeViolations(container)).toEqual([]);

    await userEvent.click(screen.getByRole('button', { name: 'Test connection' }));
    expect(await screen.findByText('Connected. VerifyAI can read employee records from Zoho People.')).toBeVisible();
  });

  it('asks for confirmation before disconnecting', async () => {
    const spy = signedInAs(ME_ADMIN as Me, {
      '/integrations/zoho': { status: 200, body: CONNECTED },
      '/integrations/zoho/history': { status: 200, body: [] },
      'POST /integrations/zoho/disconnect': { status: 200, body: BASE },
    });
    renderWithProviders(<AppRoutes />, { route: '/integrations/zoho' });
    await userEvent.click(await screen.findByRole('button', { name: 'Disconnect' }));
    const dialog = await screen.findByRole('dialog', { name: 'Disconnect Zoho People?' });
    expect(within(dialog).getByText(/Candidates and BGV cases already in VerifyAI are not changed/)).toBeVisible();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Disconnect' }));
    await waitFor(() => expect(spy.mock.calls.some(([u, i]) => String(u).endsWith('/integrations/zoho/disconnect') && i?.method === 'POST')).toBe(true));
  });

  it('shows a reconnect prompt when Zoho no longer accepts the authorisation', async () => {
    signedInAs(ME_ADMIN as Me, {
      '/integrations/zoho': {
        status: 200,
        body: { ...CONNECTED, status: 'ERROR', last_error: 'Zoho no longer accepts the saved authorisation. Connect again.' },
      },
      '/integrations/zoho/history': { status: 200, body: [] },
    });
    renderWithProviders(<AppRoutes />, { route: '/integrations/zoho' });
    expect(await screen.findByText(/Zoho no longer accepts the saved authorisation/)).toBeVisible();
    expect(screen.getByRole('button', { name: 'Connect again' })).toBeEnabled();
  });

  it('is read-only for auditors and hidden from HR', async () => {
    signedInAs(ME_AUDITOR as Me, {
      '/integrations/zoho': { status: 200, body: CONNECTED },
      '/integrations/zoho/history': { status: 200, body: [] },
    });
    const { unmount } = renderWithProviders(<AppRoutes />, { route: '/integrations/zoho' });
    expect(await screen.findByText('Zoho sign-in (OAuth consent)')).toBeVisible();
    for (const name of ['Test connection', 'Disconnect', 'Sync employees', 'Connect']) {
      expect(screen.queryByRole('button', { name })).not.toBeInTheDocument();
    }
    unmount();

    signedInAs(ME_HR as Me);
    renderWithProviders(<AppRoutes />, { route: '/integrations' });
    expect(await screen.findByText('You do not have access to this page')).toBeVisible();
  });
});

describe('Integrations overview', { timeout: 30000 }, () => {
  it('shows the Zoho People status with a link to its settings', async () => {
    signedInAs(ME_ADMIN as Me, { '/integrations/zoho': { status: 200, body: CONNECTED } });
    renderWithProviders(<AppRoutes />, { route: '/integrations' });
    expect(await screen.findByText('Connected')).toBeVisible();
    expect(screen.getByRole('link', { name: /Open Zoho People settings/ })).toHaveAttribute('href', '/integrations/zoho');
  });
});

describe('Zoho OAuth callback', { timeout: 30000 }, () => {
  it('posts the one-time code once and returns to the Zoho People page', async () => {
    const spy = signedInAs(ME_ADMIN as Me, {
      'POST /integrations/zoho/callback': { status: 200, body: CONNECTED },
      '/integrations/zoho': { status: 200, body: CONNECTED },
      '/integrations/zoho/history': { status: 200, body: [] },
    });
    renderWithProviders(<AppRoutes />, {
      route: '/integrations/zoho/callback?state=state-abc-123456789&code=c1&location=in&accounts-server=https%3A%2F%2Faccounts.zoho.in',
    });
    expect(await screen.findByText('Zoho sign-in (OAuth consent)')).toBeVisible(); // back on the settings page
    const posts = spy.mock.calls.filter(([u, i]) => String(u).endsWith('/integrations/zoho/callback') && i?.method === 'POST');
    expect(posts).toHaveLength(1);
    expect(JSON.parse(String(posts[0]?.[1]?.body))).toEqual({
      state: 'state-abc-123456789',
      code: 'c1',
      accounts_server: 'https://accounts.zoho.in',
      error: null,
    });
  });

  it('explains a refused connection', async () => {
    signedInAs(ME_ADMIN as Me, {
      'POST /integrations/zoho/callback': {
        status: 422,
        body: { status: 422, title: 'x', detail: 'The Zoho consent screen was cancelled. Nothing was connected.', reason: 'access_denied' },
      },
    });
    renderWithProviders(<AppRoutes />, { route: '/integrations/zoho/callback?state=state-def-123456789&error=access_denied' });
    expect(await screen.findByText('Zoho People was not connected')).toBeVisible();
    expect(screen.getByText('The Zoho consent screen was cancelled. Nothing was connected.')).toBeVisible();
    expect(screen.getByRole('link', { name: 'Back to Zoho People' })).toHaveAttribute('href', '/integrations/zoho');
  });

  it('rejects an incomplete response without calling the API', async () => {
    const spy = signedInAs(ME_ADMIN as Me);
    renderWithProviders(<AppRoutes />, { route: '/integrations/zoho/callback?code=c1' });
    expect(await screen.findByText(/The sign-in response from Zoho is incomplete/)).toBeVisible();
    expect(spy.mock.calls.some(([u]) => String(u).includes('/callback'))).toBe(false);
  });
});
