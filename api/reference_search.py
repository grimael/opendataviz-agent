"""Free, key-less external reference lookup for general-knowledge questions.

The warehouse covers 124 indicators for 54 African countries. Users also ask
about concepts, institutions, history or geography that are not in the data;
the conversational agent answers those with :func:`search_reference`, which
queries the public MediaWiki API (French or English Wikipedia) and returns
short, attributed passages with their canonical URLs.

Design constraints:

* no API key, no new dependency (stdlib ``urllib`` only);
* short timeout, bounded result count and bounded extract length;
* a small in-process TTL/LRU cache so repeated or concurrent questions do not
  hammer Wikimedia;
* failures degrade to an explicit ``reference_unavailable`` error the model
  can report honestly, never to fabricated content;
* the payload is still wrapped as ``__untrusted_data__`` by the agent before
  reaching the LLM, exactly like documentation passages.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.parse
import urllib.request
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

WIKIPEDIA_API_URL = "https://{language}.wikipedia.org/w/api.php"
DEFAULT_TIMEOUT_SECONDS = 6.0
DEFAULT_TOP_K = 3
MAX_TOP_K = 5
MAX_QUERY_CHARS = 300
MAX_EXTRACT_CHARS = 1400
CACHE_TTL_SECONDS = 3600.0
CACHE_MAX_ENTRIES = 128
USER_AGENT = "OpenDataVizAgent/1.0 (+https://github.com/grimael/opendataviz-agent)"

_SOURCE_LABELS = {"fr": "Wikipédia (fr)", "en": "Wikipedia (en)"}


def _default_http_get_json(url: str, timeout: float) -> Any:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        method="GET",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
        status = getattr(response, "status", 200)
        if status != 200:
            raise OSError(f"unexpected HTTP status {status}")
        payload = response.read(2_000_000)
    return json.loads(payload.decode("utf-8"))


# Indirection kept as a module attribute so tests can inject a fake transport.
_http_get_json: Callable[[str, float], Any] = _default_http_get_json


class _SearchCache:
    def __init__(self, max_entries: int = CACHE_MAX_ENTRIES, ttl: float = CACHE_TTL_SECONDS):
        self.max_entries = max_entries
        self.ttl = ttl
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple[str, str, int], tuple[float, dict[str, Any]]] = (
            OrderedDict()
        )

    def get(self, key: tuple[str, str, int]) -> dict[str, Any] | None:
        now = time.monotonic()
        with self._lock:
            item = self._entries.get(key)
            if item is None:
                return None
            stored_at, value = item
            if now - stored_at > self.ttl:
                self._entries.pop(key, None)
                return None
            self._entries.move_to_end(key)
            return value

    def set(self, key: tuple[str, str, int], value: dict[str, Any]) -> None:
        with self._lock:
            self._entries[key] = (time.monotonic(), value)
            self._entries.move_to_end(key)
            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


_cache = _SearchCache()


def clear_reference_cache() -> None:
    _cache.clear()


def _normalise_language(language: str | None, query: str) -> str:
    raw = (language or "").strip().lower()
    if raw.startswith("en"):
        return "en"
    if raw.startswith("fr"):
        return "fr"
    # Prefer English for ASCII queries with common English interrogatives.
    lowered = f" {query.lower()} "
    if any(token in lowered for token in (" what ", " who ", " when ", " where ", " why ", " how ")):
        return "en"
    return "fr"


def _build_url(language: str, query: str, top_k: int) -> str:
    params = {
        "action": "query",
        "format": "json",
        "utf8": "1",
        "generator": "search",
        "gsrsearch": query,
        "gsrlimit": str(top_k),
        "prop": "extracts|info",
        "inprop": "url",
        "exintro": "1",
        "explaintext": "1",
        "exsentences": "4",
        "redirects": "1",
    }
    return WIKIPEDIA_API_URL.format(language=language) + "?" + urllib.parse.urlencode(params)


def _parse_payload(
    payload: Any,
    *,
    query: str,
    language: str,
) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    pages = (payload.get("query") or {}).get("pages")
    if not isinstance(pages, dict):
        return []
    ordered = sorted(
        (page for page in pages.values() if isinstance(page, dict)),
        key=lambda page: int(page.get("index") or 0),
    )
    source_label = _SOURCE_LABELS[language]
    results: list[dict[str, Any]] = []
    for page in ordered:
        title = str(page.get("title") or "").strip()
        extract = " ".join(str(page.get("extract") or "").split())
        url = str(page.get("fullurl") or "").strip()
        if not title or not extract:
            continue
        if len(extract) > MAX_EXTRACT_CHARS:
            extract = extract[: MAX_EXTRACT_CHARS - 1].rstrip() + "…"
        if not url:
            url = (
                f"https://{language}.wikipedia.org/wiki/"
                + urllib.parse.quote(title.replace(" ", "_"))
            )
        results.append(
            {
                "title": title,
                "source": source_label,
                "url": url,
                "extract": extract,
            }
        )
    return results


def search_reference(
    query: str,
    *,
    language: str | None = None,
    top_k: int = DEFAULT_TOP_K,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Look up encyclopedic context for *query* on Wikipedia (FR/EN)."""
    normalised = " ".join(str(query or "").split()).strip()[:MAX_QUERY_CHARS]
    if not normalised:
        return {"error": "Requête de recherche externe vide."}
    try:
        limit = int(top_k)
    except (TypeError, ValueError):
        limit = DEFAULT_TOP_K
    limit = max(1, min(limit, MAX_TOP_K))
    lang = _normalise_language(language, normalised)

    cache_key = (lang, normalised.lower(), limit)
    cached = _cache.get(cache_key)
    if cached is not None:
        return dict(cached)

    url = _build_url(lang, normalised, limit)
    try:
        payload = _http_get_json(url, float(timeout))
    except Exception:  # noqa: BLE001 - network/parse failure degrades safely
        return {
            "error": (
                "La recherche de références externes est indisponible pour le moment. "
                "Réponds sans inventer de chiffre ni de source, ou indique que tu ne peux "
                "pas vérifier cette information."
            ),
            "code": "reference_unavailable",
            "query": normalised,
        }

    results = _parse_payload(payload, query=normalised, language=lang)
    if not results:
        return {
            "query": normalised,
            "language": lang,
            "results": [],
            "external_sources": [],
            "note": "Aucune source encyclopédique pertinente trouvée pour cette recherche.",
        }

    payload_out: dict[str, Any] = {
        "query": normalised,
        "language": lang,
        "results": results,
        "external_sources": [
            {"label": f"{item['source']} — {item['title']}", "url": item["url"]}
            for item in results
        ],
        "note": (
            "Contexte encyclopédique externe (Wikipédia), distinct des indicateurs de "
            "l'entrepôt OpenDataViz. Cite la source (titre et URL) dans la réponse."
        ),
    }
    _cache.set(cache_key, payload_out)
    return dict(payload_out)


__all__ = [
    "clear_reference_cache",
    "search_reference",
]
