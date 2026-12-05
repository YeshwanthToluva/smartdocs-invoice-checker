from __future__ import annotations

import time
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import app.worker as worker_mod
from app import store
from app.config import settings
from app.extract.invoice_schema import InvoiceExtraction
from app.main import app

TODAY = date.today()
FAKE = InvoiceExtraction(
    vendor="Acme Facilities Ltd",
    invoice_no="INV-BATCH",
    invoice_date=TODAY - timedelta(days=10),
    due_date=TODAY + timedelta(days=20),
    subtotal=100.0,
    vat_amount=20.0,
    total=120.0,
    supplier_vat_no="GB123456789",
    field_confidences={"vendor": 0.99, "invoice_no": 0.99, "invoice_date": 0.99, "total": 0.99},
    engine="gateway",
    engine_note="stubbed reader",
)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    store._initialized = False
    monkeypatch.setattr(worker_mod, "read_invoice", lambda *a, **k: FAKE)
    with TestClient(app) as test_client:
        yield test_client


def wait_done(client, invoice_id: int) -> dict:
    for _ in range(200):
        rec = client.get(f"/api/invoices/{invoice_id}").json()
        if rec["processing_state"] != "queued" and rec["processing_state"] != "processing":
            return rec
        time.sleep(0.05)
    raise AssertionError(f"invoice {invoice_id} stayed processing")


def post_batch(client, files):
    return client.post("/api/batches", files=files)


def test_batch_creates_independent_invoices_and_detects_in_batch_duplicate(client):
    response = post_batch(
        client,
        [
            ("files", ("one.pdf", b"first batch file", "application/pdf")),
            ("files", ("two.pdf", b"second batch file", "application/pdf")),
        ],
    )
    assert response.status_code == 202
    body = response.json()
    assert body["document_count"] == 2
    assert len(body["documents"]) == 2
    assert body["errors"] == []
    assert {d["batch_id"] for d in body["documents"]} == {body["id"]}

    docs = [wait_done(client, d["id"]) for d in body["documents"]]
    assert all(d["processing_state"] == "completed" for d in docs)
    assert [d["validation_state"] for d in docs].count("blocked") == 1
    assert [d["validation_state"] for d in docs].count("ready") == 1

    detail = client.get(f"/api/batches/{body['id']}").json()
    assert detail["counts"]["uploaded"] == 2
    assert detail["counts"]["completed"] == 2
    assert detail["counts"]["blocked"] == 1
    assert detail["counts"]["ready"] == 1
    assert detail["counts"]["pending_decision"] == 2
    assert len(detail["documents"]) == 2


def test_batch_keeps_invalid_file_as_an_error(client):
    response = post_batch(
        client,
        [
            ("files", ("good.pdf", b"good file", "application/pdf")),
            ("files", ("bad.txt", b"not an invoice", "text/plain")),
        ],
    )
    assert response.status_code == 202
    body = response.json()
    assert body["document_count"] == 1
    assert len(body["documents"]) == 1
    assert body["errors"][0]["filename"] == "bad.txt"
    assert "Unsupported" in body["errors"][0]["error"]


def test_batch_limit_is_enforced(client, monkeypatch):
    monkeypatch.setattr(settings, "MAX_BATCH_FILES", 1)
    response = post_batch(
        client,
        [
            ("files", ("one.pdf", b"one", "application/pdf")),
            ("files", ("two.pdf", b"two", "application/pdf")),
        ],
    )
    assert response.status_code == 413


def test_single_upload_still_has_no_batch(client):
    response = client.post(
        "/api/invoices",
        files={"file": ("single.pdf", b"single file", "application/pdf")},
    )
    assert response.status_code == 202
    rec = wait_done(client, response.json()["id"])
    assert rec["batch_id"] is None


def test_concurrent_batches_remain_separate(client):
    first = post_batch(
        client, [("files", ("a.pdf", b"batch a", "application/pdf"))]
    ).json()
    second = post_batch(
        client, [("files", ("b.pdf", b"batch b", "application/pdf"))]
    ).json()
    wait_done(client, first["documents"][0]["id"])
    wait_done(client, second["documents"][0]["id"])
    a = client.get(f"/api/batches/{first['id']}").json()
    b = client.get(f"/api/batches/{second['id']}").json()
    assert a["id"] != b["id"]
    assert a["counts"]["uploaded"] == 1
    assert b["counts"]["uploaded"] == 1


def test_duplicate_across_batches_is_blocked(client):
    first = post_batch(
        client, [("files", ("first.pdf", b"cross batch bytes", "application/pdf"))]
    ).json()
    wait_done(client, first["documents"][0]["id"])
    second = post_batch(
        client, [("files", ("second.pdf", b"cross batch bytes", "application/pdf"))]
    ).json()
    doc = wait_done(client, second["documents"][0]["id"])
    assert doc["validation_state"] == "blocked"
    assert doc["duplicate_of"] == first["documents"][0]["id"]


def test_failed_document_can_be_retried_without_touching_the_batch(client):
    batch = post_batch(
        client, [("files", ("retry.pdf", b"retry bytes", "application/pdf"))]
    ).json()
    doc = wait_done(client, batch["documents"][0]["id"])
    store.set_invoice_result(
        doc["id"], "blocked", {}, [], processing_state="failed"
    )
    failed = client.get(f"/api/batches/{batch['id']}").json()
    assert failed["counts"]["failed"] == 1
    assert failed["counts"]["completed"] == 0

    retried = client.post(f"/api/invoices/{doc['id']}/re-read")
    assert retried.status_code == 202
    done = wait_done(client, doc["id"])
    assert done["processing_state"] == "completed"
    after = client.get(f"/api/batches/{batch['id']}").json()
    assert after["counts"]["failed"] == 0
    assert after["counts"]["completed"] == 1
