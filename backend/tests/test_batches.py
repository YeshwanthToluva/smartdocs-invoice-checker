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


def wait_batch(client, batch_id: int) -> dict:
    for _ in range(200):
        batch = client.get(f"/api/batches/{batch_id}").json()
        if batch.get("reconciled_at"):
            return batch
        time.sleep(0.05)
    raise AssertionError(f"batch {batch_id} was never reconciled")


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
    detail = wait_batch(client, body["id"])
    docs = [client.get(f"/api/invoices/{d['id']}").json() for d in body["documents"]]
    assert all(d["processing_state"] == "completed" for d in docs)
    assert [d["validation_state"] for d in docs].count("blocked") == 2
    assert [d["validation_state"] for d in docs].count("ready") == 0

    assert detail["counts"]["uploaded"] == 2
    assert detail["counts"]["completed"] == 2
    assert detail["counts"]["blocked"] == 2
    assert detail["counts"]["ready"] == 0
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
    a = wait_batch(client, first["id"])
    b = wait_batch(client, second["id"])
    assert a["id"] != b["id"]
    assert a["counts"]["uploaded"] == 1
    assert b["counts"]["uploaded"] == 1
    assert a["counts"]["blocked"] == 1
    assert b["counts"]["blocked"] == 1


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


def test_fuzzy_duplicate_flags_both(client, monkeypatch):
    def variant(_data, name, _ctype):
        suffix = "A" if "one" in name else "B"
        return FAKE.model_copy(update={"invoice_no": f"INV-{suffix}"})

    monkeypatch.setattr(worker_mod, "read_invoice", variant)
    body = post_batch(
        client,
        [
            ("files", ("one.pdf", b"fuzzy one", "application/pdf")),
            ("files", ("two.pdf", b"fuzzy two", "application/pdf")),
        ],
    ).json()
    for doc in body["documents"]:
        wait_done(client, doc["id"])
    detail = wait_batch(client, body["id"])
    assert detail["counts"]["needs_review"] == 2
    pair = client.get(f"/api/invoices/{body['documents'][0]['id']}").json()["duplicate_pairs"][0]
    assert pair["kind"] == "fuzzy"
    assert pair["status"] == "open"


def test_duplicate_against_approved_invoice_blocks_new_one(client):
    first = client.post(
        "/api/invoices", files={"file": ("approved.pdf", b"approved bytes", "application/pdf")}
    ).json()
    wait_done(client, first["id"])
    approved = client.post(
        f"/api/invoices/{first['id']}/decision", json={"decision": "approved"}
    )
    assert approved.json()["decision_state"] == "approved"

    later = client.post(
        "/api/invoices", files={"file": ("later.pdf", b"later bytes", "application/pdf")}
    ).json()
    later_doc = wait_done(client, later["id"])
    assert later_doc["validation_state"] == "blocked"
    pair = [p for p in client.get(f"/api/invoices/{later['id']}").json()["duplicate_pairs"] if p["status"] == "open"][0]

    blocked = client.post(
        f"/api/invoices/{later['id']}/decision",
        json={"decision": "approved", "override": True, "reason": "looks same"},
    )
    assert blocked.status_code == 409
    original = client.get(f"/api/invoices/{first['id']}").json()
    assert original["decision_state"] == "approved"

    resolved = client.post(
        f"/api/duplicates/{pair['id']}/resolve",
        json={"action": "keep_a", "reason": "original approved invoice is canonical"},
    )
    assert resolved.status_code == 200
    assert client.get(f"/api/invoices/{first['id']}").json()["decision_state"] == "approved"


def test_rejecting_both_duplicates_records_decisions(client):
    body = post_batch(
        client,
        [
            ("files", ("r1.pdf", b"reject one", "application/pdf")),
            ("files", ("r2.pdf", b"reject two", "application/pdf")),
        ],
    ).json()
    for doc in body["documents"]:
        wait_done(client, doc["id"])
    wait_batch(client, body["id"])
    pair = [p for p in client.get(f"/api/invoices/{body['documents'][0]['id']}").json()["duplicate_pairs"] if p["status"] == "open"][0]
    rejected = client.post(
        f"/api/duplicates/{pair['id']}/resolve",
        json={"action": "reject_both", "reason": "both are duplicates"},
    )
    assert rejected.status_code == 200
    for doc in body["documents"]:
        assert client.get(f"/api/invoices/{doc['id']}").json()["decision_state"] == "rejected"


def test_approval_is_blocked_while_batch_has_active_jobs(client, monkeypatch):
    body = post_batch(
        client, [("files", ("active.pdf", b"active batch", "application/pdf"))]
    ).json()
    doc = wait_done(client, body["documents"][0]["id"])
    monkeypatch.setattr(store, "batch_active_jobs", lambda _batch_id: 1)
    blocked = client.post(
        f"/api/invoices/{doc['id']}/decision", json={"decision": "approved"}
    )
    assert blocked.status_code == 409
    assert "batch" in blocked.text.lower()
