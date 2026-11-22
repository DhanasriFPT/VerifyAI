import { expect, test } from '@playwright/test';
import { DEMO } from '../env';
import { approveAllExtractedValues, candidateSubmits, expectNoA11yViolations, invitedCase, signIn } from '../helpers';
import { DEGREE, EXPERIENCE_LETTER_DIFFERENT, PAN_CARD } from '../synthetic';

test('analyst completes extraction review; deterministic rules build the evidence matrix and findings', async ({ browser }) => {
  test.setTimeout(120_000); // full candidate journey + review + comparison
  const tag = `p${Date.now().toString(36)}`;
  const name = `Synthetic Compare ${tag}`;
  const { hr, caseUrl, token } = await invitedCase(browser, tag, name);
  await candidateSubmits(browser, token, name, [
    ['Upload identity document', 'pan-card.pdf', PAN_CARD(name)],
    ['Upload experience letter', 'experience.pdf', EXPERIENCE_LETTER_DIFFERENT(name)],
    ['Upload degree certificate', 'degree.pdf', DEGREE(name)],
  ]);
  const caseId = new URL(caseUrl).pathname.split('/').pop()!;

  const analyst = await (await browser.newContext()).newPage();
  await signIn(analyst, 'analyst@demo-a.example.com');
  await analyst.goto(`${caseUrl}?tab=evidence`);
  const card = analyst.getByRole('region', { name: 'Evidence Matrix' }).first();
  await expect(card.getByText(/still need a review decision/)).toBeVisible();
  await expect(card.getByRole('button', { name: 'Complete extraction review' })).toBeDisabled();

  // Every extracted value gets a human decision, then extraction review can be completed.
  await approveAllExtractedValues(analyst, caseId);
  await analyst.reload();
  await expect(card.getByText(/Every extracted value has a review decision/)).toBeVisible();
  await card.getByRole('button', { name: 'Complete extraction review' }).click();
  const dialog = analyst.getByRole('dialog', { name: 'Complete extraction review?' });
  await expect(dialog).toContainText('fixed rules (no AI)');
  await dialog.getByRole('button', { name: 'Complete and compare' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(card.getByText('Review required')).toBeVisible();
  await expect(analyst.getByText('Preliminary review', { exact: true }).first()).toBeVisible(); // case status

  // Evidence matrix: employer is a possible match after suffix normalisation; designation and start differ.
  await expect(analyst.getByRole('tab', { name: 'Evidence Matrix' })).toHaveAttribute('aria-selected', 'true');
  const employment = analyst.getByRole('region', { name: /^Employment 1: Example Systems Pvt Ltd comparison$/ });
  const employer = employment.getByRole('row', { name: /^Employer/ });
  await expect(employer).toContainText('Example Systems Private Limited');
  await expect(employer).toContainText('Possible match');
  await expect(employer).toContainText('No mismatch detected');
  const designation = employment.getByRole('row', { name: /^Designation/ });
  await expect(designation).toContainText('Senior Software Engineer');
  await expect(designation).toContainText('Differs');
  await expect(designation).toContainText('Review required');
  await expect(employment.getByRole('row', { name: /^Start date/ })).toContainText('Review required');
  await expect(employment.getByRole('row', { name: /^End date/ })).toContainText('No mismatch detected');
  const education = analyst.getByRole('region', { name: /^Education 1: B\.Tech comparison$/ });
  await expect(education.getByRole('row', { name: /^Degree/ })).toContainText('Possible match');

  await expectNoA11yViolations(analyst);

  // A re-run is stored as a new run.
  await analyst.getByRole('button', { name: 'Run comparison again' }).click();
  await expect(analyst.getByText(/Run 2 ·/)).toBeVisible();

  // Each discrepancy lists its evidence (in a side drawer) and links back to the source document.
  await analyst.getByRole('tab', { name: /^Discrepancies/ }).click();
  const findings = analyst.getByRole('list', { name: 'Discrepancies' });
  await expect(findings.getByRole('article')).toHaveCount(2);
  await analyst.getByRole('button', { name: 'View evidence: Employment start date differs' }).click();
  await expect(analyst.getByRole('list', { name: 'Evidence for Employment start date differs' })).toBeVisible();
  await analyst.keyboard.press('Escape');
  await analyst.getByRole('button', { name: 'View evidence: Designation differs' }).click();
  const evidence = analyst.getByRole('list', { name: 'Evidence for Designation differs' });
  await expect(evidence).toContainText('Candidate declared: Software Engineer');
  await expect(evidence).toContainText('Source text: “Designation: Senior Software Engineer” (page 1)');
  await expect(analyst.locator('body')).not.toContainText(/genuine|verified|fake|fraud|passed|failed/i);
  await expectNoA11yViolations(analyst);
  await evidence.getByRole('link', { name: 'Open experience letter' }).click();
  await expect(analyst.getByRole('heading', { name: 'Review extraction: Experience letter', level: 1 })).toBeVisible();

  // HR sees the neutral outcome on the case, but not the comparison details.
  await hr.goto(caseUrl);
  await expect(hr.getByText('Review required').first()).toBeVisible();
  await expect(hr.getByRole('heading', { name: 'Preliminary comparison' })).toHaveCount(0);
  await expect(hr.getByRole('tab', { name: 'Evidence Matrix' })).toHaveCount(0);
  await hr.getByRole('tab', { name: 'Activity' }).click();
  await expect(hr.getByRole('list', { name: 'Case activity' }).getByText('Preliminary comparison run (fixed rules)').first()).toBeVisible();
  await hr.goto(`${caseUrl}/preliminary-review`);
  await expect(hr.getByText('You do not have access to this page')).toBeVisible();

  // Auditors can read the matrix but cannot run the comparison.
  const auditor = await (await browser.newContext()).newPage();
  await signIn(auditor, DEMO.auditorA);
  await auditor.goto(`${caseUrl}/preliminary-review`);
  await expect(auditor.getByRole('heading', { name: 'Evidence matrix' })).toBeVisible();
  await expect(auditor.getByRole('button', { name: 'Run comparison again' })).toHaveCount(0);
});
