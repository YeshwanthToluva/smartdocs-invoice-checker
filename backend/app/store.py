"""SQLite store: invoices, a durable job queue, and one duplicate lock."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from app.accounting import normalize_accounting
from app.config import settings

# Duplicate detection reads siblings then writes a verdict. Two workers can race
# on the same vendor/number, so the whole check-and-save is serialised. It is a
# single process, so a lock is the honest boundary; a multi-process deployment
# would move this to a unique key in the database.
DUPLICATE_LOCK = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    document_count INTEGER NOT NULL DEFAULT 0,
    creator TEXT,
    reconciled_at TEXT
);
CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    filename TEXT NOT NULL,
    file_hash TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'needs_review',
    extraction TEXT NOT NULL DEFAULT '{}',
    checks_json TEXT NOT NULL DEFAULT '[]',
    edits TEXT NOT NULL DEFAULT '[]',
    decision TEXT,
    processing_state TEXT NOT NULL DEFAULT 'completed',
    decision_state TEXT NOT NULL DEFAULT 'pending',
    batch_id INTEGER,
    supplier_id INTEGER,
    supplier_match_method TEXT,
    supplier_confidence REAL,
    supplier_confirmed INTEGER NOT NULL DEFAULT 0,
    template_id INTEGER,
    layout_fingerprint TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    error TEXT,
    stage TEXT NOT NULL DEFAULT 'queued',
    idempotency_key TEXT UNIQUE,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    started_at TEXT,
    finished_at TEXT,
    next_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_jobs_queue ON jobs(status, next_at, id);
CREATE TABLE IF NOT EXISTS suppliers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    display_name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    tax_id TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fingerprint TEXT NOT NULL UNIQUE,
    label TEXT NOT NULL,
    features_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS organization_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL,
    event TEXT NOT NULL,
    supplier_id INTEGER,
    template_id INTEGER,
    reason TEXT,
    actor TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_suppliers_norm ON suppliers(normalized_name);
CREATE INDEX IF NOT EXISTS idx_suppliers_tax ON suppliers(tax_id);
CREATE INDEX IF NOT EXISTS idx_org_events_invoice ON organization_events(invoice_id);
CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    model TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_chat_invoice ON chat_messages(invoice_id, id);
CREATE TABLE IF NOT EXISTS duplicate_pairs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_a_id INTEGER NOT NULL,
    invoice_b_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    reason TEXT NOT NULL DEFAULT '',
    canonical_id INTEGER,
    resolved_reason TEXT,
    resolved_by TEXT,
    resolved_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(invoice_a_id, invoice_b_id)
);
CREATE TABLE IF NOT EXISTS duplicate_pair_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pair_id INTEGER NOT NULL,
    event TEXT NOT NULL,
    from_status TEXT,
    to_status TEXT,
    canonical_id INTEGER,
    reason TEXT,
    actor TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_pair_events ON duplicate_pair_events(pair_id);
CREATE INDEX IF NOT EXISTS idx_invoices_hash ON invoices(file_hash);
CREATE INDEX IF NOT EXISTS idx_invoices_created ON invoices(created_at);
"""


_initialized = False
_init_lock = threading.Lock()


def _db() -> sqlite3.Connection:
    global _initialized
    Path(settings.DATA_DIR).mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(Path(settings.DATA_DIR) / "invoices.db"), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    if not _initialized:
        with _init_lock:
            if not _initialized:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.executescript(SCHEMA)
                columns = [c[1] for c in conn.execute("PRAGMA table_info(jobs)")]
                if "stage" not in columns:
                    conn.execute(
                        "ALTER TABLE jobs ADD COLUMN stage TEXT NOT NULL DEFAULT 'queued'"
                    )
                invoice_columns = [
                    c[1] for c in conn.execute("PRAGMA table_info(invoices)")
                ]
                if "processing_state" not in invoice_columns:
                    conn.execute(
                        "ALTER TABLE invoices ADD COLUMN processing_state"
                        " TEXT NOT NULL DEFAULT 'completed'"
                    )
                if "decision_state" not in invoice_columns:
                    conn.execute(
                        "ALTER TABLE invoices ADD COLUMN decision_state"
                        " TEXT NOT NULL DEFAULT 'pending'"
                    )
                if "batch_id" not in invoice_columns:
                    conn.execute("ALTER TABLE invoices ADD COLUMN batch_id INTEGER")
                for column, ddl in (
                    ("supplier_id", "INTEGER"),
                    ("supplier_match_method", "TEXT"),
                    ("supplier_confidence", "REAL"),
                    ("supplier_confirmed", "INTEGER NOT NULL DEFAULT 0"),
                    ("template_id", "INTEGER"),
                    ("layout_fingerprint", "TEXT"),
                ):
                    if column not in invoice_columns:
                        conn.execute(
                            f"ALTER TABLE invoices ADD COLUMN {column} {ddl}"
                        )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_invoices_supplier"
                    " ON invoices(supplier_id)"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_invoices_template"
                    " ON invoices(template_id)"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_invoices_batch"
                    " ON invoices(batch_id)"
                )
                batch_columns = [
                    c[1] for c in conn.execute("PRAGMA table_info(batches)")
                ]
                if "reconciled_at" not in batch_columns:
                    conn.execute("ALTER TABLE batches ADD COLUMN reconciled_at TEXT")
                conn.execute(
                    "UPDATE invoices SET processing_state='processing'"
                    " WHERE status='processing' AND processing_state='completed'"
                )
                conn.execute(
                    "INSERT INTO duplicate_pair_events"
                    " (pair_id, event, from_status, to_status, canonical_id, reason, created_at)"
                    " SELECT id, 'imported', NULL, status, canonical_id, resolved_reason, created_at"
                    " FROM duplicate_pairs"
                    " WHERE id NOT IN (SELECT node.pair_id FROM duplicate_pair_events node)"
                )
                for row in conn.execute(
                    "SELECT id, decision, decision_state FROM invoices"
                ).fetchall():
                    if not row["decision"] or row["decision_state"] != "pending":
                        continue
                    try:
                        decision = json.loads(row["decision"])
                    except ValueError:
                        continue
                    state = (
                        "overridden"
                        if decision.get("override")
                        else decision.get("decision", "pending")
                    )
                    conn.execute(
                        "UPDATE invoices SET decision_state=? WHERE id=?",
                        (state, row["id"]),
                    )
                _initialized = True
    return conn


