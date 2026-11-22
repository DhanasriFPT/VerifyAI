import { expect, test, type Page } from '@playwright/test';
import { DEMO } from '../env';
import { expectNoA11yViolations, signIn } from '../helpers';

const ANALYST = 'analyst@demo-a.example.com';
// Synthetic demo Candidate B (created by `seed-demo-scenarios`): processed, review required.
const CANDIDATE = 'Rahul Mehta';

async function openDemoCase(page: Page): Promise<string> {
  await page.goto('/cases');
  await page.getByLabel('Search cases').fill(CANDIDATE);
  await page.getByLabel('Search cases').press('Enter');
  await page.getByRole('row', { name: new RegExp(CANDIDATE) }).first().getByRole('link').first().click();
  await expect(page.getByRole('heading', { level: 1 })).toContainText(CANDIDATE);
  return new URL(page.url()).pathname; // /cases/{id}
}

const tabNames = async (page: Page) =>
  (await page.getByRole('tab').allTextContents()).map((t) => t.replace(/\d+.*$/, '').trim());

test.describe('BGV case workspace', () => {
  test('HR opens the case on the Preliminary Report; restricted tabs and data stay closed', async ({ page }) => {
    await signIn(page, DEMO.hrA);
    const path = await openDemoCase(page);
    await expect(page.getByRole('tab', { name: 'Preliminary Report' })).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByRole('heading', { name: 'AI-Assisted Preliminary BGV Report' })).toBeVisible();
    await expect(page.getByText(/It is an AI-assisted preliminary review and is not authoritative background verification/)).toBeVisible();
    await expect(page.locator('main')).not.toContainText(/\b(PASS|FAIL|FRAUD|risk score|reject candidate)\b/i);
    expect(await tabNames(page)).toEqual(['Preliminary Report', 'Documents', 'Activity', 'Case Details']);
    await expectNoA11yViolations(page);

    // A restricted tab requested by URL falls back to an allowed one, and the API still refuses.
    await page.goto(`${path}?tab=ai-review`);
    await expect(page.getByText(/The requested section is not available for your role/)).toBeVisible();
    await expect(page.getByRole('tab', { name: 'AI Review' })).toHaveCount(0);
    expect(await page.evaluate(async (p) => (await fetch(`/api/v1${p}/preliminary-review`)).status, path)).toBe(403);
    expect(await page.evaluate(async (p) => (await fetch(`/api/v1${p}/intelligence`)).status, path)).toBe(403);
  });

  test('analyst: URL-addressable tabs, refresh, back/forward and keyboard navigation', async ({ page }) => {
    await signIn(page, ANALYST);
    const path = await openDemoCase(page);
    expect(await tabNames(page)).toEqual([
      'Preliminary Report', 'Evidence Matrix', 'Discrepancies', 'Documents', 'AI Review', 'Clarifications', 'Activity', 'Case Details',
    ]);

    await page.getByRole('tab', { name: 'Evidence Matrix' }).click();
    await expect(page).toHaveURL(new RegExp(`${path}\\?tab=evidence$`));
    await expect(page.getByRole('region', { name: /comparison$/ }).first()).toBeVisible();

    await page.reload();
    await expect(page.getByRole('tab', { name: 'Evidence Matrix' })).toHaveAttribute('aria-selected', 'true');

    await page.getByRole('tab', { name: /^Discrepancies/ }).click();
    await expect(page).toHaveURL(/tab=discrepancies$/);
    await page.goBack();
    await expect(page).toHaveURL(/tab=evidence$/);
    await expect(page.getByRole('tab', { name: 'Evidence Matrix' })).toHaveAttribute('aria-selected', 'true');
    await page.goForward();
    await expect(page.getByRole('tab', { name: /^Discrepancies/ })).toHaveAttribute('aria-selected', 'true');

    // Keyboard: arrows move focus, Home/End jump, Enter activates.
    await page.getByRole('tab', { name: /^Discrepancies/ }).focus();
    await page.keyboard.press('ArrowRight');
    await expect(page.getByRole('tab', { name: /^Documents/ })).toBeFocused();
    await page.keyboard.press('End');
    await expect(page.getByRole('tab', { name: 'Case Details' })).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(/tab=details$/);
    await expect(page.getByRole('heading', { name: 'Case information' })).toBeVisible();
  });

  test('analyst: discrepancy badge, drawers and document preview stay inside the case', async ({ page }) => {
    await signIn(page, ANALYST);
    const path = await openDemoCase(page);
    const review = await page.evaluate(async (p) => (await fetch(`/api/v1${p}/preliminary-review`)).json(), path);
    const outstanding = review.review.open_count + review.review.follow_up_count;
    const tab = page.getByRole('tab', { name: /^Discrepancies/ });
    if (outstanding > 0) await expect(tab).toContainText(String(outstanding));

    await tab.click();
    const list = page.getByRole('list', { name: 'Discrepancies' });
    await expect(list.getByRole('article', { name: 'Designation differs' })).toBeVisible();
    await page.getByRole('button', { name: 'View evidence: Designation differs' }).click();
    const drawer = page.getByRole('dialog', { name: 'Designation differs' });
    await expect(drawer.getByRole('list', { name: 'Evidence for Designation differs' })).toBeVisible();
    await expect(page).toHaveURL(/tab=discrepancies$/);
    await expectNoA11yViolations(page);
    await page.keyboard.press('Escape');

    await page.getByRole('tab', { name: /^Evidence Matrix/ }).click();
    await page.getByRole('button', { name: /^View source: Designation in / }).first().click();
    await expect(page.getByRole('dialog', { name: 'Source: Designation' })).toBeVisible();
    await page.keyboard.press('Escape');

    await page.getByRole('tab', { name: /^Documents/ }).click();
    await page.getByRole('button', { name: /^Preview Experience letter/ }).first().click();
    const preview = page.getByRole('dialog', { name: /^Preview: Experience letter/ });
    await expect(preview.locator('iframe, img').first()).toBeVisible();
    await expect(page).toHaveURL(new RegExp(`${path}\\?tab=documents$`));
    await page.keyboard.press('Escape');

    await page.getByRole('tab', { name: /^AI Review/ }).click();
    await expect(page.getByText('AI ASSISTED · PRELIMINARY REVIEW')).toBeVisible();
    await expect(page.getByRole('list', { name: 'Document intelligence' })).toBeVisible();
    await expectNoA11yViolations(page);
  });

  test('auditor sees only the read-only tabs', async ({ page }) => {
    await signIn(page, DEMO.auditorA);
    await openDemoCase(page);
    expect(await tabNames(page)).toEqual(['Preliminary Report', 'Evidence Matrix', 'Discrepancies', 'Documents', 'Activity', 'Case Details']);
    await page.getByRole('tab', { name: /^Discrepancies/ }).click();
    await expect(page.getByRole('button', { name: /^(Resolve|Request Clarification)/ })).toHaveCount(0);
  });

  test('phone width uses a section selector instead of eight tabs', async ({ browser }) => {
    const page = await (await browser.newContext({ viewport: { width: 390, height: 844 } })).newPage();
    await signIn(page, ANALYST);
    await openDemoCase(page);
    await expect(page.getByRole('tablist')).toBeHidden();
    const select = page.getByLabel('Case section', { exact: true });
    await expect(select).toBeVisible();
    await select.selectOption('activity');
    await expect(page).toHaveURL(/tab=activity$/);
    await expect(page.getByRole('list', { name: 'Case activity' })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });
});
