"""Checks: pure functions over an invoice dict + sibling invoices."""

from app.checks import (
    check_arithmetic,
    check_amount_threshold,
    check_credit_note,
    check_dates,
    check_duplicates,
    check_low_confidence,
    check_required_fields,
    check_single_document,
    check_vat,
    normalise_vendor,
    overall_status,
)


def inv(**kw):
    base = {
        "vendor": "Acme Ltd",
        "invoice_no": "INV-001",
        "invoice_date": "2026-01-15",
        "due_date": "2026-02-15",
        "subtotal": 100.0,
        "vat_amount": 20.0,
        "total": 120.0,
        "currency": "GBP",
        "supplier_vat_no": "GB123456789",
        "line_items": [],
        "is_credit_note": False,
        "field_confidences": {"vendor": 0.9, "total": 0.9},
        "engine": "gateway",
    }
    base.update(kw)
    return base


def test_normalise_vendor():
    assert normalise_vendor("Acme Ltd.") == "acme"
    assert normalise_vendor("ACME Limited") == "acme"
    assert normalise_vendor("Foo PLC!") == "foo"


def test_arithmetic_pass():
    assert check_arithmetic(inv())["level"] == "pass"


def test_arithmetic_fail():
    r = check_arithmetic(inv(total=130.0))
    assert r["level"] == "fail" and r["id"] == "arithmetic"


def test_arithmetic_tolerance():
    assert check_arithmetic(inv(total=120.02))["level"] == "pass"


def test_required_fields_missing():
    r = check_required_fields(inv(vendor="", total=None))
    assert r["level"] == "fail"


def test_required_fields_pass():
    assert check_required_fields(inv())["level"] == "pass"


def test_vat_rate_invalid():
    r = check_vat(inv(vat_amount=15.0))
    assert r["level"] == "fail"


def test_vat_valid_rates():
    for sub, vat in [(100.0, 0.0), (100.0, 5.0), (100.0, 20.0)]:
        total = round(sub + vat, 2)
        assert (
            check_vat(inv(subtotal=sub, vat_amount=vat, total=total))["level"] == "pass"
        )


def test_vat_no_format():
    r = check_vat(inv(supplier_vat_no="bogus"))
    assert r["level"] == "fail"


def test_future_date():
    assert check_dates(inv(invoice_date="2999-01-01"))["level"] == "fail"


def test_due_before_invoice():
    r = check_dates(inv(invoice_date="2026-02-15", due_date="2026-01-15"))
    assert r["level"] == "fail"


def test_old_invoice():
    assert check_dates(inv(invoice_date="2020-01-01"))["level"] == "warn"


def test_duplicate_hard_block_same_number():
    me = inv()
    sibs = [dict(me, file_hash="abc")]
    r = check_duplicates(dict(me, file_hash="xyz"), sibs)
    assert r["level"] == "fail"


def test_duplicate_hard_block_same_hash():
    me = dict(inv(invoice_no="DIFFERENT"), file_hash="abc")
    sibs = [dict(inv(invoice_no="OTHER"), file_hash="abc")]
    assert check_duplicates(me, sibs)["level"] == "fail"


def test_duplicate_fuzzy_warn():
    me = dict(inv(invoice_no="INV-002"), file_hash="h1")
    sibs = [dict(inv(invoice_no="INV-001", invoice_date="2026-01-20"), file_hash="h2")]
    assert check_duplicates(me, sibs)["level"] == "warn"


def test_duplicate_no_false_positive():
    me = dict(inv(invoice_no="INV-009", total=999.0), file_hash="h1")
    sibs = [dict(inv(), file_hash="h2")]
    assert check_duplicates(me, sibs)["level"] == "pass"


def test_low_confidence():
    assert (
        check_low_confidence(inv(field_confidences={"total": 0.5}))["level"] == "warn"
    )
    assert check_low_confidence(inv(engine="local"))["level"] == "warn"
    assert check_low_confidence(inv())["level"] == "pass"


def test_credit_note():
    r = check_credit_note(inv(is_credit_note=True, total=-120.0))
    assert r["level"] == "warn"
    r2 = check_credit_note(inv(is_credit_note=True, total=120.0))
    assert r2["level"] == "fail"


