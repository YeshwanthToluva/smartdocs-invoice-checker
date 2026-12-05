from __future__ import annotations

import time
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import app.worker as worker_mod
from app import organization, store
from app.config import settings
from app.extract.invoice_schema import InvoiceExtraction
from app.main import app

TODAY = date.today()
BASE = InvoiceExtraction(
    vendor="Acme Ltd",
    invoice_no="INV-1",
    invoice_date=TODAY - timedelta(days=10),
    due_date=TODAY + timedelta(days=20),
    subtotal=100.0,
    vat_amount=20.0,
    total=120.0,
    supplier_vat_no="GB123456789",
    field_confidences={"vendor": 0.99, "invoice_no": 0.99, "invoice_date": 0.99, "total": 0.99},
    engine="gateway",
    engine_note="stub",
    line_items=[
        {"description": "Paper", "qty": 1, "unit_price": 100.0, "amount": 100.0}
    ],
)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    store._initialized = False
    monkeypatch.setattr(worker_mod, "read_invoice", lambda *a, **k: BASE)
    with TestClient(app) as test_client:
        yield test_client


def wait_done(client, invoice_id):
    for _ in range(200):
        rec = client.get(f"/api/invoices/{invoice_id}").json()
        if rec["processing_state"] not in ("queued", "processing"):
            return rec
        time.sleep(0.05)
    raise AssertionError("invoice stayed processing")


def upload(client, name, monkeypatch=None, **updates):
    if monkeypatch and updates:
        fake = BASE.model_copy(update=updates)
        monkeypatch.setattr(worker_mod, "read_invoice", lambda *a, **k: fake)
    rec = client.post(
        "/api/invoices", files={"file": (name, name.encode(), "application/pdf")}
    ).json()
    return wait_done(client, rec["id"])


def invoice_org(client, invoice_id):
    return client.get(f"/api/invoices/{invoice_id}/organization").json()


def test_exact_tax_id_matches_different_names(client, monkeypatch):
    first = upload(client, "a.pdf", monkeypatch, vendor="Acme Ltd", supplier_vat_no="GB 111 222 333")
    second = upload(client, "b.pdf", monkeypatch, vendor="Different Trading Name", supplier_vat_no="GB111222333")
    assert invoice_org(client, first["id"])["supplier"]["id"] == invoice_org(client, second["id"])["supplier"]["id"]


def test_name_formatting_and_legal_suffix_match(client, monkeypatch):
    first = upload(client, "a.pdf", monkeypatch, vendor="Acme Ltd", supplier_vat_no="")
    second = upload(client, "b.pdf", monkeypatch, vendor="ACME Limited", supplier_vat_no="")
    assert invoice_org(client, first["id"])["supplier"]["id"] == invoice_org(client, second["id"])["supplier"]["id"]


def test_similar_names_without_tax_are_separate(client, monkeypatch):
    first = upload(client, "a.pdf", monkeypatch, vendor="Acme Ltd", supplier_vat_no="")
    second = upload(client, "b.pdf", monkeypatch, vendor="Acme Services Ltd", supplier_vat_no="")
    assert invoice_org(client, first["id"])["supplier"]["id"] != invoice_org(client, second["id"])["supplier"]["id"]


def test_conflicting_tax_ids_never_merge(client, monkeypatch):
    first = upload(client, "a.pdf", monkeypatch, vendor="Acme Ltd", supplier_vat_no="GB111111111")
    second = upload(client, "b.pdf", monkeypatch, vendor="Acme Ltd", supplier_vat_no="GB222222222")
    assert invoice_org(client, first["id"])["supplier"]["id"] != invoice_org(client, second["id"])["supplier"]["id"]


def test_layout_fingerprint_ignores_values_and_supplier(client, monkeypatch):
    first = upload(client, "a.pdf", monkeypatch, vendor="Acme Ltd", invoice_no="A-1", total=120.0)
    second = upload(client, "b.pdf", monkeypatch, vendor="Other Supplier", supplier_vat_no="GB999999999", invoice_no="B-1", total=150.0)
    first_org = invoice_org(client, first["id"])
    second_org = invoice_org(client, second["id"])
    assert first_org["layout_fingerprint"] == second_org["layout_fingerprint"]
    assert first_org["template"]["id"] == second_org["template"]["id"]
    assert first_org["supplier"]["id"] != second_org["supplier"]["id"]


def test_same_supplier_can_use_two_layouts(client, monkeypatch):
    first = upload(client, "a.pdf", monkeypatch, vendor="Acme Ltd", invoice_no="A-1")
    monkeypatch.setattr(
        worker_mod,
        "read_invoice",
        lambda *a, **k: BASE.model_copy(
            update={
                "invoice_no": "A-2",
                "line_items": [
                    {"description": f"Item {i}", "qty": 1, "unit_price": 10.0, "amount": 10.0}
                    for i in range(5)
                ],
            }
        ),
    )
    second = upload(client, "b.pdf")
    first_org = invoice_org(client, first["id"])
    second_org = invoice_org(client, second["id"])
    assert first_org["supplier"]["id"] == second_org["supplier"]["id"]
    assert first_org["template"]["id"] != second_org["template"]["id"]


