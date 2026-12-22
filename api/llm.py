"""LLM providers for the conversational agent.

The public surface is the :class:`LLMProvider` interface: one method for a
regular completion and one for a streamed completion, both returning
provider-neutral messages, tool calls and token usage.

Two providers are implemented:

* :class:`GeminiProvider` uses the official ``google-genai`` SDK and reads
  ``GEMINI_API_KEY``, ``GEMINI_MODEL`` and the optional
  ``GEMINI_FALLBACK_MODEL``. There is deliberately **no default Gemini model**:
  model identifiers change too often to be hard-coded and must be explicit.
* :class:`GroqProvider` keeps the existing Groq integration through the
  ``openai`` SDK (``GROQ_API_KEY``, optional ``LLM_MODEL``).

Both share retries with exponential backoff on 429/5xx/timeouts, respect
``Retry-After``, switch to the configured fallback model when the primary
fails, log structured usage/latency records without ever logging API keys, and
raise :class:`LLMError` with a normalized ``code`` / ``message`` /
``request_id`` contract.
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache
from typing import Any, Literal

import httpx
from dotenv import load_dotenv
from google import genai
from google.genai import types
from openai import OpenAI

from .budget import record_tokens
from .observability import metrics

load_dotenv()

logger = logging.getLogger(__name__)

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"

DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_STREAM_TIMEOUT_SECONDS = 60.0
DEFAULT_MAX_RETRIES = 2
DEFAULT_BACKOFF_SECONDS = 0.5
MAX_BACKOFF_SECONDS = 8.0
MAX_RETRY_AFTER_SECONDS = 60.0

# Gemini 3 models think dynamically by default, which adds seconds before the
# first visible token. A low thinking level keeps tool choice reliable while
# cutting latency; override with GEMINI_THINKING_LEVEL (off|minimal|low|medium|high).
GEMINI_THINKING_LEVELS = frozenset({"minimal", "low", "medium", "high"})
DEFAULT_GEMINI_THINKING_LEVEL = "low"
_STREAM_END = object()


@dataclass(frozen=True)
class LLMUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
        }


@dataclass(frozen=True)
class LLMToolCall:
    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    # Provider-assigned call id, when the provider supplies one. Gemini does
    # not always return an id; the generic ``id`` is then synthesized so the
    # agent loop and citations can address the call.
    provider_id: str | None = None


@dataclass
class LLMMessage:
    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: tuple[LLMToolCall, ...] = ()
    tool_call_id: str | None = None
    tool_name: str | None = None
    # Opaque provider-native parts (e.g. Gemini Part objects carrying thought
    # signatures). Never serialized to clients or logs.
    provider_parts: Any = field(default=None, repr=False, compare=False)


@dataclass
class LLMCompletion:
    message: LLMMessage
    provider: str
    model: str
    usage: LLMUsage
    latency_ms: float
    finish_reason: str | None = None
    attempts: int = 1
    fallback_used: bool = False
    request_id: str | None = None


@dataclass
class LLMStreamEvent:
    text_delta: str | None = None
    completion: LLMCompletion | None = None


class LLMError(Exception):
    """Normalized provider failure.

    ``to_dict()`` is the public contract: it contains only a stable code, a
    user-safe message and the request id — never raw provider bodies or keys.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 502,
        request_id: str | None = None,
        provider: str | None = None,
        retryable: bool = False,
        retry_after: float | None = None,
        attempts: int = 0,
        model: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.request_id = request_id or uuid.uuid4().hex
        self.provider = provider
        self.retryable = retryable
        self.retry_after = retry_after
        self.attempts = attempts
        self.model = model

    @property
    def fallback_allowed(self) -> bool:
        return self.retryable or self.code == "llm_model_unavailable"

    def to_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "message": self.message,
            "request_id": self.request_id,
        }

    def with_request_id(self, request_id: str | None) -> LLMError:
        if not request_id or request_id == self.request_id:
            return self
        return LLMError(
            self.code,
            self.message,
            status_code=self.status_code,
            request_id=request_id,
            provider=self.provider,
            retryable=self.retryable,
            retry_after=self.retry_after,
            attempts=self.attempts,
            model=self.model,
        )


def _uid(request_id: str | None = None) -> str:
    return request_id or uuid.uuid4().hex


def _with_context(
    error: LLMError,
    *,
    attempts: int | None = None,
    request_id: str | None = None,
    provider: str | None = None,
    model: str | None = None,
) -> LLMError:
    return LLMError(
        error.code,
        error.message,
        status_code=error.status_code,
        request_id=request_id or error.request_id,
        provider=provider or error.provider,
        retryable=error.retryable,
        retry_after=error.retry_after,
        attempts=error.attempts if attempts is None else attempts,
        model=model or error.model,
    )


def _make_usage(input_tokens: Any, output_tokens: Any, total_tokens: Any = None) -> LLMUsage:
    prompt = int(input_tokens or 0)
    completion = int(output_tokens or 0)
    total = int(total_tokens) if total_tokens is not None else prompt + completion
    return LLMUsage(input_tokens=prompt, output_tokens=completion, total_tokens=total)


