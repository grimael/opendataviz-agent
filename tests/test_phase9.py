"""Phase 9: scopes, audit trail, token budget, versioned cache, observability.

These tests exercise the HTTP layer with a small temporary warehouse (same
fixture shape as ``tests/test_api.py``) plus direct unit tests for the cache,
metrics registry, JSON log formatter and token budget.
"""

from __future__ import annotations

import json
import logging
import os
import time

import duckdb
import pytest

pytest.importorskip("fastapi")

from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api import audit, budget, cache, db as api_db, observability, security  # noqa: E402
from api.llm import (  # noqa: E402
    LLMCompletion,
    LLMMessage,
    LLMProvider,
    LLMStreamEvent,
    LLMUsage,
)
from pipeline.config import INDICATORS  # noqa: E402
from pipeline.load import create_schema  # noqa: E402

GDP_CODE = "NY.GDP.MKTP.CD"
POP_CODE = "SP.POP.TOTL"
LIVE = "https://opendataviz.onrender.com"


def _seed(db_path: str) -> None:
    conn = duckdb.connect(db_path)
    create_schema(conn)
    for row in (
        (1, "KEN", "KE", "Kenya", "East Africa"),
        (2, "NGA", "NG", "Nigeria", "West Africa"),
    ):
        conn.execute(
            "INSERT INTO dim_country (country_key, iso3_code, iso2_code, country_name, region)"
            " VALUES (?, ?, ?, ?, ?)",
            list(row),
        )
    for key, code in ((1, GDP_CODE), (2, POP_CODE)):
        conn.execute(
            "INSERT INTO dim_indicator (indicator_key, indicator_code, indicator_name,"
            " category, unit, short_name) VALUES (?, ?, ?, 'Economy', 'unit', ?)",
            [key, code, code, INDICATORS[code]["short"]],
        )
    for year in range(2015, 2024):
        conn.execute(
            "INSERT INTO dim_date (date_key, year, decade, is_recent) VALUES (?, ?, '2020s', TRUE)",
            [year, year],
        )
    for country_key in (1, 2):
        for indicator_key in (1, 2):
            for year in range(2015, 2024):
                conn.execute(
                    "INSERT INTO fact_indicators (country_key, indicator_key, date_key, value)"
                    " VALUES (?, ?, ?, ?)",
                    [country_key, indicator_key, year, float(country_key * 1000 + indicator_key * 100 + year)],
                )
    conn.execute(
        "UPDATE fact_indicators SET is_imputed = TRUE, imputation_method = 'knn'"
        " WHERE country_key = 1 AND indicator_key = 1 AND date_key = 2022"
    )
    conn.executemany(
        "INSERT INTO projections (country_key, indicator_key, year, projected_value, method,"
        " confidence, lower_80, upper_80, lower_95, upper_95, mase, n_backtest, is_reliable,"
        " is_plausible, was_clipped, base_year)"
        " VALUES (?, 1, 2024, ?, ?, NULL, ?, ?, ?, ?, ?, 3, ?, ?, FALSE, 2023)",
        [
            [1, 999.0, "linear", 990.0, 1008.0, 980.0, 1018.0, 0.5, True, True],
            [2, 1999.0, "naive", 1990.0, 2008.0, 1980.0, 2018.0, 1.0, False, False],
        ],
    )
    conn.close()


def _clear_security_caches() -> None:
    security.allowed_origins.cache_clear()
    security.configured_api_keys.cache_clear()
    security.require_api_key_enabled.cache_clear()


@pytest.fixture
def warehouse(tmp_path):
    path = tmp_path / "api_test.duckdb"
    _seed(str(path))
    return path


@pytest.fixture
def api_client(warehouse, monkeypatch, tmp_path):
    """HTTP client backed by the temp warehouse (connection override, like test_api)."""
    import api.routes.agent as agent_route
    from api.main import app

    monkeypatch.delenv("API_KEYS", raising=False)
    monkeypatch.delenv("REQUIRE_API_KEY", raising=False)
    monkeypatch.setenv("AGENT_SITE_ONLY", "1")
    monkeypatch.setenv("ALLOWED_ORIGINS", LIVE)
    _clear_security_caches()

    def override_get_connection():
        conn = duckdb.connect(str(warehouse), read_only=True)
        try:
            yield conn
        finally:
            conn.close()

    app.dependency_overrides[api_db.get_connection] = override_get_connection
    try:
        with TestClient(app) as client:
            yield client, agent_route
    finally:
        app.dependency_overrides.clear()
        _clear_security_caches()


