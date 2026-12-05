---
title: "AI usage"
description: "Where AI helped, where deterministic code made the decisions, and what stayed human."
icon: "robot"
---

I used AI heavily, and I want to be precise about where it helped and where it did not
decide anything.

## The split

| Job | Tool | What I did with the output |
|---|---|---|
| Read the invoice | `gemini-3.8-flash` through the gateway, `qwen3-vl-plus` as a second read | Fields only, with per-field confidence. Never a decision |
| Write the first draft of the backend, frontend and samples | Claude Code and an opencode agent, under my direction | Reviewed, ran, and rewrote where it was wrong |
| Write the check rules | Me, with AI assistance on the code | The rules and thresholds are mine; the tests prove them |
| Choose the model | Measured, not guessed | Nine samples, five fields, latency, in `docs/model_benchmark.json` |
| Review the code | AI reviewer, plus my own read | Kept the findings I agreed with and fixed the ones that mattered |
| Invoice chat | `claude-haiku-5-5` through the same gateway | Text only, streamed, scoped to one invoice, no decisions |
| Write these docs | AI draft from my notes | Edited to say what actually happened, including misses |

## The extraction prompt

The important instruction is:

> Return only what you can actually see. If a field is not legible or not present, return
> null for it. Never estimate, never infer a plausible value.

The model gets a strict JSON schema and a JSON-only retry if typed output is refused.
For PDFs the gateway converts up to five pages to images and sends them all, so a
two-page invoice does not lose its totals. A second model is called only when the first
leaves a required field missing or confidence below 0.75. Totals from two disagreeing
reads are marked low confidence, not silently picked.

## What I did not let the AI do

- It cannot mark an invoice safe. `backend/app/checks.py` has no model call in it.
- It cannot approve or reject. The decision endpoint takes a human decision and a reason.
- It cannot silently fill a gap. A missing invoice number stays missing and is blocked.
- It cannot hide a bad read. Every extraction carries an engine name and a confidence
  per field, and the UI shows both.

## Evidence

- Nine samples through the real API: 9 of 9 matched.
- Model benchmark: `gemini-3.8-flash` 45/45 fields at 9.31s median, `qwen3-vl-plus`
  45/45 at 15.79s, `gemini-4-argon` 39/45, local OCR 40/45.
- Twenty-one unit tests for arithmetic, VAT, dates, duplicates, confidence, threshold,
  credit notes and optional fields.
- Six-invoice load test with three concurrent uploads and two workers.

Details in `docs/VERIFICATION_LOG.md`.

## Honest limits

No AI output was accepted because it looked plausible. Where a read could not be
verified, the invoice is flagged. The local OCR path still fails the phone photo, which
is why that path is a fallback and never the default.