def _row(r: sqlite3.Row) -> dict:
    ex = normalize_accounting(json.loads(r["extraction"]))
    raw_status = r["status"]
    validation = {"needs_review": "warning"}.get(raw_status, raw_status)
    if raw_status == "processing":
        validation = "pending"
    processing = r["processing_state"] or (
        "processing" if raw_status == "processing" else "completed"
    )
    decision_state = r["decision_state"] or "pending"
    return {
        "id": r["id"],
        "filename": r["filename"],
        "file_hash": r["file_hash"],
        "status": r["status"],
        "processing_state": processing,
        "validation_state": validation,
        "decision_state": decision_state,
        "extraction": ex,
        "vendor": ex.get("vendor"),
        "invoice_no": ex.get("invoice_no"),
        "total": ex.get("total"),
        "currency": ex.get("currency"),
        "duplicate_of": ex.get("duplicate_of"),
        "checks": json.loads(r["checks_json"]),
        "edits": json.loads(r["edits"]),
        "decision": json.loads(r["decision"]) if r["decision"] else None,
        "batch_id": r["batch_id"] if "batch_id" in r.keys() else None,
        "supplier_id": r["supplier_id"] if "supplier_id" in r.keys() else None,
        "supplier_match_method": r["supplier_match_method"] if "supplier_match_method" in r.keys() else None,
        "supplier_confidence": r["supplier_confidence"] if "supplier_confidence" in r.keys() else None,
        "supplier_confirmed": bool(r["supplier_confirmed"]) if "supplier_confirmed" in r.keys() else False,
        "template_id": r["template_id"] if "template_id" in r.keys() else None,
        "layout_fingerprint": r["layout_fingerprint"] if "layout_fingerprint" in r.keys() else None,
        "created_at": r["created_at"],
    }


def insert(
    filename: str, file_hash: str, status: str, extraction: dict, checks: list[dict]
) -> dict:
    with _db() as conn:
        cur = conn.execute(
            "INSERT INTO invoices (filename, file_hash, status, extraction, checks_json)"
            " VALUES (?,?,?,?,?)",
            (filename, file_hash, status, json.dumps(extraction), json.dumps(checks)),
        )
        row = conn.execute(
            "SELECT * FROM invoices WHERE id=?", (cur.lastrowid,)
        ).fetchone()
    return _row(row)


def create_pending(
    filename: str,
    file_hash: str,
    idempotency_key: str | None = None,
    batch_id: int | None = None,
):
    """Create an invoice and its queued job in one transaction."""
    with _db() as conn:
        cur = conn.execute(
            "INSERT INTO invoices (filename, file_hash, status, processing_state, batch_id)"
            " VALUES (?,?,'processing','queued',?)",
            (filename, file_hash, batch_id),
        )
        invoice_id = cur.lastrowid
        jcur = conn.execute(
            "INSERT INTO jobs (invoice_id, idempotency_key) VALUES (?,?)",
            (invoice_id, idempotency_key),
        )
        job_id = jcur.lastrowid
        row = conn.execute(
            "SELECT * FROM invoices WHERE id=?", (invoice_id,)
        ).fetchone()
    return _row(row), job_id


def enqueue_existing(invoice_id: int):
    with _db() as conn:
        conn.execute(
            "UPDATE invoices SET status='processing', processing_state='queued',"
            " checks_json='[]' WHERE id=?",
            (invoice_id,),
        )
        cur = conn.execute(
            "INSERT INTO jobs (invoice_id, status, stage) VALUES (?, 'queued', 'queued')",
            (invoice_id,),
        )
        return cur.lastrowid


def job_for_key(key: str) -> dict | None:
    if not key:
        return None
    with _db() as conn:
        r = conn.execute(
            "SELECT * FROM jobs WHERE idempotency_key=?", (key,)
        ).fetchone()
    return dict(r) if r else None


def claim_next_job() -> dict | None:
    conn = _db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM jobs WHERE status='queued'"
            " AND (next_at IS NULL OR next_at <= datetime('now'))"
            " ORDER BY id LIMIT 1"
        ).fetchone()
        if not row:
            conn.rollback()
            return None
        conn.execute(
            "UPDATE jobs SET status='running', stage='extracting', attempts=attempts+1,"
            " started_at=datetime('now') WHERE id=?",
            (row["id"],),
        )
        conn.commit()
        job = dict(row)
        job["attempts"] = row["attempts"] + 1
        return job
    finally:
        conn.close()


