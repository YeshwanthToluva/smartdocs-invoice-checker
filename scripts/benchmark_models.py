"""Field-level accuracy and latency for candidate vision models.

This is the evidence behind the model choice. Run it with the gateway key set.

    .venv/bin/python scripts/benchmark_models.py
    .venv/bin/python scripts/benchmark_models.py --models gemini-3.8-flash qwen3-vl-plus

It reads samples/expected.json, extracts every sample with each model, and
prints exact-match counts per field plus median latency. Duplicate status is not
scored here; scripts/verify.py covers the full check pipeline.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.extract import gateway, local  # noqa: E402
from app.config import settings  # noqa: E402

EXPECTED = json.loads((ROOT / "samples" / "expected.json").read_text())
FIELDS = ("vendor", "invoice_no", "invoice_date", "total", "vat_amount")
MEDIA = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg"}


def same(field: str, want, got) -> bool:
    if want is None:
        return got in (None, "")
    if field in ("total", "vat_amount"):
        return got is not None and abs(float(got) - float(want)) <= 0.02
    if field == "vendor":
        return str(got or "").lower().strip() == str(want).lower().strip()
    return str(got or "").strip() == str(want)


def run(model: str | None) -> dict:
    hits = {f: 0 for f in FIELDS}
    times: list[float] = []
    errors: list[str] = []
    for name in sorted(EXPECTED):
        path = ROOT / "samples" / name
        start = time.time()
        try:
            if model == "local":
                ex = local.extract(path.read_bytes(), name, MEDIA[path.suffix.lower()])
            else:
                ex = gateway.extract(
                    path.read_bytes(), name, MEDIA[path.suffix.lower()], model=model
                )
            exd = ex.model_dump()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{name}: {str(exc)[:90]}")
            times.append(time.time() - start)
            continue
        times.append(time.time() - start)
        for field in FIELDS:
            if same(field, EXPECTED[name].get(field), exd.get(field)):
                hits[field] += 1
    total = sum(hits.values())
    return {
        "model": model or settings.GATEWAY_MODEL,
        "hits": hits,
        "field_score": total,
        "field_total": len(FIELDS) * len(EXPECTED),
        "median_seconds": round(statistics.median(times), 2) if times else None,
        "errors": errors,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--models",
        nargs="*",
        default=[
            settings.GATEWAY_MODEL or "gemini-3.8-flash",
            settings.GATEWAY_FALLBACK_MODEL or "qwen3-vl-plus",
            "gemini-4-argon",
            "local",
        ],
    )
    args = ap.parse_args()
    rows = []
    for model in args.models:
        print(f"running {model} ...", flush=True)
        rows.append(run(model))
    print(f"\n{'model':32} {'score':>9} {'median':>8}  per field")
    for r in rows:
        per = " ".join(f"{f[:3]}={r['hits'][f]}" for f in FIELDS)
        print(
            f"{r['model'][:32]:32} {r['field_score']:>4}/{r['field_total']:<4}"
            f" {str(r['median_seconds']):>7}s  {per}"
        )
        for err in r["errors"]:
            print(f"    error: {err}")
    out = ROOT / "docs" / "model_benchmark.json"
    out.write_text(json.dumps(rows, indent=2))
    print(f"\nwritten to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
