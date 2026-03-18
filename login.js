/**
 * login.js — Run this ONCE to sign in manually.
 * Your session will be saved to ./session/ and reused by bot.js forever.
 *
 * Usage:  node login.js
 */

import { chromium } from "playwright";
import path from "path";
import { fileURLToPath } from "url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

// All cookies, localStorage, and session data are saved here
const SESSION_DIR = path.join(__dirname, "session");

(async () => {
  console.log("Opening browser — please sign in to Duolingo with Google...");
  console.log(`Session will be saved to: ${SESSION_DIR}\n`);

  // persistentContext keeps the browser profile on disk across runs
  const browser = await chromium.launchPersistentContext(SESSION_DIR, {
    headless: false,
    channel: "chrome",
    // These flags hide the fact that Chrome is being automated — required for Google OAuth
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

  // Remove the navigator.webdriver flag that Google checks
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "webdriver", { get: () => undefined });
  });

  await page.goto("https://www.duolingo.com/");

  // Wait for you to manually: accept cookies, log in with Google, etc.
  // The browser will stay open until you press Enter in this terminal.
  console.log("=================================================");
  console.log("Browser is open. Do everything manually:");
  console.log("  1. Accept the cookie/consent banner");
  console.log("  2. Log in with Google");
  console.log("  3. Once you are on your Duolingo home screen...");
  console.log("  4. Come back here and press ENTER to save & close");
  console.log("=================================================");

  await new Promise((resolve) => {
    process.stdin.resume();
    process.stdin.once("data", resolve);
  });

  console.log("\nSession saved! You can now run: node bot.js");
  await browser.close();
  process.exit(0);
})();
