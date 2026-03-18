/**
 * bot.js — Main bot. Runs using the saved session from login.js.
 * No login prompt — it goes straight to your Duolingo home.
 *
 * Usage:  node bot.js
 */

import { chromium } from "playwright";
import path from "path";
import { fileURLToPath } from "url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SESSION_DIR = path.join(__dirname, "session");

(async () => {
  const browser = await chromium.launchPersistentContext(SESSION_DIR, {
    headless: false,   // Set to true to run invisibly in the background
    channel: "chrome",
    args: [
      "--start-maximized",
      "--disable-blink-features=AutomationControlled",
      "--disable-infobars",
      "--no-first-run",
      "--no-default-browser-check",
    ],
    ignoreDefaultArgs: ["--enable-automation"],
    viewport: null,
  });

  const page = await browser.newPage();

  // Remove the navigator.webdriver flag
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "webdriver", { get: () => undefined });
  });

  console.log("Opening Duolingo with saved session...");
  await page.goto("https://www.duolingo.com/learn");

  // Check we're actually logged in (not redirected to landing page)
  const url = page.url();
  if (!url.includes("/learn")) {
    console.error("Session may have expired. Run: node login.js");
    await browser.close();
    process.exit(1);
  }

  console.log("Logged in! Current page:", page.url());

  // ----------------------------------------------------------------
  // YOUR BOT LOGIC GOES BELOW THIS LINE
  // Examples of what you can do with Playwright:
  //
  //   // Click a button
  //   await page.click('button[data-test="start-lesson"]');
  //
  //   // Wait for something to appear
  //   await page.waitForSelector('.lesson-container');
  //
  //   // Type text
  //   await page.fill('input[data-test="challenge-text-input"]', 'hello');
  //
  //   // Take a screenshot
  //   await page.screenshot({ path: 'screenshot.png' });
  //
  //   // Pause for a moment (ms)
  //   await page.waitForTimeout(2000);
  // ----------------------------------------------------------------

  // Example: just print the page title and take a screenshot
  const title = await page.title();
  console.log("Page title:", title);
  await page.screenshot({ path: "screenshot.png" });
  console.log("Screenshot saved to screenshot.png");

  // Keep browser open so you can inspect — remove this line for fully automated runs
  // await browser.close();
})();