def _parse_tool_arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if raw is None or raw == "":
        return {}
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _header_value(exc: Exception, name: str = "retry-after") -> str | None:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None and isinstance(response, dict):
        headers = response.get("headers") or response
    if headers is None:
        return None
    try:
        items = headers.items()
    except AttributeError:
        return None
    for key, value in items:
        if str(key).lower() == name:
            return str(value)
    return None


def _parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


def _status_code_of(exc: Exception) -> int | None:
    for attr in ("status_code", "code"):
        value = getattr(exc, attr, None)
        if isinstance(value, int) and 100 <= value <= 599:
            return value
    return None


def _is_timeout(exc: Exception) -> bool:
    return isinstance(exc, (TimeoutError, httpx.TimeoutException)) or "Timeout" in type(exc).__name__


def _is_connection_error(exc: Exception) -> bool:
    if _is_timeout(exc):
        return False
    return isinstance(exc, (ConnectionError, httpx.TransportError)) or "Connection" in type(exc).__name__


def normalize_llm_error(
    exc: Exception,
    *,
    request_id: str | None = None,
    provider: str | None = None,
    model: str | None = None,
) -> LLMError:
    """Map any provider/SDK/network exception to the public LLM error contract."""
    if isinstance(exc, LLMError):
        current = exc.with_request_id(request_id)
        if provider and not current.provider:
            current.provider = provider
        if model and not current.model:
            current.model = model
        return current

    rid = _uid(request_id)
    status = _status_code_of(exc)
    retry_after = _parse_retry_after(_header_value(exc))

    if _is_timeout(exc) or status == 408:
        return LLMError(
            "llm_timeout",
            "Le fournisseur IA n'a pas répondu à temps. Réessaie dans un instant.",
            status_code=504,
            request_id=rid,
            provider=provider,
            retryable=True,
            retry_after=retry_after,
            model=model,
        )
    if _is_connection_error(exc):
        return LLMError(
            "llm_unreachable",
            "Impossible de joindre le fournisseur IA (réseau ou délai dépassé). Réessaie dans un instant.",
            status_code=504,
            request_id=rid,
            provider=provider,
            retryable=True,
            retry_after=retry_after,
            model=model,
        )
    if status == 429:
        return LLMError(
            "llm_rate_limited",
            "Le fournisseur IA a atteint son quota (limite de requêtes gratuites atteinte). "
            "Réessaie plus tard, ou renseigne une clé avec un quota plus élevé dans .env.",
            status_code=429,
            request_id=rid,
            provider=provider,
            retryable=True,
            retry_after=retry_after,
            model=model,
        )
    if status in (401, 403):
        return LLMError(
            "llm_auth_failed",
            "La clé API du fournisseur IA est invalide ou expirée. "
            "Vérifie GROQ_API_KEY / GEMINI_API_KEY dans .env.",
            status_code=401,
            request_id=rid,
            provider=provider,
            retryable=False,
            model=model,
        )
    if status == 404:
        return LLMError(
            "llm_model_unavailable",
            "Le modèle IA configuré n'est pas disponible chez le fournisseur. "
            "Vérifie le nom du modèle dans .env ou les logs de l'API.",
            status_code=502,
            request_id=rid,
            provider=provider,
            retryable=False,
            model=model,
        )
    if status is not None and status >= 500:
        return LLMError(
            "llm_provider_error",
            "Le fournisseur IA a renvoyé une erreur inattendue. "
            "Réessaie, ou vérifie les logs de l'API pour le détail technique.",
            status_code=502,
            request_id=rid,
            provider=provider,
            retryable=True,
            retry_after=retry_after,
            model=model,
        )
    if status is not None and 400 <= status < 500:
        return LLMError(
            "llm_bad_request",
            "Le fournisseur IA a refusé la requête. Réessaie ou reformule ta question.",
            status_code=502,
            request_id=rid,
            provider=provider,
            retryable=False,
            model=model,
        )
    return LLMError(
        "llm_provider_error",
        "Le fournisseur IA a renvoyé une erreur inattendue. "
        "Réessaie, ou vérifie les logs de l'API pour le détail technique.",
        status_code=502,
        request_id=rid,
        provider=provider,
        retryable=False,
        model=model,
    )


def _log_event(event: str, payload: dict[str, Any]) -> None:
    record = {"event": event, **payload}
    logger.info(json.dumps(record, ensure_ascii=False, sort_keys=True, default=str))


