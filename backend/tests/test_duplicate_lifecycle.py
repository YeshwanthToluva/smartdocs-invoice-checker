from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import app.store as store_module
import app.worker as worker_mod
from app import store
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
        if rec["processing_state"] not in ("queued", "processing"):
            return rec
        time.sleep(0.05)
    raise AssertionError(f"invoice {invoice_id} stayed processing")


def wait_batch(client, batch_id: int) -> dict:
    for _ in range(200):
        batch = client.get(f"/api/batches/{batch_id}").json()
        if batch.get("reconciled_at"):
            return batch
        time.sleep(0.05)
    raise AssertionError(f"batch {batch_id} never reconciled")


def upload(client, name: bytes | str, content: bytes | None = None, batch=False):
    if content is None:
        content = name.encode()
    if batch:
        body = client.post(
            "/api/batches", files=[("files", (name, content, "application/pdf"))]
        ).json()
        wait_done(client, body["documents"][0]["id"])
        wait_batch(client, body["id"])
        return body["documents"][0]["id"]
    rec = client.post(
        "/api/invoices", files={"file": (name, content, "application/pdf")}
    ).json()
    return wait_done(client, rec["id"])["id"]


def open_pair(client, first: int, second: int | None = None) -> dict:
    rec = client.get(f"/api/invoices/{first}").json()
    for pair in rec["duplicate_pairs"]:
        if pair["status"] != "open":
            continue
        if second is None or pair["other"]["id"] == second:
            return pair
    raise AssertionError(f"no open pair for invoice {first}")


def resolve(client, pair_id, action, reason=""):
    return client.post(
        f"/api/duplicates/{pair_id}/resolve",
        json={"action": action, "reason": reason},
    )


def make_pair(client) -> tuple[int, int, dict]:
    a = upload(client, "a.pdf", b"pair a")
    b = upload(client, "b.pdf", b"pair b")
    return a, b, open_pair(client, a, b)


def test_concurrent_resolutions_are_atomic(client):
    a, b, pair = make_pair(client)
    results = []

    def run(action):
        try:
            results.append(store.resolve_pair_atomic(pair["id"], action, "concurrent"))
        except store.ResolutionConflict as exc:
            results.append(exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(run, ["keep_a", "keep_b"]))

    assert sum(isinstance(r, Exception) for r in results) == 1
    current = store.get_duplicate_pair(pair["id"])["status"]
    assert current in ("resolved_keep_a", "resolved_keep_b")
    events = store.pair_events(pair["id"])
    assert sum(1 for e in events if e["event"] in ("resolved_keep_a", "resolved_keep_b")) == 1


def test_resolution_racing_with_approval_cannot_approve_duplicate(client):
    a, b, pair = make_pair(client)

    def resolve_keep_a():
        return store.resolve_pair_atomic(pair["id"], "keep_a", "keep a")

    def approve_b():
        rec = store.get(b)
        try:
            return store.apply_decision(
                b, rec["status"], rec["extraction"], rec["checks"], rec["edits"],
                {"decision": "approved", "reason": "", "override": True},
            )
        except store.DecisionConflict as exc:
            return exc

    with ThreadPoolExecutor(max_workers=2) as pool:
        resolve_result, approve_result = list(
            pool.map(lambda fn: fn(), [resolve_keep_a, approve_b])
        )
    assert isinstance(resolve_result, dict)
    assert isinstance(approve_result, store.DecisionConflict)
    assert store.get(b)["decision_state"] == "pending"


def test_resolution_racing_with_rejection_does_not_rewrite_rejection(client):
    a, b, pair = make_pair(client)

    def resolve_keep_a():
        return store.resolve_pair_atomic(pair["id"], "keep_a", "keep a")

    def reject_b():
        rec = store.get(b)
        return store.apply_decision(
            b, rec["status"], rec["extraction"], rec["checks"], rec["edits"],
            {"decision": "rejected", "reason": "rejected concurrently", "override": False},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda fn: fn(), [resolve_keep_a, reject_b]))
    assert store.get(b)["decision_state"] == "rejected"


def test_second_resolution_gets_conflict(client):
    a, b, pair = make_pair(client)
    assert resolve(client, pair["id"], "keep_a", "first").status_code == 200
    second = resolve(client, pair["id"], "keep_b", "second")
    assert second.status_code == 409


def test_conflicting_canonical_selection_across_three_invoices(client):
    body = client.post(
        "/api/batches",
        files=[
            ("files", ("one.pdf", b"three one", "application/pdf")),
            ("files", ("two.pdf", b"three two", "application/pdf")),
            ("files", ("three.pdf", b"three three", "application/pdf")),
        ],
    ).json()
    ids = [d["id"] for d in body["documents"]]
    wait_batch(client, body["id"])
    ab = open_pair(client, ids[0], ids[1])
    bc = open_pair(client, ids[1], ids[2])
    assert resolve(client, ab["id"], "keep_a", "A is canonical").status_code == 200
    conflict = resolve(client, bc["id"], "keep_a", "B is canonical")
    assert conflict.status_code == 409
    assert "marked duplicate" in conflict.text.lower() or "conflict" in conflict.text.lower()


def test_correcting_fuzzy_to_non_match_supersedes_pair(client, monkeypatch):
    def variant(_data, name, _ctype):
        return FAKE.model_copy(update={"invoice_no": "INV-A" if "a" in name else "INV-B"})

    monkeypatch.setattr(worker_mod, "read_invoice", variant)
    a = upload(client, "a.pdf", b"fuzzy a")
    b = upload(client, "b.pdf", b"fuzzy b")
    pair = open_pair(client, a, b)
    assert pair["kind"] == "fuzzy"
    patched = client.patch(f"/api/invoices/{b}", json={"fields": {"vendor": "Other Ltd"}})
    assert patched.status_code == 200
    pair_after = next(p for p in client.get(f"/api/invoices/{a}").json()["duplicate_pairs"] if p["id"] == pair["id"])
    assert pair_after["status"] == "superseded"


