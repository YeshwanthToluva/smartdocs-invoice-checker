# SmartDocs invoice checker

A small council finance tool for one job: read a vendor invoice, show what is safe
to pay, and stop the invoice that was already paid.

![Invoice queue](docs/screenshots/01-queue.png)

## The story

An invoice got paid twice. Not because nobody looked, but because two people looked at
two different copies and neither screen said "we have seen this before". This tool puts
one screen in front of the clerk: the document, the fields the AI read, the checks that
passed or failed, and a duplicate warning that links to the earlier invoice.

The rule:

> **The model reads. Deterministic code decides. The clerk approves.**

The AI is a parser. It cannot approve, reject, or influence a check. Every decision
after extraction is plain Python with unit tests.

## What it does

- Upload one PDF, PNG or JPG, or drop a batch. Files are queued and read by workers.
- Read vendor, invoice number, dates, PO, subtotal, VAT, total, currency, vendor VAT
  number and line items, each with a confidence score.
- Run eight checks and show a traffic light: ready, needs review, blocked.
- Let the clerk correct any field. Checks re-run on every save and each change is logged
  from the AI value to the human value.
- Approve or reject. A blocked invoice needs an explicit override and a reason, and a warning approval also needs a reason. Rejecting always needs a reason. A mistaken decision can be reopened with a reason, and the reopen is logged.
- Link a duplicate to the earlier invoice so the clerk can compare before paying.
- Batch detail lists every document with processing, validation and decision state, and retries only the failed file.
- Invoice comparison: pick two invoices and see field differences, line-item matches, quantity and price deltas, duplicate lines, and credit-note matching.
- Smart Organization: recognized vendors, deterministic invoice templates, and manual vendor confirmation without touching decisions.
- Invoice chat: a streaming Claude Haiku assistant scoped to one invoice, with safe Markdown rendering and a saved transcript. It explains, it never decides.
- Light, dark and system themes. The dark theme keeps the same forest rail and greens.

## Architecture

```text
upload (202) -> invoice row (processing) -> job row (queued)
                                      |
                              worker threads (2)
                                      |
                         vision model -> checks -> invoice row
                                      |
                              GET /api/invoices/{id}
```

- **FastAPI** serves the API and the built React app from one process.
- **SQLite** is the database. It is a file on disk, not an in-memory store, and it runs
  in WAL mode so reads do not block the workers. It survives restarts.
- **Durable queue in SQLite.** A job is a row. Claiming is a transaction. Jobs retry
  with backoff, go to a dead-letter status after three attempts, and running jobs from a
  crashed process are requeued at startup.
- **Worker threads** read files and call the model. The API stays responsive while a
  batch is being read.
- **Idempotency.** A client can send `Idempotency-Key`; a replay returns the original
  invoice instead of creating a second one. Duplicate file content is a separate,
  deliberate check, because uploading the same invoice twice is the headline failure.
- **Duplicate lock.** The check reads earlier invoices and writes a verdict, so it is
  serialised. Two workers cannot both pass the same vendor and invoice number.
- **Metrics.** `GET /api/metrics` reports invoice counts by status and engine, plus
  queue depth and dead letters.

This is deliberately not Redis, Celery and Postgres. The production semantics are here
(idempotency, retries, dead letter, observability, bounded workers). The infrastructure
is small enough to run with one command. The adapters that would swap SQLite for
Postgres or the DB queue for Redis are small and documented as the next step, not
half-built in this repository.

## Model choice

Measured, not guessed, on the nine sample invoices:

| Model | Field score | Median latency | Role |
|---|---|---|---|
| `gemini-3.8-flash` | 45/45 | 9.31s | Primary reader |
| `qwen3-vl-plus` | 45/45 | 15.79s | Second opinion when the primary is unsure |
| `gemini-4-argon` | 39/45 | 14.54s | Rejected: slower and less accurate here |
| local tesseract | 40/45 | 0.01s | Offline fallback only, always flagged |

Full JSON is in `docs/model_benchmark.json`. The primary is `gemini-3.8-flash` because
it matched every field and was the fastest. `qwen3-vl-plus` is called only when the
primary leaves a required field missing or a confidence below 0.75, so the second read
costs nothing on a clean page.

Nine generated invoices are a regression set, not proof of real-world accuracy. The public
labelled slices were scored with the primary model:

| View | Fields | Exact documents | Line F1 |
|---|---:|---:|---:|
| Source fidelity (printed signs) | 146/149 (98.0%) | 16/17 | 0.941 |
| Accounting interpretation | 149/149 (100%) | 17/17 | 1.0 |