def test_overall_status():
    ok = {"id": "x", "level": "pass", "message": "ok"}
    warn = {"id": "y", "level": "warn", "message": "hmm"}
    fail = {"id": "z", "level": "fail", "message": "bad"}
    assert overall_status([ok, ok]) == "ready"
    assert overall_status([ok, warn]) == "needs_review"
    assert overall_status([warn, fail]) == "blocked"


def test_amount_threshold():
    assert check_amount_threshold(inv())["level"] == "pass"
    assert check_amount_threshold(inv(total=12000.0))["level"] == "warn"


def test_missing_optional_field_is_not_low_confidence():
    r = check_low_confidence(
        inv(due_date=None, field_confidences={"total": 0.9, "due_date": 0.0})
    )
    assert r["level"] == "pass"


def test_usd_sales_tax_within_sanity_passes():
    r = check_vat(
        inv(
            currency="USD",
            country="US",
            supplier_vat_no="31-1234567",
            subtotal=346.5,
            vat_amount=25.99,
            total=372.49,
        )
    )
    assert r["level"] == "pass"
    assert "State" in r["message"]


def test_usd_sales_tax_outside_sanity_warns():
    r = check_vat(inv(currency="USD", country="US", subtotal=100.0, vat_amount=20.0))
    assert r["level"] == "warn"


def test_indian_gst_passes():
    r = check_vat(
        inv(
            currency="INR",
            country="IN",
            supplier_vat_no="27AAPFU0939F1ZV",
            subtotal=1000.0,
            vat_amount=180.0,
            total=1180.0,
        )
    )
    assert r["level"] == "pass"


def test_indian_gstin_format_warns_when_unknown():
    r = check_vat(inv(currency="INR", country="IN", supplier_vat_no="bogus"))
    assert r["level"] == "warn"


def test_zar_vat_15_passes():
    r = check_vat(inv(currency="ZAR", supplier_vat_no="", subtotal=100.0, vat_amount=15.0, total=115.0))
    assert r["level"] == "pass"


def test_aud_gst_10_passes():
    r = check_vat(inv(currency="AUD", supplier_vat_no="", subtotal=100.0, vat_amount=10.0, total=110.0))
    assert r["level"] == "pass"


def test_gbp_vat_number_still_strict():
    r = check_vat(inv(supplier_vat_no="31-1234567"))
    assert r["level"] == "fail"


def test_currency_aware_threshold():
    import app.checks as checks

    assert checks.check_amount_threshold(inv(currency="INR", total=900000))["level"] == "pass"
    assert checks.check_amount_threshold(inv(currency="INR", total=1200000))["level"] == "warn"
    assert checks.check_amount_threshold(inv(currency="USD", total=12500))["level"] == "warn"


def test_lines_sum_to_total_without_tax_split_passes_arithmetic():
    r = check_arithmetic(
        inv(
            subtotal=None,
            vat_amount=None,
            total=50.0,
            line_items=[{"description": "Item", "qty": 1, "unit_price": 50.0, "amount": 50.0}],
        )
    )
    assert r["level"] == "pass"
    assert "tax split" in r["message"]


def test_line_tax_fields_reconcile_indian_invoice():
    item = {
        "description": "Item",
        "qty": 1,
        "unit_price": 100.0,
        "amount": 118.0,
        "taxable_value": 100.0,
        "tax_rate": 18.0,
        "tax_amount": 18.0,
    }
    base = inv(currency="INR", country="IN", supplier_vat_no="", subtotal=None, vat_amount=None, total=118.0, line_items=[item])
    assert check_arithmetic(base)["level"] == "pass"
    assert check_vat(base)["level"] == "pass"


def test_credit_note_negative_line_keeps_printed_sign():
    items = [
        {"description": "Stretch wrap", "qty": 32, "unit_price": 162.8, "amount": -5209.6, "discount": 0, "tax_amount": -781.44},
    ]
    base = inv(currency="ZAR", country="ZA", supplier_vat_no="", subtotal=-7010.28, vat_amount=-1051.54, total=-8061.82, is_credit_note=True, line_items=items + [
        {"description": "Second line", "qty": 1, "unit_price": 1800.68, "amount": -1800.68, "discount": 0, "tax_amount": -270.1},
    ])
    assert check_arithmetic(base)["level"] == "pass"