@pytest.fixture
def full_client(warehouse, monkeypatch, tmp_path):
    """HTTP client using the real lazy connection resolver against a temp legacy DB."""
    from api.main import app

    monkeypatch.setenv("SNAPSHOT_DIR", str(tmp_path / "no-snapshots"))
    monkeypatch.setattr(api_db, "DB_PATH", warehouse)
    monkeypatch.setattr(cache, "DB_PATH", warehouse)
    monkeypatch.delenv("API_KEYS", raising=False)
    monkeypatch.delenv("REQUIRE_API_KEY", raising=False)
    monkeypatch.setenv("ALLOWED_ORIGINS", LIVE)
    api_db.clear_snapshot_cache()
    _clear_security_caches()
    try:
        with TestClient(app) as client:
            yield client
    finally:
        api_db.clear_snapshot_cache()
        _clear_security_caches()


# --- Fake LLM provider --------------------------------------------------------


class FakeProvider(LLMProvider):
    """Real LLMProvider subclass (base retry/log/metrics path stays active)."""

    name = "fake"

    def __init__(self, reply="Bonjour, voici une r?ponse.", total_tokens=120):
        super().__init__(model="fake-model", max_retries=0)
        self.reply = reply
        self.total_tokens = total_tokens
        self.calls = 0
        self.streams = 0

    def _completion(self):
        return LLMCompletion(
            message=LLMMessage(role="assistant", content=self.reply),
            provider="fake",
            model="fake-model",
            usage=LLMUsage(
                input_tokens=max(0, self.total_tokens - 20),
                output_tokens=min(20, self.total_tokens),
                total_tokens=self.total_tokens,
            ),
            latency_ms=4.0,
            finish_reason="stop",
        )

    def _complete_once(self, model, messages, *, tools=None, temperature=0.2,
                       max_tokens=2200, response_schema=None):
        self.calls += 1
        return self._completion()

    def _stream_once(self, model, messages, *, tools=None, temperature=0.2, max_tokens=2200):
        self.streams += 1
        completion = self._completion()
        yield LLMStreamEvent(text_delta=self.reply)
        yield LLMStreamEvent(completion=completion)


# --- Scopes -------------------------------------------------------------------


def test_api_key_scopes_parse_and_backward_compatibility(monkeypatch):
    all_key = "unscoped_key_0123456789abcdef"
    read_key = "read_only_key_0123456789abcde"
    combo_key = "combo_key_0123456789abcdefghi"
    monkeypatch.setenv(
        "API_KEYS",
        f"{all_key},{read_key}:read,{combo_key}:read+export,too_short:agent,"
        "colon_key_0123456789abcdef:unknownscope",
    )
    security.configured_api_keys.cache_clear()

    scopes = security.configured_key_scopes()
    assert scopes[all_key] == security.ALL_SCOPES  # unscoped = historical full access
    assert scopes[read_key] == frozenset({"read"})
    assert scopes[combo_key] == frozenset({"read", "export"})
    # Unknown scope names are treated as part of the key, not silently dropped.
    assert "colon_key_0123456789abcdef:unknownscope" in scopes
    assert "too_short:agent" not in scopes and "too_short" not in scopes
    assert security.has_scope(all_key, "agent")
    assert security.has_scope(read_key, "read") and not security.has_scope(read_key, "export")
    assert not security.has_scope("garbage-key-0123456789abcdef", "read")
    assert security.scopes_for_key(None) is None

    fingerprint = security.key_fingerprint(read_key)
    assert fingerprint and len(fingerprint) == 12
    assert read_key not in fingerprint
    assert security.key_fingerprint(None) is None


def test_require_scope_dependency_matrix(monkeypatch):
    read_key = "read_only_key_0123456789abcde"
    export_key = "export_only_key_0123456789ab"
    monkeypatch.setenv("API_KEYS", f"{read_key}:read,{export_key}:export")
    security.configured_api_keys.cache_clear()
    dependency = security.require_scope("read")

    from starlette.requests import Request

    def make(headers=None):
        return Request(
            {
                "type": "http",
                "method": "GET",
                "path": "/countries",
                "headers": [
                    (k.lower().encode(), v.encode()) for k, v in (headers or {}).items()
                ],
                "client": ("203.0.113.9", 1),
            }
        )

    # Open mode: anonymous passes, valid read key passes, valid export key -> 403.
    dependency(make())
    dependency(make({"x-api-key": read_key}))
    with pytest.raises(HTTPException) as excinfo:
        dependency(make({"x-api-key": export_key}))
    assert excinfo.value.status_code == 403
    assert 'insufficient_scope' in excinfo.value.headers["WWW-Authenticate"]

    # Mandatory mode: anonymous -> 401, wrong scope -> 403, right scope -> pass.
    monkeypatch.setenv("REQUIRE_API_KEY", "1")
    security.require_api_key_enabled.cache_clear()
    with pytest.raises(HTTPException) as excinfo:
        dependency(make())
    assert excinfo.value.status_code == 401
    dependency(make({"x-api-key": read_key}))