def test_correcting_fuzzy_to_hard_escalates_pair(client, monkeypatch):
    def variant(_data, name, _ctype):
        return FAKE.model_copy(update={"invoice_no": "INV-A" if "a" in name else "INV-B"})

    monkeypatch.setattr(worker_mod, "read_invoice", variant)
    a = upload(client, "a.pdf", b"fuzzy a")
    b = upload(client, "b.pdf", b"fuzzy b")
    pair = open_pair(client, a, b)
    patched = client.patch(f"/api/invoices/{b}", json={"fields": {"invoice_no": "INV-A"}})
    assert patched.status_code == 200
    pair_after = next(p for p in client.get(f"/api/invoices/{a}").json()["duplicate_pairs"] if p["id"] == pair["id"])
    assert pair_after["kind"] == "hard"
    assert pair_after["status"] == "open"


def test_reread_changing_identity_supersedes_pair(client, monkeypatch):
    a = upload(client, "keep.pdf", b"identity a")
    b = upload(client, "change.pdf", b"identity b")
    pair = open_pair(client, a, b)

    def changed(_data, name, _ctype):
        if "change" in name:
            return FAKE.model_copy(update={"vendor": "Other Vendor Ltd"})
        return FAKE

    monkeypatch.setattr(worker_mod, "read_invoice", changed)
    assert client.post(f"/api/invoices/{b}/re-read").status_code == 202
    wait_done(client, b)
    pair_after = next(p for p in client.get(f"/api/invoices/{a}").json()["duplicate_pairs"] if p["id"] == pair["id"])
    assert pair_after["status"] == "superseded"


def test_reopen_after_canonical_rejected(client):
    a, b, pair = make_pair(client)
    assert resolve(client, pair["id"], "keep_a", "A canonical").status_code == 200
    assert client.post(
        f"/api/invoices/{a}/decision", json={"decision": "rejected", "reason": "canonical rejected"}
    ).status_code == 200
    reopened = resolve(client, pair["id"], "reopen", "canonical no longer valid")
    assert reopened.status_code == 200
    assert reopened.json()["pair"]["status"] == "open"
    assert resolve(client, pair["id"], "keep_b", "B is now canonical").status_code == 200
    approved = client.post(
        f"/api/invoices/{b}/decision", json={"decision": "approved"}
    )
    assert approved.status_code == 200
    assert approved.json()["decision_state"] == "approved"
    assert client.get(f"/api/invoices/{a}").json()["decision_state"] == "rejected"


def test_close_pair_when_both_individually_rejected(client):
    a, b, pair = make_pair(client)
    for invoice_id in (a, b):
        assert client.post(
            f"/api/invoices/{invoice_id}/decision",
            json={"decision": "rejected", "reason": "rejected individually"},
        ).status_code == 200
    closed = resolve(client, pair["id"], "close", "both already rejected")
    assert closed.status_code == 200
    assert closed.json()["pair"]["status"] == "closed"
    assert client.get(f"/api/invoices/{a}").json()["decision_state"] == "rejected"
    assert client.get(f"/api/invoices/{b}").json()["decision_state"] == "rejected"


def test_legacy_approved_pair_can_be_closed_without_rewriting(client):
    a, b, pair = make_pair(client)
    for invoice_id in (a, b):
        rec = store.get(invoice_id)
        store.update(
            invoice_id, rec["status"], rec["extraction"], rec["checks"], rec["edits"],
            {"decision": "approved", "reason": "legacy approval", "override": False},
        )
    closed = resolve(client, pair["id"], "close", "legacy pair, decisions preserved")
    assert closed.status_code == 200
    assert closed.json()["pair"]["status"] == "closed"
    assert store.get(a)["decision_state"] == "approved"
    assert store.get(b)["decision_state"] == "approved"


def test_rollback_when_resolution_fails(client, monkeypatch):
    a, b, pair = make_pair(client)
    original = store_module._event

    def fail(*args, **kwargs):
        raise RuntimeError("forced failure")

    monkeypatch.setattr(store_module, "_event", fail)
    with pytest.raises(RuntimeError):
        store.resolve_pair_atomic(pair["id"], "reject_both", "should roll back")
    monkeypatch.setattr(store_module, "_event", original)
    assert store.get_duplicate_pair(pair["id"])["status"] == "open"
    assert store.get(a)["decision_state"] == "pending"
    assert store.get(b)["decision_state"] == "pending"


def test_separate_invoice_can_use_not_duplicate_after_other_approved(client):
    a = upload(client, "early.pdf", b"early invoice")
    approved = client.post(
        f"/api/invoices/{a}/decision", json={"decision": "approved"}
    )
    assert approved.status_code == 200
    b = upload(client, "later.pdf", b"later invoice")
    pair = open_pair(client, b, a)

    keep_b = resolve(client, pair["id"], "keep_b", "keep the pending invoice")
    assert keep_b.status_code == 409
    assert "already-approved" in keep_b.text

    not_duplicate = resolve(client, pair["id"], "supersede", "separate monthly bills")
    assert not_duplicate.status_code == 200
    assert not_duplicate.json()["pair"]["status"] == "manually_superseded"

    pending_approval = client.post(
        f"/api/invoices/{b}/decision", json={"decision": "approved"}
    )
    assert pending_approval.status_code == 200
    assert pending_approval.json()["decision_state"] == "approved"
    assert client.get(f"/api/invoices/{a}").json()["decision_state"] == "approved"