def set_job_stage(job_id: int, stage: str) -> None:
    with _db() as conn:
        conn.execute("UPDATE jobs SET stage=? WHERE id=?", (stage, job_id))


def finish_job(job_id: int, status: str, error: str | None = None) -> None:
    with _db() as conn:
        conn.execute(
            "UPDATE jobs SET status=?, stage=?, error=?, finished_at=datetime('now')"
            " WHERE id=?",
            (status, "done" if status == "done" else "dead", error, job_id),
        )


def requeue_job(job_id: int, error: str, delay_seconds: int = 2) -> None:
    with _db() as conn:
        conn.execute(
            "UPDATE jobs SET status='queued', stage='retrying', error=?,"
            " next_at=datetime('now', ?) WHERE id=?",
            (error, f"+{delay_seconds} seconds", job_id),
        )


def set_processing_state(invoice_id: int, state: str) -> None:
    with _db() as conn:
        conn.execute(
            "UPDATE invoices SET processing_state=? WHERE id=?", (state, invoice_id)
        )


def set_invoice_result(
    invoice_id: int,
    status: str,
    extraction: dict,
    checks: list[dict],
    processing_state: str = "completed",
) -> None:
    with _db() as conn:
        conn.execute(
            "UPDATE invoices SET status=?, extraction=?, checks_json=?,"
            " processing_state=? WHERE id=?",
            (status, json.dumps(extraction), json.dumps(checks), processing_state, invoice_id),
        )


def job_for_invoice(invoice_id: int) -> dict | None:
    with _db() as conn:
        r = conn.execute(
            "SELECT id, status, stage, attempts, max_attempts, error, created_at"
            " FROM jobs WHERE invoice_id=? ORDER BY id DESC LIMIT 1",
            (invoice_id,),
        ).fetchone()
    return dict(r) if r else None


def list_all() -> list[dict]:
    with _db() as conn:
        return [
            _row(r) for r in conn.execute("SELECT * FROM invoices ORDER BY id DESC")
        ]


def get(invoice_id: int) -> dict | None:
    with _db() as conn:
        r = conn.execute("SELECT * FROM invoices WHERE id=?", (invoice_id,)).fetchone()
    if not r:
        return None
    rec = _row(r)
    rec["job"] = job_for_invoice(invoice_id)
    rec["duplicate_pairs"] = duplicate_pairs_view(invoice_id)
    return rec


def siblings(exclude_id: int) -> list[dict]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT id, file_hash, extraction FROM invoices"
            " WHERE id != ? AND status != 'processing'",
            (exclude_id,),
        ).fetchall()
    out = []
    for r in rows:
        try:
            ex = json.loads(r["extraction"])
        except ValueError:
            continue
        ex["file_hash"] = r["file_hash"]
        ex["id"] = r["id"]
        out.append(ex)
    return out


def update(
    invoice_id: int,
    status: str,
    extraction: dict,
    checks: list[dict],
    edits: list[dict],
    decision: dict | None = None,
) -> dict | None:
    decision_state = "pending"
    if decision:
        decision_state = (
            "overridden" if decision.get("override") else decision.get("decision", "pending")
        )
    with _db() as conn:
        conn.execute(
            "UPDATE invoices SET status=?, extraction=?, checks_json=?, edits=?, decision=?,"
            " decision_state=? WHERE id=?",
            (
                status,
                json.dumps(extraction),
                json.dumps(checks),
                json.dumps(edits),
                json.dumps(decision) if decision else None,
                decision_state,
                invoice_id,
            ),
        )
        r = conn.execute("SELECT * FROM invoices WHERE id=?", (invoice_id,)).fetchone()
    return _row(r) if r else None


def requeue_stale(minutes: int = 10) -> int:
    with _db() as conn:
        cur = conn.execute(
            "UPDATE jobs SET status='queued', stage='retrying', error='Worker restarted during processing'"
            " WHERE status='running' AND started_at < datetime('now', ?)",
            (f"-{minutes} minutes",),
        )
        return cur.rowcount


def create_batch(creator: str | None, document_count: int) -> dict:
    with _db() as conn:
        cur = conn.execute(
            "INSERT INTO batches (creator, document_count) VALUES (?,?)",
            (creator, document_count),
        )
        row = conn.execute(
            "SELECT * FROM batches WHERE id=?", (cur.lastrowid,)
        ).fetchone()
    return dict(row)


def get_batch(batch_id: int) -> dict | None:
    with _db() as conn:
        row = conn.execute("SELECT * FROM batches WHERE id=?", (batch_id,)).fetchone()
    return dict(row) if row else None


def set_batch_reconciled(batch_id: int) -> None:
    with _db() as conn:
        conn.execute(
            "UPDATE batches SET reconciled_at=datetime('now') WHERE id=?", (batch_id,)
        )


def batch_active_jobs(batch_id: int) -> int:
    with _db() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM jobs j JOIN invoices i ON i.id=j.invoice_id"
            " WHERE i.batch_id=? AND j.status IN ('queued','running')",
            (batch_id,),
        ).fetchone()
    return int(row["n"])