class LLMProvider(ABC):
    """Provider-neutral interface used by the agent routes."""

    name = "generic"

    def __init__(
        self,
        *,
        model: str,
        fallback_model: str | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        stream_timeout: float = DEFAULT_STREAM_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        max_retry_after: float = MAX_RETRY_AFTER_SECONDS,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        if not model:
            raise ValueError("model is required")
        self.model = model
        self.fallback_model = fallback_model if fallback_model and fallback_model != model else None
        self.timeout = float(timeout)
        self.stream_timeout = float(stream_timeout)
        self.max_retries = max(0, int(max_retries))
        self.max_retry_after = float(max_retry_after)
        self._sleep = sleep

    def _targets(self, model: str | None = None) -> list[tuple[str, bool]]:
        targets: list[tuple[str, bool]] = []
        primary = model or self.model
        targets.append((primary, False))
        if self.fallback_model and self.fallback_model != primary:
            targets.append((self.fallback_model, True))
        return targets

    def _sleep_for(self, seconds: float) -> None:
        if seconds <= 0:
            return
        if self._sleep is not None:
            self._sleep(seconds)
        else:
            time.sleep(seconds)

    def _backoff(self, attempt: int, retry_after: float | None) -> float | None:
        """Return the wait before the next retry, or ``None`` to skip to fallback."""
        if retry_after is not None:
            if retry_after > self.max_retry_after:
                return None
            return retry_after
        return min(DEFAULT_BACKOFF_SECONDS * (2 ** (attempt - 1)), MAX_BACKOFF_SECONDS)

    def _log_success(
        self,
        *,
        completion: LLMCompletion,
        stream: bool,
        request_id: str,
        latency_ms: float,
    ) -> None:
        _log_event(
            "llm_call",
            {
                "status": "ok",
                "provider": self.name,
                "model": completion.model,
                "latency_ms": round(latency_ms, 2),
                "stream": stream,
                "input_tokens": completion.usage.input_tokens,
                "output_tokens": completion.usage.output_tokens,
                "total_tokens": completion.usage.total_tokens,
                "attempts": completion.attempts,
                "fallback_used": completion.fallback_used,
                "finish_reason": completion.finish_reason,
                "request_id": request_id,
            },
        )
        metrics.record_llm_call(
            provider=self.name,
            model=completion.model,
            status="ok",
            duration_seconds=latency_ms / 1000.0,
            usage=completion.usage,
        )
        record_tokens(int(completion.usage.total_tokens or 0))

    def _log_failure(
        self,
        *,
        error: LLMError,
        stream: bool,
        request_id: str,
        latency_ms: float,
    ) -> None:
        _log_event(
            "llm_call",
            {
                "status": "error",
                "provider": self.name,
                "model": error.model or self.model,
                "latency_ms": round(latency_ms, 2),
                "stream": stream,
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "attempts": error.attempts,
                "fallback_used": False,
                "error_code": error.code,
                "http_status": error.status_code,
                "request_id": request_id,
            },
        )
        metrics.record_llm_call(
            provider=self.name,
            model=error.model or self.model,
            status="error",
            duration_seconds=latency_ms / 1000.0,
        )

    def _log_retry(
        self,
        *,
        model: str,
        attempt: int,
        delay: float,
        error: LLMError,
        stream: bool,
        request_id: str,
    ) -> None:
        _log_event(
            "llm_retry",
            {
                "provider": self.name,
                "model": model,
                "attempt": attempt,
                "delay_seconds": round(delay, 3),
                "error_code": error.code,
                "stream": stream,
                "request_id": request_id,
            },
        )

    def _log_fallback(self, *, from_model: str, to_model: str, request_id: str) -> None:
        _log_event(
            "llm_fallback",
            {
                "provider": self.name,
                "from_model": from_model,
                "to_model": to_model,
                "request_id": request_id,
            },
        )

    @abstractmethod
    def _complete_once(
        self,
        model: str,
        messages: list[LLMMessage],
        *,
        tools: list[dict[str, Any]] | None,
        temperature: float,
        max_tokens: int,
        response_schema: dict[str, Any] | None = None,
    ) -> LLMCompletion: ...

    @abstractmethod
    def _stream_once(
        self,
        model: str,
        messages: list[LLMMessage],
        *,
        tools: list[dict[str, Any]] | None,
        temperature: float,
        max_tokens: int,
    ) -> Iterator[LLMStreamEvent]: ...

    def complete(
        self,
        messages: list[LLMMessage],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2200,
        request_id: str | None = None,
        model: str | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> LLMCompletion:
        request_id = _uid(request_id)
        started = time.perf_counter()
        targets = self._targets(model)
        attempts_total = 0
        last_error: LLMError | None = None

        for target_index, (target_model, fallback_used) in enumerate(targets):
            if fallback_used:
                self._log_fallback(
                    from_model=targets[target_index - 1][0],
                    to_model=target_model,
                    request_id=request_id,
                )
            for attempt in range(1, self.max_retries + 2):
                attempts_total += 1
                try:
                    completion = self._complete_once(
                        target_model,
                        messages,
                        tools=tools,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        response_schema=response_schema,
                    )
                    latency_ms = (time.perf_counter() - started) * 1000.0
                    completion = replace(
                        completion,
                        provider=self.name,
                        model=target_model,
                        latency_ms=latency_ms,
                        attempts=attempts_total,
                        fallback_used=fallback_used,
                        request_id=request_id,
                    )
                    self._log_success(
                        completion=completion,
                        stream=False,
                        request_id=request_id,
                        latency_ms=latency_ms,
                    )
                    return completion
                except Exception as exc:
                    error = normalize_llm_error(
                        exc,
                        request_id=request_id,
                        provider=self.name,
                        model=target_model,
                    )
                    last_error = error
                    can_retry = error.retryable and attempt <= self.max_retries
                    if can_retry:
                        delay = self._backoff(attempt, error.retry_after)
                        if delay is not None:
                            self._log_retry(
                                model=target_model,
                                attempt=attempt,
                                delay=delay,
                                error=error,
                                stream=False,
                                request_id=request_id,
                            )
                            self._sleep_for(delay)
                            continue
                    break
            if last_error is not None and last_error.fallback_allowed and target_index + 1 < len(targets):
                continue
            break

        latency_ms = (time.perf_counter() - started) * 1000.0
        error = last_error or LLMError(
            "llm_provider_error",
            "Le fournisseur IA a renvoyé une erreur inattendue. "
            "Réessaie, ou vérifie les logs de l'API pour le détail technique.",
            request_id=request_id,
            provider=self.name,
            model=self.model,
        )
        error = _with_context(
            error,
            attempts=attempts_total,
            request_id=request_id,
            provider=self.name,
            model=error.model or targets[-1][0],
        )
        self._log_failure(error=error, stream=False, request_id=request_id, latency_ms=latency_ms)
        raise error

    def stream(
        self,
        messages: list[LLMMessage],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2200,
        request_id: str | None = None,
        model: str | None = None,
    ) -> Iterator[LLMStreamEvent]:
        request_id = _uid(request_id)
        started = time.perf_counter()
        targets = self._targets(model)
        attempts_total = 0
        last_error: LLMError | None = None

        for target_index, (target_model, fallback_used) in enumerate(targets):
            if fallback_used:
                self._log_fallback(
                    from_model=targets[target_index - 1][0],
                    to_model=target_model,
                    request_id=request_id,
                )
            for attempt in range(1, self.max_retries + 2):
                attempts_total += 1
                emitted_any = False
                try:
                    final_completion: LLMCompletion | None = None
                    for event in self._stream_once(
                        target_model,
                        messages,
                        tools=tools,
                        temperature=temperature,
                        max_tokens=max_tokens,
                    ):
                        if event.text_delta is not None:
                            emitted_any = True
                            yield event
                        if event.completion is not None:
                            final_completion = event.completion
                    if final_completion is None:
                        raise LLMError(
                            "llm_empty_stream",
                            "Le fournisseur IA n'a renvoyé aucune réponse. Réessaie dans un instant.",
                            status_code=502,
                            request_id=request_id,
                            provider=self.name,
                            retryable=True,
                            model=target_model,
                        )
                    latency_ms = (time.perf_counter() - started) * 1000.0
                    final_completion = replace(
                        final_completion,
                        provider=self.name,
                        model=target_model,
                        latency_ms=latency_ms,
                        attempts=attempts_total,
                        fallback_used=fallback_used,
                        request_id=request_id,
                    )
                    self._log_success(
                        completion=final_completion,
                        stream=True,
                        request_id=request_id,
                        latency_ms=latency_ms,
                    )
                    yield LLMStreamEvent(completion=final_completion)
                    return
                except Exception as exc:
                    error = normalize_llm_error(
                        exc,
                        request_id=request_id,
                        provider=self.name,
                        model=target_model,
                    )
                    # Once bytes have reached the client, retrying or switching
                    # models would duplicate visible text: fail cleanly instead.
                    if not emitted_any and error.retryable and attempt <= self.max_retries:
                        delay = self._backoff(attempt, error.retry_after)
                        if delay is not None:
                            last_error = error
                            self._log_retry(
                                model=target_model,
                                attempt=attempt,
                                delay=delay,
                                error=error,
                                stream=True,
                                request_id=request_id,
                            )
                            self._sleep_for(delay)
                            continue
                    if not emitted_any and error.fallback_allowed and target_index + 1 < len(targets):
                        last_error = error
                        break
                    latency_ms = (time.perf_counter() - started) * 1000.0
                    error = _with_context(
                        error,
                        attempts=attempts_total,
                        request_id=request_id,
                        provider=self.name,
                        model=target_model,
                    )
                    self._log_failure(error=error, stream=True, request_id=request_id, latency_ms=latency_ms)
                    raise error from None
            # Continue to the fallback target only when it remains and the last
            # failure was eligible; otherwise fall through to the final error.
            if last_error is not None and last_error.fallback_allowed and target_index + 1 < len(targets):
                continue
            break

        latency_ms = (time.perf_counter() - started) * 1000.0
        error = last_error or LLMError(
            "llm_provider_error",
            "Le fournisseur IA a renvoyé une erreur inattendue. "
            "Réessaie, ou vérifie les logs de l'API pour le détail technique.",
            request_id=request_id,
            provider=self.name,
            model=self.model,
        )
        error = _with_context(
            error,
            attempts=attempts_total,
            request_id=request_id,
            provider=self.name,
            model=error.model or targets[-1][0],
        )
        self._log_failure(error=error, stream=True, request_id=request_id, latency_ms=latency_ms)
        raise error


def _openai_messages(messages: list[LLMMessage]) -> list[dict[str, Any]]:
    converted: list[dict[str, Any]] = []
    for message in messages:
        if message.role == "assistant" and message.tool_calls:
            converted.append({
                "role": "assistant",
                "content": message.content or "",
                "tool_calls": [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {
                            "name": call.name,
                            "arguments": json.dumps(call.arguments, ensure_ascii=False, default=str),
                        },
                    }
                    for call in message.tool_calls
                ],
            })
        elif message.role == "tool":
            converted.append({
                "role": "tool",
                "tool_call_id": message.tool_call_id or "",
                "content": message.content,
            })
        else:
            converted.append({"role": message.role, "content": message.content})
    return converted


class GroqProvider(LLMProvider):
    """Groq through the OpenAI-compatible SDK (kept per Q4)."""

    name = "groq"

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_GROQ_MODEL,
        fallback_model: str | None = None,
        *,
        client: Any | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        stream_timeout: float = DEFAULT_STREAM_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        max_retry_after: float = MAX_RETRY_AFTER_SECONDS,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        super().__init__(
            model=model or DEFAULT_GROQ_MODEL,
            fallback_model=fallback_model,
            timeout=timeout,
            stream_timeout=stream_timeout,
            max_retries=max_retries,
            max_retry_after=max_retry_after,
            sleep=sleep,
        )
        self._client = client or OpenAI(
            api_key=api_key,
            base_url=GROQ_BASE_URL,
            timeout=self.timeout,
            max_retries=0,
        )

    def _complete_once(
        self,
        model: str,
        messages: list[LLMMessage],
        *,
        tools: list[dict[str, Any]] | None,
        temperature: float,
        max_tokens: int,
        response_schema: dict[str, Any] | None = None,
    ) -> LLMCompletion:
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": _openai_messages(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "timeout": self.timeout,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        if response_schema:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": str(response_schema.get("title") or "structured_reply"),
                    "schema": response_schema,
                },
            }
        completion = self._client.chat.completions.create(**kwargs)
        choices = getattr(completion, "choices", None) or []
        if not choices:
            return LLMCompletion(
                message=LLMMessage(role="assistant", content=""),
                provider=self.name,
                model=model,
                usage=_make_usage(0, 0),
                latency_ms=0.0,
            )
        choice = choices[0]
        message = getattr(choice, "message", None)
        tool_calls: list[LLMToolCall] = []
        for index, call in enumerate(getattr(message, "tool_calls", None) or [], start=1):
            function = getattr(call, "function", None)
            call_id = getattr(call, "id", None) or f"call_{index}"
            tool_calls.append(
                LLMToolCall(
                    id=call_id,
                    name=getattr(function, "name", "") or "",
                    arguments=_parse_tool_arguments(getattr(function, "arguments", None)),
                    provider_id=getattr(call, "id", None),
                )
            )
        usage = getattr(completion, "usage", None)
        return LLMCompletion(
            message=LLMMessage(
                role="assistant",
                content=getattr(message, "content", None) or "",
                tool_calls=tuple(tool_calls),
            ),
            provider=self.name,
            model=model,
            usage=_make_usage(
                getattr(usage, "prompt_tokens", 0) if usage else 0,
                getattr(usage, "completion_tokens", 0) if usage else 0,
                getattr(usage, "total_tokens", None) if usage else None,
            ),
            latency_ms=0.0,
            finish_reason=getattr(choice, "finish_reason", None),
        )

    def _stream_once(
        self,
        model: str,
        messages: list[LLMMessage],
        *,
        tools: list[dict[str, Any]] | None,
        temperature: float,
        max_tokens: int,
    ) -> Iterator[LLMStreamEvent]:
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": _openai_messages(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
            "timeout": self.stream_timeout,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        stream = self._client.chat.completions.create(**kwargs)
        content_parts: list[str] = []
        tool_acc: dict[int, dict[str, str]] = {}
        usage = LLMUsage()
        finish_reason: str | None = None

        for chunk in stream:
            chunk_usage = getattr(chunk, "usage", None)
            if chunk_usage is not None:
                usage = _make_usage(
                    getattr(chunk_usage, "prompt_tokens", 0),
                    getattr(chunk_usage, "completion_tokens", 0),
                    getattr(chunk_usage, "total_tokens", None),
                )
            choices = getattr(chunk, "choices", None) or []
            if not choices:
                continue
            choice = choices[0]
            if getattr(choice, "finish_reason", None):
                finish_reason = choice.finish_reason
            delta = getattr(choice, "delta", None)
            if delta is None:
                continue
            text = getattr(delta, "content", None)
            if text:
                content_parts.append(text)
                yield LLMStreamEvent(text_delta=text)
            for call in getattr(delta, "tool_calls", None) or []:
                index = getattr(call, "index", 0) or 0
                entry = tool_acc.setdefault(index, {"id": "", "name": "", "arguments": ""})
                if getattr(call, "id", None):
                    entry["id"] = call.id
                function = getattr(call, "function", None)
                if function is not None:
                    if getattr(function, "name", None):
                        entry["name"] = function.name
                    if getattr(function, "arguments", None):
                        entry["arguments"] += function.arguments

        tool_calls = []
        for index in sorted(tool_acc):
            entry = tool_acc[index]
            call_id = entry["id"] or f"call_{index + 1}"
            tool_calls.append(
                LLMToolCall(
                    id=call_id,
                    name=entry["name"],
                    arguments=_parse_tool_arguments(entry["arguments"]),
                    provider_id=entry["id"] or None,
                )
            )
        yield LLMStreamEvent(
            completion=LLMCompletion(
                message=LLMMessage(
                    role="assistant",
                    content="".join(content_parts),
                    tool_calls=tuple(tool_calls),
                ),
                provider=self.name,
                model=model,
                usage=usage,
                latency_ms=0.0,
                finish_reason=finish_reason,
            )
        )


