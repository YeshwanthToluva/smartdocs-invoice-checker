# SmartDocs Invoice Checker: Yeshwanth Toluva

A council finance tool for one job: read a vendor invoice, show what is safe to
approve, and stop the invoice that was already paid.

![Invoice review](docs/screenshots/03-review.png)

Live demo: https://smartdocs-invoice-checker.onrender.com

The free Render instance sleeps when idle. The first load can take about a minute.

## The problem, in my words

An invoice got paid twice. Not because nobody looked, but because two people
looked at two different copies and neither screen said: we have seen this
before.

The fix is not another AI summary. It is one screen that joins the document, the
extracted fields, the deterministic checks and the duplicate evidence before
anyone approves payment. The model reads. Deterministic code decides. The clerk
approves.

## Questions I asked (and the answers), and questions I'd still ask

The full list is in [docs/QUESTIONS_AND_ASSUMPTIONS.md](docs/QUESTIONS_AND_ASSUMPTIONS.md).
The main answers I used:

- Which markets and tax rules? India, the UK and the US are first-class. Rules fall back to the invoice currency.
- Is there a vendor master or PO feed? No. Vendor identity starts as normalized text plus organization records. PO numbers are shown, not enforced.
- What counts as a duplicate? A hard match is the same file hash or the same vendor plus invoice number. A fuzzy match is the same vendor, total within 0.02 and dates within 30 days, with a different number.
- Who approves? One clerk for the demo. Every edit and decision is logged, but roles and separation of duties are not built.
- What about retention and third-party AI? Files and SQLite stay on the server volume. A local OCR fallback exists, but the deployment uses the gateway.
- What volume? Hundreds of invoices a week, processed two at a time.

Questions I would still ask before a pilot: who signs off on duplicate overrides,
what data can leave the estate, how long invoices are retained, whether a clerk
can approve their own upload, and which payment system receives the approved
invoice.

## Assumptions I made

- The duplicate check is order-independent. Both sides are flagged; neither is chosen automatically.
- A blocked invoice needs an explicit override and a reason. A warning approval needs a reason. Rejecting always needs a reason.
- The reader never guesses. Missing fields, low confidence and failed checks stay visible.
- SQLite is enough for the stated demo volume. The queue, retries and duplicate lock have production semantics, but the infrastructure is deliberately small.
- The amount threshold is a warning, never an automatic block.
- A mistaken decision can be reopened with an audit reason.
- Credit notes keep the printed sign and also expose a normalized accounting value.

## What I built and how to run it

The app is FastAPI, SQLite and React in one Docker container. The queue lives in
SQLite, jobs retry with backoff, idempotency keys prevent duplicate uploads, and
two worker threads read files without blocking the API.

See [Architecture](https://student-8b2cfb51.mintlify.site/architecture) for the component map.

Run locally:

```bash
git clone https://github.com/YeshwanthToluva/smartdocs-invoice-checker.git
cd smartdocs-invoice-checker
python3.12 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
cd frontend && npm install && npm run build && cd ..
cp .env.example .env
PYTHONPATH=backend DATA_DIR=./data .venv/bin/python -m uvicorn app.main:app --port 8000
```

Open http://localhost:8000.

Docker:

```bash
docker build -t smartdocs-invoice-check .
docker run --rm -p 8000:8000 -v smartdocs-data:/data --env-file .env smartdocs-invoice-check
```

The repository includes `render.yaml` for a free Render Docker web service. The
free plan sleeps after idle time and resets its filesystem on restart, which is
fine for a short demo but not for live council data.

## How I checked it works

- 92 backend tests pass, including queue retries, dead letters, duplicate races, atomic resolution, decision races and reopen.
- The 9 generated invoices matched their expected fields, status and fired checks.
- 17 public labelled documents: 146/149 source fields (98.0%), 149/149 accounting fields (100%), line F1 0.941 source and 1.0 accounting.
- Forced fallback: primary 149/149, fallback 147/149, zero production triggers, two regressions.
- FATURA2 layout survival: 4/4 processed, all returned totals and dates, two returned vendors.
- Validation audit: 2 clean documents produced no unexpected checks. One credit-note arithmetic false positive was found and fixed with a regression test.
- Docker image built and ran locally with a healthy API.
- Render deployment reports `/api/health` as healthy.
- GitHub CI runs backend tests, the frontend build and Mintlify validation.

Full evidence is in [docs/EVALUATION.md](docs/EVALUATION.md), [docs/VERIFICATION_LOG.md](docs/VERIFICATION_LOG.md)
and [docs/validation_false_positives.json](docs/validation_false_positives.json).

## How I used AI tools

I used AI heavily for implementation, tests, documentation, review and diagram
source. I did not let it make the product decisions. Deterministic code owns the
checks, duplicate lifecycle and approval gates. The invoice assistant is scoped
to one document, cannot approve or reject, and is saved but excluded from the
financial audit trail.

The honest account is in [docs/AI_USAGE.md](docs/AI_USAGE.md).

## What I'd do next with more time

1. Add real anonymized council invoices and a named reviewer for each document.
2. Move the queue and data to Postgres, and uploaded files to object storage, before a real pilot.
3. Add login, roles and separation of duties.
4. Add retention, delete and export workflows.
5. Add PO matching, payment export and a vendor master.
6. Add frontend end-to-end tests and measure false positives on more real clean invoices.
7. Tune the 12-month date rule and amount thresholds with the finance team.

## Demo: 3 to 5 minute video

Video: `TODO: paste the 3 to 5 minute demo link here`.

Supporting docs: https://student-8b2cfb51.mintlify.site/

Demo script: [DEMO_SCRIPT.md](DEMO_SCRIPT.md)
