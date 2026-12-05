from pathlib import Path

from app.extract.document_count import invoice_count_from_pdf

ROOT = Path(__file__).resolve().parents[2]


def test_multipage_single_invoice_counts_one():
    assert invoice_count_from_pdf(ROOT / "samples" / "multipage.pdf") == 1


def test_multiple_invoices_in_one_pdf_counts_two():
    path = ROOT / "testing-datasets" / "drew_ipp" / "documents" / "hard-multiple-invoices-2.pdf"
    if not path.exists():
        return
    assert invoice_count_from_pdf(path) == 2
