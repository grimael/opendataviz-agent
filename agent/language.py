"""Small deterministic French/English detector for the conversational agent.

It is intentionally lexical and cheap: the agent only supports French and
English, so a handful of high-signal stopwords, domain words and diacritics is
enough. When a message carries no signal (for example "PIB Nigeria 2022"), the
previous conversation language, then the configured default is used.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Literal

Language = Literal["fr", "en"]

DEFAULT_LANGUAGE: Language = "fr"

_TOKEN_RE = re.compile(r"[a-zà-öø-ÿ]+")
_ACCENT_RE = re.compile(r"[àâäçéèêëîïôöùûüÿœæ]")

_FR_WORDS = frozenset(
    """
    le la les un une des du de au aux et ou mais donc alors si comme
    ce cet cette ces son sa ses leur leurs nous vous je tu il elle on se ne pas
    est sont etait ete etre avoir ai as a avons avez ont
    quel quelle quels quelles que qui quoi dont combien comment pourquoi quand
    pour sur dans avec sans entre depuis jusqu vers chez par plus moins tres
    aussi encore deja tout tous toutes autre autres meme
    pays region afrique africain africaine classement evolution comparaison
    croissance chomage depenses sante esperance vie alphabetisation dette
    electricite acces eau donnees donne indicateur indicateurs serie series
    prevision previsions hausse baisse
    """.split()
)

_EN_WORDS = frozenset(
    """
    the a an of in on at to from by with without for and or but so if as
    this that these those its their they them we you i he she it
    is are was were be been being am do does did done can could should would
    has have had not no yes
    what which who whom whose how many much when where why
    between since until over under above below about more less most least
    please show give list tell compare comparison growth unemployment
    health education spending expenditure life expectancy literacy debt
    electricity access water country countries region regions africa african
    ranking trend add also too same
    """.split()
)


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall((text or "").lower())


def detect_language(
    text: str | None,
    *,
    fallback: Language | None = None,
    prior_languages: Iterable[Language] = (),
) -> Language:
    """Detect ``fr``/``en`` from *text*, falling back to prior/default language."""
    raw = (text or "").strip()
    tokens = _tokens(raw)
    fr_score = sum(1 for token in tokens if token in _FR_WORDS)
    en_score = sum(1 for token in tokens if token in _EN_WORDS)
    if _ACCENT_RE.search(raw.lower()):
        fr_score += 2

    if fr_score > en_score:
        return "fr"
    if en_score > fr_score:
        return "en"
    prior = list(prior_languages)
    for candidate in reversed(prior):
        if candidate in ("fr", "en"):
            return candidate
    return fallback or DEFAULT_LANGUAGE


def resolve_language(
    explicit: str | None,
    message: str,
    history: Iterable[object] = (),
) -> Language:
    """Honour an explicit language, else detect from message then history."""
    if explicit in ("fr", "en"):
        return explicit
    prior: list[Language] = []
    for entry in history:
        content = getattr(entry, "content", None)
        if content is None and isinstance(entry, dict):
            content = entry.get("content")
        if content:
            prior.append(detect_language(str(content), fallback="fr"))
    return detect_language(message, prior_languages=prior)


__all__ = ["DEFAULT_LANGUAGE", "Language", "detect_language", "resolve_language"]
