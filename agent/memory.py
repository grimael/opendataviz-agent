"""Bounded in-process conversation memory for the agent.

Default deployment is a single API instance, so sessions live in RAM. Bounds
are strict: TTL, maximum number of sessions (LRU eviction) and maximum number
of messages per session (oldest turns dropped). Conversations are never
persisted to disk. For multi-instance deployments a shared store (e.g. Redis)
will be needed; until then, a client that wants stateless behaviour simply
omits ``conversation_id`` and sends its own bounded ``history``.

Each session can additionally be scoped by an opaque client session token
(``scope``): a conversation id reused from another browser session or tab
never reads the previous session's memory. A new browser session starts from
an empty store and cannot see earlier work.
"""

from __future__ import annotations

import os
import re
import threading
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

DEFAULT_SESSION_TTL_SECONDS = 1800.0
DEFAULT_MAX_SESSIONS = 500
DEFAULT_SESSION_MAX_MESSAGES = 16
DEFAULT_SESSION_MAX_CONTENT_CHARS = 4000


@dataclass(frozen=True)
class SessionMessage:
    role: Literal["user", "assistant"]
    content: str


@dataclass
class ConversationSession:
    id: str
    created_at: float
    updated_at: float
    messages: list[SessionMessage] = field(default_factory=list)


def is_valid_session_id(value: str | None) -> bool:
    return bool(value) and SESSION_ID_RE.match(str(value)) is not None


def new_session_id() -> str:
    return uuid.uuid4().hex


class SessionStore:
    """Thread-safe, bounded, LRU conversation store (RAM only)."""

    def __init__(
        self,
        *,
        ttl_seconds: float = DEFAULT_SESSION_TTL_SECONDS,
        max_sessions: int = DEFAULT_MAX_SESSIONS,
        max_messages: int = DEFAULT_SESSION_MAX_MESSAGES,
        max_content_chars: int = DEFAULT_SESSION_MAX_CONTENT_CHARS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.ttl_seconds = max(1.0, float(ttl_seconds))
        self.max_sessions = max(1, int(max_sessions))
        self.max_messages = max(2, int(max_messages))
        self.max_content_chars = max(200, int(max_content_chars))
        self._clock = clock
        self._lock = threading.Lock()
        # Keyed by (scope, session_id) so the same conversation id cannot read
        # another browser session's memory.
        self._sessions: OrderedDict[tuple[str, str], ConversationSession] = OrderedDict()

    def _prune_locked(self, now: float) -> None:
        expired = [
            key
            for key, session in self._sessions.items()
            if now - session.updated_at > self.ttl_seconds
        ]
        for key in expired:
            self._sessions.pop(key, None)

    def _trim_locked(self, messages: list[SessionMessage]) -> None:
        excess = len(messages) - self.max_messages
        if excess <= 0:
            return
        # Drop complete old turns (two messages at a time) so the remaining
        # window still starts with a user message whenever possible.
        if excess % 2:
            excess += 1
        del messages[: min(excess, len(messages))]

    def get(self, session_id: str, *, scope: str = "") -> list[SessionMessage] | None:
        now = self._clock()
        key = (scope or "", session_id)
        with self._lock:
            self._prune_locked(now)
            session = self._sessions.get(key)
            if session is None:
                return None
            session.updated_at = now
            self._sessions.move_to_end(key)
            return list(session.messages)

    def record_turn(
        self,
        session_id: str,
        user_content: str,
        assistant_content: str,
        *,
        seed: list[SessionMessage] | None = None,
        scope: str = "",
    ) -> None:
        """Append user + assistant messages, seeding a new session if needed."""
        now = self._clock()
        key = (scope or "", session_id)
        with self._lock:
            self._prune_locked(now)
            session = self._sessions.get(key)
            if session is None:
                messages = list(seed or [])
                session = ConversationSession(
                    id=session_id,
                    created_at=now,
                    updated_at=now,
                    messages=messages,
                )
                self._sessions[key] = session
                while len(self._sessions) > self.max_sessions:
                    self._sessions.popitem(last=False)
            elif seed:
                # Session already existed: server memory is authoritative.
                pass
            session.messages.append(
                SessionMessage("user", user_content[: self.max_content_chars])
            )
            session.messages.append(
                SessionMessage("assistant", assistant_content[: self.max_content_chars])
            )
            self._trim_locked(session.messages)
            session.updated_at = now
            self._sessions.move_to_end(key)

    def clear(self) -> None:
        with self._lock:
            self._sessions.clear()

    def __len__(self) -> int:
        now = self._clock()
        with self._lock:
            self._prune_locked(now)
            return len(self._sessions)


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
    return value if value > 0 else default


_DEFAULT_STORE: SessionStore | None = None


def get_session_store() -> SessionStore:
    """Return the process-wide store configured from environment variables."""
    global _DEFAULT_STORE
    if _DEFAULT_STORE is None:
        _DEFAULT_STORE = SessionStore(
            ttl_seconds=_env_float(
                "AGENT_SESSION_TTL_SECONDS", DEFAULT_SESSION_TTL_SECONDS
            ),
            max_sessions=_env_int("AGENT_MAX_SESSIONS", DEFAULT_MAX_SESSIONS),
            max_messages=_env_int(
                "AGENT_SESSION_MAX_MESSAGES", DEFAULT_SESSION_MAX_MESSAGES
            ),
        )
    return _DEFAULT_STORE


def reset_session_store() -> None:
    """Drop the process-wide store (tests / configuration reload)."""
    global _DEFAULT_STORE
    _DEFAULT_STORE = None


__all__ = [
    "ConversationSession",
    "SessionMessage",
    "SessionStore",
    "get_session_store",
    "is_valid_session_id",
    "new_session_id",
    "reset_session_store",
]
