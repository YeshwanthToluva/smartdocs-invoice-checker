---
title: "Questions and assumptions"
description: "The questions a council would ask, and the assumptions that kept the build small."
icon: "circle-help"
---

I would rather write these down than silently guess. Each assumption is the one that
kept the build small; each question is what I would ask in the first week with a real
finance team.

| Question | Assumption I used | Why | If the answer is different |
|---|---|---|---|
| Country, currency and VAT rules? | India, US and UK are first-class. The reader returns a country code; rules fall back to currency. India uses GST and GSTIN, the US uses a 0-12 percent sales tax sanity range and EIN, the UK uses VAT 0/5/20 and a UK VAT number | Those were the three markets requested. Local tax law is too varied to infer from currency alone | US state rules and a supplier master would be the next step. The rules live in `backend/app/checks.py` |
| Is there a supplier master or vendor list? | No. Normalise names (strip Ltd, Limited, punctuation, case) | A vendor list was out of scope for a day | Add a suppliers table and match on a supplier id. The duplicate check becomes stronger |
| What approval threshold applies? | Over GBP 10,000 gets a warning and a second look, never an auto-block | Small enough to demo, cautious enough for public money | Change the threshold in `check_amount_threshold` |
| Do we match to purchase orders? | Show the PO number if present, do not enforce a match | No PO feed was provided | Add a PO table and a three-way match check |
| Which payment system, and what export format? | JSON now, CSV a small addition | The brief was about reading and checking, not paying | Add `/api/export.csv`; the invoice object already has every field |
| Retention and GDPR for uploaded invoices? | Files and SQLite live on the server volume; delete on request; no training on the data | No data processor agreement exists in a take-home | Add a retention job and a delete endpoint before real use |
| Can invoice data go to a third-party AI? | Configurable engine, with a local OCR fallback that sends nothing | Public-sector data often cannot leave the estate | Set `DATA_DIR` and run with no gateway or Gemini key; the app still works |
| What volume? | Hundreds a week, processed one at a time | Sequential is enough for one clerk | Add a queue and a worker; the API does not change |
| Who clerks and who approves? Is separation of duties needed? | One role for the demo; every edit and decision is logged | Auth and roles were explicitly out of scope | Add SSO, roles, and a rule that the clerk cannot approve their own upload |
| How did the double payment happen: same number, or a retyped number? | Both, so there is a hard check and a fuzzy warning | The brief named the duplicate as the headline | If only exact numbers matter, the fuzzy warning can be removed; if retyping is common, tune the 30 day window |
| Are credit notes part of the flow? | Yes, flagged for refund handling and never treated as a payable invoice | A credit note appeared in the sample set | Give credit notes their own queue or auto-match them to the original invoice |
| What counts as "recent enough" to pay? | Invoice older than 12 months gets a warning | Common finance control | Change the day count in `check_dates` |

## Things I deliberately did not build

- Login, roles, or an approval chain. One clerk for the demo.
- A payment run or bank file.
- A workflow engine. Status is derived from checks, not stored as a state machine.
- Email ingestion. Upload is the only intake.
- Postgres. SQLite is enough for the stated volume.

## Questions I would ask before a pilot

1. What is the real duplicate rule: exact invoice number, or also near matches on amount
   and date? Who signs off on an override?
2. Does the council need every field retained, or only the ones used for payment?
3. Which engine is allowed to see the document, and does the contract allow a US-hosted
   model?
4. What is the retention period, and who can delete an invoice?
5. Should a clerk be able to approve an invoice they uploaded?
6. Which payment system receives the approved invoice, and in what format?
7. Are credit notes and self-billing invoices in scope from day one?