def _role_value(value: Any) -> str | None:
    return getattr(value, "value", value)


def _gemini_parts(messages: list[LLMMessage]) -> tuple[str | None, list[Any]]:
    """Convert provider-neutral messages into Gemini contents + system text."""
    system_parts: list[str] = []
    contents: list[Any] = []
    pending_tool_parts: list[Any] = []
    calls_by_id: dict[str, LLMToolCall] = {}

    def flush_tools() -> None:
        if pending_tool_parts:
            contents.append(types.Content(role="user", parts=list(pending_tool_parts)))
            pending_tool_parts.clear()

    def response_payload(content: str) -> dict[str, Any]:
        try:
            parsed = json.loads(content)
        except (TypeError, ValueError):
            return {"result": content}
        return parsed if isinstance(parsed, dict) else {"result": parsed}

    for message in messages:
        if message.role == "system":
            system_parts.append(message.content)
        elif message.role == "user":
            flush_tools()
            contents.append(types.Content(role="user", parts=[types.Part(text=message.content)]))
        elif message.role == "assistant":
            flush_tools()
            for call in message.tool_calls:
                calls_by_id[call.id] = call
            if message.provider_parts:
                parts = list(message.provider_parts)
            else:
                parts = []
                if message.content:
                    parts.append(types.Part(text=message.content))
                for call in message.tool_calls:
                    parts.append(
                        types.Part(
                            function_call=types.FunctionCall(
                                name=call.name,
                                args=call.arguments,
                                id=call.provider_id,
                            )
                        )
                    )
            if parts:
                contents.append(types.Content(role="model", parts=parts))
        elif message.role == "tool":
            call = calls_by_id.get(message.tool_call_id or "")
            name = message.tool_name or (call.name if call else "")
            response_kwargs: dict[str, Any] = {
                "name": name,
                "response": response_payload(message.content),
            }
            provider_id = call.provider_id if call else None
            if provider_id:
                response_kwargs["id"] = provider_id
            pending_tool_parts.append(
                types.Part(function_response=types.FunctionResponse(**response_kwargs))
            )
    flush_tools()
    system_instruction = "\n\n".join(part for part in system_parts if part) or None
    return system_instruction, contents


