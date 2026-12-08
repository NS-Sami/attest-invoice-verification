/**
 * Interaction audit.
 *
 *   node scripts/audit-interactions.mjs
 *
 * Drives every button and control in the app against a live backend and reports
 * what each one actually did — network calls, navigation, console errors,
 * unhandled promise rejections.
 *
 * Written because "some buttons are not working well" is not something a unit
 * test catches: a handler that fires a request and silently swallows a 422 both
 * compiles and passes its component test, and does nothing visible when clicked.
 */

import { chromium } from "playwright";

const APP = process.env.APP_URL ?? "http://127.0.0.1:5173";
const API = process.env.API_URL ?? "http://127.0.0.1:8000/api/v1";
const EMAIL = "reviewer@attest.demo";
const PASSWORD = "attest-demo-2026";

const results = [];
let currentStep = "startup";
const problems = [];

const note = (status, control, detail = "") =>
  results.push({ status, control, detail });

// ── backend helpers ────────────────────────────────────────────────────────

const json = async (path, token, init = {}) => {
  const response = await fetch(API + path, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init.headers ?? {}),
    },
  });
  return { status: response.status, body: await response.json().catch(() => null) };
};

const session = (
  await json("/auth/login", null, {
    method: "POST",
    body: JSON.stringify({ email: EMAIL, password: PASSWORD }),
  })
).body;

const { body: page1 } = await json("/documents?page_size=100", session.access_token);
const docs = page1.items;
const pick = (fn) => docs.find(fn);

const flaggedDoc = pick((d) => d.status === "needs_review" && d.fields_needing_review > 0);
// Must not be a duplicate: those are blocked from approval by design, so one
// would silently turn the approve test into a no-op.
const cleanDoc = pick(
  (d) => d.status === "needs_review" && d.fields_needing_review === 0 && !d.is_duplicate,
);
const approvedDoc = pick((d) => d.status === "approved");
const failedDoc = pick((d) => d.status === "failed");
const multiPageDoc = pick((d) => d.page_count > 1) ?? flaggedDoc;

// ── browser ────────────────────────────────────────────────────────────────

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
const page = await context.newPage();
page.setDefaultTimeout(30000);

const calls = [];
page.on("request", (r) => {
  if (r.url().includes("/api/")) calls.push({ method: r.method(), url: r.url(), step: currentStep });
});
page.on("response", (r) => {
  if (!r.url().includes("/api/")) return;
  const call = calls.findLast((c) => c.url === r.url() && c.status === undefined);
  if (call) call.status = r.status();
});
page.on("console", (m) => {
  if (m.type() === "error") problems.push(`console error during "${currentStep}": ${m.text().slice(0, 160)}`);
});
page.on("pageerror", (e) => problems.push(`page error during "${currentStep}": ${e.message.slice(0, 160)}`));

const step = (name) => {
  currentStep = name;
  calls.length = 0;
};
const since = () => calls.filter((c) => c.step === currentStep);
const settle = (ms = 1200) => page.waitForTimeout(ms);

const clickAndReport = async (locator, label, expect = {}) => {
  step(label);
  const before = page.url();
  try {
    await locator.click({ timeout: 8000 });
  } catch (error) {
    note("FAIL", label, `not clickable: ${String(error).split("\n")[0].slice(0, 90)}`);
    return;
  }
  await settle(expect.wait ?? 1200);
  const after = page.url();
  const requests = since();
  const failed = requests.filter((c) => c.status >= 400);
  const navigated = before !== after;

  const detail = [
    navigated ? `→ ${after.replace(APP, "")}` : "",
    requests.length ? `${requests.length} req` : "no request",
    failed.length ? `⚠ ${failed.map((f) => `${f.method} ${f.status}`).join(", ")}` : "",
  ]
    .filter(Boolean)
    .join(" · ");

  if (failed.length) note("FAIL", label, detail);
  else if (expect.navigates && !navigated) note("FAIL", label, `did not navigate · ${detail}`);
  else if (expect.requests && requests.length === 0) note("FAIL", label, "fired no request");
  else note("ok", label, detail);
};

