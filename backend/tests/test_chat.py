from __future__ import annotations

import time
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import app.worker as worker_mod
from app import chat, store
from app.config import settings
from app.extract.invoice_schema import InvoiceExtraction
from app.main import app

TODAY = date.today()
FAKE = InvoiceExtraction(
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
    line_items=[{"description": "Paper", "qty": 1, "unit_price": 100.0, "amount": 100.0}],
)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    store._initialized = False
    monkeypatch.setattr(worker_mod, "read_invoice", lambda *a, **k: FAKE)
    with TestClient(app) as test_client:
        yield test_client


def wait_done(client, invoice_id):
    for _ in range(200):
        rec = client.get(f"/api/invoices/{invoice_id}").json()
        if rec["processing_state"] not in ("queued", "processing"):
            return rec
        time.sleep(0.05)
    raise AssertionError("invoice stayed processing")


def upload(client):
    rec = client.post(
        "/api/invoices", files={"file": ("a.pdf", b"a", "application/pdf")}
    ).json()
    return wait_done(client, rec["id"])


def test_context_includes_fields_checks_and_organization(client):
    rec = upload(client)
    context = chat.build_context(rec["id"])
    invoice = context["invoice"]
    assert invoice["vendor"] == "Acme Ltd"
    assert invoice["checks"]
    assert invoice["organization"]["supplier"]["display_name"] == "Acme Ltd"
    assert invoice["organization"]["template"] is not None


def test_chat_rejects_empty_and_missing(client):
    rec = upload(client)
    assert client.post(f"/api/invoices/{rec['id']}/chat", json={"message": ""}).status_code == 422
    assert client.post("/api/invoices/99999/chat", json={"message": "hi"}).status_code == 404


def test_chat_streams_sse_deltas(client, monkeypatch):
    rec = upload(client)

    async def fake_stream(invoice_id, message, history):
        assert invoice_id == rec["id"]
        assert "total" in message.lower()
        yield '{"delta": "The total is "}'
        yield '{"delta": "120.00 GBP."}'

    monkeypatch.setattr(chat, "stream_completion", fake_stream)
    response = client.post(
        f"/api/invoices/{rec['id']}/chat",
        json={"message": "What is the total?", "history": []},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert 'data: {"delta": "The total is "}' in response.text
    assert "data: [DONE]" in response.text

    history = client.get(f"/api/invoices/{rec['id']}/chat").json()["messages"]
    assert [(m["role"], m["content"]) for m in history] == [
        ("user", "What is the total?"),
        ("assistant", "The total is 120.00 GBP."),
    ]
    assert client.delete(f"/api/invoices/{rec['id']}/chat").json()["deleted"] == 2
    assert client.get(f"/api/invoices/{rec['id']}/chat").json()["messages"] == []


def test_chat_prompt_has_document_only_guardrail():
    assert "Only discuss" in chat.SYSTEM_PROMPT
    assert "Never approve" in chat.SYSTEM_PROMPT
    assert "Never invent" in chat.SYSTEM_PROMPT
