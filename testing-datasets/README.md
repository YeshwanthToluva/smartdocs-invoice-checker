# Testing datasets

Evaluation data, kept separate from the app's upload directory and from
`samples/`, which stays the fixed regression fixture.

| Folder | Source | Slice | Licence | What it proves |
|---|---|---|---|---|
| `synthetic/` | this repo, `samples/generate_invoices.py` | 9 | ours | checks, queue and UI regression |
| `drew_ipp/` | `drew-ipp/invoice-extraction-benchmark` | 11 | CC BY 4.0 | clean, scan, photo, handwriting, credit, tax, multipage, freight, hard |
| `hyperbots/` | `hyperbots-inc/synthetic-invoice-extraction` | 6 | CC BY 4.0 | six layouts and countries, line items |
| `fatura/` | `mathieu1256/FATURA2-invoices` | 4 | CC BY 4.0 | layout robustness only, no header answer key |

Everything here is synthetic. `drew_ipp` and `hyperbots` have labelled answer
keys and can be scored. `fatura` has token and bbox tags, so it is used to find
layout failures, not to claim field accuracy.

The app keeps using `samples/` for the one-click sample button. This folder is
for evaluation, not for serving uploads.

## Private test documents

Put real invoices in `testing-datasets/private/`. It is gitignored, so they stay out of the repository and screenshots. Uploading through the UI also keeps the file in `data/`, which is gitignored.
