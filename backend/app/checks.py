"""Invoice validation checks — pure functions."""

from __future__ import annotations

import re
from datetime import date

TOL = 0.02
ALLOWED_VAT_RATES = (0.0, 5.0, 20.0)
VAT_NO_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{8,14}$")
SUFFIX_RE = re.compile(r"\b(ltd|limited|plc|llc|inc|co|corp|corporation)\b\.?", re.I)


def normalise_vendor(name: str) -> str:
    s = (name or "").lower()
    s = SUFFIX_RE.sub(" ", s)
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def normalise_invoice_no(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (value or "").lower())


def _check(id: str, level: str, message: str, **extra) -> dict:
    return {"id": id, "level": level, "message": message, **extra}


def check_required_fields(inv: dict) -> dict:
    missing = [
        f
        for f in ("vendor", "invoice_no", "invoice_date", "total")
        if inv.get(f) in (None, "")
    ]
    if missing:
        return _check("required-fields", "fail", f"Missing: {', '.join(missing)}")
    return _check("required-fields", "pass", "Required fields present.")


def check_arithmetic(inv: dict) -> dict:
    sub, vat, total = inv.get("subtotal"), inv.get("vat_amount"), inv.get("total")
    if sub is None or vat is None or total is None:
        return _check("arithmetic", "warn", "Cannot verify totals: figures missing.")
    if abs(round(sub + vat, 2) - total) > TOL:
        return _check(
            "arithmetic", "fail", f"Subtotal ({sub}) + VAT ({vat}) != total ({total})."
        )
    items = [i for i in (inv.get("line_items") or []) if isinstance(i, dict)]
    for i in items:
        qty, unit, amount = i.get("qty"), i.get("unit_price"), i.get("amount")
        if qty is not None and unit is not None and amount is not None:
            if abs(float(qty) * float(unit) - float(amount)) > TOL:
                return _check(
                    "arithmetic",
                    "fail",
                    f"Line '{i.get('description', '?')}': {qty} x {unit} != {amount}.",
                )
    amounts = [float(i["amount"]) for i in items if i.get("amount") is not None]
    if len(amounts) == len(items) and items and abs(sum(amounts) - sub) > TOL:
        return _check(
            "arithmetic",
            "fail",
            f"Line items sum to {round(sum(amounts), 2)}, but subtotal is {sub}.",
        )
    return _check("arithmetic", "pass", "Line items, subtotal and VAT agree.")


TAX_RULES = {
    "GBP": {"name": "UK VAT", "rates": (0.0, 5.0, 20.0), "vat_id": True},
    "EUR": {"name": "EU VAT", "rates": (0.0, 5.0, 10.0, 17.0, 19.0, 20.0, 21.0, 22.0, 23.0, 24.0, 25.0, 27.0), "vat_id": False},
    "ZAR": {"name": "South African VAT", "rates": (0.0, 15.0), "vat_id": False},
    "NAD": {"name": "Namibian VAT", "rates": (0.0, 15.0), "vat_id": False},
    "ZMW": {"name": "Zambian VAT", "rates": (0.0, 16.0), "vat_id": False},
    "AUD": {"name": "Australian GST", "rates": (0.0, 10.0), "vat_id": False},
    "CAD": {"name": "Canadian GST/HST", "rates": (0.0, 5.0, 13.0, 15.0), "vat_id": False},
    "INR": {"name": "Indian GST", "rates": (0.0, 5.0, 12.0, 18.0, 28.0), "vat_id": False},
}
TAX_NAMES = {"USD": "US sales tax", "GBP": "UK VAT"}


def check_vat(inv: dict) -> dict:
    currency = str(inv.get("currency") or "GBP").upper()
    rule = TAX_RULES.get(currency)
    vat_no = (inv.get("supplier_vat_no") or "").strip().upper().replace(" ", "")

    if rule is None:
        name = TAX_NAMES.get(currency, f"{currency} tax")
        if currency == "USD":
            return _check(
                "vat-rate",
                "warn",
                "US sales tax varies by state, so the rate was not checked. Confirm it before approving.",
            )
        return _check(
            "vat-rate",
            "warn",
            f"No tax rules are configured for {name}. Confirm the rate before approving.",
        )

    if rule.get("vat_id") and vat_no and not VAT_NO_RE.match(vat_no):
        return _check(
            "vat-rate", "fail", f"Supplier VAT number looks invalid: {vat_no}."
        )

    sub, vat = inv.get("subtotal"), inv.get("vat_amount")
    if sub is None or vat is None:
        return _check("vat-rate", "warn", f"Cannot verify {rule['name']}: figures missing.")
    if not sub:
        level = "pass" if vat == 0 else "fail"
        return _check("vat-rate", level, "Zero-subtotal tax check.")
    rate = round(vat / sub * 100, 1)
    if any(abs(rate - a) <= 0.5 for a in rule["rates"]):
        return _check("vat-rate", "pass", f"{rule['name']} rate {rate}% is allowed.")
    allowed = ", ".join(f"{x:g}" for x in rule["rates"])
    return _check(
        "vat-rate", "fail", f"{rule['name']} rate {rate}% is not one of {allowed}%."
    )