def list_batches() -> list[dict]:
    with _db() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM batches ORDER BY id DESC")]


def batch_invoices(batch_id: int) -> list[dict]:
    with _db() as conn:
        return [
            _row(r)
            for r in conn.execute(
                "SELECT * FROM invoices WHERE batch_id=? ORDER BY id", (batch_id,)
            )
        ]


def completed_invoices(exclude_id: int | None = None) -> list[dict]:
    with _db() as conn:
        sql = (
            "SELECT id, filename, file_hash, status, extraction, processing_state,"
            " decision_state, supplier_id, template_id, supplier_confidence,"
            " supplier_confirmed FROM invoices WHERE processing_state='completed'"
        )
        args = ()
        if exclude_id is not None:
            sql += " AND id != ?"
            args = (exclude_id,)
        rows = conn.execute(sql, args).fetchall()
    out = []
    for r in rows:
        try:
            ex = json.loads(r["extraction"])
        except ValueError:
            continue
        ex["id"] = r["id"]
        ex["filename"] = r["filename"]
        ex["file_hash"] = r["file_hash"]
        ex["decision_state"] = r["decision_state"]
        ex["supplier_id"] = r["supplier_id"]
        ex["template_id"] = r["template_id"]
        ex["supplier_confidence"] = r["supplier_confidence"]
        ex["supplier_confirmed"] = bool(r["supplier_confirmed"])
        out.append(ex)
    return out


def upsert_duplicate_pair(a: int, b: int, kind: str, reason: str) -> dict:
    low, high = sorted((int(a), int(b)))
    with _db() as conn:
        existing = conn.execute(
            "SELECT * FROM duplicate_pairs WHERE invoice_a_id=? AND invoice_b_id=?",
            (low, high),
        ).fetchone()
        if existing:
            if existing["status"] == "open" and kind == "hard" and existing["kind"] != "hard":
                conn.execute(
                    "UPDATE duplicate_pairs SET kind='hard', reason=? WHERE id=?",
                    (reason, existing["id"]),
                )
                _event(conn, existing["id"], "escalated", "open", "open", None, reason)
            row = conn.execute(
                "SELECT * FROM duplicate_pairs WHERE id=?", (existing["id"],)
            ).fetchone()
            return dict(row)
        cur = conn.execute(
            "INSERT INTO duplicate_pairs (invoice_a_id, invoice_b_id, kind, reason)"
            " VALUES (?,?,?,?)",
            (low, high, kind, reason),
        )
        _event(conn, cur.lastrowid, "created", None, "open", None, reason)
        row = conn.execute(
            "SELECT * FROM duplicate_pairs WHERE id=?", (cur.lastrowid,)
        ).fetchone()
    return dict(row)


def get_duplicate_pair(pair_id: int) -> dict | None:
    with _db() as conn:
        row = conn.execute(
            "SELECT * FROM duplicate_pairs WHERE id=?", (pair_id,)
        ).fetchone()
    return dict(row) if row else None


def duplicate_pairs_for(invoice_id: int) -> list[dict]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT * FROM duplicate_pairs WHERE invoice_a_id=? OR invoice_b_id=?"
            " ORDER BY id",
            (invoice_id, invoice_id),
        ).fetchall()
    return [dict(r) for r in rows]


def _pairs_view(invoice_id: int, open_only: bool) -> list[dict]:
    pairs = []
    with _db() as conn:
        sql = (
            "SELECT * FROM duplicate_pairs WHERE"
            + (" status='open' AND" if open_only else "")
            + " (invoice_a_id=? OR invoice_b_id=?) ORDER BY id"
        )
        rows = conn.execute(sql, (invoice_id, invoice_id)).fetchall()
        for r in rows:
            pair = dict(r)
            other_id = pair["invoice_b_id"] if pair["invoice_a_id"] == invoice_id else pair["invoice_a_id"]
            other = conn.execute(
                "SELECT id, filename, extraction, decision_state"
                " FROM invoices WHERE id=?",
                (other_id,),
            ).fetchone()
            if other:
                other_ex = json.loads(other["extraction"])
                pair["other"] = {
                    "id": other["id"],
                    "filename": other["filename"],
                    "vendor": other_ex.get("vendor"),
                    "invoice_no": other_ex.get("invoice_no"),
                    "total": other_ex.get("total"),
                    "currency": other_ex.get("currency"),
                    "decision_state": other["decision_state"],
                }
            else:
                pair["other"] = None
            pairs.append(pair)
    return pairs


def open_duplicate_pairs(invoice_id: int) -> list[dict]:
    return _pairs_view(invoice_id, True)


def duplicate_pairs_view(invoice_id: int) -> list[dict]:
    return _pairs_view(invoice_id, False)


def resolve_duplicate_pair(
    pair_id: int, status: str, canonical_id: int | None, reason: str, resolved_by: str | None = None
) -> dict | None:
    with _db() as conn:
        conn.execute(
            "UPDATE duplicate_pairs SET status=?, canonical_id=?, resolved_reason=?,"
            " resolved_by=?, resolved_at=datetime('now') WHERE id=? AND status='open'",
            (status, canonical_id, reason, resolved_by, pair_id),
        )
        row = conn.execute(
            "SELECT * FROM duplicate_pairs WHERE id=?", (pair_id,)
        ).fetchone()
    return dict(row) if row else None


