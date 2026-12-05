"""Download a small stratified slice of the public Invoice Extraction Benchmark.

No model calls happen here. This only fetches documents and answer keys, so the
external evaluation can run later on purpose, on a known set, instead of
burning credits on a random pile of invoices.

    .venv/bin/python scripts/prepare_benchmark.py

Source: https://huggingface.co/datasets/drew-ipp/invoice-extraction-benchmark
Data licence: CC BY 4.0. The benchmark is itself synthetic but covers clean
digital PDFs, scans, phone photos, handwriting, credits, multipage and hard
cases, which the nine local samples cannot.
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "testing-datasets" / "drew_ipp"
BASE = (
    "https://huggingface.co/datasets/drew-ipp/invoice-extraction-benchmark"
    "/resolve/main/corpus/v1"
)

# One per category, plus a UK clean invoice. Deliberately small: eleven
# documents, enough to find layout failures without a large model bill.
IDS = [
    "clean-us-clean-simple",
    "clean-gb-mono-plain",
    "currency-usd-1",
    "tax-exclusive-vat-column-za",
    "credit-note-minus-za",
    "multipage-2p-za-1",
    "freight-carrier-us-1",
    "scan-grayscale-scan-mild",
    "photo-perspective-mild",
    "handwritten-invoice-book-neat-1",
    "hard-multiple-invoices-2",
]


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "smartdocs/1.0"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def main() -> int:
    manifest = json.loads(get(BASE + "/manifest.json").decode())["documents"]
    by_id = {d["doc_id"]: d for d in manifest}
    (OUT / "documents").mkdir(parents=True, exist_ok=True)
    (OUT / "answers").mkdir(parents=True, exist_ok=True)

    expected = {}
    for doc_id in IDS:
        meta = by_id.get(doc_id)
        if not meta:
            print(f"skip {doc_id}: not in manifest")
            continue
        rel = meta["file"]
        name = Path(rel).name
        doc_path = OUT / "documents" / name
        answer_path = OUT / "answers" / f"{doc_id}.json"
        if not doc_path.exists():
            doc_path.write_bytes(get(f"{BASE}/{rel}"))
        if not answer_path.exists():
            answer_path.write_bytes(get(f"{BASE}/answers/{doc_id}.json"))
        answer = json.loads(answer_path.read_text())["expected"]
        expected[doc_id] = {
            "file": f"documents/{name}",
            "category": meta["category"],
            "description": meta.get("description"),
            "vendor": answer.get("vendor_name"),
            "invoice_no": answer.get("invoice_number"),
            "invoice_date": answer.get("invoice_date"),
            "due_date": answer.get("due_date"),
            "currency": answer.get("currency"),
            "subtotal": answer.get("subtotal"),
            "vat_amount": answer.get("tax"),
            "total": answer.get("total"),
            "is_credit_note": answer.get("document_type") == "credit_note",
            "line_amounts": [li.get("amount") for li in answer.get("lines") or []],
        }
        print(f"ready {doc_id} ({meta['category']})")

    (OUT / "expected.json").write_text(json.dumps(expected, indent=2))
    (OUT / "README.md").write_text(
        "# Invoice Extraction Benchmark, small slice\n\n"
        "Source: https://huggingface.co/datasets/drew-ipp/invoice-extraction-benchmark\n\n"
        "Data licence: CC BY 4.0. Made by InvoiceParser Pro. This repository only\n"
        "contains eleven documents and their answer keys, downloaded by\n"
        "`scripts/prepare_benchmark.py`, for evaluation. It is not redistributed as\n"
        "our own data.\n"
    )
    print(f"\n{len(expected)} documents in {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
