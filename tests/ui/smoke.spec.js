const { test, expect } = require('@playwright/test');
const fs = require('fs');
const path = require('path');

const SHOT_DIR = path.join(__dirname, '..', '..', 'test-results', 'screens');
fs.mkdirSync(SHOT_DIR, { recursive: true });

async function capture(page, name) {
  const file = path.join(SHOT_DIR, `${name}.png`);
  await page.screenshot({ path: file, fullPage: true });
  expect(fs.statSync(file).size).toBeGreaterThan(10_000);
}

test.describe('WebUI smoke & screenshots', () => {
  test('workbench empty state + command palette', async ({ page }) => {
    const errors = [];
    page.on('console', msg => {
      if (msg.type() === 'error') errors.push(msg.text());
    });
    await page.goto('/');
    await expect(page.locator('#workbenchEmpty')).toBeVisible();
    await expect(page.locator('#klineCard')).toBeHidden();
    await capture(page, '01-workbench');

    await page.keyboard.press('Control+K');
    await expect(page.locator('#cmdModal')).toHaveClass(/show/);
    await page.fill('#cmdInput', '600519');
    await expect(page.locator('#cmdResults .cmd-item').first()).toBeVisible();
    await capture(page, '02-command-palette');
    await page.keyboard.press('Escape');
    expect(errors).toEqual([]);
  });

  test('compare view empty state', async ({ page }) => {
    await page.goto('/');
    await page.click('.nav button[data-view="compare"]');
    await expect(page.locator('#view-compare')).toBeVisible();
    await expect(page.locator('#compareChart')).toContainText('填写 2-4 只股票');
    await capture(page, '03-compare');
  });

  test('reports view renders', async ({ page }) => {
    await page.goto('/');
    await page.click('.nav button[data-view="reports"]');
    await expect(page.locator('#view-reports')).toBeVisible();
    await expect(page.locator('#reportsTable')).toBeVisible();
    await capture(page, '04-reports');
  });

  test('mobile navigation', async ({ browser }) => {
    const context = await browser.newContext({
      viewport: { width: 390, height: 844 },
      isMobile: true,
      hasTouch: true,
    });
    const page = await context.newPage();
    await page.goto('/');
    await expect(page.locator('#mobileNav')).toBeVisible();
    await expect(page.locator('#mobileNav button[data-mobile-view="workbench"]')).toHaveClass(/active/);
    await capture(page, '05-mobile-workbench');
    await context.close();
  });
});
