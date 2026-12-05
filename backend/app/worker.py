"""Durable, in-process job workers.

The queue lives in SQLite, so a job survives a restart. Swapping this loop for
Redis or Celery means replacing claim_next_job and the thread start; the
processing function and the API contract do not change.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from app import store
from app.config import settings
from app.extract import read_invoice
from app.extract.document_count import invoice_count_from_pdf
from app import duplicates, organization
from app.pipeline import run_checks, serialise

log = logging.getLogger("smartdocs.worker")

MEDIA = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg"}
_stop = threading.Event()
_wake = threading.Event()
_threads: list[threading.Thread] = []


def wake() -> None:
    _wake.set()


def start(count: int | None = None) -> None:
    _stop.clear()
    recovered = store.requeue_stale()
    if recovered:
        log.warning("Requeued %s stale job(s) from a previous run", recovered)
    n = max(1, count or settings.WORKER_COUNT)
    for i in range(n):
        thread = threading.Thread(target=_loop, name=f"invoice-worker-{i}", daemon=True)
        thread.start()
        _threads.append(thread)
    log.info("Started %s invoice worker(s)", n)


def stop() -> None:
    _stop.set()
    _wake.set()
    for thread in _threads:
        thread.join(timeout=5)
    _threads.clear()


def _loop() -> None:
    while not _stop.is_set():
        job = store.claim_next_job()
        if job is None:
            _wake.wait(timeout=0.5)
            _wake.clear()
            continue
        _process(job)


def _file_for(file_hash: str) -> Path | None:
    matches = sorted(Path(settings.DATA_DIR).glob(f"{file_hash}_*"))
    return matches[0] if matches else None


def _process(job: dict) -> None:
    invoice_id = job["invoice_id"]
    rec = store.get(invoice_id)
    if rec is None:
        store.finish_job(job["id"], "dead", "Invoice row disappeared.")
        return
    try:
        store.set_processing_state(invoice_id, "processing")
        path = _file_for(rec["file_hash"])
        if path is None:
            raise FileNotFoundError("Stored invoice file is missing.")
        suffix = path.suffix.lower()
        ex = read_invoice(
            path.read_bytes(),
            rec["filename"],
            MEDIA.get(suffix, "application/octet-stream"),
        )
        if suffix == ".pdf":
            count = invoice_count_from_pdf(path)
            if count and (ex.document_count is None or count > ex.document_count):
                ex.document_count = count
                ex.multiple_invoices = count > 1
        store.set_job_stage(job["id"], "checking")
        exd = serialise(ex.model_dump())
        exd["file_hash"] = rec["file_hash"]
        with store.DUPLICATE_LOCK:
            results, status = run_checks(exd, invoice_id)
            store.set_job_stage(job["id"], "preparing")
            store.set_invoice_result(invoice_id, status, exd, results)
        try:
            organization.ensure_invoice(invoice_id)
        except Exception:  # noqa: BLE001 - organization must not fail extraction
            log.exception("Organization update failed for invoice %s", invoice_id)
        duplicates.reconcile_invoice(invoice_id)
        store.finish_job(job["id"], "done")
        rec = store.get(invoice_id)
        if rec and rec.get("batch_id") and store.batch_active_jobs(rec["batch_id"]) == 0:
            duplicates.reconcile_batch(rec["batch_id"])
        log.info(
            "Invoice %s read by %s, status %s", invoice_id, exd.get("engine"), status
        )
    except Exception as exc:  # noqa: BLE001 - a bad file must not kill the worker
        log.exception("Invoice %s failed on attempt %s", invoice_id, job["attempts"])
        message = str(exc)[:300] or exc.__class__.__name__
        if job["attempts"] >= job["max_attempts"]:
            empty = {
                "engine": "none",
                "engine_note": "This invoice could not be processed. Enter the fields by hand.",
                "field_confidences": {},
                "line_items": [],
            }
            store.set_invoice_result(invoice_id, "blocked", empty, [], processing_state="failed")
            store.finish_job(job["id"], "dead", message)
            rec = store.get(invoice_id)
            if rec and rec.get("batch_id") and store.batch_active_jobs(rec["batch_id"]) == 0:
                duplicates.reconcile_batch(rec["batch_id"])
        else:
            store.set_processing_state(invoice_id, "queued")
            store.requeue_job(job["id"], message, delay_seconds=2 ** job["attempts"])
