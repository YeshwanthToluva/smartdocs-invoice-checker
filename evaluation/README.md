# Evaluation

Eight categories, what was measured, and what is still honest debt. Nothing here
claims a number that has not been run.

| # | Category | Status | Where |
|---|---|---|---|
| 1 | Extraction accuracy | 9 synthetic verified. 17 public labelled documents scored. Source 146/149 (98.0%), accounting 149/149 (100%) | `docs/public_benchmark.json` |
| 2 | Document diversity | Clean, scan, photo, handwriting, multipage, credit, freight and hard slices scored. FATURA2 layout slice processed 4/4 | `docs/fatura_layout.json` |
| 3 | Line-item accuracy | Public labelled line F1 0.941 source, 1.0 accounting | `docs/public_benchmark_summary.json` |
| 4 | Validation accuracy | 92 tests. Two clean documents produced no unexpected checks. One credit-note false positive was found and fixed with a regression test | `docs/validation_false_positives.json` |
| 5 | Model orchestration | Primary 149/149 accounting fields. Forced fallback 147/149, zero production triggers, two regressions | `docs/fallback_recovery.json` |
| 6 | Reliability | Queue, retries, dead letter, stale recovery, idempotency and duplicate races tested | `backend/tests/test_pipeline.py` |
| 7 | Performance and cost | 6 invoices, 3 concurrent, 2 workers. Wall 52.5s, p50 18.4s, p95 34.6s, 6/6 complete | `docs/VERIFICATION_LOG.md` |
| 8 | Human review and audit | Edit, approve, reject, override, reopen and second-decision block tested. Public actual values filled for cross-check | `evaluation/manual_review.csv` |

## Remaining honest gaps

1. No real, anonymised council paper has been tested. The labelled public slices are
   synthetic and come from one generator each.
2. The manual review CSV holds actual model values and verdicts. An independent human
   should still cross-check them before a pilot.
3. FATURA2 has token and bounding-box tags, not a header answer key, so it measures
   layout survival, not field accuracy.
4. The Docker image and the Hugging Face Space need a live smoke test. The app build
   and the backend suite are verified locally.
5. Free hosting has an ephemeral filesystem. SQLite and uploaded files reset when the
   Space restarts unless persistent storage is added.

## Manual review

`manual_review.csv` now has one row per labelled public document with expected values,
actual values, verdict and notes. Sign differences on the credit note are recorded
explicitly; the printed negative is kept and the absolute accounting value matches.

## Commands

```bash
# no model spend
.venv/bin/python scripts/prepare_benchmark.py
.venv/bin/python scripts/prepare_hyperbots.py
.venv/bin/python scripts/prepare_fatura.py
cd backend && ../.venv/bin/python -m pytest -q

# spends credits, gated
.venv/bin/python scripts/eval_benchmark.py --models gemini-3.8-flash --confirm-spend
.venv/bin/python scripts/eval_extended.py --confirm-spend
.venv/bin/python scripts/load_test.py --count 6 --concurrency 3
```