def _parse(d: str | None) -> date | None:
    if not d:
        return None
    try:
        return date.fromisoformat(str(d)[:10])
    except ValueError:
        return None


def check_dates(inv: dict) -> dict:
    inv_d = _parse(inv.get("invoice_date"))
    due_d = _parse(inv.get("due_date"))
    if inv_d is None:
        return _check("dates", "fail", "Invoice date missing or unreadable.")
    today = date.today()
    if inv_d > today:
        return _check("dates", "fail", "Invoice date is in the future.")
    if due_d and due_d < inv_d:
        return _check("dates", "fail", "Due date is before invoice date.")
    if (today - inv_d).days > 365:
        return _check("dates", "warn", "Invoice is over 12 months old.")
    return _check("dates", "pass", "Dates look consistent.")


def check_duplicates(inv: dict, siblings: list[dict]) -> dict:
    mine_hash = inv.get("file_hash")
    mine_vendor = normalise_vendor(inv.get("vendor") or "")
    mine_no = normalise_invoice_no(inv.get("invoice_no"))
    for s in siblings:
        if mine_hash and s.get("file_hash") and s["file_hash"] == mine_hash:
            return _check(
                "duplicates",
                "fail",
                "Same file uploaded before.",
                matched_id=s.get("id"),
            )
        if (
            mine_vendor
            and mine_no
            and normalise_vendor(s.get("vendor") or "") == mine_vendor
            and normalise_invoice_no(s.get("invoice_no")) == mine_no
        ):
            return _check(
                "duplicates",
                "fail",
                f"Invoice {inv.get('invoice_no')} from this vendor already exists.",
                matched_id=s.get("id"),
            )
    for s in siblings:
        if (
            mine_vendor
            and normalise_vendor(s.get("vendor") or "") == mine_vendor
            and s.get("total") is not None
            and inv.get("total") is not None
            and abs(s["total"] - inv["total"]) <= TOL
            and normalise_invoice_no(s.get("invoice_no")) != mine_no
        ):
            ds, dm = _parse(s.get("invoice_date")), _parse(inv.get("invoice_date"))
            if ds and dm and abs((dm - ds).days) <= 30:
                return _check(
                    "duplicates",
                    "warn",
                    "Possible duplicate: same vendor and total within 30 days.",
                    matched_id=s.get("id"),
                )
    return _check("duplicates", "pass", "No duplicate found.")


def check_low_confidence(inv: dict) -> dict:
    confs = inv.get("field_confidences") or {}
    low = []
    for key, value in confs.items():
        if not isinstance(value, (int, float)):
            continue
        field_value = inv.get(key)
        # A missing optional field (for example no due date) is not a bad read.
        # Required fields are covered by their own check.
        if field_value in (None, "", []):
            continue
        if value < 0.75:
            low.append(key)
    if inv.get("engine") == "local":
        return _check("low-confidence", "warn", "Read locally — verify the figures.")
    if low:
        return _check(
            "low-confidence", "warn", f"Low confidence: {', '.join(sorted(low))}."
        )
    return _check("low-confidence", "pass", "Extraction confidence is adequate.")


def check_amount_threshold(inv: dict) -> dict:
    total = inv.get("total")
    if total is None:
        return _check("amount-threshold", "warn", "No total, so value cannot be checked.")
    if abs(float(total)) >= 10000:
        return _check(
            "amount-threshold", "warn", "Over £10,000 — a second pair of eyes is required."
        )
    return _check("amount-threshold", "pass", "Under the £10,000 review threshold.")


def check_credit_note(inv: dict) -> dict:
    if not inv.get("is_credit_note"):
        return _check("credit-note", "pass", "Not a credit note.")
    total = inv.get("total")
    if total is not None and total >= 0:
        return _check(
            "credit-note", "fail", "Credit note should have a negative total."
        )
    return _check(
        "credit-note", "warn", "Credit note — handle as a refund, not a bill."
    )


def overall_status(checks: list[dict]) -> str:
    if any(c["level"] == "fail" for c in checks):
        return "blocked"
    if any(c["level"] == "warn" for c in checks):
        return "needs_review"
    return "ready"