Median latency was 11.37s. The three source misses are all one credit note whose answer
key stores positive amounts while the document and the app keep the printed negatives.
The app now returns both: source sign plus normalized accounting value and
`transaction_direction`. Source run: `docs/public_benchmark.json`. Split summary:
`docs/public_benchmark_summary.json`.

The gateway is OpenAI-compatible. Changing the model is an environment variable, not a
code change. Gemini direct and local OCR remain as fallbacks.

The fallback was also measured under a forced second read: primary 149/149 accounting
fields, fallback 147/149, with zero production triggers and two regressions. FATURA2
layout survival is 4/4 processed, without a field-answer claim. See
[docs/EVALUATION.md](docs/EVALUATION.md).

## How the checks work

| Check | Passes when | Fails when |
|---|---|---|
| Required fields | vendor, invoice number, invoice date, total all present | any is missing |
| Arithmetic | line maths, lines to subtotal, subtotal + VAT to total, all within 0.02 | any total is off |
| Tax | GBP uses UK VAT 0/5/20 and validates the VAT number. INR uses Indian GST rates and GSTIN format. USD uses a 0-12 percent sanity range and EIN format because state sales tax varies. EUR, ZAR, NAD, ZMW, AUD and CAD use their common bands | rate is outside the configured band, or a UK VAT number is malformed |
| Dates | real date, not future, due date not before invoice date, under 12 months old | impossible or stale dates |
| Duplicates | no open pair | same file hash or same vendor + invoice number is a hard pair; same vendor + total within 30 days is fuzzy. Both sides are flagged, neither is auto-chosen |
| Confidence | present fields at least 0.75 and engine is not local | low confidence, or local OCR |
| Amount threshold | total under GBP 10,000 | over GBP 10,000 (warn, not block) |
| Single document | one invoice or credit note in the file | more than one invoice is blocked; split it first |
| Credit note | normal invoice | credit note is flagged for refund handling; positive-total credit note fails |

Status is derived, never stored by hand: any fail is blocked, else any warn is needs
review, else ready. A missing optional field, such as no due date, does not count as a
low-confidence read.

## Verification

Nine generated invoices run through the real API, including a clean invoice, its
duplicate, a retyped number, broken maths, a wrong VAT rate, a missing invoice number, a
rotated phone photo, a two-page invoice and a credit note.

**Result: 9 of 9 matched** their expected fields, status and fired checks on the gateway.

```bash
.venv/bin/python scripts/verify.py
```

The script starts its own server against a throwaway data directory, waits for each
queued invoice to finish, compares fields, status and checks against
`samples/expected.json`, and writes `docs/verification_report.json`.

Load test, 6 invoices with 3 concurrent uploads and 2 workers, on the real model:
wall time 52.5s, latency p50 18.4s, p95 34.6s, 6 of 6 finished, no dead letters.

```bash
.venv/bin/python scripts/load_test.py --count 6 --concurrency 3
```

## Run it locally

```bash
cd ~/smartdocs-invoice-check
python3.12 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
cd frontend && npm install && npm run build && cd ..
PYTHONPATH=backend DATA_DIR=./data .venv/bin/python -m uvicorn app.main:app --port 8000
```

Open <http://localhost:8000>.

Local OCR needs `poppler-utils` (`pdftotext`, `pdftoppm`) and `tesseract`. Without them
the app still starts, but scanned pages show a clear "could not read" state.

### Docker, one container

```bash
docker build -t smartdocs-invoice-check .
docker run --rm -p 8000:8000 -v smartdocs-data:/data --env-file .env smartdocs-invoice-check
```

### Render, free demo

A root `render.yaml` defines one free Docker web service. Create a Render
Blueprint from this repository, set `GATEWAY_API_KEY` when prompted and deploy.
The free plan sleeps after idle time and has an ephemeral filesystem, so SQLite
and uploads reset on redeploy or restart. That is acceptable for a short demo,
not for live council use.

### Optional AI readers

Copy `.env.example` to `.env`:

| Engine | What it needs | Notes |
|---|---|---|
| Gateway | `GATEWAY_API_KEY`, `GATEWAY_BASE_URL`, `GATEWAY_MODEL` | OpenAI-compatible, sends up to 5 PDF pages as images |
| Gateway fallback | `GATEWAY_FALLBACK_MODEL` | Second read only when confidence is low |
| Gemini | `GEMINI_API_KEY`, `GEMINI_MODEL` | Reads PDFs natively |
| Local | nothing | `pdftotext`, else `tesseract`; always flagged for review |