class GeminiProvider(LLMProvider):
    """Gemini through the official ``google-genai`` SDK."""

    name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str,
        fallback_model: str | None = None,
        *,
        client: Any | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        stream_timeout: float = DEFAULT_STREAM_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        max_retry_after: float = MAX_RETRY_AFTER_SECONDS,
        sleep: Callable[[float], None] | None = None,
        thinking_level: str | None = None,
    ) -> None:
        super().__init__(
            model=model,
            fallback_model=fallback_model,
            timeout=timeout,
            stream_timeout=stream_timeout,
            max_retries=max_retries,
            max_retry_after=max_retry_after,
            sleep=sleep,
        )
        level = (thinking_level or "").strip().lower()
        self.thinking_level = level if level in GEMINI_THINKING_LEVELS else None
        self._thinking_disabled = False
        if client is not None:
            self._client = client
        else:
            self._client = genai.Client(
                api_key=api_key,
                vertexai=False,
                http_options=types.HttpOptions(
                    timeout=int(max(self.timeout, self.stream_timeout) * 1000),
                    retry_options=types.HttpRetryOptions(attempts=1),
                ),
            )

    @staticmethod
    def _tool_declarations(tools: list[dict[str, Any]] | None) -> list[Any]:
        declarations = []
        for schema in tools or []:
            function = schema.get("function", schema) if isinstance(schema, dict) else {}
            name = function.get("name")
            if not name:
                continue
            declarations.append(
                types.FunctionDeclaration(
                    name=name,
                    description=function.get("description"),
                    parameters_json_schema=function.get("parameters"),
                )
            )
        return [types.Tool(function_declarations=declarations)] if declarations else []

    def _config(
        self,
        messages: list[LLMMessage],
        *,
        tools: list[dict[str, Any]] | None,
        temperature: float,
        max_tokens: int,
        timeout: float,
        response_schema: dict[str, Any] | None = None,
    ) -> tuple[Any, list[Any]]:
        system_instruction, contents = _gemini_parts(messages)
        kwargs: dict[str, Any] = {
            "temperature": temperature,
            "max_output_tokens": max_tokens,
            "automatic_function_calling": types.AutomaticFunctionCallingConfig(disable=True),
            "http_options": types.HttpOptions(
                timeout=int(timeout * 1000),
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        }
        if response_schema:
            kwargs["response_mime_type"] = "application/json"
            kwargs["response_schema"] = response_schema
        if system_instruction:
            kwargs["system_instruction"] = system_instruction
        if self.thinking_level and not self._thinking_disabled:
            thinking_enum = getattr(
                types.ThinkingLevel, self.thinking_level.upper(), None
            )
            if thinking_enum is not None:
                kwargs["thinking_config"] = types.ThinkingConfig(
                    thinking_level=thinking_enum,
                    include_thoughts=False,
                )
        converted_tools = self._tool_declarations(tools)
        if converted_tools:
            kwargs["tools"] = converted_tools
            kwargs["tool_config"] = types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(
                    mode=types.FunctionCallingConfigMode.AUTO
                )
            )
        return types.GenerateContentConfig(**kwargs), contents

    def _thinking_rejected(self, exc: Exception) -> bool:
        """True when the model/endpoint refused the thinking configuration."""
        if not self.thinking_level or self._thinking_disabled:
            return False
        if _status_code_of(exc) != 400:
            return False
        text = str(exc).lower()
        return "thinking" in text or "thought" in text

    def _disable_thinking(self) -> None:
        self._thinking_disabled = True
        logger.info(
            json.dumps(
                {"event": "gemini_thinking_disabled", "model": self.model},
                ensure_ascii=False,
                sort_keys=True,
            )
        )



    @staticmethod
    def _usage_from(response: Any) -> LLMUsage:
        metadata = getattr(response, "usage_metadata", None)
        if metadata is None:
            return LLMUsage()
        return _make_usage(
            getattr(metadata, "prompt_token_count", 0),
            getattr(metadata, "candidates_token_count", 0),
            getattr(metadata, "total_token_count", None),
        )

    @staticmethod
    def _tool_call(function_call: Any, index: int) -> LLMToolCall:
        args = getattr(function_call, "args", None)
        if not isinstance(args, dict):
            try:
                args = dict(args) if args is not None else {}
            except (TypeError, ValueError):
                args = {}
        provider_id = getattr(function_call, "id", None) or None
        return LLMToolCall(
            id=provider_id or f"call_{index}",
            name=getattr(function_call, "name", None) or "",
            arguments=args,
            provider_id=provider_id,
        )

    @classmethod
    def _parse_parts(cls, parts: list[Any]) -> tuple[str, tuple[LLMToolCall, ...]]:
        text_parts: list[str] = []
        tool_calls: list[LLMToolCall] = []
        for part in parts or []:
            text = getattr(part, "text", None)
            if text and not getattr(part, "thought", False):
                text_parts.append(text)
            function_call = getattr(part, "function_call", None)
            if function_call is not None:
                tool_calls.append(cls._tool_call(function_call, len(tool_calls) + 1))
        return "".join(text_parts), tuple(tool_calls)

    def _complete_once(
        self,
        model: str,
        messages: list[LLMMessage],
        *,
        tools: list[dict[str, Any]] | None,
        temperature: float,
        max_tokens: int,
        response_schema: dict[str, Any] | None = None,
    ) -> LLMCompletion:
        config, contents = self._config(
            messages,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=self.timeout,
            response_schema=response_schema,
        )
        try:
            response = self._client.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )
        except Exception as exc:
            if not self._thinking_rejected(exc):
                raise
            self._disable_thinking()
            config, contents = self._config(
                messages,
                tools=tools,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=self.timeout,
                response_schema=response_schema,
            )
            response = self._client.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )
        candidates = getattr(response, "candidates", None) or []
        parts: list[Any] = []
        finish_reason: str | None = None
        if candidates:
            candidate = candidates[0]
            finish_reason = _role_value(getattr(candidate, "finish_reason", None))
            content = getattr(candidate, "content", None)
            parts = list(getattr(content, "parts", None) or [])
        text, tool_calls = self._parse_parts(parts)
        return LLMCompletion(
            message=LLMMessage(
                role="assistant",
                content=text,
                tool_calls=tool_calls,
                provider_parts=tuple(parts),
            ),
            provider=self.name,
            model=model,
            usage=self._usage_from(response),
            latency_ms=0.0,
            finish_reason=finish_reason,
        )

    def _stream_once(
        self,
        model: str,
        messages: list[LLMMessage],
        *,
        tools: list[dict[str, Any]] | None,
        temperature: float,
        max_tokens: int,
    ) -> Iterator[LLMStreamEvent]:
        config, contents = self._config(
            messages,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=self.stream_timeout,
        )
        try:
            iterator = iter(
                self._client.models.generate_content_stream(
                    model=model,
                    contents=contents,
                    config=config,
                )
            )
            first: Any = next(iterator, _STREAM_END)
        except Exception as exc:
            if not self._thinking_rejected(exc):
                raise
            self._disable_thinking()
            config, contents = self._config(
                messages,
                tools=tools,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=self.stream_timeout,
            )
            iterator = iter(
                self._client.models.generate_content_stream(
                    model=model,
                    contents=contents,
                    config=config,
                )
            )
            first = next(iterator, _STREAM_END)
        chunk_iter = (
            iterator if first is _STREAM_END else _chain_first(first, iterator)
        )
        content_parts: list[str] = []
        raw_parts: list[Any] = []
        tool_calls: list[LLMToolCall] = []
        usage = LLMUsage()
        finish_reason: str | None = None

        for chunk in chunk_iter:
            chunk_usage = getattr(chunk, "usage_metadata", None)
            if chunk_usage is not None:
                usage = self._usage_from(chunk)
            candidates = getattr(chunk, "candidates", None) or []
            if not candidates:
                continue
            candidate = candidates[0]
            if getattr(candidate, "finish_reason", None):
                finish_reason = _role_value(candidate.finish_reason)
            part_content = getattr(candidate, "content", None)
            parts = list(getattr(part_content, "parts", None) or [])
            for part in parts:
                raw_parts.append(part)
                text = getattr(part, "text", None)
                if text and not getattr(part, "thought", False):
                    content_parts.append(text)
                    yield LLMStreamEvent(text_delta=text)
                function_call = getattr(part, "function_call", None)
                if function_call is not None:
                    tool_calls.append(self._tool_call(function_call, len(tool_calls) + 1))

        yield LLMStreamEvent(
            completion=LLMCompletion(
                message=LLMMessage(
                    role="assistant",
                    content="".join(content_parts),
                    tool_calls=tuple(tool_calls),
                    provider_parts=tuple(raw_parts),
                ),
                provider=self.name,
                model=model,
                usage=usage,
                latency_ms=0.0,
                finish_reason=finish_reason,
            )
        )


