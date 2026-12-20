"""Lightweight load test for the OpenDataViz API (Phase 9).

Runs four scenarios:
* ``cached_read``: ``GET /data/{indicator}`` served from the versioned cache;
* ``export_csv``: ``GET /export/{indicator}?format=csv``;
* ``agent_mocked``: ``POST /agent/chat`` (embedded mode uses a fake provider);
* ``sse_first_event``: ``POST /agent/chat/stream`` time to first ``data:`` line.

By default it runs embedded against the FastAPI ASGI app with a mocked LLM
provider and the real local warehouse (``data/warehouse.duckdb`` if present).
Pass ``--base-url http://127.0.0.1:8000`` to target a running server instead.

Usage:
    python scripts/loadtest.py
    python scripts/loadtest.py --requests 40 --concurrency 8 --json
    python scripts/loadtest.py --base-url http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

GDP_CODE = "NY.GDP.MKTP.CD"
LIVE_ORIGIN = "https://opendataviz.onrender.com"

# Indicative Phase 9 thresholds (local single-instance benchmark).
THRESHOLDS_P95_MS: dict[str, float] = {
    "cached_read": 150.0,
    "export_csv": 1000.0,
    "agent_mocked": 500.0,
    "sse_first_event": 500.0,
}
MAX_ERROR_RATE = 0.01  # 1%


@dataclass
class ScenarioResult:
    name: str
    requests: int
    concurrency: int
    errors: int
    error_rate: float
    wall_seconds: float
    rps: float
    p50_ms: float
    p95_ms: float
    p99_ms: float
    threshold_p95_ms: float
    passed: bool


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 2)


def _client_headers(idx: int, *, origin: bool = False) -> dict[str, str]:
    # Distinct virtual client IP per request so per-IP quotas do not mask latency.
    octet3 = (idx // 250) % 250
    octet4 = (idx % 250) + 1
    headers = {"X-Forwarded-For": f"198.51.{octet3}.{octet4}"}
    if origin:
        headers["Origin"] = LIVE_ORIGIN
    return headers


def _install_fake_provider() -> None:
    import api.routes.agent as agent_route
    from api.llm import LLMCompletion, LLMMessage, LLMProvider, LLMStreamEvent, LLMUsage

    class _LoadTestProvider(LLMProvider):
        name = "loadtest-fake"

        def __init__(self) -> None:
            super().__init__(model="fake-model", max_retries=0)

        def _completion(self) -> LLMCompletion:
            return LLMCompletion(
                message=LLMMessage(role="assistant", content="Réponse simulée pour test de charge."),
                provider="loadtest-fake",
                model="fake-model",
                usage=LLMUsage(input_tokens=10, output_tokens=8, total_tokens=18),
                latency_ms=1.0,
                finish_reason="stop",
            )

        def _complete_once(self, model, messages, **kwargs):
            return self._completion()

        def _stream_once(self, model, messages, **kwargs):
            yield LLMStreamEvent(text_delta="Réponse ")
            yield LLMStreamEvent(text_delta="simulée.")
            yield LLMStreamEvent(completion=self._completion())

    provider = _LoadTestProvider()
    agent_route.get_llm = lambda: (provider, "fake-model")  # type: ignore[assignment]


async def _run_scenario(
    client: httpx.AsyncClient,
    name: str,
    requests: int,
    concurrency: int,
) -> ScenarioResult:
    sem = asyncio.Semaphore(concurrency)
    latencies: list[float] = []
    errors = 0

    async def one(idx: int) -> None:
        nonlocal errors
        async with sem:
            started = time.perf_counter()
            try:
                if name == "cached_read":
                    resp = await client.get(
                        f"/data/{GDP_CODE}",
                        headers=_client_headers(idx),
                    )
                    if resp.status_code != 200:
                        errors += 1
                elif name == "export_csv":
                    resp = await client.get(
                        f"/export/{GDP_CODE}?format=csv",
                        headers=_client_headers(idx),
                    )
                    if resp.status_code != 200:
                        errors += 1
                elif name == "agent_mocked":
                    resp = await client.post(
                        "/agent/chat",
                        json={"message": "Bonjour"},
                        headers=_client_headers(idx, origin=True),
                    )
                    if resp.status_code != 200:
                        errors += 1
                elif name == "sse_first_event":
                    async with client.stream(
                        "POST",
                        "/agent/chat/stream",
                        json={"message": "Bonjour"},
                        headers=_client_headers(idx, origin=True),
                    ) as resp:
                        if resp.status_code != 200:
                            errors += 1
                        else:
                            saw_data = False
                            async for line in resp.aiter_lines():
                                if line.startswith("data:"):
                                    saw_data = True
                                    break
                            if not saw_data:
                                errors += 1
                else:
                    raise ValueError(f"Unknown scenario: {name}")
            except Exception:  # noqa: BLE001 - count as failed request
                errors += 1
            finally:
                latencies.append((time.perf_counter() - started) * 1000.0)

    wall_start = time.perf_counter()
    await asyncio.gather(*(one(i) for i in range(requests)))
    wall = max(0.0001, time.perf_counter() - wall_start)
    p95 = _percentile(latencies, 95)
    error_rate = errors / max(1, requests)
    threshold = THRESHOLDS_P95_MS[name]
    return ScenarioResult(
        name=name,
        requests=requests,
        concurrency=concurrency,
        errors=errors,
        error_rate=round(error_rate, 4),
        wall_seconds=round(wall, 3),
        rps=round(requests / wall, 2),
        p50_ms=_percentile(latencies, 50),
        p95_ms=p95,
        p99_ms=_percentile(latencies, 99),
        threshold_p95_ms=threshold,
        passed=(p95 <= threshold and error_rate <= MAX_ERROR_RATE),
    )


async def _main_async(args: argparse.Namespace) -> dict[str, Any]:
    if args.base_url:
        transport = None
        base_url = args.base_url.rstrip("/")
        mode = "remote"
    else:
        os.environ.setdefault("ALLOWED_ORIGINS", LIVE_ORIGIN)
        os.environ.setdefault("TRUST_PROXY_HEADERS", "1")
        os.environ.setdefault("API_CACHE_TTL_SECONDS", "60")
        os.environ.setdefault("RATE_LIMIT_DEFAULT", "100000/minute")
        os.environ.setdefault("DAILY_TOKEN_BUDGET", "0")
        os.environ.setdefault("LOG_FORMAT", "text")
        from api.main import app

        _install_fake_provider()
        transport = httpx.ASGITransport(app=app)
        base_url = "http://testserver"
        mode = "embedded"

    scenarios = ["cached_read", "export_csv", "agent_mocked", "sse_first_event"]
    if args.skip_agent:
        scenarios = ["cached_read", "export_csv"]

    results: list[ScenarioResult] = []
    async with httpx.AsyncClient(transport=transport, base_url=base_url, timeout=30.0) as client:
        # Warm up the versioned cache before measuring cached reads.
        await client.get(f"/data/{GDP_CODE}", headers=_client_headers(0))
        for scenario in scenarios:
            results.append(
                await _run_scenario(client, scenario, args.requests, args.concurrency)
            )

    all_passed = all(r.passed for r in results)
    return {
        "mode": mode,
        "base_url": base_url,
        "requests_per_scenario": args.requests,
        "concurrency": args.concurrency,
        "max_error_rate": MAX_ERROR_RATE,
        "passed": all_passed,
        "results": [asdict(r) for r in results],
    }


def _print_table(report: dict[str, Any]) -> None:
    print(
        f"Load test ({report['mode']}) — {report['requests_per_scenario']} req/scenario, "
        f"concurrency={report['concurrency']}"
    )
    print(
        f"{'Scenario':<18} {'RPS':>8} {'p50 ms':>8} {'p95 ms':>8} "
        f"{'p99 ms':>8} {'Err%':>7} {'Seuil p95':>10} {'OK':>4}"
    )
    print("-" * 80)
    for row in report["results"]:
        print(
            f"{row['name']:<18} {row['rps']:>8.2f} {row['p50_ms']:>8.2f} "
            f"{row['p95_ms']:>8.2f} {row['p99_ms']:>8.2f} "
            f"{row['error_rate'] * 100:>6.2f}% {row['threshold_p95_ms']:>9.0f} "
            f"{'OK' if row['passed'] else 'FAIL':>4}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="OpenDataViz API load test (Phase 9)")
    parser.add_argument("--base-url", default="", help="Target running API instead of ASGI embedded mode")
    parser.add_argument("--requests", type=int, default=40, help="Requests per scenario")
    parser.add_argument("--concurrency", type=int, default=8, help="Concurrent requests")
    parser.add_argument("--skip-agent", action="store_true", help="Only run read/export scenarios")
    parser.add_argument("--json", action="store_true", help="Emit JSON report")
    args = parser.parse_args()

    report = asyncio.run(_main_async(args))
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        _print_table(report)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