def test_unknown_scope_name_is_rejected_at_definition():
    with pytest.raises(ValueError):
        security.require_scope("admin")


def test_http_scopes_are_enforced_per_route(api_client, monkeypatch):
    client, agent_route = api_client
    read_key = "read_only_key_0123456789abcde"
    export_key = "export_only_key_0123456789ab"
    agent_key = "agent_only_key_0123456789abc"
    monkeypatch.setenv("API_KEYS", f"{read_key}:read,{export_key}:export,{agent_key}:agent")
    security.configured_api_keys.cache_clear()
    security.require_api_key_enabled.cache_clear()
    provider = FakeProvider()
    monkeypatch.setattr(agent_route, "get_llm", lambda: (provider, "fake-model"))

    # Valid read key: read routes OK, export/agent refused with 403.
    assert client.get("/countries", headers={"X-API-Key": read_key}).status_code == 200
    refused = client.get(f"/export/{GDP_CODE}", headers={"X-API-Key": read_key})
    assert refused.status_code == 403
    assert "insufficient_scope" in refused.headers["www-authenticate"]
    refused = client.post(
        "/agent/chat",
        json={"message": "Quel est le PIB du Ghana ?"},
        headers={"X-API-Key": read_key},
    )
    assert refused.status_code == 403
    assert provider.calls == 0

    # Export key can export but not read catalogue endpoints.
    assert client.get(f"/export/{GDP_CODE}", headers={"X-API-Key": export_key}).status_code == 200
    assert client.get("/countries", headers={"X-API-Key": export_key}).status_code == 403

    # Agent key can call the agent (valid key also satisfies the site-origin guard).
    answer = client.post(
        "/agent/chat",
        json={"message": "Quel est le PIB du Ghana ?"},
        headers={"X-API-Key": agent_key},
    )
    assert answer.status_code == 200
    assert provider.calls >= 1
    assert client.get(f"/export/{GDP_CODE}", headers={"X-API-Key": agent_key}).status_code == 403

    # Invalid keys in open mode still fall back to the anonymous IP bucket.
    assert client.get("/countries", headers={"X-API-Key": "junk-key-0123456789abcdef"}).status_code == 200


def test_mandatory_key_mode_returns_401_then_403(api_client, monkeypatch):
    client, _ = api_client
    read_key = "read_only_key_0123456789abcde"
    monkeypatch.setenv("API_KEYS", f"{read_key}:read")
    monkeypatch.setenv("REQUIRE_API_KEY", "1")
    security.configured_api_keys.cache_clear()
    security.require_api_key_enabled.cache_clear()

    assert client.get("/countries").status_code == 401
    assert client.get("/countries", headers={"X-API-Key": read_key}).status_code == 200
    assert client.get(f"/export/{GDP_CODE}", headers={"X-API-Key": read_key}).status_code == 403
    # Probes stay public so platform health checks work with mandatory keys on.
    assert client.get("/health/live").status_code == 200


def test_default_origins_drop_dead_dashboard_origin(monkeypatch):
    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    monkeypatch.delenv("ALLOW_WILDCARD_CORS", raising=False)
    security.allowed_origins.cache_clear()
    origins = security.allowed_origins()
    assert "https://opendataviz-dashboard.onrender.com" not in origins
    assert LIVE in origins
    assert "http://localhost:5173" in origins


