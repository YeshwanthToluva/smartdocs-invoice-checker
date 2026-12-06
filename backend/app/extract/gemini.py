"""Invoice extraction with Gemini (reads PDFs directly)."""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
from datetime import date

from app.config import settings
from app.extract.invoice_schema import ExtractionError, InvoiceExtraction, LineItem

ENDPOINT = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)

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
    "properties": {
        "vendor": {"type": "string", "nullable": True},
        "invoice_no": {"type": "string", "nullable": True},
        "invoice_date": {"type": "string", "nullable": True},
        "due_date": {"type": "string", "nullable": True},
        "po_number": {"type": "string", "nullable": True},
        "subtotal": {"type": "number", "nullable": True},
        "vat_amount": {"type": "number", "nullable": True},
        "total": {"type": "number", "nullable": True},
        "freight_amount": {"type": "number", "nullable": True},
        "other_charges": {"type": "number", "nullable": True},
        "invoice_discount": {"type": "number", "nullable": True},
        "currency": {"type": "string", "nullable": True},
        "country": {"type": "string", "nullable": True},
        "supplier_vat_no": {"type": "string", "nullable": True},
        "is_credit_note": {"type": "boolean", "nullable": True},
        "document_count": {"type": "integer", "nullable": True},
        "multiple_invoices": {"type": "boolean", "nullable": True},
        "line_items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "description": {"type": "string"},
                    "qty": {"type": "number", "nullable": True},
                    "unit_price": {"type": "number", "nullable": True},
                    "amount": {"type": "number", "nullable": True},
                    "discount": {"type": "number", "nullable": True},
                    "taxable_value": {"type": "number", "nullable": True},
                    "tax_rate": {"type": "number", "nullable": True},
                    "tax_amount": {"type": "number", "nullable": True},
                },
                "required": ["description"],
            },
        },
        "field_confidences": {"type": "object"},
    },
    "required": ["total", "field_confidences"],
}


def available() -> bool:
    return bool(settings.GEMINI_API_KEY)


def _call(data: bytes, content_type: str) -> dict:
    url = ENDPOINT.format(model=settings.GEMINI_MODEL)
    body = json.dumps(
        {
            "contents": [
                {
                    "parts": [
                        {"text": PROMPT},
                        {
                            "inline_data": {
                                "mime_type": content_type,
                                "data": base64.b64encode(data).decode(),
                            }
                        },
                    ]
                }
            ],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": SCHEMA,
                "temperature": 0,
            },
        }
    ).encode()
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("x-goog-api-key", settings.GEMINI_API_KEY)
    try:
        with urllib.request.urlopen(req, timeout=settings.GEMINI_TIMEOUT) as r:
            payload = json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:200]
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
    try:
        return json.loads(payload["candidates"][0]["content"]["parts"][0]["text"])
    except (KeyError, IndexError, ValueError, TypeError) as e:
        raise ExtractionError(
            "The invoice-reading service returned something unreadable.", cause=e
        ) from e


def extract(data: bytes, filename: str, content_type: str) -> InvoiceExtraction:
    if not available():
        raise ExtractionError("Invoice reading is not configured.")
    raw = _call(data, content_type)

    def _parse(d: object) -> date | None:
        if not d:
            return None
        try:
            return date.fromisoformat(str(d)[:10])
        except ValueError:
            return None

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
    return InvoiceExtraction(
        vendor=raw.get("vendor") or None,
        invoice_no=raw.get("invoice_no") or None,
        invoice_date=_parse(raw.get("invoice_date")),
        due_date=_parse(raw.get("due_date")),
        po_number=raw.get("po_number") or None,
        subtotal=raw.get("subtotal"),
        vat_amount=raw.get("vat_amount"),
        total=raw.get("total"),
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
        engine="gemini",
        engine_note=f"Read by {settings.GEMINI_MODEL}.",
    )