@dataclass(frozen=True)
class _ProviderSettings:
    provider: str
    model: str | None
    fallback_model: str | None
    api_key: str
    configured: bool
    missing_env: tuple[str, ...] = ()
    thinking_level: str | None = None


def _env_thinking_level() -> str | None:
    """Gemini thinking level from env (default low; off/default disables it)."""
    raw = os.getenv("GEMINI_THINKING_LEVEL", "").strip().lower()
    if not raw:
        return DEFAULT_GEMINI_THINKING_LEVEL
    if raw in ("off", "none", "default", "disabled"):
        return None
    return raw if raw in GEMINI_THINKING_LEVELS else DEFAULT_GEMINI_THINKING_LEVEL


def _chain_first(first: Any, rest: Iterator[Any]) -> Iterator[Any]:
    yield first
    yield from rest


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value >= 0 else default


def _provider_settings() -> _ProviderSettings:
    requested = os.getenv("LLM_PROVIDER", "").strip().lower()
    if requested in ("groq", "gemini"):
        provider = requested
    else:
        groq_key = os.getenv("GROQ_API_KEY", "").strip()
        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        if groq_key:
            provider = "groq"
        elif gemini_key:
            provider = "gemini"
        else:
            provider = "groq"

    if provider == "gemini":
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        model = os.getenv("GEMINI_MODEL", "").strip() or None
        fallback = os.getenv("GEMINI_FALLBACK_MODEL", "").strip() or None
        if fallback and fallback == model:
            fallback = None
        missing = []
        if not api_key:
            missing.append("GEMINI_API_KEY")
        if not model:
            missing.append("GEMINI_MODEL")
        return _ProviderSettings(
            provider="gemini",
            model=model,
            fallback_model=fallback,
            api_key=api_key,
            configured=not missing,
            missing_env=tuple(missing),
            thinking_level=_env_thinking_level(),
        )

    api_key = os.getenv("GROQ_API_KEY", "").strip()
    model = os.getenv("LLM_MODEL", "").strip() or DEFAULT_GROQ_MODEL
    missing = () if api_key else ("GROQ_API_KEY",)
    return _ProviderSettings(
        provider="groq",
        model=model,
        fallback_model=None,
        api_key=api_key,
        configured=bool(api_key),
        missing_env=missing,
    )


