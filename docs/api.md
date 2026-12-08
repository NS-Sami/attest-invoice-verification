# API reference

Base path `/api/v1`. Bearer auth on everything except `/health` and `/auth/*`.

Interactive docs — generated from the Pydantic models, so they cannot drift from
the implementation — are at **`/docs`** when the API is running.

## Errors

Every error is RFC 7807 `application/problem+json`. Branch on `type`, not on the
prose in `detail`.

```json
{
  "type": "validation_error",
  "title": "The request could not be processed",
  "status": 422,
  "detail": "“abc” is not a number.",
  "errors": { "amount": ["Enter a number."] },
  "instance": "/api/v1/documents/…/line-items/…"
}
```

| `type` | Status | Meaning |
|---|---:|---|
| `validation_error` | 422 | A value in the request was not accepted. |
| `unauthenticated` | 401 | Missing, expired or invalid token. |
| `forbidden` | 403 | Authenticated, but the role does not permit it. |
| `not_found` | 404 | Does not exist — **or belongs to another organisation**. |
| `conflict` | 409 | Conflicts with current state (approving while flagged). |
| `payload_too_large` | 413 | Over `MAX_UPLOAD_MB`. |
| `unsupported_media_type` | 415 | Not a PDF or supported image. |
| `pipeline_error` | 500 | Processing failed; `detail` is written for a human. |
| `service_unavailable` | 503 | A dependency is down. |

> Cross-organisation access returns **404, never 403**. A 403 would confirm the
> record exists, which is itself information the caller must not have.

---

## Auth

```http
POST /auth/register   { email, password, org_name }  → 201 { user, access_token, refresh_token }
POST /auth/login      { email, password }            → 200 { user, access_token, refresh_token }
POST /auth/refresh    { refresh_token }              → 200 { access_token }
GET  /auth/me                                        → 200 { user, organization }
POST /auth/users      { email, password, org_name }  → 201 { user }      (admin only)
```

`register` creates the organisation and its first user, who is necessarily an
admin. On `/auth/users`, `org_name` carries the **role** for the new teammate
(`admin` | `reviewer` | `viewer`); the user always joins the caller's org.

Login returns the same message and takes the same code path whether the email
is unknown or the password is wrong — anything else is an account-enumeration
oracle.

### Roles

| | Upload | Correct | Approve | Read | Export | Manage users |
|---|:--:|:--:|:--:|:--:|:--:|:--:|
| `admin` | ● | ● | ● | ● | ● | ● |
| `reviewer` | ● | ● | ● | ● | ● | |
| `viewer` | | | | ● | ● | |

---

## Documents

### `POST /documents` — 202

`multipart/form-data`, field `files`, 1–20 files.

Validates mime type, size, **magic bytes** (a `.exe` renamed to `.pdf` arrives
with whatever content type the client chose), and page count.

A rejected file does not fail the batch — each row reports its own outcome, so
the user is never left guessing which of twenty files was the problem.

```json
{ "jobs": [
  { "document_id": "…", "filename": "invoice.pdf", "status": "uploaded",  "detail": null },
  { "document_id": "…", "filename": "dup.pdf",     "status": "duplicate", "detail": "The same file was uploaded on 04 Aug 2026 as invoice.pdf. It will still be read." },
  { "document_id": "…", "filename": "huge.pdf",    "status": "rejected",  "detail": "32 MB — the limit is 25 MB." }
]}
```

Duplicates are **still stored and still processed** — the reviewer needs to
compare the two.

### `GET /documents`

`?status= &doc_type= &vendor_id= &date_from= &date_to= &q= &ids= &page= &page_size=`

`q` searches filename, vendor name, and indexed field values (invoice number, PO
number) — a reviewer looking for `KT-2026-0412` is searching for the invoice
number, not whatever filename it was saved under.

`ids` is a comma-separated list, used by the upload screen to poll. It is scoped
like everything else.

Returns `{ items: DocumentSummary[], total, page, page_size }`.

### `GET /documents/{id}`

The review screen's entire payload in one request.

```json
{
  "document": { "id": "…", "status": "needs_review", "page_count": 1, … },
  "fields": [ Field ],
  "line_items": [ LineItem ],
  "vendor": { "name": "Kaneko Trading Co., Ltd.", "document_count": 3, … },
  "reconciliation": Reconciliation,
  "flags": [ Flag ],
  "page_images": ["/api/v1/documents/…/pages/1.png"],
  "fields_needing_review": 3,
  "can_approve": false,
  "approve_blocked_reason": "3 fields still need checking."
}
```

#### `Field`

