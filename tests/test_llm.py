"""Tests for the Phase 2 LLM provider layer (no network, no real keys)."""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace

import httpx
import pytest
from google.genai import errors, types

from api import llm
from api.llm import (
    DEFAULT_GROQ_MODEL,
    GeminiProvider,
    GroqProvider,
    LLMError,
    LLMMessage,
    LLMToolCall,
    clear_llm_cache,
    get_llm,
    get_llm_config,
    normalize_llm_error,
)


@pytest.fixture(autouse=True)
def _clear_provider_cache():
    clear_llm_cache()
    yield
    clear_llm_cache()


# --- Fakes ------------------------------------------------------------------

def gemini_response(
    parts: list[types.Part],
    *,
    prompt_tokens: int = 12,
    completion_tokens: int = 4,
    total_tokens: int | None = None,
    finish_reason: str = "STOP",
) -> types.GenerateContentResponse:
    total = total_tokens if total_tokens is not None else prompt_tokens + completion_tokens
    return types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                content=types.Content(role="model", parts=parts),
                finish_reason=finish_reason,
            )
        ],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=prompt_tokens,
            candidates_token_count=completion_tokens,
            total_token_count=total,
        ),
    )


def gemini_text(text: str, **kwargs) -> types.GenerateContentResponse:
    return gemini_response([types.Part(text=text)], **kwargs)


def gemini_tool(
    name: str,
    args: dict,
    *,
    call_id: str | None = None,
    signature: bytes | None = None,
) -> types.GenerateContentResponse:
    part = types.Part(
        function_call=types.FunctionCall(name=name, args=args, id=call_id),
        thought_signature=signature,
    )
    return gemini_response([part])


def api_error(code: int, *, retry_after: str | None = None, detail: str = "raw provider body"):
    headers = {"Retry-After": retry_after} if retry_after is not None else {}
    response = httpx.Response(code, headers=headers)
    return errors.APIError(
        code,
        {"error": {"code": code, "message": detail, "status": "ERROR"}},
        response=response,
    )


class FakeGeminiModels:
    def __init__(self, items: list):
        self.items = list(items)
        self.calls: list[dict] = []

    def _next(self, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        if not self.items:
            raise AssertionError("unexpected Gemini call")
        item = self.items.pop(0)
        if callable(item):
            item = item(model, contents, config)
        if isinstance(item, Exception):
            raise item
        return item

    def generate_content(self, *, model, contents, config):
        return self._next(model, contents, config)

    def generate_content_stream(self, *, model, contents, config):
        item = self._next(model, contents, config)

        def chunks():
            for chunk in item:
                if isinstance(chunk, Exception):
                    raise chunk
                yield chunk

        return chunks()


class FakeGeminiClient:
    def __init__(self, items: list):
        self.models = FakeGeminiModels(items)


class FakeOpenAICompletions:
    def __init__(self, items: list):
        self.items = list(items)
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if not self.items:
            raise AssertionError("unexpected Groq call")
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        if callable(item):
            return item(**kwargs)
        return item


class FakeOpenAIClient:
    def __init__(self, items: list):
        self.completions = FakeOpenAICompletions(items)
        self.chat = SimpleNamespace(completions=self.completions)


def openai_completion(
    *,
    content: str | None = "Réponse",
    tool_calls: list | None = None,
    prompt_tokens: int = 20,
    completion_tokens: int = 7,
    total_tokens: int = 27,
    finish_reason: str = "stop",
):
    message = SimpleNamespace(content=content, tool_calls=tool_calls)
    usage = SimpleNamespace(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
    )
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason=finish_reason)],
        usage=usage,
        model="ignored-response-model",
    )


def openai_tool_call(call_id: str, name: str, arguments: str, index: int = 0):
    return SimpleNamespace(
        id=call_id,
        index=index,
        function=SimpleNamespace(name=name, arguments=arguments),
    )


def log_records(caplog) -> list[dict]:
    records = []
    for record in caplog.records:
        try:
            parsed = json.loads(record.getMessage())
        except (TypeError, ValueError):
            continue
        if isinstance(parsed, dict) and "event" in parsed:
            records.append(parsed)
    return records


# --- Configuration and selection -------------------------------------------

