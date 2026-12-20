"""Unit tests for the API security primitives (no DB, no network)."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from api import security
from api.routes.export import _csv_safe


@pytest.fixture(autouse=True)
def _reset_caches(monkeypatch):
    for cache in (
        security.allowed_origins,
        security.configured_api_keys,
        security.require_api_key_enabled,
    ):
        cache.cache_clear()
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://dashboard.example")
    monkeypatch.setenv("AGENT_SITE_ONLY", "1")
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "1")
    monkeypatch.delenv("API_KEYS", raising=False)
    monkeypatch.delenv("REQUIRE_API_KEY", raising=False)
    yield
    for cache in (
        security.allowed_origins,
        security.configured_api_keys,
        security.require_api_key_enabled,
    ):
        cache.cache_clear()


def test_default_origins_include_dashboard_and_frontend_dev(monkeypatch):
    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    monkeypatch.delenv("ALLOW_WILDCARD_CORS", raising=False)
    security.allowed_origins.cache_clear()
    origins = security.allowed_origins()
    assert "https://opendataviz.onrender.com" in origins
    assert "http://localhost:4321" in origins
    assert "http://localhost:5173" in origins
    assert "http://127.0.0.1:5173" in origins
    assert "*" not in origins


def make_request(headers=None, client=("203.0.113.9", 5000)):
    raw_headers = [
        (key.lower().encode("latin-1"), value.encode("latin-1"))
        for key, value in (headers or {}).items()
    ]
    return Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "https",
            "path": "/agent/chat",
            "raw_path": b"/agent/chat",
            "query_string": b"",
            "headers": raw_headers,
            "client": client,
            "server": ("api.example", 443),
        }
    )


def test_client_ip_uses_rightmost_forwarded_entry():
    request = make_request(
        {"x-forwarded-for": "1.1.1.1, 198.51.100.7", "x-real-ip": "10.0.0.1"}
    )
    # The right-most entry is the one appended by the trusted proxy; the
    # left-most one is client-supplied and must be ignored.
    assert security.client_ip(request) == "198.51.100.7"


def test_client_ip_rejects_garbage_forwarded_header():
    request = make_request(
        {"x-forwarded-for": "<script>alert(1)</script>"}, client=("192.0.2.5", 1)
    )
    assert security.client_ip(request) == "192.0.2.5"


def test_client_ip_can_disable_proxy_trust(monkeypatch):
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "0")
    request = make_request({"x-forwarded-for": "198.51.100.7"}, client=("192.0.2.5", 1))
    assert security.client_ip(request) == "192.0.2.5"


def test_invalid_key_does_not_create_a_fresh_bucket(monkeypatch):
    monkeypatch.setenv("API_KEYS", "valid_key_0123456789abcdef")

    no_key = security.rate_limit_identity(make_request())
    junk = security.rate_limit_identity(make_request({"x-api-key": "rotating-junk"}))
    assert no_key == junk == "ip:203.0.113.9"


def test_valid_key_gets_its_own_bucket(monkeypatch):
    monkeypatch.setenv("API_KEYS", "valid_key_0123456789abcdef")
    identity = security.rate_limit_identity(
        make_request(
            {"x-api-key": "valid_key_0123456789abcdef"},
            client=("203.0.113.9", 1),
        )
    )
    assert identity.startswith("key:")
    assert "203.0.113.9" not in identity


def test_short_configured_keys_are_ignored(monkeypatch):
    monkeypatch.setenv("API_KEYS", "short")
    assert security.configured_api_keys() == frozenset()
    assert not security.is_valid_api_key("short")


def test_bearer_key_is_accepted(monkeypatch):
    monkeypatch.setenv("API_KEYS", "valid_key_0123456789abcdef")
    request = make_request(
        {"authorization": "Bearer valid_key_0123456789abcdef"}
    )
    assert security.extract_api_key(request) == "valid_key_0123456789abcdef"
    assert security.is_valid_api_key("valid_key_0123456789abcdef")


def test_mandatory_key_mode_rejects_anonymous(monkeypatch):
    monkeypatch.setenv("API_KEYS", "valid_key_0123456789abcdef")
    monkeypatch.setenv("REQUIRE_API_KEY", "1")
    with pytest.raises(HTTPException) as excinfo:
        security.require_api_key(make_request())
    assert excinfo.value.status_code == 401
    assert excinfo.value.headers["WWW-Authenticate"] == "Bearer"

    # A valid key passes.
    security.require_api_key(
        make_request({"x-api-key": "valid_key_0123456789abcdef"})
    )


def test_mandatory_key_mode_without_keys_stays_open(monkeypatch):
    monkeypatch.setenv("REQUIRE_API_KEY", "1")
    assert not security.require_api_key_enabled()
    security.require_api_key(make_request())


def test_site_origin_guard(monkeypatch):
    monkeypatch.setenv("API_KEYS", "valid_key_0123456789abcdef")

    security.require_site_origin(make_request({"origin": "https://dashboard.example"}))

    with pytest.raises(HTTPException) as excinfo:
        security.require_site_origin(make_request({"origin": "https://evil.example"}))
    assert excinfo.value.status_code == 403

    # Programmatic clients with a valid key bypass the browser-origin guard.
    security.require_site_origin(
        make_request(
            {
                "origin": "https://evil.example",
                "x-api-key": "valid_key_0123456789abcdef",
            }
        )
    )


def test_site_origin_guard_can_be_disabled(monkeypatch):
    monkeypatch.setenv("AGENT_SITE_ONLY", "0")
    security.require_site_origin(make_request({"origin": "https://evil.example"}))


def test_wildcard_cors_is_refused_by_default(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", "*")
    assert security.allowed_origins() == ["https://opendataviz.onrender.com"]


def test_csv_formula_injection_is_neutralised():
    assert _csv_safe("=HYPERLINK('http://evil')") == "'=HYPERLINK('http://evil')"
    assert _csv_safe("+1+1") == "'+1+1"
    assert _csv_safe("-cmd") == "'-cmd"
    assert _csv_safe("@SUM(A1)") == "'@SUM(A1)"
    assert _csv_safe("Kenya") == "Kenya"
    assert _csv_safe(2025) == 2025
