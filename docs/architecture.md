# Architecture

## The shape of the problem

Extracting data from an invoice is two problems wearing one coat.

**Reading the page** is unbounded. Every supplier lays out their invoice
differently; totals are right-aligned under a rule, or in a box, or repeated
twice; tables wrap; scans are skewed. No rule set covers it, and a vision model
handles it well.

**Checking the result** is bounded. Does the column of figures add up? Is the
due date after the issue date? Is that currency code real? These have exactly
one correct answer, and asking a language model is both slower and less reliable
than computing it.

The system splits along that seam. A model transcribes; deterministic Python
decides whether to believe it.

## Pipeline

```
        ┌──────────────┐
 file → │  preprocess  │  page images + positioned text layer
        └──────┬───────┘
               ▼
        ┌──────────────┐
        │   classify   │  one word from a closed set (cheap model)
        └──────┬───────┘
               ▼
        ┌──────────────┐
        │   extract    │  vision model → values + verbatim snippets
        └──────┬───────┘
               ▼
        ┌──────────────┐
        │    ground    │  is each snippet actually on the page?
        └──────┬───────┘
               ▼
        ┌──────────────┐
        │   validate   │  pure functions: arithmetic, dates, formats
        └──────┬───────┘
               ▼
        ┌──────────────┐
        │  confidence  │  additive penalties → one score per field
        └──────┬───────┘
               ▼
        ┌──────────────┐
        │   persist    │  raw response, fields, vendor, duplicates
        └──────────────┘
                        → always `needs_review`, never auto-approved
```

### 1. Preprocess

Renders every page to PNG and builds a **positioned text layer** — word-level
spans with coordinates normalised to 0–1 against page dimensions.

Native PDF text where it exists, OCR where it does not. Normalised coordinates
mean the frontend can draw a highlight box at any zoom without asking the server
to recompute anything.

Rasterisation is unconditional. Vision materially outperforms text-only
extraction where layout carries meaning, and it does on nearly every invoice.
The text layer's job starts one stage later.

### 2. Classify

One call to a cheap model, returning one word from `invoice | receipt |
purchase_order | unknown`.

Worth the fraction of a cent because a delivery note run through the invoice
schema produces an invoice-shaped object full of confident nonsense — and every
downstream signal *agrees* with it, because the values really are on the page.
They are just not the values they were labelled as. `unknown` routes to a human.

### 3. Extract

Page images plus the text layer plus a strict JSON schema. The prompt's most
important instruction, stated twice because it is the highest-value line in it:

> RETURN null FOR ANYTHING NOT CLEARLY PRESENT ON THE DOCUMENT.
> NEVER INFER. NEVER ESTIMATE. NEVER CALCULATE A MISSING VALUE FROM OTHER FIELDS.

Every non-null value must come back with a `source_snippet` — the verbatim run
of text the model read it from. That requirement is the whole basis of the next
stage.

One retry on a parse failure, with the parser's own complaint appended. Not a
loop: a model that has produced malformed output twice against a
schema-constrained request is failing at something a third attempt will not fix.

### 4. Ground — the hallucination check

Every snippet is looked for in the document's text layer.

- **Exact pass** against a whitespace-squashed index. Catches tokenisation
  differences: the text layer may hold `4,` and `820.00` where the model wrote
  `4,820.00`.
- **Fuzzy pass** at a similarity cutoff of 88. Calibrated deliberately — one
  OCR character confusion scores ~94 and passes; three score ~83 and fail. Text
  that damaged is not evidence of anything.

A value whose snippet cannot be found is the strongest hallucination signal
available without model logprobs, and it costs a field nearly half its
confidence on that basis alone.

It is a **penalty, not a rejection**. A poor text layer is a plausible innocent
explanation, so the value goes to a human rather than being thrown away.

### 5. Validate

Pure functions over a plain dataclass. No I/O, no ORM, no clock they were not
handed — which is why they are exhaustively unit-testable, including at exactly
the tolerance boundary.

| Rule | Catches |
|---|---|
| `line_items_sum_matches_subtotal` | a dropped or duplicated row |
| `subtotal_plus_tax_equals_total` | a transposed digit in the total |
| `line_item_arithmetic` | qty × price ≠ amount, per row |
| `value_may_be_missing` | the label is on the page but nothing was extracted |
| `issue_date_not_future` / `due_date_after_issue_date` | date-order errors |
| `date_is_unambiguous` | `12/03/2026` — flagged, not guessed |
| `required_fields_present` | a missing mandatory field |
| `currency_is_valid_iso_or_symbol` | an unrecognised currency |
| `total_is_positive` | a credit note filed as an invoice |
| `invoice_number_format_plausible` | the *label* returned instead of the value |

Messages state the numbers: *"Line items sum to 4,760.00 — off by 60.00 from the
subtotal of 4,820.00"*, never *"validation failed"*. They are rendered verbatim
in the review pane, so they are written for the person fixing the problem.

`value_may_be_missing` closes the one gap grounding cannot see. Grounding checks
whether a returned value is real; it says nothing about a value that was never
returned. A dropped field is indistinguishable from a genuinely absent one —
unless you go back to the text layer and notice the label sitting there.

### 6. Confidence

A deliberately simple additive penalty model.

```
score = 1.0
  − 0.45  the snippet was not found in the document
  − 0.40  a validation rule is violated
  − 0.15  a validation rule warns
  − 0.20  the value does not parse as its declared type
  − 0.20  this vendor's version of this field has been corrected twice before
  − 0.05  the snippet matched only fuzzily
```

`needs_review = score < 0.85`.

Not learned, on purpose. A reviewer asking "why is this flagged?" gets an answer
made of sentences — *not found in the document text*, *the arithmetic does not
hold*, *this supplier's dates have been corrected before*. A calibrated model
nobody can interrogate would be worse for this product even if it scored better.

