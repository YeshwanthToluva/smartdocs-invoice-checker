"""Integration test: queue, idempotency, duplicates and decision gates.

The model is stubbed, so this test never spends credits. It exercises the real
FastAPI app, the real worker threads, the real SQLite store and the real checks.
"""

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
    invoice_no="INV-77",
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


def upload(client, content: bytes, name: str, key: str | None = None):
    headers = {"Idempotency-Key": key} if key else {}
    return client.post(
        "/api/invoices",
        files={"file": (name, content, "application/pdf")},
        headers=headers,
    )


def wait_done(client, invoice_id: int) -> dict:
    for _ in range(200):
        rec = client.get(f"/api/invoices/{invoice_id}").json()
        if rec["status"] != "processing":
            return rec
        time.sleep(0.05)
    raise AssertionError(f"invoice {invoice_id} stayed processing")


def test_queue_idempotency_duplicates_and_resolution(client):
    first = upload(client, b"first invoice bytes", "first.pdf", key="same-request")
    assert first.status_code == 202
    assert first.json()["status"] == "processing"
    one = wait_done(client, first.json()["id"])
    assert one["status"] == "ready"

    replay = upload(client, b"different bytes", "replay.pdf", key="same-request")
    assert replay.json()["id"] == one["id"]
    assert len(client.get("/api/invoices").json()) == 1

    second = upload(client, b"second invoice bytes", "second.pdf")
    two = wait_done(client, second.json()["id"])
    assert two["status"] == "blocked"
    assert two["duplicate_of"] == one["id"]
    assert any(c["id"] == "duplicates" and c["level"] == "fail" for c in two["checks"])

    first_after = client.get(f"/api/invoices/{one['id']}").json()
    assert first_after["validation_state"] == "blocked"
    open_pairs = [p for p in two["duplicate_pairs"] if p["status"] == "open"]
    assert open_pairs

    blocked_approval = client.post(
        f"/api/invoices/{one['id']}/decision", json={"decision": "approved"}
    )
    assert blocked_approval.status_code == 409

    resolved = client.post(
        f"/api/duplicates/{open_pairs[0]['id']}/resolve",
        json={"action": "keep_a", "reason": "first upload is canonical"},
    )
    assert resolved.status_code == 200
    assert resolved.json()["pair"]["status"] == "resolved_keep_a"

    first_after = client.get(f"/api/invoices/{one['id']}").json()
    assert first_after["validation_state"] == "ready"
    approved = client.post(
        f"/api/invoices/{one['id']}/decision", json={"decision": "approved"}
    )
    assert approved.json()["decision"]["decision"] == "approved"

    again = client.post(
        f"/api/invoices/{one['id']}/decision", json={"decision": "approved"}
    )
    assert again.status_code == 409

    edit = client.patch(f"/api/invoices/{one['id']}", json={"fields": {"total": 121}})
    assert edit.status_code == 409

    no_reason = client.post(
        f"/api/invoices/{two['id']}/decision", json={"decision": "rejected"}
    )
    assert no_reason.status_code == 422

    marked_duplicate = client.post(
        f"/api/invoices/{two['id']}/decision",
        json={"decision": "approved", "override": True, "reason": "checked by hand"},
    )
    assert marked_duplicate.status_code == 409


def test_warning_approval_requires_a_reason(tmp_path, monkeypatch):
    old = FAKE.model_copy(update={"invoice_date": TODAY - timedelta(days=500)})
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    store._initialized = False
    monkeypatch.setattr(worker_mod, "read_invoice", lambda *a, **k: old)
    with TestClient(app) as client:
        created = upload(client, b"warning invoice bytes", "warning.pdf")
        rec = wait_done(client, created.json()["id"])
        assert rec["validation_state"] == "warning"

        without = client.post(
            f"/api/invoices/{rec['id']}/decision", json={"decision": "approved"}
        )
        assert without.status_code == 422

        with_reason = client.post(
            f"/api/invoices/{rec['id']}/decision",
            json={"decision": "approved", "reason": "Old invoice, checked"},
        )
        assert with_reason.status_code == 200
        assert with_reason.json()["decision_state"] == "approved"

        no_reason = client.post(
            f"/api/invoices/{rec['id']}/decision/reopen", json={}
        )
        assert no_reason.status_code == 422

        reopened = client.post(
            f"/api/invoices/{rec['id']}/decision/reopen",
            json={"reason": "Approved by mistake"},
        )
        assert reopened.status_code == 200
        body = reopened.json()
        assert body["decision_state"] == "pending"
        assert body["decision"] is None
        assert any(e.get("field") == "decision" and e.get("to") == "pending" for e in body["edits"])


def test_approval_blocked_after_a_new_duplicate_appears(client):
    first = upload(client, b"before duplicate", "before.pdf")
    one = wait_done(client, first.json()["id"])
    assert one["validation_state"] == "ready"

    second = upload(client, b"after duplicate", "after.pdf")
    wait_done(client, second.json()["id"])

    blocked = client.post(
        f"/api/invoices/{one['id']}/decision", json={"decision": "approved"}
    )
    assert blocked.status_code == 409
    assert "duplicate" in blocked.text.lower()
