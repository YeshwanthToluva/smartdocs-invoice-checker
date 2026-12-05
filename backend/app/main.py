"""SmartDocs invoice checker API."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import store, worker
from app.accounting import normalize_accounting
from app.compare import compare_invoices
from app import chat, duplicates, organization
from app.extract.document_count import invoice_count_from_pdf
from app.config import settings
from app.pipeline import run_checks, serialise

MAX_BYTES = 10 * 1024 * 1024
ALLOWED_TYPES = {
    "application/pdf": ".pdf",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
}
SAFE_MEDIA = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg"}


@asynccontextmanager
async def lifespan(_: FastAPI):
    worker.start()
    try:
        organization.recompute_all()
    except Exception:  # noqa: BLE001 - startup must still serve invoices
        pass
    try:
        yield
    finally:
        worker.stop()


app = FastAPI(title="SmartDocs Invoice Checker", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
)


class PatchBody(BaseModel):
    fields: dict = {}
    note: str = ""


class DecisionBody(BaseModel):
    decision: str
    reason: str = ""
    override: bool = False


class ReopenDecisionBody(BaseModel):
    reason: str = ""


class DuplicateResolveBody(BaseModel):
    action: str
    reason: str = ""
    resolved_by: str | None = None


class SupplierAssignBody(BaseModel):
    supplier_id: int | None = None
    vendor_name: str | None = None
    reason: str = ""
    actor: str | None = None


class ChatHistoryItem(BaseModel):
    role: str
    content: str


class ChatBody(BaseModel):
    message: str
    history: list[ChatHistoryItem] = []


def _store_file(data: bytes, name: str) -> tuple[str, Path]:
    file_hash = hashlib.sha256(data).hexdigest()
    data_dir = Path(settings.DATA_DIR)
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / f"{file_hash}_{name}"
    path.write_bytes(data)
    return file_hash, path


async def _validated_upload(file: UploadFile):
    name = Path(file.filename or "upload").name
    ctype = (file.content_type or "").lower()
    suffix = Path(name).suffix.lower()
    if ctype not in ALLOWED_TYPES and suffix not in SAFE_MEDIA:
        return None, {"filename": name, "error": "Unsupported type. Use PDF, PNG or JPG."}
    data = await file.read()
    if not data:
        return None, {"filename": name, "error": "File is empty."}
    if len(data) > MAX_BYTES:
        return None, {"filename": name, "error": "File is larger than 10 MB."}
    return (name, data, ctype or "application/octet-stream"), None


def _batch_counts(documents: list[dict]) -> dict:
    def count(predicate):
        return sum(1 for doc in documents if predicate(doc))

    return {
        "uploaded": len(documents),
        "queued": count(lambda d: d["processing_state"] == "queued"),
        "processing": count(lambda d: d["processing_state"] == "processing"),
        "completed": count(lambda d: d["processing_state"] == "completed"),
        "failed": count(lambda d: d["processing_state"] == "failed"),
        "ready": count(lambda d: d["validation_state"] == "ready"),
        "needs_review": count(lambda d: d["validation_state"] == "warning"),
        "blocked": count(lambda d: d["validation_state"] == "blocked"),
        "approved": count(lambda d: d["decision_state"] in ("approved", "overridden")),
        "rejected": count(lambda d: d["decision_state"] == "rejected"),
        "pending_decision": count(lambda d: d["decision_state"] == "pending"),
    }


def _batch_payload(batch: dict) -> dict:
    documents = store.batch_invoices(batch["id"])
    return {**batch, "counts": _batch_counts(documents), "documents": documents}


def _queue(name: str, data: bytes, idempotency_key: str | None):
    if idempotency_key:
        existing = store.job_for_key(idempotency_key)
        if existing:
            return store.get(existing["invoice_id"])
    file_hash, _ = _store_file(data, name)
    try:
        rec, _job_id = store.create_pending(name, file_hash, idempotency_key)
    except sqlite3.IntegrityError:
        # Another request won the same idempotency key between the read above
        # and the insert. Return the winner instead of failing the upload.
        existing = store.job_for_key(idempotency_key or "")
        if not existing:
            raise
        return store.get(existing["invoice_id"])
    worker.wake()
    return rec


@app.post("/api/batches", status_code=202)
async def create_batch_upload(
    files: list[UploadFile] = File(...), creator: str | None = Form(None)
):
    if not files:
        raise HTTPException(400, "Choose at least one file.")
    if len(files) > settings.MAX_BATCH_FILES:
        raise HTTPException(
            413, f"A batch can contain at most {settings.MAX_BATCH_FILES} files."
        )
    valid = []
    errors = []
    for file in files:
        payload, error = await _validated_upload(file)
        if error:
            errors.append(error)
        else:
            valid.append(payload)
    if not valid:
        raise HTTPException(
            422, detail={"message": "No valid files in this batch.", "errors": errors}
        )
    batch = store.create_batch(creator or None, len(valid))
    documents = []
    for name, data, ctype in valid:
        file_hash, _ = _store_file(data, name)
        rec, _job_id = store.create_pending(name, file_hash, None, batch["id"])
        documents.append(rec)
    worker.wake()
    return {
        "id": batch["id"],
        "created_at": batch["created_at"],
        "document_count": batch["document_count"],
        "creator": batch["creator"],
        "documents": documents,
        "errors": errors,
    }


@app.get("/api/batches")
def list_batches():
    return [_batch_payload(batch) for batch in store.list_batches()]


@app.get("/api/batches/{batch_id}")
def get_batch(batch_id: int):
    batch = store.get_batch(batch_id)
    if not batch:
        raise HTTPException(404, "Batch not found")
    return _batch_payload(batch)


@app.post("/api/invoices", status_code=202)
async def upload(request: Request, file: UploadFile = File(...)):
    name = Path(file.filename or "upload").name
    ctype = (file.content_type or "").lower()
    suffix = Path(name).suffix.lower()
    if ctype not in ALLOWED_TYPES and suffix not in SAFE_MEDIA:
        raise HTTPException(415, "Only PDF, PNG and JPG files are accepted.")
    data = await file.read()
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "That file is larger than 10 MB.")
    if not data:
        raise HTTPException(400, "That file is empty.")
    key = request.headers.get("Idempotency-Key")
    return _queue(name, data, key)


@app.get("/api/invoices")
def list_invoices():
    return store.list_all()


@app.get("/api/invoices/{invoice_id}")
def get_invoice(invoice_id: int):
    rec = store.get(invoice_id)
    if not rec:
        raise HTTPException(404, "Not found")
    return rec


@app.get("/api/invoices/{invoice_id}/file")
def get_file(invoice_id: int):
    rec = store.get(invoice_id)
    if not rec:
        raise HTTPException(404, "Not found")
    data_dir = Path(settings.DATA_DIR)
    matches = sorted(data_dir.glob(f"{rec['file_hash']}_*"))
    if not matches:
        raise HTTPException(404, "File not stored")
    media = SAFE_MEDIA.get(matches[0].suffix.lower(), "application/octet-stream")
    return FileResponse(str(matches[0]), media_type=media)


@app.get("/api/invoices/{invoice_id}/preview")
def get_preview(invoice_id: int, page: int = 1):
    """Render one page as an image so the UI has no native PDF viewer chrome."""
    rec = store.get(invoice_id)
    if not rec:
        raise HTTPException(404, "Not found")
    data_dir = Path(settings.DATA_DIR)
    matches = sorted(data_dir.glob(f"{rec['file_hash']}_*"))
    if not matches:
        raise HTTPException(404, "File not stored")
    path = matches[0]
    suffix = path.suffix.lower()
    if suffix != ".pdf":
        return FileResponse(
            str(path), media_type=SAFE_MEDIA.get(suffix, "application/octet-stream")
        )
    page = max(1, min(int(page), 20))
    cache = data_dir / f"{rec['file_hash']}_preview_p{page}.png"
    if not cache.exists():
        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp) / "page"
            proc = subprocess.run(
                [
                    "pdftoppm", "-png", "-r", "140",
                    "-f", str(page), "-l", str(page), "-singlefile",
                    str(path), str(prefix),
                ],
                capture_output=True,
                timeout=60,
                check=False,
            )
            out = Path(str(prefix) + ".png")
            if proc.returncode != 0 or not out.exists():
                raise HTTPException(500, "Could not render that page for preview.")
            cache.write_bytes(out.read_bytes())
    return FileResponse(
        str(cache), media_type="image/png", headers={"Cache-Control": "private, max-age=3600"}
    )


@app.get("/api/invoices/{invoice_id}/chat")
def get_invoice_chat(invoice_id: int):
    if not store.get(invoice_id):
        raise HTTPException(404, "Invoice not found")
    return {"messages": store.chat_history(invoice_id)}


@app.delete("/api/invoices/{invoice_id}/chat")
def delete_invoice_chat(invoice_id: int):
    if not store.get(invoice_id):
        raise HTTPException(404, "Invoice not found")
    return {"deleted": store.clear_chat(invoice_id)}


@app.post("/api/invoices/{invoice_id}/chat")
async def invoice_chat(invoice_id: int, body: ChatBody):
    rec = store.get(invoice_id)
    if not rec:
        raise HTTPException(404, "Invoice not found")
    if rec["processing_state"] in ("queued", "processing"):
        raise HTTPException(409, "This invoice is still being read.")
    message = body.message.strip()[:4000]
    if not message:
        raise HTTPException(422, "Ask a question first.")
    if not settings.GATEWAY_API_KEY or not settings.GATEWAY_BASE_URL or not settings.CHAT_MODEL:
        raise HTTPException(503, "AI chat is not configured on this server.")

    # The stored transcript is the source of truth. The client can send history
    # for compatibility, but it is not trusted or duplicated.
    history = [
        {"role": row["role"], "content": row["content"]}
        for row in store.chat_history(invoice_id, limit=12)
    ]
    store.add_chat_message(invoice_id, "user", message)

    async def events():
        chunks = []
        try:
            async for payload in chat.stream_completion(invoice_id, message, history):
                try:
                    data = json.loads(payload)
                    if data.get("delta"):
                        chunks.append(data["delta"])
                except ValueError:
                    pass
                yield f"data: {payload}\n\n"
        finally:
            if chunks:
                store.add_chat_message(
                    invoice_id, "assistant", "".join(chunks), settings.CHAT_MODEL
                )
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/organization/overview")
def organization_overview():
    counts = store.organization_counts()
    suppliers = store.suppliers_all()[:5]
    templates = store.templates_all()[:5]
    unassigned = [
        {
            "id": r["id"],
            "filename": r["filename"],
            "vendor": r["extraction"].get("vendor"),
            "invoice_no": r["extraction"].get("invoice_no"),
            "total": r["extraction"].get("total"),
            "currency": r["extraction"].get("currency"),
        }
        for r in store.completed_invoices()
        if not r.get("supplier_id")
    ][:10]
    return {
        "counts": counts,
        "suppliers": suppliers,
        "templates": templates,
        "unassigned": unassigned,
    }


@app.get("/api/suppliers")
def list_suppliers():
    return store.suppliers_all()


@app.get("/api/suppliers/{supplier_id}")
def get_supplier(supplier_id: int):
    supplier = store.supplier_get(supplier_id)
    if not supplier:
        raise HTTPException(404, "Supplier not found")
    invoices = store.supplier_invoices(supplier_id)
    templates = {}
    for invoice in invoices:
        if invoice.get("template_id"):
            templates[invoice["template_id"]] = store.template_get(invoice["template_id"])
    return {
        "supplier": supplier,
        "invoices": invoices,
        "templates": [t for t in templates.values() if t],
    }


@app.get("/api/templates")
def list_templates():
    return store.templates_all()


@app.get("/api/templates/{template_id}")
def get_template(template_id: int):
    template = store.template_get(template_id)
    if not template:
        raise HTTPException(404, "Template not found")
    return {
        "template": template,
        "invoices": store.template_invoices(template_id),
        "suppliers": store.template_suppliers(template_id),
    }


@app.get("/api/invoices/{invoice_id}/organization")
def invoice_organization(invoice_id: int):
    rec = store.get(invoice_id)
    if not rec:
        raise HTTPException(404, "Invoice not found")
    supplier = store.supplier_get(rec["supplier_id"]) if rec["supplier_id"] else None
    template = store.template_get(rec["template_id"]) if rec["template_id"] else None
    return {
        "invoice_id": invoice_id,
        "supplier": supplier,
        "template": template,
        "match_method": rec["supplier_match_method"],
        "confidence": rec["supplier_confidence"],
        "confirmed": rec["supplier_confirmed"],
        "layout_fingerprint": rec["layout_fingerprint"],
        "events": store.organization_events(invoice_id),
    }


@app.post("/api/invoices/{invoice_id}/supplier")
def assign_supplier(invoice_id: int, body: SupplierAssignBody):
    rec = store.get(invoice_id)
    if not rec:
        raise HTTPException(404, "Invoice not found")
    if rec["processing_state"] in ("queued", "processing"):
        raise HTTPException(409, "This invoice is still being read.")
    extraction = rec.get("extraction") or {}
    supplier = None
    event = "supplier_confirmed"
    if body.supplier_id is not None:
        supplier = store.supplier_get(body.supplier_id)
        if not supplier:
            raise HTTPException(404, "Supplier not found")
        event = (
            "supplier_confirmed"
            if rec.get("supplier_id") == body.supplier_id and not rec.get("supplier_confirmed")
            else "supplier_corrected"
        )
    elif body.vendor_name and body.vendor_name.strip():
        name = body.vendor_name.strip()
        normalized = organization.normalized_supplier_name(name)
        tax = organization.normalize_tax_id(extraction.get("supplier_vat_no"))
        candidates = store.suppliers_all()
        supplier = next(
            (s for s in candidates if tax and s.get("tax_id") == tax), None
        ) or next(
            (s for s in candidates if s.get("normalized_name") == normalized), None
        )
        if not supplier:
            supplier = store.supplier_create(name, normalized, tax or None)
        event = "supplier_corrected"
    elif rec.get("supplier_id"):
        supplier = store.supplier_get(rec["supplier_id"])
        if not supplier:
            raise HTTPException(409, "There is no current supplier to confirm.")
    else:
        raise HTTPException(422, "Choose a supplier or provide a vendor name.")

    store.set_invoice_organization(
        invoice_id,
        supplier["id"],
        "manual",
        1.0,
        rec["template_id"],
        rec["layout_fingerprint"],
        confirmed=True,
    )
    store.add_organization_event(
        invoice_id, event, supplier["id"], rec["template_id"], body.reason, body.actor
    )
    return invoice_organization(invoice_id)


@app.post("/api/organization/recompute")
def recompute_organization():
    count = organization.recompute_all()
    return {"recomputed": count, "counts": store.organization_counts()}


@app.get("/api/duplicates/{pair_id}/events")
def duplicate_pair_events(pair_id: int):
    pair = store.get_duplicate_pair(pair_id)
    if not pair:
        raise HTTPException(404, "Duplicate pair not found")
    return {"pair": pair, "events": store.pair_events(pair_id)}


@app.get("/api/compare")
def compare(left_id: int, right_id: int):
    left = store.get(left_id)
    right = store.get(right_id)
    if not left or not right:
        raise HTTPException(404, "One or both invoices were not found")
    return compare_invoices(left, right)


@app.get("/api/health")
def health():
    from app.extract import gateway, gemini

    return {
        "ok": True,
        "engines": {
            "gateway": gateway.available(),
            "gemini": gemini.available(),
            "local": True,
        },
        "queue": store.queue_counts(),
        "workers": settings.WORKER_COUNT,
        "max_batch_files": settings.MAX_BATCH_FILES,
        "model": settings.GATEWAY_MODEL if gateway.available() else "local-ocr",
        "chat": bool(settings.GATEWAY_API_KEY and settings.GATEWAY_BASE_URL and settings.CHAT_MODEL),
    }


@app.get("/api/metrics")
def metrics():
    rows = store.list_all()
    by_status: dict[str, int] = {}
    by_engine: dict[str, int] = {}
    for r in rows:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1
        engine = (r.get("extraction") or {}).get("engine") or "none"
        by_engine[engine] = by_engine.get(engine, 0) + 1
    decided = sum(1 for r in rows if r.get("decision_state") != "pending")
    batches = store.list_batches()
    return {
        "invoices": len(rows),
        "batches": len(batches),
        "batch_documents": sum(batch["document_count"] for batch in batches),
        "by_status": by_status,
        "by_engine": by_engine,
        "decided": decided,
        "queue": store.queue_counts(),
    }


@app.get("/api/samples")
def list_samples():
    here = Path(__file__).resolve()
    cands = [r / "samples" for r in (here.parents[2], Path("/srv"))]
    folder = next((p for p in cands if p.is_dir()), None)
    if folder is None:
        return []
    return [
        {"name": p.name, "bytes": p.stat().st_size}
        for p in sorted(folder.iterdir())
        if p.suffix.lower() in (".pdf", ".png", ".jpg", ".jpeg")
    ]


@app.post("/api/invoices/sample", status_code=202)
def upload_sample(body: dict | None = None):
    name = str((body or {}).get("name", "clean.pdf"))
    if "/" in name or ".." in name:
        raise HTTPException(400, "bad sample name")
    here = Path(__file__).resolve()
    roots = (here.parents[2], Path("/srv"))
    cand = next(
        (r / "samples" / name for r in roots if (r / "samples" / name).is_file()), None
    )
    if cand is None:
        raise HTTPException(404, f"Sample {name} not found")
    return _queue(name, cand.read_bytes(), None)


@app.patch("/api/invoices/{invoice_id}")
def patch_invoice(invoice_id: int, body: PatchBody):
    rec = store.get(invoice_id)
    if not rec:
        raise HTTPException(404, "Not found")
    if rec["processing_state"] in ("queued", "processing"):
        raise HTTPException(409, "This invoice is still being read.")
    if rec["decision_state"] != "pending":
        raise HTTPException(409, "This invoice has already been decided.")
    ex = dict(rec["extraction"])
    edits = list(rec["edits"])
    numeric = {"subtotal", "vat_amount", "total"}
    for k, v in body.fields.items():
        if k not in ex or k == "duplicate_of":
            continue
        if k in numeric and v not in (None, ""):
            try:
                v = float(str(v).replace("£", "").replace(",", "").strip())
            except ValueError:
                pass
        if ex.get(k) != v:
            edits.append({"field": k, "from": ex.get(k), "to": v, "note": body.note})
        ex[k] = v
    ex = normalize_accounting(ex)
    with store.DUPLICATE_LOCK:
        results, status = run_checks({**ex, "file_hash": rec["file_hash"]}, invoice_id)
        store.update(invoice_id, status, ex, results, edits, rec["decision"])
    duplicates.reconcile_invoice(invoice_id)
    organization.ensure_invoice(invoice_id)
    return store.get(invoice_id)


@app.post("/api/invoices/{invoice_id}/re-read", status_code=202)
def re_read_invoice(invoice_id: int):
    """Queue the stored file for a fresh extraction, no duplicate row created."""
    rec = store.get(invoice_id)
    if not rec:
        raise HTTPException(404, "Not found")
    if rec["processing_state"] in ("queued", "processing"):
        raise HTTPException(409, "This invoice is already being read.")
    if rec["decision_state"] != "pending":
        raise HTTPException(409, "This invoice has already been decided.")
    store.enqueue_existing(invoice_id)
    worker.wake()
    return store.get(invoice_id)


@app.post("/api/invoices/{invoice_id}/recheck")
def recheck_invoice(invoice_id: int):
    """Re-run deterministic checks on the stored extraction, no model call."""
    rec = store.get(invoice_id)
    if not rec:
        raise HTTPException(404, "Not found")
    if rec["processing_state"] in ("queued", "processing"):
        raise HTTPException(409, "This invoice is still being read.")
    if rec["decision_state"] != "pending":
        raise HTTPException(409, "This invoice has already been decided.")
    ex = dict(rec["extraction"])
    stored = sorted(Path(settings.DATA_DIR).glob(f"{rec['file_hash']}_*"))
    if stored and stored[0].suffix.lower() == ".pdf":
        count = invoice_count_from_pdf(stored[0])
        if count:
            ex["document_count"] = count
            ex["multiple_invoices"] = count > 1
    ex = normalize_accounting(ex)
    with store.DUPLICATE_LOCK:
        results, status = run_checks({**ex, "file_hash": rec["file_hash"]}, invoice_id)
        store.update(invoice_id, status, ex, results, rec["edits"], rec["decision"])
    duplicates.reconcile_invoice(invoice_id)
    organization.ensure_invoice(invoice_id)
    return store.get(invoice_id)


@app.post("/api/invoices/{invoice_id}/decision")
def decide(invoice_id: int, body: DecisionBody):
    if body.decision not in ("approved", "rejected"):
        raise HTTPException(400, "decision must be approved or rejected")
    if body.decision == "rejected" and not body.reason.strip():
        raise HTTPException(422, "Rejecting needs a reason.")

    with store.DUPLICATE_LOCK:
        rec = store.get(invoice_id)
        if not rec:
            raise HTTPException(404, "Not found")
        if rec["processing_state"] in ("queued", "processing"):
            raise HTTPException(409, "This invoice is still being read.")
        if rec["decision_state"] != "pending":
            raise HTTPException(409, "This invoice has already been decided.")

        if body.decision == "approved":
            if rec.get("batch_id"):
                batch = store.get_batch(rec["batch_id"])
                if store.batch_active_jobs(rec["batch_id"]) > 0:
                    raise HTTPException(
                        409, "The batch is still processing. Wait for duplicate reconciliation."
                    )
                if not batch.get("reconciled_at"):
                    duplicates.reconcile_batch(rec["batch_id"])
            duplicates.reconcile_invoice(invoice_id)
            rec = store.get(invoice_id)
            open_pairs = store.open_duplicate_pairs(invoice_id)
            if open_pairs:
                ids = ", ".join(f"#{p['id']}" for p in open_pairs)
                raise HTTPException(
                    409,
                    f"Unresolved duplicate pair(s) {ids}. Resolve the duplicate before approval.",
                )
            marked = any(
                p["status"] in ("resolved_keep_a", "resolved_keep_b")
                and p.get("canonical_id") != invoice_id
                for p in store.duplicate_pairs_for(invoice_id)
            )
            if marked:
                raise HTTPException(
                    409, "This invoice is marked as a duplicate and cannot be approved."
                )
            if rec["validation_state"] == "blocked":
                if not (body.override and body.reason.strip()):
                    raise HTTPException(422, "Blocked invoice needs override=true with a reason.")
            if rec["validation_state"] == "warning" and not body.reason.strip():
                raise HTTPException(422, "Approving an invoice with warnings needs a reason.")

        decision = {
            "decision": body.decision,
            "reason": body.reason,
            "override": body.override,
        }
        try:
            store.apply_decision(
                invoice_id,
                rec["status"],
                rec["extraction"],
                rec["checks"],
                rec["edits"],
                decision,
            )
        except store.DecisionConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        return store.get(invoice_id)


@app.post("/api/invoices/{invoice_id}/decision/reopen")
def reopen_decision(invoice_id: int, body: ReopenDecisionBody):
    if not body.reason.strip():
        raise HTTPException(422, "Reopening a decision needs a reason.")
    rec = store.get(invoice_id)
    if not rec:
        raise HTTPException(404, "Not found")
    if rec["decision_state"] == "pending":
        raise HTTPException(409, "This invoice is already pending.")
    try:
        updated = store.reopen_decision(invoice_id, body.reason.strip()[:500])
    except store.DecisionConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    duplicates.reconcile_invoice(invoice_id)
    return updated


@app.post("/api/duplicates/{pair_id}/resolve")
def resolve_duplicate(pair_id: int, body: DuplicateResolveBody):
    pair = store.get_duplicate_pair(pair_id)
    if not pair:
        raise HTTPException(404, "Duplicate pair not found")
    try:
        store.resolve_pair_atomic(pair_id, body.action, body.reason, body.resolved_by)
    except store.ResolutionConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    if body.action in ("keep_a", "keep_b", "reject_both", "reopen"):
        duplicates.reconcile_invoice(pair["invoice_a_id"])
        duplicates.reconcile_invoice(pair["invoice_b_id"])
    else:
        # Explicit supersede/close must not be undone by reconciliation.
        from app.duplicates import _rerun

        _rerun(pair["invoice_a_id"])
        _rerun(pair["invoice_b_id"])
    return {
        "pair": store.get_duplicate_pair(pair_id),
        "left": store.get(pair["invoice_a_id"]),
        "right": store.get(pair["invoice_b_id"]),
        "events": store.pair_events(pair_id),
    }


_here = Path(__file__).resolve()
dist = next(
    (
        p
        for p in (
            _here.parent.parent.parent / "frontend" / "dist",
            Path("/srv/frontend/dist"),
        )
        if p.is_dir()
    ),
    None,
)
if dist is not None:
    app.mount("/", StaticFiles(directory=str(dist), html=True), name="frontend")
    # ponytail: /api 404s could be swallowed by SPA fallback; APIs are defined above so only unknown paths fall through
else:

    @app.get("/")
    def root():
        return {"service": "smartdocs-invoice-checker", "status": "ok"}
