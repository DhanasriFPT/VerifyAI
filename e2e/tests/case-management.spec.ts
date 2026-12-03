import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { resolve } from 'node:path';
import { BACKEND_DIR, backendEnv, DEMO } from '../env';

const PASSWORD = backendEnv('VERIFYAI_SEED_PASSWORD');
const MAILBOX = resolve(BACKEND_DIR, 'storage', 'dev-mailbox');

async function signIn(page: Page, email: string) {
  await page.goto('/login');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel(/^Password/).fill(PASSWORD);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('heading', { name: 'Dashboard', level: 1 })).toBeVisible();
}

async function expectNoA11yViolations(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)).toEqual([]);
}

function latestMailFor(email: string): { to: string; subject: string; body: string } | undefined {
  const files = readdirSync(MAILBOX)
    .filter((f) => f.endsWith('.json'))
    .map((f) => resolve(MAILBOX, f))
    .sort((a, b) => statSync(b).mtimeMs - statSync(a).mtimeMs);
  for (const f of files) {
    const msg = JSON.parse(readFileSync(f, 'utf8'));
    if (msg.to === email) return msg;
  }
  return undefined;
}

/** Creates a synthetic candidate through the UI and returns to their details page. */
async function createCandidate(page: Page, tag: string) {
  const email = `e2e.${tag}@synthetic-candidate.example.com`;
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Candidates' }).click();
  await page.getByRole('link', { name: 'Create candidate' }).click();
  await page.getByLabel(/Full name/).fill(`Synthetic E2E ${tag}`);
  await page.getByLabel(/^Email/).fill(email);
  await page.getByLabel(/Phone/).fill('+91 90000 00000');
  await page.getByLabel(/Position/).fill('QA Engineer');
  await page.getByLabel(/Department/).fill('Quality Engineering');
  await page.getByLabel(/Location/).fill('Bengaluru');
  await page.getByLabel(/Expected joining date/).fill('2027-02-01');
  await page.getByRole('button', { name: 'Create candidate' }).click();
  await expect(page.getByRole('heading', { name: `Synthetic E2E ${tag}`, level: 1 })).toBeVisible();
  return email;
}

test('HR flow: candidate -> case -> evidence -> analyst -> invitation, with activity timeline', async ({ page }) => {
  const tag = Date.now().toString(36);
  await signIn(page, DEMO.hrA);
  const email = await createCandidate(page, tag);
  await expect(page.getByText(/^CAND-\d{5}$/).first()).toBeVisible();
  await expectNoA11yViolations(page);

  // Create BGV case from the candidate record.
  await page.getByRole('link', { name: 'Create BGV case' }).click();
  await expect(page.getByRole('heading', { name: 'Create BGV case', level: 1 })).toBeVisible();
  await page.getByRole('checkbox', { name: 'Payslip' }).check();
  await page.getByRole('checkbox', { name: 'Candidate-provided UAN/EPFO evidence' }).check();
  await page.getByLabel(/Assigned analyst/).selectOption({ label: 'Demo Tenant A BGV Analyst' });
  await expect(page.getByLabel(/Assigned HR/)).toHaveValue(/.+/);
  await expectNoA11yViolations(page);
  await page.getByRole('button', { name: 'Create case' }).click();

  // Draft case details.
  const heading = page.getByText(/^BGV-\d{4}-\d{5}$/).first();
  await expect(heading).toBeVisible();
  const reference = (await heading.textContent())!;
  await expect(page.getByText('Draft', { exact: true }).first()).toBeVisible();
  // A new case opens on Case Details.
  await expect(page.getByRole('tab', { name: 'Case Details' })).toHaveAttribute('aria-selected', 'true');
  const evidence = page.getByRole('region', { name: 'Review requirements' });
  for (const label of ['Identity document', 'Experience letter', 'Payslip', 'Degree certificate', 'Candidate-provided UAN/EPFO evidence']) {
    await expect(evidence).toContainText(label);
  }
  await expect(page.getByText('Demo Tenant A BGV Analyst').first()).toBeVisible();

  // Send the invitation.
  await page.getByRole('button', { name: 'Send invitation' }).click();
  await expect(page.getByText('Email mode: DEVELOPMENT', { exact: true })).toBeVisible();
  await expect(page.getByText('Invited', { exact: true }).first()).toBeVisible();
  await expect(page.getByText('Sent, awaiting candidate')).toBeVisible();
  await page.getByRole('tab', { name: 'Activity' }).click();
  const timeline = page.getByRole('list', { name: 'Case activity' });
  for (const entry of ['Invitation email sent (development mailbox)', 'Status changed: Draft → Invited', 'Assignment updated', 'Required evidence updated', 'Case created']) {
    await expect(timeline.getByText(entry)).toBeVisible();
  }
  await expectNoA11yViolations(page);

  // The dev mailbox received a single-use link for the candidate (token never shown in the UI).
  const mail = latestMailFor(email);
  expect(mail?.subject).toBe('Action Required: Complete Your Preliminary Background Verification');
  expect(mail?.body).not.toContain(reference); // no BGV details in the email
  expect(mail?.body).toMatch(/\/candidate\/invitation\/[A-Za-z0-9_-]{40,}/);
  const token = mail!.body.match(/invitation\/([A-Za-z0-9_-]+)/)![1]!;
  await expect(page.locator('body')).not.toContainText(token);

  // The case appears in the list filtered by status.
  await page.getByRole('link', { name: 'BGV Cases' }).first().click();
  await page.getByLabel('Status').selectOption('INVITED');
  await expect(page.getByRole('table', { name: 'BGV cases' }).getByRole('link', { name: reference })).toBeVisible();
});

