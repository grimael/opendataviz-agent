"""Validation and regression tests for the Phase 10 benchmark corpus."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from scripts.benchmark import DEFAULT_CORPUS, DEFAULT_DB, load_corpus, run_deterministic

REQUIRED_CATEGORIES = {
    "indicator_synonyms",
    "country_aliases",
    "comparisons",
    "rankings",
    "regional_aggregations",
    "growth",
    "correlation",
    "outliers",
    "projections",
    "quality_coverage",
    "ambiguities",
    "sql_direct",
    "sql_security",
    "out_of_scope",
}

VALID_TYPES = {
    "indicator_resolution",
    "country_resolution",
    "ambiguity",
    "tool",
    "sql_direct",
    "sql_security",
    "out_of_scope",
}


def test_corpus_structure_and_coverage() -> None:
    corpus = load_corpus(DEFAULT_CORPUS)
    assert corpus.get("schema_version")
    assert corpus.get("target_accuracy", 0) >= 0.95

    items = corpus["items"]
    assert len(items) >= 100, f"Expected >= 100 items, got {len(items)}"

    ids = [item["id"] for item in items]
    assert len(ids) == len(set(ids)), "Duplicate benchmark item IDs found"

    langs = Counter(item["lang"] for item in items)
    assert langs["fr"] >= 40
    assert langs["en"] >= 40

    categories = {item["category"] for item in items}
    missing = REQUIRED_CATEGORIES - categories
    assert not missing, f"Missing required categories: {sorted(missing)}"

    for item in items:
        assert item["type"] in VALID_TYPES, f"Unknown type {item['type']!r} in {item['id']}"
        assert item["question"].strip()


@pytest.mark.skipif(not Path(DEFAULT_DB).exists(), reason="warehouse.duckdb not available")
def test_deterministic_benchmark_meets_threshold() -> None:
    corpus = load_corpus(DEFAULT_CORPUS)
    report = run_deterministic(corpus, DEFAULT_DB)
    assert report["total"] >= 100
    assert report["accuracy"] >= 0.95, (
        f"Benchmark accuracy {report['accuracy']:.4f} < 0.95 "
        f"(failures: {report['failures']})"
    )