try {
  // ── login form ──────────────────────────────────────────────────────────
  step("login form");
  await page.goto(APP, { waitUntil: "domcontentloaded" });
  await page.waitForSelector("#email");

  await page.fill("#email", EMAIL);
  await page.fill("#password", "wrong-password-entirely");
  await page.click('button[type="submit"]');
  await settle(1500);
  const badLogin = await page.locator(".error-note").count();
  note(badLogin ? "ok" : "FAIL", "Login — wrong password",
       badLogin ? "shows an error" : "no error shown to the user");

  step("register toggle");
  await page.click(".login__switch");
  await settle(400);
  const orgVisible = await page.locator("#org").count();
  note(orgVisible ? "ok" : "FAIL", "Login — create-organisation toggle",
       orgVisible ? "reveals org field" : "org field did not appear");
  await page.click(".login__switch");
  await settle(300);

  await page.fill("#email", EMAIL);
  await page.fill("#password", PASSWORD);
  await clickAndReport(page.locator('button[type="submit"]'), "Login — sign in",
                       { navigates: true, requests: true, wait: 2500 });
  await page.waitForSelector(".ledger");

  // ── top rule ────────────────────────────────────────────────────────────
  await clickAndReport(page.locator('.top-rule__link:has-text("Upload")'), "Nav — Upload",
                       { navigates: true });
  await page.waitForSelector(".drop");
  await clickAndReport(page.locator('.top-rule__link:has-text("Documents")'), "Nav — Documents",
                       { navigates: true });
  await page.waitForSelector(".ledger");

  // ── dashboard ───────────────────────────────────────────────────────────
  step("filters");
  await page.selectOption('select[aria-label="Filter by status"]', "approved");
  await settle(1500);
  const approvedRows = await page.locator(".ledger__row").count();
  note(approvedRows > 0 ? "ok" : "FAIL", "Dashboard — status filter",
       `${approvedRows} rows for "approved"`);

  await page.selectOption('select[aria-label="Filter by status"]', "");
  await settle(1200);

  step("search");
  await page.fill('input[aria-label="Search"]', "Kaneko");
  await settle(1800);
  const searchRows = await page.locator(".ledger__row").count();
  note(searchRows > 0 ? "ok" : "FAIL", "Dashboard — search", `${searchRows} rows for "Kaneko"`);
  await page.fill('input[aria-label="Search"]', "");
  await settle(1500);

  // Export buttons — disabled until an approved document is selected.
  const exportCsv = page.locator('button:has-text("Export CSV")');
  note((await exportCsv.isDisabled()) ? "ok" : "FAIL", "Dashboard — Export CSV disabled with no selection",
       (await exportCsv.isDisabled()) ? "correctly disabled" : "enabled with nothing selected");

  // Select by filename, not by the green status badge: `statusState` returns
  // "verified" for an *approved* document AND for a needs_review one with zero
  // flags, so the badge alone does not identify an exportable row.
  step("select approved row");
  const approvedCheckbox = approvedDoc
    ? page.locator(`input[aria-label="Select ${approvedDoc.filename}"]`)
    : page.locator("input[data-none]");
  if (await approvedCheckbox.count()) {
    await approvedCheckbox.check();
    await settle(600);
    note((await exportCsv.isEnabled()) ? "ok" : "FAIL",
         "Dashboard — Export enables after selecting approved", "");
    await clickAndReport(exportCsv, "Dashboard — Export CSV", { requests: true, wait: 2500 });
    await clickAndReport(page.locator('button:has-text("Export JSON")'),
                         "Dashboard — Export JSON", { requests: true, wait: 2500 });
  }

  // Selecting a NON-approved document then exporting is the interesting case:
  // the server refuses, and the user must be told.
  step("export non-approved");
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.waitForSelector(".ledger");
  const queriedCheckbox = flaggedDoc
    ? page.locator(`input[aria-label="Select ${flaggedDoc.filename}"]`)
    : page.locator("input[data-none]");
  if (await queriedCheckbox.count()) {
    await queriedCheckbox.check();
    await settle(400);
    const stillDisabled = await exportCsv.isDisabled();
    note(stillDisabled ? "ok" : "WARN",
         "Dashboard — Export with only a queried document selected",
         stillDisabled ? "stays disabled" : "enabled — will 422 on click");
    if (!stillDisabled) {
      await clickAndReport(exportCsv, "Dashboard — Export CSV (queried doc)", { wait: 2500 });
      const shown = await page.locator(".error-note").count();
      note(shown ? "ok" : "FAIL", "Dashboard — export failure is surfaced",
           shown ? "error shown" : "nothing shown to the user");
    }
  }

  // Row click → review
  step("row click");
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.waitForSelector(".ledger");
  await clickAndReport(page.locator(".ledger__row").first(), "Dashboard — row opens document",
                       { navigates: true, wait: 2500 });

  // ── review screen ───────────────────────────────────────────────────────
  if (flaggedDoc) {
    await page.goto(`${APP}/documents/${flaggedDoc.id}/review`, { waitUntil: "domcontentloaded" });
    await page.waitForSelector(".review__fields");
    await settle(2000);

    for (const level of ["100%", "150%", "Fit"]) {
      await clickAndReport(page.locator(`.doc-pane__zoom-btn:has-text("${level}")`),
                           `Review — zoom ${level}`, { wait: 500 });
    }

    await clickAndReport(page.locator('button:has-text("Add a row")'),
                         "Review — Add a row", { requests: true, wait: 2000 });

    const deleteBtn = page.locator(".li__delete").last();
    if (await deleteBtn.count()) {
      await clickAndReport(deleteBtn, "Review — delete row", { requests: true, wait: 2000 });
    }

    const approveBtn = page.locator('.review__footer button:has-text("Approve")');
    note((await approveBtn.isDisabled()) ? "ok" : "FAIL",
         "Review — Approve blocked while flagged",
         (await approveBtn.isDisabled())
           ? `title: ${await approveBtn.getAttribute("title")}`
           : "ENABLED despite flagged fields");

    await clickAndReport(page.locator(".review__back"), "Review — back arrow",
                         { navigates: true, wait: 1500 });
  }

  // Reprocess, on a document where it is legal.
  if (cleanDoc ?? flaggedDoc) {
    const target = cleanDoc ?? flaggedDoc;
    await page.goto(`${APP}/documents/${target.id}/review`, { waitUntil: "domcontentloaded" });
    await page.waitForSelector(".review__fields");
    await settle(1500);
    await clickAndReport(page.locator('button:has-text("Reprocess")'),
                         "Review — Reprocess", { requests: true, wait: 4000 });
  }

  // Approve a clean document end to end.
  if (cleanDoc) {
    await page.goto(`${APP}/documents/${cleanDoc.id}/review`, { waitUntil: "domcontentloaded" });
    await page.waitForSelector(".review__fields");
    await settle(2000);
    const approveBtn = page.locator('.review__footer button:has-text("Approve")');
    if (await approveBtn.isEnabled()) {
      await clickAndReport(approveBtn, "Review — Approve (clean document)",
                           { requests: true, navigates: true, wait: 3000 });
    } else {
      note("WARN", "Review — Approve (clean document)",
           `disabled: ${await approveBtn.getAttribute("title")}`);
    }
  }

  // Duplicate banner dismissal.
  const dupDoc = docs.find((d) => d.is_duplicate);
  if (dupDoc) {
    await page.goto(`${APP}/documents/${dupDoc.id}/review`, { waitUntil: "domcontentloaded" });
    await page.waitForSelector(".review__fields");
    await settle(1800);
    const dismiss = page.locator(".banner__dismiss").first();
    if (await dismiss.count()) {
      await clickAndReport(dismiss, "Review — dismiss duplicate banner",
                           { requests: true, wait: 2000 });
    } else {
      note("WARN", "Review — dismiss duplicate banner", "no banner rendered");
    }
  }

  // Multi-page pager.
  if (multiPageDoc && multiPageDoc.page_count > 1) {
    await page.goto(`${APP}/documents/${multiPageDoc.id}/review`, { waitUntil: "domcontentloaded" });
    await page.waitForSelector(".doc-pane__image, .authed-image__pending");
    await settle(2000);
    await clickAndReport(page.locator('[aria-label="Next page"]'), "Review — next page", { wait: 1800 });
    await clickAndReport(page.locator('[aria-label="Previous page"]'), "Review — previous page", { wait: 1800 });
  } else {
    note("WARN", "Review — pager", "no multi-page document in the seed");
  }

  // ── failed document ─────────────────────────────────────────────────────
  if (failedDoc) {
    await page.goto(`${APP}/documents/${failedDoc.id}/review`, { waitUntil: "domcontentloaded" });
    await settle(2500);
    const banner = await page.locator(".banner").count();
    note(banner ? "ok" : "FAIL", "Review — failed document explains itself",
         banner ? "failure banner shown" : "no explanation rendered");
    await clickAndReport(page.locator('button:has-text("Reprocess")'),
                         "Review — Reprocess a failed document", { requests: true, wait: 4000 });
  }

  // ── detail screen ───────────────────────────────────────────────────────
  if (approvedDoc) {
    await page.goto(`${APP}/documents/${approvedDoc.id}`, { waitUntil: "domcontentloaded" });
    await page.waitForSelector(".detail__grid");
    await settle(2000);
    const timeline = await page.locator(".timeline__row").count();
    note(timeline > 0 ? "ok" : "FAIL", "Detail — audit timeline", `${timeline} entries`);
    await clickAndReport(page.locator('button:has-text("Original document")'),
                         "Detail — Original document", { requests: true, wait: 2500 });
  }

  // ── upload screen ───────────────────────────────────────────────────────
  await page.goto(`${APP}/upload`, { waitUntil: "domcontentloaded" });
  await page.waitForSelector(".drop");
  step("upload picker");
  const chooser = page.waitForEvent("filechooser", { timeout: 5000 }).catch(() => null);
  await page.click(".drop");
  note((await chooser) ? "ok" : "FAIL", "Upload — drop zone opens a file picker", "");

  // ── sign out ────────────────────────────────────────────────────────────
  await page.goto(`${APP}/documents`, { waitUntil: "domcontentloaded" });
  await page.waitForSelector(".ledger");
  await clickAndReport(page.locator(".top-rule__signout"), "Nav — Sign out",
                       { navigates: true, wait: 2000 });
  const backAtLogin = await page.locator("#email").count();
  note(backAtLogin ? "ok" : "FAIL", "Sign out returns to login",
       backAtLogin ? "login form shown" : "did not return to login");
} finally {
  await browser.close();
}

// ── report ─────────────────────────────────────────────────────────────────

const width = Math.max(...results.map((r) => r.control.length)) + 2;
console.log("\nINTERACTION AUDIT\n" + "─".repeat(96));
for (const r of results) {
  const mark = r.status === "ok" ? "  ok  " : r.status === "WARN" ? " WARN " : " FAIL ";
  console.log(`${mark} ${r.control.padEnd(width)} ${r.detail}`);
}

const failures = results.filter((r) => r.status === "FAIL");
const warnings = results.filter((r) => r.status === "WARN");
console.log("─".repeat(96));
console.log(`${results.length} controls · ${failures.length} failed · ${warnings.length} warnings`);

if (problems.length) {
  console.log("\nCONSOLE / PAGE ERRORS");
  for (const p of [...new Set(problems)]) console.log(`  ${p}`);
}

process.exit(failures.length ? 1 : 0);