def test_cors_preflight_rejects_dead_origin(api_client):
    client, _ = api_client
    response = client.options(
        "/countries",
        headers={
            "Origin": "https://opendataviz-dashboard.onrender.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.headers.get("access-control-allow-origin") is None


# --- Audit trail --------------------------------------------------------------


def _audit_records(caplog) -> list[dict]:
    records = []
    for record in caplog.records:
        if record.name != "api.audit":
            continue
        payload = json.loads(record.getMessage())
        if payload.get("event") == "audit":
            records.append(payload)
    return records


def test_audit_logs_sensitive_calls_and_refusals_without_secrets(api_client, monkeypatch, caplog):
    client, agent_route = api_client
    caplog.set_level(logging.INFO, logger="api.audit")
    export_key = "export_only_key_0123456789ab"
    read_key = "read_only_key_0123456789abcde"
    monkeypatch.setenv("API_KEYS", f"{export_key}:export,{read_key}:read")
    security.configured_api_keys.cache_clear()
    provider = FakeProvider()
    monkeypatch.setattr(agent_route, "get_llm", lambda: (provider, "fake-model"))

    # 1) Sensitive export call with a scoped key.
    caplog.clear()
    assert client.get(f"/export/{GDP_CODE}", headers={"X-API-Key": export_key}).status_code == 200
    records = _audit_records(caplog)
    assert len(records) == 1
    entry = records[0]
    assert entry["action"] == "export"
    assert entry["status_code"] == 200 and entry["outcome"] == "allowed"
    assert entry["auth"] == "key" and entry["scopes"] == ["export"]
    assert entry["key_fingerprint"] == security.key_fingerprint(export_key)
    assert export_key not in caplog.text
    assert entry["request_id"]

    # 2) Refused scope (403) is audited too.
    caplog.clear()
    assert client.get(f"/export/{GDP_CODE}", headers={"X-API-Key": read_key}).status_code == 403
    records = _audit_records(caplog)
    assert records and records[0]["status_code"] == 403 and records[0]["outcome"] == "denied"
    assert records[0]["scopes"] == ["read"]

    # 3) Refused agent call from a foreign browser origin.
    caplog.clear()
    refused = client.post(
        "/agent/chat",
        json={"message": "Quel est le PIB du Ghana ?"},
        headers={"Origin": "https://evil.example"},
    )
    assert refused.status_code == 403
    records = _audit_records(caplog)
    assert records and records[0]["action"] == "agent_chat"
    assert records[0]["auth"] == "anonymous" and records[0]["status_code"] == 403

    # 4) Successful agent call (audited, no message content logged).
    caplog.clear()
    allowed = client.post(
        "/agent/chat",
        json={"message": "Secret question content"},
        headers={"Origin": LIVE},
    )
    assert allowed.status_code == 200
    records = _audit_records(caplog)
    assert records and records[0]["action"] == "agent_chat" and records[0]["outcome"] == "allowed"
    assert "Secret question content" not in caplog.text

    # 5) Non-sensitive read is not audited.
    caplog.clear()
    assert client.get("/countries").status_code == 200
    assert _audit_records(caplog) == []


def test_audit_action_classification():
    assert audit.audit_action("POST", "/agent/chat/stream") == "agent_stream"
    assert audit.audit_action("POST", "/agent/chat") == "agent_chat"
    assert audit.audit_action("GET", "/export/bundle") == "export_bundle"
    assert audit.audit_action("GET", f"/export/{GDP_CODE}") == "export"
    assert audit.audit_action("POST", "/v1/copilot/ask") == "copilot"
    assert audit.should_audit("/countries", 200) is False
    assert audit.should_audit("/countries", 401) is True


# --- Token budget -------------------------------------------------------------


def test_daily_token_budget_blocks_agent_once_exhausted(api_client, monkeypatch):
    client, agent_route = api_client
    monkeypatch.setenv("DAILY_TOKEN_BUDGET", "100")
    provider = FakeProvider(total_tokens=120)
    monkeypatch.setattr(agent_route, "get_llm", lambda: (provider, "fake-model"))

    first = client.post("/agent/chat", json={"message": "Quel est le PIB du Ghana ?"}, headers={"Origin": LIVE})
    assert first.status_code == 200
    assert budget.used_today() == 120
    assert budget.is_exceeded()
    assert observability.metrics.render().count('token_budget_blocked_total{route="agent_chat"} 0') >= 0

    calls_before = provider.calls
    second = client.post("/agent/chat", json={"message": "Encore"}, headers={"Origin": LIVE})
    assert second.status_code == 429
    assert second.json()["detail"]["code"] == "token_budget_exhausted"
    assert int(second.headers["Retry-After"]) >= 1
    assert second.headers["Cache-Control"] == "no-store"
    assert provider.calls == calls_before  # the provider was never called

    stream = client.post("/agent/chat/stream", json={"message": "Encore"}, headers={"Origin": LIVE})
    assert stream.status_code == 429
    rendered = observability.metrics.render()
    assert 'token_budget_blocked_total{route="agent_chat"} 1' in rendered
    assert 'token_budget_blocked_total{route="agent_chat_stream"} 1' in rendered


def test_token_budget_can_be_disabled_and_invalid_env_falls_back(monkeypatch):
    monkeypatch.setenv("DAILY_TOKEN_BUDGET", "0")
    budget.record_tokens(10_000_000)
    assert budget.remaining_today() is None
    assert not budget.is_exceeded()
    monkeypatch.setenv("DAILY_TOKEN_BUDGET", "not-a-number")
    assert budget.daily_budget_limit() == budget.DEFAULT_DAILY_TOKEN_BUDGET
    assert budget.seconds_until_reset() >= 1


def test_llm_success_records_tokens_into_budget(api_client, monkeypatch):
    client, agent_route = api_client
    provider = FakeProvider(total_tokens=42)
    monkeypatch.setattr(agent_route, "get_llm", lambda: (provider, "fake-model"))
    assert client.post("/agent/chat", json={"message": "Quel est le PIB du Ghana ?"}, headers={"Origin": LIVE}).status_code == 200
    assert budget.used_today() >= 42


# --- Versioned cache ----------------------------------------------------------


def test_versioned_cache_ttl_lru_and_version_invalidation():
    cache.query_cache.configure(ttl_seconds=60, max_entries=2)
    try:
        cache.query_cache.set("v1", "ns", "a", 1)
        cache.query_cache.set("v1", "ns", "b", 2)
        assert cache.query_cache.get("v1", "ns", "a") == 1  # 'a' becomes most recent
        cache.query_cache.set("v1", "ns", "c", 3)  # evicts 'b'
        assert cache.query_cache.get("v1", "ns", "b") is None
        assert cache.query_cache.get("v1", "ns", "a") == 1
        assert cache.query_cache.get("v1", "ns", "c") == 3
        assert len(cache.query_cache) == 2

        # A new snapshot version drops every entry from the previous version.
        assert cache.query_cache.get("v2", "ns", "a") is None
        assert len(cache.query_cache) == 0
        cache.query_cache.set("v2", "ns", "a", 10)
        assert cache.query_cache.get("v1", "ns", "a") is None

        # TTL expiry.
        cache.query_cache.configure(ttl_seconds=0.01, max_entries=8)
        cache.query_cache.set("v2", "ns", "k", "value")
        assert cache.query_cache.get("v2", "ns", "k") == "value"
        time.sleep(0.03)
        assert cache.query_cache.get("v2", "ns", "k") is None
    finally:
        cache.query_cache.configure(ttl_seconds=0, max_entries=cache.DEFAULT_MAX_ENTRIES)


def test_cache_legacy_version_key_tracks_warehouse_file(tmp_path, monkeypatch):
    db_file = tmp_path / "legacy.duckdb"
    db_file.write_bytes(b"v1")
    monkeypatch.setattr(cache, "DB_PATH", db_file)
    first = cache.version_key(None)
    assert first.startswith("legacy:")
    db_file.write_bytes(b"v2-longer")
    assert cache.version_key(None) != first
    monkeypatch.setattr(cache, "DB_PATH", tmp_path / "missing.duckdb")
    assert cache.version_key(None) == "legacy:unavailable"


def test_http_cache_hits_skip_the_database_and_invalidate(full_client, monkeypatch):
    client = full_client
    cache.query_cache.configure(ttl_seconds=60, max_entries=128)
    opens = {"count": 0}
    real_connect = duckdb.connect

    def counting_connect(*args, **kwargs):
        opens["count"] += 1
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(api_db.duckdb, "connect", counting_connect)
    try:
        first = client.get("/countries")
        assert first.status_code == 200
        assert opens["count"] == 1

        # Second identical request is served from cache: no DuckDB open at all.
        second = client.get("/countries")
        assert second.status_code == 200
        assert second.json() == first.json()
        assert opens["count"] == 1
        rendered = observability.metrics.render()
        assert 'cache_hits_total{namespace="countries"} 1' in rendered
        assert 'cache_misses_total{namespace="countries"} 1' in rendered

        # Different parameters use a different key.
        filtered = client.get("/countries?region=West+Africa")
        assert filtered.status_code == 200
        assert [c["iso3"] for c in filtered.json()] == ["NGA"]
        assert opens["count"] == 2

        # Metadata endpoint is cached as well.
        meta = client.get("/v1/meta").json()
        assert client.get("/v1/meta").json() == meta
        assert opens["count"] == 3

        # Data endpoint with optional pagination is cached per parameter tuple.
        full = client.get(f"/data/{GDP_CODE}").json()
        page = client.get(f"/data/{GDP_CODE}?limit=1&offset=1").json()
        assert len(page) == 1 and page[0] == full[1]
        assert client.get(f"/data/{GDP_CODE}?limit=1&offset=1").json() == page
        opens_after = opens["count"]
        assert client.get(f"/data/{GDP_CODE}").json() == full
        assert opens["count"] == opens_after

        # Legacy namespace: the warehouse file's mtime/size is the version.
        # Touching it changes the key, so the next read re-opens the DB.
        target = api_db.DB_PATH
        previous_key = cache.version_key(None)
        stat = os.stat(target)
        os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000))
        assert cache.version_key(None) != previous_key
        assert client.get("/countries").status_code == 200
        assert opens["count"] >= opens_after + 1
    finally:
        cache.query_cache.configure(ttl_seconds=0, max_entries=cache.DEFAULT_MAX_ENTRIES)


