"""HTTP layer for the conversational agent.

The agent loop itself lives in :mod:`agent.service`; this module only handles
HTTP concerns: request validation, rate limiting, provider resolution, SSE
framing, heartbeats and cancellation. It deliberately keeps ``get_llm`` as a
module-level name because tests and deployments monkeypatch it.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import queue
import re
import threading
import time
import uuid
from collections.abc import AsyncIterator
from typing import Literal

import duckdb
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from agent.prompts import SYSTEM_PROMPT
from agent.service import (
    MAX_HISTORY_MESSAGES,
    MAX_MESSAGE_CHARS,
    MAX_TOOL_ROUNDS,
    MAX_TOOL_CALLS,
    MAX_TOKENS,
    AgentCancelled,
    AgentMessage,
    AgentRequest,
    run_agent,
)
from ..db import get_connection
from ..limiter import limiter
from ..llm import (
    GroqProvider,
    LLMError,
    LLMProvider,
    get_llm,
    normalize_llm_error,
)
from ..security import (
    enforce_token_budget,
    rate_limit_identity,
    require_scope,
    require_site_origin,
)

router = APIRouter(prefix="/agent", tags=["agent"])
logger = logging.getLogger(__name__)

MAX_MESSAGE_LENGTH = MAX_MESSAGE_CHARS

SSE_HEARTBEAT_SECONDS = 15.0
SSE_POLL_SECONDS = 0.2

SESSION_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def _agent_rate_key(request: Request) -> str:
    """Per-session quota so concurrent users behind one IP do not starve.

    The opaque session token comes from the client's session storage. Without
    a well-formed token (or with a junk one) the caller falls back to the
    regular per-IP / per-key identity, so rotating junk headers gives no
    fresh quota. The global per-IP middleware quota still caps abuse.
    """
    raw_token = (
        request.headers.get("X-Session-Token")
        or request.query_params.get("session_token")
        or ""
    )
    token = raw_token.strip()
    if SESSION_TOKEN_RE.match(token):
        return f"session:{token}"
    return rate_limit_identity(request)


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=MAX_MESSAGE_LENGTH)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)
    history: list[ChatMessage] = Field(default_factory=list, max_length=MAX_HISTORY_MESSAGES)
    conversation_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    # Opaque per-browser-session token generated client-side (never an API key).
    # Server memory is scoped by (session_token, conversation_id) so a new
    # browser session never reads a previous user's conversation memory.
    session_token: str | None = Field(
        default=None,
        min_length=8,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    language: Literal["fr", "en"] | None = None
    # Opt-in progressive SSE (`/agent/chat/stream` only): safe grounded
    # sentences are emitted while the model is still answering. `replace`
    # events carry the authoritative final text if a correction occurs.
    progressive: bool = False


class ToolCallLog(BaseModel):
    name: str
    args: dict


class ChatResponse(BaseModel):
    reply: str
    tool_calls: list[ToolCallLog] = []
    citations: list[dict] = []
    charts: list[dict] = []
    conversation_id: str | None = None
    warnings: list[str] | None = None


def _friendly_llm_error(e: Exception, request_id: str | None = None) -> tuple[int, str]:
    """Backward-compatible helper: normalized status + user-safe message."""
    error = normalize_llm_error(e, request_id=request_id)
    return error.status_code, error.message


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", None) or uuid.uuid4().hex


def _as_provider(client: object, model: str) -> LLMProvider:
    """Real providers implement LLMProvider; wrap OpenAI-shaped test doubles."""
    if hasattr(client, "complete") and hasattr(client, "stream"):
        return client  # type: ignore[return-value]
    return GroqProvider(api_key="", model=model, client=client)


def _raise_llm_http(error: LLMError, request_id: str) -> None:
    error = normalize_llm_error(error, request_id=request_id)
    headers = {"X-Request-ID": error.request_id}
    if error.status_code == 429:
        retry_after = error.retry_after
        headers["Retry-After"] = str(max(1, int(retry_after))) if retry_after else "60"
    raise HTTPException(
        status_code=error.status_code,
        detail=error.to_dict(),
        headers=headers,
    ) from None


def _error_event(error: LLMError) -> str:
    return _sse({
        "type": "error",
        "code": error.code,
        "message": error.message,
        "request_id": error.request_id,
    })


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _agent_request(
    req: ChatRequest,
    request_id: str,
    *,
    progressive: bool = False,
) -> AgentRequest:
    return AgentRequest(
        message=req.message,
        history=tuple(
            AgentMessage(role=message.role, content=message.content)
            for message in req.history
        ),
        conversation_id=req.conversation_id,
        language=req.language,
        request_id=request_id,
        memory_scope=req.session_token,
        progressive=progressive,
    )


def _resolve_provider(request_id: str) -> LLMProvider:
    try:
        client, model = get_llm()
    except LLMError as e:
        _raise_llm_http(e, request_id)
    return _as_provider(client, model)


def _provider_for_stream(request_id: str) -> LLMProvider:
    return _resolve_provider(request_id)


def _internal_error(request_id: str) -> LLMError:
    return LLMError(
        "agent_internal_error",
        "Une erreur interne est survenue pendant la génération de la réponse. "
        "Réessaie dans un instant.",
        status_code=500,
        request_id=request_id,
    )


@router.post(
    "/chat",
    response_model=ChatResponse,
    response_model_exclude_none=True,
    dependencies=[Depends(require_site_origin), Depends(require_scope("agent"))],
)
@limiter.limit("6/minute;40/hour", key_func=_agent_rate_key)
def chat(
    request: Request,
    response: Response,
    req: ChatRequest,
    conn: duckdb.DuckDBPyConnection = Depends(get_connection),
):
    request_id = _request_id(request)
    enforce_token_budget("agent_chat")
    provider = _resolve_provider(request_id)
    try:
        result = run_agent(
            provider,
            conn,
            _agent_request(req, request_id),
            streaming=False,
        )
    except AgentCancelled:
        raise HTTPException(
            status_code=499,
            detail={
                "code": "agent_cancelled",
                "message": "La requête a été annulée par le client.",
                "request_id": request_id,
            },
        ) from None
    except LLMError as e:
        _raise_llm_http(e, request_id)
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_agent_request",
                "message": "La requête de conversation est invalide.",
                "request_id": request_id,
            },
        ) from None
    except Exception:
        logger.exception("Agent chat failed (request_id=%s)", request_id)
        error = _internal_error(request_id)
        _raise_llm_http(error, request_id)

    return ChatResponse(
        reply=result.reply,
        tool_calls=[
            ToolCallLog(name=entry.name, args=entry.args)
            for entry in result.tool_calls
        ],
        citations=result.citations,
        charts=result.charts,
        conversation_id=result.conversation_id,
        warnings=result.warnings or None,
    )


def _heartbeat_seconds() -> float:
    """Heartbeat interval in seconds, overridable via environment.

    Non-positive or invalid values disable heartbeats; the module constant
    stays monkeypatchable for tests.
    """
    raw = os.getenv("AGENT_SSE_HEARTBEAT_SECONDS", "").strip()
    if not raw:
        return SSE_HEARTBEAT_SECONDS
    try:
        value = float(raw)
    except ValueError:
        return SSE_HEARTBEAT_SECONDS
    if value == 0:
        return 0.0
    return value if value > 0 else SSE_HEARTBEAT_SECONDS


async def _stream_event_iterator(
    request: Request,
    out_queue: queue.Queue[tuple[str, object]],
    cancel_event: threading.Event,
    *,
    heartbeat: float,
) -> AsyncIterator[str]:
    """Yield SSE frames until the worker finishes or the client disconnects."""
    last_emit = time.monotonic()
    try:
        while True:
            if await request.is_disconnected():
                cancel_event.set()
                return
            try:
                kind, payload = await asyncio.to_thread(
                    out_queue.get, True, SSE_POLL_SECONDS
                )
            except queue.Empty:
                now = time.monotonic()
                if heartbeat > 0 and now - last_emit >= heartbeat:
                    last_emit = now
                    yield _sse({"type": "heartbeat"})
                continue

            if kind == "event":
                last_emit = time.monotonic()
                yield _sse(payload)  # type: ignore[arg-type]
            elif kind == "result":
                yield _sse(payload.done_payload())  # type: ignore[union-attr]
                return
            elif kind == "error":
                yield _error_event(payload)  # type: ignore[arg-type]
                return
            elif kind == "cancelled":
                return
    finally:
        cancel_event.set()


@router.post(
    "/chat/stream",
    dependencies=[Depends(require_site_origin), Depends(require_scope("agent"))],
)
@limiter.limit("6/minute;40/hour", key_func=_agent_rate_key)
async def chat_stream(
    request: Request,
    response: Response,
    req: ChatRequest,
    conn: duckdb.DuckDBPyConnection = Depends(get_connection),
):
    """Same agent loop as /chat, streamed as Server-Sent Events.

    Events: ``delta`` (progressive answer text; with ``progressive=true``
    complete grounded sentences arrive while the model is still writing),
    ``replace`` (authoritative text replacing what was streamed so far, e.g.
    numeric correction; only with ``progressive=true``), ``tool`` (a tool just
    ran), ``chart`` (validated chart spec), ``heartbeat`` (keep-alive),
    ``done`` (final reply, citations, tool log, charts) and ``error``
    (normalized code, message, request_id). ``done.reply`` is always the
    authoritative final answer. Client disconnects set a cancellation event
    checked between LLM turns and tool executions.
    """
    request_id = _request_id(request)
    enforce_token_budget("agent_chat_stream")
    provider = _provider_for_stream(request_id)
    agent_request = _agent_request(req, request_id, progressive=req.progressive)
    cancel_event = threading.Event()
    out_queue: queue.Queue[tuple[str, object]] = queue.Queue()

    def worker() -> None:
        try:
            result = run_agent(
                provider,
                conn,
                agent_request,
                streaming=True,
                emit=lambda event: out_queue.put(("event", event)),
                cancel_event=cancel_event,
            )
        except AgentCancelled:
            out_queue.put(("cancelled", None))
        except LLMError as error:
            out_queue.put(("error", error))
        except Exception:  # noqa: BLE001 - normalized, never leak details
            logger.exception("Agent stream failed (request_id=%s)", request_id)
            out_queue.put(("error", _internal_error(request_id)))
        else:
            out_queue.put(("result", result))

    thread = threading.Thread(target=worker, name="agent-sse", daemon=True)
    thread.start()
    return StreamingResponse(
        _stream_event_iterator(
            request,
            out_queue,
            cancel_event,
            heartbeat=_heartbeat_seconds(),
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "X-Request-ID": request_id,
        },
    )


__all__ = [
    "ChatMessage",
    "ChatRequest",
    "ChatResponse",
    "MAX_HISTORY_MESSAGES",
    "MAX_MESSAGE_LENGTH",
    "MAX_TOKENS",
    "MAX_TOOL_CALLS",
    "MAX_TOOL_ROUNDS",
    "SYSTEM_PROMPT",
    "ToolCallLog",
    "chat",
    "chat_stream",
    "router",
]
