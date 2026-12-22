"""Tests for the in-process self-ping that keeps a free Render instance awake."""

from __future__ import annotations

import asyncio
import logging

import httpx
import pytest

from api import keepalive


def test_resolve_self_ping_disabled_without_public_url(monkeypatch):
    monkeypatch.delenv("RENDER_EXTERNAL_URL", raising=False)
    monkeypatch.delenv("KEEPALIVE_PUBLIC_URL", raising=False)
    monkeypatch.delenv("KEEPALIVE_SELF_PING_SECONDS", raising=False)
    assert keepalive.resolve_self_ping() is None


def test_resolve_self_ping_uses_render_url_and_default_interval(monkeypatch):
    monkeypatch.delenv("KEEPALIVE_PUBLIC_URL", raising=False)
    monkeypatch.delenv("KEEPALIVE_SELF_PING_SECONDS", raising=False)
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://demo.onrender.com/")
    assert keepalive.resolve_self_ping() == (
        "https://demo.onrender.com/health/live",
        600,
    )


def test_resolve_self_ping_prefers_explicit_url_and_clamps_interval(monkeypatch):
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://render.onrender.com")
    monkeypatch.setenv("KEEPALIVE_PUBLIC_URL", "https://custom.example/")
    monkeypatch.setenv("KEEPALIVE_SELF_PING_SECONDS", "5")
    assert keepalive.resolve_self_ping() == (
        "https://custom.example/health/live",
        keepalive.MIN_SELF_PING_SECONDS,
    )


def test_resolve_self_ping_disabled_when_interval_is_zero(monkeypatch):
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://demo.onrender.com")
    monkeypatch.setenv("KEEPALIVE_SELF_PING_SECONDS", "0")
    assert keepalive.resolve_self_ping() is None


def test_self_ping_loop_survives_errors_and_retries(monkeypatch, caplog):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if len(calls) == 1:
            raise httpx.ConnectError("network down", request=request)
        return httpx.Response(200)

    real_sleep = asyncio.sleep

    async def fake_sleep(_seconds: float) -> None:
        if len(calls) >= 2:
            raise asyncio.CancelledError
        await real_sleep(0)

    monkeypatch.setattr(keepalive.asyncio, "sleep", fake_sleep)
    transport = httpx.MockTransport(handler)
    with caplog.at_level(logging.INFO, logger="api"):
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(
                keepalive.self_ping_loop(
                    "https://demo.onrender.com/health/live",
                    600,
                    transport=transport,
                )
            )
    assert calls == [
        "https://demo.onrender.com/health/live",
        "https://demo.onrender.com/health/live",
    ]
    events = [record.getMessage() for record in caplog.records]
    assert any("keepalive_self_ping_failed" in message for message in events)
    assert any("keepalive_self_ping" in message and "200" in message for message in events)