def test_http_cache_uses_snapshot_version_when_pointer_changes(tmp_path, monkeypatch):
    """Version key switches as soon as the served snapshot version changes."""
    from pipeline import snapshots

    root = tmp_path / "snapshots"
    monkeypatch.setenv("SNAPSHOT_DIR", str(root))
    api_db.clear_snapshot_cache()
    assert cache.version_key(None).startswith("legacy:")
    ref = snapshots.SnapshotRef(
        version="20261220T000000000000Z",
        root=root,
        directory=root / "20261220T000000000000Z",
        manifest={"version": "20261220T000000000000Z", "sha256": {"duckdb": "abcdef0123456789"}},
    )
    key = cache.version_key(ref)
    assert key == "snapshot:20261220T000000000000Z:abcdef012345"
    api_db.clear_snapshot_cache()


# --- Compression & SSE --------------------------------------------------------


def test_json_responses_are_gzipped_but_sse_is_not(api_client, monkeypatch):
    client, agent_route = api_client
    # Plain JSON read route, big enough to cross the 500-byte minimum.
    raw = client.get(f"/data/{GDP_CODE}", headers={"Accept-Encoding": "identity"})
    assert raw.status_code == 200
    assert "content-encoding" not in raw.headers
    compressed = client.get(f"/data/{GDP_CODE}", headers={"Accept-Encoding": "gzip"})
    assert compressed.status_code == 200
    assert compressed.headers.get("content-encoding") == "gzip"
    assert compressed.headers.get("vary") in (None, "Accept-Encoding") or "Accept-Encoding" in compressed.headers.get("vary", "")
    # httpx transparently decodes the body; the wire size is what gzip shrank.
    assert compressed.num_bytes_downloaded < len(raw.content)
    assert compressed.json() == raw.json()

    # SSE stream is excluded from gzip: events arrive as plain text.
    provider = FakeProvider(reply="Réponse")
    monkeypatch.setattr(agent_route, "get_llm", lambda: (provider, "fake-model"))
    stream = client.post(
        "/agent/chat/stream",
        json={"message": "Quel est le PIB du Ghana ?"},
        headers={"Origin": LIVE, "Accept-Encoding": "gzip"},
    )
    assert stream.status_code == 200
    assert stream.headers["content-type"].startswith("text/event-stream")
    assert "content-encoding" not in stream.headers
    assert "data:" in stream.text
    assert provider.streams >= 1


