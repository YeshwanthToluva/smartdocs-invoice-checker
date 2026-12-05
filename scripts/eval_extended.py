"""Extended public evaluation: primary vs forced fallback, validation checks, manual actuals.

This spends model credits. Run only when intended:

    .venv/bin/python scripts/eval_extended.py --confirm-spend

Outputs:
- docs/public_benchmark_extended.json
- docs/fallback_recovery.json
- docs/fatura_layout.json
- evaluation/manual_review.csv actual columns
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from app import checks  # noqa: E402
from app.extract import gateway  # noqa: E402
from app.config import settings  # noqa: E402
from scripts.eval_benchmark import FIELDS, line_amounts, load_cases  # noqa: E402

MEDIA = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg"}
MONEY = ("subtotal", "vat_amount", "total")
POLICY_WARNS = {"dates", "amount-threshold"}


def norm(value) -> str:
    return "".join(ch for ch in str(value or "").lower() if ch.isalnum())


def field_ok(field: str, want, got) -> bool:
    if want is None:
        return True
    if field in MONEY:
        return got is not None and abs(float(got) - float(want)) <= 0.02
    if field in ("vendor", "invoice_no"):
        return norm(got) == norm(want)
    if field == "is_credit_note":
        return bool(got) == bool(want)
    return str(got or "").strip() == str(want).strip()


def compare_fields(exp: dict, ex: dict) -> dict:
    bad = []
    for field in FIELDS:
        if exp.get(field) is None:
            continue
        if field in MONEY:
            got = ex.get(f"normalized_{field}")
            if got is None and ex.get(field) is not None:
                got = abs(float(ex[field]))
            want = abs(float(exp[field]))
            ok = got is not None and abs(float(got) - want) <= 0.02
        else:
            ok = field_ok(field, exp.get(field), ex.get(field))
        if not ok:
            bad.append(field)
    return {"misses": bad, "exact": not bad}


def run_checks(ex: dict) -> list[dict]:
    return [
        checks.check_required_fields(ex),
        checks.check_arithmetic(ex),
        checks.check_vat(ex),
        checks.check_dates(ex),
        checks.check_low_confidence(ex),
        checks.check_amount_threshold(ex),
        checks.check_single_document(ex),
        checks.check_credit_note(ex),
    ]


def extract(path: Path, model: str) -> tuple[dict, float]:
    start = time.time()
    ex = gateway.extract(path.read_bytes(), path.name, MEDIA[path.suffix.lower()], model=model)
    return ex.model_dump(mode="json"), round(time.time() - start, 2)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--confirm-spend", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    if not args.confirm_spend:
        raise SystemExit("This calls the model. Re-run with --confirm-spend.")
    primary_model = settings.GATEWAY_MODEL or "gemini-3.8-flash"
    fallback_model = settings.GATEWAY_FALLBACK_MODEL or "qwen3-vl-plus"
    cases = load_cases()
    if args.limit:
        cases = cases[: args.limit]
    print(f"{len(cases)} labelled documents; forcing primary and fallback.", flush=True)

    docs = []
    fallback_rows = []
    for idx, (key, base, exp) in enumerate(cases, 1):
        path = base / exp["file"]
        print(f"[{idx}/{len(cases)}] {key}", flush=True)
        primary, primary_seconds = extract(path, primary_model)
        fallback, fallback_seconds = extract(path, fallback_model)
        primary_score = compare_fields(exp, primary)
        fallback_score = compare_fields(exp, fallback)
        trigger = gateway._needs_second_opinion(
            gateway.InvoiceExtraction.model_validate(primary)
        )
        primary_set, fallback_set = set(primary_score["misses"]), set(fallback_score["misses"])
        fixed = sorted(primary_set - fallback_set)
        regressed = sorted(fallback_set - primary_set)
        both_wrong = sorted(primary_set & fallback_set)
        app = fallback if trigger and gateway._rank(gateway.InvoiceExtraction.model_validate(fallback)) > gateway._rank(gateway.InvoiceExtraction.model_validate(primary)) else primary
        results = run_checks(app)
        docs.append({
            "key": key,
            "expected": exp,
            "actual": {field: app.get(field) for field in FIELDS},
            "line_count": len(app.get("line_items") or []),
            "engine": app.get("engine"),
            "engine_note": app.get("engine_note"),
            "checks": results,
            "primary_misses": primary_score["misses"],
            "fallback_misses": fallback_score["misses"],
            "fallback_triggered": trigger,
            "fallback_fixed": fixed,
            "fallback_regressed": regressed,
            "primary_seconds": primary_seconds,
            "fallback_seconds": fallback_seconds,
        })
        fallback_rows.append({
            "key": key,
            "triggered": trigger,
            "primary_misses": primary_score["misses"],
            "fallback_misses": fallback_score["misses"],
            "fixed": fixed,
            "regressed": regressed,
            "both_wrong": both_wrong,
        })

    expected_fields = sum(1 for _, _, exp in cases for f in FIELDS if exp.get(f) is not None)
    primary_correct = expected_fields - sum(len(r["primary_misses"]) for r in fallback_rows)
    fallback_correct = expected_fields - sum(len(r["fallback_misses"]) for r in fallback_rows)
    recovery = {
        "primary_model": primary_model,
        "fallback_model": fallback_model,
        "documents": len(cases),
        "expected_fields": expected_fields,
        "primary_correct_fields": primary_correct,
        "fallback_correct_fields": fallback_correct,
        "primary_accuracy": round(primary_correct / expected_fields, 4) if expected_fields else None,
        "fallback_accuracy": round(fallback_correct / expected_fields, 4) if expected_fields else None,
        "triggered_documents": sum(1 for r in fallback_rows if r["triggered"]),
        "documents_with_a_fix": sum(1 for r in fallback_rows if r["fixed"]),
        "fixed_fields": sum(len(r["fixed"]) for r in fallback_rows),
        "regressed_fields": sum(len(r["regressed"]) for r in fallback_rows),
        "both_wrong_fields": sum(len(r["both_wrong"]) for r in fallback_rows),
        "note": "Forced comparison. Production calls the fallback only when primary rank is below 4 or average confidence is below 0.75.",
        "rows": fallback_rows,
    }

    (ROOT / "docs/public_benchmark_extended.json").write_text(json.dumps(docs, indent=2))
    (ROOT / "docs/fallback_recovery.json").write_text(json.dumps(recovery, indent=2))

    # FATURA layout robustness: no field answer key, so record survival and field presence.
    fatura = []
    fatura_expected = json.loads((ROOT / "testing-datasets/fatura/expected.json").read_text())
    for name, exp in fatura_expected.items():
        path = ROOT / "testing-datasets/fatura" / exp["file"]
        ex, seconds = extract(path, primary_model)
        fatura.append({
            "document": name,
            "engine": ex.get("engine"),
            "seconds": seconds,
            "vendor_present": bool(ex.get("vendor")),
            "invoice_no_present": bool(ex.get("invoice_no")),
            "invoice_date_present": bool(ex.get("invoice_date")),
            "total_present": ex.get("total") is not None,
            "line_items": len(ex.get("line_items") or []),
            "tokens_in_dataset": exp.get("tokens"),
            "note": "Layout survival only. FATURA2 has no header-level answer key.",
        })
    (ROOT / "docs/fatura_layout.json").write_text(json.dumps(fatura, indent=2))

    # Fill the manual review actual columns from the selected app read.
    manual = ROOT / "evaluation/manual_review.csv"
    rows = list(csv.DictReader(manual.open()))
    by_key = {d["key"]: d for d in docs}
    for row in rows:
        key = f"{row['dataset']}:{row['document']}"
        doc = by_key.get(key)
        if not doc:
            continue
        actual = doc["actual"]
        row["actual_vendor"] = actual.get("vendor") or ""
        row["actual_invoice_no"] = actual.get("invoice_no") or ""
        row["actual_invoice_date"] = actual.get("invoice_date") or ""
        row["actual_currency"] = actual.get("currency") or ""
        row["actual_subtotal"] = "" if actual.get("subtotal") is None else str(actual["subtotal"])
        row["actual_vat"] = "" if actual.get("vat_amount") is None else str(actual["vat_amount"])
        row["actual_total"] = "" if actual.get("total") is None else str(actual["total"])
        row["actual_line_count"] = str(doc["line_count"])
        miss = set(doc["primary_misses"])
        if not miss:
            row["verdict"] = "match"
            row["notes"] = "All expected fields matched."
        elif miss <= {"subtotal", "vat_amount", "total"} and all(
            (abs(float(doc["actual"].get(f) or 0)) - abs(float(doc["expected"].get(f) or 0))) <= 0.02
            for f in miss
        ):
            row["verdict"] = "sign difference"
            row["notes"] = "Printed sign kept; absolute accounting value matches."
        else:
            row["verdict"] = "mismatch"
            row["notes"] = "Misses: " + ", ".join(sorted(miss))
    with manual.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(json.dumps({k: recovery[k] for k in recovery if k != "rows"}, indent=2))
    print(f"wrote {manual}, docs/public_benchmark_extended.json, docs/fatura_layout.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