Two calibration decisions the evaluation harness forced:

- **An absent optional field is a correct answer, not a gap.** The prompt tells
  the model to return null for anything not on the page; scoring that as a
  failure put an empty *Discount* row in front of a reviewer on every invoice
  that simply has no discount. Fixing it moved the false-flag rate on digital
  PDFs from 19% to 2.4%.
- **The vendor-history penalty is 0.20, not 0.15.** At 0.15 it landed *exactly*
  on the threshold, so vendor memory could never flag anything on its own —
  which was the entire point of the feature.

### 7. Persist

Raw model response stored verbatim on an append-only `extractions` row.
Reprocessing inserts a new row and never overwrites the old one, so the response
that produced any given set of values stays recoverable.

Then normalised fields and line items, vendor upsert, and cross-document checks:
exact-hash duplicate, same invoice number re-submitted, near-duplicate on fuzzy
vendor + total + date, bank-detail change, and amount anomaly (>3σ from the
supplier's history, minimum 5 prior documents).

Those surface as **document-level banners**, never as field errors. A reviewer
looking at a red *Total* hunts for a wrong number; the number is fine, and what
is actually wrong is that this invoice was already paid last month.

## Design commitments

### A document never stays in `processing`

Every exit path from the orchestrator writes a terminal status. The bare
`except Exception` there is the point of the function, not an oversight — a
document stuck mid-pipeline shows a reviewer a spinner, they assume the system
is working, and the invoice quietly never gets paid.

### Approval is never automatic

A document where every field is verified still lands in `needs_review` with zero
flags, and a person clicks Approve. Not caution for its own sake: the value of
this system is that a human is accountable for what enters the ledger, and a
machine that approves its own work removes exactly that.

### The original value is never overwritten

`fields.value` is what the model transcribed. `fields.corrected_value` is what a
person put right. The gap between them is the audit record and the training
signal; overwriting would destroy both.

### Cross-org access is impossible at the query layer

Route handlers never write a bare `select()` against an org-owned table. They
hold a `Scope` and call `scope.query(Model)`, which pre-filters by
`org_id` and raises a `TypeError` if the model has no such column.

Cross-org reads return **404, never 403** — a 403 confirms the record exists,
which is itself information the caller must not have. An integration test
asserts this on every scoped route, and a second test fails the build if a new
scoped route is added without one.

### Portable column types

Production is Postgres: `JSONB`, native `uuid`. The models declare portable
types specialised via `with_variant`, so the test suite runs against in-memory
SQLite in seconds with no container — while production keeps the Postgres
behaviour. A migration test asserts the hand-written Alembic revision and the
models agree (zero autogenerate diff).

## Stack, and why

| Choice | Reason |
|---|---|
| **FastAPI** | Pydantic request/response models generate the OpenAPI schema and validate at the boundary from one definition. |
| **SQLAlchemy 2.0 + Alembic** | Typed `Mapped[]` models; migrations are reviewable SQL rather than an ORM guess at runtime. `create_all` appears exactly once, in the test fixtures. |
| **Postgres** | `JSONB` for raw responses and bounding boxes, real transactions for the correction-plus-audit invariant. |
| **Redis + RQ** | Extraction is slow and I/O-bound; the upload request must return immediately. RQ over Celery because the job graph is one task. |
| **PyMuPDF** | Fast rasterisation *and* word-level positions with coordinates from the same library — the text layer and the page image are guaranteed to agree. |
| **rapidfuzz** | The fuzzy grounding pass; C++-backed, so scanning every candidate window is not the bottleneck. |
| **React + Vite, no UI kit** | The design brief bans nearly every default a component library ships. Fighting one would have cost more than the ~600 lines of CSS this took. |
| **Vanilla CSS with custom properties** | The design system is 40 tokens. A utility framework would have added a build step and a vocabulary without removing any decisions. |

## Request flow

```
POST /api/v1/documents
  → validate mime, size, magic bytes
  → sha256 → duplicate check within org
  → store bytes, insert row (status: uploaded)
  → audit entry
  → enqueue                                    202, immediately

worker
  → status: processing
  → pipeline stages
  → status: needs_review | failed              never stuck

GET /api/v1/documents/{id}
  → fields + line items + reconciliation + bboxes + flags

PATCH /api/v1/fields/{id}
  → set corrected_value (value untouched)
  → record correction against the vendor
  → audit entry, same transaction
  → revalidate the WHOLE document
  → return every affected field + fresh reconciliation
```

Whole-document revalidation is not overkill. Changing the tax amount changes
whether the total reconciles, which changes the confidence of a field the
reviewer never touched. Returning only the edited field would leave the screen
showing arithmetic that no longer holds.

## Known limitations

- **OCR quality bounds everything on scans.** Where Tesseract is unavailable or
  the scan is poor, nothing grounds, so every value is correctly flagged — the
  system degrades to "a human checks all of it" rather than to silent errors.
  Honest, but it is not free.
- **Single-currency per document.** An invoice quoting two currencies is
  extracted against one, and the reconciliation will not balance.
- **`$` is assumed to be USD.** CAD, AUD, SGD and others share the glyph, which
  is why `currency` is a reviewed field rather than a trusted one.
- **Line-item matching is positional.** A supplier who reorders rows between two
  otherwise identical invoices defeats the near-duplicate check.
- **The anomaly check needs history.** Under five prior documents from a
  supplier, it does not fire at all — deliberately, because a standard deviation
  from two samples flags the third one nearly every time and teaches reviewers
  to dismiss the banner without reading it.
- **No streaming for very large PDFs.** A 20-page scan is fully rasterised in
  memory; the page limit exists to bound that.
