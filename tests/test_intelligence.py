"""Unit tests for the Country Intelligence score helpers."""

import pytest

from api.intelligence import (
    LatestValue,
    build_scores,
    percentile_rank,
)


def _latest(value: float, *, imputed: bool = False) -> LatestValue:
    return LatestValue(value=value, year=2024, is_imputed=imputed)


def test_percentile_rank_is_midrank_and_direction_aware():
    values = [10.0, 20.0, 30.0, 40.0, 50.0, 60.0]

    assert percentile_rank(values, 60.0, 1) == pytest.approx(91.6667, abs=1e-3)
    assert percentile_rank(values, 10.0, 1) == pytest.approx(8.3333, abs=1e-3)
    assert percentile_rank(values, 10.0, -1) == pytest.approx(91.6667, abs=1e-3)
    assert percentile_rank(values[:4], 30.0, 1) is None


def test_build_scores_returns_four_coverage_aware_scores():
    values = {
        "AAA": {
            "gdp_per_capita_ppp": _latest(1000),
            "gdp_growth": _latest(1.0),
            "inflation": _latest(10.0),
            "unemployment": _latest(20.0),
            "government_debt": _latest(80.0),
            "fdi_inflows": _latest(1.0),
            "life_expectancy": _latest(55.0),
        },
        "BBB": {
            "gdp_per_capita_ppp": _latest(2000),
            "gdp_growth": _latest(2.0),
            "inflation": _latest(8.0),
            "unemployment": _latest(15.0),
            "government_debt": _latest(70.0),
            "fdi_inflows": _latest(2.0),
            "life_expectancy": _latest(60.0),
        },
        "CCC": {
            "gdp_per_capita_ppp": _latest(3000),
            "gdp_growth": _latest(3.0),
            "inflation": _latest(6.0),
            "unemployment": _latest(12.0),
            "government_debt": _latest(60.0),
            "fdi_inflows": _latest(3.0),
            "life_expectancy": _latest(65.0),
        },
        "DDD": {
            "gdp_per_capita_ppp": _latest(4000),
            "gdp_growth": _latest(4.0),
            "inflation": _latest(4.0),
            "unemployment": _latest(10.0),
            "government_debt": _latest(50.0),
            "fdi_inflows": _latest(4.0),
            "life_expectancy": _latest(70.0),
        },
        "EEE": {
            "gdp_per_capita_ppp": _latest(5000, imputed=True),
            "gdp_growth": _latest(5.0, imputed=True),
            "inflation": _latest(2.0),
            "unemployment": _latest(8.0),
            "government_debt": _latest(40.0),
            "fdi_inflows": _latest(5.0),
            "life_expectancy": _latest(75.0, imputed=True),
        },
        "FFF": {
            "gdp_per_capita_ppp": _latest(6000),
            "gdp_growth": _latest(6.0),
            "inflation": _latest(1.0),
            "unemployment": _latest(6.0),
            "government_debt": _latest(30.0),
            "fdi_inflows": _latest(6.0),
            "life_expectancy": _latest(80.0),
        },
    }

    scores = build_scores("FFF", values)

    assert [score["key"] for score in scores] == [
        "economic",
        "social",
        "education",
        "infrastructure",
    ]
    economic = scores[0]
    assert economic["score"] is not None
    assert economic["coverage"] == 1.0
    assert len(economic["components"]) == 6
    assert economic["components"][0]["percentile"] == pytest.approx(91.7, abs=0.1)

    # AAA has economic data but no education/infrastructure data.
    weak = build_scores("AAA", values)
    assert weak[0]["score"] is not None
    assert weak[1]["score"] is not None
    assert weak[2]["score"] is None
    assert weak[3]["score"] is None
