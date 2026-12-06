---
title: "Issue log"
description: "Every real problem hit while building and testing, with cause, fix and verification."
icon: "bug"
---

Append-only log of every real problem hit while building and testing. It is the
raw material for the progress report: what broke, why, what changed, and how it
was verified. No issue is deleted when it is fixed.

## Summary

| Area | Count | Open |
|---|---:|---:|
| Model and extraction | 7 | 1 |
| Deterministic checks | 5 | 0 |
| UI and interaction | 6 | 0 |
| Queue and runtime | 3 | 0 |
| State and audit | 2 | 0 |
| Duplicate safety | 2 | 0 |
| Organization | 1 | 0 |
| Data modelling | 1 | 0 |

## How to add an entry

1. Append at the bottom when the symptom first appears, before fixing it.
2. Keep the invoice or sample name, engine, and exact check message.
3. State the root cause, not just the fix.
4. Record the verification and the commit.
5. Flip status to fixed only after a run or browser check.

---

## I-001: Vision engine not configured, everything ran on local OCR

- **Symptom:** `/api/health` showed gateway and Gemini false. Clean invoices were always `needs_review`.
- **Cause:** no valid model key in the environment, and the first Gemini key was rejected with 400.
- **Fix:** provider chain with gateway first, Gemini second, local OCR last. New app key wired into `.env`.
- **Verify:** health shows gateway true, model `gemini-3.8-flash`; end-to-end 9/9 on the regression set.
- **Status:** fixed.

## I-002: Rotated phone photo unreadable by local OCR

- **Symptom:** `photo.png` read as punctuation, total 10,000 instead of 600, status blocked.
- **Cause:** tesseract cannot handle the 7 degree skew and speckle in that sample without preprocessing.
- **Fix:** vision model is the primary reader; local OCR is fallback only and always flagged. No guessing.
- **Verify:** gateway reads the photo with low-confidence warning; local run still blocks it by design.
- **Status:** accepted limitation, documented.

## I-003: US invoice blocked by UK VAT rules

- **Symptom:** `clean-us-clean-simple.pdf` blocked with `Supplier VAT number looks invalid: 31-1234567`.
- **Cause:** the first policy assumed UK VAT for every invoice. A US EIN and 7.5 percent sales tax are not UK rules.
- **Fix:** country field plus country-aware tax rules. India GST/GSTIN, US EIN and 0-12 percent sanity range, UK VAT/VAT number. Currency fallback.
- **Verify:** US invoice rechecks to `needs_review` with only the legitimate old-date warning; tests cover IN, US, UK.
- **Commit:** `9387825`.
- **Status:** fixed.

## I-004: Swiggy invoice had no subtotal or GST total

- **Symptom:** `arithmeticCannot verify totals: figures missing` and `vat rateCannot verify Indian GST: figures missing`.
- **Cause:** the invoice has per-line taxable value and CGST/SGST, not one subtotal row. The schema had no line-level tax fields.
- **Fix:** line items carry `taxable_value`, `tax_rate`, `tax_amount`; arithmetic and VAT reconcile from line tax when the header split is absent.
- **Verify:** line-tax reconciliation unit test; re-read captured GST; totals reconcile.
- **Commit:** `d3ef98f`.
- **Status:** fixed.

## I-005: Swiggy handling fee had no tax split

- **Symptom:** after re-read, `Subtotal (99.19) + VAT (4.82) != total (111.0)`.
- **Cause:** the ₹7 handling fee is tax-inclusive but the PDF does not split it. Line amounts still sum to ₹111.
- **Fix:** when subtotal + VAT disagrees but all line amounts sum to the total, arithmetic passes with an explicit note about the unstated tax split.
- **Verify:** recheck returned `ready`; message says `One or more fee lines do not state a tax split.`
- **Commit:** `5fe76ed`.
- **Status:** fixed.

## I-006: Every line item showed a red cross

- **Symptom:** ready invoice, all line rows marked `✗`.
- **Cause:** frontend row math used `qty × unit` even when unit price was null, comparing against zero.
- **Fix:** check `qty × unit`, `qty × unit + tax`, or `taxable + tax`; show muted `–` when the row cannot be verified.
- **Verify:** Swiggy-shaped mock shows `✓` and `–`, no `✗`.
- **Commit:** `873abdf`.
- **Status:** fixed.

## I-007: 74px gap above the document preview

- **Symptom:** large empty band above the invoice in the review pane.
- **Cause:** old `position: sticky; top: 74px` remained while a later rule switched the pane to `position: relative`, so `top` acted as an offset.
- **Fix:** `top: 0`; moved PDF preview from native browser viewer to a backend-rendered page PNG.
- **Verify:** measured gap between `.review-split` and `.doc-pane` is `0`; no iframe.
- **Commit:** `5210257`, preview in `d3ef98f`.
- **Status:** fixed.

## I-008: Blocked banner did not say why

