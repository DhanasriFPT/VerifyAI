import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { AppRoutes } from '../../app/App';
import { axeViolations, ME_ADMIN, ME_HR, renderWithProviders, signedInAs } from '../../test/utils';

const future = new Date(Date.now() + 48 * 3600_000).toISOString();
const past = new Date(Date.now() - 3600_000).toISOString();

const row = (over: Record<string, unknown>) => ({
  roles: ['HR_RECRUITER'],
  status: 'ACTIVE',
  last_login_at: null,
  created_at: '2026-11-19T10:00:00Z',
  invitation_expires_at: null,
  ...over,
});

const USERS = {
  items: [
    row({ id: 'u1', email: 'admin@demo.example.com', full_name: 'Synthetic Admin', roles: ['ADMIN'] }),
    row({ id: 'u5', email: 'pending@demo.example.com', full_name: 'Pending HR', status: 'INVITED', invitation_expires_at: future }),
    row({ id: 'u6', email: 'late@demo.example.com', full_name: 'Late HR', status: 'INVITED', invitation_expires_at: past }),
    row({ id: 'u7', email: 'active@demo.example.com', full_name: 'Active HR' }),
    row({ id: 'u8', email: 'off@demo.example.com', full_name: 'Off HR', status: 'DISABLED' }),
  ],
  next_cursor: null,
};

function bodyOf(spy: ReturnType<typeof signedInAs>, method: string, suffix: string) {
  const call = spy.mock.calls.find(
    ([url, init]) => String(url).endsWith(suffix) && (init as RequestInit).method === method,
  );
  expect(call, `no ${method} ${suffix}`).toBeTruthy();
  return (call?.[1] as RequestInit).body;
}

describe('Administration > Users', () => {
  it('shows invitation and account states with the right actions', async () => {
    signedInAs(ME_ADMIN, { '/users': { status: 200, body: USERS } });
    renderWithProviders(<AppRoutes />, { route: '/admin' });
    const table = await screen.findByRole('table', { name: 'Users in your organization' });
    expect(within(table).getByText('Invitation pending')).toBeVisible();
    expect(within(table).getByText('Invitation expired')).toBeVisible();
    expect(within(table).getByText('Disabled')).toBeVisible();
    expect(within(table).getByText('You')).toBeVisible(); // no actions on your own account
    expect(screen.getByRole('button', { name: 'Resend invitation to Pending HR' })).toBeVisible();
    expect(screen.getByRole('button', { name: 'Disable Active HR' })).toBeVisible();
    expect(screen.getByRole('button', { name: 'Enable Off HR' })).toBeVisible();
  });

  it('invites an HR user by default and reports development email mode honestly', async () => {
    const spy = signedInAs(ME_ADMIN, {
      '/users': { status: 200, body: USERS },
      'POST /users/invitations': {
        status: 201,
        body: {
          user: row({ id: 'u9', email: 'new.hr@demo.example.com', full_name: 'New HR', status: 'INVITED', invitation_expires_at: future }),
          expires_at: future,
          delivery_mode: 'DEVELOPMENT',
        },
      },
    });
    renderWithProviders(<AppRoutes />, { route: '/admin' });
    await userEvent.click(await screen.findByRole('button', { name: 'Invite user' }));
    const dialog = await screen.findByRole('dialog', { name: 'Invite a user' });
    const role = within(dialog).getByLabelText(/Role/);
    expect(role).toHaveValue('HR_RECRUITER');
    const options = within(role).getAllByRole('option').map((o) => o.textContent);
    expect(options).not.toContain('Administrator');
    expect(options).not.toContain('Candidate');

    await userEvent.type(within(dialog).getByLabelText(/Work email/), 'new.hr@demo.example.com');
    await userEvent.type(within(dialog).getByLabelText(/Full name/), 'New HR');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Send invitation' }));

    expect(await screen.findByText(/Email mode: DEVELOPMENT/)).toBeVisible();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(JSON.parse(String(bodyOf(spy, 'POST', '/users/invitations')))).toEqual({
      email: 'new.hr@demo.example.com',
      full_name: 'New HR',
      role: 'HR_RECRUITER',
    });
  });

  it('shows a duplicate email on the field', async () => {
    signedInAs(ME_ADMIN, {
      '/users': { status: 200, body: USERS },
      'POST /users/invitations': {
        status: 409,
        body: { status: 409, title: 'Conflict', detail: 'A user with this email already exists', field: 'email' },
      },
    });
    renderWithProviders(<AppRoutes />, { route: '/admin' });
    await userEvent.click(await screen.findByRole('button', { name: 'Invite user' }));
    const dialog = await screen.findByRole('dialog', { name: 'Invite a user' });
    await userEvent.type(within(dialog).getByLabelText(/Work email/), 'active@demo.example.com');
    await userEvent.type(within(dialog).getByLabelText(/Full name/), 'Dup');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Send invitation' }));
    expect(await within(dialog).findByText('A user with this email already exists')).toBeVisible();
  });

  it('confirms before disabling a user', async () => {
    const spy = signedInAs(ME_ADMIN, {
      '/users': { status: 200, body: USERS },
      'POST /users/u7/disable': { status: 200, body: row({ id: 'u7', status: 'DISABLED' }) },
    });
    renderWithProviders(<AppRoutes />, { route: '/admin' });
    await userEvent.click(await screen.findByRole('button', { name: 'Disable Active HR' }));
    const dialog = await screen.findByRole('dialog', { name: 'Disable Active HR?' });
    await userEvent.click(within(dialog).getByRole('button', { name: 'Disable user' }));
    expect(await screen.findByText('Active HR was disabled and signed out.')).toBeVisible();
    expect(bodyOf(spy, 'POST', '/users/u7/disable')).toBeUndefined();
  });

  it('administration page has no axe violations with management controls', async () => {
    signedInAs(ME_ADMIN, { '/users': { status: 200, body: USERS } });
    const { container } = renderWithProviders(<AppRoutes />, { route: '/admin' });
    await screen.findByRole('table', { name: 'Users in your organization' });
    expect(await axeViolations(container)).toEqual([]);
  });

  it('HR users cannot open user management', async () => {
    signedInAs(ME_HR);
    renderWithProviders(<AppRoutes />, { route: '/admin' });
    expect(await screen.findByText('You do not have access to this page')).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Invite user' })).not.toBeInTheDocument();
  });
});
