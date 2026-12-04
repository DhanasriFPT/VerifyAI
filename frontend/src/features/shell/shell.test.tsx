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

// Grouped: Dashboard | BGV Management | Document Intelligence | Administration.
const ALL_NAV = [
  'Dashboard',
  'Candidates',
  'BGV Cases',
  'Human Review',
  'Reports',
  'AI Assistant',
  'Documents',
  'Discrepancies',
  'Reference Templates',
  'Users and Roles',
  'Assistant Guides',
  'Integrations',
  'Audit Trail',
];

async function navLabels() {
  const nav = await screen.findByRole('navigation', { name: 'Main navigation' });
  return within(nav)
    .getAllByRole('link')
    .map((l) => l.textContent?.replace(/Soon$/, '')); // planned modules carry a "Soon" tag
}

describe('Navigation by role', () => {
  it('defines the approved navigation items in order', () => {
    expect(NAV_ITEMS.map((n) => n.label)).toEqual(ALL_NAV);
  });

  it.each([
    ['ADMIN', ME_ADMIN, ALL_NAV],
    ['HR_RECRUITER', ME_HR, ['Dashboard', 'Candidates', 'BGV Cases', 'Reports']],
    [
      'BGV_ANALYST',
      ME_ANALYST,
      ['Dashboard', 'Candidates', 'BGV Cases', 'Human Review', 'Reports', 'AI Assistant', 'Documents', 'Discrepancies', 'Reference Templates'],
    ],
    ['AUDITOR', ME_AUDITOR, ['Dashboard', 'BGV Cases', 'Reports', 'Documents', 'Discrepancies', 'Reference Templates', 'Integrations', 'Audit Trail']],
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

  it('every navigation area is a real page (no placeholders left)', async () => {
    signedInAs(ME_ANALYST, {
      '/discrepancies': { status: 200, body: { summary: { total: 0, open: 0, follow_up: 0, resolved: 0, by_severity: {}, by_title: {} }, items: [] } },
    });
    renderWithProviders(<AppRoutes />, { route: '/discrepancies' });
    expect(await screen.findByRole('heading', { name: 'Discrepancies', level: 1 })).toBeVisible();
    expect(await screen.findByText('No findings need a decision')).toBeVisible();
    expect(screen.queryByText('Not available yet')).toBeNull();
  });

  it('opens Users and Roles from the earlier /admin URL', async () => {
    signedInAs(ME_ADMIN);
    renderWithProviders(<AppRoutes />, { route: '/admin' });
    expect(await screen.findByRole('heading', { name: 'Users and Roles', level: 1 })).toBeVisible();
  });

  it('sends auditors from /admin to the Audit Trail', async () => {
    signedInAs(ME_AUDITOR);
    renderWithProviders(<AppRoutes />, { route: '/admin' });
    expect(await screen.findByRole('heading', { name: 'Audit Trail', level: 1 })).toBeVisible();
  });

  it('groups the sidebar and can collapse it to icons with labels kept accessible', async () => {
    signedInAs(ME_ADMIN);
    renderWithProviders(<AppRoutes />, { route: '/' });
    const nav = await screen.findByRole('navigation', { name: 'Main navigation' });
    for (const group of ['BGV Management', 'Document Intelligence', 'Administration']) {
      expect(within(nav).getByRole('list', { name: group })).toBeVisible();
    }
    await userEvent.click(screen.getByRole('button', { name: 'Collapse sidebar' }));
    expect(within(nav).getByRole('link', { name: 'BGV Cases' })).toBeVisible();
    expect(within(nav).getByRole('link', { name: 'Documents' })).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: 'Expand sidebar' }));
  });

  it('Human Review shows the review queues instead of a placeholder', async () => {
    signedInAs(ME_ANALYST);
    renderWithProviders(<AppRoutes />, { route: '/reviews' });
    expect(await screen.findByRole('heading', { name: 'Human Review', level: 1 })).toBeVisible();
    expect(await screen.findByRole('tab', { name: /My queue/ })).toBeVisible();
    expect(screen.queryByText('Not available yet')).toBeNull();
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
    expect(breadcrumbsFor('/users')).toEqual([{ label: 'Dashboard', to: '/' }, { label: 'Users and Roles' }]);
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
