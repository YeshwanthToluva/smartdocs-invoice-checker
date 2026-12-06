from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field, model_validator


class LineItem(BaseModel):
    description: str = ""
    qty: float = 1
    unit_price: float | None = None
    amount: float | None = None
    discount: float | None = None
    taxable_value: float | None = None
    tax_rate: float | None = None
    tax_amount: float | None = None
    normalized_amount: float | None = None

    @model_validator(mode="after")
    def _normalize(self):
        if self.amount is not None:
            self.normalized_amount = abs(float(self.amount))
        return self


class InvoiceExtraction(BaseModel):
    vendor: str | None = None
    invoice_no: str | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    po_number: str | None = None
    subtotal: float | None = None
    vat_amount: float | None = None
    total: float | None = None
    freight_amount: float | None = None
    other_charges: float | None = None
    invoice_discount: float | None = None
    normalized_subtotal: float | None = None
    normalized_vat_amount: float | None = None
    normalized_total: float | None = None
    transaction_direction: str = "debit"
    currency: str = "GBP"
    country: str | None = None
    supplier_vat_no: str = ""
    line_items: list[LineItem] = Field(default_factory=list)
    is_credit_note: bool = False
    field_confidences: dict[str, float] = Field(default_factory=dict)
    engine: str = "none"
    engine_note: str = ""
    page_count: int | None = None
    document_count: int | None = None
    multiple_invoices: bool = False
    raw_text: str = ""

    @model_validator(mode="after")
    def _indian_gst_from_lines(self):
        if str(self.country or "").upper() != "IN" and str(self.currency or "").upper() != "INR":
            return self
        for item in self.line_items:
            if item.tax_amount is not None or item.amount is None or item.taxable_value is None:
                continue
            taxable, gross = abs(float(item.taxable_value)), abs(float(item.amount))
            tax = round(gross - taxable, 2)
            if tax < -0.02:
                continue
            item.tax_amount = tax
            if item.tax_rate is None and taxable > 0.005:
                item.tax_rate = round(tax / taxable * 100, 2)
        if self.subtotal is None and self.line_items and all(i.taxable_value is not None for i in self.line_items):
            self.subtotal = round(sum(abs(float(i.taxable_value)) for i in self.line_items), 2)
        if self.vat_amount is None and self.line_items and all(i.tax_amount is not None for i in self.line_items):
            self.vat_amount = round(sum(abs(float(i.tax_amount)) for i in self.line_items), 2)
        return self

    @model_validator(mode="after")
    def _accounting(self):
        from app.accounting import normalize_accounting

        payload = {
            "subtotal": self.subtotal,
            "vat_amount": self.vat_amount,
            "total": self.total,
            "is_credit_note": self.is_credit_note,
        }
        normalize_accounting(payload)
        self.normalized_subtotal = payload["normalized_subtotal"]
        self.normalized_vat_amount = payload["normalized_vat_amount"]
        self.normalized_total = payload["normalized_total"]
        self.transaction_direction = payload["transaction_direction"]
        return self

    @property
    def needs_review(self) -> bool:
        scores = [v for v in self.field_confidences.values() if v is not None]
        avg = sum(scores) / len(scores) if scores else 0.0
        return avg < 0.75 or self.total is None or self.engine == "local"


class ExtractionError(Exception):
    def __init__(self, message: str, *, cause: Exception | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.cause = cause
