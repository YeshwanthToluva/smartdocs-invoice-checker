---
title: "Evaluation"
description: "Benchmark scores, load results, dataset choices and the limits of the evidence."
icon: "chart-line"
---

The nine generated invoices are a regression set. They prove the checks and the
plumbing; they do not prove the reader survives real layout variety. Three
public datasets fill that gap, sliced so a run costs a few dollars, not a few
hundred calls.

| Source | Slice | What it measures | Scored? |
|---|---|---|---|
| `drew-ipp/invoice-extraction-benchmark` (CC BY 4.0) | 11 docs, one per category plus a UK clean layout | clean digital, scan, phone photo, handwriting, credit, tax, multipage, freight, hard | yes, header fields |
| `hyperbots-inc/synthetic-invoice-extraction` (CC BY 4.0) | 6 docs, one per layout and country | multi-layout, line items, currencies | yes, header fields and line amounts |
| `mathieu1256/FATURA2-invoices` (CC BY 4.0) | 4 images | layout robustness on a different template family | layout survival only, 4/4 processed |

## Why not Sinabis

`sinabis-group/sinabis-10k-synthetic-pdf` is 10,100 PDFs of mixed document types.
Filtering it to invoices and checking layouts would cost time and storage for a
weaker signal than the two labelled sets above. It stays out.

## Why FATURA is not scored

FATURA2 ships token and bounding-box tags, not a vendor, number, tax and total
answer key. It answers "does the reader survive this layout", not "did it read
the right total". Use it to find crashes and layout failures, then keep the
accuracy claim to the datasets that have a key.

## How to prepare and run

Preparation downloads only. It spends nothing on the model.

```bash
.venv/bin/python scripts/prepare_benchmark.py   # drew-ipp, 11 docs
.venv/bin/python scripts/prepare_hyperbots.py   # hyperbots, 6 docs, HTML rendered to PDF
.venv/bin/python scripts/prepare_fatura.py      # fatura, 4 images
```

Scoring spends credits, so it is gated:

```bash
.venv/bin/python scripts/eval_benchmark.py --models gemini-3.8-flash --confirm-spend
.venv/bin/python scripts/eval_extended.py --confirm-spend
```

The extended run spends 17 primary calls, 17 forced fallback calls and 4 FATURA
calls. Use it only when you mean to measure fallback behaviour and the layout
slice, not for a routine check.

## Honest limit

Both labelled sets are synthetic, from one generator each. They are better than
our own nine because the layouts, currencies, damage and handwriting vary, but
they are still not real council paper. A pilot would need real, anonymised
invoices and a named reviewer for each.


## Result, 2026-12-05

Primary model `gemini-3.8-flash`, 17 labelled documents, one call each.

Two views, deliberately not merged:

| View | Fields | Exact documents | Line F1 |
|---|---:|---:|---:|
| Source fidelity, printed signs | 146/149 (98.0%) | 16/17 | 0.941 |
| Accounting interpretation, absolute values plus direction | 149/149 (100%) | 17/17 | 1.0 |

Median 11.37s. The three source misses are one credit note: answer key positive, document
and extraction negative. Direction is correct 17/17. Source run `docs/public_benchmark.json`;
split summary `docs/public_benchmark_summary.json`.

FATURA remains unscored on fields because it has token tags, not a header answer key.

## Fallback recovery, 2026-12-06

The fallback was forced on all 17 documents for a recovery measurement, not just
called on low confidence.

| Model | Accounting fields | Accuracy |
|---|---:|---:|
| `gemini-3.8-flash` primary | 149/149 | 100% |
| `qwen3-vl-plus` forced fallback | 147/149 | 98.66% |

Production triggers were zero: the primary rank and confidence were adequate on
every labelled document. The forced fallback fixed no fields and regressed two:
one invoice date and one currency. The app keeps the primary result unless the
fallback ranks higher. Raw: `docs/fallback_recovery.json`.

## FATURA layout survival, 2026-12-06

All four FATURA2 images were read. All four returned a total and invoice date;
two returned a vendor. Two are blocked for missing vendor or inconsistent printed
totals, not because the reader crashed. Median read time was 16.1s. This is a
layout survival result, not a field-accuracy claim. Raw: `docs/fatura_layout.json`.

## Validation audit, 2026-12-06

The two clean public documents produced no unexpected checks. The only non-policy
finding was a credit note whose printed negative line was compared against a
positive quantity-times-unit value. That arithmetic false positive is fixed and
covered by a regression test. The other non-policy finding was a true positive:
a file containing two invoices. Raw: `docs/validation_false_positives.json`.

## Manual actual values

`evaluation/manual_review.csv` now holds actual values and verdicts for all 17
labelled documents. The credit note is marked `sign difference`: the printed
negative is kept, while the absolute accounting value matches. An independent
human should still cross-check these before a pilot.
