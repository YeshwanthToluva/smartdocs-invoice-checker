"""Invoice reading: gateway vision first, then Gemini, then local. Never raises."""

from __future__ import annotations

import logging

from app.extract import gateway, gemini, local
from app.extract.invoice_schema import ExtractionError, InvoiceExtraction

log = logging.getLogger("smartdocs.extract")

ENGINES = (("Gateway", gateway), ("Gemini", gemini))


def read_invoice(data: bytes, filename: str, content_type: str) -> InvoiceExtraction:
    notes: list[str] = []
    configured = False
    for name, engine in ENGINES:
        if not engine.available():
            continue
        configured = True
        try:
            return engine.extract(data, filename, content_type)
        except ExtractionError as exc:
            notes.append(exc.message)
            log.warning("%s extraction failed: %s", name, exc.message)
        except Exception as exc:  # noqa: BLE001 - never block an upload
            notes.append("Invoice reading failed.")
            log.exception("Unexpected %s failure: %s", name, exc)
    note = (
        "No invoice-reading key is configured, so this was read locally."
        if not configured
        else f"{notes[0]} Read locally instead."
    )
    try:
        result = local.extract(data, filename, content_type)
        result.engine_note = f"{note} {result.engine_note}".strip()
        return result
    except ExtractionError as exc:
        return InvoiceExtraction(engine="none", engine_note=exc.message)
    except Exception:  # noqa: BLE001
        log.exception("Unexpected local failure")
        return InvoiceExtraction(
            engine="none",
            engine_note="This file could not be read. Enter the details by hand.",
        )


__all__ = ["read_invoice", "InvoiceExtraction", "ExtractionError"]
