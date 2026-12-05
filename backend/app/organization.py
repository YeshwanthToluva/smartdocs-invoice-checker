"""Deterministic supplier, layout and reference-document organization."""

from __future__ import annotations

import hashlib
import json
import re
from difflib import SequenceMatcher

from app import store
from app.checks import normalise_vendor

TAX_RE = re.compile(r"[^A-Z0-9]")


def normalize_tax_id(value) -> str:
    return TAX_RE.sub("", str(value or "").upper())


def display_vendor(value) -> str:
    return str(value or "").strip()


def _norm_name(value) -> str:
    return normalise_vendor(str(value or ""))


def normalized_supplier_name(value) -> str:
    return _norm_name(value)


def supplier_match(extraction: dict, candidates: list[dict]) -> tuple[dict | None, str | None, float]:
    vendor = display_vendor(extraction.get("vendor"))
    norm = _norm_name(vendor)
    tax = normalize_tax_id(extraction.get("supplier_vat_no"))
    if not norm and not tax:
        return None, None, 0.0

    if tax:
        for supplier in candidates:
            if supplier.get("tax_id") and supplier["tax_id"] == tax:
                return supplier, "tax_id", 0.98

    exact = [
        supplier
        for supplier in candidates
        if supplier.get("normalized_name") == norm
        and not (tax and supplier.get("tax_id") and supplier.get("tax_id") != tax)
    ]
    if exact:
        return exact[0], "normalized_name", 0.95

    best = None
    best_ratio = 0.0
    if norm:
        for supplier in candidates:
            if tax and supplier.get("tax_id") and supplier.get("tax_id") != tax:
                continue
            ratio = SequenceMatcher(None, norm, supplier.get("normalized_name") or "").ratio()
            if ratio > best_ratio:
                best = supplier
                best_ratio = ratio
    if best and best_ratio >= 0.92:
        confidence = round(min(0.85, 0.6 + (best_ratio - 0.9) * 2), 2)
        return best, "fuzzy_name", confidence
    return None, None, 0.0


def layout_features(extraction: dict) -> list[str]:
    pages = int(extraction.get("page_count") or 1)
    items = extraction.get("line_items") or []
    count = len(items)
    if count == 0:
        bucket = "0"
    elif count <= 3:
        bucket = "1-3"
    elif count <= 6:
        bucket = "4-6"
    elif count <= 10:
        bucket = "7-10"
    else:
        bucket = "11+"
    tokens = {f"page:{min(pages, 5)}", f"lines:{bucket}"}
    if items:
        for key in ("qty", "unit_price", "discount", "taxable_value", "tax_amount"):
            if any(item.get(key) is not None for item in items if isinstance(item, dict)):
                tokens.add(f"line:{key}")
    for key in ("po_number", "due_date", "supplier_vat_no", "country"):
        if extraction.get(key):
            tokens.add(f"field:{key}")
    vat = extraction.get("vat_amount")
    if vat is not None and abs(float(vat)) > 0.001:
        tokens.add("has:tax_total")
    return sorted(tokens)


def fingerprint(features: list[str]) -> str:
    return hashlib.sha1("|".join(features).encode()).hexdigest()[:16]


def layout_label(features: list[str]) -> str:
    parts = []
    for token in features:
        if token.startswith("page:"):
            parts.append(f"{token.split(':', 1)[1]} page")
        elif token.startswith("lines:"):
            parts.append(f"{token.split(':', 1)[1]} lines")
        elif token == "has:tax_total":
            parts.append("tax total")
        elif token == "field:po_number":
            parts.append("PO field")
        elif token == "field:due_date":
            parts.append("due date")
    return " · ".join(parts) or "Structural layout"


def ensure_invoice(invoice_id: int) -> dict | None:
    rec = store.get(invoice_id)
    if not rec or rec["processing_state"] != "completed":
        return rec
    extraction = rec.get("extraction") or {}
    if extraction.get("engine") in (None, "none"):
        return rec

    supplier_id = rec.get("supplier_id")
    method = rec.get("supplier_match_method")
    confidence = rec.get("supplier_confidence")
    if not rec.get("supplier_confirmed"):
        candidates = store.suppliers_all()
        match, method, confidence = supplier_match(extraction, candidates)
        if match:
            supplier_id = match["id"]
            if method == "normalized_name":
                tax = normalize_tax_id(extraction.get("supplier_vat_no"))
                if tax and not match.get("tax_id"):
                    store.supplier_fill_tax_id(match["id"], tax)
        elif display_vendor(extraction.get("vendor")):
            supplier = store.supplier_create(
                display_vendor(extraction.get("vendor")),
                _norm_name(extraction.get("vendor")),
                normalize_tax_id(extraction.get("supplier_vat_no")) or None,
            )
            supplier_id = supplier["id"]
            method = "new_supplier"
            confidence = 0.6
        else:
            supplier_id = None
            method = None
            confidence = None

    features = layout_features(extraction)
    template_id = None
    layout_fp = None
    if len(features) > 2 or extraction.get("line_items"):
        layout_fp = fingerprint(features)
        template = store.template_create_or_get(
            layout_fp, layout_label(features), json.dumps(features)
        )
        template_id = template["id"]

    store.set_invoice_organization(
        invoice_id, supplier_id, method, confidence, template_id, layout_fp
    )
    return store.get(invoice_id)


