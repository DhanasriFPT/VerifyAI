import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { AppRoutes } from '../../app/App';
import {
  axeViolations,
  ME_ADMIN,
  ME_ANALYST,
  ME_AUDITOR,
  ME_HR,
  renderWithProviders,
  signedInAs,
} from '../../test/utils';
import { breadcrumbsFor, NAV_ITEMS } from './navigation';

const ALL_NAV = [
  'Dashboard',
  'Candidates',
  'BGV Cases',
  'Documents',
  'Preliminary Reviews',
  'Discrepancies',
  'AI Assistant',
  'Reports',
  'Administration',
];

async function navLabels() {
  const nav = await screen.findByRole('navigation', { name: 'Main navigation' });
  return within(nav)
    .getAllByRole('link')
    .map((l) => l.textContent);
}

describe('Navigation by role', () => {
  it('defines the nine approved navigation items in order', () => {
    expect(NAV_ITEMS.map((n) => n.label)).toEqual(ALL_NAV);
  });

  it.each([
    ['ADMIN', ME_ADMIN, ALL_NAV],
    ['HR_RECRUITER', ME_HR, ['Dashboard', 'Candidates', 'BGV Cases', 'Reports']],
    [
      'BGV_ANALYST',
      ME_ANALYST,
      ['Dashboard', 'Candidates', 'BGV Cases', 'Documents', 'Preliminary Reviews', 'Discrepancies', 'AI Assistant', 'Reports'],
    ],
    ['AUDITOR', ME_AUDITOR, ['Dashboard', 'BGV Cases', 'Documents', 'Discrepancies', 'Reports', 'Administration']],
  ])('%s sees only permitted items', async (_role, me, expected) => {
    signedInAs(me);
    renderWithProviders(<AppRoutes />, { route: '/' });
    expect(await navLabels()).toEqual(expected);
  });

  it('blocks direct navigation to a page the role cannot access', async () => {
    signedInAs(ME_HR);
    renderWithProviders(<AppRoutes />, { route: '/admin' });
    expect(await screen.findByText('You do not have access to this page')).toBeVisible();
  });

  it('placeholder areas say they are not available yet instead of showing mock data', async () => {
    signedInAs(ME_ANALYST);
    renderWithProviders(<AppRoutes />, { route: '/discrepancies' });
    expect(await screen.findByRole('heading', { name: 'Discrepancies', level: 1 })).toBeVisible();
    expect(screen.getByText('Not available yet')).toBeVisible();
  });

  it('redirects the earlier /users URL to Administration', async () => {
    signedInAs(ME_ADMIN);
    renderWithProviders(<AppRoutes />, { route: '/users' });
    expect(await screen.findByRole('heading', { name: 'Administration', level: 1 })).toBeVisible();
    expect(screen.getByRole('tab', { name: 'Users' })).toBeVisible();
  });
});

describe('Top navigation', () => {
  it('shows breadcrumbs with the current page marked', async () => {
    signedInAs(ME_ADMIN);
    renderWithProviders(<AppRoutes />, { route: '/cases' });
    const crumbs = await screen.findByRole('navigation', { name: 'Breadcrumb' });
    expect(within(crumbs).getByRole('link', { name: 'Dashboard' })).toHaveAttribute('href', '/');
    expect(within(crumbs).getByText('BGV Cases')).toHaveAttribute('aria-current', 'page');
  });

  it('breadcrumbsFor handles root, sections and unknown paths', () => {
    expect(breadcrumbsFor('/')).toEqual([{ label: 'Dashboard' }]);
    expect(breadcrumbsFor('/admin')).toEqual([{ label: 'Dashboard', to: '/' }, { label: 'Administration' }]);
    expect(breadcrumbsFor('/nope').at(-1)).toEqual({ label: 'Page not found' });
  });

  it('user menu shows identity and signs out', async () => {
    const spy = signedInAs(ME_ADMIN, { '/auth/logout': { status: 204 } });
    renderWithProviders(<AppRoutes />, { route: '/' });
    const trigger = await screen.findByRole('button', { name: 'Account menu for Synthetic Admin' });
    trigger.focus();
    await userEvent.keyboard('{Enter}');
    const menu = await screen.findByRole('menu');
    expect(within(menu).getByText('admin@demo.example.com')).toBeVisible();
    expect(within(menu).getByText('Demo Tenant (Synthetic)')).toBeVisible();
    await userEvent.click(within(menu).getByRole('menuitem', { name: 'Sign out' }));
    await waitFor(() =>
      expect(spy.mock.calls.some(([url, init]) => String(url).endsWith('/auth/logout') && init?.method === 'POST')).toBe(
        true,
      ),
    );
  });

  it('notifications area opens with an honest empty state', async () => {
    signedInAs(ME_ADMIN);
    renderWithProviders(<AppRoutes />, { route: '/' });
    await userEvent.click(await screen.findByRole('button', { name: 'Notifications' }));
    expect(await screen.findByText("You're all caught up")).toBeVisible();
  });

  it('mobile menu opens a navigation drawer', async () => {
    signedInAs(ME_ADMIN);
    renderWithProviders(<AppRoutes />, { route: '/' });
    await userEvent.click(await screen.findByRole('button', { name: 'Open navigation menu' }));
    const drawer = await screen.findByRole('dialog', { name: 'VerifyAI' });
    await userEvent.click(within(drawer).getByRole('link', { name: 'Reports' }));
    expect(await screen.findByRole('heading', { name: 'Reports', level: 1 })).toBeVisible();
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('shell has a skip link and no axe violations', async () => {
    signedInAs(ME_ADMIN);
    const { container } = renderWithProviders(<AppRoutes />, { route: '/candidates' });
    await screen.findByRole('heading', { name: 'Candidates', level: 1 });
    expect(screen.getByRole('link', { name: 'Skip to main content' })).toHaveAttribute('href', '#main');
    expect(await axeViolations(container)).toEqual([]);
  });
});