def test_gemini_configuration_uses_official_sdk_variables_and_no_openai(monkeypatch):
    captured = {}

    class FakeClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)
            self.models = None

    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-primary")
    monkeypatch.setenv("GEMINI_FALLBACK_MODEL", "gemini-fallback")
    monkeypatch.setenv("LLM_MODEL", "should-not-be-used-for-gemini")
    monkeypatch.setattr(llm.genai, "Client", FakeClient)
    monkeypatch.setattr(
        llm,
        "OpenAI",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("Gemini must not use openai.OpenAI")),
    )

    assert get_llm_config() == ("gemini", "gemini-primary", True)
    provider, model = get_llm()
    assert isinstance(provider, GeminiProvider)
    assert model == "gemini-primary"
    assert provider.model == "gemini-primary"
    assert provider.fallback_model == "gemini-fallback"
    assert captured["api_key"] == "gemini-test-key"
    assert captured["vertexai"] is False
    assert captured["http_options"].retry_options.attempts == 1
    assert captured["http_options"].timeout == int(llm.DEFAULT_STREAM_TIMEOUT_SECONDS * 1000)


def test_gemini_has_no_default_model_and_requires_explicit_configuration(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_FALLBACK_MODEL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-test-key")

    assert get_llm_config() == ("gemini", None, False)
    with pytest.raises(LLMError) as caught:
        get_llm()
    assert caught.value.code == "llm_not_configured"
    assert caught.value.status_code == 503
    assert "GEMINI_MODEL" in caught.value.message
    assert "gemini-test-key" not in caught.value.message

    monkeypatch.setenv("GEMINI_MODEL", "gemini-primary")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert get_llm_config() == ("gemini", "gemini-primary", False)
    with pytest.raises(LLMError) as caught:
        get_llm()
    assert "GEMINI_API_KEY" in caught.value.message


def test_provider_selection_keeps_groq_first_and_supports_explicit_choice(monkeypatch):
    for name in ("LLM_PROVIDER", "GROQ_API_KEY", "GEMINI_API_KEY", "LLM_MODEL", "GEMINI_MODEL"):
        monkeypatch.delenv(name, raising=False)

    assert get_llm_config() == ("groq", DEFAULT_GROQ_MODEL, False)

    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-model")
    assert get_llm_config() == ("gemini", "gemini-model", True)

    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    assert get_llm_config()[0] == "groq"  # first configured key wins by default

    monkeypatch.setenv("LLM_MODEL", "custom-groq-model")
    assert get_llm_config() == ("groq", "custom-groq-model", True)
    provider, model = get_llm()
    assert isinstance(provider, GroqProvider)
    assert model == "custom-groq-model"

    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    assert get_llm_config() == ("gemini", "gemini-model", True)


# --- Gemini completion ------------------------------------------------------

def test_gemini_complete_uses_sdk_config_tools_usage_and_structured_logs(caplog):
    caplog.set_level(logging.INFO, logger="api.llm")
    fake = FakeGeminiClient([gemini_text("Bonjour", prompt_tokens=15, completion_tokens=6, total_tokens=21)])
    tools = [
        {
            "type": "function",
            "function": {
                "name": "get_indicator_timeseries",
                "description": "Série",
                "parameters": {
                    "type": "object",
                    "properties": {"indicator": {"type": "string"}},
                    "required": ["indicator"],
                },
            },
        }
    ]
    provider = GeminiProvider(api_key="SECRET-GEMINI-KEY", model="gemini-primary", client=fake, timeout=12)

    completion = provider.complete(
        [
            LLMMessage(role="system", content="Tu es un analyste."),
            LLMMessage(role="user", content="PIB du Kenya ?"),
        ],
        tools=tools,
        temperature=0.2,
        max_tokens=321,
        request_id="req-complete-1",
    )

    assert completion.message.content == "Bonjour"
    assert completion.message.role == "assistant"
    assert completion.message.tool_calls == ()
    assert completion.provider == "gemini"
    assert completion.model == "gemini-primary"
    assert completion.usage.input_tokens == 15
    assert completion.usage.output_tokens == 6
    assert completion.usage.total_tokens == 21
    assert completion.attempts == 1
    assert completion.fallback_used is False
    assert completion.request_id == "req-complete-1"

    call = fake.models.calls[0]
    assert call["model"] == "gemini-primary"
    assert [content.role for content in call["contents"]] == ["user"]
    assert call["contents"][0].parts[0].text == "PIB du Kenya ?"
    config = call["config"]
    assert config.system_instruction == "Tu es un analyste."
    assert config.temperature == 0.2
    assert config.max_output_tokens == 321
    assert config.automatic_function_calling.disable is True
    assert config.http_options.timeout == 12000
    assert config.http_options.retry_options.attempts == 1
    declaration = config.tools[0].function_declarations[0]
    assert declaration.name == "get_indicator_timeseries"
    assert declaration.parameters_json_schema["required"] == ["indicator"]

    calls = [r for r in log_records(caplog) if r["event"] == "llm_call"]
    assert len(calls) == 1
    assert calls[0]["status"] == "ok"
    assert calls[0]["provider"] == "gemini"
    assert calls[0]["model"] == "gemini-primary"
    assert calls[0]["input_tokens"] == 15
    assert calls[0]["output_tokens"] == 6
    assert calls[0]["total_tokens"] == 21
    assert calls[0]["stream"] is False
    assert calls[0]["latency_ms"] >= 0
    assert calls[0]["request_id"] == "req-complete-1"
    assert "SECRET-GEMINI-KEY" not in caplog.text


def test_gemini_function_call_history_preserves_thought_signature_and_tool_response():
    signature = b"thought-signature-123"
    fake = FakeGeminiClient(
        [
            gemini_tool(
                "get_indicator_timeseries",
                {"indicator": "gdp", "countries": ["KEN"]},
                call_id="gemini-call-1",
                signature=signature,
            ),
            gemini_text("Le PIB est disponible."),
        ]
    )
    provider = GeminiProvider(api_key="key", model="gemini-primary", client=fake)
    messages = [LLMMessage(role="user", content="PIB du Kenya ?")]

    first = provider.complete(messages)
    assert len(first.message.tool_calls) == 1
    call = first.message.tool_calls[0]
    assert call.id == "gemini-call-1"
    assert call.provider_id == "gemini-call-1"
    assert call.name == "get_indicator_timeseries"
    assert call.arguments == {"indicator": "gdp", "countries": ["KEN"]}
    assert first.message.content == ""

    messages.append(first.message)
    messages.append(
        LLMMessage(
            role="tool",
            content=json.dumps({"series": [{"year": 2023, "value": 1.0}]}),
            tool_call_id=call.id,
            tool_name=call.name,
        )
    )
    second = provider.complete(messages)
    assert second.message.content == "Le PIB est disponible."

    second_call = fake.models.calls[1]
    roles = [content.role for content in second_call["contents"]]
    assert roles == ["user", "model", "user"]
    model_parts = second_call["contents"][1].parts
    assert model_parts[0].thought_signature == signature
    assert model_parts[0].function_call.name == "get_indicator_timeseries"
    tool_part = second_call["contents"][2].parts[0]
    assert tool_part.function_response.name == "get_indicator_timeseries"
    assert tool_part.function_response.id == "gemini-call-1"
    assert tool_part.function_response.response == {"series": [{"year": 2023, "value": 1.0}]}


# --- Gemini retries, fallback and errors -----------------------------------

def test_gemini_retries_429_then_succeeds_and_honours_retry_after(caplog):
    caplog.set_level(logging.INFO, logger="api.llm")
    sleeps: list[float] = []
    fake = FakeGeminiClient([api_error(429, retry_after="2"), gemini_text("ok")])
    provider = GeminiProvider(api_key="SECRET", model="gemini-primary", client=fake, sleep=sleeps.append)

    completion = provider.complete([LLMMessage(role="user", content="Bonjour")], request_id="req-retry")

    assert completion.message.content == "ok"
    assert completion.attempts == 2
    assert sleeps == [2.0]
    events = [r["event"] for r in log_records(caplog)]
    assert events == ["llm_retry", "llm_call"]
    assert "SECRET" not in caplog.text


def test_gemini_retries_5xx_with_exponential_backoff_then_succeeds():
    sleeps: list[float] = []
    fake = FakeGeminiClient([api_error(503), api_error(500), gemini_text("ok")])
    provider = GeminiProvider(
        api_key="key",
        model="gemini-primary",
        client=fake,
        max_retries=2,
        sleep=sleeps.append,
    )
    completion = provider.complete([LLMMessage(role="user", content="Bonjour")])
    assert completion.attempts == 3
    assert sleeps == [0.5, 1.0]


def test_gemini_timeout_is_retryable():
    sleeps: list[float] = []
    fake = FakeGeminiClient([TimeoutError("slow"), gemini_text("ok")])
    provider = GeminiProvider(api_key="key", model="gemini-primary", client=fake, sleep=sleeps.append)
    completion = provider.complete([LLMMessage(role="user", content="Bonjour")])
    assert completion.attempts == 2
    assert sleeps == [0.5]


def test_gemini_switches_to_fallback_model_after_primary_failures(caplog):
    caplog.set_level(logging.INFO, logger="api.llm")
    sleeps: list[float] = []
    fake = FakeGeminiClient([api_error(503), api_error(503), api_error(503), gemini_text("secours")])
    provider = GeminiProvider(
        api_key="key",
        model="gemini-primary",
        fallback_model="gemini-fallback",
        client=fake,
        max_retries=2,
        sleep=sleeps.append,
    )
    completion = provider.complete([LLMMessage(role="user", content="Bonjour")], request_id="req-fb")
    assert completion.message.content == "secours"
    assert completion.model == "gemini-fallback"
    assert completion.fallback_used is True
    assert completion.attempts == 4
    assert [call["model"] for call in fake.models.calls] == [
        "gemini-primary",
        "gemini-primary",
        "gemini-primary",
        "gemini-fallback",
    ]
    assert sleeps == [0.5, 1.0]
    recorded = log_records(caplog)
    assert any(r["event"] == "llm_fallback" and r["to_model"] == "gemini-fallback" for r in recorded)
    success = [r for r in recorded if r["event"] == "llm_call"][-1]
    assert success["model"] == "gemini-fallback"
    assert success["fallback_used"] is True


def test_gemini_long_retry_after_skips_local_wait_and_uses_fallback():
    sleeps: list[float] = []
    fake = FakeGeminiClient([api_error(429, retry_after="120"), gemini_text("secours")])
    provider = GeminiProvider(
        api_key="key",
        model="gemini-primary",
        fallback_model="gemini-fallback",
        client=fake,
        max_retry_after=30,
        sleep=sleeps.append,
    )
    completion = provider.complete([LLMMessage(role="user", content="Bonjour")])
    assert completion.message.content == "secours"
    assert completion.fallback_used is True
    assert sleeps == []


def test_gemini_auth_error_is_not_retried_and_does_not_fallback():
    sleeps: list[float] = []
    fake = FakeGeminiClient([api_error(401)])
    provider = GeminiProvider(
        api_key="key",
        model="gemini-primary",
        fallback_model="gemini-fallback",
        client=fake,
        sleep=sleeps.append,
    )
    with pytest.raises(LLMError) as caught:
        provider.complete([LLMMessage(role="user", content="Bonjour")], request_id="req-auth")
    error = caught.value
    assert error.code == "llm_auth_failed"
    assert error.status_code == 401
    assert error.attempts == 1
    assert error.request_id == "req-auth"
    assert sleeps == []
    assert [call["model"] for call in fake.models.calls] == ["gemini-primary"]


def test_normalized_error_never_leaks_raw_provider_body_or_key(caplog):
    caplog.set_level(logging.INFO, logger="api.llm")
    secret = "SECRET-API-KEY-123"
    fake = FakeGeminiClient(
        [
            api_error(503, detail=f"upstream exploded key={secret}"),
            api_error(503, detail=f"upstream exploded key={secret}"),
            api_error(503, detail=f"upstream exploded key={secret}"),
            api_error(503, detail=f"upstream exploded key={secret}"),
            api_error(503, detail=f"upstream exploded key={secret}"),
            api_error(503, detail=f"upstream exploded key={secret}"),
        ]
    )
    provider = GeminiProvider(
        api_key=secret,
        model="gemini-primary",
        fallback_model="gemini-fallback",
        client=fake,
        max_retries=0,
        sleep=lambda _: None,
    )
    with pytest.raises(LLMError) as caught:
        provider.complete([LLMMessage(role="user", content="Bonjour")], request_id="req-error")
    error = caught.value
    assert error.code == "llm_provider_error"
    assert error.status_code == 502
    assert error.request_id == "req-error"
    assert error.attempts == 2
    assert set(error.to_dict()) == {"code", "message", "request_id"}
    assert secret not in error.message
    assert "upstream exploded" not in error.message
    assert secret not in str(error)
    assert secret not in caplog.text
    assert "upstream exploded" not in caplog.text
    failures = [r for r in log_records(caplog) if r["event"] == "llm_call" and r["status"] == "error"]
    assert len(failures) == 1
    assert failures[0]["error_code"] == "llm_provider_error"
    assert failures[0]["http_status"] == 502


def test_normalize_llm_error_contract_for_timeout_connection_and_unknown():
    timeout = normalize_llm_error(httpx.ReadTimeout("slow"), request_id="req-1")
    assert timeout.to_dict() == {
        "code": "llm_timeout",
        "message": timeout.message,
        "request_id": "req-1",
    }
    assert timeout.status_code == 504
    assert timeout.retryable is True

    connection = normalize_llm_error(httpx.ConnectError("down"), request_id="req-2")
    assert connection.code == "llm_unreachable"
    assert connection.status_code == 504

    unknown = normalize_llm_error(RuntimeError("raw secret detail"), request_id="req-3")
    assert unknown.code == "llm_provider_error"
    assert unknown.status_code == 502
    assert "raw secret detail" not in unknown.message
    assert set(unknown.to_dict()) == {"code", "message", "request_id"}


# --- Gemini streaming -------------------------------------------------------

def test_gemini_stream_yields_text_deltas_usage_and_logs(caplog):
    caplog.set_level(logging.INFO, logger="api.llm")
    fake = FakeGeminiClient(
        [
            [
                gemini_text("Bonjour", prompt_tokens=10, completion_tokens=1, total_tokens=11),
                gemini_text(" le monde", prompt_tokens=10, completion_tokens=3, total_tokens=13),
            ]
        ]
    )
    provider = GeminiProvider(api_key="SECRET", model="gemini-primary", client=fake)

    events = list(
        provider.stream(
            [LLMMessage(role="user", content="Bonjour")],
            request_id="req-stream",
        )
    )
    assert [event.text_delta for event in events if event.text_delta is not None] == ["Bonjour", " le monde"]
    final = events[-1].completion
    assert final is not None
    assert final.message.content == "Bonjour le monde"
    assert final.usage.input_tokens == 10
    assert final.usage.output_tokens == 3
    assert final.usage.total_tokens == 13
    assert final.attempts == 1
    assert final.request_id == "req-stream"
    config = fake.models.calls[0]["config"]
    assert config.http_options.timeout == int(llm.DEFAULT_STREAM_TIMEOUT_SECONDS * 1000)
    calls = [r for r in log_records(caplog) if r["event"] == "llm_call"]
    assert len(calls) == 1
    assert calls[0]["stream"] is True
    assert calls[0]["total_tokens"] == 13
    assert "SECRET" not in caplog.text


def test_gemini_stream_function_calls_preserve_parts():
    sig1 = b"sig-one"
    sig2 = b"sig-two"
    chunk = gemini_response(
        [
            types.Part(text="Je vérifie. "),
            types.Part(
                function_call=types.FunctionCall(name="list_countries", args={}, id="fc-1"),
                thought_signature=sig1,
            ),
            types.Part(
                function_call=types.FunctionCall(name="get_indicator_ranking", args={"indicator": "gdp"}),
                thought_signature=sig2,
            ),
        ]
    )
    fake = FakeGeminiClient([[chunk]])
    provider = GeminiProvider(api_key="key", model="gemini-primary", client=fake)
    events = list(provider.stream([LLMMessage(role="user", content="Classe les pays")]))
    assert events[0].text_delta == "Je vérifie. "
    final = events[-1].completion
    assert final is not None
    assert final.message.content == "Je vérifie. "
    calls = final.message.tool_calls
    assert [call.name for call in calls] == ["list_countries", "get_indicator_ranking"]
    assert calls[0].id == "fc-1"
    assert calls[1].id == "call_2"
    assert calls[1].provider_id is None
    assert calls[1].arguments == {"indicator": "gdp"}
    assert final.message.provider_parts[1].thought_signature == sig1
    assert final.message.provider_parts[2].thought_signature == sig2


def test_gemini_stream_retries_before_first_token_without_duplicates():
    sleeps: list[float] = []
    fake = FakeGeminiClient(
        [
            [api_error(429, retry_after="1")],
            [gemini_text("OK")],
        ]
    )
    provider = GeminiProvider(api_key="key", model="gemini-primary", client=fake, sleep=sleeps.append)
    events = list(
        provider.stream(
            [LLMMessage(role="user", content="Bonjour")],
            request_id="req-stream-retry",
        )
    )
    assert [event.text_delta for event in events if event.text_delta is not None] == ["OK"]
    final = events[-1].completion
    assert final is not None
    assert final.attempts == 2
    assert sleeps == [1.0]
    assert len(fake.models.calls) == 2


def test_gemini_stream_does_not_retry_or_fallback_after_visible_text(caplog):
    caplog.set_level(logging.INFO, logger="api.llm")
    sleeps: list[float] = []
    fake = FakeGeminiClient(
        [
            [
                gemini_text("partiel"),
                api_error(503),
            ]
        ]
    )
    provider = GeminiProvider(
        api_key="key",
        model="gemini-primary",
        fallback_model="gemini-fallback",
        client=fake,
        sleep=sleeps.append,
    )
    seen: list[str] = []
    with pytest.raises(LLMError) as caught:
        for event in provider.stream(
            [LLMMessage(role="user", content="Bonjour")],
            request_id="req-mid",
        ):
            if event.text_delta:
                seen.append(event.text_delta)
    assert seen == ["partiel"]
    assert caught.value.code == "llm_provider_error"
    assert caught.value.request_id == "req-mid"
    assert sleeps == []
    assert len(fake.models.calls) == 1
    failures = [r for r in log_records(caplog) if r["event"] == "llm_call" and r["status"] == "error"]
    assert len(failures) == 1
    assert failures[0]["stream"] is True


# --- Groq provider ----------------------------------------------------------

def test_groq_complete_function_call_usage_and_logs(caplog):
    caplog.set_level(logging.INFO, logger="api.llm")
    tool_call = openai_tool_call("call_abc", "get_indicator_ranking", '{"indicator": "gdp", "top_n": 3}')
    fake = FakeOpenAIClient([openai_completion(content=None, tool_calls=[tool_call])])
    provider = GroqProvider(api_key="SECRET-GROQ", model="groq-model", client=fake)

    completion = provider.complete(
        [
            LLMMessage(role="system", content="system"),
            LLMMessage(role="user", content="Top 3 PIB"),
        ],
        tools=[{"type": "function", "function": {"name": "get_indicator_ranking", "parameters": {}}}],
        max_tokens=100,
        request_id="req-groq",
    )
    assert completion.provider == "groq"
    assert completion.model == "groq-model"
    assert completion.message.content == ""
    assert completion.message.tool_calls[0].id == "call_abc"
    assert completion.message.tool_calls[0].arguments == {"indicator": "gdp", "top_n": 3}
    assert completion.usage.total_tokens == 27
    call = fake.completions.calls[0]
    assert call["model"] == "groq-model"
    assert call["tool_choice"] == "auto"
    assert call["max_tokens"] == 100
    assert call["messages"][0] == {"role": "system", "content": "system"}
    assert call["messages"][1] == {"role": "user", "content": "Top 3 PIB"}
    logs = [r for r in log_records(caplog) if r["event"] == "llm_call"]
    assert logs[0]["provider"] == "groq"
    assert logs[0]["total_tokens"] == 27
    assert "SECRET-GROQ" not in caplog.text


def test_groq_streams_text_and_tool_call_arguments_and_usage():
    def chunks():
        yield SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content="Je ", tool_calls=None), finish_reason=None)],
            usage=None,
        )
        yield SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content="cherche", tool_calls=None), finish_reason=None)],
            usage=None,
        )
        yield SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(
                        content=None,
                        tool_calls=[
                            SimpleNamespace(
                                index=0,
                                id="call_1",
                                function=SimpleNamespace(name="get_indicator_ranking", arguments='{"indicator":'),
                            )
                        ],
                    ),
                    finish_reason=None,
                )
            ],
            usage=None,
        )
        yield SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(
                        content=None,
                        tool_calls=[
                            SimpleNamespace(
                                index=0,
                                id=None,
                                function=SimpleNamespace(name=None, arguments=' "gdp"}'),
                            )
                        ],
                    ),
                    finish_reason="tool_calls",
                )
            ],
            usage=None,
        )
        yield SimpleNamespace(
            choices=[],
            usage=SimpleNamespace(prompt_tokens=9, completion_tokens=5, total_tokens=14),
        )

    fake = FakeOpenAIClient([chunks()])
    provider = GroqProvider(api_key="key", model="groq-model", client=fake)
    events = list(provider.stream([LLMMessage(role="user", content="Top PIB")]))
    assert [event.text_delta for event in events if event.text_delta is not None] == ["Je ", "cherche"]
    final = events[-1].completion
    assert final is not None
    assert final.message.content == "Je cherche"
    assert final.message.tool_calls[0].id == "call_1"
    assert final.message.tool_calls[0].arguments == {"indicator": "gdp"}
    assert final.usage.input_tokens == 9
    assert final.usage.output_tokens == 5
    assert final.usage.total_tokens == 14
    assert final.finish_reason == "tool_calls"
    call = fake.completions.calls[0]
    assert call["stream"] is True
    assert call["stream_options"] == {"include_usage": True}


