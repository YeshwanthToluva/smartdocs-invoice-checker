"""Download four FATURA2 invoice images for layout robustness. No model calls.

FATURA2 carries token and bounding-box annotations, not a header-level answer
key for vendor, totals and tax. It is useful for "does the reader survive this
layout at all", not for claiming field accuracy. It stays out of the scored
public benchmark for that reason.

    .venv/bin/python scripts/prepare_fatura.py

Source: https://huggingface.co/datasets/mathieu1256/FATURA2-invoices
Data licence: CC BY 4.0.
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "testing-datasets" / "fatura"
API = (
    "https://datasets-server.huggingface.co/rows"
    "?dataset=mathieu1256/FATURA2-invoices&config=default&split=test"
)
OFFSETS = [0, 300, 700, 1100]


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "smartdocs/1.0"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def main() -> int:
    (OUT / "documents").mkdir(parents=True, exist_ok=True)
    (OUT / "answers").mkdir(parents=True, exist_ok=True)
    expected = {}
    for offset in OFFSETS:
        payload = json.loads(get(f"{API}&offset={offset}&length=1").decode())
        row = payload["rows"][0]["row"]
        doc_id = str(row.get("id") or f"offset-{offset}")
        name = f"fatura-{doc_id}"
        image_url = row["image"]["src"]
        target = OUT / "documents" / f"{name}.jpg"
        if not target.exists():
            target.write_bytes(get(image_url))
        (OUT / "answers" / f"{name}.json").write_text(json.dumps(row, indent=2))
        expected[name] = {
            "file": f"documents/{name}.jpg",
            "category": "fatura-layout",
            "description": "Layout robustness only; no header answer key in FATURA2",
            "header_fields": None,
            "tokens": len(row.get("tokens") or []),
            "source": "mathieu1256/FATURA2-invoices",
        }
        print(f"ready {name} ({len(row.get('tokens') or [])} tokens)")
    (OUT / "expected.json").write_text(json.dumps(expected, indent=2))
    (OUT / "README.md").write_text(
        "# FATURA2 layout slice\n\n"
        "Source: https://huggingface.co/datasets/mathieu1256/FATURA2-invoices\n"
        "Licence: CC BY 4.0. Four test images. FATURA2 has token and bbox tags, not\n"
        "a header-level key, so these are for robustness and layout checks, not for\n"
        "a field-accuracy claim.\n"
    )
    print(f"\n{len(expected)} documents in {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
