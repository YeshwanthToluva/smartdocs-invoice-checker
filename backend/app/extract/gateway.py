"""Invoice extraction via an OpenAI-dialect vision gateway."""

from __future__ import annotations

import base64
import json
import logging
import subprocess
import tempfile
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

from app.config import settings
from app.extract.invoice_schema import ExtractionError, InvoiceExtraction, LineItem

log = logging.getLogger("smartdocs.extract.gateway")

IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}

PROMPT = """You are reading one supplier invoice for an invoice-checking system.

Return only what you can actually see. If a field is not legible or not present,
return null for it — never estimate, never infer a plausible value.

- vendor: the trading name of the supplier.
- invoice_no: the invoice/reference number.
- invoice_date / due_date: as YYYY-MM-DD.
- po_number: the purchase order number, if shown.
- subtotal: net amount before VAT. vat_amount: VAT total. total: amount payable.
- freight_amount: freight, shipping or delivery charge printed outside the subtotal.
- other_charges: other non-item charges printed outside the subtotal.
- invoice_discount: an invoice-level discount applied after the subtotal. Use 0 when none.
- currency: 3-letter code. country: the supplier's 2-letter country code if visible.
- supplier_vat_no: the supplier's VAT, GST or tax number, if shown.
- line_items: itemised lines with description, qty, unit_price, amount.
  If the line shows a discount, include it as printed (negative when the invoice shows
  -11.30). If the line shows a taxable value, tax rate or tax amount, include
  taxable_value, tax_rate and tax_amount. Do not add them up yourself.
  On Indian GST invoices CGST and SGST are printed separately: tax_rate is
  CGST% + SGST% (for example 9 + 9 = 18), and tax_amount is CGST amount +
  SGST amount. Never store one component as the line tax total.
- is_credit_note: true if this is a credit note, not an invoice.
- document_count: how many separate invoices or credit notes are in this file.
- multiple_invoices: true when that count is more than one. Extract the first one.
- field_confidences: 0 to 1 per field, reflecting how clearly you could read it."""

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "vendor": {"type": ["string", "null"]},
        "invoice_no": {"type": ["string", "null"]},
        "invoice_date": {"type": ["string", "null"]},
        "due_date": {"type": ["string", "null"]},
        "po_number": {"type": ["string", "null"]},
        "subtotal": {"type": ["number", "null"]},
        "vat_amount": {"type": ["number", "null"]},
        "total": {"type": ["number", "null"]},
        "freight_amount": {"type": ["number", "null"]},
        "other_charges": {"type": ["number", "null"]},
        "invoice_discount": {"type": ["number", "null"]},
        "currency": {"type": ["string", "null"]},
        "country": {"type": ["string", "null"]},
        "supplier_vat_no": {"type": ["string", "null"]},
        "is_credit_note": {"type": ["boolean", "null"]},
        "document_count": {"type": ["integer", "null"]},
        "multiple_invoices": {"type": ["boolean", "null"]},
        "line_items": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "description": {"type": "string"},
                    "qty": {"type": ["number", "null"]},
                    "unit_price": {"type": ["number", "null"]},
                    "amount": {"type": ["number", "null"]},
                    "discount": {"type": ["number", "null"]},
                    "taxable_value": {"type": ["number", "null"]},
                    "tax_rate": {"type": ["number", "null"]},
                    "tax_amount": {"type": ["number", "null"]},
                },
                "required": ["description", "qty", "unit_price", "amount", "discount", "taxable_value", "tax_rate", "tax_amount"],
            },
        },
        "field_confidences": {"type": "object", "additionalProperties": True},
    },
    "required": [
        "vendor",
        "invoice_no",
        "invoice_date",
        "due_date",
        "po_number",
        "subtotal",
        "vat_amount",
        "total",
        "freight_amount",
        "other_charges",
        "invoice_discount",
        "currency",
        "country",
        "supplier_vat_no",
        "is_credit_note",
        "document_count",
        "multiple_invoices",
        "line_items",
        "field_confidences",
    ],
}


def available() -> bool:
    return bool(
        settings.GATEWAY_API_KEY
        and settings.GATEWAY_MODEL
        and settings.GATEWAY_BASE_URL
    )


