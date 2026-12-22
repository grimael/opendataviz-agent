"""Intelligent, number-safe fallbacks when a draft reply cannot be grounded.

The numeric guarantee is never relaxed: an unverified number is never shown as
a final answer. Instead of a generic refusal, the fallback:

1. drops only the sentences that cite ungrounded numbers and keeps the rest
   of the grounded explanation (with a short, digit-free retraction note);
2. otherwise summarises the values actually returned by the tools this turn;
3. only as a last resort, asks the user for a country / indicator / period.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from .grounding import GroundingReferences, validate_reply
from .language import Language
from .prompts import CAUTIOUS_REPLIES

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?\u2026])\s+|\n+")

_NOTES: dict[Language, dict[str, str]] = {
    "fr": {
        "retracted": "J'ai retiré un passage que je ne pouvais pas vérifier dans les données.",
        "intro": "Voici les valeurs vérifiées issues des outils :",
    },
    "en": {
        "retracted": "I removed a passage I could not verify against the data.",
        "intro": "Here are the verified values from the tools:",
    },
}


def split_sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE_SPLIT.split((text or "").strip()) if part.strip()]


def strip_ungrounded_sentences(
    reply: str,
    references: GroundingReferences,
) -> tuple[str, bool]:
    """Keep only sentences whose numbers are all grounded.

    Returns ``(kept_text, dropped_any)``.
    """
    kept: list[str] = []
    dropped = False
    for sentence in split_sentences(reply):
        if validate_reply(sentence, references).grounded:
            kept.append(sentence)
        else:
            dropped = True
    return " ".join(kept).strip(), dropped


def summarize_tool_results(
    tool_results: Iterable[Any],
    references: GroundingReferences,
    language: Language,
) -> str | None:
    """Deterministic bullet summary of verified values, or ``None``."""
    bullets: list[str] = []
    for result in tool_results:
        if not isinstance(result, dict) or result.get("error"):
            continue
        indicator = result.get("indicator")
        name = indicator.get("name") if isinstance(indicator, dict) else None
        prefix = f"{name} — " if name else ""
        ranking = result.get("ranking")
        if isinstance(ranking, list):
            for row in ranking[:3]:
                if (
                    isinstance(row, dict)
                    and row.get("country") is not None
                    and row.get("value") is not None
                ):
                    year = row.get("year")
                    suffix = f" ({year})" if year is not None else ""
                    bullets.append(f"- {prefix}{row['country']} : {row['value']}{suffix}")
        series = result.get("series")
        if isinstance(series, dict):
            for label, points in list(series.items())[:3]:
                if isinstance(points, list) and points:
                    last = points[-1]
                    if isinstance(last, dict) and last.get("value") is not None:
                        year = last.get("year")
                        suffix = f" ({year})" if year is not None else ""
                        bullets.append(f"- {prefix}{label} : {last['value']}{suffix}")
        if len(bullets) >= 5:
            break
    if not bullets:
        return None
    intro = _NOTES.get(language, _NOTES["fr"])["intro"]
    candidate = intro + "\n" + "\n".join(bullets[:5])
    if not validate_reply(candidate, references).grounded:
        return None
    return candidate


def safe_fallback_reply(
    reply: str,
    references: GroundingReferences,
    language: Language,
    *,
    tool_results: Iterable[Any] = (),
) -> str:
    """Return a helpful reply that never exposes an unverified number."""
    notes = _NOTES.get(language, _NOTES["fr"])
    kept, dropped = strip_ungrounded_sentences(reply, references)
    if kept:
        candidate = f"{kept} {notes['retracted']}" if dropped else kept
        if validate_reply(candidate, references).grounded:
            return candidate
    summary = summarize_tool_results(tool_results, references, language)
    if summary:
        return summary
    return CAUTIOUS_REPLIES[language]


__all__ = [
    "safe_fallback_reply",
    "split_sentences",
    "strip_ungrounded_sentences",
    "summarize_tool_results",
]