def recompute_all() -> int:
    count = 0
    for rec in store.list_all():
        if rec["processing_state"] == "completed":
            ensure_invoice(rec["id"])
            count += 1
    return count


def _supplier_score(reference: dict, other: dict) -> tuple[float, list[str], list[str]]:
    rex = reference.get("extraction") or {}
    oex = other.get("extraction") or {}
    rtax = normalize_tax_id(rex.get("supplier_vat_no"))
    otax = normalize_tax_id(oex.get("supplier_vat_no"))
    signals = []
    differences = []
    if rtax and otax and rtax == otax:
        return 1.0, ["Exact tax id match"], []
    if rtax and otax and rtax != otax:
        differences.append("Different tax ids")
        return 0.0, [], differences
    if reference.get("supplier_id") and reference.get("supplier_id") == other.get("supplier_id"):
        return 0.95, ["Same recognized supplier"], []
    rname = _norm_name(rex.get("vendor"))
    oname = _norm_name(oex.get("vendor"))
    if rname and rname == oname:
        return 0.9, ["Normalized supplier name match"], []
    if rname and oname:
        ratio = SequenceMatcher(None, rname, oname).ratio()
        if ratio >= 0.85:
            differences.append("Supplier names differ")
            return round(ratio * 0.8, 2), [f"Similar supplier name ({round(ratio * 100)}%)"], differences
        differences.append(f"Supplier differs: {rex.get('vendor')} vs {oex.get('vendor')}")
    return 0.0, signals, differences


def _layout_score(reference: dict, other: dict, templates: dict[int, dict]) -> tuple[float, list[str], list[str]]:
    if not reference.get("template_id") or not other.get("template_id"):
        return 0.0, [], ["Layout evidence missing"]
    if reference["template_id"] == other["template_id"]:
        return 1.0, ["Same layout fingerprint"], []
    rt = templates.get(reference["template_id"])
    ot = templates.get(other["template_id"])
    if not rt or not ot:
        return 0.0, [], ["Layout evidence missing"]
    try:
        rf = set(json.loads(rt.get("features_json") or "[]"))
        of = set(json.loads(ot.get("features_json") or "[]"))
    except ValueError:
        return 0.0, [], ["Layout evidence missing"]
    union = rf | of
    if not union:
        return 0.0, [], ["Layout evidence missing"]
    jaccard = len(rf & of) / len(union)
    if jaccard >= 0.5:
        return round(jaccard, 2), [f"Similar structure ({round(jaccard * 100)}%)"], ["Different layout fingerprint"]
    return round(jaccard, 2), [], ["Different layout fingerprint"]


def similar_invoices(invoice_id: int) -> dict:
    reference = store.get(invoice_id)
    if not reference:
        return {"reference": None, "results": [], "insufficient_evidence": True}
    rex = reference.get("extraction") or {}
    templates = {t["id"]: t for t in store.templates_all()}
    results = []
    for other in store.completed_invoices(exclude_id=invoice_id):
        oex = other.get("extraction") or other
        supplier_score, signals, differences = _supplier_score(reference, other)
        layout_score, layout_signals, layout_diffs = _layout_score(
            reference, other, templates
        )
        signals.extend(layout_signals)
        differences.extend(layout_diffs)
        currency_match = str(rex.get("currency") or "").upper() == str(
            oex.get("currency") or ""
        ).upper()
        type_match = bool(rex.get("is_credit_note")) == bool(oex.get("is_credit_note"))
        if currency_match:
            signals.append("Same currency")
        else:
            differences.append("Different currency")
        if type_match:
            signals.append("Same document type")
        else:
            differences.append("Different document type")
        overall = round(
            supplier_score * 0.45
            + layout_score * 0.35
            + (1.0 if currency_match else 0.0) * 0.1
            + (1.0 if type_match else 0.0) * 0.1,
            2,
        )
        band = "high" if overall >= 0.85 else "medium" if overall >= 0.6 else "low"
        if overall >= 0.4:
            results.append(
                {
                    "invoice": {
                        "id": other["id"],
                        "filename": other.get("filename"),
                        "vendor": oex.get("vendor"),
                        "invoice_no": oex.get("invoice_no"),
                        "total": oex.get("total"),
                        "currency": oex.get("currency"),
                        "invoice_date": oex.get("invoice_date"),
                    },
                    "score": overall,
                    "band": band,
                    "supplier_score": supplier_score,
                    "layout_score": layout_score,
                    "signals": signals,
                    "differences": differences,
                }
            )
    results.sort(key=lambda r: r["score"], reverse=True)
    insufficient = not (
        reference.get("supplier_id") or reference.get("template_id")
    )
    return {
        "reference": {
            "id": reference["id"],
            "vendor": rex.get("vendor"),
            "invoice_no": rex.get("invoice_no"),
            "supplier_id": reference.get("supplier_id"),
            "template_id": reference.get("template_id"),
        },
        "results": results[:20],
        "insufficient_evidence": insufficient,
    }
