# Duplicate detection and resolution

Duplicate detection is deterministic and order-independent. It never calls a model.

## Schema

Additive only.

### `duplicate_pairs`

| Column | Meaning |
|---|---|
| `id` | pair id |
| `invoice_a_id`, `invoice_b_id` | the pair, always stored with the lower id in `a` |
| `kind` | `hard` or `fuzzy` |
| `status` | `open`, `resolved_keep_a`, `resolved_keep_b`, `rejected_both` |
| `reason` | why the pair was flagged |
| `canonical_id` | the invoice kept when resolved |
| `resolved_reason`, `resolved_by`, `resolved_at` | explicit resolution audit |
| `created_at` | when the pair was created |

Unique on `(invoice_a_id, invoice_b_id)`.

### `batches.reconciled_at`

Null until the final job in a batch finishes and duplicate reconciliation has run.
This is not used to infer document state; it is a gate for final approval.

## Detection

- Hard: same file hash, or same normalised vendor and normalised invoice number.
- Fuzzy: same vendor, same total within 0.02, invoice dates within 30 days, different
  invoice number.

Both sides of every match get a pair and are flagged. Neither side is chosen as
canonical automatically. Processing order and invoice date never decide the winner.

## State transitions

```text
open
  -> keep_a / keep_b   (canonical selected, other becomes a marked duplicate)
  -> reject_both       (both decisions rejected with a reason)
  -> open              (leave unresolved)
```

`open` pairs block approval for both invoices. Marked duplicates cannot be approved.
Already-recorded decisions are never rewritten automatically. Resolution refuses to
change a decided invoice and asks for manual remediation instead.

## Lifecycle

1. Each completed invoice is compared against every completed invoice.
2. When the last job in a batch finishes, the whole batch is reconciled against all
   completed invoices, including other batches, then `reconciled_at` is set.
3. Approval first checks the batch has no active jobs. If it has none and was not
   reconciled, reconciliation runs before the decision.
4. Approval re-runs duplicate detection atomically against all completed invoices.
   A new open pair blocks approval even with an override.
5. Resolution is explicit: keep this invoice, keep the other, reject both, or leave open.
