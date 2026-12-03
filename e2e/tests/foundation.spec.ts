import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { backendEnv, DEMO } from '../env';

const PASSWORD = backendEnv('VERIFYAI_SEED_PASSWORD');
const ANALYST_A = 'analyst@demo-a.example.com';
const ANALYST_B = 'analyst@demo-b.example.com';

async function signIn(page: Page, email: string, password = PASSWORD) {
  await page.goto('/login');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel(/^Password/).fill(password);
  await page.getByRole('button', { name: 'Sign in' }).click();
}

async function expectNoA11yViolations(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)).toEqual([]);
}

const mainNav = (page: Page) => page.getByRole('navigation', { name: 'Main navigation' });

function metricValue(page: Page, label: string) {
  return page.locator('dl').filter({ has: page.getByRole('term').filter({ hasText: new RegExp(`^${label}$`) }) }).locator('dd').first();
}

test.describe('Authentication', () => {
  test('protected pages redirect to sign-in; sign-in page is accessible', async ({ page }) => {
    await page.goto('/cases');
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByRole('heading', { name: 'Sign in to VerifyAI' })).toBeVisible();
    await expectNoA11yViolations(page); // includes real colour-contrast checks
  });

  test('sign-in form is fully keyboard operable', async ({ page }) => {
    await page.goto('/login');
    await expect(page.getByLabel('Email')).toBeVisible();
    await page.keyboard.press('Tab');
    await expect(page.getByLabel('Email')).toBeFocused();
    await page.keyboard.type(DEMO.hrA);
    await page.keyboard.press('Tab');
    await expect(page.getByLabel(/^Password/)).toBeFocused();
    await page.keyboard.type(PASSWORD);
    await page.keyboard.press('Enter');
    await expect(page.getByRole('heading', { name: 'Dashboard', level: 1 })).toBeVisible();
  });

  test('invalid credentials show a generic error', async ({ page }) => {
    await signIn(page, 'nobody@unknown.example.com', 'wrong-password-123');
    await expect(page.getByRole('alert')).toHaveText('Invalid email or password.');
  });

  test('sign out from the user menu ends the session server-side', async ({ page }) => {
    await signIn(page, DEMO.adminA);
    await page.getByRole('button', { name: /Account menu for/ }).click();
    const menu = page.getByRole('menu');
    await expect(menu).toContainText(DEMO.adminA);
    await menu.getByRole('menuitem', { name: 'Sign out' }).click();
    await expect(page).toHaveURL(/\/login$/);
    expect(await page.evaluate(async () => (await fetch('/api/v1/auth/me')).status)).toBe(401);
  });
});

test.describe('Dashboard', () => {
  test('admin sees all nine navigation items and the seven metrics from synthetic data', async ({ page }) => {
    await signIn(page, DEMO.adminA);
    await expect(page.getByRole('heading', { name: 'Dashboard', level: 1 })).toBeVisible();
    await expect(mainNav(page).getByRole('link')).toHaveText([
      'Dashboard', 'Candidates', 'BGV Cases', 'Documents', 'Preliminary Reviews',
      'Discrepancies', 'AI Assistant', 'Reports', 'Administration',
    ]); // prettier-ignore
    // Compare with the live API: other suites add synthetic cases, so counts are not fixed.
    const summary = await page.evaluate(async () => (await fetch('/api/v1/dashboard/summary')).json());
    const expected: Array<[string, string]> = [
      ['Total Cases', String(summary.total_cases)],
      ['Awaiting Consent', String(summary.awaiting_consent)],
      ['Awaiting Documents', String(summary.awaiting_documents)],
      ['AI Processing', String(summary.ai_processing)],
      ['Review Required', String(summary.review_required)],
      ['Ready for Human Verification', String(summary.ready_for_human_verification)],
      ['Completed Preliminary Reviews', String(summary.completed_preliminary_reviews)],
    ];
    expect(summary.total_cases).toBeGreaterThanOrEqual(12); // the synthetic seed alone has 12
    for (const [label, value] of expected) await expect(metricValue(page, label)).toHaveText(value);
    await expect(page.getByText('Preliminary AI-assisted review only')).toBeVisible();
    await expectNoA11yViolations(page);
  });

  test('analyst queues: assigned, unassigned (with Not started) and awaiting candidate', async ({ page }) => {
    await signIn(page, ANALYST_A);
    const mine = page.getByRole('table', { name: 'My queue' });
    await expect(mine).toContainText('Ravi Kapoor');
    await expect(mine).toContainText('Nikhil Verma');
    // Scoped to the seeded row: other e2e specs add their own cases to the shared dev database.
    await expect(mine.getByRole('row', { name: /Ravi Kapoor/ })).toContainText('Review required');

    await page.getByRole('tab', { name: /Unassigned/ }).click();
    const unassigned = page.getByRole('table', { name: 'Unassigned cases awaiting analyst review' });
    await expect(unassigned.getByRole('row', { name: /Vikram Joshi/ })).toContainText('Not started');
    await expect(unassigned).toContainText('Sneha Kulkarni');

    await page.getByRole('tab', { name: /Awaiting candidate/ }).click();
    await expect(page.getByRole('table', { name: 'Cases awaiting candidate clarification' })).toContainText('Aditya Bose');
    await expectNoA11yViolations(page);
  });

  test('queues and metrics are tenant-isolated', async ({ page }) => {
    await signIn(page, ANALYST_B);
    const mine = page.getByRole('table', { name: 'My queue' });
    await expect(mine).toContainText('Tara Menon');
    await expect(page.getByText('Ravi Kapoor')).toHaveCount(0);
  });
});