def queue_counts() -> dict:
    with _db() as conn:
        rows = conn.execute("SELECT status, COUNT(*) AS n FROM jobs GROUP BY status")
        counts = {r["status"]: r["n"] for r in rows}
    counts["queued"] = counts.get("queued", 0)
    counts["running"] = counts.get("running", 0)
    counts["dead"] = counts.get("dead", 0)
    return counts


class ResolutionConflict(Exception):
    pass


class DecisionConflict(Exception):
    pass


def _event(
    conn,
    pair_id: int,
    event: str,
    from_status: str | None,
    to_status: str | None,
    canonical_id: int | None = None,
    reason: str | None = None,
    actor: str | None = None,
) -> None:
    conn.execute(
        "INSERT INTO duplicate_pair_events"
        " (pair_id, event, from_status, to_status, canonical_id, reason, actor)"
        " VALUES (?,?,?,?,?,?,?)",
        (pair_id, event, from_status, to_status, canonical_id, reason, actor),
    )


def pair_events(pair_id: int) -> list[dict]:
    with _db() as conn:
        return [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM duplicate_pair_events WHERE pair_id=? ORDER BY id",
                (pair_id,),
            )
        ]


def _pair_row(conn, pair_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM duplicate_pairs WHERE id=?", (pair_id,)).fetchone()


def _invoice_row(conn, invoice_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM invoices WHERE id=?", (invoice_id,)).fetchone()
    return _row(row) if row else None


def supersede_pair(pair_id: int, reason: str, actor: str | None = None) -> dict | None:
    conn = _db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        pair = _pair_row(conn, pair_id)
        if not pair:
            conn.rollback()
            return None
        if pair["status"] in ("superseded", "closed"):
            conn.rollback()
            return dict(pair)
        updated = conn.execute(
            "UPDATE duplicate_pairs SET status='superseded' WHERE id=? AND status=?",
            (pair_id, pair["status"]),
        )
        if updated.rowcount != 1:
            conn.rollback()
            return None
        _event(conn, pair_id, "superseded", pair["status"], "superseded", pair["canonical_id"], reason, actor)
        conn.commit()
        return dict(_pair_row(conn, pair_id))
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def reactivate_pair(pair_id: int, kind: str, reason: str) -> dict | None:
    conn = _db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        pair = _pair_row(conn, pair_id)
        if not pair or pair["status"] != "superseded":
            conn.rollback()
            return dict(pair) if pair else None
        conn.execute(
            "UPDATE duplicate_pairs SET status='open', kind=?, reason=?, canonical_id=NULL,"
            " resolved_reason=NULL, resolved_by=NULL, resolved_at=NULL WHERE id=?",
            (kind, reason, pair_id),
        )
        _event(conn, pair_id, "reactivated", "superseded", "open", None, reason)
        conn.commit()
        return dict(_pair_row(conn, pair_id))
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def escalate_pair(pair_id: int, kind: str, reason: str) -> dict | None:
    conn = _db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        pair = _pair_row(conn, pair_id)
        if not pair:
            conn.rollback()
            return None
        if pair["status"] == "open":
            conn.execute(
                "UPDATE duplicate_pairs SET kind=?, reason=? WHERE id=? AND status='open'",
                (kind, reason, pair_id),
            )
            _event(conn, pair_id, "escalated", "open", "open", None, reason)
        elif pair["status"] in ("resolved_keep_a", "resolved_keep_b"):
            conn.execute(
                "UPDATE duplicate_pairs SET status='open', kind=?, reason=?, canonical_id=NULL,"
                " resolved_reason=NULL, resolved_by=NULL, resolved_at=NULL WHERE id=?",
                (kind, reason, pair_id),
            )
            _event(conn, pair_id, "reopened_escalated", pair["status"], "open", pair["canonical_id"], reason)
        else:
            conn.rollback()
            return dict(pair)
        conn.commit()
        return dict(_pair_row(conn, pair_id))
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _canonical_conflicts(conn, pair_id: int, candidate_id: int) -> list[int]:
    rows = conn.execute(
        "SELECT * FROM duplicate_pairs WHERE id != ?"
        " AND status IN ('resolved_keep_a','resolved_keep_b')"
        " AND (invoice_a_id=? OR invoice_b_id=?)",
        (pair_id, candidate_id, candidate_id),
    ).fetchall()
    conflicts = []
    for row in rows:
        canonical = row["canonical_id"]
        if canonical is not None and canonical != candidate_id:
            conflicts.append(int(canonical))
    return conflicts


def resolve_pair_atomic(
    pair_id: int, action: str, reason: str = "", actor: str | None = None
) -> dict:
    conn = _db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        pair = _pair_row(conn, pair_id)
        if not pair:
            raise ResolutionConflict("Duplicate pair not found.")
        current = pair["status"]
        a = _invoice_row(conn, pair["invoice_a_id"])
        b = _invoice_row(conn, pair["invoice_b_id"])
        if not a or not b:
            raise ResolutionConflict("One of the invoices is missing.")

        if action == "leave_open":
            conn.rollback()
            return {"pair": dict(pair), "left": a, "right": b}

        if action == "supersede":
            if not reason.strip():
                raise ResolutionConflict("Superseding a pair needs a reason.")
            if current in ("superseded", "closed"):
                raise ResolutionConflict("This pair is already superseded or closed.")
            updated = conn.execute(
                "UPDATE duplicate_pairs SET status='manually_superseded' WHERE id=? AND status=?",
                (pair_id, current),
            )
            if updated.rowcount != 1:
                raise ResolutionConflict("The pair changed. Refresh and try again.")
            _event(conn, pair_id, "superseded", current, "manually_superseded", pair["canonical_id"], reason, actor)
            conn.commit()
            return {"pair": dict(_pair_row(conn, pair_id)), "left": a, "right": b}

        if action == "reopen":
            if current not in ("resolved_keep_a", "resolved_keep_b"):
                raise ResolutionConflict("Only a resolved pair can be reopened.")
            if not reason.strip():
                raise ResolutionConflict("Reopening a pair needs a reason.")
            canonical_id = pair["canonical_id"] or (
                pair["invoice_a_id"] if current == "resolved_keep_a" else pair["invoice_b_id"]
            )
            canonical = _invoice_row(conn, canonical_id)
            if not canonical:
                raise ResolutionConflict("The canonical invoice is missing.")
            if canonical["decision_state"] != "rejected":
                raise ResolutionConflict(
                    "The canonical invoice is not rejected. Reopen is only for an invalid canonical."
                )
            updated = conn.execute(
                "UPDATE duplicate_pairs SET status='open', canonical_id=NULL, resolved_reason=NULL,"
                " resolved_by=NULL, resolved_at=NULL WHERE id=? AND status=?",
                (pair_id, current),
            )
            if updated.rowcount != 1:
                raise ResolutionConflict("The pair changed. Refresh and try again.")
            _event(conn, pair_id, "reopened", current, "open", canonical_id, reason, actor)
            conn.commit()
            return {"pair": dict(_pair_row(conn, pair_id)), "left": a, "right": b}

        if action == "close":
            if current != "open":
                raise ResolutionConflict("Only an open pair can be closed.")
            if not reason.strip():
                raise ResolutionConflict("Closing a pair needs a reason.")
            if a["decision_state"] == "pending" or b["decision_state"] == "pending":
                raise ResolutionConflict(
                    "Both invoices must already be decided before closing a legacy pair."
                )
            updated = conn.execute(
                "UPDATE duplicate_pairs SET status='closed', resolved_reason=?, resolved_by=?,"
                " resolved_at=datetime('now') WHERE id=? AND status='open'",
                (reason, actor, pair_id),
            )
            if updated.rowcount != 1:
                raise ResolutionConflict("The pair changed. Refresh and try again.")
            _event(conn, pair_id, "closed", "open", "closed", None, reason, actor)
            conn.commit()
            return {"pair": dict(_pair_row(conn, pair_id)), "left": a, "right": b}

        if current != "open":
            raise ResolutionConflict("This duplicate pair is already resolved.")

        if action == "reject_both":
            if not reason.strip():
                raise ResolutionConflict("Rejecting both needs a reason.")
            for inv in (a, b):
                if inv["decision_state"] not in ("pending", "rejected"):
                    raise ResolutionConflict(
                        "An invoice already has an approval. This pair needs manual remediation."
                    )
            updated = conn.execute(
                "UPDATE duplicate_pairs SET status='rejected_both', resolved_reason=?,"
                " resolved_by=?, resolved_at=datetime('now') WHERE id=? AND status='open'",
                (reason, actor, pair_id),
            )
            if updated.rowcount != 1:
                raise ResolutionConflict("The pair changed. Refresh and try again.")
            decision = {"decision": "rejected", "reason": reason, "override": False}
            for inv in (a, b):
                if inv["decision_state"] == "pending":
                    changed = conn.execute(
                        "UPDATE invoices SET decision=?, decision_state='rejected'"
                        " WHERE id=? AND decision_state='pending'",
                        (json.dumps(decision), inv["id"]),
                    )
                    if changed.rowcount != 1:
                        raise ResolutionConflict(
                            "An invoice decision changed during resolution. Nothing was saved."
                        )
            _event(conn, pair_id, "rejected_both", "open", "rejected_both", None, reason, actor)
            conn.commit()
            return {"pair": dict(_pair_row(conn, pair_id)), "left": a, "right": b}

        if action not in ("keep_a", "keep_b"):
            raise ResolutionConflict("Unknown duplicate resolution action.")

        canonical, duplicate = (a, b) if action == "keep_a" else (b, a)
        if duplicate["decision_state"] not in ("pending", "rejected"):
            raise ResolutionConflict(
                f"This action would mark already-approved invoice #{duplicate['id']} as a duplicate. "
                "If these are separate invoices, choose Not a duplicate (supersede pair) with a reason, "
                "then approve this invoice."
            )
        if canonical["decision_state"] == "rejected":
            raise ResolutionConflict(
                "The selected canonical invoice is rejected. Reopen or choose the other invoice."
            )
        conflicts = _canonical_conflicts(conn, pair_id, canonical["id"])
        if conflicts:
            raise ResolutionConflict(
                f"Invoice #{canonical['id']} is already a marked duplicate in another resolved pair. "
                "Choose a consistent canonical invoice or reopen the conflicting pair."
            )
        new_status = "resolved_keep_a" if action == "keep_a" else "resolved_keep_b"
        updated = conn.execute(
            "UPDATE duplicate_pairs SET status=?, canonical_id=?, resolved_reason=?,"
            " resolved_by=?, resolved_at=datetime('now') WHERE id=? AND status='open'",
            (new_status, canonical["id"], reason, actor, pair_id),
        )
        if updated.rowcount != 1:
            raise ResolutionConflict("The pair changed. Refresh and try again.")
        _event(conn, pair_id, new_status, "open", new_status, canonical["id"], reason, actor)
        conn.commit()
        return {"pair": dict(_pair_row(conn, pair_id)), "left": a, "right": b}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def reopen_decision(invoice_id: int, reason: str) -> dict:
    conn = _db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        rec = _invoice_row(conn, invoice_id)
        if not rec:
            raise DecisionConflict("Invoice not found.")
        if rec["decision_state"] == "pending":
            raise DecisionConflict("This invoice is already pending.")
        edits = json.loads(rec["edits"] or "[]")
        edits.append({
            "field": "decision",
            "from": rec["decision_state"],
            "to": "pending",
            "note": reason,
        })
        updated = conn.execute(
            "UPDATE invoices SET decision=NULL, decision_state='pending', edits=?"
            " WHERE id=? AND decision_state=?",
            (json.dumps(edits), invoice_id, rec["decision_state"]),
        )
        if updated.rowcount != 1:
            raise DecisionConflict("A decision changed while this request was in flight.")
        conn.commit()
        return _invoice_row(conn, invoice_id)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def apply_decision(
    invoice_id: int,
    status: str,
    extraction: dict,
    checks: list[dict],
    edits: list[dict],
    decision: dict,
) -> dict:
    conn = _db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        rec = _invoice_row(conn, invoice_id)
        if not rec:
            raise DecisionConflict("Invoice not found.")
        if rec["decision_state"] != "pending":
            raise DecisionConflict("This invoice has already been decided.")
        if decision["decision"] == "approved":
            pairs = conn.execute(
                "SELECT * FROM duplicate_pairs WHERE (invoice_a_id=? OR invoice_b_id=?)"
                " AND (status='open' OR (status IN ('resolved_keep_a','resolved_keep_b')"
                " AND canonical_id != ?))",
                (invoice_id, invoice_id, invoice_id),
            ).fetchall()
            if pairs:
                raise DecisionConflict(
                    "Duplicate state changed. Resolve every duplicate pair before approval."
                )
        decision_state = (
            "overridden" if decision.get("override") else decision["decision"]
        )
        updated = conn.execute(
            "UPDATE invoices SET status=?, extraction=?, checks_json=?, edits=?, decision=?,"
            " decision_state=? WHERE id=? AND decision_state='pending'",
            (
                status,
                json.dumps(extraction),
                json.dumps(checks),
                json.dumps(edits),
                json.dumps(decision),
                decision_state,
                invoice_id,
            ),
        )
        if updated.rowcount != 1:
            raise DecisionConflict("A decision was recorded while this request was in flight.")
        conn.commit()
        return _invoice_row(conn, invoice_id)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def suppliers_all() -> list[dict]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT s.*, COUNT(i.id) AS invoice_count,"
            " SUM(CASE WHEN i.supplier_confirmed=1 THEN 1 ELSE 0 END) AS confirmed_count,"
            " COUNT(DISTINCT i.template_id) AS template_count"
            " FROM suppliers s LEFT JOIN invoices i ON i.supplier_id=s.id"
            " AND i.processing_state='completed'"
            " GROUP BY s.id ORDER BY invoice_count DESC, s.display_name COLLATE NOCASE"
        ).fetchall()
    return [dict(r) for r in rows]


def supplier_get(supplier_id: int) -> dict | None:
    with _db() as conn:
        row = conn.execute("SELECT * FROM suppliers WHERE id=?", (supplier_id,)).fetchone()
    return dict(row) if row else None


def supplier_invoices(supplier_id: int) -> list[dict]:
    with _db() as conn:
        return [
            _row(r)
            for r in conn.execute(
                "SELECT * FROM invoices WHERE supplier_id=? ORDER BY id DESC",
                (supplier_id,),
            )
        ]


def supplier_create(
    display_name: str, normalized_name: str, tax_id: str | None
) -> dict:
    with _db() as conn:
        cur = conn.execute(
            "INSERT INTO suppliers (display_name, normalized_name, tax_id)"
            " VALUES (?,?,?)",
            (display_name, normalized_name, tax_id),
        )
        row = conn.execute(
            "SELECT * FROM suppliers WHERE id=?", (cur.lastrowid,)
        ).fetchone()
    return dict(row)


def supplier_fill_tax_id(supplier_id: int, tax_id: str) -> None:
    with _db() as conn:
        conn.execute(
            "UPDATE suppliers SET tax_id=?, updated_at=datetime('now')"
            " WHERE id=? AND (tax_id IS NULL OR tax_id='')",
            (tax_id, supplier_id),
        )


def templates_all() -> list[dict]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT t.*, COUNT(i.id) AS invoice_count,"
            " COUNT(DISTINCT i.supplier_id) AS supplier_count"
            " FROM templates t LEFT JOIN invoices i ON i.template_id=t.id"
            " AND i.processing_state='completed'"
            " GROUP BY t.id ORDER BY invoice_count DESC, t.id"
        ).fetchall()
    return [dict(r) for r in rows]