def test_arithmetic_includes_freight_and_other_charges():
    items = [
        {"description": "Air filter", "qty": 20, "unit_price": 48, "amount": 960, "discount": 0},
        {"description": "Valve kit", "qty": 10, "unit_price": 125, "amount": 1250, "discount": 0},
        {"description": "Seal set", "qty": 5, "unit_price": 80, "amount": 400, "discount": 0},
    ]
    base = inv(currency="USD", country="US", supplier_vat_no="", subtotal=2610.0, vat_amount=208.8, total=2908.8, freight_amount=90.0, line_items=items)
    result = check_arithmetic(base)
    assert result["level"] == "pass"
    assert "additional charges" in result["message"]


def test_arithmetic_identifies_unitemised_additional_charge():
    items = [
        {"description": "Air filter", "qty": 20, "unit_price": 48, "amount": 960, "discount": 0},
        {"description": "Valve kit", "qty": 10, "unit_price": 125, "amount": 1250, "discount": 0},
        {"description": "Seal set", "qty": 5, "unit_price": 80, "amount": 400, "discount": 0},
    ]
    base = inv(currency="USD", country="US", supplier_vat_no="", subtotal=2610.0, vat_amount=208.8, total=2908.8, line_items=items)
    result = check_arithmetic(base)
    assert result["level"] == "pass"
    assert "90.00" in result["message"]


def test_indian_gst_inferred_from_line_gross_and_taxable():
    items = [
        {"description": "Part", "qty": 1, "unit_price": 202.80, "amount": 239.30, "taxable_value": 202.80},
        {"description": "Labour", "qty": 1, "unit_price": 700.00, "amount": 826.00, "taxable_value": 700.00},
    ]
    base = inv(currency="INR", country="IN", supplier_vat_no="36AAKCS5353H1Z3", subtotal=None, vat_amount=None, total=1065.30, line_items=items)
    r = check_vat(base)
    assert r["level"] == "pass"
    assert "18.0%" in r["message"]


def test_tax_split_gap_covered_by_line_total():
    items = [
        {"description": "Goods", "qty": 1, "unit_price": 99.19, "amount": 104.0, "taxable_value": 99.19, "tax_amount": 4.82},
        {"description": "Handling fee", "qty": 1, "unit_price": 7.0, "amount": 7.0},
    ]
    r = check_arithmetic(inv(subtotal=99.19, vat_amount=4.82, total=111.0, line_items=items))
    assert r["level"] == "pass"
    assert "tax split" in r["message"]


def test_discount_line_balances():
    item = {
        "description": "Shipping Charges",
        "qty": 1, "unit_price": 11.3, "amount": 0.0,
        "discount": -11.3, "taxable_value": 0.0, "tax_amount": 0.0,
    }
    r = check_arithmetic(inv(subtotal=0.0, vat_amount=0.0, total=0.0, line_items=[item]))
    assert r["level"] == "pass"


def test_gross_line_without_line_tax_balances_when_totals_reconcile():
    items = [
        {"description": "Earphones", "qty": 2, "unit_price": 338.14, "amount": 798.0, "taxable_value": 676.28},
        {"description": "Shipping", "qty": 1, "unit_price": 11.3, "amount": 0.0, "discount": -11.3, "taxable_value": 0.0},
    ]
    r = check_arithmetic(inv(subtotal=676.28, vat_amount=121.72, total=798.0, line_items=items))
    assert r["level"] == "pass"
    assert "gross lines" in r["message"]


def test_gross_line_reconciliation_is_not_vendor_specific():
    items = [
        {"description": "Arbitrary service", "qty": 3, "unit_price": 10.0, "amount": 39.0, "taxable_value": 30.0},
    ]
    r = check_arithmetic(inv(subtotal=30.0, vat_amount=9.0, total=39.0, line_items=items))
    assert r["level"] == "pass"


def test_multiple_invoices_block():
    r = check_single_document(inv(multiple_invoices=True, document_count=2))
    assert r["level"] == "fail"
    assert "2 invoices" in r["message"]


def test_single_invoice_with_two_pages_passes():
    r = check_single_document(inv(page_count=2, document_count=1, multiple_invoices=False))
    assert r["level"] == "pass"
