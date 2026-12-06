---
title: "API contract"
description: "Endpoints, payloads, lifecycle states and the JSON shapes the UI consumes."
icon: "code"
---

Base path `/api`. All JSON. Money uses the invoice currency at 2 decimal places. Dates are `YYYY-MM-DD` or null.

## Lifecycle

`POST` stores the file and returns `202` with an invoice whose status is `processing`.
A durable job row is queued. A worker reads the file, runs the checks and updates the
invoice. Clients poll `GET /api/invoices/{id}` until the status is not `processing`.

State is split into three dimensions, never one field:

| Dimension | Values |
|---|---|
| `processing_state` | `queued`, `processing`, `completed`, `failed` |
| `validation_state` | `pending`, `ready`, `warning`, `blocked` |
| `decision_state` | `pending`, `approved`, `rejected`, `overridden` |

The derived `status` field is kept as a legacy alias of validation. New clients should
use the three dimensions. A file can be `processing_state: completed`,
`validation_state: blocked`, `decision_state: overridden`.

## Invoice object

```json
{
  "id": 12,
  "filename": "clean.pdf",
  "file_hash": "sha256-hex",
  "status": "legacy alias of validation",
  "processing_state": "queued | processing | completed | failed",
  "validation_state": "pending | ready | warning | blocked",
  "decision_state": "pending | approved | rejected | overridden",
  "created_at": "2026-12-05 10:15:00",
  "vendor": "Acme Facilities Ltd",
  "invoice_no": "INV-1043",
  "total": 1440.0,
  "currency": "GBP",
  "duplicate_of": null,
  "duplicate_pairs": [],
  "batch_id": null,
  "supplier_id": 4,
  "supplier_match_method": "tax_id | normalized_name | fuzzy_name | new_supplier | manual",
  "supplier_confidence": 0.98,
  "supplier_confirmed": false,
  "template_id": 2,
  "layout_fingerprint": "1d2e18e120f84e57",
  "extraction": {
    "vendor": "Acme Facilities Ltd",
    "invoice_no": "INV-1043",
    "invoice_date": "2026-11-03",
    "due_date": "2026-12-03",
    "po_number": "PO-7781",
    "subtotal": 1200.0,
    "vat_amount": 240.0,
    "total": 1440.0,
    "freight_amount": null,
    "other_charges": null,
    "invoice_discount": null,
    "currency": "GBP",
    "country": "GB",
    "supplier_vat_no": "GB123456789",
    "line_items": [
      {
        "description": "Monthly office cleaning (Oct)",
        "qty": 1, "unit_price": 800.0, "amount": 800.0,
        "taxable_value": 800.0, "tax_rate": 20.0, "tax_amount": 160.0,
        "normalized_amount": 800.0
      }
    ],
    "is_credit_note": false,
    "transaction_direction": "debit | credit",
    "normalized_subtotal": 1200.0,
    "normalized_vat_amount": 240.0,
    "normalized_total": 1440.0,
    "page_count": 1,
    "document_count": 1,
    "multiple_invoices": false,
    "field_confidences": { "vendor": 1.0, "total": 1.0 },
    "engine": "gateway | gemini | local | none",
    "engine_note": "Read by gemini-3.8-flash. From 2 PDF page(s).",
    "raw_text": "",
    "file_hash": "sha256-hex",
    "duplicate_of": null
  },
  "checks": [
    { "id": "arithmetic", "level": "pass | warn | fail", "message": "Line items, subtotal and VAT agree." }
  ],
  "edits": [ { "field": "total", "from": 1200.0, "to": 1440.0, "note": "" } ],
  "decision": null
}
```

`decision` is `null` or `{ "decision": "approved" | "rejected", "reason": "", "override": false }`.

Source values keep the printed sign. `normalized_*` and `transaction_direction` are
the accounting interpretation: a printed `-180.00` credit note stays `-180.00` in
`total` and becomes `180.00` in `normalized_total` with `transaction_direction: credit`.

## Check ids

| id | what it decides |
|---|---|
| `required-fields` | vendor, invoice no, invoice date and total are present |
| `arithmetic` | qty x unit = line amount, lines sum to subtotal, subtotal + VAT + freight + other charges - invoice discount = total, within 0.02. An unexplained positive gap that reconciles the line items is reported as an additional charge |
| `vat-rate` | GB: 0/5/20 and UK VAT number. IN: GST 0/5/12/18/28 and GSTIN. US: sales tax 0-12 sanity range and EIN. Other configured countries: common bands |
| `dates` | real date, not future, due date not before invoice date, not over 12 months old |
| `duplicates` | same file hash or same vendor + number fails; same vendor + total within 30 days warns |
| `low-confidence` | a present field below 0.75, or the local OCR engine |
| `amount-threshold` | over GBP 10,000 warns |
| `single-document` | one invoice in the file | more than one invoice in one file fails; split it first |
| `credit-note` | credit notes warn; a positive-total credit note fails |

The duplicate check returns `matched_id`, copied to top-level `duplicate_of`.

## Endpoints

