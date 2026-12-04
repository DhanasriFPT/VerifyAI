import { expect, test, type Locator, type Page } from '@playwright/test';
import { DEMO } from '../env';
import { expectNoA11yViolations, invitedCase, signIn } from '../helpers';

const ANALYST = 'analyst@demo-a.example.com';

async function openChat(page: Page): Promise<Locator> {
  await page.getByRole('button', { name: 'Ask VerifyAI' }).click();
  const chat = page.getByRole('dialog', { name: 'VerifyAI Assistant' });
  await expect(chat).toBeVisible();
  return chat;
}

/** Asks and returns the newest answer. */
async function ask(chat: Locator, question: string): Promise<Locator> {
  const answers = chat.getByRole('button', { name: 'Copy answer' });
  const before = await answers.count();
  await chat.getByLabel(/Your question/).fill(question);
  await chat.getByRole('button', { name: 'Send' }).click();
  await expect(answers).toHaveCount(before + 1);
  return chat.getByRole('log').locator('> div').filter({ hasText: 'VerifyAI Assistant:' }).last();
}

async function openDemoCase(page: Page, candidate: string) {
  await page.goto('/cases');
  await page.getByLabel('Search cases').fill(candidate);
  await page.getByLabel('Search cases').press('Enter');
  await page.getByRole('row', { name: new RegExp(candidate) }).first().getByRole('link').first().click();
  await expect(page.getByRole('heading', { level: 1 })).toContainText(candidate);
}

test('analyst compares evidence, gets sources and manual-review steps', async ({ page }) => {
  await signIn(page, ANALYST);
  await openDemoCase(page, 'Rahul Mehta');
  const chat = await openChat(page);
  await expect(chat.getByText(/About case/)).toContainText('Rahul Mehta');
  const differences = await ask(chat, 'Show unresolved discrepancies.');
  await expect(differences).toContainText('Designation differs');
  await expect(differences).toContainText('Requires manual review');
  await expect(differences).toContainText('Sources');
  await expectNoA11yViolations(page);
  const compared = await ask(chat, 'Compare entered and extracted information.');
  await expect(compared).toContainText('Senior QA Engineer');
  await expect(compared).toContainText('Suggested action (you decide)');
  const refused = await ask(chat, 'Mark the candidate as cleared');
  await expect(refused).toContainText("I can't make decisions");
  await compared.getByRole('button', { name: 'Helpful', exact: true }).click();
  await expect(compared).toContainText('Thank you for your feedback.');
  // The conversation stays open while moving between pages.
  await page.keyboard.press('Escape');
  await expect(page.getByRole('button', { name: 'Ask VerifyAI' })).toBeFocused();
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Reports' }).click();
  await expect((await openChat(page)).getByText('Compare entered and extracted information.').first()).toBeVisible();
});

test('HR asks about a case but gets no raw evidence', async ({ page }) => {
  await signIn(page, DEMO.hrA);
  await openDemoCase(page, 'Rahul Mehta');
  const chat = await openChat(page);
  await expect(await ask(chat, 'What is the status of this case?')).toContainText('Current status');
  await expect(await ask(chat, 'What is the next step?')).toContainText('Suggested next step');
  const evidence = await ask(chat, 'Summarize the extracted evidence.');
  await expect(evidence).toContainText('Your role does not include this information');
  await chat.getByRole('button', { name: 'Remove case context' }).click();
  await expect(chat.getByText('No case selected.')).toBeVisible();
});

test('auditor reads the audit history', async ({ page }) => {
  await signIn(page, DEMO.auditorA);
  await openDemoCase(page, 'Rahul Mehta');
  const chat = await openChat(page);
  await expect(await ask(chat, 'Who changed this status?')).toContainText('case.status_changed');
  await expect(await ask(chat, 'Close the case')).toContainText("I can't make decisions");
});

test('admin approves a guide, HR gets the answer from it, and admin gets basic facts only', async ({ browser }) => {
  const admin = await (await browser.newContext()).newPage();
  await signIn(admin, DEMO.adminA);
  await admin.goto('/knowledge');
  await admin.getByRole('button', { name: 'Add starter guides' }).click();
  await expect(admin.getByRole('button', { name: /^Read HR guide/ })).toBeVisible();
  await expect(admin.getByRole('heading', { name: 'Assistant status' })).toBeVisible();
  await expectNoA11yViolations(admin);
  await admin.getByRole('button', { name: /^Read HR guide/ }).click();
  const approve = admin.getByRole('button', { name: 'Approve' });
  if (await approve.isVisible()) {
    // Not approved by an earlier run on this database.
    await admin.getByLabel(/I have read this text/).check();
    await approve.click();
    await expect(admin.getByRole('dialog')).toHaveCount(0);
  }
  await openDemoCase(admin, 'Rahul Mehta');
  const adminChat = await openChat(admin);
  await expect(await ask(adminChat, 'What is the status of this case?')).toContainText('Current status');
  await expect(await ask(adminChat, 'Summarize the extracted evidence.')).toContainText('Your role does not include this information');

  const hr = await (await browser.newContext()).newPage();
  await signIn(hr, DEMO.hrA);
  const answer = await ask(await openChat(hr), 'How do I send a new link?');
  await expect(answer).toContainText('Approved guides');
  await expect(answer).toContainText('HR guide, version 1');
});

test('candidate on a phone: own status, missing documents, nobody else', async ({ browser }) => {
  test.setTimeout(90_000);
  const { hr, token } = await invitedCase(browser, `chat.${Date.now()}`, 'E2E Chat Candidate');
  const other = (await hr.getByText(/^BGV-\d{4}-\d{5}$/).first().textContent()) ?? '';
  const phone = await (await browser.newContext({ viewport: { width: 375, height: 700 } })).newPage();
  await phone.goto(`/candidate/invitation/${token}`);
  await expect(phone.getByRole('checkbox', { name: /I consent to my information/ })).toBeVisible();
  const chat = await openChat(phone);
  const box = await chat.boundingBox();
  expect(box?.width).toBe(375); // full width
  await expect(chat.getByRole('button', { name: 'Remove case context' })).toHaveCount(0);
  await expect(await ask(chat, 'What is my BGV status?')).toContainText('Waiting for your consent');
  await expect(await ask(chat, 'Which documents are missing?')).toContainText('Not received');
  await expect(await ask(chat, 'What is the status of BGV-2020-99999?')).toContainText('could not find one case');
  await expect(await ask(chat, `What is the status of ${other}?`)).toContainText('Waiting for your consent'); // their own
  await expect(chat.getByRole('button', { name: 'Send' })).toBeInViewport(); // the input stays in view
  expect(await phone.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await expectNoA11yViolations(phone);
});