def test_groq_retries_429_using_retry_after():
    sleeps: list[float] = []
    response = httpx.Response(429, headers={"Retry-After": "3"})
    error = RuntimeError("rate limited")
    error.status_code = 429
    error.response = response
    fake = FakeOpenAIClient([error, openai_completion(content="ok")])
    provider = GroqProvider(api_key="key", model="groq-model", client=fake, sleep=sleeps.append)
    completion = provider.complete([LLMMessage(role="user", content="Bonjour")])
    assert completion.message.content == "ok"
    assert completion.attempts == 2
    assert sleeps == [3.0]


def test_groq_provider_uses_openai_client_when_no_double_injected(monkeypatch):
    captured = {}

    class FakeOpenAI:
        def __init__(self, **kwargs):
            captured.update(kwargs)
            self.chat = SimpleNamespace(completions=FakeOpenAICompletions([]))

    monkeypatch.setattr(llm, "OpenAI", FakeOpenAI)
    provider = GroqProvider(api_key="groq-key", model="groq-model", timeout=5.0)
    assert isinstance(provider, GroqProvider)
    assert captured == {
        "api_key": "groq-key",
        "base_url": llm.GROQ_BASE_URL,
        "timeout": 5.0,
        "max_retries": 0,
    }


def test_llm_tool_call_parsing_is_defensive():
    assert LLMToolCall(id="x", name="n").arguments == {}
    fake = FakeOpenAIClient(
        [openai_completion(content="ok", tool_calls=[openai_tool_call("id", "n", "not-json")])]
    )
    provider = GroqProvider(api_key="key", model="groq-model", client=fake)
    completion = provider.complete([LLMMessage(role="user", content="x")])
    assert completion.message.tool_calls[0].arguments == {}

