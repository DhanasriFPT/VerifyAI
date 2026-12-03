import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Browser, type Page } from '@playwright/test';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { resolve } from 'node:path';
import { BACKEND_DIR, backendEnv, DEMO } from '../env';

const PASSWORD = backendEnv('VERIFYAI_SEED_PASSWORD');
const MAILBOX = resolve(BACKEND_DIR, 'storage', 'dev-mailbox');

/** Synthetic one-page PDF (no real document). */
function syntheticPdf(text: string): Buffer {
  const body = `BT /F1 12 Tf 72 720 Td (${text}) Tj ET`;
  return Buffer.from(
    '%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n' +
      '3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R>>endobj\n' +
      `4 0 obj<</Length ${body.length}>>stream\n${body}\nendstream endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n`,
  );
}
const PNG_HEADER = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 0, 0x49, 0x45, 0x4e, 0x44]);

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

function latestTokenFor(email: string): string {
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

/** HR creates a synthetic candidate and case (default evidence) and sends the invitation. */
async function invitedCase(browser: Browser, tag: string) {
  const hr = await browser.newPage();
  await signIn(hr, DEMO.hrA);
  const email = `e2e.portal.${tag}@synthetic-candidate.example.com`;
  await hr.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Candidates' }).click();
  await hr.getByRole('link', { name: 'Create candidate' }).click();
  await hr.getByLabel(/Full name/).fill(`Synthetic Portal ${tag}`);
  await hr.getByLabel(/^Email/).fill(email);
  await hr.getByLabel(/Position/).fill('QA Engineer');
  await hr.getByRole('button', { name: 'Create candidate' }).click();
  await hr.getByRole('link', { name: 'Create BGV case' }).click();
  await hr.getByLabel(/Assigned analyst/).selectOption({ label: 'Demo Tenant A BGV Analyst' });
  await hr.getByRole('button', { name: 'Create case' }).click();
  const heading = hr.getByText(/^BGV-\d{4}-\d{5}$/).first();
  await expect(heading).toBeVisible();
  await hr.getByRole('button', { name: 'Send invitation' }).click();
  await expect(hr.getByText('Email mode: DEVELOPMENT', { exact: true })).toBeVisible();
  return { hr, caseUrl: hr.url(), reference: (await heading.textContent())!, token: latestTokenFor(email) };
}

async function upload(page: Page, buttonLabel: string, name: string, buffer: Buffer, mimeType = 'application/pdf') {
  await page.locator(`input[type="file"][data-upload-for="${buttonLabel}"]`).setInputFiles({ name, mimeType, buffer });
}

test('candidate journey: invitation -> consent -> information -> documents -> submission', async ({ browser }) => {
  const tag = Date.now().toString(36);
  const { hr, caseUrl, reference, token } = await invitedCase(browser, tag);

  // --- Candidate (separate browser context: no staff session) ----------------------------
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  await page.goto(`/candidate/invitation/${token}`);
  await expect(page).toHaveURL(/\/candidate$/); // token removed from the address bar
  await expect(page.getByText(`Reference ${reference}`)).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Consent for preliminary background verification' })).toBeVisible();
  await expect(page.getByText(/never ask for passwords, one-time passwords/)).toBeVisible();
  await expectNoA11yViolations(page);

  // Single use: opening the link again in another browser fails.
  const other = await (await browser.newContext()).newPage();
  await other.goto(`/candidate/invitation/${token}`);
  await expect(other.getByText('This link has already been used', { exact: false })).toBeVisible();

  await page.getByRole('checkbox', { name: /I consent to my information/ }).check();
  await page.getByRole('button', { name: 'I consent' }).click();

  // Personal information.
  const personal = page.getByRole('form', { name: 'Personal information' });
  await expect(personal).toBeVisible();
  await expect(page.getByText('Never share passwords or OTPs')).toBeVisible();
  await expect(page.getByLabel(/password|otp|\bpin\b/i)).toHaveCount(0); // no credential fields anywhere
  await expectNoA11yViolations(page);
  await personal.getByLabel(/Full name/).fill(`Synthetic Portal ${tag}`);
  await personal.getByLabel(/Date of birth/).fill('1995-04-12');
  await personal.getByLabel(/^Phone/).fill('+91 90000 00000');
  await personal.getByLabel(/Address line 1/).fill('1 Example Street');
  await personal.getByLabel(/^City/).fill('Bengaluru');
  await personal.getByLabel(/^State/).fill('Karnataka');
  await personal.getByLabel(/Postal code/).fill('560001');
  await personal.getByLabel(/UAN/).fill('100200300400');
  await personal.getByRole('button', { name: 'Save and continue' }).click();

  // Employment (two employers).
  await expect(page.getByRole('heading', { name: 'Employment history' })).toBeVisible();
  for (const [employer, start, end] of [
    ['Example Systems Pvt Ltd', '2019-07-01', '2023-06-30'],
    ['Second Example Ltd', '2023-08-01', ''],
  ] as const) {
    await page.getByRole('button', { name: 'Add employer' }).first().click();
    const form = page.getByRole('form', { name: 'Add employer' });
    await form.getByLabel(/^Employer/).fill(employer);
    await form.getByLabel(/Employee ID/).fill('EX-1001');
    await form.getByLabel(/Designation/).fill('Software Engineer');
    await form.getByLabel(/Start date/).fill(start);
    if (end) await form.getByLabel(/End date/).fill(end);
    else await form.getByLabel('I currently work here').check();
    await form.getByRole('button', { name: 'Add employer' }).click();
    await expect(page.getByRole('list', { name: 'Employers' }).getByText(new RegExp(employer))).toBeVisible();
  }
  await page.getByRole('button', { name: 'Continue', exact: true }).click();

  // Education.
  await page.getByRole('button', { name: 'Add qualification' }).first().click();
  const edu = page.getByRole('form', { name: 'Add qualification' });
  await edu.getByLabel(/Institution/).fill('Example Institute of Technology');
  await edu.getByLabel(/^University/).fill('Example University');
  await edu.getByLabel(/^Degree/).fill('B.Tech');
  await edu.getByLabel(/Specialization/).fill('Computer Science');
  await edu.getByLabel(/Registration number/).fill('EIT/2015/0042');
  await edu.getByLabel(/Graduation year/).fill('2019');
  await edu.getByRole('button', { name: 'Add qualification' }).click();
  await page.getByRole('button', { name: 'Continue to documents' }).click();

  // Documents.
  await expect(page.getByRole('heading', { name: 'Required documents' })).toBeVisible();
  await expectNoA11yViolations(page);
  // Server-side signature check: PNG bytes named .pdf are refused.
  await upload(page, 'Upload identity document', 'renamed.pdf', PNG_HEADER);
  await expect(page.getByText(/do not match a PDF, PNG or JPEG/)).toBeVisible();
  await upload(page, 'Upload identity document', 'synthetic-id.pdf', syntheticPdf('Synthetic identity'));
  await expect(page.getByText('synthetic-id.pdf', { exact: true })).toBeVisible();
  await page.getByLabel('Related employer').first().selectOption({ label: 'Example Systems Pvt Ltd' });
  await upload(page, 'Upload experience letter', 'experience.pdf', syntheticPdf('Synthetic experience letter'));
  await expect(page.getByText('experience.pdf', { exact: true })).toBeVisible();
  await upload(page, 'Upload degree certificate', 'degree.pdf', syntheticPdf('Synthetic degree'));
  await expect(page.getByText('degree.pdf', { exact: true })).toBeVisible();
  // Replace a file: a new version is stored and the original kept.
  await upload(page, 'Replace degree.pdf', 'degree-clear-scan.pdf', syntheticPdf('Synthetic degree v2'));
  await expect(page.getByText(/Version 2/)).toBeVisible();

  await page.getByRole('button', { name: 'Continue to review' }).click();
  await expect(page.getByRole('list', { name: 'Submission checklist' })).toBeVisible();
  await page.getByRole('button', { name: 'Submit for preliminary review' }).click();
  await expect(page.getByText(/your information has been submitted/)).toBeVisible();
  await expect(page.getByText(/This is not a hiring decision/)).toBeVisible();
  await expectNoA11yViolations(page);

  // --- HR sees consent and document metadata, but cannot download --------------------------
  await hr.goto(`${caseUrl}?tab=details`);
  await expect(hr.getByText('Consent given').first()).toBeVisible();
  await hr.getByRole('tab', { name: /Documents/ }).click();
  const hrDocs = hr.getByRole('list', { name: 'Candidate documents' });
  await expect(hrDocs.getByText(/Identity document/).first()).toBeVisible();
  await expect(hrDocs.getByRole('link')).toHaveCount(0);
  await expect(hrDocs.getByRole('button', { name: /Preview/ })).toHaveCount(0);
  await hr.getByRole('tab', { name: 'Activity' }).click();
  const timeline = hr.getByRole('list', { name: 'Case activity' });
  for (const entry of ['Consent given', 'Candidate submitted information and documents', 'File not accepted']) {
    await expect(timeline.getByText(entry).first()).toBeVisible();
  }

  // --- Analyst downloads the original file (access is logged) -------------------------------
  const analyst = await (await browser.newContext()).newPage();
  await signIn(analyst, 'analyst@demo-a.example.com');
  await analyst.goto(`${caseUrl}?tab=details`);
  await expect(analyst.getByText('XXXXXXXX0400')).toBeVisible(); // UAN masked
  await expect(analyst.locator('body')).not.toContainText('100200300400');
  await analyst.getByRole('tab', { name: /Documents/ }).click();
  await analyst.getByRole('button', { name: 'Version history for Identity document' }).click();
  const link = analyst.getByRole('dialog', { name: 'History: Identity document' }).getByRole('link', { name: /Download version/ }).first();
  const response = await analyst.request.get((await link.getAttribute('href'))!);
  expect(response.status()).toBe(200);
  expect((await response.body()).equals(syntheticPdf('Synthetic identity'))).toBe(true);
  expect(response.headers()['content-disposition']).toContain('attachment');
  await expectNoA11yViolations(analyst);
});

test('candidate can withdraw consent; collection stops and staff see it', async ({ browser }) => {
  const tag = `w${Date.now().toString(36)}`;
  const { hr, caseUrl, token } = await invitedCase(browser, tag);
  const page = await (await browser.newContext()).newPage();
  await page.goto(`/candidate/invitation/${token}`);
  await page.getByRole('checkbox', { name: /I consent to my information/ }).check();
  await page.getByRole('button', { name: 'I consent' }).click();
  await expect(page.getByRole('form', { name: 'Personal information' })).toBeVisible();

  await page.getByRole('button', { name: 'Withdraw consent' }).click();
  const dialog = page.getByRole('dialog', { name: 'Withdraw your consent?' });
  await dialog.getByRole('button', { name: 'Withdraw consent' }).click();
  await expect(page.getByText('You have withdrawn your consent')).toBeVisible();
  await expect(page.getByRole('form', { name: 'Personal information' })).toHaveCount(0);

  await hr.goto(`${caseUrl}?tab=details`);
  await expect(hr.getByText('Consent withdrawn').first()).toBeVisible();
});
