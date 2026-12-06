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


def _item_sum(items: list[dict], key: str) -> float | None:
    values = [float(i[key]) for i in items if i.get(key) is not None]
    return round(sum(values), 2) if values else None


def _line_tax_split(items: list[dict]) -> tuple[float | None, float | None]:
    pairs = []
    for i in items:
        taxable, gross = i.get("taxable_value"), i.get("amount")
        if taxable is None or gross is None:
            return None, None
        taxable, gross = float(taxable), float(gross)
        tax = round(gross - taxable, 2)
        if tax < -TOL:
            return None, None
        pairs.append((taxable, max(tax, 0.0)))
    if not pairs:
        return None, None
    return round(sum(t for t, _ in pairs), 2), round(sum(x for _, x in pairs), 2)


def check_arithmetic(inv: dict) -> dict:
    sub, vat, total = inv.get("subtotal"), inv.get("vat_amount"), inv.get("total")
    items = [i for i in (inv.get("line_items") or []) if isinstance(i, dict)]
    freight = float(inv.get("freight_amount") or 0)
    other = float(inv.get("other_charges") or 0)
    discount = abs(float(inv.get("invoice_discount") or 0))
    charges = round(freight + other, 2)
    adjusted_total = round(float(sub or 0) + float(vat or 0) + charges - discount, 2)
    if sub is None:
        sub = _item_sum(items, "taxable_value")
    if vat is None:
        vat = _item_sum(items, "tax_amount")
    if sub is None or vat is None or total is None:
        amounts = [float(i["amount"]) for i in items if i.get("amount") is not None]
        if (
            total is not None
            and items
            and len(amounts) == len(items)
            and abs(sum(amounts) - float(total)) <= TOL
        ):
            return _check(
                "arithmetic",
                "pass",
                "Line items sum to the total. The invoice does not state a separate tax split.",
            )
        return _check("arithmetic", "warn", "Cannot verify totals: figures missing.")
    if abs(adjusted_total - float(total)) > TOL:
        amounts = [float(i["amount"]) for i in items if i.get("amount") is not None]
        if (
            items
            and len(amounts) == len(items)
            and abs(sum(amounts) - float(total)) <= TOL
        ):
            return _check(
                "arithmetic",
                "pass",
                "Line items sum to the total. One or more fee lines do not state a tax split.",
            )
        gap = round(float(total) - (float(sub) + float(vat)), 2)
        line_total = round(sum(amounts), 2) if len(amounts) == len(items) and items else None
        if line_total is not None and abs(line_total - float(sub)) <= TOL and abs(gap) > TOL:
            kind = "additional charge" if gap > 0 else "additional discount"
            return _check(
                "arithmetic",
                "pass",
                f"Subtotal and VAT leave an {kind} of {abs(gap):.2f}. The totals reconcile.",
            )
        detail = f"Subtotal ({sub}) + VAT ({vat})"
        if charges:
            detail += f" + charges ({charges})"
        if discount:
            detail += f" - discount ({discount})"
        return _check(
            "arithmetic", "fail", f"{detail} != total ({total})."
        )
    amounts = [float(i["amount"]) for i in items if i.get("amount") is not None]
    taxables = [float(i["taxable_value"]) for i in items if i.get("taxable_value") is not None]
    header_ok = abs(adjusted_total - float(total)) <= TOL
    taxable_total_ok = (
        bool(items)
        and len(taxables) == len(items)
        and abs(round(sum(taxables), 2) - sub) <= TOL
    )
    gross_total_ok = (
        bool(items)
        and len(amounts) == len(items)
        and abs(round(sum(amounts), 2) - float(total)) <= TOL
    )
    gross_lines_ok = header_ok and taxable_total_ok and gross_total_ok
    missing_line_tax = False
    for i in items:
        qty, unit, amount = i.get("qty"), i.get("unit_price"), i.get("amount")
        if qty is not None and unit is not None and amount is not None:
            discount = float(i["discount"]) if i.get("discount") is not None else 0.0
            expected = float(qty) * float(unit) + discount
            line_tax = float(i["tax_amount"]) if i.get("tax_amount") is not None else 0.0
            line_ok = (
                abs(expected - float(amount)) <= TOL
                or abs(expected + line_tax - float(amount)) <= TOL
            )
            if not line_ok and inv.get("is_credit_note"):
                line_ok = (
                    abs(abs(expected) - abs(float(amount))) <= TOL
                    or abs(abs(expected) + abs(line_tax) - abs(float(amount))) <= TOL
                )
            if not line_ok:
                taxable = i.get("taxable_value")
                if (
                    i.get("tax_amount") is None
                    and taxable is not None
                    and abs(float(taxable) - expected) <= TOL
                    and gross_lines_ok
                ):
                    missing_line_tax = True
                    continue
                return _check(
                    "arithmetic",
                    "fail",
                    f"Line '{i.get('description', '?')}': {qty} x {unit} != {amount}.",
                )
    if len(amounts) == len(items) and items:
        line_total = round(sum(amounts), 2)
        net_ok = abs(line_total - sub) <= TOL
        gross_ok = vat is not None and abs(line_total - (sub + vat)) <= TOL
        if not net_ok and not gross_ok:
            return _check(
                "arithmetic",
                "fail",
                f"Line items sum to {line_total}, but subtotal is {sub}.",
            )
    if missing_line_tax:
        return _check(
            "arithmetic",
            "pass",
            "Line items, subtotal and VAT agree. Some gross lines do not state line-level tax.",
        )
    if charges or discount:
        return _check(
            "arithmetic",
            "pass",
            "Line items, subtotal, VAT and additional charges agree.",
        )
    return _check("arithmetic", "pass", "Line items, subtotal and VAT agree.")