# --- Phase 5: structured response schema ------------------------------------

def test_gemini_complete_forwards_response_schema_as_json_config():
    schema = {
        "title": "CorrectionReply",
        "type": "object",
        "properties": {"reply": {"type": "string"}},
        "required": ["reply"],
        "additionalProperties": False,
    }
    fake = FakeGeminiClient([gemini_text('{"reply": "ok"}')])
    provider = GeminiProvider(api_key="SECRET", model="gemini-test", client=fake)

    completion = provider.complete(
        [LLMMessage(role="user", content="corrige")],
        response_schema=schema,
    )
    config = fake.models.calls[0]["config"]
    assert config.response_mime_type == "application/json"
    assert config.response_schema == schema
    assert completion.message.content == '{"reply": "ok"}'

    plain = FakeGeminiClient([gemini_text("ok")])
    GeminiProvider(api_key="SECRET", model="gemini-test", client=plain).complete(
        [LLMMessage(role="user", content="bonjour")]
    )
    plain_config = plain.models.calls[0]["config"]
    assert plain_config.response_mime_type is None
    assert plain_config.response_schema is None


def test_groq_complete_forwards_response_schema_as_json_schema_format():
    schema = {
        "title": "CorrectionReply",
        "type": "object",
        "properties": {"reply": {"type": "string"}},
        "required": ["reply"],
        "additionalProperties": False,
    }
    fake = FakeOpenAIClient([openai_completion(content='{"reply": "ok"}')])
    provider = GroqProvider(api_key="SECRET", model="groq-test", client=fake)

    completion = provider.complete(
        [LLMMessage(role="user", content="corrige")],
        response_schema=schema,
    )
    assert completion.message.content == '{"reply": "ok"}'
    kwargs = fake.completions.calls[0]
    assert kwargs["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "CorrectionReply", "schema": schema},
    }

    plain = FakeOpenAIClient([openai_completion()])
    GroqProvider(api_key="SECRET", model="groq-test", client=plain).complete(
        [LLMMessage(role="user", content="bonjour")]
    )
    assert "response_format" not in plain.completions.calls[0]


