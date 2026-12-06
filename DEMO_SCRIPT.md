# SmartDocs demo script

Target length: 4 minutes 30 seconds.

## Before recording

- App is running at http://localhost:8000.
- Browser: 1440x900 or 1920x1080, zoom 100 percent, bookmarks bar hidden.
- Two tabs: app and http://localhost:8000/api/health.
- Terminal: font 18, no previous commands visible.
- Close Slack, mail and notifications.
- Move the mouse slowly. Pause for one second after each screen change.
- Do not send a new chat message. The saved chat on Airtel-wifi-4 is enough.
- If you record the optional upload segment, do it after recording starts so the processing state is visible.

## 0:00 to 0:15 - Opening

**Screen:** Dashboard.

**Say:** "Hi, I'm Yeshwanth. This is SmartDocs, a council invoice checker built around one failure: an invoice was paid twice because two people checked two different copies, and no screen connected them."

## 0:15 to 0:35 - The rule and the problem

**Screen:** Stay on Dashboard. Point at the metrics.

**Say:** "The rule is simple: the model reads, deterministic code decides, and the clerk approves. The dashboard shows volume, reader mix and recent activity. Everything after extraction is plain Python with tests."

## 0:35 to 0:55 - Questions and assumptions

**Screen:** Click My invoices, then pause on the queue filters. Do not open an invoice yet.

**Say:** "The brief left real questions. I documented the answers and my assumptions: India, the UK and the US use different tax rules; duplicates need a hard and a fuzzy rule; there is no PO feed or vendor master; one clerk runs the demo; and SQLite is sized for hundreds of invoices a week. Before a pilot I would ask who signs off an override, what data can leave the estate, retention, and separation of duties."

## 0:55 to 1:40 - The review screen

**Screen:** Open the first queue row, Airtel-wifi-6. Scroll slowly through the document, extracted fields and checks. Open View decision, pause, then close it.

**Say:** "Every upload becomes a durable job. The review screen puts the document, the fields the reader saw, confidence, nine deterministic checks and the decision in one place. Ready means every check passed. A warning needs a reason to approve. A blocked invoice needs an explicit override and a reason. The clerk can correct a field, and every edit is logged. A mistaken decision can also be reopened with an audit reason."

## 1:40 to 2:10 - Duplicate safety

**Screen:** Open Invoice comparison. Choose invoice 22 on the left and invoice 18 on the right. Scroll the field and line differences.

**Say:** "Duplicate safety is the heart of the product. A hard pair is the same file hash or the same vendor and invoice number. A fuzzy pair is the same vendor, total within two cents, dates within thirty days, with a different number. Both sides are flagged, an open pair blocks approval, and resolution and decision writes are atomic. The tests cover concurrent resolutions, approval races and reopen paths."

## 2:10 to 2:35 - Batches and reliability

**Screen:** Open Batches, then batch number two. Scroll the documents and counts.

**Say:** "Batches are one row per file with independent jobs. The queue lives in SQLite, retries with backoff, dead-letters after three attempts, and requeues work left running by a crash. Idempotency keys stop a client retry from creating a second invoice. The batch gate waits for duplicate reconciliation before approval."

## 2:35 to 2:55 - Organization

**Screen:** Open Organization. Pause on the vendor and template cards. Click All vendors, scroll once, then click Organization.

**Say:** "Smart Organization groups vendors and structural layouts with no model call. Vendor matching uses tax id, normalized name, then a conservative fuzzy suggestion. Layout fingerprints exclude values and currency. A manual vendor confirmation survives re-read and edit."

## 2:55 to 3:20 - Invoice chat

**Screen:** Click My invoices, search Airtel-wifi-4, open it, then scroll to the saved conversation.

**Say:** "The assistant is scoped to one invoice. It receives the fields, checks, duplicates and organization context. It can explain evidence, but it cannot approve, reject, override or claim an invoice is safe to pay. Conversations are saved per invoice but are not part of the financial audit trail."

## 3:20 to 3:50 - Evidence

**Screen:** Switch to the terminal. Run:

```bash
cd ~/smartdocs-invoice-check/backend
../.venv/bin/python -m pytest -v --tb=short
```

Wait for the green result, then show the health tab.

**Say:** "The backend suite is 94 tests. Nine generated invoices matched their expected fields, status and fired checks. Seventeen public labelled documents scored 98 percent on printed source fields and 100 percent on accounting fields. The forced fallback scored 147 out of 149 and fixed nothing, so the primary stays default. FATURA layout survival was four out of four. One real validation false positive on a credit note was found and fixed with a regression test. Docker and Render both report a healthy API."

## 3:50 to 4:20 - Next

**Screen:** Return to the Dashboard. Slow final pause.

**Say:** "The deliberate missing pieces are real council invoices, Postgres and object storage, authentication and roles, retention and payment export. The current build proves the read, check, duplicate and human decision loop with a small stack. The README and the docs site hold the questions, assumptions, evidence and the exact run steps. Thank you."

## End card

Show for two seconds:

```text
SmartDocs Invoice Checker
Yeshwanth Toluva
Repo: github.com/YeshwanthToluva/smartdocs-invoice-checker
Live: smartdocs-invoice-checker.onrender.com
Docs: student-8b2cfb51.mintlify.site
```

## Optional upload insert, about 25 seconds

Use this instead of opening an existing invoice if you want to show intake live.
Do not rehearse it with model credits. Rehearse the clicks, then record one real upload.

**Screen:** New invoice. Drag or choose a fresh invoice.

**Say:** "The browser posts the file and gets a 202 immediately. The API checks type and size, stores the file, creates an invoice row and queues a durable job. The review page opens while the worker reads the page."

**Screen:** Let the pipeline show reading, checking and preparing. Pause on the processing review.

**Say:** "The vision model extracts fields and confidence. The checks are plain Python, not another model opinion. When the job finishes, the fields and checks appear without a refresh. A missing field or low confidence stays visible. A failed check blocks approval. Nothing is auto-approved."

**Screen:** Stay on the finished review. Point at the status and checks.

**Say:** "If the same file or the same vendor and invoice number appears again, it becomes a duplicate pair, not a second independent payable invoice. A client retry with the same idempotency key returns the original invoice instead of creating another."
