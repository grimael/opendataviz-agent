"""Tests for the shared FR/EN semantic layer introduced in Phase 1."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import duckdb
import pytest

from api import agent_tools
from pipeline.config import (
    AFRICAN_COUNTRIES,
    DB_PATH,
    POLES,
    expected_published_short_names,
)
from pipeline.load import create_schema
from semantic import (
    clear_catalog_cache,
    find_countries,
    find_indicators,
    indicator_metadata,
    load_catalog,
    resolve_country,
    resolve_indicator,
    resolve_poles,
)
from semantic.aliases import COUNTRY_ALIASES, INDICATOR_ALIASES, POLE_ALIASES
from semantic.text import normalize

GDP_CODE = "NY.GDP.MKTP.CD"

COUNTRIES = [
    (1, "KEN", "KE", "Kenya", "East Africa", "Lower middle", "Nairobi", -1.29, 36.82),
    (2, "NGA", "NG", "Nigeria", "West Africa", "Lower middle", "Abuja", 9.08, 7.40),
    (3, "NER", "NE", "Niger", "West Africa", "Low income", "Niamey", 13.51, 2.11),
    (4, "CIV", "CI", "Côte d'Ivoire", "West Africa", "Lower middle", "Yamoussoukro", 6.83, -5.28),
    (5, "COG", "CG", "Congo, Rep.", "Central Africa", "Lower middle", "Brazzaville", -4.26, 15.24),
    (6, "COD", "CD", "Congo, Dem. Rep.", "Central Africa", "Low income", "Kinshasa", -4.32, 15.31),
    (7, "GIN", "GN", "Guinea", "West Africa", "Low income", "Conakry", 9.64, -13.58),
    (8, "GNB", "GW", "Guinea-Bissau", "West Africa", "Low income", "Bissau", 11.80, -15.18),
    (9, "GNQ", "GQ", "Equatorial Guinea", "Central Africa", "Upper middle", "Malabo", 3.75, 8.78),
    (10, "ZAF", "ZA", "South Africa", "Southern Africa", "Upper middle", "Pretoria", -25.75, 28.19),
]

INDICATORS = [
    (1, GDP_CODE, "gdp", "GDP (current US$)", "Economy", "US$"),
    (2, "NY.GDP.MKTP.KD.ZG", "gdp_growth", "GDP Growth (annual %)", "Economy", "%"),
    (3, "NY.GDP.PCAP.PP.CD", "gdp_per_capita_ppp", "GDP per Capita, PPP (current international $)", "Economy", "Int'l $"),
    (4, "SP.POP.TOTL", "population", "Population", "Economy", "count"),
    (5, "FP.CPI.TOTL.ZG", "inflation", "Inflation (CPI, annual %)", "Economy", "%"),
    (6, "SL.UEM.TOTL.ZS", "unemployment", "Unemployment (% of labor force)", "Economy", "%"),
    (7, "GC.DOD.TOTL.GD.ZS", "government_debt", "Central Government Debt, Total (% of GDP)", "Economy", "%"),
    (8, "EN.GHG.CO2.PC.CE.AR5", "co2_emissions_pc", "CO2 Emissions per Capita (t CO2e)", "Environment", "t CO2e"),
    (9, "EN.GHG.CO2.MT.CE.AR5", "co2_emissions_total", "CO2 Emissions, Total (Mt CO2e)", "Environment", "Mt CO2e"),
    (10, "EG.ELC.ACCS.ZS", "electricity_access", "Access to Electricity (%)", "Infrastructure", "%"),
    (11, "IT.NET.USER.ZS", "internet_users", "Internet Users (% of population)", "Infrastructure", "%"),
    (12, "SH.H2O.BASW.ZS", "basic_water_access", "Basic Drinking Water Services (% of population)", "Infrastructure", "%"),
    (13, "SP.DYN.LE00.IN", "life_expectancy", "Life Expectancy at Birth", "Health", "years"),
    (14, "SE.ADT.LITR.ZS", "literacy_rate", "Literacy Rate (adult %)", "Education", "%"),
    (15, "BX.KLT.DINV.WD.GD.ZS", "fdi_inflows", "FDI Inflows (% of GDP)", "Economy", "%"),
]


@pytest.fixture()
def warehouse(tmp_path):
    db_path = tmp_path / "warehouse.duckdb"
    write = duckdb.connect(str(db_path))
    create_schema(write)

    for row in COUNTRIES:
        write.execute(
            """
            INSERT INTO dim_country (
                country_key, iso3_code, iso2_code, country_name, region,
                income_level, capital_city, latitude, longitude
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            list(row),
        )
    for indicator_key, code, short, name, pole, unit in INDICATORS:
        write.execute(
            """
            INSERT INTO dim_indicator (
                indicator_key, indicator_code, indicator_name, category, unit, short_name
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            [indicator_key, code, name, pole, unit, short],
        )

    years = (2020, 2021, 2022)
    for year in years:
        write.execute(
            "INSERT INTO dim_date (date_key, year, decade, is_recent) VALUES (?, ?, ?, ?)",
            [year, year, str(year // 10), True],
        )

    for country_key, *_ in COUNTRIES:
        for indicator_key, *_ in INDICATORS:
            for year in years:
                value = float(country_key * 100 + indicator_key * 10 + year - 2020)
                imputed = country_key == 1 and indicator_key == 1 and year == 2021
                write.execute(
                    """
                    INSERT INTO fact_indicators (
                        country_key, indicator_key, date_key, value, is_imputed, imputation_method
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    [country_key, indicator_key, year, value, imputed, "knn" if imputed else None],
                )

    for country_key, *_ in COUNTRIES:
        for year in (2025, 2026):
            write.execute(
                """
                INSERT INTO projections (
                    country_key, indicator_key, year, projected_value, method,
                    confidence, mase, n_backtest, is_reliable, is_plausible,
                    was_clipped, base_year
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, TRUE, TRUE, FALSE, 2022)
                """,
                [country_key, 1, year, 200.0 + country_key + year, "linear", 0.8, 0.1, 3],
            )
    write.close()

    clear_catalog_cache()
    read = duckdb.connect(str(db_path), read_only=True)
    read.execute("PRAGMA threads=1")
    try:
        yield read
    finally:
        read.close()
        clear_catalog_cache()


def _normalised_duplicates(table: dict[str, tuple[str, ...]]) -> dict[str, set[str]]:
    duplicates: dict[str, set[str]] = defaultdict(set)
    for key, aliases in table.items():
        for alias in aliases:
            duplicates[normalize(alias)].add(key)
    return {key: value for key, value in duplicates.items() if len(value) > 1}


# --- Alias table integrity (no warehouse required) -------------------------

def test_alias_tables_cover_the_entire_published_catalogue():
    assert set(INDICATOR_ALIASES) == expected_published_short_names()
    assert set(COUNTRY_ALIASES) == set(AFRICAN_COUNTRIES)
    assert set(POLE_ALIASES) == set(POLES)


def test_only_documented_alias_collisions_are_ambiguous():
    assert _normalised_duplicates(INDICATOR_ALIASES) == {
        "co2": {"co2_emissions_pc", "co2_emissions_total"},
    }
    assert _normalised_duplicates(COUNTRY_ALIASES) == {
        "congo": {"COD", "COG"},
    }
    assert _normalised_duplicates(POLE_ALIASES) == {}


def test_aliases_are_not_empty_and_resolve_to_their_key():
    for key, aliases in INDICATOR_ALIASES.items():
        assert aliases
        assert key == key.lower()
        assert all(normalize(alias) for alias in aliases)
    for key, aliases in COUNTRY_ALIASES.items():
        assert aliases
        assert key == key.upper()


# --- Resolution (small deterministic warehouse) ----------------------------

def test_indicator_resolution_fr_en_and_codes(warehouse):
    cases = {
        "PIB": "gdp",
        "GDP": "gdp",
        GDP_CODE: "gdp",
        "gdp": "gdp",
        "croissance": "gdp_growth",
        "croissance du PIB": "gdp_growth",
        "PIB par habitant": "gdp_per_capita_ppp",
        "inflation": "inflation",
        "chômage": "unemployment",
        "dette": "government_debt",
        "électricité": "electricity_access",
        "Internet": "internet_users",
        "eau": "basic_water_access",
        "alphabétisation": "literacy_rate",
        "espérance de vie": "life_expectancy",
    }
    for query, expected in cases.items():
        resolution = resolve_indicator(warehouse, query)
        assert resolution.status == "matched", query
        assert resolution.best is not None
        assert resolution.best.short_name == expected, query

    ambiguous = resolve_indicator(warehouse, "CO2")
    assert ambiguous.status == "ambiguous"
    assert {item.short_name for item in ambiguous.candidates} == {
        "co2_emissions_pc",
        "co2_emissions_total",
    }

    assert resolve_indicator(warehouse, "not_an_indicator").status == "not_found"
    assert resolve_indicator(warehouse, "").status == "not_found"


def test_country_resolution_is_accent_case_iso_and_alias_tolerant(warehouse):
    for query in (
        "Côte d'Ivoire",
        "Cote d'Ivoire",
        "cote d ivoire",
        "Ivory Coast",
        "CIV",
        "civ",
        "CI",
        "ci",
    ):
        resolution = resolve_country(warehouse, query)
        assert resolution.status == "matched", query
        assert resolution.best is not None
        assert resolution.best.iso3 == "CIV", query

    assert resolve_country(warehouse, "Niger").best.iso3 == "NER"
    assert resolve_country(warehouse, "Nigeria").best.iso3 == "NGA"
    assert resolve_country(warehouse, "Guinée").best.iso3 == "GIN"
    assert resolve_country(warehouse, "Guinée-Bissau").best.iso3 == "GNB"
    assert resolve_country(warehouse, "Guinée équatoriale").best.iso3 == "GNQ"

    congo = resolve_country(warehouse, "Congo")
    assert congo.status == "ambiguous"
    assert {item.iso3 for item in congo.candidates} == {"COG", "COD"}
    assert resolve_country(warehouse, "Congo-Brazzaville").best.iso3 == "COG"
    assert resolve_country(warehouse, "Congo-Kinshasa").best.iso3 == "COD"
    assert resolve_country(warehouse, "RDC").best.iso3 == "COD"

    assert resolve_country(warehouse, "Atlantide").status == "not_found"


def test_free_text_scanning_uses_whole_tokens_and_longest_aliases(warehouse):
    assert [item.short_name for item in find_indicators(
        warehouse, "Quel est le PIB par habitant du Nigeria ?"
    )] == ["gdp_per_capita_ppp"]
    assert [item.short_name for item in find_indicators(
        warehouse, "Compare le PIB et l'inflation au Kenya"
    )] == ["gdp", "inflation"]

    assert [item.iso3 for item in find_countries(
        warehouse, "Compare le Kenya et le Nigeria"
    )] == ["KEN", "NGA"]
    assert [item.iso3 for item in find_countries(
        warehouse, "Niger et Nigeria"
    )] == ["NER", "NGA"]
    congo = find_countries(warehouse, "Congo et Kenya")
    assert {item.iso3 for item in congo} == {"COG", "COD", "KEN"}


def test_resolve_poles_accepts_french_and_english(warehouse):
    assert resolve_poles("Économie") == ["Economy"]
    assert resolve_poles("economie") == ["Economy"]
    assert resolve_poles("Santé") == ["Health"]
    assert resolve_poles("commerce international") == ["Trade"]
    assert resolve_poles("Economy") == ["Economy"]
    assert resolve_poles("inconnu") == []


def test_indicator_metadata_is_derived_from_the_warehouse(warehouse):
    metadata = indicator_metadata(warehouse, "PIB")
    assert metadata is not None
    assert metadata["code"] == GDP_CODE
    assert metadata["short_name"] == "gdp"
    assert metadata["pole"] == "Economy"
    assert metadata["unit"] == "US$"
    assert metadata["source"] == "worldbank"
    assert metadata["years"] == [2020, 2021, 2022]
    assert metadata["first_year"] == 2020
    assert metadata["last_year"] == 2022
    assert metadata["observations"] == 30
    assert metadata["imputed"] == 1
    assert metadata["imputation_rate"] == pytest.approx(0.0333, abs=0.0001)

    catalog = load_catalog(warehouse)
    assert indicator_metadata(warehouse, catalog.indicators_by_short["gdp"]) == metadata
    assert indicator_metadata(warehouse, "CO2") is None
    assert indicator_metadata(warehouse, "not_an_indicator") is None


# --- Agent tools use the semantic layer ------------------------------------

def test_tools_accept_french_aliases_and_iso_codes(warehouse):
    assert agent_tools.list_indicators(warehouse, pole="Économie") == agent_tools.list_indicators(
        warehouse, pole="Economy"
    )

    for args in (
        {"indicator": "PIB", "countries": ["Côte d'Ivoire", "Kenya"]},
        {"indicator": "gdp", "countries": ["CIV", "KEN"]},
        {"indicator": GDP_CODE, "countries": ["ci", "ke"]},
    ):
        result = agent_tools.get_indicator_timeseries(warehouse, **args)
        assert "error" not in result
        assert len(result["series"]) == 2

    profile_alias = agent_tools.get_country_profile(warehouse, "Côte d'Ivoire")
    assert profile_alias == agent_tools.get_country_profile(warehouse, "CIV")
    assert profile_alias["iso3"] == "CIV"

    coverage_alias = agent_tools.get_coverage(warehouse, indicator="PIB", country="Côte d'Ivoire")
    assert coverage_alias == agent_tools.get_coverage(warehouse, indicator="gdp", country="CIV")


def test_tool_errors_expose_candidates_on_ambiguity(warehouse):
    country_error = agent_tools.get_country_profile(warehouse, "Congo")
    assert "ambigu" in country_error["error"]
    assert "COG" in country_error["error"]
    assert "COD" in country_error["error"]

    indicator_error = agent_tools.get_indicator_ranking(warehouse, "CO2", top_n=3)
    assert "ambigu" in indicator_error["error"]
    assert "co2_emissions_pc" in indicator_error["error"]
    assert "co2_emissions_total" in indicator_error["error"]

    assert agent_tools.get_country_profile(warehouse, "Atlantide") == {
        "error": "Pays inconnu : 'Atlantide'"
    }
    assert agent_tools.get_indicator_ranking(warehouse, "not_an_indicator") == {
        "error": "Indicateur inconnu : 'not_an_indicator'"
    }


def test_all_agent_tools_still_run_with_existing_inputs(warehouse, tmp_path, monkeypatch):
    from api import reference_search

    monkeypatch.setattr(
        reference_search,
        "_http_get_json",
        lambda url, timeout: {"query": {"pages": {}}},
    )
    reference_search.clear_reference_cache()
    export_dir = tmp_path / "export"
    export_dir.mkdir()
    (export_dir / "quality_report.json").write_text(
        json.dumps({
            "overall_score": 92,
            "last_run": "2026-01-01",
            "dimensions": {
                "completeness": {"score": 95},
                "validity": {"score": 90},
                "freshness": {"score": 91},
            },
            "imputation": {"rate": 0.04},
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(agent_tools, "DASHBOARD_DATA_DIR", Path(export_dir))

    canonical = {
        "list_indicators": {"pole": "Economy"},
        "list_countries": {"region": "West Africa"},
        "get_indicator_timeseries": {"indicator": "gdp", "countries": ["CIV", "KEN"]},
        "get_indicator_ranking": {"indicator": "gdp", "top_n": 3, "year": 2022},
        "get_projections": {"indicator": "gdp", "countries": ["CIV", "KEN"]},
        "get_country_profile": {"country": "CIV"},
        "compare_countries": {"indicator": "gdp", "countries": ["CIV", "KEN"], "year": 2022},
        "get_data_quality": {},
        "get_indicator_growth": {"indicator": "gdp", "countries": ["CIV", "KEN"]},
        "get_regional_aggregate": {"indicator": "gdp", "year": 2022, "aggregation": "mean"},
        "get_correlation": {"indicator_x": "gdp", "indicator_y": "population", "year": 2022},
        "get_outliers": {"indicator": "gdp", "year": 2022, "threshold": 1.0},
        "get_top_movers": {"indicator": "gdp", "year_from": 2020, "year_to": 2022},
        "get_coverage": {"indicator": "gdp", "country": "CIV"},
        "get_country_intelligence": {"country": "CIV"},
        "make_chart": {"kind": "line", "indicator": "gdp", "countries": ["CIV", "KEN"]},
        "search_documentation": {"query": "comment sont calculées les projections", "top_k": 2},
        "search_reference": {"query": "CEDEAO", "language": "fr", "top_k": 1},
        "run_sql": {"sql": "SELECT COUNT(*) AS n FROM dim_country", "max_rows": 5},
    }
    assert set(canonical) == {schema["function"]["name"] for schema in agent_tools.TOOL_SCHEMAS}
    assert set(canonical) == set(agent_tools._DISPATCH)

    for name, args in canonical.items():
        result = agent_tools.execute_tool(name, args, warehouse)
        assert isinstance(result, dict)
        assert "Échec de l'outil" not in result.get("error", "")
        assert "Outil inconnu" not in result.get("error", "")
        assert "error" not in result or name in {
            "get_correlation",  # needs at least 5 countries with both indicators
        }


def test_alias_inputs_match_canonical_inputs_for_every_tool(warehouse):
    pairs = [
        ("get_indicator_timeseries", {"indicator": "PIB", "countries": ["Côte d'Ivoire"]}, {"indicator": "gdp", "countries": ["CIV"]}),
        ("get_indicator_ranking", {"indicator": "PIB", "top_n": 3, "year": 2022}, {"indicator": "gdp", "top_n": 3, "year": 2022}),
        ("get_projections", {"indicator": "PIB", "countries": ["Côte d'Ivoire"]}, {"indicator": "gdp", "countries": ["CIV"]}),
        ("get_country_profile", {"country": "Côte d'Ivoire"}, {"country": "CIV"}),
        ("compare_countries", {"indicator": "PIB", "countries": ["Côte d'Ivoire", "Kenya"]}, {"indicator": "gdp", "countries": ["CIV", "KEN"]}),
        ("get_indicator_growth", {"indicator": "PIB", "countries": ["Côte d'Ivoire"]}, {"indicator": "gdp", "countries": ["CIV"]}),
        ("get_regional_aggregate", {"indicator": "PIB", "year": 2022}, {"indicator": "gdp", "year": 2022}),
        ("get_correlation", {"indicator_x": "PIB", "indicator_y": "population", "year": 2022}, {"indicator_x": "gdp", "indicator_y": "population", "year": 2022}),
        ("get_outliers", {"indicator": "PIB", "year": 2022}, {"indicator": "gdp", "year": 2022}),
        ("get_top_movers", {"indicator": "PIB", "year_from": 2020, "year_to": 2022}, {"indicator": "gdp", "year_from": 2020, "year_to": 2022}),
        ("get_coverage", {"indicator": "PIB", "country": "Côte d'Ivoire"}, {"indicator": "gdp", "country": "CIV"}),
        ("get_country_intelligence", {"country": "Côte d'Ivoire"}, {"country": "CIV"}),
        ("make_chart", {"kind": "bar", "indicator": "PIB", "year": 2022, "top_n": 3}, {"kind": "bar", "indicator": "gdp", "year": 2022, "top_n": 3}),
        ("list_indicators", {"pole": "Économie"}, {"pole": "Economy"}),
    ]
    for name, alias_args, canonical_args in pairs:
        alias_result = agent_tools.execute_tool(name, alias_args, warehouse)
        canonical_result = agent_tools.execute_tool(name, canonical_args, warehouse)
        assert alias_result == canonical_result, name


# --- Full published catalogue (skipped when the warehouse is not built) ----

requires_warehouse = pytest.mark.skipif(
    not DB_PATH.exists(), reason="data/warehouse.duckdb is not available"
)


@requires_warehouse
def test_full_catalogue_resolution_and_metadata():
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        clear_catalog_cache()
        catalog = load_catalog(conn)
        assert len(catalog.indicators) == 124
        assert len(catalog.countries) == 54

        for indicator in catalog.indicators:
            for query in (indicator.code, indicator.short_name):
                resolution = resolve_indicator(conn, query, catalog)
                assert resolution.status == "matched", (indicator.short_name, query)
                assert resolution.best.short_name == indicator.short_name

            name_resolution = resolve_indicator(conn, indicator.name, catalog)
            assert name_resolution.status == "matched", (indicator.short_name, indicator.name)
            if name_resolution.best.short_name != indicator.short_name:
                # A secondary source shares its official label with a World
                # Bank primary (life expectancy, internet users), or uses a
                # wording that is a primary alias (IMF "Unemployment rate"):
                # the primary wins deterministically.
                assert indicator.source != "worldbank"
                assert name_resolution.best.source == "worldbank"

            metadata = indicator_metadata(conn, indicator.short_name, catalog)
            assert metadata is not None
            assert metadata["code"] == indicator.code
            assert metadata["short_name"] == indicator.short_name

        for country in catalog.countries:
            for query in (country.iso3, country.iso2, country.name):
                resolution = resolve_country(conn, query, catalog)
                assert resolution.status == "matched", (country.iso3, query)
                assert resolution.best.iso3 == country.iso3

        for short_name, aliases in INDICATOR_ALIASES.items():
            for alias in aliases:
                resolution = resolve_indicator(conn, alias, catalog)
                assert short_name in {item.short_name for item in resolution.candidates}, (
                    short_name,
                    alias,
                )

        for iso3, aliases in COUNTRY_ALIASES.items():
            for alias in aliases:
                resolution = resolve_country(conn, alias, catalog)
                assert iso3 in {item.iso3 for item in resolution.candidates}, (iso3, alias)
    finally:
        conn.close()
        clear_catalog_cache()