Fallback order is gateway primary, optional gateway second opinion, Gemini, then local
OCR. A failed key or a rate limit falls through instead of failing the upload, and the
UI says which engine read the page.

## Smart Organization

The Organize section groups invoices by vendor and by a deterministic structural layout
fingerprint. Vendors match on tax id first, then normalized name, then a conservative
fuzzy suggestion. Templates exclude values, currency and vendor, so one vendor can have
several layouts and different vendors can share one layout. A clerk can confirm or
correct vendor identity; confirmed assignments survive re-read and
editing. There are no model calls in this layer. The full design, confidence bands and
limits are in [docs/SMART_ORGANIZATION.md](docs/SMART_ORGANIZATION.md).

## Invoice chat

Review includes an `Ask about this invoice` panel. It streams answers from `claude-haiku-5-5`
over the same gateway key, with the extracted fields, checks, duplicate pairs, vendor and
layout context, and similar-invoice suggestions. The prompt restricts it to this invoice's
documents and forbids approval, rejection, invented values and unrelated topics. The client
uses a typewriter reveal on the stream. See [docs/INVOICE_CHAT.md](docs/INVOICE_CHAT.md).

## Duplicate resolution

Duplicate detection is deterministic and order-independent. Hard and fuzzy pairs are
stored in `duplicate_pairs`, both sides are flagged, and an open pair blocks approval for
both invoices until a clerk explicitly keeps one, keeps the other, rejects both with a
reason, or leaves it open. Batch approval is gated on duplicate reconciliation. No
recorded decision is rewritten automatically. Full schema and state machine:
`docs/DUPLICATE_RESOLUTION.md`.

## Batches

A batch is a grouping, not a second pipeline. `POST /api/batches` validates files, creates
one `batches` row, then one existing invoice plus job per valid file. Invalid files are
reported and never queued. Batches have no approval of their own; every document keeps
its own checks and decision. Counts are derived from the child invoices on read.

The migration is additive: a new `batches` table and a nullable `invoices.batch_id`.
Existing rows, the single-upload endpoint and the existing queue are unchanged.

## Load and bulk upload

Hundreds a week is about 100 a day, or one every five minutes. That is small.

- Bulk is a frontend concern: drop several files, up to 3 upload at once, each file gets
  its own invoice row and its own job. The clerk works the exception list.
- The queue and workers are the only moving parts. There is no Celery, no Redis, no
  separate worker service to deploy for a take-home.
- **No semantic chunking.** Invoices are one to three pages. The gateway sends up to
  five pages in one request. A longer PDF is a signal to send it to a human, not to
  split the invoice into fragments that each lose the totals.
- If throughput mattered, increase `WORKER_COUNT`, move the queue to Redis, and move the
  store to Postgres. The processing function and API contract do not change.

## Limits

- Local OCR reads up to five pages of a scanned PDF. Digital PDFs read every page.
- The gateway path sends at most five pages.
- Tax support is prioritised for India, the US and the UK. The reader extracts a country code, then rules are chosen by country and fall back to currency. US state sales tax varies, so 0-12 percent is accepted and the note says state rules apply. A real US deployment needs the state.
- No vendor master, so vendor matching is normalised text, not a foreign key.
- No auth, no roles, no payment export. These are questions, not hidden features.
- Uploaded files and the database live on the local volume. No retention policy is
  enforced in code.

## Repo layout

```text
backend/app/        FastAPI app, checks, extraction engines, SQLite store, worker
backend/tests/      pytest for the deterministic checks
frontend/           React + Vite single-page app
samples/            9 generated invoices and expected.json
testing-datasets/   sliced public evaluation sets, each with attribution
evaluation/         manual review sheet and evaluation framework notes
scripts/            verify.py, benchmark_models.py, load_test.py
docs/               API contract, assumptions, verification log, AI usage
Dockerfile          one container: build frontend, serve from FastAPI
```

## Docs

- [Smart Organization](docs/SMART_ORGANIZATION.md)
- [Invoice chat](docs/INVOICE_CHAT.md)
- [Issues and hurdles log](docs/ISSUES_LOG.md)
- [Evaluation data](docs/EVALUATION.md)
- [Questions and assumptions](docs/QUESTIONS_AND_ASSUMPTIONS.md)
- [Verification log](docs/VERIFICATION_LOG.md)
- [AI usage](docs/AI_USAGE.md)
- [API contract](docs/API_CONTRACT.md)
