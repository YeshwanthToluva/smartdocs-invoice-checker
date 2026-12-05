"""Generate SmartDocs checker test fixtures (rerunnable).

    python3 generate_invoices.py   # writes 8 PDFs + 1 PNG + expected.json here

Uses reportlab canvas directly (no weasyprint needed) with deliberately varied
layouts/fonts/positions per invoice so extraction is genuinely tested.
"""

import json
import math
import random
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

OUT = Path(__file__).resolve().parent
W, H = A4
SAMPLE = "Sample document generated for system testing. Not a genuine invoice."


def gbp(x: float) -> str:
    sign = "-" if x < 0 else ""
    return f"{sign}\u00a3{abs(x):,.2f}"


def footer(c):
    c.setFont("Helvetica-Oblique", 7)
    c.setFillGray(0.55)
    c.drawCentredString(W / 2, 40, SAMPLE)
    c.setFillGray(0)


# Layout A: left-aligned serif header, meta block right, totals bottom-right
def layout_a(path, vendor, addr, vatno, title, meta, items, sub, vat, tot, notes=()):
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Times-Bold", 22)
    c.drawString(50, H - 70, vendor)
    c.setFont("Times-Roman", 10)
    y = H - 88
    for ln in addr:
        c.drawString(50, y, ln)
        y -= 13
    c.drawString(50, y, f"VAT No. {vatno}")
    c.setFont("Times-Bold", 16)
    c.drawRightString(W - 50, H - 70, title)
    c.setFont("Times-Roman", 10)
    y = H - 90
    for k, v in meta:
        c.drawRightString(W - 50, y, f"{k}: {v}")
        y -= 14
    y = table(c, items, y - 30, "Times-Roman")
    y = totals(c, sub, vat, tot, y - 10, "Times-Roman")
    c.setFont("Times-Roman", 9)
    for n in notes:
        c.drawString(50, y - 16, n)
        y -= 13
    footer(c)
    c.showPage()
    c.save()


# Layout B: centred sans header on a band, meta two-column left, full-width totals
def layout_b(path, vendor, addr, vatno, title, meta, items, sub, vat, tot, notes=()):
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFillColorRGB(0.12, 0.25, 0.45)
    c.rect(0, H - 120, W, 120, fill=1, stroke=0)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 20)
    c.drawCentredString(W / 2, H - 60, vendor)
    c.setFont("Helvetica", 9)
    c.drawCentredString(
        W / 2, H - 78, " \u00b7 ".join(addr) + f"  \u00b7  VAT No. {vatno}"
    )
    c.setFont("Helvetica-Bold", 13)
    c.drawCentredString(W / 2, H - 100, title)
    c.setFillGray(0)
    y = H - 150
    c.setFont("Helvetica", 10)
    for k, v in meta:
        c.drawString(50, y, f"{k}:")
        c.drawString(170, y, v)
        y -= 15
    y = table(c, items, y - 20, "Helvetica")
    y = totals(c, sub, vat, tot, y - 10, "Helvetica", full=True)
    c.setFont("Helvetica", 9)
    for n in notes:
        c.drawString(50, y - 16, n)
        y -= 13
    footer(c)
    c.showPage()
    c.save()


# Layout C: right-aligned mono header, meta block left, compact stacked totals
def layout_c(path, vendor, addr, vatno, title, meta, items, sub, vat, tot, notes=()):
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Courier-Bold", 18)
    for i, ln in enumerate([vendor, *addr, f"VAT No. {vatno}"]):
        c.drawRightString(W - 50, H - 60 - i * 15, ln)
    c.setFont("Courier-Bold", 14)
    c.drawRightString(W - 50, H - 60 - (len(addr) + 2) * 15, title)
    y = H - 200
    c.setFont("Courier", 10)
    for k, v in meta:
        c.drawString(50, y, f"{k:12} {v}")
        y -= 15
    y = table(c, items, y - 20, "Courier")
    y = totals(c, sub, vat, tot, y - 10, "Courier")
    c.setFont("Courier", 9)
    for n in notes:
        c.drawString(50, y - 16, n)
        y -= 13
    footer(c)
    c.showPage()
    c.save()