CURRENCY_COUNTRY = {
    "GBP": "GB",
    "USD": "US",
    "EUR": "EU",
    "ZAR": "ZA",
    "NAD": "NA",
    "ZMW": "ZM",
    "AUD": "AU",
    "CAD": "CA",
    "INR": "IN",
    "JPY": "JP",
    "CHF": "CH",
}

EU_COUNTRIES = {
    "AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GR",
    "HR", "HU", "IE", "IT", "LT", "LU", "LV", "MT", "NL", "PL", "PT", "RO",
    "SE", "SI", "SK",
}

COUNTRY_TAX = {
    "GB": {"name": "UK VAT", "rates": (0.0, 5.0, 20.0), "id": r"^GB[A-Z0-9]{8,14}$", "id_label": "VAT number"},
    "US": {"name": "US sales tax", "rates": None, "id": r"^\d{2}-?\d{7}$", "id_label": "EIN or tax id"},
    "ZA": {"name": "South African VAT", "rates": (0.0, 15.0), "id": r"^\d{10}$", "id_label": "VAT number"},
    "NA": {"name": "Namibian VAT", "rates": (0.0, 15.0), "id": None, "id_label": "VAT number"},
    "ZM": {"name": "Zambian VAT", "rates": (0.0, 16.0), "id": None, "id_label": "VAT number"},
    "AU": {"name": "Australian GST", "rates": (0.0, 10.0), "id": r"^\d{11}$", "id_label": "ABN"},
    "CA": {"name": "Canadian GST/HST", "rates": (0.0, 5.0, 13.0, 15.0), "id": r"^\d{9}(?:[A-Z]{2}\d{4})?$", "id_label": "business number"},
    "IN": {"name": "Indian GST", "rates": (0.0, 5.0, 12.0, 18.0, 28.0), "id": r"^\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]{3}$", "id_label": "GSTIN"},
    "EU": {"name": "EU VAT", "rates": (0.0, 5.0, 10.0, 17.0, 19.0, 20.0, 21.0, 22.0, 23.0, 24.0, 25.0, 27.0), "id": r"^[A-Z]{2}[A-Z0-9]{8,14}$", "id_label": "VAT number"},
}

AMOUNT_THRESHOLDS = {
    "GBP": 10000,
    "USD": 12000,
    "EUR": 11000,
    "ZAR": 200000,
    "NAD": 200000,
    "ZMW": 200000,
    "AUD": 18000,
    "CAD": 16000,
    "INR": 1000000,
}
TAX_NAMES = {"US": "US sales tax", "GB": "UK VAT", "EU": "EU VAT"}


def resolve_country(inv: dict) -> str | None:
    code = str(inv.get("country") or "").upper()
    currency = str(inv.get("currency") or "GBP").upper()
    if code in EU_COUNTRIES:
        return "EU"
    if code in COUNTRY_TAX:
        return code
    return CURRENCY_COUNTRY.get(currency)