test.describe('Roles', () => {
  test('HR sees limited navigation, no analyst queues, and is blocked server-side', async ({ page }) => {
    await signIn(page, DEMO.hrA);
    await expect(mainNav(page).getByRole('link')).toHaveText(['Dashboard', 'Candidates', 'BGV Cases', 'Reports']);
    await expect(metricValue(page, 'Total Cases')).not.toHaveText('-');
    await expect(page.getByRole('heading', { name: 'Analyst queues' })).toHaveCount(0);
    await page.goto('/admin');
    await expect(page.getByText('You do not have access to this page')).toBeVisible();
    const statuses = await page.evaluate(async () =>
      Promise.all(['/api/v1/dashboard/queues', '/api/v1/users', '/api/v1/audit-logs'].map(async (u) => (await fetch(u)).status)),
    );
    expect(statuses).toEqual([403, 403, 403]);
  });

  test('auditor reaches the audit log through Administration and verifies integrity', async ({ page }) => {
    await signIn(page, DEMO.auditorA);
    await mainNav(page).getByRole('link', { name: 'Administration' }).click();
    await expect(page.getByRole('tab')).toHaveText(['Audit log']);
    await page.getByRole('button', { name: 'Verify integrity' }).click();
    await expect(page.getByText('The hash chain is intact.')).toBeVisible();
    await expectNoA11yViolations(page);
  });

  test('admin user list is limited to their own tenant', async ({ page }) => {
    await signIn(page, DEMO.adminA);
    await mainNav(page).getByRole('link', { name: 'Administration' }).click();
    const table = page.getByRole('table', { name: 'Users in your organization' });
    await expect(table).toContainText(DEMO.hrA);
    await expect(table).not.toContainText('demo-b.example.com');
  });
});

test.describe('Shell', () => {
  test('breadcrumbs, notifications and placeholder areas', async ({ page }) => {
    await signIn(page, ANALYST_A);
    await mainNav(page).getByRole('link', { name: 'Discrepancies' }).click();
    const crumbs = page.getByRole('navigation', { name: 'Breadcrumb' });
    await expect(crumbs.getByRole('link', { name: 'Dashboard' })).toBeVisible();
    await expect(crumbs.locator('[aria-current="page"]')).toHaveText('Discrepancies');
    await expect(page.getByText('Not available yet')).toBeVisible();

    await page.getByRole('button', { name: 'Notifications' }).click();
    await expect(page.getByText("You're all caught up")).toBeVisible();
    await page.keyboard.press('Escape');
    await expectNoA11yViolations(page);
  });

  test('phone width: no horizontal scroll, drawer navigation, focus returns to menu button', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await signIn(page, DEMO.adminA);
    await expect(page.getByRole('heading', { name: 'Dashboard', level: 1 })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);

    const menuButton = page.getByRole('button', { name: 'Open navigation menu' });
    await menuButton.click();
    const drawer = page.getByRole('dialog', { name: 'VerifyAI' });
    await expect(drawer).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(drawer).toHaveCount(0);
    await expect(menuButton).toBeFocused();

    await menuButton.click();
    await page.getByRole('dialog').getByRole('link', { name: 'Reports' }).click();
    await expect(page.getByRole('heading', { name: 'Reports', level: 1 })).toBeVisible();
    await expect(page.getByRole('dialog')).toHaveCount(0);
  });
});
