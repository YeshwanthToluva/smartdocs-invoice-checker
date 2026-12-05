"""Local invoice reading: pdftotext, else tesseract + regex. Never needs a key."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from datetime import date
from pathlib import Path

from app.config import settings
from app.extract.invoice_schema import ExtractionError, InvoiceExtraction, LineItem

MAX_PAGES = settings.MAX_PAGES

SUBTOTAL_HINTS = (
    "subtotal",
    "sub total",
    "net amount",
    "net total",
    "net payable",
    "ex vat",
    "excl vat",
    "excluding vat",
)
TOTAL_HINTS = (
    "grand total",
    "total amount",
    "amount payable",
    "amount due",
    "balance due",
    "total due",
    "total",
)
VAT_HINTS = ("vat", "value added tax")
INVOICE_NO_HINTS = (
    "invoice no",
    "invoice number",
    "invoice #",
    "inv no",
    "invoice ref",
    "credit note no",
    "credit note",
    "credit memo",
)
PO_HINTS = ("po number", "p.o.", "purchase order")
CREDIT_HINTS = ("credit note", "credit memo")

MONEY = r"(-)?\s*(?:£|\$|€|rs\.?|inr|gbp|eur|usd)?\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)"
VAT_NO_RE = re.compile(r"\b((?:GB|IE|DE|FR)[A-Z0-9 ]{8,14})\b", re.I)
DATE_PATTERNS = [
    (re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b"), ("y", "m", "d")),
    (re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b"), ("d", "m", "y")),
    (re.compile(r"\b(\d{1,2})\s+([A-Za-z]{3,9})\s+(\d{4})\b"), ("d", "mon", "y")),
]
COUNTRY_BY_CURRENCY = {
    "GBP": "GB", "USD": "US", "EUR": "EU", "INR": "IN", "ZAR": "ZA",
    "NAD": "NA", "ZMW": "ZM", "AUD": "AU", "CAD": "CA",
}
ADDRESS_COUNTRY = (
    ("united kingdom", "GB"), ("great britain", "GB"), ("england", "GB"),
    ("united states", "US"), ("usa", "US"),
    ("india", "IN"), ("australia", "AU"), ("canada", "CA"),
    ("south africa", "ZA"), ("namibia", "NA"), ("zambia", "ZM"),
    ("germany", "EU"), ("france", "EU"), ("netherlands", "EU"),
    ("ireland", "EU"), ("spain", "EU"), ("italy", "EU"),
)
VAT_PREFIX_COUNTRY = {
    "GB": "GB", "IN": "IN", "AU": "AU", "ZA": "ZA", "CA": "CA", "US": "US",
    "DE": "EU", "FR": "EU", "IE": "EU", "NL": "EU", "ES": "EU", "IT": "EU",
    "BE": "EU", "AT": "EU", "PL": "EU", "SE": "EU", "DK": "EU", "FI": "EU",
    "PT": "EU",
}

MONTHS = {
    m: i
    for i, m in enumerate(
        [
            "jan",
            "feb",
            "mar",
            "apr",
            "may",
            "jun",
            "jul",
            "aug",
            "sep",
            "oct",
            "nov",
            "dec",
        ],
        start=1,
    )
}


def _run(cmd: list[str], timeout: int = 30) -> str:
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
    except FileNotFoundError as e:
        raise ExtractionError(f"{cmd[0]} is not installed.", cause=e) from e
    except subprocess.TimeoutExpired as e:
        raise ExtractionError("Reading the file took too long.", cause=e) from e
    if out.returncode != 0 and not out.stdout:
        raise ExtractionError(
            f"{cmd[0]} could not read the file.",
            cause=RuntimeError(out.stderr.decode("utf-8", "replace")[:200]),
        )
    return out.stdout.decode("utf-8", "replace")


def _amounts_near(text: str, hints: tuple[str, ...]) -> float | None:
    found: list[float] = []
    for raw in text.splitlines():
        line = re.sub(r"\b\d{2}[A-Z]{5}\d{4}[A-Z]\d[A-Z][A-Z0-9]\b", " ", raw).lower()
        if not any(h in line for h in hints):
            continue
        if any(x in line for x in ("vat no", "vat number", "vat reg", "gb ")):
            continue
        line = re.sub(r"\d+(?:\.\d+)?\s*%", " ", line)
        best: float | None = None
        for m in re.finditer(MONEY, line):
            try:
                v = float(m.group(2).replace(",", ""))
            except ValueError:
                continue
            if m.group(1):
                v = -v
            if v and (best is None or abs(v) > abs(best)):
                best = v
        if best is not None:
            found.append(best)
    return max(found, key=abs) if found else None


def _largest_amount(text: str) -> float | None:
    vals = []
    for m in re.finditer(MONEY, text.lower()):
        try:
            v = float(m.group(2).replace(",", ""))
        except ValueError:
            continue
        if m.group(1):
            v = -v
        if 1 <= abs(v) < 10_000_000:
            vals.append(v)
    return max(vals, key=abs) if vals else None


ITEM_RE = re.compile(
    r"^(?P<desc>.+?)\s+(?P<qty>-?\d+(?:\.\d+)?)\s+"
    r"(?P<unit>-?\s*(?:£|\$|€)?\s*[0-9][0-9,]*(?:\.[0-9]{1,2})?)\s+"
    r"(?P<amount>-?\s*(?:£|\$|€)?\s*[0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*$"
)


def _money(raw: str) -> float | None:
    negative = "-" in raw
    cleaned = re.sub(r"[^0-9.,]", "", raw).replace(",", "")
    try:
        value = float(cleaned)
    except ValueError:
        return None
    return -value if negative else value


def _line_items(text: str) -> list[LineItem]:
    items: list[LineItem] = []
    for raw in text.splitlines():
        m = ITEM_RE.match(raw.strip())
        if not m:
            continue
        desc = re.sub(r"\s{2,}", " ", m.group("desc")).strip()
        low = desc.lower()
        if any(h in low for h in ("tel", "phone", "vat", "invoice", "due date", "po number")):
            continue
        if m.group("qty").startswith("0"):
            continue
        if not desc or desc.lower().startswith(("description", "qty")):
            continue
        if any(h in desc.lower() for h in ("subtotal", "carried", "brought", "total", "vat")):
            continue
        qty = _money(m.group("qty"))
        unit = _money(m.group("unit"))
        amount = _money(m.group("amount"))
        if qty is None or unit is None or amount is None:
            continue
        items.append(
            LineItem(description=desc[:200], qty=qty, unit_price=unit, amount=amount)
        )
    return items


def _pdf_pages(path: Path) -> int | None:
    try:
        out = subprocess.run(
            ["pdfinfo", str(path)], capture_output=True, timeout=20, check=False
        ).stdout.decode("utf-8", "replace")
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    for line in out.splitlines():
        if line.lower().startswith("pages:"):
            try:
                return int(line.split(":", 1)[1].strip())
            except ValueError:
                return None
    return None


def _find_dates(text: str) -> list[date]:
    out: list[date] = []
    for pattern, order in DATE_PATTERNS:
        for m in pattern.finditer(text):
            parts = dict(zip(order, m.groups()))
            try:
                month = (
                    MONTHS.get(parts["mon"][:3].lower())
                    if "mon" in parts
                    else int(parts["m"])
                )
                assert month
                found = date(int(parts.get("y") or 0), month, int(parts["d"]))
            except (ValueError, KeyError, TypeError):
                continue
            if found not in out:
                out.append(found)
    return out


def _tagged(text: str, hints: tuple[str, ...]) -> str | None:
    for raw in text.splitlines():
        low = raw.lower()
        for hint in hints:
            cut = low.find(hint)
            if cut < 0:
                continue
            rest = raw[cut + len(hint):]
            rest = re.sub(r"^[\s.:#\-|]*", "", rest)
            m = re.match(r"([A-Za-z0-9][A-Za-z0-9\-/]{1,40})", rest)
            if m:
                return m.group(1).strip(":# ")[:60]
    return None


def _find_currency(text: str) -> str:
    low = text.lower()
    checks = (
        ("₹", "INR"), ("inr", "INR"), ("gstin", "INR"),
        ("a$", "AUD"), ("aud", "AUD"), ("c$", "CAD"), ("cad", "CAD"),
        ("€", "EUR"), ("eur", "EUR"),
        ("£", "GBP"), ("gbp", "GBP"),
        ("zł", "PLN"), ("zar", "ZAR"), ("nad", "NAD"), ("zmw", "ZMW"),
        ("$", "USD"), ("usd", "USD"),
    )
    for token, code in checks:
        if token in low:
            return code
    return "GBP"


def _find_country(text: str, vat_no: str, currency: str) -> str | None:
    prefix = re.match(r"([A-Z]{2})", vat_no or "")
    if prefix and prefix.group(1) in VAT_PREFIX_COUNTRY:
        return VAT_PREFIX_COUNTRY[prefix.group(1)]
    low = text.lower()
    for name, code in ADDRESS_COUNTRY:
        if name in low:
            return code
    return COUNTRY_BY_CURRENCY.get((currency or "GBP").upper())


def _find_vendor(text: str) -> str | None:
    for raw in text.splitlines()[:10]:
        for line in re.split(r"\s{2,}", raw.strip()):
            line = line.strip()
            if len(line) < 3 or len(line) > 60:
                continue
            if sum(c.isalpha() for c in line) >= max(3, len(line) // 2):
                return line[:120]
    return None


def extract(data: bytes, filename: str, content_type: str) -> InvoiceExtraction:
    suffix = Path(filename).suffix.lower() or (
        ".pdf" if "pdf" in content_type else ".png"
    )
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=True) as tmp:
        tmp.write(data)
        tmp.flush()
        path = Path(tmp.name)
        if "pdf" in content_type or suffix == ".pdf":
            text = _run(["pdftotext", "-layout", str(path), "-"])
            digital = len(text.strip()) >= 40
            if not digital:
                if not shutil.which("tesseract"):
                    raise ExtractionError(
                        "This file is a scan and this server cannot read images."
                    )
                out = Path(tempfile.mkdtemp()) / "page"
                _run(
                    [
                        "pdftoppm",
                        "-png",
                        "-r",
                        "200",
                        "-f",
                        "1",
                        "-l",
                        str(MAX_PAGES),
                        str(path),
                        str(out),
                    ]
                )
                pages = sorted(out.parent.glob("page*.png"))
                text = "\n\n".join(
                    _run(
                        ["tesseract", str(page), "stdout", "--psm", "6"], timeout=90
                    )
                    for page in pages
                ) if pages else ""
        else:
            if not shutil.which("tesseract"):
                raise ExtractionError("This server cannot read images.")
            text = _run(["tesseract", str(path), "stdout", "--psm", "6"], timeout=60)
            digital = False

    low = text.lower()
    subtotal = _amounts_near(text, SUBTOTAL_HINTS)
    vat = _amounts_near(text, VAT_HINTS)
    total = _amounts_near(text, TOTAL_HINTS) or _largest_amount(text)
    if vat is not None and total is not None and vat >= total > 0:
        vat = None
    is_cn = any(h in low for h in CREDIT_HINTS) or (
        total is not None and total < 0
    )
    dates = _find_dates(text)
    m = VAT_NO_RE.search(text)
    supplier_vat_no = m.group(1).upper().replace(" ", "") if m else ""
    currency = _find_currency(text)
    base = 0.88 if digital else 0.55
    conf = {
        "total": base if total is not None else 0.0,
        "invoice_date": base if dates else 0.0,
        "vendor": base - 0.1 if _find_vendor(text) else 0.0,
    }
    return InvoiceExtraction(
        vendor=_find_vendor(text),
        invoice_no=_tagged(text, INVOICE_NO_HINTS),
        invoice_date=dates[0] if dates else None,
        due_date=dates[1] if len(dates) > 1 else None,
        po_number=_tagged(text, PO_HINTS),
        subtotal=subtotal,
        vat_amount=vat,
        total=total,
        currency=currency,
        country=_find_country(text, supplier_vat_no, currency),
        supplier_vat_no=supplier_vat_no,
        line_items=_line_items(text),
        page_count=_pdf_pages(path) if "pdf" in content_type or suffix == ".pdf" else 1,
        is_credit_note=is_cn,
        field_confidences=conf,
        engine="local",
        engine_note="Read from the PDF's own text."
        if digital
        else "Recognised from an image — check the figures.",
        raw_text=text[:8000],
    )