def _as_images(
    data: bytes, filename: str, content_type: str
) -> list[tuple[bytes, str]]:
    if content_type in IMAGE_TYPES:
        return [(data, content_type)]
    if "pdf" not in content_type and Path(filename).suffix.lower() != ".pdf":
        raise ExtractionError(f"{content_type or 'That file'} is not a supported type.")
    with tempfile.TemporaryDirectory() as tmpdir:
        src = Path(tmpdir) / "in.pdf"
        src.write_bytes(data)
        stem = Path(tmpdir) / "page"
        try:
            proc = subprocess.run(
                [
                    "pdftoppm",
                    "-png",
                    "-r",
                    "200",
                    "-f",
                    "1",
                    "-l",
                    str(settings.MAX_PAGES),
                    str(src),
                    str(stem),
                ],
                capture_output=True,
                timeout=120,
                check=False,
            )
        except FileNotFoundError as e:
            raise ExtractionError("pdftoppm is not installed.", cause=e) from e
        except subprocess.TimeoutExpired as e:
            raise ExtractionError("Converting the PDF took too long.", cause=e) from e
        pages = sorted(stem.parent.glob("page*.png"))
        if not pages:
            raise ExtractionError(
                "That PDF could not be converted to images.",
                cause=RuntimeError(proc.stderr.decode("utf-8", "replace")[:200]),
            )
        return [(p.read_bytes(), "image/png") for p in pages]


def _post_once(body: dict) -> dict:
    url = settings.GATEWAY_BASE_URL.rstrip("/") + "/chat/completions"
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", f"Bearer {settings.GATEWAY_API_KEY}")
    req.add_header("User-Agent", "smartdocs-backend/1.0")
    try:
        with urllib.request.urlopen(req, timeout=settings.GATEWAY_TIMEOUT) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        if e.code in (401, 403):
            raise ExtractionError(
                "The invoice-reading key was rejected.", cause=e
            ) from e
        if e.code == 429:
            raise ExtractionError("Invoice reading is rate limited.", cause=e) from e
        raise ExtractionError(
            f"Invoice reading failed ({e.code}).", cause=RuntimeError(detail)
        ) from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise ExtractionError(
            "Could not reach the invoice-reading service.", cause=e
        ) from e


def _retryable(exc: ExtractionError) -> bool:
    cause = exc.cause
    if isinstance(cause, urllib.error.HTTPError):
        return cause.code == 429 or cause.code >= 500
    return isinstance(cause, (urllib.error.URLError, TimeoutError))


def _post(body: dict) -> dict:
    for attempt in range(2):
        try:
            return _post_once(body)
        except ExtractionError as exc:
            if attempt == 0 and _retryable(exc):
                import time

                time.sleep(2)
                continue
            raise
    raise ExtractionError("Invoice reading failed.")


def _call(images: list[tuple[bytes, str]], model: str) -> dict:
    content: list[dict] = [{"type": "text", "text": PROMPT}]
    for img, mime in images:
        content.append(
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:{mime};base64," + base64.b64encode(img).decode()
                },
            }
        )
    body = {
        "model": model,
        "max_completion_tokens": 1500,
        "messages": [{"role": "user", "content": content}],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "invoice", "strict": True, "schema": SCHEMA},
        },
    }
    try:
        payload = _post(body)
    except ExtractionError as exc:
        if "(400)" not in str(exc.message):
            raise
        log.info("Typed output refused; retrying in plain JSON mode.")
        payload = _post(
            {
                "model": model,
                "max_completion_tokens": 1500,
                "messages": [{"role": "user", "content": content}],
                "response_format": {"type": "json_object"},
            }
        )
    try:
        return json.loads(payload["choices"][0]["message"]["content"])
    except (KeyError, IndexError, ValueError, TypeError) as e:
        raise ExtractionError(
            "The invoice-reading service returned something unreadable.", cause=e
        ) from e


def _parse(d: object) -> date | None:
    if not d:
        return None
    try:
        return date.fromisoformat(str(d)[:10])
    except ValueError:
        return None


def _average_confidence(ex: InvoiceExtraction) -> float:
    values = {
        "vendor": ex.vendor,
        "invoice_no": ex.invoice_no,
        "invoice_date": ex.invoice_date,
        "due_date": ex.due_date,
        "total": ex.total,
        "subtotal": ex.subtotal,
        "vat_amount": ex.vat_amount,
        "supplier_vat_no": ex.supplier_vat_no,
    }
    scores = [
        v
        for k, v in ex.field_confidences.items()
        if isinstance(v, (int, float)) and values.get(k) not in (None, "", [])
    ]
    return sum(scores) / len(scores) if scores else 0.0


