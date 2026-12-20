"""Opt-in live smoke test for the configured LLM provider.

Never runs in CI or with normal ``pytest``: it needs ``RUN_LLM_LIVE=1`` and a
real provider key. See docs/audit/PHASE2_LLM_PROVIDER.md.
"""

from __future__ import annotations

import os

import pytest

from api.llm import LLMMessage, get_llm

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LLM_LIVE") != "1",
    reason="live LLM test is opt-in (RUN_LLM_LIVE=1 + real provider key)",
)


def test_live_configured_provider_complete_and_stream():
    provider, _model = get_llm()
    messages = [LLMMessage(role="user", content="Réponds simplement : bonjour")]
    completion = provider.complete(messages, max_tokens=32, temperature=0, request_id="live-complete")
    assert completion.message.content.strip()
    assert completion.request_id == "live-complete"

    deltas: list[str] = []
    final = None
    for event in provider.stream(messages, max_tokens=32, temperature=0, request_id="live-stream"):
        if event.text_delta:
            deltas.append(event.text_delta)
        if event.completion is not None:
            final = event.completion
    assert final is not None
    assert "".join(deltas).strip()
    assert final.request_id == "live-stream"
