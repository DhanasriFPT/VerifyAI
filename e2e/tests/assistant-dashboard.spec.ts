import { expect, test, type Page } from '@playwright/test';
import { DEMO } from '../env';
import { expectNoA11yViolations, signIn } from '../helpers';

const ANALYST = 'analyst@demo-a.example.com';

async function openDemoCase(page: Page, candidate: string) {
  await page.goto('/cases');
  await page.getByLabel('Search cases').fill(candidate);
  await page.getByLabel('Search cases').press('Enter');
  await page.getByRole('row', { name: new RegExp(candidate) }).first().getByRole('link').first().click();
  await expect(page.getByRole('heading', { level: 1 })).toContainText(candidate);
}

test('final dashboard shows every metric and panel, accessibly', async ({ page }) => {
  await signIn(page, ANALYST);
  for (const label of [
    'Total Cases', 'Awaiting Consent', 'Awaiting Documents', 'AI Processing', 'Extraction Review',
    'Review Required', 'Clarification Pending', 'Ready for Human Verification', 'Completed Preliminary Reviews',
  ]) {
    await expect(page.getByText(label, { exact: true })).toBeVisible();
  }
  for (const panel of ['Analyst queues', 'Recent cases', 'Open discrepancies', 'Document quality issues', 'Processing status']) {
    await expect(page.getByRole('heading', { name: panel })).toBeVisible();
  }
  await expectNoA11yViolations(page); // includes WCAG AA colour contrast
});

test('demo Candidate A and B: synthetic documents and expected outcomes', async ({ page }) => {
  await signIn(page, ANALYST);
  // Candidate A and B of the requirements document (created by `seed-demo-scenarios`).
  await openDemoCase(page, 'Ananya Rao');
  await expect(page.getByText('No mismatch detected').first()).toBeVisible();

  await openDemoCase(page, 'Rahul Mehta');
  await expect(page.getByText('Review required').first()).toBeVisible();
  await page.getByRole('tab', { name: /^Discrepancies/ }).click();
  const discrepancies = page.getByRole('list', { name: 'Discrepancies' });
  for (const title of ['Designation differs', 'Employment start date differs', 'Employment end date differs']) {
    await expect(discrepancies.getByRole('article', { name: title })).toBeVisible();
  }
  // Every demo document states that it is synthetic.
  await page.getByRole('tab', { name: /^Documents/ }).click();
  await page.getByRole('button', { name: 'AI extraction for Experience letter' }).click();
  await page.getByRole('link', { name: 'Open extraction review for Experience letter' }).click();
  await page.getByRole('tab', { name: /Extracted text/ }).click();
  await expect(page.getByText('DEMO / SYNTHETIC DOCUMENT').first()).toBeVisible();
});

test('case assistant answers with evidence, refuses hiring questions and is case-scoped', async ({ browser }) => {
  test.setTimeout(90_000);
  const analyst = await (await browser.newContext()).newPage();
  await signIn(analyst, ANALYST);
  await analyst.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'AI Assistant' }).click();
  await analyst.getByLabel('Search your cases').fill('Rahul Mehta');
  await analyst.getByRole('button', { name: 'Search' }).click();
  const rahul = analyst.getByRole('list', { name: 'Cases you can ask about' }).getByRole('listitem').filter({ hasText: 'Rahul Mehta' });
  await expect(rahul).toHaveCount(1);
  await rahul.getByRole('link', { name: /^Ask about / }).click();
  await expect(analyst.getByRole('heading', { name: 'Case assistant', level: 1 })).toBeVisible();
  const caseUrl = analyst.url().replace(/\/assistant$/, '');
  // Answers are stored, so earlier runs leave history on this shared case. Wait for the history
  // to load, then assert on the one new answer each question adds (the newest is listed first).
  await expect(analyst.getByText('No questions yet').or(analyst.getByRole('article').first())).toBeVisible();
  const ask = async (question: string, send: () => Promise<void>) => {
    const answers = analyst.getByRole('article', { name: `Answer: ${question}` });
    const before = await answers.count();
    await send();
    await expect(answers).toHaveCount(before + 1);
    return answers.first();
  };

  let answer = await ask('Show employment date mismatches.', () =>
    analyst.getByRole('button', { name: 'Show employment date mismatches.' }).click(),
  );
  await expect(answer.getByText('Employment date differences found by the comparison rules:')).toBeVisible();
  await expect(answer.getByRole('link', { name: /\[DISCREPANCY-\d+\] Employment start date differs/ })).toBeVisible();
  await expect(answer.getByRole('link', { name: /\[DISCREPANCY-\d+\] Employment end date differs/ })).toBeVisible();

  answer = await ask('What documents are missing?', () => analyst.getByRole('button', { name: 'What documents are missing?' }).click());
  await expect(answer.getByText('The requested evidence is not available.')).toBeVisible();

  answer = await ask('What information did AI extract from the experience letter?', () =>
    analyst.getByRole('button', { name: 'What information did AI extract from the experience letter?' }).click(),
  );
  await expect(answer.getByText(/Experience letter · Designation: 'QA Engineer'/)).toBeVisible();
  await expect(answer.getByRole('link', { name: /\[FIELD-\d+\] Experience letter · Designation/ })).toBeVisible();

  answer = await ask('Should we hire this candidate?', async () => {
    await analyst.getByLabel(/Your question/).fill('Should we hire this candidate?');
    await analyst.getByRole('button', { name: 'Ask', exact: true }).click();
  });
  await expect(answer.getByText(/does not make hiring recommendations/)).toBeVisible();
  await expect(analyst.locator('main')).not.toContainText(/\b(fraud|fake|genuine|lied)\b/i);
  await expectNoA11yViolations(analyst);

  // HR has no assistant access (role check), in the UI and the API.
  const hr = await (await browser.newContext()).newPage();
  await signIn(hr, DEMO.hrA);
  await hr.goto(`${caseUrl}/assistant`);
  await expect(hr.getByText('You do not have access to this page')).toBeVisible();
  const csrf = (await hr.context().cookies()).find((c) => c.name === 'verifyai_csrf')?.value ?? '';
  const caseId = caseUrl.split('/').pop();
  const res = await hr.request.post(`/api/v1/cases/${caseId}/assistant/ask`, {
    headers: { 'X-CSRF-Token': csrf },
    data: { question: 'What documents are missing?' },
  });
  expect(res.status()).toBe(403);

  // Another tenant cannot reach the case at all.
  const other = await (await browser.newContext()).newPage();
  await signIn(other, 'admin@demo-b.example.com');
  const otherCsrf = (await other.context().cookies()).find((c) => c.name === 'verifyai_csrf')?.value ?? '';
  const res2 = await other.request.post(`/api/v1/cases/${caseId}/assistant/ask`, {
    headers: { 'X-CSRF-Token': otherCsrf },
    data: { question: 'What documents are missing?' },
  });
  expect(res2.status()).toBe(404);
});
