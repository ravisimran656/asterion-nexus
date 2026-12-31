// Real-browser responsive and basic accessibility check. Requires Playwright and a Chromium executable.
// Start a fresh server. Run NEXUS_URL=http://127.0.0.1:8000 node tests/responsive.mjs.
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)('playwright');
import fs from 'node:fs';
import path from 'node:path';
const widths = [320, 375, 390, 414, 768, 1024, 1280, 1440, 1920];
const routes = [
  'dashboard',
  'knowledge',
  'assignments',
  'inspections',
  'authority',
  'reporting',
  'search',
];
const screenshotDir = path.resolve('evidence/screenshots');
fs.mkdirSync(screenshotDir, { recursive: true });
const base = process.env.NEXUS_URL || 'http://127.0.0.1:8000';
const report = [];
let browser;
try {
  browser = await chromium.launch({
    headless: true,
    ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}),
  });
  for (const width of widths) {
    const context = await browser.newContext({
      viewport: { width, height: 900 },
      deviceScaleFactor: 2,
    });
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', (e) => errors.push(e.message));
    const checks = [];
    await page.goto(base);
    await page.locator('#login-username').fill('manager');
    await page.locator('#login-password').fill('NexusDemo2026!');
    await page.getByRole('button', { name: 'Sign in', exact: true }).click();
    await page.locator('.overview-hero').waitFor({ timeout: 15000 });
    for (const route of routes) {
      await page.goto(base + '/#/' + route);
      await page.locator('#page-title').waitFor();
      await page.locator('.skeleton').waitFor({ state: 'hidden' });
      const audit = await page.evaluate(() => {
        const root = document.documentElement;
        const bad = [
          ...document.querySelectorAll('input:not([type=hidden]),select,textarea,button'),
        ].filter(
          (el) =>
            el.getClientRects().length &&
            el.getBoundingClientRect().width > 0 &&
            !el.disabled &&
            !el.getAttribute('aria-label') &&
            !el.getAttribute('aria-labelledby') &&
            !el.labels?.length &&
            !el.textContent.trim(),
        );
        return {
          viewport: root.clientWidth,
          documentWidth: root.scrollWidth,
          missingControlNames: bad.map((el) => el.outerHTML.slice(0, 110)),
          mainLandmarks: document.querySelectorAll('main').length,
        };
      });
      const pass =
        audit.documentWidth <= audit.viewport + 1 &&
        !audit.missingControlNames.length &&
        audit.mainLandmarks === 1;
      checks.push({ route, pass, ...audit });
      if ([390, 1440].includes(width) && ['dashboard', 'knowledge', 'inspections'].includes(route))
        await page.screenshot({
          path: path.join(screenshotDir, `${width}-${route}.png`),
          fullPage: false,
        });
    }
    report.push({
      width,
      pass: checks.every((c) => c.pass) && !errors.length,
      checks,
      jsErrors: errors,
    });
    await context.close();
  }
} catch (error) {
  report.push({ status: 'BLOCKED_OR_FAILED', error: String(error) });
} finally {
  await browser?.close();
  fs.writeFileSync('evidence/responsive-results.json', JSON.stringify(report, null, 2));
  console.log(JSON.stringify(report, null, 2));
}
process.exitCode = report.length === widths.length && report.every((r) => r.pass) ? 0 : 1;