| Method and path | Body | Returns |
|---|---|---|
| `POST /api/invoices` | multipart `file`, optional `Idempotency-Key` header | Invoice with `status:"processing"`, `202`. Replaying the same key returns the original invoice |
| `GET /api/invoices` | - | `Invoice[]`, newest first |
| `GET /api/invoices/{id}` | - | Invoice |
| `GET /api/invoices/{id}/file` | - | original bytes with a safe content type |
| `GET /api/invoices/{id}/preview?page=1` | - | page image (PNG) for PDFs, original image for JPG/PNG. Used by the review viewer so there is no native PDF chrome |
| `POST /api/invoices/{id}/re-read` | - | `202`, queues a fresh extraction of the stored file without creating a duplicate row. `409` if processing or decided |
| `POST /api/invoices/{id}/recheck` | - | re-runs deterministic checks on the stored extraction, no model call |
| `PATCH /api/invoices/{id}` | `{ "fields": { partial fields }, "note": "" }` | Invoice, checks re-run, each changed field logged. `409` while processing or after a decision |
| `POST /api/invoices/{id}/decision` | `{ "decision": "approved"\|"rejected", "reason": "", "override": false }` | Invoice. Approving a blocked invoice needs `override:true` and a reason. Approving a warning needs a reason. Rejecting always needs a reason. `409` while processing or after a decision |
| `POST /api/invoices/{id}/decision/reopen` | `{ "reason": "…" }` | Invoice reset to pending. The prior decision is kept in the edit history. A reason is required |
| `GET /api/samples` | - | `[{ "name": "clean.pdf", "bytes": 2529 }]` |
| `POST /api/invoices/sample` | `{ "name": "clean.pdf" }` | Invoice, `202` |
| `POST /api/batches` | multipart `files[]`, optional form `creator` | `202`, one batch with independent invoices and jobs. Invalid files returned in `errors`, not queued |
| `GET /api/batches` | - | batches with derived counts |
| `GET /api/batches/{id}` | - | batch with counts and documents |
| `GET /api/compare?left_id=&right_id=` | - | field diffs, line-item matches with qty/price/amount deltas, duplicate lines and credit-note matching |
| `POST /api/duplicates/{pair_id}/resolve` | `{ "action": "keep_a\|keep_b\|reject_both\|reopen\|supersede\|close\|leave_open", "reason": "", "resolved_by": null }` | atomic duplicate action. Resolution, decisions and history commit together or roll back. `409` when another request changed the state. |
| `GET /api/duplicates/{pair_id}/events` | - | current pair plus its append-only event history |
| `GET /api/organization/overview` | - | counts, top vendors, top templates, unassigned invoices, currency mix |
| `GET /api/suppliers` | - | vendor records with invoice, template and confirmed counts |
| `GET /api/suppliers/{id}` | - | vendor, invoices and templates |
| `GET /api/templates` | - | templates with invoice and vendor counts |
| `GET /api/templates/{id}` | - | template, invoices and vendors sharing it |
| `GET /api/invoices/{id}/organization` | - | vendor, template, confidence, method, confirmed and event history |
| `GET /api/invoices/{id}/chat` | - | persisted transcript, last 50 messages |
| `DELETE /api/invoices/{id}/chat` | - | clear the saved transcript for that invoice |
| `POST /api/invoices/{id}/chat` | `{ "message": "…", "history": [] }` | `text/event-stream` with `{"delta": "…"}` frames and `[DONE]`. The user message and completed assistant answer are saved. Scoped to one invoice and its stored context |
| `POST /api/invoices/{id}/supplier` | `{ supplier_id?, vendor_name?, reason?, actor? }` | manual vendor confirmation or correction; never changes decisions |
| `POST /api/organization/recompute` | - | recompute deterministic organization metadata for all completed invoices |
| `GET /api/health` | - | `{ ok, engines, queue, workers, max_batch_files, chat }` |
| `GET /api/metrics` | - | invoice counts by status and engine, decided count, queue counts |

## Duplicate pairs

`duplicate_pairs` on an invoice contains every pair involving it, with `kind` (`hard`
or `fuzzy`), `status`, `canonical_id`, `reason`, and an `other` summary. Open pairs block
approval for both sides. Pair events are append-only and record creation, resolution,
reopening, superseding and closing. See `docs/DUPLICATE_RESOLUTION.md` for the full
state machine and transaction rules.

## Batches

```json
{
  "id": 4,
  "created_at": "2026-12-05 10:00:00",
  "document_count": 3,
  "creator": null,
  "counts": {
    "uploaded": 3, "queued": 0, "processing": 1, "completed": 2, "failed": 0,
    "ready": 1, "needs_review": 1, "blocked": 0,
    "approved": 0, "rejected": 0, "pending_decision": 2
  },
  "documents": []
}
```

A batch is additive. `invoices.batch_id` is nullable, so every existing invoice and
the single-upload endpoint remain valid. Each file gets its own invoice and job, with
the existing retries, dead-letter handling and duplicate rules. Counts are derived on
read, never stored. `POST /api/batches` rejects the request if no file is valid; valid
files still upload when others fail, and the per-file errors are returned. The batch
limit is `MAX_BATCH_FILES` (default 50). No bulk approve or reject exists.

## Smart Organization

Deterministic organization metadata is stored beside the extraction. Vendors are matched
by normalized tax id, normalized vendor name, then a guarded fuzzy name suggestion. Templates
use a structural layout fingerprint. Manual corrections are confirmed and recorded in
`organization_events`; automatic matching never overwrites a confirmed assignment. See
`docs/SMART_ORGANIZATION.md` for confidence bands, features and limits.

## Queue and jobs

Each upload creates one job row: `queued`, `running`, `done` or `dead`. A job retries
up to three times with exponential backoff. Jobs left running by a crashed process are
requeued at startup. The queue lives in SQLite; swapping it for Redis is an adapter, not
an API change.

## Samples: `samples/expected.json`

```json
{
  "clean.pdf": {
    "description": "Clean single-page invoice",
    "vendor": "Acme Facilities Ltd",
    "invoice_no": "INV-1043",
    "invoice_date": "2026-11-03",
    "total": 1440.0,
    "vat_amount": 240.0,
    "expect_status": "ready",
    "expect_checks": []
  }
}
```

`scripts/verify.py` uploads samples in alphabetical order, so `clean.pdf` lands before
the duplicate samples that depend on it, and waits for each job to finish.
