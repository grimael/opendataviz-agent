"""Unit tests for the key-less external reference lookup (no network)."""

from __future__ import annotations

import pytest

from api import reference_search


@pytest.fixture(autouse=True)
def _clear_cache():
    reference_search.clear_reference_cache()
    yield
    reference_search.clear_reference_cache()


def test_search_reference_parses_pages_and_caches(monkeypatch):
    calls: list[tuple[str, float]] = []

    def fake_http(url: str, timeout: float):
        calls.append((url, timeout))
        return {
            "query": {
                "pages": {
                    "2": {
                        "index": 2,
                        "title": "Banque africaine de développement",
                        "fullurl": "https://fr.wikipedia.org/wiki/BAD",
                        "extract": "  La BAD est une banque multilatérale.  ",
                    },
                    "1": {
                        "index": 1,
                        "title": "Union africaine",
                        "fullurl": "https://fr.wikipedia.org/wiki/Union_africaine",
                        "extract": "L'Union africaine est une organisation continentale.",
                    },
                }
            }
        }

    monkeypatch.setattr(reference_search, "_http_get_json", fake_http)
    result = reference_search.search_reference("Union africaine", language="fr", top_k=2)
    assert [item["title"] for item in result["results"]] == [
        "Union africaine",
        "Banque africaine de développement",
    ]
    assert result["results"][0]["source"] == "Wikipédia (fr)"
    assert result["external_sources"][0] == {
        "label": "Wikipédia (fr) — Union africaine",
        "url": "https://fr.wikipedia.org/wiki/Union_africaine",
    }
    assert "wikipedia.org" in calls[0][0]
    assert "fr.wikipedia.org" in calls[0][0]

    # Second call is served from the bounded cache (no extra transport call).
    again = reference_search.search_reference("Union africaine", language="fr", top_k=2)
    assert again["results"] == result["results"]
    assert len(calls) == 1


def test_search_reference_normalises_language_and_limits(monkeypatch):
    seen: list[str] = []

    def fake_http(url: str, timeout: float):
        seen.append(url)
        return {"query": {"pages": {}}}

    monkeypatch.setattr(reference_search, "_http_get_json", fake_http)
    english = reference_search.search_reference("What is ECOWAS?", top_k=99)
    assert english["language"] == "en"
    assert english["results"] == []
    assert "en.wikipedia.org" in seen[0]

    french = reference_search.search_reference("Qu'est-ce que la CEDEAO ?", language="fr", top_k=0)
    assert french["language"] == "fr"
    assert french["results"] == []


def test_search_reference_empty_query_is_rejected():
    result = reference_search.search_reference("   ")
    assert "error" in result


def test_search_reference_transport_failure_degrades_cleanly(monkeypatch):
    def failing_http(url: str, timeout: float):
        raise TimeoutError("network down")

    monkeypatch.setattr(reference_search, "_http_get_json", failing_http)
    result = reference_search.search_reference("CEDEAO", language="fr")
    assert result["code"] == "reference_unavailable"
    assert "error" in result
    assert "results" not in result


def test_search_reference_truncates_long_extracts(monkeypatch):
    monkeypatch.setattr(
        reference_search,
        "_http_get_json",
        lambda url, timeout: {
            "query": {
                "pages": {
                    "1": {
                        "index": 1,
                        "title": "Sujet",
                        "extract": "mot " * 1000,
                    }
                }
            }
        },
    )
    result = reference_search.search_reference("Sujet", language="fr")
    extract = result["results"][0]["extract"]
    assert len(extract) <= reference_search.MAX_EXTRACT_CHARS
    assert result["results"][0]["url"] == "https://fr.wikipedia.org/wiki/Sujet"