def template_get(template_id: int) -> dict | None:
    with _db() as conn:
        row = conn.execute("SELECT * FROM templates WHERE id=?", (template_id,)).fetchone()
    return dict(row) if row else None


def template_invoices(template_id: int) -> list[dict]:
    with _db() as conn:
        return [
            _row(r)
            for r in conn.execute(
                "SELECT * FROM invoices WHERE template_id=? ORDER BY id DESC",
                (template_id,),
            )
        ]


def template_suppliers(template_id: int) -> list[dict]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT s.id, s.display_name, COUNT(i.id) AS invoice_count"
            " FROM suppliers s JOIN invoices i ON i.supplier_id=s.id"
            " WHERE i.template_id=? AND i.processing_state='completed'"
            " GROUP BY s.id ORDER BY invoice_count DESC",
            (template_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def template_create_or_get(fingerprint: str, label: str, features_json: str) -> dict:
    with _db() as conn:
        existing = conn.execute(
            "SELECT * FROM templates WHERE fingerprint=?", (fingerprint,)
        ).fetchone()
        if existing:
            return dict(existing)
        cur = conn.execute(
            "INSERT INTO templates (fingerprint, label, features_json) VALUES (?,?,?)",
            (fingerprint, label, features_json),
        )
        row = conn.execute(
            "SELECT * FROM templates WHERE id=?", (cur.lastrowid,)
        ).fetchone()
    return dict(row)


def set_invoice_organization(
    invoice_id: int,
    supplier_id: int | None,
    method: str | None,
    confidence: float | None,
    template_id: int | None,
    fingerprint: str | None,
    confirmed: bool | None = None,
) -> dict | None:
    with _db() as conn:
        if confirmed is None:
            conn.execute(
                "UPDATE invoices SET supplier_id=?, supplier_match_method=?,"
                " supplier_confidence=?, template_id=?, layout_fingerprint=? WHERE id=?",
                (supplier_id, method, confidence, template_id, fingerprint, invoice_id),
            )
        else:
            conn.execute(
                "UPDATE invoices SET supplier_id=?, supplier_match_method=?,"
                " supplier_confidence=?, supplier_confirmed=?, template_id=?,"
                " layout_fingerprint=? WHERE id=?",
                (supplier_id, method, confidence, 1 if confirmed else 0, template_id, fingerprint, invoice_id),
            )
        row = conn.execute("SELECT * FROM invoices WHERE id=?", (invoice_id,)).fetchone()
    return _row(row) if row else None


def add_organization_event(
    invoice_id: int,
    event: str,
    supplier_id: int | None = None,
    template_id: int | None = None,
    reason: str | None = None,
    actor: str | None = None,
) -> None:
    with _db() as conn:
        conn.execute(
            "INSERT INTO organization_events"
            " (invoice_id, event, supplier_id, template_id, reason, actor)"
            " VALUES (?,?,?,?,?,?)",
            (invoice_id, event, supplier_id, template_id, reason, actor),
        )


def organization_events(invoice_id: int) -> list[dict]:
    with _db() as conn:
        return [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM organization_events WHERE invoice_id=? ORDER BY id DESC",
                (invoice_id,),
            )
        ]


