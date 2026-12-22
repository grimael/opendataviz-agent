"""Phase 6 — Visualization Engine tests (specs, builders, exports, mutations).

All tests run against an in-memory DuckDB warehouse and never call an LLM.
"""

from __future__ import annotations

import math

import duckdb
import pytest

from api.agent_tools import TOOL_SCHEMAS, make_chart
from visualization import (
    CHART_SPEC_VERSION,
    SUPPORTED_KINDS,
    SUPPORTED_THEMES,
    ChartBuildError,
    ChartSpec,
    ChartSpecError,
    MutationError,
    apply_action,
    build_area_spec,
    build_bar_spec,
    build_box_spec,
    build_bubble_spec,
    build_choropleth_spec,
    build_heatmap_spec,
    build_histogram_spec,
    build_kpi_spec,
    build_line_spec,
    build_pie_spec,
    build_radar_spec,
    build_scatter_spec,
    build_stacked_bar_spec,
    build_table_spec,
    build_treemap_spec,
    chart_spec_json_schema,
    chart_to_csv,
    chart_to_rows,
    chart_to_table,
    derive_status,
    format_number,
    format_period,
    format_value,
    get_palette,
    mutate_chart_spec,
    parse_mutation,
    recommend_chart_kind,
    recommend_from_arguments,
    series_color,
    validate_chart_spec,
)
from visualization import mutation as mutation_module


