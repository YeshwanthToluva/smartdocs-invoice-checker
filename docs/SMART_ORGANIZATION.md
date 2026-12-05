---
title: "Smart Organization"
description: "Vendor identity, structural templates and manual confirmation without touching decisions."
icon: "folder-tree"
---

Smart Organization is a deterministic layer over stored extractions. It never calls a
model, never changes financial values and never approves, rejects or resolves duplicates.

![Vendor matching and layout fingerprints](/docs/diagrams/vendor-organization.png)

## Plan

1. Add suppliers, templates and organization events, plus nullable organization columns
   on invoices. Additive migration only.
2. Supplier identity: tax id first, then normalized name, then a guarded fuzzy name
   suggestion. Conflicts never merge silently.
3. Layout fingerprint: deterministic structural tokens from page count, line count
   bucket, field presence and line-item field presence. Values, currency, supplier and
   document type are not part of the fingerprint.
4. Organization lifecycle: compute after extraction, re-read or edit. Manual supplier
   confirmation survives reprocessing.
5. API and a first-class Organize section in the UI.

## Data model

- `suppliers`: display name, normalized name, normalized tax id, timestamps.
- `templates`: unique deterministic fingerprint, human label, feature JSON, timestamp.
- `organization_events`: append-only audit for manual supplier confirmations and
  corrections.
- `invoices`: nullable `supplier_id`, `supplier_match_method`, `supplier_confidence`,
  `supplier_confirmed`, `template_id`, `layout_fingerprint`.

## Supplier confidence

| Evidence | Band | Behaviour |
|---|---|---|
| Exact normalized tax id | High 0.98 | Group automatically |
| Exact normalized vendor name, no conflicting tax id | High 0.95 | Group automatically |
| Fuzzy normalized name ratio at least 0.92, no tax conflict | Medium 0.65-0.85 | Suggested, clerk can confirm |
| Same name but different tax ids | Low | New supplier, never merged |
| Missing vendor and tax id | Unassigned | No automatic supplier |

Legal suffixes, punctuation, case and spacing are normalized for matching. The original
extracted vendor string remains in the invoice extraction.

## Layout fingerprint

Tokens include page count, line-count bucket, presence of PO/due date/tax id, and the
presence of qty, unit price, discount, taxable value and tax on line items. Tokens are
sorted, hashed and stored. Template features are kept for explanation.

The fingerprint does not include financial values, currency, supplier or document type.
Two suppliers can share a template. One supplier can have many templates.

## Similarity used by invoice chat

The invoice assistant can mention closely related stored invoices. There is no
separate reference-discovery screen.

- Supplier score: same supplier id, or same tax id, or normalized name, or suggestion.
- Layout score: exact fingerprint 1.0, otherwise token Jaccard.
- Currency: exact match.
- Document type: invoice vs credit note.
- Overall score is a weighted sum, never a single opaque model score.
- Bands: high at 0.85, medium at 0.60, otherwise low.

## Manual corrections

A correction sets the invoice's supplier, method `manual`, confidence 1.0 and
`supplier_confirmed = 1`, and writes an organization event with the reason. Re-read and
edit keep that assignment. Automatic matching never overwrites a confirmed assignment.

## Limits

- No field coordinates, page dimensions, header text or OCR boxes are stored today, so
  the fingerprint is structural and coarse.
- Fuzzy matching is deliberately conservative and name-based.
- A supplier can have a single canonical tax id in this model.
- Template similarity can group invoices that share structure but not a visual layout.
- Manual merge across many invoices is not a bulk operation.
