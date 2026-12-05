"""Small load test: upload a batch, poll every invoice, report latency and status.

This is deliberately not a benchmark harness. It answers one question: does the
queue and the worker pool cope with a realistic drop of invoices without
blocking the API?

    .venv/bin/python scripts/load_test.py --count 12 --concurrency 3
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = [
    "clean.pdf",
    "bad_maths.pdf",
    "vat_mismatch.pdf",
    "credit_note.pdf",
    "missing_number.pdf",
    "multipage.pdf",
]
MEDIA = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg"}


def start_server() -> tuple[subprocess.Popen, str, tempfile.TemporaryDirectory]:
    tmp = tempfile.TemporaryDirectory(prefix="smartdocs-load-")
    env = {**os.environ, "DATA_DIR": tmp.name, "PYTHONPATH": str(ROOT / "backend")}
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8124",
            "--log-level",
            "warning",
        ],
        cwd=str(ROOT),
        env=env,
    )
    return proc, "http://127.0.0.1:8124", tmp


async def wait_ready(base: str) -> None:
    async with httpx.AsyncClient(timeout=10) as client:
        for _ in range(120):
            try:
                r = await client.get(base + "/api/health")
                if r.status_code == 200:
                    return
            except Exception:
                pass
            await asyncio.sleep(1)
    raise SystemExit("server did not start")


async def one_upload(client: httpx.AsyncClient, base: str, index: int) -> dict:
    name = SAMPLES[index % len(SAMPLES)]
    path = ROOT / "samples" / name
    data = path.read_bytes()
    started = time.time()
    r = await client.post(
        base + "/api/invoices",
        files={"file": (name, data, MEDIA[path.suffix.lower()])},
        headers={"Idempotency-Key": f"load-{index}-{time.time_ns()}"},
    )
    r.raise_for_status()
    invoice = r.json()
    invoice_id = invoice["id"]
    for _ in range(300):
        if invoice.get("status") != "processing":
            break
        await asyncio.sleep(0.5)
        invoice = (await client.get(f"{base}/api/invoices/{invoice_id}")).json()
    return {
        "name": name,
        "id": invoice_id,
        "status": invoice.get("status"),
        "engine": (invoice.get("extraction") or {}).get("engine"),
        "seconds": round(time.time() - started, 2),
    }


async def main(count: int, concurrency: int, base: str) -> int:
    sem = asyncio.Semaphore(concurrency)
    results: list[dict] = []

    async with httpx.AsyncClient(timeout=300) as client:

        async def run(i: int):
            async with sem:
                results.append(await one_upload(client, base, i))

        started = time.time()
        await asyncio.gather(*(run(i) for i in range(count)))
        wall = round(time.time() - started, 1)
        health = (await client.get(base + "/api/metrics")).json()

    times = sorted(r["seconds"] for r in results)
    p50 = times[len(times) // 2]
    p95 = times[min(len(times) - 1, int(len(times) * 0.95))]
    statuses: dict[str, int] = {}
    for r in results:
        statuses[r["status"]] = statuses.get(r["status"], 0) + 1
    print(f"\n{count} invoices, {concurrency} concurrent, {wall}s wall time")
    print(f"latency p50 {p50}s, p95 {p95}s")
    print(f"statuses {json.dumps(statuses)}")
    print(f"metrics {json.dumps(health)}")
    failures = [r for r in results if r["status"] == "processing"]
    if failures:
        print(f"WARNING: {len(failures)} invoices never finished")
        return 1
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=12)
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--base-url", default="")
    args = ap.parse_args()

    proc = None
    tmp = None
    base = args.base_url.rstrip("/")
    if not base:
        proc, base, tmp = start_server()
    try:
        asyncio.run(wait_ready(base))
        code = asyncio.run(main(args.count, args.concurrency, base))
    finally:
        if proc:
            proc.terminate()
            proc.wait(timeout=10)
        if tmp:
            tmp.cleanup()
    raise SystemExit(code)