@pytest.fixture()
def conn() -> duckdb.DuckDBPyConnection:
    conn = duckdb.connect(":memory:")
    conn.execute("""
        CREATE TABLE dim_country (
            country_key INTEGER PRIMARY KEY, iso3_code VARCHAR, iso2_code VARCHAR,
            country_name VARCHAR, region VARCHAR, income_level VARCHAR,
            capital_city VARCHAR, latitude DOUBLE, longitude DOUBLE
        )
    """)
    conn.execute("""
        CREATE TABLE dim_indicator (
            indicator_key INTEGER PRIMARY KEY, indicator_code VARCHAR,
            indicator_name VARCHAR, category VARCHAR, unit VARCHAR, short_name VARCHAR
        )
    """)
    conn.execute(
        "CREATE TABLE dim_date (date_key INTEGER PRIMARY KEY, year INTEGER, decade VARCHAR, is_recent BOOLEAN)"
    )
    conn.execute("""
        CREATE TABLE fact_indicators (
            country_key INTEGER, indicator_key INTEGER, date_key INTEGER, value DOUBLE,
            yoy_change DOUBLE, is_imputed BOOLEAN, imputation_method VARCHAR, extracted_at TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE projections (
            country_key INTEGER, indicator_key INTEGER, year INTEGER, projected_value DOUBLE,
            method VARCHAR, confidence DOUBLE, lower_80 DOUBLE, upper_80 DOUBLE, lower_95 DOUBLE,
            upper_95 DOUBLE, mase DOUBLE, n_backtest INTEGER, is_reliable BOOLEAN,
            is_plausible BOOLEAN, was_clipped BOOLEAN, base_year INTEGER, generated_at TIMESTAMP
        )
    """)
    countries = [
        (1, "NGA", "NG", "Nigeria", "West Africa", "Lower middle", "Abuja"),
        (2, "GHA", "GH", "Ghana", "West Africa", "Lower middle", "Accra"),
        (3, "KEN", "KE", "Kenya", "East Africa", "Lower middle", "Nairobi"),
        (4, "ZAF", "ZA", "South Africa", "Southern Africa", "Upper middle", "Pretoria"),
        (5, "ETH", "ET", "Ethiopia", "East Africa", "Low income", "Addis Ababa"),
    ]
    for key, iso3, iso2, name, region, income, capital in countries:
        conn.execute(
            "INSERT INTO dim_country VALUES (?,?,?,?,?,?,?,?,?)",
            [key, iso3, iso2, name, region, income, capital, 0.0, 0.0],
        )
    for row in [
        (10, "NY.GDP.MKTP.CD", "PIB", "Economy", "USD", "gdp"),
        (11, "SP.POP.TOTL", "Population", "Economy", "habitants", "population"),
        (12, "FP.CPI.TOTL.ZG", "Inflation", "Economy", "%", "inflation"),
    ]:
        conn.execute("INSERT INTO dim_indicator VALUES (?,?,?,?,?,?)", list(row))
    for year in (2018, 2019, 2020, 2021, 2022):
        conn.execute("INSERT INTO dim_date VALUES (?,?,?,?)", [year, year, str(year // 10), True])
    gdp = {
        "NGA": [(2018, 100.0), (2019, 110.0), (2020, 120.0), (2021, 130.0), (2022, 160.0)],
        "GHA": [(2018, 50.0), (2019, 52.0), (2020, 54.0), (2021, 56.0), (2022, 60.0)],
        "KEN": [(2018, 70.0), (2019, 72.0), (2020, 75.0), (2021, 78.0), (2022, 80.0)],
        "ZAF": [(2018, 300.0), (2019, 305.0), (2020, 310.0), (2021, 315.0), (2022, 320.0)],
        "ETH": [(2018, 40.0), (2019, 43.0), (2020, 46.0), (2021, 49.0), (2022, 52.0)],
    }
    population = {"NGA": 200, "GHA": 30, "KEN": 50, "ZAF": 60, "ETH": 110}
    inflation = {"NGA": 12.0, "GHA": -2.0, "KEN": 6.0, "ZAF": 5.0, "ETH": 20.0}
    keys = {"NGA": 1, "GHA": 2, "KEN": 3, "ZAF": 4, "ETH": 5}
    for iso3, points in gdp.items():
        for year, value in points:
            conn.execute(
                "INSERT INTO fact_indicators VALUES (?,?,?,?,?,?,?,current_timestamp)",
                [keys[iso3], 10, year, value, None, False, None],
            )
            conn.execute(
                "INSERT INTO fact_indicators VALUES (?,?,?,?,?,?,?,current_timestamp)",
                [
                    keys[iso3],
                    11,
                    year,
                    population[iso3] * (1 + (year - 2018) * 0.02),
                    None,
                    False,
                    None,
                ],
            )
    for iso3, value in inflation.items():
        conn.execute(
            "INSERT INTO fact_indicators VALUES (?,?,?,?,?,?,?,current_timestamp)",
            [keys[iso3], 12, 2022, value, None, iso3 == "GHA", None],
        )
    return conn


# ---------------------------------------------------------------------------
# Spec schema: 15 kinds, strict validation, no JavaScript
# ---------------------------------------------------------------------------


def test_fifteen_kinds_are_versioned_and_listed():
    assert len(SUPPORTED_KINDS) == 15
    assert set(SUPPORTED_KINDS) == {
        "line", "area", "bar", "stacked_bar", "scatter", "bubble",
        "heatmap", "treemap", "radar", "choropleth", "pie", "histogram",
        "box", "kpi", "table",
    }
    schema = chart_spec_json_schema()
    assert CHART_SPEC_VERSION == "1"
    assert set(schema["properties"]["kind"]["enum"]) == set(SUPPORTED_KINDS)
    assert schema["title"] == "OpenDataViz ChartSpec v1"


def sample_specs() -> dict[str, dict]:
    return {
        "line": build_line_spec(
            ["2021", "2022"],
            [("Ghana", [50.0, 60.0])],
            title="PIB — évolution", source="worldbank", unit="USD",
        ),
        "area": build_area_spec(
            ["2021", "2022"],
            [("Ghana", [50.0, 60.0])],
            title="PIB — aire", source="worldbank", unit="USD",
        ),
        "bar": build_bar_spec(
            ["Nigeria", "Ghana"], [160.0, 60.0], series_label="PIB",
            title="PIB", source="worldbank", unit="USD",
        ),
        "stacked_bar": build_stacked_bar_spec(
            ["Nigeria", "Ghana"],
            [("2021", [130.0, 56.0]), ("2022", [160.0, 60.0])],
            title="PIB — empilé", source="worldbank", unit="USD",
        ),
        "scatter": build_scatter_spec(
            [{"x": 1.0, "y": 2.0, "label": "Ghana"}],
            x_label="Population", y_label="PIB",
            title="PIB vs population", source="worldbank",
        ),
        "bubble": build_bubble_spec(
            [{"x": 1.0, "y": 2.0, "size": 3.0, "label": "Ghana"}],
            x_label="Population", y_label="PIB", size_label="Inflation",
            title="PIB vs population", source="worldbank",
        ),
        "heatmap": build_heatmap_spec(
            [{"x": "2022", "y": "Ghana", "value": 60.0}],
            x_label="Année", y_label="Pays",
            title="PIB — carte de chaleur", source="worldbank", unit="USD",
        ),
        "treemap": build_treemap_spec(
            [{"label": "Nigeria", "value": 160.0}, {"label": "Ghana", "value": 60.0}],
            title="PIB — répartition", source="worldbank", unit="USD",
        ),
        "radar": build_radar_spec(
            ["Nigeria", "Ghana", "Kenya"],
            [("PIB", [160.0, 60.0, 80.0])],
            title="PIB — profil comparatif", source="worldbank", unit="USD",
        ),
        "choropleth": build_choropleth_spec(
            [{"iso3": "GHA", "label": "Ghana", "value": 60.0}],
            title="PIB — carte", source="worldbank", unit="USD",
        ),
        "pie": build_pie_spec(
            ["Nigeria", "Ghana"], [160.0, 60.0], series_label="PIB",
            title="PIB — répartition", source="worldbank", unit="USD",
        ),
        "histogram": build_histogram_spec(
            ["40 – 100", "100 – 160"], [3, 2], series_label="Pays",
            title="PIB — distribution", source="worldbank", unit="USD",
        ),
        "box": build_box_spec(
            [
                {"label": "Ghana", "min": 50.0, "q1": 52.0, "median": 54.0, "q3": 56.0, "max": 60.0},
                {
                    "label": "Nigeria", "min": 100.0, "q1": 110.0, "median": 120.0,
                    "q3": 130.0, "max": 160.0, "outliers": [],
                },
            ],
            title="PIB — boîtes à moustache", source="worldbank", unit="USD",
        ),
        "kpi": build_kpi_spec(
            [{"label": "Ghana", "value": 60.0, "unit": "USD", "year": 2022, "status": "observed"}],
            title="PIB — indicateurs clés", source="worldbank", status="observed",
        ),
        "table": build_table_spec(
            [{"key": "country", "label": "Pays"}, {"key": "value", "label": "Valeur"}],
            [{"country": "Ghana", "value": 60.0}],
            title="PIB — tableau", source="worldbank", unit="USD",
        ),
    }


def test_all_fifteen_kinds_build_and_validate():
    specs = sample_specs()
    assert set(specs) == set(SUPPORTED_KINDS)
    for kind, spec in specs.items():
        assert spec["schema_version"] == "1"
        assert spec["kind"] == kind
        validated = validate_chart_spec(spec)
        assert validated["kind"] == kind
        assert validate_chart_spec(validated) == validated  # idempotent
        assert ChartSpec.model_validate(spec).kind == kind


@pytest.mark.parametrize(
    "broken",
    [
        {**sample_specs()["line"], "kind": "javascript"},
        {**sample_specs()["line"], "kind": "donut"},
        {**sample_specs()["line"], "kind": "box"},
        {**sample_specs()["line"], "script": "alert(1)"},
        {**sample_specs()["line"], "title": "<script>alert(1)</script>"},
        {**sample_specs()["line"], "title": "javascript:alert(1)"},
        {**sample_specs()["line"], "title": "x onerror=alert(1)"},
        {**sample_specs()["line"], "title": "ligne\x00cachée"},
        {**sample_specs()["line"], "series": []},
        {**sample_specs()["line"], "labels": ["2022"], "series": [{"label": "Ghana", "data": [1.0, 2.0]}]},
        {**sample_specs()["line"], "series": [{"label": "Ghana", "data": [None, None]}]},
        {**sample_specs()["line"], "series": [{"label": "A", "data": [1.0, 2.0]}, {"label": "A", "data": [3.0, 4.0]}]},
        {**sample_specs()["line"], "series": [{"label": "Ghana", "data": [1.0, 2.0], "color": "red"}]},
        {**sample_specs()["line"], "series": [{"label": "Ghana", "data": [1.0, float("inf")]}]},
        {**sample_specs()["line"], "series": [{"label": "Ghana", "data": [1.0, float("nan")]}]},
        {**sample_specs()["line"], "source": ""},
        {**sample_specs()["line"], "status": "fabricated"},
        {**sample_specs()["line"], "locale": "de"},
        {**sample_specs()["line"], "orientation": "horizontal"},
        {**sample_specs()["line"], "y_min": 10, "truncate_axes": False},
        {**sample_specs()["bar"], "y_min": 10, "truncate_axes": False},
        {**sample_specs()["area"], "y_min": 10},
        {**sample_specs()["line"], "year_from": 2022, "year_to": 2018},
        {**sample_specs()["line"], "year_from": 2022, "year_to": 2018, "countries": ["GHA"]},
        {**sample_specs()["line"], "countries": ["ghana"]},
        {**sample_specs()["line"], "countries": ["GHA", "GHA"]},
        {**sample_specs()["line"], "value_scale": 0},
        {**sample_specs()["line"], "points": [{"x": 1, "y": 2, "label": "Ghana"}]},
        {**sample_specs()["line"], "rows": [{"a": 1}]},
        {**sample_specs()["bar"], "labels": []},
        {**sample_specs()["scatter"], "x_label": None},
        {**sample_specs()["scatter"], "x_label": "x", "labels": ["a"], "series": [{"label": "s", "data": [1]}]},
        {**sample_specs()["bubble"], "size_label": "s", "points": [{"x": 1, "y": 2, "label": "Ghana"}]},
        {**sample_specs()["bubble"], "size_label": "s", "points": [{"x": 1, "y": 2, "size": -1, "label": "Ghana"}]},
        {**sample_specs()["heatmap"], "cells": []},
        {**sample_specs()["heatmap"], "x_label": "x", "y_label": "y", "cells": [{"x": "a", "y": "b", "value": None}]},
        {**sample_specs()["treemap"], "nodes": [{"label": "A", "value": -1}]},
        {**sample_specs()["treemap"], "nodes": [{"label": "A", "value": 0}]},
        {**sample_specs()["radar"], "labels": ["a", "b"], "series": [{"label": "s", "data": [1, 2]}]},
        {**sample_specs()["choropleth"], "regions": [{"iso3": "gha", "value": 1}]},
        {**sample_specs()["choropleth"], "regions": [{"iso3": "GHA", "value": 1}, {"iso3": "GHA", "value": 2}]},
        {**sample_specs()["pie"], "series": [{"label": "PIB", "data": [-1.0, 5.0]}]},
        {**sample_specs()["pie"], "series": [{"label": "PIB", "data": [0.0, 0.0]}]},
        {
            **sample_specs()["pie"],
            "series": [{"label": "A", "data": [1.0, 2.0]}, {"label": "B", "data": [3.0, 4.0]}],
        },
        {**sample_specs()["histogram"], "series": [{"label": "Pays", "data": [-1, 2]}]},
        {**sample_specs()["box"], "boxes": []},
        {**sample_specs()["box"], "boxes": [{**sample_specs()["box"]["boxes"][0], "q1": 70.0}]},
        {
            **sample_specs()["box"],
            "boxes": [sample_specs()["box"]["boxes"][0], sample_specs()["box"]["boxes"][0]],
        },
        {**sample_specs()["kpi"], "kpis": []},
        {**sample_specs()["table"], "rows": [{"country": "Ghana"}]},
        {**sample_specs()["table"], "columns": [{"key": "a b", "label": "A"}], "rows": [{"a b": 1}]},
    ],
)
def test_invalid_specs_are_rejected(broken):
    with pytest.raises(ChartSpecError):
        validate_chart_spec(broken)


def test_truncated_axes_are_explicitly_allowed_and_flagged():
    spec = build_bar_spec(
        ["A", "B"], [10.0, 20.0], series_label="PIB", title="PIB",
        source="worldbank", unit="USD",
    )
    with pytest.raises(ChartSpecError, match="axe tronqué"):
        validate_chart_spec({**spec, "y_min": 5})
    marked = validate_chart_spec({**spec, "y_min": 5, "truncate_axes": True})
    assert marked["truncate_axes"] is True
    assert marked["y_min"] == 5
    with pytest.raises(ChartSpecError):
        validate_chart_spec({**marked, "y_max": 5})


def test_status_locale_period_and_units_are_preserved():
    spec = build_line_spec(
        ["2021", "2022"], [("Ghana", [50.0, 60.0])],
        title="GDP — trend", source="worldbank", unit="USD", status="mixed",
        locale="en", period="2021–2022",
    )
    out = validate_chart_spec(spec)
    assert out["status"] == "mixed"
    assert out["locale"] == "en"
    assert out["period"] == "2021–2022"
    assert out["unit"] == "USD"
    # KPI items each carry their own unit: mixed indicators are allowed there.
    kpi = build_kpi_spec(
        [{"label": "GDP", "value": 60.0, "unit": "USD"}, {"label": "Inflation", "value": 2.0, "unit": "%"}],
        title="Key figures", source="worldbank",
    )
    assert [item["unit"] for item in validate_chart_spec(kpi)["kpis"]] == ["USD", "%"]


def test_agent_schema_wrapper_accepts_extended_kinds():
    from agent.schemas import SchemaValidationError, validate_chart_spec as validate_agent_chart

    for kind in ("bar", "stacked_bar", "heatmap", "choropleth", "kpi", "table"):
        spec = sample_specs()[kind]
        assert validate_agent_chart(spec)["kind"] == kind
    with pytest.raises(SchemaValidationError) as excinfo:
        validate_agent_chart({**sample_specs()["line"], "script": "alert(1)"})
    assert excinfo.value.code == "invalid_chart_spec"


def test_builders_refuse_invalid_data_with_clear_error():
    with pytest.raises(ChartBuildError):
        build_bar_spec(["A"], [1.0, 2.0], series_label="x", title="t", source="s")
    with pytest.raises(ChartBuildError):
        build_treemap_spec([{"label": "A", "value": -1}], title="t", source="s")


# ---------------------------------------------------------------------------
# Palette, formatting, export, recommendation
# ---------------------------------------------------------------------------


def _luminance(hex_color: str) -> float:
    raw = hex_color.lstrip("#")
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    channels = [int(raw[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    linear = [
        value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
        for value in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(first: str, second: str) -> float:
    high = max(_luminance(first), _luminance(second))
    low = min(_luminance(first), _luminance(second))
    return (high + 0.05) / (low + 0.05)


def test_palettes_are_accessible_in_light_and_dark():
    assert set(SUPPORTED_THEMES) == {"light", "dark"}
    for theme in SUPPORTED_THEMES:
        palette = get_palette(theme)
        assert _contrast(palette["text"], palette["background"]) >= 4.5
        assert _contrast(palette["text"], palette["surface"]) >= 4.5
        assert _contrast(palette["muted"], palette["background"]) >= 4.5
        assert len(palette["series"]) >= 8
        for color in palette["series"]:
            assert _contrast(color, palette["background"]) >= 3.0
        assert series_color(0, theme) == palette["series"][0]
        assert series_color(len(palette["series"]), theme) == palette["series"][0]
    with pytest.raises(ValueError):
        get_palette("sepia")


def test_number_unit_and_period_formatting_fr_en():
    assert format_number(1234567.891, locale="fr") == "1\u202f234\u202f567,89"
    assert format_number(1234567.891, locale="en") == "1,234,567.89"
    assert format_number(1234567, locale="en") == "1,234,567"
    assert format_number(None) == "—"
    assert format_number(float("nan")) == "—"
    assert format_number(float("inf")) == "—"
    assert format_value(12.5, "%", locale="fr") == "12,5 %"
    assert format_value(12.5, "USD", locale="en") == "12.5 USD"
    assert format_value(None, "USD") == "—"
    assert format_period(2018, 2022) == "2018–2022"
    assert format_period(2022, 2022) == "2022"
    assert format_period(None, None) is None
    with pytest.raises(ValueError):
        format_number(1, locale="de")
    with pytest.raises(ValueError):
        format_number(True)  # type: ignore[arg-type]


def test_csv_and_table_fallback_for_every_kind():
    for kind, spec in sample_specs().items():
        headers, rows = chart_to_table(spec)
        assert headers, kind
        assert rows, kind
        json_rows = chart_to_rows(spec)
        assert len(json_rows) == len(rows)
        csv_text = chart_to_csv(spec)
        assert csv_text.endswith("\n")
        assert csv_text.splitlines()[0].startswith(headers[0])
        assert len(csv_text.splitlines()) == len(rows) + 1


def test_csv_neutralises_spreadsheet_formulas_only_in_text_cells():
    spec = build_table_spec(
        [{"key": "label", "label": "Label"}, {"key": "value", "label": "Value"}],
        [
            {"label": "=SUM(A1:A9)", "value": 12.0},
            {"label": "+cmd|' /C calc'!A0", "value": -3.5},
            {"label": "@formula", "value": 0},
            {"label": "Ghana", "value": 60.0},
        ],
        title="Table", source="worldbank",
    )
    csv_text = chart_to_csv(spec)
    assert "'=SUM(A1:A9)" in csv_text
    assert "'+cmd" in csv_text
    assert "'@formula" in csv_text
    assert "12.0" in csv_text and "-3.5" in csv_text
    rows = chart_to_rows(spec)
    assert rows[0]["Label"] == "=SUM(A1:A9)"  # JSON output keeps raw text


def test_derive_status_understands_french_and_english_natures():
    assert derive_status(["observée"]) == "observed"
    assert derive_status(["observée", "imputée"]) == "mixed"
    assert derive_status(["imputée"]) == "imputed"
    assert derive_status(["projetée fiable"]) == "projected_reliable"
    assert derive_status([]) is None
    assert derive_status(["inconnue"]) == "unknown"


def test_recommendation_is_deterministic_and_limited_to_valid_kinds():
    assert recommend_chart_kind(single_value=True) == "kpi"
    assert recommend_chart_kind(geo=True) == "choropleth"
    assert recommend_chart_kind(matrix=True) == "heatmap"
    assert recommend_chart_kind(hierarchy=True) == "treemap"
    assert recommend_chart_kind(part_to_whole=True) == "pie"
    assert recommend_chart_kind(distribution=True) == "histogram"
    assert recommend_chart_kind(numeric_triples=True) == "bubble"
    assert recommend_chart_kind(numeric_pairs=True) == "scatter"
    assert recommend_chart_kind(multi_indicator=True) == "radar"
    assert recommend_chart_kind(tabular=True) == "table"
    assert recommend_chart_kind(ranking=True) == "bar"
    assert recommend_chart_kind(temporal=True) == "line"
    assert recommend_chart_kind() == "table"
    for kwargs in (
        {"single_value": True},
        {"geo": True},
        {"matrix": True},
        {"hierarchy": True},
        {"part_to_whole": True},
        {"distribution": True},
        {"numeric_triples": True},
        {"numeric_pairs": True},
        {"multi_indicator": True},
        {"tabular": True},
        {"ranking": True},
        {"temporal": True},
    ):
        assert recommend_chart_kind(**kwargs) in SUPPORTED_KINDS
    assert recommend_from_arguments({"indicator_x": "gdp", "indicator_y": "population"}) == "scatter"
    assert recommend_from_arguments(
        {"indicator_x": "gdp", "indicator_y": "population", "indicator_size": "inflation"}
    ) == "bubble"
    assert recommend_from_arguments({"indicator": "gdp", "countries": ["Ghana"]}) == "line"
    assert recommend_from_arguments({"indicator": "gdp"}) == "bar"
    assert recommend_from_arguments({"indicator": "gdp", "kind": "pie"}) == "pie"
    assert recommend_from_arguments({"indicator": "gdp", "kind": "histogram"}) == "histogram"
    assert recommend_from_arguments({"indicator": "gdp", "kind": "box"}) == "box"


# ---------------------------------------------------------------------------
# Mutation parsing and validated application
# ---------------------------------------------------------------------------


def test_mutation_parsing_french_and_english():
    assert parse_mutation("ajoute le Ghana") == [{"action": "add_country", "country": "Ghana"}]
    assert parse_mutation("Add Kenya to the chart") == [{"action": "add_country", "country": "Kenya"}]
    assert parse_mutation("retire le Ghana du graphique") == [{"action": "remove_country", "country": "Ghana"}]
    assert parse_mutation("en histogramme") == [
        {"action": "set_kind", "kind": "histogram", "orientation": None}
    ]
    assert parse_mutation("en camembert") == [
        {"action": "set_kind", "kind": "pie", "orientation": None}
    ]
    assert parse_mutation("en boîte à moustache") == [
        {"action": "set_kind", "kind": "box", "orientation": None}
    ]
    assert parse_mutation("en barres horizontales") == [
        {"action": "set_kind", "kind": "bar", "orientation": "horizontal"}
    ]
    assert parse_mutation("en courbe") == [{"action": "set_kind", "kind": "line", "orientation": None}]
    assert parse_mutation("en aire") == [{"action": "set_kind", "kind": "area", "orientation": None}]
    scale = parse_mutation("en milliards")
    assert scale[0]["action"] == "scale" and scale[0]["factor"] == 1_000_000_000.0
    assert parse_mutation("in millions")[0]["factor"] == 1_000_000.0
    assert parse_mutation("en milliers")[0]["factor"] == 1_000.0
    assert parse_mutation("tri croissant") == [{"action": "set_order", "order": "asc"}]
    combined = parse_mutation("ajoute le Ghana en milliards")
    assert combined[0] == {"action": "add_country", "country": "Ghana"}
    assert combined[1]["action"] == "scale" and combined[1]["factor"] == 1e9
    with pytest.raises(MutationError):
        parse_mutation("fais quelque chose de joli")
    with pytest.raises(MutationError):
        parse_mutation("   ")


def test_mutation_changes_kind_orientation_and_scale_with_validation():
    base = build_line_spec(
        ["2021", "2022"], [("Ghana", [50e9, 60e9])],
        title="PIB — évolution", source="worldbank", unit="USD",
        provenance={"indicator": "NY.GDP.MKTP.CD", "countries": ["GHA"], "theme": "light"},
    )
    bar = mutate_chart_spec(base, "en barres horizontales")
    assert bar["kind"] == "bar"
    assert bar["orientation"] == "horizontal"
    assert bar["labels"] == ["2021", "2022"]
    area = mutate_chart_spec(base, "en aire")
    assert area["kind"] == "area"
    scaled = mutate_chart_spec(base, "en milliards")
    assert scaled["series"][0]["data"] == [50.0, 60.0]
    assert scaled["value_scale"] == 1e9
    assert scaled["unit"] == "milliards USD"
    english = mutate_chart_spec({**base, "locale": "en"}, "in billions")
    assert english["unit"] == "USD (billions)"
    ordered = mutate_chart_spec(
        build_bar_spec(
            ["B", "A", "C"], [2.0, 1.0, 3.0], series_label="PIB",
            title="PIB", source="worldbank", unit="USD",
        ),
        "tri croissant",
    )
    assert ordered["labels"] == ["A", "B", "C"]
    assert ordered["series"][0]["data"] == [1.0, 2.0, 3.0]
    with pytest.raises(MutationError):
        mutate_chart_spec(base, "en nuage de points")
    percent = build_bar_spec(
        ["Ghana"], [12.5], series_label="Inflation", title="Inflation",
        source="worldbank", unit="%",
    )
    with pytest.raises(MutationError, match="pourcentage"):
        mutate_chart_spec(percent, "en milliards")
    with pytest.raises(MutationError):
        mutate_chart_spec({**base, "script": "alert(1)"}, "en histogramme")
    with pytest.raises(MutationError):
        mutate_chart_spec(base, "ajoute le Ghana")  # no warehouse rebuild provided


def test_mutation_add_remove_country_delegates_to_validated_rebuild():
    base = build_line_spec(
        ["2021", "2022"], [("Ghana", [50.0, 60.0])],
        title="PIB — évolution", source="worldbank", unit="USD",
        provenance={"indicator": "NY.GDP.MKTP.CD", "countries": ["GHA"]},
    )
    calls = []

    def rebuild(spec, action):
        calls.append(action)
        series = list(spec["series"])
        if action["action"] == "add_country":
            series.append({"label": "Kenya (KEN)", "data": [75.0, 80.0], "color": "#047857"})
        else:
            series = [item for item in series if "Kenya" not in item["label"]]
        return {**spec, "series": series}

    added = mutate_chart_spec(base, "ajoute le Kenya", rebuild=rebuild)
    assert [item["label"] for item in added["series"]] == ["Ghana", "Kenya (KEN)"]
    assert calls[0] == {"action": "add_country", "country": "Kenya"}
    removed = mutate_chart_spec(added, "retire le Kenya", rebuild=rebuild)
    assert [item["label"] for item in removed["series"]] == ["Ghana"]

    def unsafe_rebuild(spec, action):
        return {**spec, "script": "alert(1)"}

    with pytest.raises(MutationError, match="invalide|refusé"):
        mutate_chart_spec(base, "ajoute le Kenya", rebuild=unsafe_rebuild)


def test_mutation_rejects_unknown_action_and_invalid_spec():
    base = sample_specs()["bar"]
    with pytest.raises(MutationError):
        apply_action(base, {"action": "destroy"})
    with pytest.raises(MutationError):
        mutate_chart_spec({**base, "series": []}, "en histogramme")


# ---------------------------------------------------------------------------
# make_chart tool: all kinds against DuckDB, metadata, mutations
# ---------------------------------------------------------------------------


def test_make_chart_supports_every_kind_with_valid_specs(conn):
    cases = {
        "line": dict(indicator="gdp", countries=["Nigeria", "Ghana"]),
        "area": dict(indicator="gdp", countries=["Nigeria", "Ghana"]),
        "bar": dict(indicator="gdp", top_n=3, year=2022),
        "stacked_bar": dict(indicator="gdp", top_n=3),
        "scatter": dict(indicator_x="gdp", indicator_y="population"),
        "bubble": dict(indicator_x="gdp", indicator_y="population", indicator_size="population"),
        "heatmap": dict(indicator="gdp", top_n=3),
        "treemap": dict(indicator="gdp", top_n=3, year=2022),
        "radar": dict(indicator="gdp", top_n=4, year=2022),
        "choropleth": dict(indicator="gdp", year=2022),
        "pie": dict(indicator="gdp", top_n=5, year=2022),
        "histogram": dict(indicator="gdp", year=2022),
        "box": dict(indicator="gdp", countries=["Nigeria", "Ghana", "Kenya"]),
        "kpi": dict(indicator="gdp", top_n=3, year=2022),
        "table": dict(indicator="gdp", top_n=3, year=2022),
    }
    assert set(cases) == set(SUPPORTED_KINDS)
    for kind, args in cases.items():
        result = make_chart(conn, kind=kind, **args)
        assert "error" not in result, (kind, result)
        chart = result["chart"]
        assert chart["kind"] == kind
        assert chart["schema_version"] == "1"
        assert chart["source"]
        assert validate_chart_spec(chart) == chart
        assert "metadata" in result
        assert result["metadata"]["status"] in {
            "observed", "imputed", "mixed", "projected_reliable", "unknown",
        }
        # Every spec is directly serialisable for CSV fallback.
        assert chart_to_csv(chart)


def test_make_chart_horizontal_bar_and_locale(conn):
    result = make_chart(conn, kind="bar", indicator="gdp", top_n=2, year=2022, orientation="horizontal", locale="en")
    chart = result["chart"]
    assert chart["orientation"] == "horizontal"
    assert chart["title"].startswith("PIB — 2022")
    assert chart["locale"] == "en"
    table = make_chart(conn, kind="table", indicator="gdp", top_n=2, year=2022, locale="en")["chart"]
    assert [column["label"] for column in table["columns"]] == ["Country", "ISO3 code", "Year", "Value", "Status"]


def test_make_chart_auto_recommends_a_kind(conn):
    scatter = make_chart(conn, kind="auto", indicator_x="gdp", indicator_y="population")
    assert scatter["chart"]["kind"] == "scatter"
    bubble = make_chart(
        conn, kind="auto", indicator_x="gdp", indicator_y="population", indicator_size="population"
    )
    assert bubble["chart"]["kind"] == "bubble"
    line = make_chart(conn, kind="auto", indicator="gdp", countries=["Ghana"])
    assert line["chart"]["kind"] == "line"


def test_make_chart_pie_histogram_and_box_details(conn):
    pie = make_chart(conn, kind="pie", indicator="gdp", top_n=5, year=2022)
    assert "error" not in pie, pie
    chart = pie["chart"]
    assert chart["kind"] == "pie"
    assert len(chart["series"]) == 1
    assert len(chart["labels"]) == 5
    assert all(value >= 0 for value in chart["series"][0]["data"] if value is not None)
    negative = make_chart(conn, kind="pie", indicator="inflation", year=2022)
    assert "error" in negative

    histogram = make_chart(conn, kind="histogram", indicator="gdp", year=2022)
    assert "error" not in histogram, histogram
    hchart = histogram["chart"]
    assert hchart["kind"] == "histogram"
    assert len(hchart["series"]) == 1
    assert sum(hchart["series"][0]["data"]) == 5  # one count per country
    assert len(hchart["labels"]) == len(hchart["series"][0]["data"])

    box = make_chart(
        conn, kind="box", indicator="gdp", countries=["Nigeria", "Ghana", "Kenya"]
    )
    assert "error" not in box, box
    bchart = box["chart"]
    assert bchart["kind"] == "box"
    assert len(bchart["boxes"]) == 3
    for item in bchart["boxes"]:
        assert item["min"] <= item["q1"] <= item["median"] <= item["q3"] <= item["max"]
    ghana = next(item for item in bchart["boxes"] if item["label"] == "Ghana")
    assert ghana["min"] == pytest.approx(50.0)
    assert ghana["median"] == pytest.approx(54.0)
    assert ghana["max"] == pytest.approx(60.0)

    by_year = make_chart(conn, kind="box", indicator="gdp", top_n=5)
    assert "error" not in by_year, by_year
    assert [item["label"] for item in by_year["chart"]["boxes"]] == [
        "2018", "2019", "2020", "2021", "2022",
    ]
    table = chart_to_table(bchart)
    assert table[0][0] == "label" and "median" in table[0]


def test_make_chart_validation_and_business_errors(conn):
    assert "error" in make_chart(conn, kind="donut", indicator="gdp")
    assert "error" in make_chart(conn, kind="pie", indicator="inflation", year=2022)
    assert "error" in make_chart(conn, kind="line", indicator="gdp", countries=["Atlantis"])
    assert "error" in make_chart(conn, kind="bubble", indicator_x="gdp", indicator_y="population")
    assert "error" in make_chart(conn, kind="radar", indicator="gdp", countries=["Ghana", "Kenya"])
    assert "error" in make_chart(conn, kind="treemap", indicator="inflation", year=2022)
    assert "error" in make_chart(conn, kind="bar", indicator="gdp", orientation="diagonal")
    assert "error" in make_chart(conn, kind="bar", indicator="gdp", theme="neon")
    assert "error" in make_chart(conn, kind="bar", indicator="gdp", locale="de")
    assert "error" in make_chart(conn, kind="kpi")
    assert "error" in make_chart(conn, kind="line", indicator="gdp", countries=["Ghana"], base_chart={})
    # KPI country profile uses one unit per card and marks imputed values.
    profile = make_chart(conn, kind="kpi", countries=["Ghana"])
    assert "error" not in profile
    assert profile["chart"]["kpis"]
    assert any(item.get("status") == "imputed" for item in profile["chart"]["kpis"])
    # The imputed inflation value is exposed through metadata + spec status.
    inflation = make_chart(conn, kind="bar", indicator="inflation", year=2022)
    assert inflation["chart"]["status"] == "mixed"
    assert inflation["metadata"]["imputed_values"] == 1
    assert inflation["chart"]["series"][0]["data"][-1] == pytest.approx(-2.0)


def test_make_chart_conversational_mutations(conn):
    base = make_chart(conn, kind="line", indicator="gdp", countries=["Nigeria"])["chart"]
    assert base["countries"] == ["NGA"]
    added = make_chart(conn, base_chart=base, modification="ajoute le Ghana")
    assert "error" not in added, added
    labels = [item["label"] for item in added["chart"]["series"]]
    assert any("Ghana" in label for label in labels)
    assert "GHA" in added["chart"]["countries"]
    assert added["metadata"]["status"] == "observed"

    duplicate = make_chart(conn, base_chart=added["chart"], modification="ajoute le Ghana")
    assert "error" in duplicate

    removed = make_chart(conn, base_chart=added["chart"], modification="retire le Ghana")
    assert "error" not in removed
    assert [item["label"] for item in removed["chart"]["series"]] == ["Nigeria (NGA)"]
    assert removed["chart"]["countries"] == ["NGA"]

    bars = make_chart(conn, base_chart=base, modification="en barres horizontales")
    assert "error" not in bars
    assert bars["chart"]["kind"] == "bar"
    assert bars["chart"]["orientation"] == "horizontal"

    scaled = make_chart(conn, base_chart=base, modification="en milliards")
    assert "error" not in scaled
    assert scaled["chart"]["unit"] == "milliards USD"
    assert scaled["chart"]["series"][0]["data"][-1] == pytest.approx(160.0 / 1e9)
    assert scaled["chart"]["value_scale"] == 1e9

    scaled_added = make_chart(conn, base_chart=scaled["chart"], modification="ajoute le Ghana")
    assert "error" not in scaled_added
    assert scaled_added["chart"]["unit"] == "milliards USD"
    assert scaled_added["chart"]["value_scale"] == 1e9
    ghana = next(
        item for item in scaled_added["chart"]["series"] if "Ghana" in item["label"]
    )
    assert ghana["data"][-1] == pytest.approx(60.0 / 1e9)

    unknown = make_chart(conn, base_chart=base, modification="ajoute le Wakanda")
    assert "error" in unknown
    unrecognised = make_chart(conn, base_chart=base, modification="peins-le en rouge")
    assert "error" in unrecognised


def test_make_chart_conversational_mutations_to_new_kinds(conn):
    base = make_chart(conn, kind="bar", indicator="gdp", top_n=5, year=2022)["chart"]
    pie = make_chart(conn, base_chart=base, modification="en camembert")
    assert "error" not in pie, pie
    assert pie["chart"]["kind"] == "pie"
    assert len(pie["chart"]["series"]) == 1
    assert len(pie["chart"]["labels"]) == 5
    hist = make_chart(conn, base_chart=base, modification="en histogramme")
    assert "error" not in hist, hist
    assert hist["chart"]["kind"] == "histogram"
    assert sum(hist["chart"]["series"][0]["data"]) == 5
    box = make_chart(conn, base_chart=base, modification="en boîte à moustache")
    assert "error" not in box, box
    assert box["chart"]["kind"] == "box"
    assert len(box["chart"]["boxes"]) == 5
    # Without indicator provenance a box plot cannot be derived from aggregates.
    bare = {key: value for key, value in base.items() if key != "indicator"}
    assert "error" in make_chart(conn, base_chart=bare, modification="en boîte à moustache")


def test_agent_tool_schema_exposes_extended_chart_options():
    names = {schema["function"]["name"] for schema in TOOL_SCHEMAS}
    assert len(names) == 19
    assert "search_reference" in names
    chart_schema = next(
        schema["function"] for schema in TOOL_SCHEMAS if schema["function"]["name"] == "make_chart"
    )
    kind_enum = chart_schema["parameters"]["properties"]["kind"]["enum"]
    assert set(kind_enum) == set(SUPPORTED_KINDS) | {"auto"}
    assert {"orientation", "indicator_size", "base_chart", "modification", "locale", "theme"} <= set(
        chart_schema["parameters"]["properties"]
    )


def test_make_chart_does_not_use_model_supplied_javascript(conn):
    base = make_chart(conn, kind="bar", indicator="gdp", top_n=2, year=2022)["chart"]
    result = make_chart(
        conn,
        base_chart={**base, "title": "<script>alert(1)</script>"},
        modification="en histogramme",
    )
    assert "error" in result
    # No builder path accepts a script payload even as a title.
    injected = make_chart(conn, kind="bar", indicator="gdp", title="javascript:alert(1)")
    assert "error" in injected


def test_mutation_scale_factors_are_positive_and_finite():
    # Sanity check: helper math stays finite for the documented scale factors.
    for factor in (1e3, 1e6, 1e9):
        assert math.isfinite(factor) and factor > 0
    assert mutation_module._scaled_unit("USD", 1e9, "milliards", "billions", "fr") == "milliards USD"
