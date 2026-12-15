"""Lightweight retrieval over the project's own documentation.

The corpus is small (a handful of Markdown files) and static, so a BM25-style
lexical index built once at import gives fast, explainable retrieval without an
embedding service, a vector database or a network call. This is what lets the
agent answer methodology questions ("how are projections validated?", "what
does imputed mean?") from the documentation that ships with the code instead of
improvising.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Only documentation that is safe to quote publicly and useful to an analyst.
SOURCES: tuple[tuple[str, str], ...] = (
    ("README.md", "README — vue d'ensemble"),
    ("SECURITY.md", "Sécurité"),
    ("DEPLOY.md", "Déploiement"),
    ("audit/SECURITY-AUDIT-2026-12.md", "Audit de sécurité"),
)

_STOPWORDS = {
    "les", "des", "une", "uns", "que", "qui", "quoi", "dans", "pour", "avec",
    "sans", "sur", "sous", "est", "sont", "être", "avoir", "cette", "ces",
    "son", "ses", "leur", "leurs", "aux", "the", "and", "for", "with", "from",
    "this", "that", "are", "was", "were", "you", "your", "our", "not", "can",
    "comment", "quel", "quelle", "quels", "quelles", "plus", "tout", "tous",
}

_TOKEN = re.compile(r"[a-z0-9][a-z0-9_.-]{1,}", re.IGNORECASE)


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(char for char in decomposed if unicodedata.category(char) != "Mn")


def _tokenize(text: str) -> list[str]:
    return [
        token
        for token in _TOKEN.findall(_normalize(text))
        if token not in _STOPWORDS and len(token) >= 3
    ]


@dataclass(frozen=True)
class Passage:
    source: str
    title: str
    text: str
    tokens: tuple[str, ...]


def _chunk_markdown(source: str, label: str, content: str) -> list[Passage]:
    passages: list[Passage] = []
    heading = label
    buffer: list[str] = []

    def flush() -> None:
        body = "\n".join(buffer).strip()
        if len(body) >= 120:
            passages.append(
                Passage(
                    source=source,
                    title=heading,
                    text=body,
                    tokens=tuple(_tokenize(f"{heading} {body}")),
                )
            )

    for line in content.splitlines():
        match = re.match(r"^#{1,6}\s+(.*)", line)
        if match:
            flush()
            buffer = []
            heading = match.group(1).strip() or label
            continue
        buffer.append(line)
    flush()
    return passages


def _load_corpus() -> list[Passage]:
    passages: list[Passage] = []
    for relative, label in SOURCES:
        path = ROOT / relative
        if not path.exists():
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except OSError:
            continue
        passages.extend(_chunk_markdown(relative, label, content))
    return passages


CORPUS: tuple[Passage, ...] = tuple(_load_corpus())

_DOC_FREQ: dict[str, int] = {}
for _passage in CORPUS:
    for _token in set(_passage.tokens):
        _DOC_FREQ[_token] = _DOC_FREQ.get(_token, 0) + 1

_AVG_LEN = (
    sum(len(passage.tokens) for passage in CORPUS) / len(CORPUS) if CORPUS else 1.0
)


def _score(query_tokens: list[str], passage: Passage, k1: float = 1.4, b: float = 0.75) -> float:
    if not passage.tokens:
        return 0.0
    counts: dict[str, int] = {}
    for token in passage.tokens:
        counts[token] = counts.get(token, 0) + 1
    total = 0.0
    length = len(passage.tokens)
    for token in query_tokens:
        freq = counts.get(token, 0)
        if not freq:
            continue
        df = _DOC_FREQ.get(token, 0)
        idf = math.log(1 + (len(CORPUS) - df + 0.5) / (df + 0.5))
        denom = freq + k1 * (1 - b + b * length / _AVG_LEN)
        total += idf * (freq * (k1 + 1)) / denom
    return total


def search_documentation(query: str, top_k: int = 3) -> dict:
    """Return the most relevant documentation passages for a question."""
    cleaned = (query or "").strip()
    if len(cleaned) < 3:
        return {"error": "La recherche documentaire nécessite une question d'au moins 3 caractères."}
    if not CORPUS:
        return {"error": "Aucune documentation n'est disponible."}

    tokens = _tokenize(cleaned)
    if not tokens:
        return {"error": "Aucun mot-clé exploitable dans cette question."}

    ranked = sorted(
        ((_score(tokens, passage), passage) for passage in CORPUS),
        key=lambda item: item[0],
        reverse=True,
    )
    results = []
    for score, passage in ranked[: max(1, min(top_k, 6))]:
        if score <= 0:
            continue
        excerpt = passage.text
        if len(excerpt) > 900:
            excerpt = excerpt[:900].rsplit(" ", 1)[0] + "…"
        results.append({
            "source": passage.source,
            "title": passage.title,
            "excerpt": excerpt,
            "score": round(score, 3),
        })

    if not results:
        return {
            "query": cleaned,
            "results": [],
            "note": "Aucun passage de la documentation ne correspond à cette question.",
        }
    return {"query": cleaned, "results": results}