- **Symptom:** `Blocked — a duplicate or a failed check needs a human decision.`
- **Cause:** the banner used a generic sentence instead of the failed check messages.
- **Fix:** banner names the exact failure, lists up to two, and offers `Open invoice #N` for a duplicate.
- **Verify:** blocked duplicate mock shows the duplicate message and link.
- **Commit:** `f3fecea`.
- **Status:** fixed.

## I-009: Approve threw the page back to the top

- **Symptom:** clicking Approve at the bottom jumped the viewport upward with no visible result.
- **Cause:** re-render and scroll anchoring moved the page; the button gave no local feedback.
- **Fix:** inline decision result, preserve scroll on edits, then smooth scroll to the updated banner after a decision.
- **Verify:** scroll 915 before approve, 0 after smooth scroll; banner `Approved and recorded`.
- **Commit:** `d8bbd41`, `99d012c`.
- **Status:** fixed.

## I-010: Pagination placement and style

- **Symptom:** pagination floated directly under short tables, then a viewport-fixed bar, then a footer; dropdown and controls did not match.
- **Cause:** no fixed table panel; fixed positioning was also trapped by the page transition transform.
- **Fix:** fixed-height table panel, scroll inside it, pagination as a top bar in the panel, 30px controls and custom select chevron.
- **Verify:** panel height 500 with 23 rows, pagination above body, zero-match filter keeps panel and pagination in place.
- **Commit:** `ff07671`, `0497f00`.
- **Status:** fixed.

## I-011: Amazon free shipping blocked

- **Symptom:** `Line 'Shipping Charges': 1.0 x 11.3 != 0.0.`
- **Cause:** the PDF prints `Unit Price 11.30`, `Discount -11.30`, `Net 0`. The schema had no discount field, so the row looked impossible.
- **Fix:** line items carry `discount`; row formula is `qty × unit + discount`, then tax. UI shows a Discount column.
- **Verify:** unit test for a discounted shipping line passes; existing Amazon record needs `Re-read document` or a fresh upload to capture the discount.
- **Commit:** `34e4be0`.
- **Status:** fixed and covered by the line-discount regression test. The historical Amazon row predates the fix; a fresh upload or re-read exercises it.

## I-014: Amazon line total included tax that was not on the line

- **Symptom:** after discounts were captured, `Line 'Mi Earphone...': 2.0 x 338.14 != 798.0.`
- **Cause:** the line showed a net taxable value of 676.28 and a gross total of 798.00, but no line-level tax amount. The tax sat in the header CGST/SGST columns only.
- **Fix:** when a line has no tax but its taxable value equals qty x unit + discount, and the header totals plus all line taxables and amounts reconcile, accept the gross line with an explicit note.
- **Verify:** Amazon rechecked to `needs_review` with `arithmetic pass ... Some gross lines do not state line-level tax.` The only remaining warning is the 2020 invoice date.
- **Status:** fixed.

## I-015: Multi-invoice PDF silently read only the first invoice

- **Symptom:** `hard-multiple-invoices-2.pdf` (two different invoices in one PDF) extracted the first invoice perfectly and ignored the second.
- **Cause:** the schema asked for one invoice and had no document count, so there was nothing to flag.
- **Fix:** extraction returns `document_count`, `multiple_invoices` and `page_count`; a new `single-document` check blocks a file that contains more than one invoice. A deterministic PDF text pass counts distinct invoice numbers, so detection does not depend on the model.
- **Verify:** 40 tests pass. The hard PDF counts 2 invoice numbers; the multipage single invoice counts 1. New uploads are blocked before approval.
- **Status:** fixed. The earlier test record was approved before the heuristic existed, so it is stale; re-uploading the file shows the block.

## I-016: One status field represented processing, validation and decision

- **Symptom:** an overridden, approved invoice still reported `status: blocked` internally.
- **Cause:** `status` was asked to mean both the validation result and the final business outcome.
- **Fix:** API and UI now read `processing_state`, `validation_state` and `decision_state`. Legacy `status` stays as a compatibility alias.
- **Verify:** Flipkart reads `processing completed`, `validation blocked`, `decision overridden`; queue and dashboard show Overridden / Approved consistently.
- **Commit:** `b8b6de3`.
- **Status:** fixed.

## I-017: Warning approvals needed no reason

- **Symptom:** an invoice with warnings could be approved without a note, weakening the audit trail.
- **Cause:** only blocked approvals required an override plus reason.
- **Fix:** backend rejects warning approvals without a reason; the UI marks the reason required and disables Approve until it is filled.
- **Verify:** integration test gets `422` without a reason and `200` with one.
- **Commit:** `b8b6de3`.
- **Status:** fixed.

## I-018: Credit-note sign was being judged as a wrong value

