/**
 * Capture README screenshots from the running app.
 *
 *   node scripts/capture-screenshots.mjs
 *
 * Expects the API on :8000 and the dev server on :5173, seeded via
 * `make seed-local`. Writes PNGs to docs/screenshots/.
 *
 * Automated rather than hand-captured so the images can be regenerated after a
 * design change instead of drifting silently out of date with the product.
 *
 * Documents are located through the API and opened by URL rather than by
 * clicking a table row — the dashboard shows the supplier, not the filename, so
 * text-matching a row is both fragile and wrong.
 */

import { chromium } from "playwright";
import { mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const OUT = resolve(HERE, "../../docs/screenshots");
const APP = process.env.APP_URL ?? "http://127.0.0.1:5173";
const API = process.env.API_URL ?? "http://127.0.0.1:8000/api/v1";
const EMAIL = "reviewer@attest.demo";
const PASSWORD = "attest-demo-2026";

// Wide enough for the review screen's 55/45 split — below 1024 it stacks.
const VIEWPORT = { width: 1600, height: 1000 };

mkdirSync(OUT, { recursive: true });

const shot = async (page, name, options = {}) => {
  await page.screenshot({ path: resolve(OUT, `${name}.png`), ...options });
  console.log(`  ✓ ${name}.png`);
};

/**
 * Let rendering settle.
 *
 * Deliberately not `waitForLoadState("networkidle")`: the Vite dev server holds
 * an HMR websocket open, so the network is never idle and that wait burns its
 * full timeout on every call.
 */
const settle = (page, ms = 900) => page.waitForTimeout(ms);

// ── find the documents worth showing, via the API ──────────────────────────

const api = async (path, token) =>
  (
    await fetch(API + path, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
  ).json();

const login = async () =>
  (
    await fetch(`${API}/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: EMAIL, password: PASSWORD }),
    })
  ).json();

const session = await login();
const token = session.access_token;
const refreshToken = session.refresh_token;
const { items } = await api("/documents?page_size=100", token);
const byName = (name) => items.find((d) => d.filename === name);

// The hero: a document with a *small* number of flags. The product's claim is
// that attention goes exactly where it is needed — a screenshot where every
// field is amber argues the opposite.
const flagged = items
  .filter((d) => d.status === "needs_review" && d.fields_needing_review > 0)
  .sort((a, b) => a.fields_needing_review - b.fields_needing_review);

const hero = byName("invoice_0004.pdf") ?? flagged[0];
const scan = byName("invoice_0009.pdf");
const approved = items.find((d) => d.status === "approved");

console.log(
  `  hero: ${hero?.filename} — ${hero?.vendor_name} — ${hero?.fields_needing_review} queried`,
);

// ── capture ────────────────────────────────────────────────────────────────

const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: VIEWPORT,
  deviceScaleFactor: 2, // retina, so the images stay crisp in the README
});
const page = await context.newPage();
// The dev server compiles the whole app on first request.
page.setDefaultTimeout(60000);

const openReview = async (doc) => {
  await page.goto(`${APP}/documents/${doc.id}/review`, {
    waitUntil: "domcontentloaded",
  });
  await page.waitForSelector(".review__fields");
  // The pending placeholder carries the same class, so this resolves as soon
  // as the pane is laid out; the settle covers the image fetch itself.
  await page.waitForSelector(".doc-pane__image, .authed-image__failed");
  await settle(page, 1800);
};

const focusQueried = async () => {
  const field = page.locator(".field-row[data-queried] input").first();
  if (await field.count()) {
    await field.scrollIntoViewIfNeeded();
    await field.focus();
    await settle(page, 900);
  }
};

try {
  // ── login screen ────────────────────────────────────────────────────────
  await page.goto(APP, { waitUntil: "domcontentloaded" });
  await page.waitForSelector("#email");
  await settle(page, 800);
  await shot(page, "login");

  // Authenticate by seeding the token the app already stores, rather than
  // driving the form. Submitting the form races with Vite's HMR reload and was
  // the only flaky step in this script; the screens below are what we are
  // actually here to photograph.
  await page.addInitScript(
    ([access, refresh]) => {
      localStorage.setItem("attest.access", access);
      localStorage.setItem("attest.refresh", refresh);
    },
    [token, refreshToken],
  );

  await page.goto(`${APP}/documents`, { waitUntil: "domcontentloaded" });
  await page.waitForSelector(".ledger");
  await settle(page);
  await shot(page, "dashboard");

  // ── review: the hero shot ───────────────────────────────────────────────
  if (hero) {
    await openReview(hero);
    await focusQueried();
    await shot(page, "review");

    const strip = page.locator(".recon").first();
    if (await strip.count()) {
      await strip.scrollIntoViewIfNeeded();
      await settle(page, 600);
      const box = await strip.boundingBox();
      if (box) await shot(page, "reconciliation-strip", { clip: box });
    }

    const paneBox = await page.locator(".review__fields").boundingBox();
    if (paneBox) {
      await shot(page, "review-fields", {
        clip: { ...paneBox, height: Math.min(paneBox.height, 900) },
      });
    }
  }

  // ── review: a degraded scan, where nothing can be grounded ──────────────
  if (scan) {
    try {
      await openReview(scan);
      await focusQueried();
      await shot(page, "review-scan");
    } catch {
      console.log("  … skipped review-scan");
    }
  }

  // ── upload ──────────────────────────────────────────────────────────────
  await page.goto(`${APP}/upload`, { waitUntil: "domcontentloaded" });
  await page.waitForSelector(".drop");
  await settle(page);
  await shot(page, "upload");

  // ── document detail with the audit timeline ─────────────────────────────
  if (approved) {
    await page.goto(`${APP}/documents/${approved.id}`, {
      waitUntil: "domcontentloaded",
    });
    await page.waitForSelector(".detail__grid");
    await page.waitForSelector(".timeline__row").catch(() => {});
    await settle(page, 1800);
    await shot(page, "detail", { fullPage: true });
  }

  console.log(`\nWrote screenshots to ${OUT}`);
} finally {
  await browser.close();
}
