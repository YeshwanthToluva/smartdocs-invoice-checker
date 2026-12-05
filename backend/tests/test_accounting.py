from app.extract.invoice_schema import InvoiceExtraction, LineItem


def test_credit_note_keeps_source_sign_and_accounting_value():
    ex = InvoiceExtraction(
        vendor="Dales Cleaning",
        invoice_no="CN-301",
        is_credit_note=True,
        subtotal=-150.0,
        vat_amount=-30.0,
        total=-180.0,
        line_items=[LineItem(description="Correction", amount=-150.0)],
    )
    assert ex.total == -180.0
    assert ex.normalized_total == 180.0
    assert ex.transaction_direction == "credit"
    assert ex.line_items[0].amount == -150.0
    assert ex.line_items[0].normalized_amount == 150.0


def test_invoice_stays_debit():
    ex = InvoiceExtraction(total=120.0, subtotal=100.0, vat_amount=20.0)
    assert ex.transaction_direction == "debit"
    assert ex.normalized_total == 120.0

def test_indian_gst_derived_from_line_gross_and_taxable():
    ex = InvoiceExtraction(
        country="IN", currency="INR", total=1065.30,
        line_items=[
            LineItem(description="Part", amount=239.30, taxable_value=202.80),
            LineItem(description="Labour", amount=826.00, taxable_value=700.00),
        ],
    )
    assert ex.subtotal == 902.80
    assert ex.vat_amount == 162.50
    assert ex.line_items[0].tax_amount == 36.50
    assert ex.line_items[0].tax_rate == 18.0
