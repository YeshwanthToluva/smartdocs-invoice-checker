---
title: "Verification log"
description: "What was run, what passed, what missed and what would change in a pilot."
icon: "circle-check"
---

The point of this log is not a clean demo. It is what I ran, what passed, what missed,
and what I would do differently next time.

## 1. End-to-end sample run

Nine generated invoices, ground truth in `samples/expected.json`. `scripts/verify.py`
starts the real API against a throwaway data directory, uploads each sample, waits for
the queued job to finish, then compares vendor, invoice number, invoice date, total,
VAT, status and the checks that fired.

Environment: Python 3.12, gateway primary `gemini-3.8-flash`, fallback
`qwen3-vl-plus`, local OCR installed.

**Result: 9 of 9 matched.**

| Sample | Expected | Actual | Fired checks |
|---|---|---|---|
| clean.pdf | ready | ready | none |
| bad_maths.pdf | blocked | blocked | arithmetic |
| vat_mismatch.pdf | blocked | blocked | vat-rate |
| missing_number.pdf | blocked | blocked | required-fields |
| multipage.pdf | ready | ready | none |
| photo.png | ready or review | needs_review | low-confidence |
| credit_note.pdf | needs_review | needs_review | credit-note |
| duplicate_same_number.pdf | blocked | blocked | duplicates |
| retyped_number.pdf | needs_review | needs_review | duplicates (warn) |

The photo sample is a rotated, noisy image. The vision model reads it correctly now and
the only warning is low confidence, which is the intended behaviour for a phone photo.
On the local OCR engine the same photo fails and is blocked, which is also intended: a
bad read must not become a guessed total.

`docs/verification_report.json` is the machine output.

## 2. Model benchmark

Same nine samples, five fields each (vendor, invoice number, invoice date, total, VAT),
45 field comparisons per model. `scripts/benchmark_models.py`.

| Model | Field score | Median latency |
|---|---|---|
| gemini-3.8-flash | 45/45 | 9.31s |
| qwen3-vl-plus | 45/45 | 15.79s |
| gemini-4-argon | 39/45 | 14.54s |
| local OCR | 40/45 | 0.01s |

Choice: `gemini-3.8-flash` primary, `qwen3-vl-plus` only as a second read when the
primary leaves a required field missing or a field confidence below 0.75. This is why
the second model does not cost anything on a clean invoice.

Raw: `docs/model_benchmark.json`.

## 3. Queue, retries and idempotency

- Upload returns 202 with status `processing`; the review screen polls and updates
  itself when the worker finishes.
- Jobs are rows in SQLite. Claiming is `BEGIN IMMEDIATE`, so two workers cannot take the
  same job.
- A job that raises is retried up to three times with exponential backoff, then goes to
  status `dead`.
- Jobs stuck in `running` from a crashed process are requeued at startup.
- Repeating a request with the same `Idempotency-Key` returns the original invoice.
  Uploading the same bytes without that header is treated as a real duplicate, because
  that is the failure the tool exists to catch.

## 4. Duplicate case, by hand

1. Uploaded `clean.pdf`. It was recorded as invoice 1.
2. Uploaded `duplicate_same_number.pdf`. It was blocked, `duplicate_of` pointed at
   invoice 1, and the queue showed "matches #1".
3. Uploaded `retyped_number.pdf` with `INV-1043B` and the same total. It was not blocked,
   because the number is genuinely different. It got a warning, which is the intended
   behaviour for a retyped number.
4. Uploading the same file bytes twice blocks on the file hash even if the filename
   changes.

## 5. Load test

Six invoices, three concurrent uploads, two workers, real model:

- wall time 52.5s
- latency p50 18.4s, p95 34.6s
- 6 of 6 finished, none processing, no dead letters
- metrics: 2 ready, 1 needs review, 3 blocked, all read by the gateway

This is enough for hundreds a week. It is not a claim of horizontal scale. For that,
raise `WORKER_COUNT`, move the queue to Redis and the store to Postgres.

## 6. UI check

Headless Chromium, 1440 by 1000:

- queue landing renders with the dark rail, breadcrumb, filters and rich rows;
- a sample opens the review screen in `processing`, then updates itself to the extracted
  fields and checks;
- a two-file drop uploads both, returns to the queue, and both rows move from processing
  to a final status;
- no console errors.

Screenshots are in `docs/screenshots/`.

## 7. Public labelled benchmark, scored

The nine generated invoices are a regression set. The public labelled slices were scored
on the primary model only, one call per document.

| View | Fields | Exact documents | Line F1 |
|---|---:|---:|---:|
| Source fidelity | 146/149 (98.0%) | 16/17 | 0.941 |
| Accounting interpretation | 149/149 (100%) | 17/17 | 1.0 |

Median latency 11.37s. The three source misses are `credit-note-minus-za`: the answer
key stores positive amounts, the app extracts the printed negative signs. Direction is
17/17 and the normalized absolute amounts match. Both views are kept: source sign is
never overwritten to flatter the dataset.

The drew-ipp exact-document miss is the same credit note. FATURA has no
vendor/number/tax/total answer key, so it measures layout survival only.

Raw: `docs/public_benchmark.json`.

## 8. Fallback recovery

The fallback was forced across all 17 labelled documents so recovery was measured
rather than assumed.

- Primary `gemini-3.8-flash`: 149/149 accounting fields.
- Forced fallback `qwen3-vl-plus`: 147/149.
- Production triggers: 0.
- Fixes: 0. Regressions: 2, one invoice date and one currency.
- Raw: `docs/fallback_recovery.json`.

## 9. FATURA layout survival

- 4/4 images read without a crash.
- 4/4 returned a total and invoice date.
- 2/4 returned a vendor.
- Median read time 16.1s.
- Two records are blocked for missing vendor or inconsistent printed totals.
- Raw: `docs/fatura_layout.json`.

## 10. Validation false positives

- 2 clean public documents, 0 unexpected checks.
- 1 non-policy false positive: credit-note line signs were compared without direction.
  Fixed in `check_arithmetic` and covered by a negative-line regression test.
- 1 non-policy true positive: a file containing two invoices.
- Raw: `docs/validation_false_positives.json`.

## 11. Manual actuals

- `evaluation/manual_review.csv` filled for all 17 labelled documents.
- The credit note is marked `sign difference`; absolute accounting values match.
- Independent human review is still recommended before a pilot.

## 12. Still to record

- A Docker build and container run against the same nine samples.
- One live approval and one live rejection with a reason in the hosted app.
- A Hugging Face Space deploy and smoke test.
