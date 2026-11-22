import { expect, test } from '@playwright/test';
import { DEMO } from '../env';
import { candidateSubmits, expectNoA11yViolations, invitedCase, signIn } from '../helpers';
import { DEGREE, EXPERIENCE_LETTER, PAN_CARD } from '../synthetic';

test('analyst reviews AI-extracted fields: document left, fields right, corrections keep the AI value', async ({ browser }) => {
  test.setTimeout(90_000); // full candidate journey + review
  const tag = `r${Date.now().toString(36)}`;
  const name = `Synthetic Review ${tag}`;
  const { hr, caseUrl, token } = await invitedCase(browser, tag, name);
  await candidateSubmits(browser, token, name, [
    ['Upload identity document', 'pan-card.pdf', PAN_CARD(name)],
    ['Upload experience letter', 'experience.pdf', EXPERIENCE_LETTER(name)],
    ['Upload degree certificate', 'degree.pdf', DEGREE(name)],
  ]);

  // Processing runs right after submission; the case is handed to human review.
  const analyst = await (await browser.newContext()).newPage();
  await signIn(analyst, 'analyst@demo-a.example.com');
  await analyst.goto(`${caseUrl}?tab=ai-review`);
  await expect(analyst.getByText('Extraction review', { exact: true }).first()).toBeVisible();
  const intel = analyst.getByRole('list', { name: 'Document intelligence' });
  await expect(intel.getByText('Readable')).toHaveCount(3);
  await expectNoA11yViolations(analyst);
  await intel.getByRole('link', { name: 'Review extraction for Experience letter' }).click();

  await expect(analyst.getByRole('heading', { name: 'Review extraction: Experience letter', level: 1 })).toBeVisible();
  await expect(analyst.getByRole('region', { name: 'AI-generated: Document reading summary' })).toContainText('Experience letter');
  await expect(analyst.getByTitle(/Experience letter: experience\.pdf/)).toBeVisible(); // original document on the left
  await expect(analyst.getByText(/Extraction confidence: High/).first()).toBeVisible();
  await expect(analyst.locator('body')).not.toContainText(/genuine|verified|fake|fraud/i);

  // Show the source line for a field.
  await analyst.getByRole('button', { name: 'Show Designation in extracted text' }).click();
  await expect(analyst.getByRole('region', { name: 'Page 1 text' }).locator('mark')).toHaveText('Designation: Software Engineer');

  // Approve.
  await analyst.getByRole('button', { name: 'Approve Designation' }).click();
  await expect(analyst.getByText('Approved by analyst')).toBeVisible();

  // Edit: a reason is required; the original AI value and the history are kept.
  await analyst.getByRole('button', { name: 'Edit Employee ID' }).click();
  const dialog = analyst.getByRole('dialog', { name: /Correct the extracted value: Employee ID/ });
  await dialog.getByLabel(/Corrected value/).fill('EX-1001-A');
  await dialog.getByRole('button', { name: 'Save correction' }).click();
  await expect(dialog.getByText(/reason of at least 5 characters/).first()).toBeVisible();
  await dialog.getByLabel(/Reason/).fill('Suffix visible on the original letterhead');
  await dialog.getByRole('button', { name: 'Save correction' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(analyst.getByText('Corrected by analyst')).toBeVisible();
  await expect(analyst.getByText('Original AI value: EX-1001')).toBeVisible();
  await analyst.locator('summary', { hasText: 'for Employee ID' }).click();
  await expect(analyst.getByRole('list', { name: 'Employee ID review history' })).toContainText('Suffix visible on the original letterhead');

  // Unavailable needs a reason too.
  await analyst.getByRole('button', { name: 'Mark Issue date unavailable' }).click();
  const na = analyst.getByRole('dialog', { name: /Mark as not in the document: Issue date/ });
  await na.getByLabel(/Reason/).fill('Date is cut off in this copy');
  await na.getByRole('button', { name: 'Mark unavailable' }).click();
  await expect(analyst.getByText('Not in document')).toBeVisible();
  await expectNoA11yViolations(analyst);

  // Identifiers stay masked on the identity document.
  await analyst.goto(`${caseUrl}?tab=ai-review`);
  await analyst.getByRole('link', { name: 'Review extraction for Identity document' }).click();
  await expect(analyst.getByText('XXXXXX234X').first()).toBeVisible();
  await expect(analyst.locator('body')).not.toContainText('ABCDE1234F');

  // The case timeline records the decisions; HR cannot open the review results.
  await hr.goto(`${caseUrl}?tab=activity`);
  const timeline = hr.getByRole('list', { name: 'Case activity' });
  await expect(timeline.getByText('Automated reading finished; ready for human review')).toBeVisible();
  await expect(timeline.getByText('Extracted field reviewed: employeeId')).toBeVisible();
  await expect(hr.getByRole('list', { name: 'Document intelligence' })).toHaveCount(0);

  // Auditors can read results but not change them.
  const auditor = await (await browser.newContext()).newPage();
  await signIn(auditor, DEMO.auditorA);
  await auditor.goto(`${caseUrl}?tab=documents`);
  await auditor.getByRole('button', { name: 'AI extraction for Experience letter' }).click();
  await auditor.getByRole('link', { name: 'Open extraction review for Experience letter' }).click();
  await expect(auditor.getByText('Corrected by analyst')).toBeVisible();
  await expect(auditor.getByRole('button', { name: /^(Approve|Edit|Reject) / })).toHaveCount(0);
});
