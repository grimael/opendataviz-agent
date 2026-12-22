"""Instant, model-free replies for greetings, thanks and capability questions.

Small talk does not need a warehouse query or an LLM call. Handling it
deterministically makes these turns instantaneous and avoids the numeric
grounding fallback when a model decorates a simple greeting with figures
("10 poles", "54 countries"...). Detection is intentionally strict: every
word must belong to the small-talk vocabulary, so a real question that starts
with "Bonjour" or "Salut" still goes through the agent.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Literal

from .language import Language

SmallTalkKind = Literal["greeting", "thanks", "farewell", "capabilities"]

_PRESENTATION_RE = re.compile(
    r"^(?:(?:bonjour|bonsoir|salut|hello|hi|hey|coucou)\s+)?"
    r"(?:(?:mon|ma|cher|chere)\s+)?"
    r"(?:(?:expert|experte|agent|assistant|copilot|equipe)\s+)?"
    r"(?:"
    r"(?:(?:dis|dites|dit)\s+(?:moi|nous)\s+"
    r"|(?:peux|pourrais)[\s-]?tu\s+me\s+dire\s+"
    r"|explique[\s-]?moi\s+|s\s+il\s+te\s+plait\s+|stp\s+|svp\s+)?"
    r"(?:"
    r"(?:ce\s+)?que\s+tu\s+(?:sais|peux|fais)(?:\s+faire)?"
    r"|que\s+(?:sais|peux)[\s-]?tu(?:\s+faire)?"
    r"|qu\s+est[\s-]?ce\s+que\s+tu\s+(?:sais|peux|fais)(?:\s+faire)?"
    r"|tu\s+(?:sais|peux)\s+faire\s+quoi"
    r"|tu\s+fais\s+quoi"
    r"|quelles?\s+sont\s+tes\s+(?:capacites|fonctions|competences)"
    r"|a\s+quoi\s+(?:sers|sert)[\s-]?tu"
    r"|a\s+quoi\s+tu\s+sers"
    r"|qui\s+(?:es|etes)[\s-]?(?:tu|vous)"
    r"|presente[\s-]?toi|presentez[\s-]?vous"
    r"|what\s+can\s+you\s+do"
    r"|what\s+do\s+you\s+do"
    r"|what\s+are\s+you\s+able\s+to\s+do"
    r"|what\s+are\s+your\s+(?:capabilities|skills)"
    r"|what\s+are\s+you\s+capable\s+of"
    r"|who\s+are\s+you"
    r"|introduce\s+yourself"
    r"|tell\s+me\s+what\s+you\s+(?:can\s+do|do)"
    r")"
    r")(?:\s+(?:s\s+il\s+te\s+plait|stp|svp|exactement|au\s+juste|pour\s+moi))?$"
)

_GREETINGS = frozenset(
    {
        "bonjour", "bonsoir", "salut", "coucou", "hello", "hi", "hey", "yo", "hola",
        "slt", "salu", "saluer", "bjr", "bsr", "cc", "plop", "yop", "wesh", "howdy",
        "greetings", "bonjours", "bonsoirs", "saluts", "coucous",
    }
)
_THANKS = frozenset({"merci", "thanks", "thank", "thx"})
_FAREWELLS = frozenset({"bye", "goodbye", "revoir", "bientot"})
_ADDRESS_AND_POLITE = frozenset(
    {
        "expert", "experte", "assistant", "assistante", "agent", "copilot",
        "copilote", "monsieur", "madame", "mademoiselle", "mon", "ma", "cher",
        "chere", "le", "la", "team", "equipe", "tous", "toutes", "tout",
        "monde", "there", "everyone", "friend", "ami", "amie", "opendataviz",
        "open", "dataviz", "comment", "ca", "va", "vas", "tu", "vous", "allez",
        "bien", "tres", "super", "j", "espere", "que", "aujourd", "hui", "how",
        "are", "you", "doing", "is", "it", "going", "hope", "all", "good",
        "much", "very", "nice", "day", "evening", "morning", "afternoon",
        "see", "soon", "take", "care", "a", "plus", "bonne", "journee",
        "soiree", "au", "beaucoup", "s", "il", "te", "plait", "stp", "svp",
        "et", "toi", "aussi", "egalement", "non", "oui", "ok", "okay",
        "quoi", "de", "neuf", "nouveau", "nouvelle", "news", "up", "whats",
        "bonne", "bon", "jour", "soir", "matin", "soiree",
        "matinee", "journee", "welcome", "bienvenue",
    }
)
_ALLOWED = _GREETINGS | _THANKS | _FAREWELLS | _ADDRESS_AND_POLITE
_PHRASES = (
    "good morning",
    "good afternoon",
    "good evening",
    "comment ca va",
    "comment vas tu",
    "comment allez vous",
    "ca va",
    "how are you",
    "how is it going",
    "merci beaucoup",
    "thank you",
    "thank you very much",
    "bonne journee",
    "bonne soiree",
    "au revoir",
    "a plus",
    "a bientot",
    "see you",
    "take care",
    "quoi de neuf",
    "what s up",
    "whats up",
    "good day",
    "bonjour a tous",
    "salut a tous",
    "bonjour tout le monde",
    "salut tout le monde",
)

_REPLIES: dict[Language, dict[SmallTalkKind, str]] = {
    "fr": {
        "greeting": (
            "Bonjour ! Je suis l'assistant OpenDataViz. Pose-moi une question "
            "sur un pays, un indicateur ou une période : je peux analyser les "
            "données vérifiées, générer des graphiques et chercher des "
            "références externes."
        ),
        "thanks": (
            "Avec plaisir ! Je reste disponible si tu veux explorer une autre "
            "donnée."
        ),
        "farewell": (
            "À bientôt ! Reviens quand tu veux pour explorer les données."
        ),
        "capabilities": (
            "Je suis l'assistant IA d'OpenDataViz. J'analyse les indicateurs "
            "du catalogue pour les pays africains : séries et tendances, "
            "classements, comparaisons entre pays, croissance, projections, "
            "agrégats régionaux, corrélations et couverture des données. Je "
            "peux aussi générer des graphiques, chercher dans la documentation "
            "du projet ou dans des références externes. Indique-moi un pays, "
            "un indicateur ou une période pour commencer."
        ),
    },
    "en": {
        "greeting": (
            "Hello! I'm the OpenDataViz assistant. Ask me about a country, an "
            "indicator or a period: I can analyse verified data, generate "
            "charts and look up external references."
        ),
        "thanks": (
            "You're welcome! I'm here if you want to explore another data point."
        ),
        "farewell": (
            "Goodbye! Come back anytime to explore the data."
        ),
        "capabilities": (
            "I'm the OpenDataViz AI assistant. I analyse the catalogue "
            "indicators for African countries: time series and trends, "
            "rankings, country comparisons, growth, projections, regional "
            "aggregates, correlations and data coverage. I can also generate "
            "charts, search the project documentation or look up external "
            "references. Name a country, an indicator or a period to get "
            "started."
        ),
    },
}


def _normalise(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    ascii_text = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    lowered = ascii_text.lower().replace("\u2019", " ").replace("'", " ")
    # Collapse exaggerated repetitions ("saluuut", "bonjouuur") while keeping
    # legitimate double letters ("hello", "coucou").
    lowered = re.sub(r"([a-z])\1{2,}", r"\1", lowered)
    return re.sub(r"[^a-z0-9]+", " ", lowered).strip()


def _within_one_edit(left: str, right: str) -> bool:
    """True when *left* and *right* differ by at most one edit."""
    if left == right:
        return True
    if abs(len(left) - len(right)) > 1:
        return False
    if len(left) == len(right):
        return sum(a != b for a, b in zip(left, right)) <= 1
    shorter, longer = (left, right) if len(left) < len(right) else (right, left)
    index = 0
    skipped = False
    for char in longer:
        if index < len(shorter) and char == shorter[index]:
            index += 1
        elif skipped:
            return False
        else:
            skipped = True
    return True


def _fuzzy_greeting(word: str) -> str | None:
    """Map a likely greeting typo ("salu", "bonjor", "helo") to a greeting."""
    if word in _GREETINGS:
        return word
    if len(word) < 4:
        return None
    for greeting in _GREETINGS:
        if abs(len(greeting) - len(word)) <= 1 and _within_one_edit(word, greeting):
            return greeting
    return None


def classify_small_talk(message: str) -> SmallTalkKind | None:
    """Return the small-talk intent of *message*, or ``None`` for real work."""
    norm = _normalise(message)
    if not norm:
        return None
    if _PRESENTATION_RE.match(norm):
        return "capabilities"
    words = norm.split()
    # Fold single-word greeting typos into the canonical greeting before the
    # strict vocabulary check (never for a sentence with real content).
    canonical: list[str] = []
    for word in words:
        if word in _ALLOWED:
            canonical.append(word)
            continue
        greeting = _fuzzy_greeting(word)
        if greeting is None:
            return None
        canonical.append(greeting)
    words = canonical
    norm = " ".join(words)
    if not all(word in _ALLOWED for word in words):
        return None
    padded = f" {norm} "
    has_phrase = any(phrase in padded for phrase in _PHRASES)
    word_set = set(words)
    if not (word_set & (_GREETINGS | _THANKS | _FAREWELLS)) and not has_phrase:
        return None
    if word_set & _GREETINGS:
        return "greeting"
    if word_set & _THANKS:
        return "thanks"
    if word_set & _FAREWELLS:
        return "farewell"
    if any(
        phrase in padded
        for phrase in ("bonne journee", "bonne soiree", "au revoir", "a plus", "a bientot", "see you", "take care")
    ):
        return "farewell"
    return "greeting"


def smalltalk_reply(message: str, language: Language) -> str | None:
    """Instant reply for small talk, in the resolved language, else ``None``."""
    kind = classify_small_talk(message)
    if kind is None:
        return None
    return _REPLIES.get(language, _REPLIES["fr"])[kind]


__all__ = ["SmallTalkKind", "classify_small_talk", "smalltalk_reply"]
