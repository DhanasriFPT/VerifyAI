import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { axeViolations, ME_ADMIN, ME_AUDITOR, renderWithProviders, signedInAs } from '../../test/utils';
import type { WebhookEvent, WebhookSettings } from './api';
import { WebhookCard } from './WebhookCard';

afterEach(() => vi.unstubAllGlobals());

const PARAMS = [
  { name: 'employee_id', required: true, help: "The employee's Zoho employee ID." },
  { name: 'event', required: false, help: 'A label for the event.' },
  { name: 'event_id', required: false, help: 'A value unique to each change.' },
];

const OFF: WebhookSettings = {
  key: { active: false, token_hint: null, created_at: null, created_by_name: null, last_used_at: null, header_name: 'X-VerifyAI-Webhook-Token' },
  path: '/api/v1/integrations/zoho/webhook',
  alias_path: '/api/integrations/zoho/webhook',
  method: 'POST',
  parameters: PARAMS,
};

const ON: WebhookSettings = {
  ...OFF,
  key: { ...OFF.key, active: true, token_hint: 'Ab9z', created_at: '2026-12-01T10:00:00Z', created_by_name: 'Synthetic Admin', last_used_at: '2026-12-01T10:05:00Z' },
};

const EVENTS: WebhookEvent[] = [
  { id: 'e2', received_at: '2026-12-01T10:05:00Z', event_type: 'employee.updated', external_employee_id: 'ZP-1001', result: 'DUPLICATE', candidate_id: 'c1', candidate_code: 'CAND-00001', error: null },
  { id: 'e1', received_at: '2026-12-01T10:04:00Z', event_type: 'employee.updated', external_employee_id: 'ZP-1001', result: 'UPDATED', candidate_id: 'c1', candidate_code: 'CAND-00001', error: null },
  { id: 'e0', received_at: '2026-12-01T10:03:00Z', event_type: null, external_employee_id: 'ZP-1002', result: 'FAILED', candidate_id: null, candidate_code: null, error: 'Zoho People could not be reached. Try again later.' },
];

describe('Zoho People webhook (Milestone 11)', { timeout: 30000 }, () => {
  it('creates a secret and shows it only once, with set-up steps', async () => {
    const spy = signedInAs(ME_ADMIN, {
      'GET /integrations/zoho/webhook-settings': { status: 200, body: OFF },
      'GET /integrations/zoho/webhook-events': { status: 200, body: [] },
      'POST /integrations/zoho/webhook-key': { status: 200, body: { token: 'zwh_synthetic-secret-value-Ab9z', key: ON.key } },
    });
    const { container } = renderWithProviders(<main><WebhookCard canManage /></main>);
    expect(await screen.findByText('Off: no secret')).toBeInTheDocument();
    expect(screen.getByText(`${window.location.origin}/api/v1/integrations/zoho/webhook`)).toBeInTheDocument();
    expect(screen.getByText('No calls yet')).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);

    await userEvent.click(screen.getByRole('button', { name: 'Create secret' }));
    expect(await screen.findByLabelText('Webhook secret')).toHaveTextContent('zwh_synthetic-secret-value-Ab9z');
    expect(screen.getByText(/shown only once/)).toBeInTheDocument();
    expect(spy.mock.calls.some(([u, init]) => String(u).endsWith('/webhook-key') && init?.method === 'POST')).toBe(true);
  });

  it('lists recent calls and asks before replacing or turning off the secret', async () => {
    const spy = signedInAs(ME_ADMIN, {
      'GET /integrations/zoho/webhook-settings': { status: 200, body: ON },
      'GET /integrations/zoho/webhook-events': { status: 200, body: EVENTS },
      'POST /integrations/zoho/webhook-key/revoke': { status: 200, body: OFF.key },
    });
    renderWithProviders(<main><WebhookCard canManage /></main>);
    const table = await screen.findByRole('table', { name: 'Recent Zoho People webhook calls' });
    expect(within(table).getByText('Duplicate ignored')).toBeInTheDocument();
    expect(within(table).getByText('Candidate updated')).toBeInTheDocument();
    expect(within(table).getByText('Zoho People could not be reached. Try again later.')).toBeInTheDocument();
    expect(screen.getByText(/…Ab9z/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Replace secret' }));
    expect(screen.getByRole('dialog', { name: 'Replace the webhook secret?' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    await userEvent.click(screen.getByRole('button', { name: 'Turn off webhook' }));
    const dialog = screen.getByRole('dialog', { name: 'Turn off the webhook?' });
    await userEvent.click(within(dialog).getByRole('button', { name: 'Turn off' }));
    await waitFor(() => expect(spy.mock.calls.some(([u]) => String(u).endsWith('/webhook-key/revoke'))).toBe(true));
  });

  it('is read-only for auditors', async () => {
    signedInAs(ME_AUDITOR, {
      'GET /integrations/zoho/webhook-settings': { status: 200, body: ON },
      'GET /integrations/zoho/webhook-events': { status: 200, body: EVENTS },
    });
    renderWithProviders(<main><WebhookCard canManage={false} /></main>);
    expect(await screen.findByRole('table', { name: 'Recent Zoho People webhook calls' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /secret|Turn off/ })).not.toBeInTheDocument();
  });
});
