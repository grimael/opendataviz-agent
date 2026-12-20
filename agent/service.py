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
from api.sql_guard import SQLAttemptBudget, sql_schema_context

from .citations import build_citations, citation_keys_from_result
from .clarify import find_ambiguous_mentions
from .followup import build_followup_context
from .grounding import build_references, validate_reply
from .guard import DEFAULT_MAX_TOOL_OUTPUT_CHARS, prepare_tool_payload
from .language import DEFAULT_LANGUAGE, Language, resolve_language
from .memory import (
    SessionMessage,
    SessionStore,
    get_session_store,
    is_valid_session_id,
)
from .prompts import (
    CAUTIOUS_REPLIES,
    FALLBACK_REPLIES,
    clarification_prompt,
    correction_request,
    system_prompt,
)
from .schemas import (
    CORRECTION_SCHEMA,
    CorrectionReply,
    SchemaValidationError,
    validate_chart_spec,
    validate_tool_decision,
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
        stored = self.session_store.get(cid)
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
    ) -> tuple[Any, list[str]]:
        chunks: list[str] = []
        completion = None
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
        return CAUTIOUS_REPLIES[self.language]

    # --- main loop -------------------------------------------------------
    def run(self) -> AgentResult:
        request = self.request
        effective_history, client_seed = self._resolve_history()
        language: Language = resolve_language(
            request.language,
            request.message,
            effective_history,
        )
        self.language = language

        # Deterministic clarification over the semantic layer: never let the
        # LLM guess between an ambiguous pair such as Congo/CO2.
        mentions = find_ambiguous_mentions(self.conn, request.message)
        if mentions:
            reply = clarification_prompt(
                language,
                [mention.as_prompt_item() for mention in mentions],
            )
            _check_cancel(self.cancel_event)
            self._emit({"type": "delta", "text": reply})
            self._record_turn(reply, client_seed)
            return AgentResult(
                reply=reply,
                conversation_id=request.conversation_id,
                language=language,
            )

        followup = build_followup_context(
            self.conn, request.message, effective_history
        )
        followup_note = (
            followup.as_prompt_note(language) if effective_history else None
        )
        schema_context = sql_schema_context(self.conn, request.message)
        prompt = system_prompt(
            language,
            schema_context=schema_context,
            followup_context=followup_note or "",
        )
        messages: list[LLMMessage] = [LLMMessage(role="system", content=prompt)]
        messages.extend(
            LLMMessage(role=entry.role, content=entry.content)
            for entry in effective_history
        )
        messages.append(LLMMessage(role="user", content=request.message))

        tool_log: list[ToolCallEntry] = []
        citation_keys: set[str] = set()
        charts: list[dict[str, Any]] = []
        tool_results: list[Any] = []
        tool_args: list[Any] = []
        warnings: list[str] = []
        sql_budget = SQLAttemptBudget()
        tool_calls_used = 0

        for _round in range(self.config.max_tool_rounds):
            _check_cancel(self.cancel_event)
            if self.streaming:
                completion, chunks = self._stream_round(messages)
            else:
                completion = self._complete(
                    messages,
                    tools=TOOL_SCHEMAS,
                    temperature=self.config.temperature,
                    max_tokens=self.config.max_tokens,
                    request_id=request.request_id,
                )
                chunks = []
            msg = completion.message

            if not msg.tool_calls:
                raw_reply = msg.content or ""
                if not raw_reply.strip():
                    raw_reply = FALLBACK_REPLIES[language]
                    chunks = []
                references = build_references(
                    tool_results,
                    tool_args,
                    question=request.message,
                )
                final_reply = self._ground_reply(
                    messages, raw_reply, references, warnings
                )
                if final_reply == raw_reply and chunks:
                    emit_chunks = chunks
                else:
                    emit_chunks = [final_reply] if final_reply else []
                return self._finish(
                    final_reply,
                    emit_chunks,
                    tool_log=tool_log,
                    citation_keys=citation_keys,
                    charts=charts,
                    warnings=warnings,
                    language=language,
                    seed=client_seed,
                )

            messages.append(msg)
            for call in msg.tool_calls:
                _check_cancel(self.cancel_event)
                args_for_log = call.arguments if isinstance(call.arguments, dict) else {}
                result: Any
                if tool_calls_used >= self.config.max_tool_calls:
                    result = {
                        "error": "Budget d'appels d'outils atteint pour cette question.",
                        "code": "tool_budget_exhausted",
                    }
                else:
                    tool_calls_used += 1
                    try:
                        decision = validate_tool_decision(
                            call.name,
                            call.arguments,
                            schemas=TOOL_SCHEMAS,
                        )
                    except SchemaValidationError as exc:
                        result = {"error": exc.message, "code": exc.code}
                    else:
                        args_for_log = decision.arguments
                        try:
                            result = self.executor(
                                decision.name,
                                decision.arguments,
                                self.conn,
                                sql_budget=sql_budget,
                            )
                        except AgentCancelled:
                            raise
                        except Exception:  # noqa: BLE001 - safe error to model
                            logger.exception(
                                "Tool %r failed in agent loop", decision.name
                            )
                            result = {
                                "error": "Erreur interne de l'outil.",
                                "code": "tool_internal_error",
                            }
                if not isinstance(result, dict):
                    result = {"result": result}

                citation_keys |= citation_keys_from_result(result)
                raw_chart = result.get("chart")
                valid_chart: dict[str, Any] | None = None
                if raw_chart is not None:
                    try:
                        valid_chart = validate_chart_spec(raw_chart)
                    except SchemaValidationError as exc:
                        warnings.append(exc.code)
                        logger.warning(
                            json.dumps(
                                {
                                    "event": "agent_chart_rejected",
                                    "code": exc.code,
                                    "request_id": request.request_id,
                                }
                            )
                        )
                    else:
                        charts.append(valid_chart)
                tool_log.append(
                    ToolCallEntry(name=call.name, args=args_for_log)
                )
                tool_results.append(result)
                tool_args.append(args_for_log)

                _check_cancel(self.cancel_event)
                self._emit({"type": "tool", "name": call.name})
                if valid_chart is not None:
                    self._emit({"type": "chart", "chart": valid_chart})

                messages.append(
                    LLMMessage(
                        role="tool",
                        content=prepare_tool_payload(
                            result,
                            max_chars=self.config.max_tool_output_chars,
                        ),
                        tool_call_id=call.id,
                        tool_name=call.name,
                    )
                )

        fallback = FALLBACK_REPLIES[language]
        return self._finish(
            fallback,
            [fallback],
            tool_log=tool_log,
            citation_keys=citation_keys,
            charts=charts,
            warnings=warnings,
            language=language,
            seed=client_seed,
        )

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