test('HR cancels a case with a reason; it becomes read-only', async ({ page }) => {
  const tag = `c${Date.now().toString(36)}`;
  await signIn(page, DEMO.hrA);
  await createCandidate(page, tag);
  await page.getByRole('link', { name: 'Create BGV case' }).click();
  await page.getByRole('button', { name: 'Create case' }).click();
  await expect(page.getByText(/^BGV-\d{4}-\d{5}$/).first()).toBeVisible();

  await page.getByRole('button', { name: 'More case actions' }).click();
  await page.getByRole('menuitem', { name: 'Cancel case' }).click();
  const dialog = page.getByRole('dialog', { name: /Cancel case BGV-/ });
  await dialog.getByLabel(/Reason/).fill('Synthetic test: position withdrawn');
  await dialog.getByRole('button', { name: 'Cancel case' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText('Cancelled', { exact: true }).first()).toBeVisible();
  await expect(page.getByText('Synthetic test: position withdrawn').first()).toBeVisible();
  await expect(page.getByRole('button', { name: /Send invitation|More case actions/ })).toHaveCount(0);
  await page.getByRole('tab', { name: 'Activity' }).click();
  await expect(page.getByRole('list', { name: 'Case activity' }).getByText('Case cancelled')).toBeVisible();
});

test('analysts see cases read-only; other tenants cannot open them', async ({ browser }) => {
  const hr = await browser.newPage();
  await signIn(hr, DEMO.hrA);
  await hr.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'BGV Cases' }).click();
  await hr.getByRole('table', { name: 'BGV cases' }).getByRole('link').first().click();
  await expect(hr.getByText(/^BGV-\d{4}-\d{5}$/).first()).toBeVisible();
  const caseUrl = hr.url();

  const analyst = await browser.newPage();
  await signIn(analyst, 'analyst@demo-a.example.com');
  await analyst.goto(caseUrl);
  await expect(analyst.getByText(/^BGV-\d{4}-\d{5}$/).first()).toBeVisible();
  await expect(analyst.getByRole('button', { name: /invitation|More case actions|Reassign|Cancel case|Edit evidence/ })).toHaveCount(0);
  await expect(analyst.getByRole('link', { name: 'Create BGV case' })).toHaveCount(0);

  const otherTenant = await browser.newPage();
  await signIn(otherTenant, DEMO.adminB);
  await otherTenant.goto(caseUrl);
  await expect(otherTenant.getByText('Case unavailable')).toBeVisible();
});
