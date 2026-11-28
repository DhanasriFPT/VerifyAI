import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { AppRoutes } from '../../app/App';
import { axeViolations, ME_ADMIN, mockFetch, renderWithProviders } from '../../test/utils';
import { normalizeDomain, tokenFromHash } from './accountApi';

const unauthenticated = { status: 401, body: { title: 'Authentication required', status: 401 } };
const PASSWORD = 'Synthetic-Pass-12345';

function bodyOf(spy: ReturnType<typeof mockFetch>, suffix: string): Record<string, unknown> {
  const call = spy.mock.calls.find(([url]) => String(url).endsWith(suffix));
  expect(call, `no call to ${suffix}`).toBeTruthy();
  return JSON.parse(String((call?.[1] as RequestInit).body)) as Record<string, unknown>;
}

async function fillRegistration(overrides: Partial<Record<string, string>> = {}) {
  const v = {
    org: 'Synthetic Org',
    domain: 'synthetic-org.example.com',
    name: 'Synthetic Admin',
    email: 'admin@synthetic-org.example.com',
    ...overrides,
  };
  await userEvent.type(await screen.findByLabelText(/Organization name/), v.org);
  await userEvent.type(screen.getByLabelText(/Company domain/), v.domain);
  await userEvent.type(screen.getByLabelText(/Your full name/), v.name);
  await userEvent.type(screen.getByLabelText(/Work email/), v.email);
  await userEvent.type(screen.getByLabelText(/^Password/), PASSWORD);
  await userEvent.type(screen.getByLabelText(/Confirm password/), PASSWORD);
  await userEvent.click(screen.getByRole('button', { name: 'Register organization' }));
}

describe('account helpers', () => {
  it('normalizes domains like the API', () => {
    expect(normalizeDomain(' https://www.Example.COM/careers ')).toBe('example.com');
    expect(normalizeDomain('hr.example.co.uk:443')).toBe('hr.example.co.uk');
  });

  it('reads the token from the URL fragment', () => {
    expect(tokenFromHash('#token=abc_DEF-123')).toBe('abc_DEF-123');
    expect(tokenFromHash('')).toBe('');
  });
});

describe('Login page links', () => {
  it('links to organization registration and password reset', async () => {
    mockFetch(() => unauthenticated);
    renderWithProviders(<AppRoutes />, { route: '/login' });
    expect(await screen.findByRole('link', { name: 'Register your organization' })).toHaveAttribute('href', '/register');
    expect(screen.getByRole('link', { name: 'Forgot password?' })).toHaveAttribute('href', '/forgot-password');
  });
});

