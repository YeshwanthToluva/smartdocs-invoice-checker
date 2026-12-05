"""Run every sample through the real API and diff against samples/expected.json.

Usage:  .venv/bin/python scripts/verify.py [--base-url URL]

With no --base-url it starts uvicorn on port 8123 against a throwaway data dir,
so runs never contaminate your local queue. Exit code 1 if any sample misses.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.checks import normalise_vendor  # noqa: E402
EXPECTED = json.loads((ROOT / "samples" / "expected.json").read_text())
NUMBER_FIELDS = ("total", "vat_amount", "subtotal")


def get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=120) as r:
        return json.loads(r.read())


def post(url: str, body: dict | None = None) -> dict:
    data = json.dumps(body or {}).encode()
    req = urllib.request.Request(
        url, data=data, method="POST", headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read())


def wait_done(base: str, invoice_id: int) -> dict:
    for _ in range(120):
        rec = get(f"{base}/api/invoices/{invoice_id}")
        if rec.get("status") != "processing":
            return rec
        time.sleep(1)
    raise SystemExit(f"invoice {invoice_id} never finished processing")


def wait_up(base: str) -> dict:
    for _ in range(120):
        try:
            return get(base + "/api/health")
        except Exception:
            time.sleep(1)
    raise SystemExit("server did not start")


def compare(name: str, exp: dict, got: dict) -> list[str]:
    problems: list[str] = []
    ex = got.get("extraction") or {}
    for field in ("vendor", "invoice_no", "invoice_date"):
        want, have = exp.get(field), ex.get(field)
        if want is None:
            continue
        if field == "vendor":
            ok = normalise_vendor(str(have or "")) == normalise_vendor(want)
        else:
            ok = str(have or "").strip() == str(want)
        if not ok:
            problems.append(f"{field}: want {want!r}, got {have!r}")
    for field in NUMBER_FIELDS:
        want = exp.get(field)
        if want is None:
            continue
        have = ex.get(field)
        if have is None or abs(float(have) - float(want)) > 0.02:
            problems.append(f"{field}: want {want}, got {have}")

    want_status = exp["expect_status"]
    status = got["status"]
    allowed = (
        ("ready", "needs_review")
        if want_status == "ready_or_needs_review"
        else (want_status,)
    )
    if ex.get("engine") == "local" and want_status in ("ready", "ready_or_needs_review"):
        allowed = ("ready", "needs_review")
    if status not in allowed:
        problems.append(f"status: want {want_status}, got {status}")

    fired = {c["id"] for c in got.get("checks", []) if c["level"] in ("warn", "fail")}
    for cid in exp.get("expect_checks", []):
        if cid not in fired:
            problems.append(f"check {cid} did not fire (fired: {sorted(fired)})")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="")
    args = ap.parse_args()

    proc = None
    tmpdir = None
    base = args.base_url.rstrip("/")
    if not base:
        tmpdir = tempfile.mkdtemp(prefix="smartdocs-verify-")
        env = {
            **os.environ,
            "DATA_DIR": tmpdir,
            "PYTHONPATH": str(ROOT / "backend"),
        }
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                "8123",
                "--log-level",
                "warning",
            ],
            cwd=str(ROOT),
            env=env,
        )
        base = "http://127.0.0.1:8123"

    try:
        health = wait_up(base)
        print(
            "engines:",
            ", ".join(k for k, v in health["engines"].items() if v) or "none",
        )
        rows = []
        failures = 0
        # sorted: clean.pdf lands before the duplicate samples that rely on it
        for name in sorted(EXPECTED):
            created = post(base + "/api/invoices/sample", {"name": name})
            got = wait_done(base, created["id"])
            problems = compare(name, EXPECTED[name], got)
            failures += bool(problems)
            ex = got.get("extraction") or {}
            rows.append(
                {
                    "sample": name,
                    "engine": ex.get("engine"),
                    "status": got.get("status"),
                    "expected": EXPECTED[name]["expect_status"],
                    "vendor": ex.get("vendor"),
                    "total": ex.get("total"),
                    "fired": [
                        c["id"] for c in got.get("checks", []) if c["level"] != "pass"
                    ],
                    "problems": problems,
                }
            )
            flag = "FAIL" if problems else "ok  "
            print(f"{flag} {name:28} {got.get('status'):12} engine={ex.get('engine')}")
            for p in problems:
                print(f"       - {p}")

        report = ROOT / "docs" / "verification_report.json"
        report.write_text(json.dumps(rows, indent=2))
        print(f"\n{len(rows) - failures}/{len(rows)} samples matched; report: {report}")
        return 1 if failures else 0
    finally:
        if proc is not None:
            proc.terminate()
            proc.wait(timeout=10)
        if tmpdir:
            import shutil

            shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
