import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { AppRoutes } from '../../app/App';
import { axeViolations, ME_ADMIN, mockFetch, renderWithProviders, SUMMARY } from '../../test/utils';

const unauthenticated = { status: 401, body: { title: 'Authentication required', status: 401 } };

async function fillAndSubmit(email: string, password: string) {
  await userEvent.type(await screen.findByLabelText(/Email/), email);
  await userEvent.type(screen.getByLabelText(/Password/), password);
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
}

describe('Authentication', () => {
  it('redirects protected routes to the login page when signed out', async () => {
    mockFetch(() => unauthenticated);
    renderWithProviders(<AppRoutes />, { route: '/cases' });
    expect(await screen.findByRole('heading', { name: 'Sign in to VerifyAI' })).toBeVisible();
  });

  it('validates required fields before calling the API', async () => {
    const spy = mockFetch(() => unauthenticated);
    renderWithProviders(<AppRoutes />, { route: '/login' });
    await userEvent.click(await screen.findByRole('button', { name: 'Sign in' }));
    expect(await screen.findByText('Enter your email address')).toBeVisible();
    expect(screen.getByText('Enter your password')).toBeVisible();
    expect(spy.mock.calls.filter(([url]) => String(url).endsWith('/auth/login'))).toHaveLength(0);
  });

  it('shows a generic error for invalid credentials', async () => {
    mockFetch((url) =>
      url.endsWith('/auth/login') ? { status: 401, body: { title: 'Invalid email or password', status: 401 } } : unauthenticated,
    );
    renderWithProviders(<AppRoutes />, { route: '/login' });
    await fillAndSubmit('someone@demo.example.com', 'wrong-password');
    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid email or password.');
  });

  it('shows a rate-limit message for 429', async () => {
    mockFetch((url) => (url.endsWith('/auth/login') ? { status: 429, body: { status: 429 } } : unauthenticated));
    renderWithProviders(<AppRoutes />, { route: '/login' });
    await fillAndSubmit('someone@demo.example.com', 'x');
    expect(await screen.findByRole('alert')).toHaveTextContent(/Too many sign-in attempts/);
  });

  it('signs in and returns to the originally requested page', async () => {
    let signedIn = false;
    mockFetch((url) => {
      if (url.endsWith('/auth/login')) {
        signedIn = true;
        return { status: 200, body: ME_ADMIN };
      }
      if (!signedIn) return unauthenticated;
      if (url.includes('/dashboard/summary')) return { status: 200, body: SUMMARY };
      return { status: 200, body: ME_ADMIN };
    });
    renderWithProviders(<AppRoutes />, { route: '/reports' });
    await fillAndSubmit('admin@demo.example.com', 'Synthetic-Pass-123');
    expect(await screen.findByRole('heading', { name: 'Reports', level: 1 })).toBeVisible();
  });

  it('login page has no axe violations', async () => {
    mockFetch(() => unauthenticated);
    const { container } = renderWithProviders(<AppRoutes />, { route: '/login' });
    await screen.findByRole('heading', { name: 'Sign in to VerifyAI' });
    expect(await axeViolations(container)).toEqual([]);
  });
});