describe('Organization registration', () => {
  it('rejects a work email outside the company domain before calling the API', async () => {
    const spy = mockFetch(() => unauthenticated);
    renderWithProviders(<AppRoutes />, { route: '/register' });
    await fillRegistration({ email: 'admin@personal-mail.example.org' });
    expect(await screen.findByText('Use your work email address on the company domain')).toBeVisible();
    expect(spy.mock.calls.some(([url]) => String(url).endsWith('/auth/register-organization'))).toBe(false);
  });

  it('registers without sending any role and opens Users and Roles as the new admin', async () => {
    let registered = false;
    const spy = mockFetch((url) => {
      if (url.endsWith('/auth/register-organization')) {
        registered = true;
        return { status: 201, body: ME_ADMIN };
      }
      if (!registered) return unauthenticated;
      if (url.includes('/users')) return { status: 200, body: { items: [], next_cursor: null } };
      if (url.includes('/audit-logs')) return { status: 200, body: { items: [] } };
      return { status: 200, body: ME_ADMIN };
    });
    renderWithProviders(<AppRoutes />, { route: '/register' });
    await fillRegistration();
    expect(await screen.findByRole('heading', { name: 'Users and Roles', level: 1 })).toBeVisible();
    const body = bodyOf(spy, '/auth/register-organization');
    expect(Object.keys(body).sort()).toEqual(['admin_name', 'company_domain', 'organization_name', 'password', 'work_email']);
    expect(body).not.toHaveProperty('role');
  });

  it('shows a duplicate-domain conflict on the domain field', async () => {
    mockFetch((url) =>
      url.endsWith('/auth/register-organization')
        ? {
            status: 409,
            body: { status: 409, title: 'Conflict', detail: 'An organization with this domain is already registered.', field: 'company_domain' },
          }
        : unauthenticated,
    );
    renderWithProviders(<AppRoutes />, { route: '/register' });
    await fillRegistration();
    expect(await screen.findByText('An organization with this domain is already registered.')).toBeVisible();
  });

  it('has no axe violations', async () => {
    mockFetch(() => unauthenticated);
    const { container } = renderWithProviders(<AppRoutes />, { route: '/register' });
    await screen.findByRole('heading', { name: 'Register your organization' });
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe('Forgot and reset password', () => {
  it('shows the same confirmation whatever the account', async () => {
    const message = 'If an active account uses this email address, a password reset link has been sent to it.';
    mockFetch((url) => (url.endsWith('/auth/password/forgot') ? { status: 202, body: { message } } : unauthenticated));
    renderWithProviders(<AppRoutes />, { route: '/forgot-password' });
    await userEvent.type(await screen.findByLabelText(/Email/), 'someone@example.com');
    await userEvent.click(screen.getByRole('button', { name: 'Send reset link' }));
    expect(await screen.findByText(/a password reset link has been sent/)).toBeVisible();
  });

  it('sends the fragment token in the body and returns to sign-in with a notice', async () => {
    const spy = mockFetch((url) =>
      url.endsWith('/auth/password/reset')
        ? { status: 200, body: { message: 'Your password has been changed. Sign in with the new password.' } }
        : unauthenticated,
    );
    renderWithProviders(<AppRoutes />, { route: '/reset-password#token=synthetic-token-1234567890' });
    await userEvent.type(await screen.findByLabelText(/^New password/), PASSWORD);
    await userEvent.type(screen.getByLabelText(/Confirm new password/), PASSWORD);
    await userEvent.click(screen.getByRole('button', { name: 'Change password' }));
    expect(await screen.findByText('Your password has been changed. Sign in with the new password.')).toBeVisible();
    expect(screen.getByRole('heading', { name: 'Sign in to VerifyAI' })).toBeVisible();
    expect(bodyOf(spy, '/auth/password/reset')).toEqual({ token: 'synthetic-token-1234567890', password: PASSWORD });
    expect(spy.mock.calls.every(([url]) => !String(url).includes('synthetic-token'))).toBe(true);
  });

  it('explains an expired link and offers a new one', async () => {
    mockFetch((url) =>
      url.endsWith('/auth/password/reset')
        ? { status: 410, body: { status: 410, title: 'Link unavailable', detail: 'This link has expired. Ask for a new one.', reason: 'expired' } }
        : unauthenticated,
    );
    renderWithProviders(<AppRoutes />, { route: '/reset-password#token=synthetic-token-1234567890' });
    await userEvent.type(await screen.findByLabelText(/^New password/), PASSWORD);
    await userEvent.type(screen.getByLabelText(/Confirm new password/), PASSWORD);
    await userEvent.click(screen.getByRole('button', { name: 'Change password' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('This link has expired.');
    expect(screen.getByRole('link', { name: 'Request a new link' })).toHaveAttribute('href', '/forgot-password');
  });

  it('validates matching passwords and the minimum length', async () => {
    const spy = mockFetch(() => unauthenticated);
    renderWithProviders(<AppRoutes />, { route: '/reset-password#token=synthetic-token-1234567890' });
    await userEvent.type(await screen.findByLabelText(/^New password/), 'short');
    await userEvent.type(screen.getByLabelText(/Confirm new password/), 'different');
    await userEvent.click(screen.getByRole('button', { name: 'Change password' }));
    expect(await screen.findByText('Use at least 12 characters')).toBeVisible();
    expect(screen.getByText('Passwords do not match')).toBeVisible();
    expect(spy.mock.calls.some(([url]) => String(url).endsWith('/auth/password/reset'))).toBe(false);
  });

  it('explains a link without a token', async () => {
    mockFetch(() => unauthenticated);
    renderWithProviders(<AppRoutes />, { route: '/reset-password' });
    expect(await screen.findByText('This link is incomplete')).toBeVisible();
  });
});

describe('Staff invitation activation', () => {
  it('activates the account and returns to sign-in', async () => {
    const spy = mockFetch((url) =>
      url.endsWith('/auth/invitations/accept')
        ? { status: 200, body: { message: 'Your account hr@example.com is active. Sign in to continue.' } }
        : unauthenticated,
    );
    renderWithProviders(<AppRoutes />, { route: '/activate-account#token=synthetic-invite-1234567890' });
    expect(await screen.findByRole('heading', { name: 'Activate your account' })).toBeVisible();
    await userEvent.type(screen.getByLabelText(/^New password/), PASSWORD);
    await userEvent.type(screen.getByLabelText(/Confirm new password/), PASSWORD);
    await userEvent.click(screen.getByRole('button', { name: 'Activate account' }));
    expect(await screen.findByText(/is active. Sign in to continue./)).toBeVisible();
    expect(bodyOf(spy, '/auth/invitations/accept').token).toBe('synthetic-invite-1234567890');
  });

  it('shows why a used invitation cannot be reused', async () => {
    mockFetch((url) =>
      url.endsWith('/auth/invitations/accept')
        ? { status: 410, body: { status: 410, title: 'Link unavailable', detail: 'This link has already been used.', reason: 'already_used' } }
        : unauthenticated,
    );
    renderWithProviders(<AppRoutes />, { route: '/activate-account#token=synthetic-invite-1234567890' });
    await userEvent.type(await screen.findByLabelText(/^New password/), PASSWORD);
    await userEvent.type(screen.getByLabelText(/Confirm new password/), PASSWORD);
    await userEvent.click(screen.getByRole('button', { name: 'Activate account' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('This link has already been used.');
  });
});
