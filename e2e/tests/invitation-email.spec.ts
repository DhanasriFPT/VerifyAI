import { expect, test } from '@playwright/test';
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { resolve } from 'node:path';
import { BACKEND_DIR, DEMO } from '../env';
import { signIn } from '../helpers';

const MAILBOX = resolve(BACKEND_DIR, 'storage', 'dev-mailbox');

/** The newest message the backend's development email adapter wrote for this recipient. */
function capturedEmailFor(email: string) {
  const files = readdirSync(MAILBOX)
    .filter((f) => f.endsWith('.json'))
    .map((f) => resolve(MAILBOX, f))
    .sort((a, b) => statSync(b).mtimeMs - statSync(a).mtimeMs);
  for (const f of files) {
    const msg = JSON.parse(readFileSync(f, 'utf8'));
    if (msg.to === email) return { ...msg, file: f };
  }
  throw new Error(`the backend produced no invitation email for ${email}`);
}

test('HR invites a candidate; the backend sends the email; the candidate consents and enters the portal', async ({ browser }) => {
  const tag = Date.now().toString(36);
  const email = `e2e.invite.${tag}@synthetic-candidate.example.com`;
  const name = `Synthetic Invite ${tag}`;

  // --- HR: create candidate and case, send the invitation --------------------------------
  const hr = await (await browser.newContext()).newPage();
  await signIn(hr, DEMO.hrA);
  await hr.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Candidates' }).click();
  await hr.getByRole('link', { name: 'Create candidate' }).click();
  await hr.getByLabel(/Full name/).fill(name);
  await hr.getByLabel(/^Email/).fill(email);
  await hr.getByLabel(/Position/).fill('QA Engineer');
  await hr.getByRole('button', { name: 'Create candidate' }).click();
  await hr.getByRole('link', { name: 'Create BGV case' }).click();
  await hr.getByLabel(/Assigned analyst/).selectOption({ label: 'Demo Tenant A BGV Analyst' });
  await hr.getByRole('button', { name: 'Create case' }).click();
  const heading = hr.getByText(/^BGV-\d{4}-\d{5}$/).first();
  await expect(heading).toBeVisible();
  const reference = (await heading.textContent())!;
  await expect(hr.getByText('Email mode: DEVELOPMENT.', { exact: true })).toBeVisible();

  const invite = hr.waitForResponse((r) => r.url().endsWith('/invite') && r.request().method() === 'POST');
  await hr.getByRole('button', { name: 'Send invitation' }).click();
  const response = await invite;
  expect(response.status()).toBe(200);
  const body = await response.json();
  expect(body.status).toBe('INVITED');
  expect(body.invitation).toMatchObject({ state: 'SENT', delivery_mode: 'DEVELOPMENT', delivery_status: 'CAPTURED_DEV' });

  // Development mode is stated plainly; nothing claims the candidate's inbox received it.
  await expect(hr.getByText('Email mode: DEVELOPMENT', { exact: true })).toBeVisible();
  await expect(hr.getByText(/It was not delivered to/)).toBeVisible();
  await expect(hr.getByText('Invitation sent successfully')).toHaveCount(0);
  await expect(hr.getByText('Development mailbox only (not delivered)')).toBeVisible();

  // --- Confirm the backend actually produced the email -----------------------------------
  const mail = capturedEmailFor(email);
  expect(mail.subject).toBe('Action Required: Complete Your Preliminary Background Verification');
  expect(mail.body).toContain(`Hello ${name},`);
  expect(mail.body).toContain('Start Background Verification');
  expect(mail.body).not.toContain(reference); // no BGV details in the email
  expect(mail.delivered_to_recipient).toBe(false);
  expect(existsSync(mail.file.replace(/\.json$/, '.eml'))).toBe(true);
  const link: string = mail.body.match(/https?:\/\/\S+\/candidate\/invitation\/[A-Za-z0-9_-]+/)[0];
  const token = link.split('/').pop()!;

  // --- Candidate: open the link (separate browser, no staff session) ---------------------
  const candidate = await (await browser.newContext()).newPage();
  await candidate.goto(`/candidate/invitation/${token}`);
  await expect(candidate).toHaveURL(/\/candidate$/); // token removed from the address bar
  await expect(candidate.getByText('VerifyAI', { exact: false }).first()).toBeVisible();
  await expect(candidate.getByRole('heading', { name: 'Consent for preliminary background verification' })).toBeVisible();
  await expect(candidate.getByText(`Reference ${reference}`)).toBeVisible();

  await candidate.getByRole('checkbox', { name: /I consent to my information/ }).check();
  await candidate.getByRole('button', { name: 'I consent' }).click();
  await expect(candidate.getByRole('form', { name: 'Personal information' })).toBeVisible();

  // --- HR sees the candidate opened the link --------------------------------------------
  await hr.reload();
  await expect(hr.getByText('Opened by candidate')).toBeVisible();
  await hr.getByRole('tab', { name: 'Activity' }).click();
  await expect(hr.getByText('Candidate opened the invitation link')).toBeVisible();
});
