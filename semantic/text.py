"""Text normalisation and whole-word phrase matching for the semantic layer.

All matching happens on a normalised form: accents stripped, case folded, and
any run of punctuation/whitespace collapsed to single spaces. This makes
"Côte d'Ivoire", "Cote d'Ivoire" and "côte-d'ivoire" equivalent, and lets
phrase lookups work the same way for French and English labels.
"""

from __future__ import annotations

import re
import unicodedata

_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def clean_input(text: str | None) -> str:
    """Trim and collapse whitespace without altering case or accents."""
    return " ".join(str(text or "").split())


def normalize(text: str | None) -> str:
    """Return the accent-free, lowercase, space-separated form of *text*."""
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", str(text))
    without_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = _NON_ALNUM.sub(" ", without_marks.casefold())
    return " ".join(cleaned.split())


def phrase_pattern(phrase: str) -> re.Pattern[str]:
    """Compile a whole-token matcher for an already-normalised phrase."""
    return re.compile(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])")


def find_spans(working_text: str, phrase: str) -> list[tuple[int, int]]:
    """Find all non-overlapping occurrences of *phrase* in a normalised text."""
    if not phrase or not working_text:
        return []
    return [(m.start(), m.end()) for m in phrase_pattern(phrase).finditer(working_text)]


def mask_spans(working_text: str, spans: list[tuple[int, int]]) -> str:
    """Blank out *spans* while preserving string length and positions."""
    if not spans:
        return working_text
    chars = list(working_text)
    for start, end in spans:
        chars[start:end] = " " * (end - start)
    return "".join(chars)