def table(c, items, y, font):
    c.setFont(
        font.replace("Roman", "Bold")
        .replace("Courier", "Courier-Bold")
        .replace("Helvetica", "Helvetica-Bold")
        .replace("Times-Bold", "Times-Bold"),
        10,
    )
    c.drawString(50, y, "Description")
    c.drawRightString(430, y, "Qty")
    c.drawRightString(500, y, "Unit")
    c.drawRightString(W - 50, y, "Amount")
    y -= 6
    c.line(50, y, W - 50, y)
    y -= 15
    c.setFont(font, 10)
    for desc, q, unit in items:
        c.drawString(50, y, desc[:62])
        c.drawRightString(430, y, str(q))
        c.drawRightString(500, y, gbp(unit))
        c.drawRightString(W - 50, y, gbp(q * unit))
        y -= 15
    c.line(50, y + 8, W - 50, y + 8)
    return y


def totals(c, sub, vat, tot, y, font, full=False):
    bold = (
        font.replace("Roman", "Bold")
        .replace("Courier", "Courier-Bold")
        .replace("Helvetica", "Helvetica-Bold")
        .replace("Times-Bold", "Times-Bold")
    )
    x = 50 if full else 300
    c.setFont(font, 11)
    for label, val in (("Subtotal", sub), ("VAT @ 20%", vat)):
        c.drawString(x, y, label)
        c.drawRightString(W - 50, y, gbp(val))
        y -= 16
    c.setFont(bold, 13)
    c.drawString(x, y, "TOTAL")
    c.drawRightString(W - 50, y, gbp(tot))
    return y - 20


def multipage(path):
    vendor, addr, vatno = (
        "Northern Office Supplies Ltd",
        ["Unit 4, Aire Valley Park, Leeds LS10 1AB", "Tel 0113 496 0200"],
        "GB 842 1190 55",
    )
    items = [
        (f"Item {i:02d} - {d}", q, p)
        for i, (d, q, p) in enumerate(
            [
                ("A4 copier paper box", 10, 24.50),
                ("Ballpoint pens pk50", 6, 8.99),
                ("Arch lever files pk10", 8, 14.75),
                ("Whiteboard markers pk12", 5, 11.20),
                ("Sticky notes pk12", 12, 6.40),
                ("Stapler heavy duty", 4, 16.99),
                ("Toner cartridge CLT-K", 3, 89.00),
                ("Desk trays set", 7, 9.50),
                ("Envelopes C4 pk250", 9, 13.25),
                ("Highlighters pk6", 15, 4.10),
                ("Paperclips pk1000", 11, 3.75),
                ("Binder clips pk24", 13, 5.60),
                ("USB sticks 32GB", 6, 12.99),
                ("Label rolls Dymo", 5, 18.40),
                ("Shredder oil sheets", 2, 7.99),
            ],
            start=1,
        )
    ]
    sub = round(sum(q * p for _, q, p in items), 2)
    vat = round(sub * 0.20, 2)
    tot = round(sub + vat, 2)
    first, rest = items[:8], items[8:]
    carry = round(sum(q * p for _, q, p in first), 2)
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(50, H - 60, vendor)
    c.setFont("Helvetica", 10)
    c.drawString(50, H - 78, " \u00b7 ".join(addr) + f"  \u00b7  VAT No. {vatno}")
    c.drawString(50, H - 96, "INVOICE No. INV-9090   Date: 2026-11-12   PO: PO-4419")
    y = table(c, first, H - 130, "Helvetica")
    c.setFont("Helvetica-Bold", 11)
    c.drawRightString(W - 50, y - 14, f"Subtotal carried forward: {gbp(carry)}")
    c.drawRightString(W - 50, 60, "Page 1 of 2 ... continued")
    c.showPage()
    c.setFont("Helvetica", 10)
    c.drawString(
        50, H - 60, f"INV-9090 (continued) \u2014 balance brought forward: {gbp(carry)}"
    )
    y = table(c, rest, H - 100, "Helvetica")
    y = totals(c, sub, vat, tot, y - 10, "Helvetica", full=True)
    footer(c)
    c.drawRightString(W - 50, 60, "Page 2 of 2")
    c.showPage()
    c.save()
    return sub, vat, tot


