"""Run the deterministic checks for one extraction. Shared by API and worker."""

from __future__ import annotations

from datetime import date

from app import checks, store


def serialise(ex: dict) -> dict:
    out = dict(ex)
    for k in ("invoice_date", "due_date"):
        if isinstance(out.get(k), date):
            out[k] = out[k].isoformat()
    return out


def run_checks(ex: dict, invoice_id: int) -> tuple[list[dict], str]:
    pairs = store.duplicate_pairs_for(invoice_id)
    results = [
        checks.check_required_fields(ex),
        checks.check_arithmetic(ex),
        checks.check_vat(ex),
        checks.check_dates(ex),
        checks.check_duplicate_pairs(invoice_id, pairs),
        checks.check_low_confidence(ex),
        checks.check_amount_threshold(ex),
        checks.check_single_document(ex),
        checks.check_credit_note(ex),
    ]
    dup = next((c for c in results if c.get("matched_id")), None)
    ex["duplicate_of"] = dup["matched_id"] if dup else None
    return results, checks.overall_status(results)