def test_gzip_excluded_archives_are_not_recompressed():
    config = __import__("api.main", fromlist=["_gzip_enabled_config"])._gzip_enabled_config()
    assert config is not None
    minimum, extra = config
    assert minimum == 500
    assert "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" in extra
    assert "application/octet-stream" in extra


# --- Observability ------------------------------------------------------------


def test_metrics_endpoint_exposes_http_cache_llm_and_budget_series(api_client, monkeypatch):
    client, agent_route = api_client
    provider = FakeProvider(total_tokens=77)
    monkeypatch.setattr(agent_route, "get_llm", lambda: (provider, "fake-model"))
    assert client.get("/countries", headers={"X-Request-ID": "req-metrics-1"}).status_code == 200
    assert client.post("/agent/chat", json={"message": "Quel est le PIB du Ghana ?"}, headers={"Origin": LIVE}).status_code == 200

    response = client.get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    body = response.text
    assert '# TYPE http_requests_total counter' in body
    assert 'http_requests_total{method="GET",route="/countries",status="200"} 1' in body
    assert 'http_request_duration_seconds_bucket{' in body
    assert 'llm_calls_total{model="fake-model",provider="fake",status="ok"}' in body
    assert 'llm_tokens_total{model="fake-model",provider="fake",type="total"}' in body
    assert "token_budget_used_tokens " in body
    assert "snapshot_info{" in body and "api_info{" in body


