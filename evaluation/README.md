# Evaluation

Eight categories, what is measured, and what is still honest debt. Nothing here
claims a number that has not been run.

| # | Category | Status | Where |
|---|---|---|---|
| 1 | Extraction accuracy | 9 synthetic verified; 17 public labelled prepared, not scored | `scripts/eval_benchmark.py` |
| 2 | Document diversity | clean, scan, photo, handwriting, multipage, credit, hard prepared | `testing-datasets/` |
| 3 | Line-item accuracy | field benchmark on synthetic; Hyperbots line items prepared | `scripts/eval_benchmark.py` |
| 4 | Validation accuracy | 21 unit tests plus decision gate integration test | `backend/tests/` |
| 5 | Model orchestration | primary and fallback field scores measured on 9 synthetic | `docs/model_benchmark.json` |
| 6 | Reliability | queue, retries, dead letter, stale recovery, idempotency built; integration test added | `backend/tests/test_pipeline.py` |
| 7 | Performance and cost | 6 invoices, 3 concurrent, 2 workers measured; larger batches scripted | `scripts/load_test.py` |
| 8 | Human review and audit | edit, approve, reject, override, second-decision block tested | `backend/tests/test_pipeline.py` |

## Must-fix before the claim

1. Run the 17 labelled public documents and record field accuracy, document exact
   match and line-item F1. This is the only missing headline number.
2. Measure fallback recovery: how often the second read fixes a field the first
   got wrong. The routing exists; the measurement does not.
3. Record false positives in validation, not only true positives.

## Manual review

`manual_review.csv` has one row per labelled public document with the expected
values and blank actual columns. Open the app, review the document, and fill the
row. That manual pass is the cross-check on the automated score, not a
replacement for it.

## Commands

```bash
# no model spend
.venv/bin/python scripts/prepare_benchmark.py
.venv/bin/python scripts/prepare_hyperbots.py
.venv/bin/python scripts/prepare_fatura.py
cd backend && ../.venv/bin/python -m pytest -q

# spends credits, gated
.venv/bin/python scripts/eval_benchmark.py --models gemini-3.8-flash --confirm-spend
.venv/bin/python scripts/load_test.py --count 6 --concurrency 3
```
