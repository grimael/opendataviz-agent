"""Conversational agent service: orchestration, memory, tools and safeguards.

This module contains the agent loop that used to live in
``api/routes/agent.py``. It is framework-agnostic (no FastAPI import) so it can
be exercised directly in unit tests with a fake provider, a fake tool executor
and an in-memory DuckDB connection.

Public entry point: :func:`run_agent`. For streaming requests pass
``streaming=True`` and an ``emit`` callback receiving plain event dicts
(``delta``, ``tool``, ``chart``). Errors are raised as :class:`LLMError` with
the normalized public contract; the HTTP layer turns them into HTTP errors or
SSE ``error`` events.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, Literal

import duckdb
from pydantic import ValidationError

from api.agent_tools import TOOL_SCHEMAS, execute_tool
from api.llm import LLMError, LLMMessage, LLMProvider, normalize_llm_error
from api.observability import log_event

from .citations import build_citations
from .grounding import validate_reply
from .guard import DEFAULT_MAX_TOOL_OUTPUT_CHARS
from .language import DEFAULT_LANGUAGE, Language
from .memory import (
    SessionMessage,
    SessionStore,
    get_session_store,
    is_valid_session_id,
)
from .fallback import safe_fallback_reply
from .prompts import (
    correction_request,
)
from .schemas import (
    CORRECTION_SCHEMA,
    CorrectionReply,
)

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 6
MAX_TOOL_CALLS = 12
MAX_TOKENS = 2200
MAX_HISTORY_MESSAGES = 16
MAX_MESSAGE_CHARS = 2000

__all__ = [
    "AgentCancelled",
    "AgentConfig",
    "AgentMessage",
    "AgentRequest",
    "AgentResult",
    "ToolCallEntry",
    "run_agent",
]


class AgentCancelled(Exception):
    """Raised when the client disconnected or cancelled the request."""


@dataclass(frozen=True)
class AgentMessage:
    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True)
class AgentRequest:
    message: str
    history: tuple[AgentMessage, ...] = ()
    conversation_id: str | None = None
    language: str | None = None
    request_id: str | None = None
    # Opaque client session token: isolates server memory between browser
    # sessions even when a conversation id is reused or guessed.
    memory_scope: str | None = None
    # Opt-in progressive SSE: complete grounded sentences are emitted while
    # the model is still writing; ``replace`` covers corrections at the end.
    progressive: bool = False


@dataclass(frozen=True)
class ToolCallEntry:
    name: str
    args: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "args": self.args}


@dataclass
class AgentResult:
    reply: str
    tool_calls: list[ToolCallEntry] = field(default_factory=list)
    citations: list[dict[str, Any]] = field(default_factory=list)
    charts: list[dict[str, Any]] = field(default_factory=list)
    conversation_id: str | None = None
    warnings: list[str] = field(default_factory=list)
    language: Language = DEFAULT_LANGUAGE

    def done_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "type": "done",
            "reply": self.reply,
            "citations": self.citations,
            "tool_calls": [entry.as_dict() for entry in self.tool_calls],
            "charts": self.charts,
        }
        if self.warnings:
            payload["warnings"] = list(self.warnings)
        if self.conversation_id:
            payload["conversation_id"] = self.conversation_id
        return payload


def _env_positive_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


@dataclass(frozen=True)
class AgentConfig:
    max_tool_rounds: int = MAX_TOOL_ROUNDS
    max_tool_calls: int = MAX_TOOL_CALLS
    max_tokens: int = MAX_TOKENS
    max_history_messages: int = MAX_HISTORY_MESSAGES
    max_tool_output_chars: int = DEFAULT_MAX_TOOL_OUTPUT_CHARS
    temperature: float = 0.2

    @classmethod
    def from_env(cls) -> "AgentConfig":
        return cls(
            max_tool_rounds=_env_positive_int("AGENT_MAX_TOOL_ROUNDS", MAX_TOOL_ROUNDS),
            max_tool_calls=_env_positive_int("AGENT_MAX_TOOL_CALLS", MAX_TOOL_CALLS),
            max_tokens=_env_positive_int("AGENT_MAX_TOKENS", MAX_TOKENS),
            max_history_messages=_env_positive_int(
                "AGENT_MAX_HISTORY_MESSAGES", MAX_HISTORY_MESSAGES
            ),
            max_tool_output_chars=_env_positive_int(
                "AGENT_MAX_TOOL_OUTPUT_CHARS", DEFAULT_MAX_TOOL_OUTPUT_CHARS
            ),
        )


def _message_field(entry: object, name: str) -> Any:
    if isinstance(entry, dict):
        return entry.get(name)
    return getattr(entry, name, None)


def _normalise_history(
    history: Iterable[object],
    *,
    max_messages: int,
    max_content_chars: int = MAX_MESSAGE_CHARS,
) -> list[AgentMessage]:
    cleaned: list[AgentMessage] = []
    for entry in history:
        role = _message_field(entry, "role")
        content = _message_field(entry, "content")
        if role not in ("user", "assistant"):
            raise ValueError("history role must be 'user' or 'assistant'")
        if not isinstance(content, str):
            raise ValueError("history content must be a string")
        cleaned.append(
            AgentMessage(
                role=role,  # type: ignore[arg-type]
                content=content[:max_content_chars],
            )
        )
    if max_messages > 0:
        cleaned = cleaned[-max_messages:]
    return cleaned


def _check_cancel(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise AgentCancelled()


def _extract_json_object(text: str) -> dict[str, Any] | None:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    try:
        parsed = json.loads(cleaned)
    except (TypeError, ValueError):
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            parsed = json.loads(cleaned[start : end + 1])
        except (TypeError, ValueError):
            return None
    return parsed if isinstance(parsed, dict) else None


def _split_chunks(text: str, size: int = 400) -> list[str]:
    if not text:
        return []
    return [text[index : index + size] for index in range(0, len(text), size)]


_SENTENCE_BOUNDARY = re.compile(r"[.!?\u2026;](?:[\"'\u00bb)\]]*)\s+|\n+")


class _SafeStreamGate:
    """Release only complete sentences whose numbers already match references.

    This keeps the numeric-grounding guarantee while letting prose reach the
    browser before the model finishes. Once an ungrounded number is seen the
    gate closes for the rest of the round: the caller then emits a single
    ``replace`` event with the corrected/fallback reply.
    """

    def __init__(self, references: Any) -> None:
        self._references = references
        self._buffer = ""
        self.blocked = False
        self.emitted_chars = 0

    def feed(self, text: str) -> str:
        if self.blocked or not text:
            return ""
        self._buffer += text
        out: list[str] = []
        while not self.blocked:
            match = _SENTENCE_BOUNDARY.search(self._buffer)
            if match is None:
                break
            segment = self._buffer[: match.end()]
            if not validate_reply(segment, self._references).grounded:
                self.blocked = True
                break
            out.append(segment)
            self._buffer = self._buffer[match.end() :]
        released = "".join(out)
        self.emitted_chars += len(released)
        return released

    def finish(self) -> str:
        """Return the un-emitted tail of an already validated grounded reply."""
        tail = "" if self.blocked else self._buffer
        self._buffer = ""
        if tail:
            self.emitted_chars += len(tail)
        return tail


class _Runner:
    def __init__(
        self,
        provider: LLMProvider,
        conn: duckdb.DuckDBPyConnection,
        request: AgentRequest,
        *,
        config: AgentConfig,
        session_store: SessionStore,
        executor: Callable[..., Any],
        emit: Callable[[dict[str, Any]], None] | None,
        cancel_event: threading.Event | None,
        streaming: bool,
    ) -> None:
        self.provider = provider
        self.provider_name = str(getattr(provider, "name", "llm"))
        self.conn = conn
        self.request = request
        self.config = config
        self.session_store = session_store
        self.executor = executor
        self.emit = emit
        self.cancel_event = cancel_event
        self.streaming = streaming
        self.progressive = bool(request.progressive) and streaming
        self.last_stream_gate: _SafeStreamGate | None = None
        scope = (request.memory_scope or "").strip()
        if scope and not is_valid_session_id(scope):
            raise ValueError("invalid memory_scope")
        self.memory_scope = scope

    # --- events / memory -------------------------------------------------
    def _emit(self, event: dict[str, Any]) -> None:
        if self.emit is not None:
            self.emit(event)

    def _error(self, exc: Exception) -> LLMError:
        return normalize_llm_error(
            exc,
            request_id=self.request.request_id,
            provider=self.provider_name,
        )

    def _record_turn(self, reply: str, seed: list[AgentMessage]) -> None:
        cid = self.request.conversation_id
        if not cid:
            return
        seed_messages = [
            SessionMessage(role=entry.role, content=entry.content)
            for entry in seed
        ]
        self.session_store.record_turn(
            cid,
            self.request.message,
            reply,
            seed=seed_messages,
            scope=self.memory_scope,
        )

    def _resolve_history(self) -> tuple[list[AgentMessage], list[AgentMessage]]:
        """Return ``(effective_history, client_seed)``.

        When a server session exists it is authoritative; otherwise the
        client-provided bounded history seeds the new session / prompt.
        """
        client_history = _normalise_history(
            self.request.history,
            max_messages=self.config.max_history_messages,
        )
        cid = self.request.conversation_id
        if not cid:
            return client_history, []
        if not is_valid_session_id(cid):
            raise ValueError("invalid conversation_id")
        stored = self.session_store.get(cid, scope=self.memory_scope)
        if stored:
            history = _normalise_history(
                stored,
                max_messages=self.config.max_history_messages,
            )
            return history, client_history
        return client_history, client_history

    # --- LLM calls -------------------------------------------------------
    def _complete(self, messages: list[LLMMessage], **kwargs: Any) -> Any:
        _check_cancel(self.cancel_event)
        try:
            completion = self.provider.complete(messages, **kwargs)
        except LLMError as exc:
            raise self._error(exc) from None
        except Exception as exc:  # noqa: BLE001 - normalized below
            raise self._error(exc) from None
        _check_cancel(self.cancel_event)
        return completion

    def _stream_round(
        self,
        messages: list[LLMMessage],
        *,
        references: Any = None,
    ) -> tuple[Any, list[str]]:
        chunks: list[str] = []
        completion = None
        gate = (
            _SafeStreamGate(references)
            if self.progressive and references is not None
            else None
        )
        self.last_stream_gate = gate
        _check_cancel(self.cancel_event)
        try:
            for event in self.provider.stream(
                messages,
                tools=TOOL_SCHEMAS,
                temperature=self.config.temperature,
                max_tokens=self.config.max_tokens,
                request_id=self.request.request_id,
            ):
                _check_cancel(self.cancel_event)
                if event.text_delta:
                    chunks.append(event.text_delta)
                    if gate is not None:
                        safe = gate.feed(event.text_delta)
                        if safe:
                            self._emit({"type": "delta", "text": safe})
                if event.completion is not None:
                    completion = event.completion
        except AgentCancelled:
            raise
        except LLMError as exc:
            raise self._error(exc) from None
        except Exception as exc:  # noqa: BLE001 - normalized below
            raise self._error(exc) from None
        _check_cancel(self.cancel_event)
        if completion is None:
            raise LLMError(
                "llm_empty_stream",
                "Le fournisseur IA n'a renvoyé aucune réponse. Réessaie dans un instant.",
                status_code=502,
                request_id=self.request.request_id,
                provider=self.provider_name,
            )
        return completion, chunks

    # --- grounding -------------------------------------------------------
    def _attempt_correction(
        self,
        messages: list[LLMMessage],
        reply: str,
        ungrounded: tuple[str, ...],
    ) -> str | None:
        """One schema-constrained rewrite attempt; returns text or ``None``."""
        language = self.language
        correction_messages = [
            *messages,
            LLMMessage(role="assistant", content=reply),
            LLMMessage(
                role="user",
                content=correction_request(
                    language, reply=reply, ungrounded=ungrounded
                ),
            ),
        ]
        try:
            completion = self.provider.complete(
                correction_messages,
                tools=None,
                temperature=0.0,
                max_tokens=min(self.config.max_tokens, 1400),
                request_id=self.request.request_id,
                response_schema=CORRECTION_SCHEMA,
            )
        except AgentCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - correction failing falls back safely
            error = self._error(exc)
            logger.warning(
                json.dumps(
                    {
                        "event": "agent_correction_failed",
                        "code": error.code,
                        "request_id": error.request_id,
                    }
                )
            )
            return None
        _check_cancel(self.cancel_event)
        payload = _extract_json_object(getattr(completion.message, "content", "") or "")
        if payload is None:
            return None
        try:
            parsed = CorrectionReply.model_validate(payload)
        except ValidationError:
            return None
        return parsed.reply.strip() or None

    def _ground_reply(
        self,
        messages: list[LLMMessage],
        reply: str,
        references: Any,
        warnings: list[str],
        *,
        tool_results: Iterable[Any] = (),
    ) -> str:
        report = validate_reply(reply, references)
        if report.grounded:
            return reply
        corrected = self._attempt_correction(messages, reply, report.ungrounded)
        if corrected is not None:
            second = validate_reply(corrected, references)
            if second.grounded:
                warnings.append("numeric_claims_corrected")
                return corrected
        warnings.append("numeric_grounding_failed")
        candidate = corrected if corrected is not None else reply
        return safe_fallback_reply(
            candidate,
            references,
            self.language,
            tool_results=tool_results,
        )

    # --- main loop (LangGraph StateGraph) --------------------------------
    def run(self, *, on_node: Callable[[str], None] | None = None) -> AgentResult:
        from .graph import build_agent_graph

        graph = build_agent_graph(
            self,
            tool_entry_cls=ToolCallEntry,
            agent_result_cls=AgentResult,
            agent_cancelled_exc=AgentCancelled,
            check_cancel=_check_cancel,
            on_node=on_node,
        )
        recursion_limit = max(25, self.config.max_tool_rounds * 2 + 8)
        final_state = graph.invoke({}, config={"recursion_limit": recursion_limit})
        return final_state["result"]

    def _finish(
        self,
        reply: str,
        emit_chunks: list[str],
        *,
        tool_log: list[ToolCallEntry],
        citation_keys: set[str],
        charts: list[dict[str, Any]],
        warnings: list[str],
        language: Language,
        seed: list[AgentMessage],
    ) -> AgentResult:
        for chunk in emit_chunks:
            _check_cancel(self.cancel_event)
            self._emit({"type": "delta", "text": chunk})
        citations = build_citations(citation_keys)
        self._record_turn(reply, seed)
        return AgentResult(
            reply=reply,
            tool_calls=tool_log,
            citations=citations,
            charts=charts,
            conversation_id=self.request.conversation_id,
            warnings=warnings,
            language=language,
        )


def run_agent(
    provider: LLMProvider,
    conn: duckdb.DuckDBPyConnection,
    request: AgentRequest,
    *,
    config: AgentConfig | None = None,
    session_store: SessionStore | None = None,
    executor: Callable[..., Any] | None = None,
    emit: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
    streaming: bool = False,
) -> AgentResult:
    """Run one bounded conversation turn and return the final result."""
    started = time.perf_counter()
    runner = _Runner(
        provider,
        conn,
        request,
        config=config or AgentConfig.from_env(),
        session_store=(
            session_store if session_store is not None else get_session_store()
        ),
        executor=executor or execute_tool,
        emit=emit,
        cancel_event=cancel_event,
        streaming=streaming,
    )
    result = runner.run()
    log_event(
        "agent_turn",
        {
            "request_id": request.request_id,
            "provider": str(getattr(provider, "name", "llm")),
            "streaming": streaming,
            "duration_ms": round((time.perf_counter() - started) * 1000.0, 2),
            "tool_calls": len(result.tool_calls),
            "charts": len(result.charts),
            "warnings": len(result.warnings),
            "language": result.language,
            "conversation": bool(result.conversation_id),
        },
        logger_name=__name__,
    )
    return result