```json
{
  "id": "uuid",
  "field_name": "total_amount",
  "label": "Total",
  "group": "amounts",
  "value": "4820.00",
  "display_value": "$4,820.00",
  "data_type": "currency",
  "confidence": 0.62,
  "needs_review": true,
  "grounded": true,
  "was_corrected": false,
  "source_snippet": "Total Due 4,820.00",
  "bbox": { "page": 1, "x": 0.71, "y": 0.83, "w": 0.18, "h": 0.03 },
  "validation_errors": [
    { "field_name": "total_amount",
      "message": "Line items sum to 4,760.00 — off by 60.00 from the subtotal of 4,820.00.",
      "severity": "error",
      "rule": "line_items_sum_matches_subtotal" }
  ],
  "corrected_value": null,
  "confidence_reasons": ["A validation rule is violated."]
}
```

**`bbox` is normalised 0–1 against page dimensions**, so the frontend overlays a
highlight at any zoom without a server round-trip.

`value` is always what the model transcribed. `corrected_value` is what a person
put right. The two are never merged — the gap between them is the audit record.

#### `Reconciliation`

Powers the reconciliation strip.

```json
{
  "line_items_sum": "4760.00",
  "subtotal": "4760.00",
  "tax_amount": "60.00",
  "discount_amount": null,
  "shipping_amount": null,
  "total_amount": "4820.00",
  "expected_total": "4820.00",
  "difference": "0.00",
  "balances": true,
  "basis": "line_items",
  "checkable": true,
  "currency": "USD"
}
```

`basis` is `line_items` when the document has rows, `subtotal` when it does not,
and `none` when there is nothing to check the total against. Line items are
preferred so the strip responds live as a reviewer edits a row — the one
interaction it exists for.

`checkable: false` means the document states no basis for comparison. That is
reported as *"nothing to reconcile"*, not as a failure.

### Other document routes

```http
GET    /documents/stats                       → dashboard figures
GET    /documents/{id}/file                   → original bytes, streamed, inline
GET    /documents/{id}/pages/{n}.png          → rendered page image
GET    /documents/{id}/audit                  → full audit trail, oldest first
POST   /documents/{id}/reprocess              → 202; new extraction row, old one kept
POST   /documents/{id}/approve                → 200, or 409 with the reason
POST   /documents/{id}/flags/dismiss  { code } → 200; dismissal is audit-logged
DELETE /documents/{id}                        → 204; soft delete, audit-logged
```

`POST /approve` returns **409** with the blocking reason stated in full if
anything is still flagged or an error-severity flag is unresolved. The guard is
enforced here, not only in the UI — a disabled button is a courtesy, this is the
rule.

Approved documents cannot be edited, reprocessed or deleted.

---

## Corrections

```http
PATCH  /fields/{id}                             { value }
PATCH  /documents/{id}/line-items/{item_id}     { description?, quantity?, unit_price?, amount? }
POST   /documents/{id}/line-items               { … }
DELETE /documents/{id}/line-items/{item_id}
```

Every one of these:

1. sets `corrected_value` / the cell, plus `corrected_by` and `corrected_at`
2. records the correction against the vendor (2+ for one field lowers that
   field's confidence for that supplier from then on)
3. writes an audit entry **in the same transaction**
4. **revalidates the whole document**
5. returns every affected field, the line items, and a fresh reconciliation

Step 4 is not overkill. Changing the tax amount changes whether the total
reconciles, which changes the confidence of a field the reviewer never touched.

Line-item patches use `exclude_unset`, so `{"description": "x"}` leaves the
amount alone rather than clearing it.

Rows added by a reviewer are marked `added_by_reviewer` rather than blended in
with extracted rows — the eval harness needs to tell "the model found this" from
"a person had to type it".

---

## Exports

```http
POST /exports/csv    { document_ids[] | doc_type | vendor_id }  → text/csv
POST /exports/json   { … }                                      → application/json
```

**Only approved documents are exportable.** A selection containing none returns
422 saying so. Exports are audit-logged.

CSV carries normalised values — ISO dates, plain decimals — because the
destination is a spreadsheet. JSON carries both the raw transcription and the
normalised form, plus per-field confidence and the reconciliation, for anyone
auditing.

---

## Vendors

```http
GET /vendors                  → list, ordered by document count
GET /vendors/{id}
GET /vendors/{id}/documents
```

---

## Health

```http
GET /health        → 200 { status, version, env }
GET /health/ready  → 200 | 503 { status, database, queue, storage }
```

`/health` touches nothing — a dependency outage must not make the platform kill
a process that is running fine. `/health/ready` checks database, queue and
storage, and is the one to wire to a load balancer.
