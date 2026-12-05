"""Slice the Hyperbots synthetic invoices and render them to PDF.

No model calls. Hyperbots publishes 200 invoices with HTML, OCR text and gold
JSON in one 737 KB JSONL file. We keep six, one per layout/country pair, and
render the HTML to PDF with the local Chromium so the vision model sees a real
page rather than parsed text.

    .venv/bin/python scripts/prepare_hyperbots.py

Source: https://huggingface.co/datasets/hyperbots-inc/synthetic-invoice-extraction
Data licence: CC BY 4.0.
"""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "testing-datasets" / "hyperbots"
URL = (
    "https://huggingface.co/datasets/hyperbots-inc/synthetic-invoice-extraction"
    "/resolve/main/data/test.jsonl"
)
# layout + country pairs, spread across currencies and line-item counts
WANTED = [
    ("classic", "UK"),
    ("modern", "IN"),
    ("two-column", "US"),
    ("ledger", "DE"),
    ("compact", "CA"),
    ("classic", "AU"),
]


def chromium() -> str | None:
    candidates = list(
        Path.home().glob(".cache/ms-playwright/chromium-*/chrome-linux64/chrome")
    )
    if candidates:
        return str(candidates[0])
    for name in ("chromium", "chromium-browser", "google-chrome"):
        found = subprocess.run(["which", name], capture_output=True, text=True)
        if found.returncode == 0:
            return found.stdout.strip()
    return None


def render_pdf(chrome: str, html: str, target: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "invoice.html"
        src.write_text(html)
        subprocess.run(
            [
                chrome,
                "--headless",
                "--no-sandbox",
                "--disable-gpu",
                "--no-pdf-header-footer",
                f"--print-to-pdf={target}",
                src.as_uri(),
            ],
            capture_output=True,
            timeout=60,
            check=False,
        )


def num(value) -> float | None:
    if value is None:
        return None
    cleaned = re.sub(r"[^0-9.\-]", "", str(value))
    try:
        return float(cleaned)
    except ValueError:
        return None


def main() -> int:
    (OUT / "documents").mkdir(parents=True, exist_ok=True)
    (OUT / "answers").mkdir(parents=True, exist_ok=True)
    raw = urllib.request.urlopen(URL, timeout=120).read().decode()
    rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
    by_pair = {}
    for row in rows:
        by_pair.setdefault((row["layout"], row["country"]), row)
    picked = []
    for pair in WANTED:
        if pair in by_pair:
            picked.append(by_pair[pair])
    if not picked:
        picked = rows[:6]

    chrome = chromium()
    expected = {}
    for row in picked:
        name = f"{row['id']}-{row['layout']}-{row['country'].lower()}"
        answer = row["labels"]["entities"]
        expected[name] = {
            "file": f"documents/{name}.pdf",
            "category": "hyperbots",
            "description": f"{row['layout']} layout, {row['country']}",
            "vendor": answer.get("vendor_name"),
            "invoice_no": answer.get("invoice_number"),
            "invoice_date": answer.get("date"),
            "due_date": answer.get("due_date"),
            "currency": answer.get("currency"),
            "subtotal": num(answer.get("subtotal")),
            "vat_amount": num(answer.get("tax_amount")),
            "total": num(answer.get("total_amount")),
            "is_credit_note": False,
            "line_items": row["labels"].get("line_items"),
            "source": "hyperbots-inc/synthetic-invoice-extraction",
        }
        (OUT / "answers" / f"{name}.json").write_text(json.dumps(row, indent=2))
        if chrome:
            render_pdf(chrome, row["html"], OUT / "documents" / f"{name}.pdf")
        print(f"ready {name}")
    (OUT / "expected.json").write_text(json.dumps(expected, indent=2))
    (OUT / "README.md").write_text(
        "# Hyperbots synthetic invoice slice\n\n"
        "Source: https://huggingface.co/datasets/hyperbots-inc/synthetic-invoice-extraction\n"
        "Licence: CC BY 4.0. Six invoices selected from the 200-row test split, HTML\n"
        "rendered to PDF locally by `scripts/prepare_hyperbots.py`.\n"
    )
    print(f"\n{len(expected)} documents in {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
