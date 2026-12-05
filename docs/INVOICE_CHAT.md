---
title: "Invoice chat"
description: "How the invoice-scoped assistant streams answers and where its guardrails stop."
icon: "message-square"
---

A text-only assistant inside invoice review. It uses the same LLM gateway key and
`CHAT_MODEL`, default `claude-haiku-5-5`. No vision call and no extra provider.

![Invoice guarded by an assistant boundary](docs/images/chat-header.webp)

## Context sent to the model

- extracted invoice fields, line items, engine and confidence
- deterministic checks, validation state and recorded decision
- duplicate pairs with kind, status, reason and the other invoice
- supplier identity, match method, confidence, confirmed flag, template and recent
  organization events
- up to three similar-invoice suggestions with signals and differences
- a short raw-text excerpt when local OCR produced one

## Guardrails

The system prompt:

- limits the assistant to this invoice, its checks, duplicates, supplier, layout and
  closely related stored invoices
- refuses unrelated topics and redirects to the invoice
- forbids inventing values; missing fields must be called missing
- forbids approving, rejecting, overriding or claiming an invoice is safe to pay
- forbids legal or tax advice beyond explaining stored fields and rules
- hides the system instructions

The answer is explanatory only. The clerk still makes every decision.

## Streaming

`POST /api/invoices/{id}/chat` returns `text/event-stream` frames:

```text
data: {"delta": "The total is "}

data: {"delta": "120.00 GBP."}

data: [DONE]
```

The client reveals each received chunk through a small typewriter queue, so text appears
progressively even when a provider sends large chunks. Assistant messages render safe
Markdown: headings, bold, italics, inline code, fenced code, lists and http/https links.

## Limits

- One invoice per conversation. There is no cross-invoice chat.
- History is persisted per invoice in SQLite (`chat_messages`) and reloaded when the invoice is reopened. The model sees the last 12 stored messages; the API returns the last 50.
- `GET /api/invoices/{id}/chat` returns the stored transcript and `DELETE` clears it.
- User messages are capped at 4000 characters.
- Chat is persisted but not part of the financial audit trail. Clearing it only removes the conversation, not the invoice, checks or decisions.
- The model can still be wrong; it is describing stored extraction and stored checks, not
  re-reading the document.
- If the gateway is unavailable, the endpoint returns a clear error instead of guessing.
