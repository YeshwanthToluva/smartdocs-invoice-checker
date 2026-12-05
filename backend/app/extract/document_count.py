"""Count distinct invoice numbers in a PDF without calling a model."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

INVOICE_NO_RE = re.compile(
    r"invoice\s*(?:number|no\.?|#|ref(?:erence)?)\s*[:#]?\s*([A-Z0-9][A-Z0-9/_-]{2,})",
    re.I,
)


def invoice_count_from_pdf(path: Path) -> int | None:
    try:
        out = subprocess.run(
            ["pdftotext", "-layout", str(path), "-"],
            capture_output=True,
            timeout=30,
            check=False,
        ).stdout.decode("utf-8", "replace")
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    numbers = {
        m.group(1).strip().upper()
        for m in INVOICE_NO_RE.finditer(out)
        if any(ch.isdigit() for ch in m.group(1))
    }
    return len(numbers) if numbers else None
