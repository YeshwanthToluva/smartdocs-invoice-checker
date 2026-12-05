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
| `mathieu1256/FATURA2-invoices` (CC BY 4.0) | 4 images | layout robustness on a different template family | no, no header answer key |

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
```

Rough budget: 17 primary calls for the two labelled sets, about 3 to 4 minutes,
plus a second read only where confidence is low. That is the reason for the
slice, not the whole dataset.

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

FATURA remains unscored because it has token tags, not a header answer key.
