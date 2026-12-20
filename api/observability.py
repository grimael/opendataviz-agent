"""Structured logging, request correlation and Prometheus-style metrics.

Framework-free on purpose: the LLM providers, the SQL guard and the tool
registry can record observations without importing FastAPI. The HTTP layer adds
request ids, per-request access logs, audit records and the ``/metrics`` route.

Environment:
    LOG_FORMAT=json|text   JSON log lines on the root logger (default: text).
    LOG_LEVEL=INFO         Root log level used when LOG_FORMAT=json.
    METRICS_ENABLED=1      Expose ``/metrics`` (0 disables the route).
"""

from __future__ import annotations

import contextvars
import json
import logging
import os
import sys
import threading
import time
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from typing import Any

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "odv_request_id", default=None
)


def current_request_id() -> str | None:
    return request_id_var.get()


def set_request_id(request_id: str | None) -> contextvars.Token[str | None]:
    return request_id_var.set(request_id)


def reset_request_id(token: contextvars.Token[str | None]) -> None:
    request_id_var.reset(token)


def log_event(
    event: str,
    fields: Mapping[str, Any] | None = None,
    *,
    logger_name: str = "api",
    level: int = logging.INFO,
) -> dict[str, Any]:
    """Emit one structured JSON log line (kept parseable in text mode too)."""
    payload: dict[str, Any] = {"event": event}
    if fields:
        payload.update(fields)
    logging.getLogger(logger_name).log(
        level, json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    )
    return payload


class JsonLogFormatter(logging.Formatter):
    """One JSON object per log record.

    Existing structured records (a message that is itself a JSON object, as
    emitted by the LLM provider layer) are merged into the top-level object
    instead of being double-encoded. ``request_id`` falls back to the request
    context variable so any log line produced while serving a request can be
    correlated with its ``X-Request-ID``.
    """

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
        }
        message = record.getMessage()
        merged = False
        if isinstance(message, str) and message.startswith("{") and message.endswith("}"):
            try:
                parsed = json.loads(message)
            except (TypeError, ValueError):
                parsed = None
            if isinstance(parsed, dict):
                payload.update(parsed)
                merged = True
        if not merged:
            payload["message"] = message
        if "request_id" not in payload:
            request_id = getattr(record, "request_id", None) or current_request_id()
            if request_id:
                payload["request_id"] = request_id
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack"] = self.formatStack(record.stack_info)
        return json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)


