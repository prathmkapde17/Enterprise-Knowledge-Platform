"""Repeatable concurrent load test against /api/v1/query (mock/offline LLM)."""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
from collections import Counter

import httpx


async def _run_load(args: argparse.Namespace) -> int:
    async with httpx.AsyncClient(base_url=args.base_url, timeout=30.0) as client:
        r1 = await client.post(
            "/api/v1/auth/token",
            json={"email": args.email, "password": args.password},
        )
        r1.raise_for_status()
        id_tok = r1.json()["access_token"]
        r2 = await client.post(
            "/api/v1/auth/select-tenant",
            headers={"Authorization": f"Bearer {id_tok}"},
            json={"tenant_slug": args.tenant},
        )
        r2.raise_for_status()
        token = r2.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        sem = asyncio.Semaphore(args.concurrency)
        latencies_ms: list[float] = []
        status_counts: Counter[str] = Counter()
        errors = 0

        async def _one(i: int) -> None:
            nonlocal errors
            async with sem:
                t0 = time.perf_counter()
                try:
                    resp = await client.post(
                        "/api/v1/query",
                        headers=headers,
                        json={
                            "question": f"What is the FIDO2 authentication standard? ({i})",
                            "retrieval_mode": "hybrid",
                        },
                    )
                    status_counts[str(resp.status_code)] += 1
                    if resp.status_code != 200:
                        errors += 1
                except httpx.HTTPError as exc:
                    status_counts[type(exc).__name__] += 1
                    errors += 1
                finally:
                    latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        t_start = time.perf_counter()
        await asyncio.gather(*(_one(i) for i in range(args.requests)))
        total_s = time.perf_counter() - t_start

    sorted_lat = sorted(latencies_ms)
    p50 = statistics.median(sorted_lat) if sorted_lat else 0.0
    p95 = sorted_lat[min(len(sorted_lat) - 1, int(0.95 * len(sorted_lat)))] if sorted_lat else 0.0
    summary = {
        "requests": args.requests,
        "concurrency": args.concurrency,
        "duration_seconds": round(total_s, 3),
        "rps": round(args.requests / max(0.001, total_s), 2),
        "p50_ms": round(p50, 1),
        "p95_ms": round(p95, 1),
        "errors": errors,
        "status_counts": dict(sorted(status_counts.items())),
    }
    print(json.dumps(summary, indent=2))
    return 0 if errors == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Concurrent load test for EKP query endpoint.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--email", default="viewer-a@example.test")
    parser.add_argument("--password", default="DemoPass123!")
    parser.add_argument("--tenant", default="tenant-a")
    parser.add_argument("--requests", type=int, default=40)
    parser.add_argument("--concurrency", type=int, default=10)
    return asyncio.run(_run_load(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
