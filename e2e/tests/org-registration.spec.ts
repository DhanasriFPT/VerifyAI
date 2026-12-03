import { expect, test, type Page } from '@playwright/test';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { resolve } from 'node:path';
import { BACKEND_DIR } from '../env';
import { expectNoA11yViolations } from '../helpers';

const MAILBOX = resolve(BACKEND_DIR, 'storage', 'dev-mailbox');
const PASSWORD = 'E2E-Synthetic-Pass-2026';
const mainNav = (page: Page) => page.getByRole('navigation', { name: 'Main navigation' });

/** Latest staff link (activation or reset) captured in the development mailbox for `email`. */
function latestLinkFor(email: string, path: '/activate-account' | '/reset-password'): string {
  const files = readdirSync(MAILBOX)
    .filter((f) => f.endsWith('.json'))
    .map((f) => resolve(MAILBOX, f))
    .sort((a, b) => statSync(b).mtimeMs - statSync(a).mtimeMs);
  for (const f of files) {
    const msg = JSON.parse(readFileSync(f, 'utf8'));
    const match = msg.to === email && msg.body.match(new RegExp(`https?://[^\\s]+${path}#token=[A-Za-z0-9_-]+`));
    if (match) return new URL(match[0]).pathname + new URL(match[0]).hash;
  }
  throw new Error(`no ${path} link for ${email}`);
}

test.describe('Organization registration and staff access', () => {
  test('register an organization, invite HR, activate, sign in with HR access only', async ({ browser }) => {
    const tag = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
    const domain = `e2e-${tag}.example.com`;
    const hrEmail = `hr.${tag}@${domain}`;

    // 1. Self-registration: the registering user becomes the organization's administrator.
    const admin = await (await browser.newContext()).newPage();
    await admin.goto('/login');
    await admin.getByRole('link', { name: 'Register your organization' }).click();
    await expect(admin.getByRole('heading', { name: 'Register your organization' })).toBeVisible();
    await expectNoA11yViolations(admin);
    await admin.getByLabel(/Organization name/).fill(`E2E Synthetic Org ${tag}`);
    await admin.getByLabel(/Company domain/).fill(domain);
    await admin.getByLabel(/Your full name/).fill('E2E Synthetic Admin');
    await admin.getByLabel(/Work email/).fill(`admin.${tag}@${domain}`);
    await admin.getByLabel(/^Password/).fill(PASSWORD);
    await admin.getByLabel(/Confirm password/).fill(PASSWORD);
    await admin.getByRole('button', { name: 'Register organization' }).click();
    await expect(admin.getByRole('heading', { name: 'Administration', level: 1 })).toBeVisible();

    // 2. The admin invites an HR user (development mailbox: not delivered, and the UI says so).
    await admin.getByRole('button', { name: 'Invite user' }).click();
    const dialog = admin.getByRole('dialog', { name: 'Invite a user' });
    await dialog.getByLabel(/Work email/).fill(hrEmail);
    await dialog.getByLabel(/Full name/).fill('E2E Synthetic HR');
    await expect(dialog.getByLabel(/Role/)).toHaveValue('HR_RECRUITER');
    await dialog.getByRole('button', { name: 'Send invitation' }).click();
    await expect(admin.getByText(/Email mode: DEVELOPMENT/)).toBeVisible();
    const table = admin.getByRole('table', { name: 'Users in your organization' });
    await expect(table.getByRole('row').filter({ hasText: hrEmail })).toContainText('Invitation pending');
    await expectNoA11yViolations(admin);

    // 3. The HR user activates the account from the emailed link and creates a password.
    const hr = await (await browser.newContext()).newPage();
    await hr.goto(latestLinkFor(hrEmail, '/activate-account'));
    await expect(hr.getByRole('heading', { name: 'Activate your account' })).toBeVisible();
    await expect(hr).not.toHaveURL(/token=/); // the token is removed from the address bar
    await hr.getByLabel(/^New password/).fill(PASSWORD);
    await hr.getByLabel(/Confirm new password/).fill(PASSWORD);
    await hr.getByRole('button', { name: 'Activate account' }).click();
    await expect(hr.getByText(/is active. Sign in to continue./)).toBeVisible();

    // 4. Sign in: HR sees candidates and cases, but not Administration.
    await hr.getByLabel('Email').fill(hrEmail);
    await hr.getByLabel(/^Password/).fill(PASSWORD);
    await hr.getByRole('button', { name: 'Sign in' }).click();
    await expect(hr.getByRole('heading', { name: 'Dashboard', level: 1 })).toBeVisible();
    await expect(mainNav(hr).getByRole('link', { name: 'BGV Cases' })).toBeVisible();
    await expect(mainNav(hr).getByRole('link', { name: 'Administration' })).toHaveCount(0);
    await hr.goto('/admin');
    await expect(hr.getByText('You do not have access to this page')).toBeVisible();
    expect(await hr.evaluate(async () => (await fetch('/api/v1/users')).status)).toBe(403);

    // 5. The used activation link cannot be reused.
    const again = await (await browser.newContext()).newPage();
    await again.goto(latestLinkFor(hrEmail, '/activate-account'));
    await again.getByLabel(/^New password/).fill('Another-E2E-Pass-2026');
    await again.getByLabel(/Confirm new password/).fill('Another-E2E-Pass-2026');
    await again.getByRole('button', { name: 'Activate account' }).click();
    await expect(again.getByRole('alert')).toContainText('This link has already been used.');
  });

  test('forgot password sends a reset link that changes the password once', async ({ browser }) => {
    const tag = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
    const domain = `e2e-reset-${tag}.example.com`;
    const email = `admin.${tag}@${domain}`;
    const page = await (await browser.newContext()).newPage();
    // Register through the API (the UI flow is covered above), then sign out.
    await page.goto('/login');
    const status = await page.evaluate(
      async (body) =>
        (await fetch('/api/v1/auth/register-organization', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        })).status,
      { organization_name: `E2E Reset Org ${tag}`, company_domain: domain, admin_name: 'E2E Admin', work_email: email, password: PASSWORD },
    );
    expect(status).toBe(201);

    const anon = await (await browser.newContext()).newPage();
    await anon.goto('/login');
    await anon.getByRole('link', { name: 'Forgot password?' }).click();
    await anon.getByLabel('Email').fill(email);
    await anon.getByRole('button', { name: 'Send reset link' }).click();
    await expect(anon.getByText('Check your email')).toBeVisible();
    await expectNoA11yViolations(anon);

    const NEW = 'E2E-Reset-Pass-2026-New';
    await anon.goto(latestLinkFor(email, '/reset-password'));
    await anon.getByLabel(/^New password/).fill(NEW);
    await anon.getByLabel(/Confirm new password/).fill(NEW);
    await anon.getByRole('button', { name: 'Change password' }).click();
    await expect(anon.getByText('Your password has been changed. Sign in with the new password.')).toBeVisible();
    await anon.getByLabel('Email').fill(email);
    await anon.getByLabel(/^Password/).fill(NEW);
    await anon.getByRole('button', { name: 'Sign in' }).click();
    await expect(anon.getByRole('heading', { name: 'Dashboard', level: 1 })).toBeVisible();
  });
});