def organization_counts() -> dict:
    with _db() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS total,"
            " SUM(CASE WHEN supplier_id IS NULL THEN 1 ELSE 0 END) AS unassigned,"
            " SUM(CASE WHEN supplier_id IS NOT NULL AND supplier_confirmed=0 THEN 1 ELSE 0 END) AS uncertain,"
            " SUM(CASE WHEN supplier_confirmed=1 THEN 1 ELSE 0 END) AS confirmed"
            " FROM invoices WHERE processing_state='completed'"
        ).fetchone()
        suppliers = conn.execute("SELECT COUNT(*) AS n FROM suppliers").fetchone()["n"]
        templates = conn.execute("SELECT COUNT(*) AS n FROM templates").fetchone()["n"]
        currencies = conn.execute(
            "SELECT COALESCE(json_extract(extraction, '$.currency'), 'unknown') AS currency,"
            " COUNT(*) AS n FROM invoices WHERE processing_state='completed'"
            " GROUP BY currency ORDER BY n DESC"
        ).fetchall()
    return {
        "total": int(row["total"] or 0),
        "suppliers": int(suppliers),
        "templates": int(templates),
        "unassigned": int(row["unassigned"] or 0),
        "uncertain": int(row["uncertain"] or 0),
        "confirmed": int(row["confirmed"] or 0),
        "currencies": [dict(r) for r in currencies],
    }


def add_chat_message(
    invoice_id: int, role: str, content: str, model: str | None = None
) -> None:
    with _db() as conn:
        conn.execute(
            "INSERT INTO chat_messages (invoice_id, role, content, model)"
            " VALUES (?,?,?,?)",
            (invoice_id, role, content, model),
        )


def chat_history(invoice_id: int, limit: int = 50) -> list[dict]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT * FROM (SELECT * FROM chat_messages WHERE invoice_id=?"
            " ORDER BY id DESC LIMIT ?) ORDER BY id",
            (invoice_id, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def clear_chat(invoice_id: int) -> int:
    with _db() as conn:
        cur = conn.execute("DELETE FROM chat_messages WHERE invoice_id=?", (invoice_id,))
        return cur.rowcount