def get_llm_config() -> tuple[str, str | None, bool]:
    """Return provider, primary model and configuration status without network."""
    settings = _provider_settings()
    return settings.provider, settings.model, settings.configured


@lru_cache(maxsize=8)
def _build_provider(
    provider: str,
    api_key: str,
    model: str | None,
    fallback_model: str | None,
    timeout: float,
    stream_timeout: float,
    max_retries: int,
    thinking_level: str | None = None,
) -> LLMProvider:
    if provider == "gemini":
        assert model is not None  # guarded by _provider_settings().configured
        return GeminiProvider(
            api_key=api_key,
            model=model,
            fallback_model=fallback_model,
            timeout=timeout,
            stream_timeout=stream_timeout,
            max_retries=max_retries,
            thinking_level=thinking_level,
        )
    return GroqProvider(
        api_key=api_key,
        model=model or DEFAULT_GROQ_MODEL,
        fallback_model=fallback_model,
        timeout=timeout,
        stream_timeout=stream_timeout,
        max_retries=max_retries,
    )


def clear_llm_cache() -> None:
    """Drop cached provider clients (configuration/tests)."""
    _build_provider.cache_clear()


def get_llm() -> tuple[LLMProvider, str]:
    """Return ``(provider, primary_model)`` for the configured provider.

    Raises :class:`LLMError` with code ``llm_not_configured`` (HTTP 503) when the
    API key or the explicit Gemini model is missing.
    """
    settings = _provider_settings()
    if not settings.configured:
        if settings.provider == "gemini":
            names = " et ".join(settings.missing_env) or "GEMINI_API_KEY/GEMINI_MODEL"
            message = (
                f"Agent IA indisponible : {names} n'est pas configurée "
                "(voir .env.example)."
            )
        else:
            message = (
                "Agent IA indisponible : GROQ_API_KEY n'est pas configurée "
                "(voir .env.example)."
            )
        raise LLMError(
            "llm_not_configured",
            message,
            status_code=503,
            provider=settings.provider,
        )
    timeout = _env_float("LLM_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)
    stream_timeout = _env_float("LLM_STREAM_TIMEOUT_SECONDS", DEFAULT_STREAM_TIMEOUT_SECONDS)
    max_retries = _env_int("LLM_MAX_RETRIES", DEFAULT_MAX_RETRIES)
    provider = _build_provider(
        settings.provider,
        settings.api_key,
        settings.model,
        settings.fallback_model,
        timeout,
        stream_timeout,
        max_retries,
        settings.thinking_level,
    )
    return provider, settings.model or getattr(provider, "model", "")