- **Symptom:** three public benchmark misses on `credit-note-minus-za`: expected `7010.28`, got `-7010.28`.
- **Cause:** the evaluation compared the printed signed value against an answer key that stores positive accounting amounts. Flattening the sign would fix the score but destroy source fidelity.
- **Fix:** extraction keeps the printed sign and now also returns `transaction_direction`, `normalized_subtotal`, `normalized_vat_amount`, `normalized_total` and line `normalized_amount`. Evaluation scores source fidelity and accounting interpretation separately.
- **Verify:** source 146/149 (98.0%), accounting 149/149 (100%), direction 17/17, line F1 0.941 source and 1.0 accounting. Unit test keeps `total=-180` and `normalized_total=180` with `credit`.
- **Commit:** `1eeb4f6`.
- **Status:** fixed.

## I-019: Batch duplicate outcomes depended on processing order

- **Symptom:** a two-file batch approved `duplicate_same_number.pdf` and blocked `clean.pdf`, because the duplicate finished first.
- **Cause:** duplicate checks looked only at siblings completed at that moment, so the first file won by timing.
- **Fix:** `duplicate_pairs` table, batch finalisation reconciliation, pair-based checks that flag both sides, decision-time revalidation, batch reconciliation gate and explicit resolution actions.
- **Verify:** 59 tests, including both orderings, fuzzy pairs, cross-batch, approved duplicates, active-batch approval gate, canonical selection and reject-both.
- **Commit:** `5e0fa10`.
- **Status:** fixed.

## I-020: Duplicate resolution was not transactional and pairs went stale

- **Symptom:** concurrent resolve requests could both report success; canonical choices could contradict across overlapping pairs; stale pairs blocked corrected invoices; rejected canonical invoices left pairs permanently unapprovable.
- **Cause:** pair and invoice reads happened outside a write transaction, a conditional update never checked its rows, and reconciliation only inserted pairs, never superseded or escalated them.
- **Fix:** `resolve_pair_atomic` and `apply_decision` use `BEGIN IMMEDIATE` transactions; pair events are append-only; stale pairs are superseded with audit; fuzzy-to-hard reopens the pair; reopen, supersede and close actions cover the lifecycle.
- **Verify:** 71 tests, including concurrent resolutions, approval and rejection races, zero-row conditional updates, canonical conflicts, fuzzy correction both ways, re-read identity changes, reopen, close, legacy approvals and forced rollback.
- **Commit:** `f56311a`.
- **Status:** fixed.

## I-021: Smart Organization evidence is structural, not visual

- **Symptom:** the layout fingerprint can only use extracted structure because no page dimensions, field coordinates, header text or OCR boxes are stored today.
- **Cause:** extraction stores fields and line items, not the source layout.
- **Fix:** use deterministic structural tokens and keep confidence bands explicit. Vendor identity is separate from template identity.
- **Verify:** tests cover vendor variations, conflicting tax ids, multiple layouts, shared layouts, manual confirmation, re-read and failed processing.
- **Status:** accepted limitation. Advanced visual fingerprints would require storing box coordinates and a measured benefit first.

## I-012: Duplicate race and SQLite lock under two workers

- **Symptom:** concurrent jobs could both pass duplicate detection; `database is locked` appeared during early worker startup.
- **Cause:** check-and-insert was not serialised, and every connection tried to switch journal mode.
- **Fix:** one duplicate lock around check and save; initialise WAL and schema once, not per connection.
- **Verify:** queue and duplicate integration test, real duplicate flow, load test with 2 workers.
- **Commit:** queue foundation commit.
- **Status:** fixed.

## I-013: White screen from React not defined

- **Symptom:** blank page, console `ReferenceError: React is not defined`.
- **Cause:** JSX compiled in classic mode without the React import.
- **Fix:** Vite `esbuild.jsx = 'automatic'`.
- **Verify:** page renders, no console errors.
- **Status:** fixed.

## I-022: Blurry freight invoice blocked by rigid subtotal plus VAT

- **Symptom:** `goods_invoice__blur.pdf` was blocked with `Subtotal (2610.0) + VAT (208.8) != total (2908.8).`
- **Cause:** the blurry scan skipped the printed `$90.00` freight row, the extraction schema had no freight or adjustment fields, and the arithmetic check only knew `subtotal + VAT`.
- **Fix:** extract `freight_amount`, `other_charges` and `invoice_discount`; arithmetic now includes those fields. When the gap is unitemised but the line amounts still reconcile to the subtotal, the gap is reported as an additional charge instead of blocking the invoice.
- **Verify:** `INV-G-05217` rechecked to ready with `Subtotal and VAT leave an additional charge of 90.00. The totals reconcile.` Two regression tests cover an extracted freight amount and an unitemised gap.
- **Status:** fixed.

## Template

```markdown
## I-0XX: Short title

- **Symptom:**
- **Cause:**
- **Fix:**
- **Verify:**
- **Commit:**
- **Status:** open | fixed | accepted limitation
```
