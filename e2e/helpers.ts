import AxeBuilder from '@axe-core/playwright';
import { expect, type Browser, type Page } from '@playwright/test';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { resolve } from 'node:path';
import { BACKEND_DIR, backendEnv, DEMO } from './env';

const PASSWORD = backendEnv('VERIFYAI_SEED_PASSWORD');
const MAILBOX = process.env.VERIFYAI_DEV_MAILBOX_DIR ?? resolve(BACKEND_DIR, 'storage', 'dev-mailbox');

export async function signIn(page: Page, email: string) {
  await page.goto('/login');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel(/^Password/).fill(PASSWORD);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('heading', { name: 'Dashboard', level: 1 })).toBeVisible();
}

export async function expectNoA11yViolations(page: Page) {
  // Scan from the top: an element briefly under the sticky top bar after a scroll is a
  // position artefact, not a page defect (focus scrolling is handled by scroll-padding-top).
  await page.evaluate(() => window.scrollTo(0, 0));
  const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)).toEqual([]);
}

export function latestTokenFor(email: string): string {
  const files = readdirSync(MAILBOX)
    .filter((f) => f.endsWith('.json'))
    .map((f) => resolve(MAILBOX, f))
    .sort((a, b) => statSync(b).mtimeMs - statSync(a).mtimeMs);
  for (const f of files) {
    const msg = JSON.parse(readFileSync(f, 'utf8'));
    if (msg.to === email) return msg.body.match(/\/candidate\/invitation\/([A-Za-z0-9_-]+)/)[1];
  }
  throw new Error(`no invitation for ${email}`);
}

/** HR creates a synthetic candidate and case (default evidence, Demo A analyst) and invites them. */
export async function invitedCase(browser: Browser, tag: string, name: string) {
  const hr = await (await browser.newContext()).newPage();
  await signIn(hr, DEMO.hrA);
  const email = `e2e.review.${tag}@synthetic-candidate.example.com`;
  await hr.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Candidates' }).click();
  await hr.getByRole('link', { name: 'Create candidate' }).click();
  await hr.getByLabel(/Full name/).fill(name);
  await hr.getByLabel(/^Email/).fill(email);
  await hr.getByLabel(/Position/).fill('QA Engineer');
  await hr.getByRole('button', { name: 'Create candidate' }).click();
  await hr.getByRole('link', { name: 'Create BGV case' }).click();
  await hr.getByLabel(/Assigned analyst/).selectOption({ label: 'Demo Tenant A BGV Analyst' });
  await hr.getByRole('button', { name: 'Create case' }).click();
  await expect(hr.getByText(/^BGV-\d{4}-\d{5}$/).first()).toBeVisible(); // case reference in the workspace header
  await hr.getByRole('button', { name: 'Send invitation' }).click();
  await expect(hr.getByText('Email mode: DEVELOPMENT', { exact: true })).toBeVisible();
  return { hr, caseUrl: hr.url(), token: latestTokenFor(email) };
}

export async function upload(page: Page, buttonLabel: string, name: string, buffer: Buffer, mimeType = 'application/pdf') {
  await page.locator(`input[type="file"][data-upload-for="${buttonLabel}"]`).setInputFiles({ name, mimeType, buffer });
}

/** The candidate consents, fills in the minimum information, uploads documents and submits. */
export async function candidateSubmits(browser: Browser, token: string, name: string, documents: Array<[string, string, Buffer]>) {
  const page = await (await browser.newContext()).newPage();
  await page.goto(`/candidate/invitation/${token}`);
  await page.getByRole('checkbox', { name: /I consent to my information/ }).check();
  await page.getByRole('button', { name: 'I consent' }).click();
  const personal = page.getByRole('form', { name: 'Personal information' });
  await personal.getByLabel(/Full name/).fill(name);
  await personal.getByLabel(/Date of birth/).fill('1995-04-12');
  await personal.getByLabel(/^Phone/).fill('+91 90000 00000');
  await personal.getByLabel(/Address line 1/).fill('1 Example Street');
  await personal.getByLabel(/^City/).fill('Bengaluru');
  await personal.getByLabel(/^State/).fill('Karnataka');
  await personal.getByLabel(/Postal code/).fill('560001');
  await personal.getByRole('button', { name: 'Save and continue' }).click();
  await page.getByRole('button', { name: 'Add employer' }).first().click();
  const emp = page.getByRole('form', { name: 'Add employer' });
  await emp.getByLabel(/^Employer/).fill('Example Systems Pvt Ltd');
  await emp.getByLabel(/Designation/).fill('Software Engineer');
  await emp.getByLabel(/Start date/).fill('2019-07-01');
  await emp.getByLabel(/End date/).fill('2023-06-30');
  await emp.getByRole('button', { name: 'Add employer' }).click();
  await page.getByRole('button', { name: 'Continue', exact: true }).click();
  await page.getByRole('button', { name: 'Add qualification' }).first().click();
  const edu = page.getByRole('form', { name: 'Add qualification' });
  await edu.getByLabel(/Institution/).fill('Example Institute of Technology');
  await edu.getByLabel(/^Degree/).fill('B.Tech');
  await edu.getByLabel(/Graduation year/).fill('2019');
  await edu.getByRole('button', { name: 'Add qualification' }).click();
  await page.getByRole('button', { name: 'Continue to documents' }).click();
  for (const [button, fileName, data] of documents) {
    await upload(page, button, fileName, data);
    await expect(page.getByText(fileName, { exact: true })).toBeVisible();
  }
  await page.getByRole('button', { name: 'Continue to review' }).click();
  await page.getByRole('button', { name: 'Submit for preliminary review' }).click();
  await expect(page.getByText(/your information has been submitted/)).toBeVisible();
  return page;
}

/**
 * Records an "approve" decision for every extracted value of a case through the API (the review UI
 * itself is covered by extraction-review.spec.ts). Uses the signed-in page's session and CSRF cookie.
 */
export async function approveAllExtractedValues(page: Page, caseId: string) {
  const csrf = (await page.context().cookies()).find((c) => c.name === 'verifyai_csrf')?.value ?? '';
  const api = (path: string) => `/api/v1/cases/${caseId}${path}`;
  const intel = await (await page.request.get(api('/intelligence'))).json();
  for (const doc of intel.documents) {
    const detail = await (await page.request.get(api(`/documents/${doc.document_id}/analysis`))).json();
    for (const f of detail.fields) {
      if (f.value === null || f.review_status !== 'PENDING') continue;
      const r = await page.request.post(api(`/fields/${f.id}/review`), {
        headers: { 'X-CSRF-Token': csrf },
        data: { action: 'APPROVE', expected_version: f.version },
      });
      expect(r.status()).toBe(200);
    }
  }
}

/** POST to the staff API with the signed-in page's session and CSRF cookie. */
export async function staffPost(page: Page, path: string, data?: unknown) {
  const csrf = (await page.context().cookies()).find((c) => c.name === 'verifyai_csrf')?.value ?? '';
  return page.request.post(`/api/v1${path}`, { headers: { 'X-CSRF-Token': csrf }, data });
}