def test_missing_layout_evidence_leaves_template_empty(client, monkeypatch):
    rec = upload(
        client,
        "a.pdf",
        monkeypatch,
        vendor="Acme Ltd",
        line_items=[],
        po_number=None,
        due_date=None,
        supplier_vat_no="",
        country=None,
        vat_amount=None,
    )
    org = invoice_org(client, rec["id"])
    assert org["supplier"] is not None
    assert org["template"] is None


def test_manual_correction_survives_reread(client, monkeypatch):
    first = upload(client, "a.pdf", monkeypatch, vendor="Acme Ltd", supplier_vat_no="GB111111111")
    second = upload(client, "b.pdf", monkeypatch, vendor="Other Ltd", supplier_vat_no="GB222222222")
    target = invoice_org(client, first["id"])["supplier"]["id"]
    corrected = client.post(
        f"/api/invoices/{second['id']}/supplier",
        json={"supplier_id": target, "reason": "known supplier", "actor": "clerk"},
    )
    assert corrected.status_code == 200
    assert corrected.json()["supplier"]["id"] == target
    assert corrected.json()["confirmed"] is True

    monkeypatch.setattr(
        worker_mod, "read_invoice", lambda *a, **k: BASE.model_copy(update={"vendor": "Totally Renamed"})
    )
    assert client.post(f"/api/invoices/{second['id']}/re-read").status_code == 202
    wait_done(client, second["id"])
    assert invoice_org(client, second["id"])["supplier"]["id"] == target


def test_editing_vendor_updates_unconfirmed_supplier(client, monkeypatch):
    rec = upload(client, "a.pdf", monkeypatch, vendor="Acme Ltd", supplier_vat_no="")
    old_supplier = invoice_org(client, rec["id"])["supplier"]["id"]
    patched = client.patch(f"/api/invoices/{rec['id']}", json={"fields": {"vendor": "Other Vendor Ltd"}})
    assert patched.status_code == 200
    new_supplier = invoice_org(client, rec["id"])["supplier"]["id"]
    assert new_supplier != old_supplier


def test_manual_correction_does_not_change_decision(client):
    rec = upload(client, "a.pdf")
    approved = client.post(f"/api/invoices/{rec['id']}/decision", json={"decision": "approved"})
    assert approved.status_code == 200
    supplier_id = invoice_org(client, rec["id"])["supplier"]["id"]
    corrected = client.post(
        f"/api/invoices/{rec['id']}/supplier",
        json={"supplier_id": supplier_id, "reason": "confirmed"},
    )
    assert corrected.status_code == 200
    assert client.get(f"/api/invoices/{rec['id']}").json()["decision_state"] == "approved"


def test_failed_processing_creates_no_organization(client):
    rec, _ = store.create_pending("failed.pdf", "failedhash")
    store.set_invoice_result(rec["id"], "blocked", {}, [], processing_state="failed")
    organization.ensure_invoice(rec["id"])
    result = store.get(rec["id"])
    assert result["supplier_id"] is None
    assert result["template_id"] is None


def test_reference_discovery_explains_and_does_not_touch_decisions(client, monkeypatch):
    first = upload(client, "a.pdf", monkeypatch, vendor="Acme Ltd", invoice_no="A-1", total=120.0)
    second = upload(client, "b.pdf", monkeypatch, vendor="Acme Ltd", invoice_no="B-1", total=130.0)
    result = client.get(f"/api/invoices/{first['id']}/similar").json()
    assert result["insufficient_evidence"] is False
    assert result["results"]
    top = result["results"][0]
    assert top["invoice"]["id"] == second["id"]
    assert top["invoice"]["vendor"] == "Acme Ltd"
    assert any("supplier" in s.lower() for s in top["signals"])
    assert any("layout" in s.lower() or "structure" in s.lower() for s in top["signals"])
    assert client.get(f"/api/invoices/{second['id']}").json()["decision_state"] == "pending"


def test_organization_overview_and_explorers(client):
    upload(client, "a.pdf")
    overview = client.get("/api/organization/overview").json()
    assert overview["counts"]["total"] == 1
    assert overview["counts"]["suppliers"] >= 1
    suppliers = client.get("/api/suppliers").json()
    assert suppliers and suppliers[0]["invoice_count"] == 1
    supplier_id = suppliers[0]["id"]
    detail = client.get(f"/api/suppliers/{supplier_id}").json()
    assert len(detail["invoices"]) == 1
    templates = client.get("/api/templates").json()
    assert templates
    template_detail = client.get(f"/api/templates/{templates[0]['id']}").json()
    assert template_detail["invoices"]