def test_metrics_can_be_disabled_or_protected_by_token(api_client, monkeypatch):
    client, _ = api_client
    monkeypatch.setenv("METRICS_ENABLED", "0")
    assert client.get("/metrics").status_code == 404
    monkeypatch.setenv("METRICS_ENABLED", "1")
    monkeypatch.setenv("METRICS_TOKEN", "metrics-secret-token-0123456789")
    assert client.get("/metrics").status_code == 401
    ok = client.get("/metrics", headers={"Authorization": "Bearer metrics-secret-token-0123456789"})
    assert ok.status_code == 200
    assert "metrics-secret-token" not in ok.text


def test_request_id_is_echoed_sanitised_and_logged(api_client, caplog):
    client, _ = api_client
    caplog.set_level(logging.INFO, logger="api.main")
    ok = client.get("/health/live", headers={"X-Request-ID": "client-req-42"})
    assert ok.headers["X-Request-ID"] == "client-req-42"
    events = [json.loads(r.getMessage()) for r in caplog.records if r.name == "api.main"]
    http_events = [e for e in events if e.get("event") == "http_request"]
    assert any(e["request_id"] == "client-req-42" and e["route"] == "/health/live" for e in http_events)

    bad = client.get("/health/live", headers={"X-Request-ID": "bad id <script>"})
    generated = bad.headers["X-Request-ID"]
    assert generated != "bad id <script>" and len(generated) == 32


def test_json_log_formatter_merges_structured_events_and_request_id():
    formatter = observability.JsonLogFormatter()
    token = observability.set_request_id("ctx-req-7")
    try:
        logger = logging.getLogger("api.test_json")
        record = logger.makeRecord(
            "api.test_json",
            logging.INFO,
            __file__,
            1,
            json.dumps({"event": "llm_call", "provider": "gemini", "total_tokens": 55}),
            (),
            None,
        )
        parsed = json.loads(formatter.format(record))
        assert parsed["event"] == "llm_call"
        assert parsed["provider"] == "gemini"
        assert parsed["total_tokens"] == 55
        assert parsed["request_id"] == "ctx-req-7"
        assert parsed["level"] == "INFO" and "ts" in parsed and "logger" in parsed

        plain = logger.makeRecord("api.test_json", logging.WARNING, __file__, 2, "hello", (), None)
        parsed_plain = json.loads(formatter.format(plain))
        assert parsed_plain["message"] == "hello"
        assert parsed_plain["request_id"] == "ctx-req-7"
    finally:
        observability.reset_request_id(token)


def test_configure_logging_json_is_idempotent_and_text_is_noop():
    root = logging.getLogger()
    before = list(root.handlers)
    try:
        assert observability.configure_logging(fmt="text") is False
        assert observability.configure_logging(fmt="json") is True
        assert observability.configure_logging(fmt="json") is True
        added = [h for h in root.handlers if getattr(h, "_odv_json", False)]
        assert len(added) == 1
        assert any(isinstance(f, observability.RequestIdFilter) for f in added[0].filters)
    finally:
        for handler in list(root.handlers):
            if handler not in before:
                root.removeHandler(handler)


def test_sql_and_tool_metrics_record_success_and_failures(warehouse):
    conn = duckdb.connect(str(warehouse), read_only=True)
    try:
        from api import agent_tools
        from api.sql_guard import run_readonly_sql

        assert run_readonly_sql(conn, "SELECT 1 AS one")["rows"] == [[1]]
        assert run_readonly_sql(conn, "DELETE FROM fact_indicators")["code"] == "sql_rejected"
        rendered = observability.metrics.render()
        assert 'sql_queries_total{outcome="ok"} 1' in rendered
        assert 'sql_queries_total{outcome="rejected"} 1' in rendered
        assert "sql_query_duration_seconds_count " in rendered

        assert "error" not in agent_tools.execute_tool("list_indicators", {}, conn)
        assert "error" in agent_tools.execute_tool("does_not_exist", {}, conn)
        rendered = observability.metrics.render()
        assert 'tool_calls_total{outcome="ok",tool="list_indicators"} 1' in rendered
        assert 'tool_calls_total{outcome="unknown",tool="does_not_exist"} 1' in rendered
        assert 'tool_call_duration_seconds_sum{tool="list_indicators"}' in rendered
    finally:
        conn.close()


