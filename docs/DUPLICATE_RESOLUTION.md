---
title: "Duplicate resolution"
description: "Hard and fuzzy pairs, atomic resolution, audit events and approval-time revalidation."
icon: "copy"
---

Duplicate detection is deterministic and order-independent. It never calls a model.

![Two invoices with the duplicate copy marked](docs/images/duplicate-header.webp)

## Schema

Additive only.

### `duplicate_pairs`

| Column | Meaning |
|---|---|
| `id` | pair id |
| `invoice_a_id`, `invoice_b_id` | the pair, always stored with the lower id in `a` |
| `kind` | `hard` or `fuzzy` |
| `status` | `open`, `resolved_keep_a`, `resolved_keep_b`, `rejected_both`, `superseded`, `manually_superseded`, `closed` |
| `reason` | why the pair was flagged |
| `canonical_id` | the invoice kept when resolved |
| `resolved_reason`, `resolved_by`, `resolved_at` | explicit resolution audit |
| `created_at` | when the pair was created |

Unique on `(invoice_a_id, invoice_b_id)`.

### `duplicate_pair_events`

Append-only history for every pair: creation, escalation, resolution, reopening,
superseding, closing and imported snapshots for pairs that predate this table. The
current pair row is the working state; the event table is the audit trail. No event is
updated or deleted.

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
  -> resolved_keep_a / resolved_keep_b  (canonical selected, other is a marked duplicate)
  -> rejected_both                     (pending sides rejected in the same transaction)
  -> manually_superseded               (explicit audited removal)
  -> closed                            (both already decided, legacy remediation)

resolved_keep_a / resolved_keep_b
  -> open                               (explicit reopen, canonical must be rejected)
  -> manually_superseded                (explicit audited removal)

superseded                              (automatic stale-pair removal)
  -> open                               (reactivated if the pair matches again)
```

`open` pairs block approval for both invoices. Marked duplicates cannot be approved.
Already-recorded decisions are never rewritten automatically. Resolution refuses to
change an approved invoice.

## Atomic resolution

`store.resolve_pair_atomic` uses one `BEGIN IMMEDIATE` transaction that reads the pair,
reads both invoices, revalidates decision states, checks conflicting canonical choices,
performs a conditional pair update, updates invoice decisions when required, appends the
event, and commits. Any failed step rolls back the entire operation. A conditional update
that affects zero rows returns a conflict instead of pretending it succeeded.

`store.apply_decision` is also a single write transaction. It rechecks open and marked
duplicate pairs and writes the decision only if the invoice is still pending. A resolution
committed while an approval was in flight cannot be overwritten by that approval.

## Lifecycle

1. Each completed invoice is compared against every completed invoice.
2. Editing fields or re-reading triggers reconciliation for that invoice. Stale open
   or resolved pairs are superseded with an event; fuzzy pairs that become hard are
   escalated and reopened for review; superseded pairs can reactivate if the match comes back.
3. When the last job in a batch finishes, the whole batch is reconciled against all
   completed invoices, including other batches, then `reconciled_at` is set.
4. Approval first checks the batch has no active jobs. If it has none and was not
   reconciled, reconciliation runs before the decision.
5. Approval re-runs duplicate detection and its decision write is conditional in a
   database transaction. A new open pair blocks approval even with an override.
6. Resolution is explicit: keep this invoice, keep the other, reject both, reopen,
   supersede, close a legacy pair, or leave open. A reason is required for destructive
   lifecycle actions.
