"""Deterministic comparison of two stored invoices."""

from __future__ import annotations

import re

from app.checks import normalise_invoice_no, normalise_vendor

TOL = 0.02


def _number(value):
    return None if value is None else float(value)


def _same_number(left, right):
    if left is None and right is None:
        return True
    if left is None or right is None:
        return False
    return abs(float(left) - float(right)) <= TOL


def _norm_text(value):
    text = re.sub(r"[^a-z0-9 ]", " ", str(value or "").lower())
    return re.sub(r"\s+", " ", text).strip()


def _line_key(item: dict) -> str:
    return _norm_text(item.get("description"))


def _field_differences(left: dict, right: dict) -> list[dict]:
    fields = [
        ("vendor", "Vendor", "vendor"),
        ("invoice_no", "Invoice number", "invoice_no"),
        ("invoice_date", "Invoice date", "date"),
        ("due_date", "Due date", "date"),
        ("currency", "Currency", "text"),
        ("country", "Country", "text"),
        ("subtotal", "Subtotal", "money"),
        ("vat_amount", "Tax", "money"),
        ("total", "Total", "money"),
        ("is_credit_note", "Credit note", "bool"),
    ]
    out = []
    for key, label, kind in fields:
        lv, rv = left.get(key), right.get(key)
        if kind == "vendor":
            same = normalise_vendor(lv or "") == normalise_vendor(rv or "")
        elif key == "invoice_no":
            same = normalise_invoice_no(lv) == normalise_invoice_no(rv)
        elif kind == "money":
            same = _same_number(_number(lv), _number(rv))
        elif kind == "bool":
            same = bool(lv) == bool(rv)
        else:
            same = str(lv or "").strip().lower() == str(rv or "").strip().lower()
        entry = {"field": key, "label": label, "left": lv, "right": rv, "same": same}
        if kind == "money":
            entry["delta"] = (
                None if lv is None or rv is None else round(float(rv) - float(lv), 2)
            )
        out.append(entry)
    return out


def _line_comparison(left_items: list[dict], right_items: list[dict]) -> list[dict]:
    right_left = list(right_items)
    rows = []
    for item in left_items:
        match = next(
            (r for r in right_left if _line_key(r) == _line_key(item)), None
        )
        if match:
            right_left.remove(match)
            qty_l, qty_r = _number(item.get("qty")), _number(match.get("qty"))
            unit_l, unit_r = _number(item.get("unit_price")), _number(match.get("unit_price"))
            amount_l, amount_r = _number(item.get("amount")), _number(match.get("amount"))
            flags = []
            if not _same_number(qty_l, qty_r):
                flags.append("quantity")
            if not _same_number(unit_l, unit_r):
                flags.append("price")
            if not _same_number(amount_l, amount_r):
                flags.append("amount")
            rows.append(
                {
                    "description": item.get("description") or match.get("description"),
                    "left": item,
                    "right": match,
                    "change": "changed" if flags else "same",
                    "changed": flags,
                    "qty_delta": None if qty_l is None or qty_r is None else qty_r - qty_l,
                    "unit_delta": None if unit_l is None or unit_r is None else round(unit_r - unit_l, 2),
                    "amount_delta": None if amount_l is None or amount_r is None else round(amount_r - amount_l, 2),
                }
            )
        else:
            rows.append(
                {"description": item.get("description"), "left": item, "right": None, "change": "removed", "changed": []}
            )
    for item in right_left:
        rows.append(
            {"description": item.get("description"), "left": None, "right": item, "change": "added", "changed": []}
        )
    return rows


def _duplicates(items: list[dict]) -> list[dict]:
    counts: dict[str, int] = {}
    for item in items:
        key = _line_key(item)
        if key:
            counts[key] = counts.get(key, 0) + 1
    return [
        {"description": key, "count": count}
        for key, count in counts.items()
        if count > 1
    ]


def _credit_match(left: dict, right: dict) -> dict:
    left_credit = bool(left.get("is_credit_note"))
    right_credit = bool(right.get("is_credit_note"))
    if left_credit and right_credit:
        return {"applicable": True, "matched": False, "reason": "Both documents are credit notes."}
    if not left_credit and not right_credit:
        return {"applicable": False, "matched": False, "reason": "Neither document is a credit note."}
    credit, invoice = (left, right) if left_credit else (right, left)
    same_vendor = normalise_vendor(credit.get("vendor") or "") == normalise_vendor(
        invoice.get("vendor") or ""
    )
    credit_total = abs(_number(credit.get("total")) or 0.0)
    invoice_total = abs(_number(invoice.get("total")) or 0.0)
    if not same_vendor or not credit_total or not invoice_total:
        return {
            "applicable": True,
            "matched": False,
            "reason": "The credit note and invoice are not from the same vendor or have no total.",
            "credit_total": credit_total,
            "invoice_total": invoice_total,
        }
    if abs(credit_total - invoice_total) <= TOL:
        return {
            "applicable": True,
            "matched": True,
            "reason": "The credit note offsets the invoice in full.",
            "credit_total": credit_total,
            "invoice_total": invoice_total,
        }
    if credit_total < invoice_total:
        return {
            "applicable": True,
            "matched": True,
            "reason": "The credit note is a partial credit against the invoice.",
            "credit_total": credit_total,
            "invoice_total": invoice_total,
        }
    return {
        "applicable": True,
        "matched": False,
        "reason": "The credit note is larger than the invoice.",
        "credit_total": credit_total,
        "invoice_total": invoice_total,
    }


def compare_invoices(left: dict, right: dict) -> dict:
    left_ex = left.get("extraction") or {}
    right_ex = right.get("extraction") or {}
    left_items = left_ex.get("line_items") or []
    right_items = right_ex.get("line_items") or []
    same_vendor = normalise_vendor(left_ex.get("vendor") or "") == normalise_vendor(
        right_ex.get("vendor") or ""
    ) and bool(normalise_vendor(left_ex.get("vendor") or ""))
    same_number = normalise_invoice_no(left_ex.get("invoice_no")) == normalise_invoice_no(
        right_ex.get("invoice_no")
    ) and bool(normalise_invoice_no(left_ex.get("invoice_no")))
    total_delta = (
        None
        if left_ex.get("total") is None or right_ex.get("total") is None
        else round(float(right_ex["total"]) - float(left_ex["total"]), 2)
    )
    return {
        "left": {"id": left["id"], "filename": left["filename"]},
        "right": {"id": right["id"], "filename": right["filename"]},
        "summary": {
            "same_vendor": same_vendor,
            "same_invoice_number": same_number,
            "likely_duplicate": same_vendor and same_number,
            "total_delta": total_delta,
        },
        "fields": _field_differences(left_ex, right_ex),
        "line_items": _line_comparison(left_items, right_items),
        "duplicate_line_items": {
            "left": _duplicates(left_items),
            "right": _duplicates(right_items),
        },
        "credit_note": _credit_match(left_ex, right_ex),
    }
