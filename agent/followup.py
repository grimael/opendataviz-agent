"""Follow-up context derived deterministically from the previous turns.

When the user writes "et pour le Ghana ?", "ce pays" or "ajoute le Ghana",
the current message omits the indicator or the country carried over from the
previous turn. The service resolves the active entities from the bounded
conversation history with the semantic layer and appends a short, explicit
context note to the system prompt. The note never contains values: the model
still has to verify every figure with a tool.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Literal

import duckdb

from semantic import find_countries, find_indicators

from .language import Language


def _message_field(entry: object, name: str) -> Any:
    if isinstance(entry, dict):
        return entry.get(name)
    return getattr(entry, name, None)


@dataclass(frozen=True)
class ActiveEntity:
    kind: Literal["country", "indicator"]
    code: str
    label: str

    def display(self) -> str:
        return f"{self.label} ({self.code})"


@dataclass(frozen=True)
class FollowupContext:
    active_indicator: ActiveEntity | None
    active_countries: tuple[ActiveEntity, ...]
    previous_question: str | None
    previous_reply: str | None

    @property
    def has_context(self) -> bool:
        return bool(
            self.active_indicator
            or self.active_countries
            or self.previous_question
            or self.previous_reply
        )

    def as_prompt_note(self, language: Language) -> str | None:
        if not self.has_context:
            return None
        lines: list[str] = []
        if language == "en":
            if self.active_indicator:
                lines.append(
                    f"Active indicator carried over: {self.active_indicator.display()}."
                )
            if self.active_countries:
                labels = ", ".join(item.display() for item in self.active_countries)
                lines.append(f"Active country/countries: {labels}.")
            if self.previous_question:
                lines.append(f"Previous question: {self.previous_question}")
            if self.previous_reply:
                lines.append(f"Previous answer (for reference only, re-verify figures): {self.previous_reply}")
            lines.append(
                "Use this context only to resolve references (it, that country, "
                "add ...); call tools to verify any new figures."
            )
        else:
            if self.active_indicator:
                lines.append(
                    f"Indicateur actif repris du tour précédent : {self.active_indicator.display()}."
                )
            if self.active_countries:
                labels = ", ".join(item.display() for item in self.active_countries)
                lines.append(f"Pays actif(s) : {labels}.")
            if self.previous_question:
                lines.append(f"Question précédente : {self.previous_question}")
            if self.previous_reply:
                lines.append(
                    "Réponse précédente (pour référence seulement, revérifier les chiffres) : "
                    f"{self.previous_reply}"
                )
            lines.append(
                "Utilise ce contexte uniquement pour résoudre les références (« le », "
                "« ce pays », « ajoute ... ») ; appelle les outils pour vérifier "
                "chaque nouveau chiffre."
            )
        return "\n".join(lines)


def _entities(
    conn: duckdb.DuckDBPyConnection,
    text: str | None,
) -> tuple[list[ActiveEntity], list[ActiveEntity]]:
    if not text:
        return [], []
    countries = [
        ActiveEntity(kind="country", code=item.iso3, label=item.name)
        for item in find_countries(conn, text)
    ]
    indicators = [
        ActiveEntity(
            kind="indicator",
            code=item.code,
            label=item.name or item.short_name,
        )
        for item in find_indicators(conn, text)
    ]
    return countries, indicators


def build_followup_context(
    conn: duckdb.DuckDBPyConnection,
    message: str,
    history: Iterable[object] = (),
    *,
    max_reply_chars: int = 280,
) -> FollowupContext:
    """Resolve active entities for *message* from the bounded *history*."""
    entries = list(history)
    current_countries, current_indicators = _entities(conn, message)

    previous_countries: list[ActiveEntity] = []
    previous_indicators: list[ActiveEntity] = []
    for entry in reversed(entries):
        role = _message_field(entry, "role")
        if role not in ("user", "assistant"):
            continue
        content = _message_field(entry, "content")
        if not content:
            continue
        countries, indicators = _entities(conn, str(content))
        if not previous_countries and countries:
            previous_countries = countries
        if not previous_indicators and indicators:
            previous_indicators = indicators
        if previous_countries and previous_indicators:
            break

    active_countries = tuple(current_countries or previous_countries)
    active_indicators = current_indicators or previous_indicators
    active_indicator = active_indicators[0] if active_indicators else None

    previous_question: str | None = None
    previous_reply: str | None = None
    for entry in reversed(entries):
        role = _message_field(entry, "role")
        content = _message_field(entry, "content")
        if not content:
            continue
        text = " ".join(str(content).split())
        if role == "user" and previous_question is None:
            previous_question = text[:240]
        elif role == "assistant" and previous_reply is None:
            previous_reply = text[:max_reply_chars]

    return FollowupContext(
        active_indicator=active_indicator,
        active_countries=active_countries,
        previous_question=previous_question,
        previous_reply=previous_reply,
    )


__all__ = ["ActiveEntity", "FollowupContext", "build_followup_context"]