def photo_png(path):
    from PIL import Image, ImageDraw

    rnd = random.Random(7)
    img = Image.new("RGB", (1240, 1754), "white")
    d = ImageDraw.Draw(img)
    lines = [
        "WOLDS WINDOW CLEANING LTD",
        "12 Market Place, Beverley HU17 8BD",
        "VAT No. GB 309 2214 70",
        "",
        "INVOICE  No. INV-0712",
        "Date: 18 Nov 2026    Due: 18 Dec 2026    PO: PO-5520",
        "",
        "Shopfront clean (monthly) ......... 350.00",
        "Upper windows + frames ............ 150.00",
        "",
        "Subtotal  500.00",
        "VAT @ 20%  100.00",
        "TOTAL  600.00",
        "",
        SAMPLE,
    ]
    y = 120
    for ln in lines:
        d.text((100, y), ln, fill="black")
        y += 52
    img = img.rotate(7, expand=True, fillcolor="white")  # ~7 deg skew
    px = img.load()
    assert px is not None
    w, h = img.size
    for _ in range(60000):  # speckle noise
        px[rnd.randrange(w), rnd.randrange(h)] = (rnd.randrange(256),) * 3
    img = img.convert("L")
    img.save(path)


def main():
    acme_addr = ["14 Sheep Street, Northampton NN1 2LU", "Tel 01604 555 014"]
    acme_vat = "GB 123 4567 89"
    acme_meta = [("PO Number", "PO-7781"), ("Due Date", "3 Dec 2026")]
    items1 = [
        ("Monthly office cleaning (Oct)", 1, 800.00),
        ("Window cleaning - all floors", 1, 250.00),
        ("General waste disposal", 1, 150.00),
    ]

    layout_a(
        OUT / "clean.pdf",
        "Acme Facilities Ltd",
        acme_addr,
        acme_vat,
        "INVOICE",
        [("Invoice No.", "INV-1043"), ("Invoice Date", "3 Nov 2026"), *acme_meta],
        items1,
        1200.00,
        240.00,
        1440.00,
    )

    layout_b(
        OUT / "duplicate_same_number.pdf",
        "Acme Facilities Ltd",
        acme_addr,
        acme_vat,
        "INVOICE",
        [
            ("Invoice No.", "INV-1043"),
            ("Invoice Date", "10 Nov 2026"),
            ("PO Number", "PO-7790"),
            ("Due Date", "10 Dec 2026"),
        ],
        [
            ("Monthly office cleaning (Nov)", 1, 830.00),
            ("Window cleaning - all floors", 1, 250.00),
            ("General waste disposal", 1, 150.00),
        ],
        1230.00,
        246.00,
        1476.00,
    )

    layout_c(
        OUT / "retyped_number.pdf",
        "Acme Facilities Ltd",
        acme_addr,
        acme_vat,
        "INVOICE",
        [
            ("Invoice No.", "INV-1043B"),
            ("Invoice Date", "20 Nov 2026"),
            ("PO Number", "PO-7781"),
            ("Due Date", "20 Dec 2026"),
        ],
        items1,
        1200.00,
        240.00,
        1440.00,
    )

    layout_b(
        OUT / "bad_maths.pdf",
        "BrightSpark Electrical Ltd",
        ["9 Harborough Road, Leicester LE2 7AA", "Tel 0116 555 8821"],
        "GB 555 0192 44",
        "INVOICE",
        [
            ("Invoice No.", "INV-2201"),
            ("Invoice Date", "6 Nov 2026"),
            ("PO Number", "PO-3310"),
            ("Due Date", "6 Dec 2026"),
        ],
        [
            ("LED panel fittings", 10, 40.00),
            ("Emergency light testing", 1, 300.00),
            ("Call-out labour (hrs)", 4, 50.00),
        ],
        950.00,
        190.00,
        1140.00,  # lines sum to 900, not 950
        notes=["Prompt payment discount 2% if paid within 14 days."],
    )

    layout_a(
        OUT / "vat_mismatch.pdf",
        "Pennine Plumbing Supplies Ltd",
        ["77 Rochdale Road, Halifax HX1 1XJ", "Tel 01422 555 390"],
        "GB 710 3368 21",
        "INVOICE",
        [
            ("Invoice No.", "INV-5510"),
            ("Invoice Date", "9 Nov 2026"),
            ("PO Number", "PO-9042"),
            ("Due Date", "9 Dec 2026"),
        ],
        [
            ("Copper pipe 15mm x 10m", 20, 45.00),
            ("Boiler service kit", 2, 350.00),
            ("Thermostatic valves", 8, 50.00),
        ],
        2000.00,
        300.00,
        2300.00,
    )

    layout_c(
        OUT / "missing_number.pdf",
        "Calder Catering Co",
        ["3 Bull Green, Halifax HX1 2EB", "Tel 01422 555 774"],
        "GB 288 4105 17",
        "INVOICE",
        [
            ("Invoice Date", "15 Nov 2026"),
            ("PO Number", "PO-6108"),
            ("Due Date", "15 Dec 2026"),
        ],
        [
            ("Staff lunches (week 46)", 40, 12.50),
            ("Tea/coffee service", 1, 120.00),
            ("Sandwich platters", 4, 20.00),
        ],
        700.00,
        140.00,
        840.00,
    )

    sub8, vat8, tot8 = multipage(OUT / "multipage.pdf")

    layout_b(
        OUT / "credit_note.pdf",
        "Dales Cleaning Services Ltd",
        ["5 Market Square, Skipton BD23 1JZ", "Tel 01756 555 203"],
        "GB 194 7702 36",
        "CREDIT NOTE",
        [
            ("Credit Note No.", "CN-0301"),
            ("Date", "22 Nov 2026"),
            ("Against Invoice", "INV-0298"),
            ("PO Number", "PO-2210"),
        ],
        [("Overcharge correction - Oct cleaning", 1, -150.00)],
        -150.00,
        -30.00,
        -180.00,
    )

    photo_png(OUT / "photo.png")

    expected = {
        "clean.pdf": {
            "vendor": "Acme Facilities Ltd",
            "invoice_no": "INV-1043",
            "invoice_date": "2026-11-03",
            "total": 1440.0,
            "vat_amount": 240.0,
            "expect_status": "pass",
            "expect_checks": [],
        },
        "duplicate_same_number.pdf": {
            "vendor": "Acme Facilities Ltd",
            "invoice_no": "INV-1043",
            "invoice_date": "2026-11-10",
            "total": 1476.0,
            "vat_amount": 246.0,
            "expect_status": "blocked",
            "expect_checks": ["duplicate_invoice_number"],
        },
        "retyped_number.pdf": {
            "vendor": "Acme Facilities Ltd",
            "invoice_no": "INV-1043B",
            "invoice_date": "2026-11-20",
            "total": 1440.0,
            "vat_amount": 240.0,
            "expect_status": "warn",
            "expect_checks": ["fuzzy_duplicate"],
        },
        "bad_maths.pdf": {
            "vendor": "BrightSpark Electrical Ltd",
            "invoice_no": "INV-2201",
            "invoice_date": "2026-11-06",
            "total": 1140.0,
            "vat_amount": 190.0,
            "expect_status": "fail",
            "expect_checks": ["arithmetic"],
        },
        "vat_mismatch.pdf": {
            "vendor": "Pennine Plumbing Supplies Ltd",
            "invoice_no": "INV-5510",
            "invoice_date": "2026-11-09",
            "total": 2300.0,
            "vat_amount": 300.0,
            "expect_status": "fail",
            "expect_checks": ["vat_rate"],
        },
        "missing_number.pdf": {
            "vendor": "Calder Catering Co",
            "invoice_no": None,
            "invoice_date": "2026-11-15",
            "total": 840.0,
            "vat_amount": 140.0,
            "expect_status": "fail",
            "expect_checks": ["required_fields"],
        },
        "photo.png": {
            "vendor": "Wolds Window Cleaning Ltd",
            "invoice_no": "INV-0712",
            "invoice_date": "2026-11-18",
            "total": 600.0,
            "vat_amount": 100.0,
            "expect_status": "pass",
            "expect_checks": ["ocr_quality"],
        },
        "multipage.pdf": {
            "vendor": "Northern Office Supplies Ltd",
            "invoice_no": "INV-9090",
            "invoice_date": "2026-11-12",
            "total": tot8,
            "vat_amount": vat8,
            "expect_status": "pass",
            "expect_checks": ["multipage_totals"],
        },
        "credit_note.pdf": {
            "vendor": "Dales Cleaning Services Ltd",
            "invoice_no": "CN-0301",
            "invoice_date": "2026-11-22",
            "total": -180.0,
            "vat_amount": -30.0,
            "expect_status": "flagged",
            "expect_checks": ["credit_note"],
        },
    }
    (OUT / "expected.json").write_text(json.dumps(expected, indent=2) + "\n")
    for f in list(expected) + ["generate_invoices.py", "expected.json"]:
        p = OUT / f
        print(f"{f:28} {p.stat().st_size:>8,} bytes")
    print(f"multipage subtotal {gbp(sub8)} VAT {gbp(vat8)} total {gbp(tot8)}")


if __name__ == "__main__":
    main()
