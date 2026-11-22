import { expect, test } from '@playwright/test';
import { approveAllExtractedValues, candidateSubmits, expectNoA11yViolations, invitedCase, latestTokenFor, signIn, staffPost, upload } from '../helpers';
import { DEGREE, EXPERIENCE_LETTER_DIFFERENT, PAN_CARD, textPdf } from '../synthetic';

test('AI explains, analyst asks the candidate, resolves, and approves the preliminary report', async ({ browser }) => {
  test.setTimeout(180_000); // full candidate journey, clarification round trip and report
  const tag = `h${Date.now().toString(36)}`;
  const name = `Synthetic Human Review ${tag}`;
  const email = `e2e.review.${tag}@synthetic-candidate.example.com`;
  const { hr, caseUrl, token } = await invitedCase(browser, tag, name);
  await candidateSubmits(browser, token, name, [
    ['Upload identity document', 'pan-card.pdf', PAN_CARD(name)],
    ['Upload experience letter', 'experience.pdf', EXPERIENCE_LETTER_DIFFERENT(name)],
    ['Upload degree certificate', 'degree.pdf', DEGREE(name)],
  ]);
  const caseId = new URL(caseUrl).pathname.split('/').pop()!;

  // Extraction review and the comparison were covered by earlier specs; do them through the API.
  const analyst = await (await browser.newContext()).newPage();
  await signIn(analyst, 'analyst@demo-a.example.com');
  await approveAllExtractedValues(analyst, caseId);
  expect((await staffPost(analyst, `/cases/${caseId}/extraction-review/complete`)).status()).toBe(200);

  // AI explains the already-detected discrepancies, neutrally and labelled as AI.
  await analyst.goto(`${caseUrl}/preliminary-review`);
  await analyst.getByRole('button', { name: 'Explain discrepancies with AI' }).click();
  await expect(analyst.getByText('3 explanation(s) written.')).toBeVisible();
  await expect(
    analyst.getByText(
      'The candidate-declared designation and employment period differ from the information extracted from the submitted experience letter. Human review is required.',
    ),
  ).toBeVisible();
  await expect(analyst.getByText('AI-generated').first()).toBeVisible();

  // Ask the candidate about the designation.
  await analyst.getByRole('button', { name: 'Request clarification: Designation differs' }).click();
  const ask = analyst.getByRole('dialog', { name: 'Request clarification from the candidate' });
  await ask.getByLabel(/Message to the candidate/).fill('Please explain the designation shown on your experience letter.');
  await ask.getByRole('button', { name: 'Send request' }).click();
  await expect(ask).toHaveCount(0);
  await expect(analyst.getByText('Waiting for the candidate')).toBeVisible();

  // The candidate answers through a new single-use link and adds a document.
  const candidate = await (await browser.newContext()).newPage();
  await candidate.goto(`/candidate/invitation/${latestTokenFor(email)}`);
  await expect(candidate.getByText('Please explain the designation shown on your experience letter.')).toBeVisible();
  await expect(candidate.locator('body')).not.toContainText(/discrepanc|mismatch|fraud|fake|failed/i);
  await expectNoA11yViolations(candidate);
  await candidate.getByLabel(/Document type/).selectOption('RELIEVING_LETTER');
  await upload(candidate, 'Add a document', 'relieving.pdf', textPdf([['Example Systems Pvt Ltd', 'Relieving Letter', `Name: ${name}`, 'Designation: Senior Software Engineer']]));
  await expect(candidate.getByText('Relieving letter: relieving.pdf')).toBeVisible();
  await candidate.getByLabel(/^Response/).fill('My title changed to Senior Software Engineer in 2021; the relieving letter shows it.');
  await candidate.getByRole('button', { name: 'Send response' }).click();
  await expect(candidate.getByText(/your information has been submitted/i)).toBeVisible();

  // The analyst sees the response and the additional evidence, and decides each discrepancy.
  await analyst.reload();
  const clarifications = analyst.getByRole('list', { name: 'Clarification requests' });
  await expect(clarifications).toContainText('the relieving letter shows it');
  await expect(clarifications.getByRole('link', { name: 'Relieving letter: relieving.pdf' })).toBeVisible();

  await analyst.getByRole('button', { name: 'Resolve: Designation differs' }).click();
  let dialog = analyst.getByRole('dialog', { name: 'Resolve: Designation differs' });
  await dialog.getByRole('radio', { name: /Additional evidence received/ }).check();
  await dialog.getByLabel(/^Note/).fill('Relieving letter shows the senior title from 2021.');
  await dialog.getByRole('button', { name: 'Save decision' }).click();
  await expect(dialog).toHaveCount(0);

  await analyst.getByRole('button', { name: 'Resolve: Employment start date differs' }).click();
  dialog = analyst.getByRole('dialog', { name: 'Resolve: Employment start date differs' });
  await dialog.getByRole('radio', { name: /Requires authoritative verification/ }).check();
  await dialog.getByLabel(/^Note/).fill('Joining month differs by two months; confirm with the employer.');
  await dialog.getByRole('button', { name: 'Save decision' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(analyst.getByText('0 awaiting a decision · 1 need follow-up · 1 resolved')).toBeVisible();
  await expectNoA11yViolations(analyst);

  // The report: generated from stored data, then approved with explicit confirmation.
  await analyst.getByRole('link', { name: 'Open preliminary report' }).click();
  await analyst.getByRole('button', { name: 'Generate report' }).click();
  await expect(analyst.getByRole('heading', { name: 'Preliminary background verification report', level: 1 })).toBeVisible();
  await expect(analyst.getByText('Draft - not approved')).toBeVisible();
  for (const section of ['Candidate', 'Consent', 'Documents received', 'Employment review', 'UAN evidence review', 'Open discrepancies', 'Resolved discrepancies', 'Human-verification requirements', 'Evidence references']) {
    await expect(analyst.getByRole('heading', { name: section, level: 2 })).toBeVisible();
  }
  await expect(
    analyst.getByText('This report is based on candidate-provided information and submitted supporting evidence. It is an AI-assisted preliminary review and is not authoritative background verification.').first(),
  ).toBeVisible();
  await expect(analyst.locator('body')).not.toContainText(/genuine|fraud|fake|passed|failed/i);
  await expectNoA11yViolations(analyst);
  await analyst.getByRole('button', { name: 'Approve report' }).click();
  const approve = analyst.getByRole('dialog', { name: 'Approve report version 1?' });
  await approve.getByRole('checkbox', { name: /I have reviewed this report/ }).check();
  await approve.getByRole('button', { name: 'Approve report' }).click();
  await expect(approve).toHaveCount(0);
  await expect(analyst.getByText('Approved', { exact: true }).first()).toBeVisible();

  // HR reads the approved report; the case is handed over for authoritative verification.
  await hr.goto(caseUrl);
  await expect(hr.getByText('Ready for human verification').first()).toBeVisible();
  // The approved report is the default tab of the case workspace.
  await expect(hr.getByRole('tab', { name: 'Preliminary Report' })).toHaveAttribute('aria-selected', 'true');
  await expect(hr.getByRole('heading', { name: 'AI-Assisted Preliminary BGV Report' })).toBeVisible();
  await expect(hr.getByRole('heading', { name: 'Key findings' })).toBeVisible();
  await expect(hr.getByRole('button', { name: /Send for Human Verification|Request Clarification/ })).toHaveCount(0);
  await hr.getByRole('link', { name: 'Export Preliminary Report' }).click();
  await expect(hr.getByRole('heading', { name: 'Open discrepancies', level: 2 })).toBeVisible();
  await expect(hr.getByRole('button', { name: 'Approve report' })).toHaveCount(0);
  await expect(hr.getByRole('button', { name: /Generate/ })).toHaveCount(0);
});