def test_metrics_registry_summary_and_histogram_formatting():
    registry = observability.MetricsRegistry()
    registry.record_cache("ns", hit=True)
    registry.record_cache("ns", hit=False)
    registry.replace_gauge("cache_entries", 3)
    registry.record_http_request(method="GET", route="/x", status=200, duration_seconds=0.01)
    registry.record_http_request(method="GET", route="/x", status=200, duration_seconds=0.3)
    registry.record_llm_call(
        provider="p", model="m", status="ok", duration_seconds=0.2, usage=LLMUsage(3, 4, 7)
    )
    registry.record_llm_call(provider="p", model="m", status="error", duration_seconds=0.4)
    registry.record_sql("ok", 0.01)
    registry.record_tool("t", "ok", 0.02)
    text = registry.render()

    assert '# HELP http_requests_total Total HTTP requests handled.' in text
    assert 'http_requests_total{method="GET",route="/x",status="200"} 2' in text
    assert 'llm_calls_total{model="m",provider="p",status="ok"} 1' in text
    assert 'llm_calls_total{model="m",provider="p",status="error"} 1' in text
    assert 'llm_tokens_total{model="m",provider="p",type="total"} 7' in text
    assert 'cache_hits_total{namespace="ns"} 1' in text
    assert 'cache_misses_total{namespace="ns"} 1' in text
    assert 'cache_entries 3' in text
    assert 'sql_queries_total{outcome="ok"} 1' in text
    assert 'tool_calls_total{outcome="ok",tool="t"} 1' in text
    # Histogram buckets are cumulative and end with +Inf.
    assert '# TYPE http_request_duration_seconds histogram' in text
    assert 'http_request_duration_seconds_bucket{le="0.005",method="GET",route="/x"} 0' in text
    assert 'http_request_duration_seconds_bucket{le="0.025",method="GET",route="/x"} 1' in text
    assert 'http_request_duration_seconds_bucket{le="+Inf",method="GET",route="/x"} 2' in text
    assert 'http_request_duration_seconds_count{method="GET",route="/x"} 2' in text
    # Summaries expose _sum and _count pairs.
    assert '# TYPE llm_request_duration_seconds summary' in text
    assert 'llm_request_duration_seconds_count{model="m",provider="p"} 2' in text
    assert "nan" not in text.lower()


# --- Health probes & pagination ----------------------------------------------


def test_liveness_and_readiness_probes(full_client):
    client = full_client
    live = client.get("/health/live")
    assert live.status_code == 200 and live.json() == {"status": "ok"}
    ready = client.get("/health/ready")
    assert ready.status_code == 200
    body = ready.json()
    assert body["status"] == "ready" and body["database"] == "connected"
    assert body["snapshot"] is None


def test_readiness_probe_refuses_corrupt_snapshot(tmp_path, monkeypatch):
    from api.main import app
    from pipeline import snapshots

    root = tmp_path / "snapshots"
    monkeypatch.setenv("SNAPSHOT_DIR", str(root))
    # A pointer to a missing snapshot must fail integrity validation -> 503.
    (root / "20261220T000000000000Z").mkdir(parents=True)
    snapshots._atomic_write_json(
        root / "current.json",
        {
            "schema_version": snapshots.POINTER_SCHEMA_VERSION,
            "version": "20261220T000000000000Z",
            "sha256": "0" * 64,
            "published_at": "2026-12-20T00:00:00+00:00",
        },
    )
    api_db.clear_snapshot_cache()
    try:
        with TestClient(app) as client:
            assert client.get("/health/ready").status_code == 503
    finally:
        api_db.clear_snapshot_cache()


def test_data_and_projections_optional_pagination(api_client):
    client, _ = api_client
    full = client.get(f"/data/{GDP_CODE}").json()
    assert len(full) == 18  # 2 countries x 9 years, one indicator
    page = client.get(f"/data/{GDP_CODE}?limit=2&offset=2").json()
    assert page == full[2:4]
    assert len(client.get(f"/data/{GDP_CODE}?limit=3").json()) == 3
    assert client.get(f"/data/{GDP_CODE}?limit=0").status_code == 422
    assert client.get(f"/data/{GDP_CODE}?offset=-1").status_code == 422

    projections = client.get(f"/projections/{GDP_CODE}").json()
    assert len(projections) == 2
    first = client.get(f"/projections/{GDP_CODE}?limit=1&offset=0").json()
    assert first == projections[:1]
    second = client.get(f"/projections/{GDP_CODE}?limit=1&offset=1").json()
    assert second == projections[1:2]
