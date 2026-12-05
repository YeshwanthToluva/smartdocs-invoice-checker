"""Score the labelled public slices. THIS SPENDS MODEL CREDITS.

    .venv/bin/python scripts/eval_benchmark.py --models gemini-3.8-flash --confirm-spend

Scores drew_ipp (11 docs) and Hyperbots (6 docs). FATURA is not scored because
it has no header answer key. The app's UK VAT and duplicate checks are not
applied here; this measures whether the reader saw the right fields.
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

DATA = ROOT / "testing-datasets"
SOURCES = [
    ("drew_ipp", DATA / "drew_ipp" / "expected.json", DATA / "drew_ipp"),
    ("hyperbots", DATA / "hyperbots" / "expected.json", DATA / "hyperbots"),
]
MEDIA = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg"}
MONEY = ("subtotal", "vat_amount", "total")
FIELDS = (
    "vendor",
    "invoice_no",
    "invoice_date",
    "due_date",
    "currency",
    "subtotal",
    "vat_amount",
    "total",
    "is_credit_note",
)


def load_cases() -> list[tuple[str, Path, dict]]:
    cases = []
    for label, expected_path, base in SOURCES:
        if not expected_path.exists():
            continue
        for doc_id, exp in json.loads(expected_path.read_text()).items():
            cases.append((f"{label}:{doc_id}", base, exp))
    return cases


def norm(value) -> str:
    return "".join(ch for ch in str(value or "").lower() if ch.isalnum())


def field_ok(field: str, want, got) -> bool:
    if field in MONEY:
        return got is not None and abs(float(got) - float(want)) <= 0.02
    if field in ("vendor", "invoice_no"):
        return norm(got) == norm(want)
    if field == "is_credit_note":
        return bool(got) == bool(want)
    return str(got or "").strip() == str(want).strip()


def line_amounts(exp: dict) -> list[float]:
    if exp.get("line_amounts"):
        return [float(x) for x in exp["line_amounts"] if x is not None]
    out = []
    for item in exp.get("line_items") or []:
        value = item.get("total") if isinstance(item, dict) else item
        if value is not None:
            out.append(float(str(value).replace(",", "").replace("£", "")))
    return out


def line_f1(want: list[float], got: list[float]) -> float:
    want_left, got_left = list(want), [float(x) for x in got if x is not None]
    if not want_left and not got_left:
        return 1.0
    if not want_left or not got_left:
        return 0.0
    matched = 0
    for x in list(got_left):
        hit = next((w for w in want_left if abs(w - x) <= 0.02), None)
        if hit is not None:
            want_left.remove(hit)
            got_left.remove(x)
            matched += 1
    precision = matched / len(got)
    recall = matched / len(want)
    return 0.0 if matched == 0 else 2 * precision * recall / (precision + recall)


def score_model(model: str, cases: list[tuple[str, Path, dict]]) -> dict:
    source_hits = {f: 0 for f in FIELDS}
    source_totals = {f: 0 for f in FIELDS}
    acc_hits = {f: 0 for f in FIELDS}
    acc_totals = {f: 0 for f in FIELDS}
    direction_hits = 0
    direction_total = 0
    source_exact = 0
    acc_exact = 0
    line_scores: list[float] = []
    acc_line_scores: list[float] = []
    times: list[float] = []
    misses: list[str] = []
    acc_misses: list[str] = []
    by_source: dict[str, dict] = {}
    for key, base, exp in cases:
        source = key.split(":", 1)[0]
        src = by_source.setdefault(
            source,
            {"docs": 0, "source_hits": 0, "source_total": 0, "acc_hits": 0,
             "acc_total": 0, "source_exact": 0, "acc_exact": 0},
        )
        src["docs"] += 1
        path = base / exp["file"]
        start = time.time()
        try:
            if model == "local":
                ex = local.extract(path.read_bytes(), path.name, MEDIA[path.suffix.lower()])
            else:
                ex = gateway.extract(
                    path.read_bytes(), path.name, MEDIA[path.suffix.lower()], model=model
                )
            exd = ex.model_dump()
        except Exception as exc:  # noqa: BLE001
            misses.append(f"{key}: {str(exc)[:90]}")
            times.append(time.time() - start)
            continue
        times.append(time.time() - start)
        doc_source_ok = True
        doc_acc_ok = True

        for field in FIELDS:
            if exp.get(field) is None:
                continue
            source_totals[field] += 1
            acc_totals[field] += 1
            src["source_total"] += 1
            src["acc_total"] += 1
            source_ok = field_ok(field, exp.get(field), exd.get(field))
            if field in MONEY:
                got_norm = exd.get(f"normalized_{field}")
                if got_norm is None and exd.get(field) is not None:
                    got_norm = abs(float(exd[field]))
                acc_ok = got_norm is not None and abs(float(got_norm) - abs(float(exp[field]))) <= 0.02
            else:
                acc_ok = source_ok
            if source_ok:
                source_hits[field] += 1
                src["source_hits"] += 1
            else:
                doc_source_ok = False
                misses.append(f"{key} {field}: want {exp.get(field)!r} got {exd.get(field)!r}")
            if acc_ok:
                acc_hits[field] += 1
                src["acc_hits"] += 1
            else:
                doc_acc_ok = False
                acc_misses.append(f"{key} {field}: want {exp.get(field)!r} got {exd.get(field)!r}")

        want_direction = "credit" if exp.get("is_credit_note") else "debit"
        got_direction = exd.get("transaction_direction") or "debit"
        direction_total += 1
        acc_totals["direction"] = acc_totals.get("direction", 0) + 1
        src["acc_total"] += 1
        if got_direction == want_direction:
            direction_hits += 1
            acc_hits["direction"] = acc_hits.get("direction", 0) + 1
            src["acc_hits"] += 1
        else:
            doc_acc_ok = False
            acc_misses.append(f"{key} direction: want {want_direction} got {got_direction}")

        want_lines = line_amounts(exp)
        if want_lines:
            got_lines = [li.get("amount") for li in exd.get("line_items") or []]
            line_scores.append(line_f1(want_lines, got_lines))
            acc_line_scores.append(
                line_f1([abs(x) for x in want_lines], [abs(float(x)) for x in got_lines if x is not None])
            )
        if doc_source_ok:
            source_exact += 1
            src["source_exact"] += 1
        if doc_acc_ok:
            acc_exact += 1
            src["acc_exact"] += 1

    source_score = sum(source_hits.values())
    source_total = sum(source_totals.values())
    acc_score = sum(acc_hits.values())
    acc_total = sum(acc_totals.values())
    return {
        "model": model,
        "documents": len(cases),
        "source": {
            "hits": source_hits,
            "totals": source_totals,
            "score": source_score,
            "total": source_total,
            "field_accuracy": round(source_score / source_total, 4) if source_total else None,
            "exact_documents": source_exact,
        },
        "accounting": {
            "hits": acc_hits,
            "totals": acc_totals,
            "score": acc_score,
            "total": acc_total,
            "field_accuracy": round(acc_score / acc_total, 4) if acc_total else None,
            "exact_documents": acc_exact,
            "direction_hits": direction_hits,
            "direction_total": direction_total,
        },
        "line_f1_source": round(statistics.mean(line_scores), 3) if line_scores else None,
        "line_f1_accounting": round(statistics.mean(acc_line_scores), 3) if acc_line_scores else None,
        "median_seconds": round(statistics.median(times), 2) if times else None,
        "by_source": by_source,
        "misses": misses,
        "accounting_misses": acc_misses,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="*", default=[settings.GATEWAY_MODEL or "gemini-3.8-flash"])
    ap.add_argument("--limit", type=int, default=0, help="first N documents, for a cheap smoke run")
    ap.add_argument("--confirm-spend", action="store_true")
    args = ap.parse_args()
    if not args.confirm_spend:
        raise SystemExit("This calls the model. Re-run with --confirm-spend when you mean it.")
    cases = load_cases()
    if args.limit:
        cases = cases[: args.limit]
    print(f"{len(cases)} labelled documents: drew_ipp + Hyperbots. FATURA is not scored.")
    rows = []
    for model in args.models:
        print(f"scoring {model} ...", flush=True)
        rows.append(score_model(model, cases))
    for r in rows:
        src = r["source"]
        acc = r["accounting"]
        print(
            f"\n{r['model']}: source {src['score']}/{src['total']} "
            f"({(src['field_accuracy'] or 0) * 100:.1f}%), "
            f"accounting {acc['score']}/{acc['total']} "
            f"({(acc['field_accuracy'] or 0) * 100:.1f}%), "
            f"exact source {src['exact_documents']}/{r['documents']}, "
            f"exact accounting {acc['exact_documents']}/{r['documents']}, "
            f"line F1 source {r['line_f1_source']}, accounting {r['line_f1_accounting']}, "
            f"median {r['median_seconds']}s"
        )
        for source, s in r["by_source"].items():
            a = s["acc_hits"] / s["acc_total"] if s["acc_total"] else 0
            print(f"  {source}: accounting {s['acc_hits']}/{s['acc_total']} ({a * 100:.1f}%), exact {s['acc_exact']}/{s['docs']}")
        for miss in r["misses"]:
            print(f"  - source: {miss}")
        for miss in r["accounting_misses"]:
            print(f"  - accounting: {miss}")
    out = ROOT / "docs" / "public_benchmark.json"
    out.write_text(json.dumps(rows, indent=2))
    print(f"\nwritten to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
