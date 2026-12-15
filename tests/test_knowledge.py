"""Tests for the documentation retriever used as the agent's RAG layer."""

from api.knowledge import CORPUS, search_documentation


def test_corpus_is_indexed():
    assert CORPUS
    assert any(passage.source == "README.md" for passage in CORPUS)


def test_search_returns_relevant_passages_with_sources():
    result = search_documentation("comment sont calculées les projections", top_k=3)
    assert result["results"]
    top = result["results"][0]
    assert top["source"].endswith(".md")
    assert top["score"] > 0
    assert len(top["excerpt"]) > 40


def test_search_matches_imputation_methodology():
    result = search_documentation("imputation KNN itérative")
    joined = " ".join(item["excerpt"].lower() for item in result["results"])
    assert "imputation" in joined


def test_search_rejects_short_query():
    assert "error" in search_documentation("ab")


def test_search_limits_results():
    result = search_documentation("données", top_k=99)
    assert len(result["results"]) <= 6