class RequestIdFilter(logging.Filter):
    """Attach the current request id to records logged during a request."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not getattr(record, "request_id", None):
            request_id = current_request_id()
            if request_id:
                record.request_id = request_id
        return True


def configure_logging(*, fmt: str | None = None, level: str | None = None) -> bool:
    """Enable JSON logging on the root logger when ``LOG_FORMAT=json``.

    Idempotent: repeated calls do not stack handlers. In ``text`` mode (the
    default) existing handlers are left untouched so local development and
    pytest's ``caplog`` behave exactly as before.
    """
    chosen = (fmt if fmt is not None else os.getenv("LOG_FORMAT", "text")).strip().lower()
    if chosen != "json":
        return False
    root = logging.getLogger()
    for handler in root.handlers:
        if getattr(handler, "_odv_json", False):
            return True
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonLogFormatter())
    handler.addFilter(RequestIdFilter())
    handler._odv_json = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    chosen_level = (level or os.getenv("LOG_LEVEL", "INFO")).strip().upper()
    root.setLevel(getattr(logging, chosen_level, logging.INFO))
    return True


# --- Metrics ----------------------------------------------------------------

_DURATION_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)

_META: dict[str, tuple[str, str]] = {
    "http_requests_total": ("counter", "Total HTTP requests handled."),
    "http_request_duration_seconds": ("histogram", "HTTP request latency in seconds."),
    "llm_calls_total": ("counter", "LLM calls by provider, model and outcome."),
    "llm_request_duration_seconds": ("summary", "LLM call latency in seconds."),
    "llm_tokens_total": ("counter", "LLM tokens reported by providers."),
    "sql_queries_total": ("counter", "Agent run_sql attempts by outcome."),
    "sql_query_duration_seconds": ("summary", "Agent run_sql latency in seconds."),
    "tool_calls_total": ("counter", "Agent tool executions by tool and outcome."),
    "tool_call_duration_seconds": ("summary", "Agent tool execution latency in seconds."),
    "cache_hits_total": ("counter", "Versioned response-cache hits."),
    "cache_misses_total": ("counter", "Versioned response-cache misses."),
    "cache_entries": ("gauge", "Entries currently held by the response cache."),
    "token_budget_used_tokens": ("gauge", "LLM tokens used today (UTC)."),
    "token_budget_limit_tokens": ("gauge", "Daily LLM token budget (0 = unlimited)."),
    "token_budget_blocked_total": ("counter", "Agent requests refused by the token budget."),
    "snapshot_info": ("gauge", "Served snapshot descriptor (value is always 1)."),
    "api_info": ("gauge", "API build information (value is always 1)."),
}

Labels = tuple[tuple[str, str], ...]


def _labels(labels: Mapping[str, Any] | None) -> Labels:
    if not labels:
        return ()
    return tuple(sorted((str(key), str(value)) for key, value in labels.items()))


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _format_labels(labels: Labels) -> str:
    if not labels:
        return ""
    inner = ",".join(f'{key}="{_escape(value)}"' for key, value in labels)
    return "{" + inner + "}"


def _format_number(value: float) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int) or (isinstance(value, float) and value.is_integer()):
        return str(int(value))
    return format(value, ".12g")


class _Histogram:
    __slots__ = ("buckets", "sum", "count", "_counts")

    def __init__(self, buckets: Iterable[float]) -> None:
        self.buckets = tuple(sorted(set(buckets)))
        self.sum = 0.0
        self.count = 0
        self._counts = [0] * len(self.buckets)

    def observe(self, value: float) -> None:
        self.sum += value
        self.count += 1
        for index, bound in enumerate(self.buckets):
            if value <= bound:
                self._counts[index] += 1

    def cumulative(self) -> list[tuple[float, int]]:
        # ``observe`` increments every bucket whose bound is >= the value, so
        # ``_counts`` is already cumulative (Prometheus ``le`` semantics).
        return list(zip(self.buckets, self._counts))


class MetricsRegistry:
    """In-process counters, gauges, summaries and histograms (thread-safe)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, dict[Labels, float]] = {}
        self._gauges: dict[str, dict[Labels, float]] = {}
        self._summaries: dict[str, dict[Labels, list[float]]] = {}
        self._histograms: dict[str, dict[Labels, _Histogram]] = {}

    # -- primitives -------------------------------------------------------
    def reset(self) -> None:
        with self._lock:
            self._counters.clear()
            self._gauges.clear()
            self._summaries.clear()
            self._histograms.clear()

    def inc(self, name: str, amount: float = 1, labels: Mapping[str, Any] | None = None) -> None:
        key = _labels(labels)
        with self._lock:
            series = self._counters.setdefault(name, {})
            series[key] = series.get(key, 0) + amount

    def set_gauge(
        self, name: str, value: float, labels: Mapping[str, Any] | None = None
    ) -> None:
        key = _labels(labels)
        with self._lock:
            self._gauges.setdefault(name, {})[key] = value

    def replace_gauge(
        self,
        name: str,
        value: float,
        labels: Mapping[str, Any] | None = None,
        *,
        drop_missing: bool = True,
    ) -> None:
        """Set a gauge series and optionally remove series with other labels."""
        key = _labels(labels)
        with self._lock:
            series = self._gauges.setdefault(name, {})
            if drop_missing:
                series.clear()
            series[key] = value

    def observe(
        self,
        name: str,
        value: float,
        labels: Mapping[str, Any] | None = None,
        *,
        buckets: Iterable[float] | None = None,
    ) -> None:
        key = _labels(labels)
        with self._lock:
            if buckets is not None:
                hist = self._histograms.setdefault(name, {}).get(key)
                if hist is None:
                    hist = _Histogram(buckets)
                    self._histograms[name][key] = hist
                hist.observe(value)
            else:
                summary = self._summaries.setdefault(name, {}).get(key)
                if summary is None:
                    summary = [0.0, 0.0]
                    self._summaries[name][key] = summary
                summary[0] += value
                summary[1] += 1

    # -- typed helpers ----------------------------------------------------
    def record_http_request(
        self, *, method: str, route: str, status: int, duration_seconds: float
    ) -> None:
        labels = {"method": method, "route": route, "status": str(status)}
        self.inc("http_requests_total", 1, labels)
        self.observe(
            "http_request_duration_seconds",
            max(0.0, duration_seconds),
            {"method": method, "route": route},
            buckets=_DURATION_BUCKETS,
        )

    def record_cache(self, namespace: str, *, hit: bool) -> None:
        self.inc("cache_hits_total" if hit else "cache_misses_total", 1, {"namespace": namespace})

    def record_llm_call(
        self,
        *,
        provider: str,
        model: str,
        status: str,
        duration_seconds: float,
        usage: Any | None = None,
    ) -> None:
        self.inc("llm_calls_total", 1, {"provider": provider, "model": model, "status": status})
        self.observe(
            "llm_request_duration_seconds",
            max(0.0, duration_seconds),
            {"provider": provider, "model": model},
        )
        if usage is not None:
            for kind, attr in (
                ("input", "input_tokens"),
                ("output", "output_tokens"),
                ("total", "total_tokens"),
            ):
                value = getattr(usage, attr, 0) or 0
                if value:
                    self.inc(
                        "llm_tokens_total",
                        value,
                        {"provider": provider, "model": model, "type": kind},
                    )

    def record_sql(self, outcome: str, duration_seconds: float) -> None:
        self.inc("sql_queries_total", 1, {"outcome": outcome})
        self.observe("sql_query_duration_seconds", max(0.0, duration_seconds))

    def record_tool(self, tool: str, outcome: str, duration_seconds: float) -> None:
        self.inc("tool_calls_total", 1, {"tool": tool, "outcome": outcome})
        self.observe("tool_call_duration_seconds", max(0.0, duration_seconds), {"tool": tool})

    # -- exposition -------------------------------------------------------
    def render(self) -> str:
        lines: list[str] = []
        with self._lock:
            for name in sorted(_META):
                kind, help_text = _META[name]
                counters = self._counters.get(name, {})
                gauges = self._gauges.get(name, {})
                summaries = self._summaries.get(name, {})
                histograms = self._histograms.get(name, {})
                if not (counters or gauges or summaries or histograms):
                    continue
                lines.append(f"# HELP {name} {help_text}")
                lines.append(f"# TYPE {name} {kind}")
                for labels, value in sorted(counters.items()):
                    lines.append(f"{name}{_format_labels(labels)} {_format_number(value)}")
                for labels, value in sorted(gauges.items()):
                    lines.append(f"{name}{_format_labels(labels)} {_format_number(value)}")
                for labels, (total, count) in sorted(summaries.items()):
                    lines.append(f"{name}_sum{_format_labels(labels)} {_format_number(total)}")
                    lines.append(f"{name}_count{_format_labels(labels)} {_format_number(count)}")
                for labels, hist in sorted(histograms.items()):
                    for bound, count in hist.cumulative():
                        bucket_labels = labels + (("le", _format_number(bound)),)
                        ordered = tuple(sorted(bucket_labels))
                        lines.append(
                            f"{name}_bucket{_format_labels(ordered)} {_format_number(count)}"
                        )
                    plus_inf = tuple(sorted(labels + (("le", "+Inf"),)))
                    lines.append(
                        f"{name}_bucket{_format_labels(plus_inf)} {_format_number(hist.count)}"
                    )
                    lines.append(f"{name}_sum{_format_labels(labels)} {_format_number(hist.sum)}")
                    lines.append(f"{name}_count{_format_labels(labels)} {_format_number(hist.count)}")
        return "\n".join(lines) + ("\n" if lines else "")


metrics = MetricsRegistry()


def elapsed_seconds(started: float) -> float:
    return max(0.0, time.perf_counter() - started)