def check_vat(inv: dict) -> dict:
    country = resolve_country(inv)
    rule = COUNTRY_TAX.get(country or "")
    currency = str(inv.get("currency") or "GBP").upper()
    vat_no = (inv.get("supplier_vat_no") or "").strip().upper().replace(" ", "")

    if rule is None:
        name = TAX_NAMES.get(country or "", f"{country or currency} tax")
        return _check(
            "vat-rate",
            "warn",
            f"No tax rules are configured for {name}. Confirm the rate before approving.",
        )

    pattern = rule.get("id")
    if pattern and vat_no and not re.match(pattern, vat_no):
        level = "fail" if country == "GB" else "warn"
        return _check(
            "vat-rate",
            level,
            f"Supplier {rule['id_label']} does not look like a {country} format: {vat_no}.",
        )

    items = [i for i in (inv.get("line_items") or []) if isinstance(i, dict)]
    sub, vat = inv.get("subtotal"), inv.get("vat_amount")
    if sub is None:
        sub = _item_sum(items, "taxable_value")
    if vat is None:
        vat = _item_sum(items, "tax_amount")
    if vat is None:
        line_sub, line_vat = _line_tax_split(items)
        if line_vat is not None:
            sub = sub if sub is not None else line_sub
            vat = line_vat
    if sub is None or vat is None:
        return _check("vat-rate", "warn", f"Cannot verify {rule['name']}: figures missing.")
    if not sub:
        level = "pass" if vat == 0 else "fail"
        return _check("vat-rate", level, "Zero-subtotal tax check.")
    rate = round(vat / sub * 100, 1)

    if country == "US":
        if 0 <= rate <= 12:
            return _check(
                "vat-rate",
                "pass",
                f"US sales tax {rate}% is within the 0-12% sanity range. State rules vary.",
            )
        return _check(
            "vat-rate",
            "warn",
            f"US sales tax {rate}% is outside the 0-12% sanity range. Confirm the state rate.",
        )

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


def check_duplicate_pairs(invoice_id: int, pairs: list[dict]) -> dict:
    """Pair-based duplicate result. Both sides of a pair get flagged."""
    open_pairs = [p for p in pairs if p.get("status") == "open"]
    hard = [p for p in open_pairs if p.get("kind") == "hard"]
    fuzzy = [p for p in open_pairs if p.get("kind") != "hard"]
    if hard:
        others = ", ".join(
            f"#{p['invoice_b_id'] if p['invoice_a_id'] == invoice_id else p['invoice_a_id']}"
            for p in hard
        )
        return _check(
            "duplicates",
            "fail",
            f"Hard duplicate with {others}. Both invoices need a resolution decision.",
            pair_id=hard[0]["id"],
            matched_id=hard[0]["invoice_b_id"] if hard[0]["invoice_a_id"] == invoice_id else hard[0]["invoice_a_id"],
            duplicate_kind="hard",
        )
    if fuzzy:
        others = ", ".join(
            f"#{p['invoice_b_id'] if p['invoice_a_id'] == invoice_id else p['invoice_a_id']}"
            for p in fuzzy
        )
        return _check(
            "duplicates",
            "warn",
            f"Possible duplicate with {others}. Both invoices need a resolution decision.",
            pair_id=fuzzy[0]["id"],
            matched_id=fuzzy[0]["invoice_b_id"] if fuzzy[0]["invoice_a_id"] == invoice_id else fuzzy[0]["invoice_a_id"],
            duplicate_kind="fuzzy",
        )
    for pair in pairs:
        if pair.get("status") in ("resolved_keep_a", "resolved_keep_b"):
            canonical = pair.get("canonical_id")
            if canonical is None:
                canonical = pair["invoice_a_id"] if pair["status"] == "resolved_keep_a" else pair["invoice_b_id"]
            if canonical == invoice_id:
                continue
            other = pair["invoice_b_id"] if pair["invoice_a_id"] == invoice_id else pair["invoice_a_id"]
            return _check(
                "duplicates",
                "fail",
                f"Marked duplicate of #{other} by an explicit resolution.",
                pair_id=pair["id"],
                matched_id=other,
                duplicate_kind=pair.get("kind", "hard"),
            )
        if pair.get("status") == "rejected_both":
            return _check(
                "duplicates",
                "fail",
                "This duplicate pair was rejected.",
                pair_id=pair["id"],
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
    currency = str(inv.get("currency") or "GBP").upper()
    limit = AMOUNT_THRESHOLDS.get(currency, 10000)
    if total is None:
        return _check("amount-threshold", "warn", "No total, so value cannot be checked.")
    if abs(float(total)) >= limit:
        return _check(
            "amount-threshold",
            "warn",
            f"Over {limit:,} {currency}. A second pair of eyes is required.",
        )
    return _check(
        "amount-threshold", "pass", f"Under the {limit:,} {currency} review threshold."
    )


def check_single_document(inv: dict) -> dict:
    count = inv.get("document_count")
    if inv.get("multiple_invoices") or (isinstance(count, (int, float)) and count > 1):
        label = f"{int(count)} invoices" if isinstance(count, (int, float)) else "more than one invoice"
        return _check(
            "single-document",
            "fail",
            f"This file contains {label}. Split it before approving.",
        )
    return _check("single-document", "pass", "One document in this file.")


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
