"""SmartDocs invoice checker API."""

from __future__ import annotations

import hashlib
import sqlite3
import subprocess
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import store, worker
from app.accounting import normalize_accounting
from app.compare import compare_invoices
from app import duplicates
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


class DuplicateResolveBody(BaseModel):
    action: str
    reason: str = ""
    resolved_by: str | None = None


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
        return store.update(invoice_id, status, ex, results, edits, rec["decision"])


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
        return store.update(
            invoice_id, status, ex, results, rec["edits"], rec["decision"]
        )


@app.post("/api/invoices/{invoice_id}/decision")
def decide(invoice_id: int, body: DecisionBody):
    if body.decision not in ("approved", "rejected"):
        raise HTTPException(400, "decision must be approved or rejected")
    if body.decision == "rejected" and not body.reason.strip():
        raise HTTPException(422, "Rejecting needs a reason.")
    rec = store.get(invoice_id)
    if not rec:
        raise HTTPException(404, "Not found")
    if rec["processing_state"] in ("queued", "processing"):
        raise HTTPException(409, "This invoice is still being read.")
    if rec["decision_state"] != "pending":
        raise HTTPException(409, "This invoice has already been decided.")

    with store.DUPLICATE_LOCK:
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
        if body.decision == "approved" and rec["validation_state"] == "blocked":
            if not (body.override and body.reason.strip()):
                raise HTTPException(422, "Blocked invoice needs override=true with a reason.")
        if (
            body.decision == "approved"
            and rec["validation_state"] == "warning"
            and not body.reason.strip()
        ):
            raise HTTPException(422, "Approving an invoice with warnings needs a reason.")
        decision = {
            "decision": body.decision,
            "reason": body.reason,
            "override": body.override,
        }
        return store.update(
            invoice_id,
            rec["status"],
            rec["extraction"],
            rec["checks"],
            rec["edits"],
            decision,
        )


@app.post("/api/duplicates/{pair_id}/resolve")
def resolve_duplicate(pair_id: int, body: DuplicateResolveBody):
    pair = store.get_duplicate_pair(pair_id)
    if not pair:
        raise HTTPException(404, "Duplicate pair not found")
    if pair["status"] != "open":
        raise HTTPException(409, "This duplicate pair is already resolved")
    action = body.action
    if action not in ("keep_a", "keep_b", "reject_both", "leave_open"):
        raise HTTPException(400, "action must be keep_a, keep_b, reject_both or leave_open")
    a = store.get(pair["invoice_a_id"])
    b = store.get(pair["invoice_b_id"])
    if not a or not b:
        raise HTTPException(404, "One of the invoices is missing")
    with store.DUPLICATE_LOCK:
        if action == "leave_open":
            return {"pair": pair, "left": a, "right": b}
        if action == "reject_both":
            if not body.reason.strip():
                raise HTTPException(422, "Rejecting both needs a reason.")
            if a["decision_state"] != "pending" or b["decision_state"] != "pending":
                raise HTTPException(
                    409, "A decision is already recorded. This pair needs manual remediation."
                )
            resolved = store.resolve_duplicate_pair(
                pair_id, "rejected_both", None, body.reason, body.resolved_by
            )
            decision = {"decision": "rejected", "reason": body.reason, "override": False}
            left = store.update(
                a["id"], a["status"], a["extraction"], a["checks"], a["edits"], decision
            )
            right = store.update(
                b["id"], b["status"], b["extraction"], b["checks"], b["edits"], decision
            )
            return {"pair": resolved, "left": left, "right": right}
        status, canonical, duplicate = (
            ("resolved_keep_a", a, b) if action == "keep_a" else ("resolved_keep_b", b, a)
        )
        if duplicate["decision_state"] != "pending":
            raise HTTPException(
                409, "The duplicate side already has a recorded decision. Use manual remediation."
            )
        resolved = store.resolve_duplicate_pair(
            pair_id, status, canonical["id"], body.reason, body.resolved_by
        )
        duplicates.reconcile_invoice(canonical["id"])
        duplicates.reconcile_invoice(duplicate["id"])
        return {
            "pair": resolved,
            "left": store.get(a["id"]),
            "right": store.get(b["id"]),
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
