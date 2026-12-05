"""Keep printed values and normalized accounting values separate."""

from __future__ import annotations

MONEY = ("subtotal", "vat_amount", "total")


def normalize_accounting(ex: dict) -> dict:
    values = [ex.get(k) for k in MONEY]
    credit = bool(ex.get("is_credit_note")) or any(
        v is not None and float(v) < 0 for v in values
    )
    ex["transaction_direction"] = "credit" if credit else "debit"
    for key in MONEY:
        value = ex.get(key)
        ex[f"normalized_{key}"] = abs(float(value)) if value is not None else None
    for item in ex.get("line_items") or []:
        amount = item.get("amount")
        item["normalized_amount"] = abs(float(amount)) if amount is not None else None
    return ex