# --- Gemini thinking level (latency) ---------------------------------------

def test_gemini_thinking_level_is_forwarded_and_configurable(monkeypatch):
    fake = FakeGeminiClient([gemini_text("ok")])
    provider = GeminiProvider(
        api_key="key", model="gemini-3.5-flash-lite", client=fake, thinking_level="low"
    )
    provider.complete([LLMMessage(role="user", content="Bonjour")])
    config = fake.models.calls[0]["config"]
    assert config.thinking_config.thinking_level == types.ThinkingLevel.LOW
    assert config.thinking_config.include_thoughts is False

    # No thinking config when disabled.
    plain = FakeGeminiClient([gemini_text("ok")])
    GeminiProvider(api_key="key", model="m", client=plain, thinking_level=None).complete(
        [LLMMessage(role="user", content="Bonjour")]
    )
    assert plain.models.calls[0]["config"].thinking_config is None

    # Environment setting drives get_llm() (default low, off disables).
    class FakeClient:
        def __init__(self, **kwargs):
            self.models = None

    monkeypatch.setattr(llm.genai, "Client", FakeClient)
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.delenv("GEMINI_THINKING_LEVEL", raising=False)
    provider, _ = get_llm()
    assert provider.thinking_level == "low"
    clear_llm_cache()
    monkeypatch.setenv("GEMINI_THINKING_LEVEL", "off")
    provider, _ = get_llm()
    assert provider.thinking_level is None
    clear_llm_cache()
    monkeypatch.setenv("GEMINI_THINKING_LEVEL", "nonsense")
    provider, _ = get_llm()
    assert provider.thinking_level == "low"


def test_gemini_retries_without_thinking_when_model_rejects_it():
    fake = FakeGeminiClient(
        [
            api_error(400, detail="thinking_level is not supported for this model"),
            gemini_text("ok"),
        ]
    )
    provider = GeminiProvider(
        api_key="key", model="gemini-old", client=fake, thinking_level="low"
    )
    completion = provider.complete([LLMMessage(role="user", content="Bonjour")])
    assert completion.message.content == "ok"
    assert fake.models.calls[0]["config"].thinking_config is not None
    assert fake.models.calls[1]["config"].thinking_config is None
    assert provider.thinking_level == "low"
    assert provider._thinking_disabled is True

    # Streaming path: rejection before the first chunk also retries plain.
    stream_fake = FakeGeminiClient(
        [
            api_error(400, detail="thinking is not supported"),
            [gemini_text("Bonjour")],
        ]
    )
    stream_provider = GeminiProvider(
        api_key="key", model="gemini-old", client=stream_fake, thinking_level="low"
    )
    events = list(
        stream_provider.stream([LLMMessage(role="user", content="Bonjour")])
    )
    assert [e.text_delta for e in events if e.text_delta] == ["Bonjour"]
    assert stream_fake.models.calls[1]["config"].thinking_config is None
