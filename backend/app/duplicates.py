"""Order-independent duplicate reconciliation and pair creation."""

from __future__ import annotations

from datetime import date

from app import store
from app.checks import normalise_invoice_no, normalise_vendor
from app.pipeline import run_checks

TOL = 0.02


def _date(value) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _match(left: dict, right: dict) -> tuple[str, str] | None:
    if left.get("file_hash") and left.get("file_hash") == right.get("file_hash"):
        return "hard", "Same file uploaded before."
    left_vendor = normalise_vendor(left.get("vendor") or "")
    right_vendor = normalise_vendor(right.get("vendor") or "")
    left_no = normalise_invoice_no(left.get("invoice_no"))
    right_no = normalise_invoice_no(right.get("invoice_no"))
    left_cur = str(left.get("currency") or "").upper()
    right_cur = str(right.get("currency") or "").upper()
    if left_cur and right_cur and left_cur != right_cur:
        return None
    if left_vendor and left_no and left_vendor == right_vendor and left_no == right_no:
        return "hard", "Same vendor and invoice number."
    if (
        left_vendor
        and left_vendor == right_vendor
        and left.get("total") is not None
        and right.get("total") is not None
        and abs(float(left["total"]) - float(right["total"])) <= TOL
        and left_no != right_no
    ):
        left_date = _date(left.get("invoice_date"))
        right_date = _date(right.get("invoice_date"))
        if left_date and right_date and abs((right_date - left_date).days) <= 30:
            return "fuzzy", "Same vendor and total within 30 days, different invoice number."
    return None


def _rerun(invoice_id: int) -> None:
    rec = store.get(invoice_id)
    if not rec or rec["processing_state"] != "completed":
        return
    ex = dict(rec["extraction"])
    ex["file_hash"] = rec["file_hash"]
    results, status = run_checks(ex, invoice_id)
    store.update(invoice_id, status, ex, results, rec["edits"], rec["decision"])


def _compare_against_all(invoice: dict, completed: list[dict]) -> set[int]:
    affected = {invoice["id"]}
    for other in completed:
        if other["id"] == invoice["id"]:
            continue
        matched = _match(invoice, other)
        if not matched:
            continue
        kind, reason = matched
        store.upsert_duplicate_pair(invoice["id"], other["id"], kind, reason)
        affected.add(other["id"])
    return affected


def _reconcile_one_locked(invoice_id: int) -> set[int]:
    rec = store.get(invoice_id)
    if not rec or rec["processing_state"] != "completed":
        return set()
    payload = {**rec["extraction"], "id": rec["id"], "file_hash": rec["file_hash"]}
    completed = store.completed_invoices()
    completed_ids = {other["id"] for other in completed}
    desired = {}
    for other in completed:
        if other["id"] == invoice_id:
            continue
        matched = _match(payload, other)
        if matched:
            desired[other["id"]] = matched

    affected = {invoice_id}
    handled = set()
    for pair in store.duplicate_pairs_for(invoice_id):
        other_id = pair["invoice_b_id"] if pair["invoice_a_id"] == invoice_id else pair["invoice_a_id"]
        handled.add(other_id)
        matched = desired.get(other_id)
        if not matched:
            if other_id not in completed_ids:
                # The other invoice is processing or failed. Do not erase a pair
                # while its evidence is temporarily unavailable.
                continue
            if pair["status"] in ("open", "resolved_keep_a", "resolved_keep_b", "rejected_both"):
                store.supersede_pair(
                    pair["id"], "No longer a duplicate after extraction changed"
                )
                affected.add(other_id)
            continue
        kind, reason = matched
        if pair["status"] == "open":
            if kind == "hard" and pair["kind"] != "hard":
                store.escalate_pair(pair["id"], "hard", reason)
                affected.add(other_id)
        elif pair["status"] in ("resolved_keep_a", "resolved_keep_b"):
            if kind == "hard" and pair["kind"] != "hard":
                store.escalate_pair(pair["id"], "hard", reason)
                affected.add(other_id)
        elif pair["status"] == "superseded":
            store.reactivate_pair(pair["id"], kind, reason)
            affected.add(other_id)

    for other_id, (kind, reason) in desired.items():
        if other_id in handled:
            continue
        store.upsert_duplicate_pair(invoice_id, other_id, kind, reason)
        affected.add(other_id)

    for other_id in affected:
        _rerun(other_id)
    return affected


def reconcile_invoice(invoice_id: int) -> None:
    with store.DUPLICATE_LOCK:
        _reconcile_one_locked(invoice_id)


def reconcile_batch(batch_id: int) -> None:
    with store.DUPLICATE_LOCK:
        for doc in store.batch_invoices(batch_id):
            if doc["processing_state"] == "completed":
                _reconcile_one_locked(doc["id"])
        store.set_batch_reconciled(batch_id)
