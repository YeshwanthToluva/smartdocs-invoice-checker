from app.compare import compare_invoices


def invoice(**kw):
    extraction = {
        "vendor": "Acme Ltd",
        "invoice_no": "INV-1",
        "invoice_date": "2026-01-01",
        "currency": "GBP",
        "total": 120.0,
        "is_credit_note": False,
        "line_items": [
            {"description": "Paper", "qty": 10, "unit_price": 5.0, "amount": 50.0},
        ],
    }
    supplied = kw.pop("extraction", {})
    extraction.update(supplied)
    return {
        "id": kw.pop("id", 1),
        "filename": kw.pop("filename", "a.pdf"),
        "extraction": extraction,
        **kw,
    }


def test_field_and_line_price_change():
    left = invoice()
    right = invoice(
        id=2,
        filename="b.pdf",
        extraction={
            "total": 130.0,
            "line_items": [
                {"description": "Paper", "qty": 10, "unit_price": 6.0, "amount": 60.0},
                {"description": "Staples", "qty": 1, "unit_price": 10.0, "amount": 10.0},
            ],
        },
    )
    diff = compare_invoices(left, right)
    fields = {f["field"]: f for f in diff["fields"]}
    assert fields["total"]["delta"] == 10.0
    assert not fields["total"]["same"]
    paper = next(row for row in diff["line_items"] if row["description"] == "Paper")
    assert paper["changed"] == ["price", "amount"]
    assert paper["unit_delta"] == 1.0
    assert any(row["change"] == "added" for row in diff["line_items"])


def test_duplicate_lines_are_detected():
    left = invoice(
        extraction={
            "line_items": [
                {"description": "Paper", "qty": 1, "unit_price": 5.0, "amount": 5.0},
                {"description": "Paper", "qty": 1, "unit_price": 5.0, "amount": 5.0},
            ]
        }
    )
    diff = compare_invoices(left, invoice(id=2))
    assert diff["duplicate_line_items"]["left"][0]["count"] == 2


def test_credit_note_matches_invoice():
    credit = invoice(
        id=1,
        extraction={
            "is_credit_note": True,
            "total": -120.0,
            "line_items": [],
        },
    )
    diff = compare_invoices(credit, invoice(id=2))
    assert diff["credit_note"]["applicable"] is True
    assert diff["credit_note"]["matched"] is True
    assert "full" in diff["credit_note"]["reason"]


def test_same_vendor_and_number_flags_duplicate():
    diff = compare_invoices(invoice(), invoice(id=2))
    assert diff["summary"]["likely_duplicate"] is True