def _rank(ex: InvoiceExtraction) -> tuple[int, float]:
    required = (ex.vendor, ex.invoice_no, ex.invoice_date, ex.total)
    return (sum(1 for v in required if v not in (None, "")), _average_confidence(ex))


def _needs_second_opinion(ex: InvoiceExtraction) -> bool:
    return _rank(ex)[0] < 4 or _average_confidence(ex) < 0.75


def _with_second_opinion(primary: InvoiceExtraction, images: list[tuple[bytes, str]]) -> InvoiceExtraction:
    fallback = settings.GATEWAY_FALLBACK_MODEL
    if not fallback or fallback == settings.GATEWAY_MODEL:
        return primary
    try:
        alt = _build(_call(images, fallback), fallback)
    except ExtractionError as exc:
        primary.engine_note = f"{primary.engine_note} Second read failed: {exc.message}"
        return primary
    if _rank(alt) > _rank(primary):
        alt.engine_note = (
            f"Read by {fallback} after {settings.GATEWAY_MODEL} scored lower."
        )
        primary = alt
    if (
        primary.total is not None
        and alt.total is not None
        and abs(float(primary.total) - float(alt.total)) > 0.02
    ):
        primary.field_confidences = {
            **primary.field_confidences,
            "total": min(primary.field_confidences.get("total", 0.5), 0.5),
        }
        primary.engine_note = f"{primary.engine_note} Two reads disagree on the total."
    return primary


def _build(raw: dict, model: str) -> InvoiceExtraction:
    items = [
        LineItem(
            description=str(i.get("description", ""))[:200],
            qty=i.get("qty") or 1,
            unit_price=i.get("unit_price"),
            amount=i.get("amount"),
            discount=i.get("discount"),
            taxable_value=i.get("taxable_value"),
            tax_rate=i.get("tax_rate"),
            tax_amount=i.get("tax_amount"),
        )
        for i in (raw.get("line_items") or [])
        if isinstance(i, dict) and i.get("description")
    ]
    conf = {
        k: min(1.0, max(0.0, float(v)))
        for k, v in (raw.get("field_confidences") or {}).items()
        if isinstance(v, (int, float))
    }
    total, vat = raw.get("total"), raw.get("vat_amount")
    if (
        isinstance(vat, (int, float))
        and isinstance(total, (int, float))
        and vat >= total > 0
    ):
        vat = None
    note = f"Read by {model}."
    if "pdf" in model.lower():
        note += " From the PDF."
    return InvoiceExtraction(
        vendor=raw.get("vendor") or None,
        invoice_no=raw.get("invoice_no") or None,
        invoice_date=_parse(raw.get("invoice_date")),
        due_date=_parse(raw.get("due_date")),
        po_number=raw.get("po_number") or None,
        subtotal=raw.get("subtotal"),
        vat_amount=vat,
        total=total,
        freight_amount=raw.get("freight_amount"),
        other_charges=raw.get("other_charges"),
        invoice_discount=raw.get("invoice_discount"),
        currency=(raw.get("currency") or "GBP")[:3].upper(),
        country=(raw.get("country") or "")[:2].upper() or None,
        supplier_vat_no=(raw.get("supplier_vat_no") or "")[:30],
        line_items=items,
        is_credit_note=bool(raw.get("is_credit_note")),
        document_count=raw.get("document_count"),
        multiple_invoices=bool(raw.get("multiple_invoices")),
        field_confidences=conf or {"total": 0.8},
        engine="gateway",
        engine_note=note,
    )


def extract(
    data: bytes, filename: str, content_type: str, model: str | None = None
) -> InvoiceExtraction:
    if not available():
        raise ExtractionError("Invoice reading is not configured.")
    chosen = model or settings.GATEWAY_MODEL
    images = _as_images(data, filename, content_type)
    primary = _build(_call(images, chosen), chosen)
    if model is None and len(images) > 1:
        primary.engine_note += f" From {len(images)} PDF page(s), cap {settings.MAX_PAGES}."
    if model is None and _needs_second_opinion(primary):
        primary = _with_second_opinion(primary, images)
    primary.page_count = len(images)
    return primary
