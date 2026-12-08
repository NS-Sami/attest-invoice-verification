<div align="center">

# Attest

### Business documents → structured data that carries its own evidence.

Every extracted value has a confidence score, the verbatim text it was read from,
and a bounding box on the page it came from.
Values the system can't vouch for go to a human. The rest don't.

[![tests](https://img.shields.io/badge/tests-276%20passing-14684A?style=flat-square)](#tested)
[![coverage](https://img.shields.io/badge/pipeline%20coverage-80%25-14684A?style=flat-square)](#tested)
[![error catch rate](https://img.shields.io/badge/error%20catch%20rate-100%25-14684A?style=flat-square)](#measured)
[![python](https://img.shields.io/badge/Python-3.12-10141F?style=flat-square)](#stack)
[![fastapi](https://img.shields.io/badge/FastAPI-10141F?style=flat-square)](#stack)
[![react](https://img.shields.io/badge/React-19-10141F?style=flat-square)](#stack)
[![postgres](https://img.shields.io/badge/Postgres-16-10141F?style=flat-square)](#stack)

</div>

---

## The problem

An AI that reads invoices at 95% accuracy sounds good until you do the arithmetic.

At a thousand invoices a month that's **fifty wrong numbers entering an accounting ledger — and nobody knows which fifty.**

The dangerous failure in financial extraction isn't being wrong. It's being wrong *confidently and silently*. Ask a language model for an invoice total and it will essentially always return a plausible one, whether or not that number is printed on the page.

Attest is built on the opposite claim: **the system knows when it doesn't know.**

> A system with 91% field accuracy and a 97% error catch rate is worth far more than one with 95% accuracy that fails silently.
> The first one's mistakes land in front of a person. The second one's land in a ledger.

---

## The review screen

<img src="docs/screenshots/review.png" alt="The review screen: document on the left, extracted fields on the right, verification margin down every row" />

Document left, fields right. The **3px bar on the left edge of every row** is the verification margin — green means the system checked it and stands behind it, amber means a person should look, red means a rule is violated. It sits in the same place on every screen and always means the same thing.

Colour is reserved for that, and nothing else. Buttons are ink, links are ink, headings are ink — so a reviewer's eye lands on exactly one thing: what needs attention.

### The signature element

<img src="docs/screenshots/reconciliation-strip.png" alt="The reconciliation strip showing 14,220.00 + 2,844.00 ≠ 18,504.00, off by 1,440.00" />

The document's arithmetic as a live equation. It recalculates on every keystroke and flips red → green the instant it balances — 180ms, the only animated element in the entire product.

That screenshot is a real catch. The model read the total as `18,504.00`; the line items and tax say `17,064.00`. A transposed digit, invisible to a human skim, caught by arithmetic that never gets tired.

**`Tab` moves to the next *queried* field**, skipping verified ones. A reviewer is triaging exceptions, not reading a form. On a document with three flags that's three keystrokes instead of seventeen.

---

## How it works

<img src="docs/screenshots/flow-diagram.png" alt="How a document moves through the system: upload, check file, read text, AI extraction, grounding, arithmetic checks, per-field scoring, human review of flagged fields only, human approval" width="820" />

Extracting from an invoice is two problems wearing one coat.

|  | Problem | Solved by |
|---|---|---|
| **Reading the page** | Unbounded — every supplier's layout differs, tables wrap, scans skew. No rule set covers it. | A vision model |
| **Checking the result** | Bounded — does the column add up, is the due date after the issue date, is that a real currency code. Exactly one right answer. | Deterministic Python |

**A model transcribes. Deterministic code decides whether to believe it.**

### The idea that makes it work

The extraction prompt requires the model to return, alongside every value, **the verbatim snippet of text it read that value from.**

That claim is checkable. The grounding stage searches the document's own text layer for the snippet — exact match first, then fuzzy at a similarity cutoff of 88, calibrated so one OCR character confusion passes at ~94 and three fail at ~83.

A value whose snippet **cannot be found in the document** is the strongest hallucination signal available without model logprobs. It costs that field nearly half its confidence on that basis alone — enough to push it in front of a person.

It's a **penalty, not a rejection**. A poor text layer is a plausible innocent explanation, so the value goes to review rather than being thrown away.

### What the deterministic layer catches

| Check | The real failure it catches |
|---|---|
| Line items vs subtotal | a dropped or duplicated row |
| Subtotal + tax = total | **a transposed digit in the total** |
| qty × price = amount, per row | a misread unit price |
| Snippet not found on the page | an invented bank account or tax ID |
| Label on the page, no value extracted | a **dropped** field — the one thing grounding can't see |
| `12/03/2026` | flagged as ambiguous, **not guessed** |
| sha256 · vendor+number · fuzzy vendor+total+date | the same invoice paid twice |
| Bank fingerprint changed | supplier payment-detail fraud |
| >3σ from vendor history | an unusual amount |

Every message states its numbers — *"Line items sum to 4,760.00 — off by 60.00 from the subtotal of 4,820.00"*, never *"validation failed"*. They render verbatim in the review pane, so they're written for the person fixing them.

---

## Measured

`make eval` runs the full pipeline over a 22-document corpus: **10 currencies, 4 layouts, 4 degraded scans, European decimal commas, ambiguous dates, a 28-row multi-page invoice, and 9 deliberately injected realistic extraction errors.**

<div align="center">

### Error catch rate: **100%** — 6 of 6 wrong values flagged, 0 slipped through

</div>

| Metric | Result | Meaning |
|---|---:|---|
| **Error catch rate** | **100%** | Of 6 genuinely wrong values, 6 reached a human. |
| False flag rate *(digital)* | **2.4%** | Correct values flagged unnecessarily — the cost of that vigilance. |
| Field accuracy | 97.2% | Exact match after normalisation, over 211 fields. |
| Grounding rate *(digital)* | 97.7% | Non-null values located in the document's text layer. |
| Auto-pass rate *(digital)* | 55.6% | Documents needing no human attention at all. |
| Line-item F1 | 0.990 | P 0.990 · R 0.990 over 101 rows. |
| Mean latency | 317 ms | Per document, excluding the model call. |

<details>
<summary><b>Digital PDFs vs scans — reported separately, on purpose</b></summary>

<br>

Grounding needs a text layer. A digital PDF has one; a scan has only what OCR recovers, and where OCR is unavailable it has none — so every value on it is correctly *unverifiable*, and correctly flagged. One blended false-flag number would hide which is being measured.

| | Docs | Field accuracy | Error catch | False flag | Grounding | Auto-pass |
|---|---:|---:|---:|---:|---:|---:|
| Digital | 18 | 96.6% | **100%** | 2.4% | 97.7% | 55.6% |
| Scanned | 4 | 100% | **100%** | 100% | 0% | 0% |

<img src="docs/screenshots/review-scan.png" alt="A degraded scan where nothing could be grounded, so every field is flagged" />

That's the scanned column in the interface. With no text layer the system refuses to vouch for anything and hands the whole document to a person. Correct behaviour — and not free.

</details>

<details>
<summary><b>What "replay mode" measures, and what it doesn't</b></summary>

<br>

`make eval` runs in **replay mode**: the pipeline is driven by recorded model responses in `eval/dataset/*.response.json`, which contain deliberately injected realistic errors — a transposed digit, a subtotal read from the wrong row, a hallucinated tax ID, an inferred due date, a dropped line item.

This measures the **detection layer** — grounding, validation, confidence — under exactly reproducible conditions, with no API key and no run-to-run variance.

**Field accuracy in this mode is a property of the recordings, not of a live model. Error catch rate is a property of this system.** The headline number is the honest one.

`make eval-live` calls a real model. That mode's field accuracy *is* a statement about a model — it costs money and moves between runs.

</details>

### Two of these numbers exist because the harness was built *before* the UI

That ordering is the whole reason to do it that way.

1. **Every legitimately-absent optional field was being flagged.** The prompt correctly returns `null` for a discount that isn't on the invoice, and the confidence stage was punishing it for that — putting an empty *Discount* row in front of a reviewer on every single document. Fixing it moved the digital false-flag rate from **19% → 2.4%**.
2. **The vendor-memory penalty was a no-op.** At 0.15 it landed *exactly* on the 0.85 threshold, so a field a supplier had already fooled us on twice would pass anyway. Raised to 0.20 so it can flag on its own signal.

Neither is visible without measurement. Both would have shipped.

---

## The rest of the product

<table>
<tr>
<td width="50%"><img src="docs/screenshots/dashboard.png" alt="Dashboard: dense ledger table with four factual figures above it" /></td>
<td width="50%"><img src="docs/screenshots/upload.png" alt="Upload screen with a single drop zone" /></td>
</tr>
<tr>
<td><b>Dashboard</b> — a dense ledger table, not a card grid. Four small factual figures in one strip. Figures right-align in tabular numerals.</td>
<td><b>Upload</b> — one drop zone. Status <i>words</i>, not chips. Rejections state the numbers: <code>32 MB — the limit is 25 MB.</code></td>
</tr>
</table>

<img src="docs/screenshots/detail.png" alt="Document detail: read-only extracted data, original document, and the full audit timeline" />

**Document detail** — read-only, with the full audit timeline beneath: timestamp, actor, and before→after with the old value struck through. Accounting requires provenance, so nothing is ever overwritten.

The full design rationale — including the self-critique that deleted a sidebar, four stat cards, and all ambient animation — is in **[docs/design-plan.md](docs/design-plan.md)**.

---

## Quick start

**No API key needed.** `LLM_PROVIDER=mock` replays recorded responses, so the whole stack — seeded data and eval harness included — runs offline.

### Without Docker

```bash
make install       # venv + npm install
make seed-local    # demo org with documents in every state
make api-local     # → http://localhost:8000   (interactive docs at /docs)
make web           # → http://localhost:5173
```

### With Docker

```bash
cp .env.example .env
make dev           # postgres, redis, api, worker, frontend
make seed
```

```
Demo credentials
  admin@attest.demo     / attest-demo-2026
  reviewer@attest.demo  / attest-demo-2026
  viewer@attest.demo    / attest-demo-2026
```

<details>
<summary>Every make target</summary>

<br>

```
make dev            Full stack via Docker
make seed           Demo org with documents in every state
make test           Backend + frontend suites
make eval           Measure the detection layer (no API key)
make eval-live      Measure a real model (costs money)
make eval-dataset   Regenerate the synthetic corpus
make lint           ruff + tsc
make migrate        Apply migrations
make clean          Tear down and delete volumes
```

</details>

---

## Tested

```
276 tests passing  ·  80% coverage on pipeline/ and services/
```

| Suite | Covers |
|---|---|
| **Unit** | Every validation rule *including at exactly the tolerance boundary*; confidence across all signal combinations; grounding for exact / fuzzy / whitespace-variant / genuinely-absent; normalisation over `1,234.56`, `1.234,56`, `1 234,56`, `1,23,456.78`, `৳1234`, `(1,234.56)`, `12/03/2026` vs `2026-03-12`. |
| **Integration** | Full pipeline against real PDFs with recorded responses; upload validation (oversized, wrong mime, magic-byte mismatch, corrupt, page-count); approval blocked while flagged; audit entries for every mutation; duplicate detection; vendor memory across documents. |
| **Org isolation** | Asserted on **every** org-scoped route — plus a meta-test that fails the build if a new scoped route is added without one. |
| **Frontend** | Reconciliation strip in all states; field-row verification states; bbox coordinate mapping; commit-on-blur semantics; authenticated image loading. |

<details>
<summary><b>Notable: cross-org access returns 404, never 403</b></summary>

<br>

A 403 confirms the record exists, which is itself information the caller must not have.

Enforced at the **query layer** — route handlers hold a `Scope` and call `scope.query(Model)`, which pre-filters by `org_id` and raises `TypeError` if the model has no such column. There is no supported path to a bare unscoped `select()` against an org-owned table.

</details>

---

## Stack

| Layer | Choice | Why this one |
|---|---|---|
| API | **FastAPI** + Pydantic v2 | One model definition drives validation *and* the OpenAPI schema. |
| ORM | **SQLAlchemy 2.0** + Alembic | Typed `Mapped[]`; migrations are reviewable SQL. `create_all` appears once, in test fixtures. |
| DB | **Postgres 16** | `JSONB` for raw responses and bboxes; real transactions for the correction+audit invariant. |
| Queue | **Redis** + RQ | Extraction is slow and I/O-bound; upload must return immediately. |
| Documents | **PyMuPDF** | Rasterisation *and* word-level positions from one library, so page image and text layer are guaranteed to agree. |
| Matching | **rapidfuzz** | C++-backed, so scanning every candidate window isn't the bottleneck. |
| LLM | **Anthropic** (adapters for OpenAI, Gemini, mock) | Swapping providers is one env var. Retries with full-jitter backoff live in the client, not the SDK, so every provider behaves identically. |
| Frontend | **React 19** + Vite + TypeScript | Strict mode, no `any`. |
| Styling | **Vanilla CSS**, 40 custom properties | The design brief bans nearly every default a UI kit ships. Fighting one would have cost more than the ~600 lines this took. |

---

## Layout

```
backend/app/
  pipeline/     preprocess · classify · extract · ground · validate · confidence
                ↳ pure functions, no I/O, exhaustively unit-tested
  services/     llm (4 providers) · storage (local/S3) · duplicates · vendor memory
  api/          routes, serializers
  db/           SQLAlchemy models, portable types, Alembic
frontend/src/
  components/   primitives · review (strip, doc pane, field row, line items)
  pages/        Login · Upload · Dashboard · Review · Detail
  styles/       tokens.css — the whole design system
eval/
  generate_dataset.py   22 synthetic invoices + exact ground truth
  run_eval.py           the metrics above
```

**[Architecture](docs/architecture.md)** · **[Design rationale](docs/design-plan.md)** · **[API reference](docs/api.md)**

---

## Honest limitations

Written down because a portfolio project claiming no weaknesses is claiming it wasn't measured.

- **OCR quality bounds everything on scans.** Where Tesseract is unavailable or the scan is poor, nothing grounds — every value is flagged and the whole document goes to a human. Correct, but not free.
- **`$` is assumed to be USD.** CAD, AUD, SGD and others share the glyph. Exactly why `currency` is a reviewed field rather than a trusted one.
- **Single currency per document.** An invoice quoting two won't reconcile.
- **Only invoices are fully supported.** The classifier recognises receipts and purchase orders, but one extraction schema exists.
- **The anomaly check needs history** — under 5 prior documents from a supplier it doesn't fire, deliberately. A standard deviation from two samples flags the third one nearly every time and teaches reviewers to ignore the banner.
- **Line-item matching is positional**, so a supplier who reorders rows between two otherwise identical invoices defeats the near-duplicate check.
- **Field accuracy in replay mode reflects the recorded responses, not a live model.** Stated again because it's the number most likely to be misread.

---

## Deployment

Targets Railway, Render or Fly.io. Needs managed Postgres, managed Redis, S3-compatible storage, and `api`/`worker` as separate processes from one image.

```bash
make build           # production images
make deploy-migrate  # migrations as a release step, never on container start
```

Structured JSON logs to stdout. `/health/ready` checks database, queue and storage and returns 503 if any is down. CORS origins are explicit — no wildcard. Secrets come from the platform's secret store.

<div align="center">
<br>

**Md. Asif Hossain** · East West University, Dhaka
<br>


</div>
