"""Tests for the grounded LangGraph copilot."""

import re

import duckdb
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("langgraph")

from fastapi.testclient import TestClient  # noqa: E402

from api.db import get_connection  # noqa: E402
from api.main import app  # noqa: E402
from pipeline.load import create_schema  # noqa: E402


GDP_CODE = "NY.GDP.MKTP.CD"
POP_CODE = "SP.POP.TOTL"


def _seed(db_path) -> None:
    conn = duckdb.connect(str(db_path))
    create_schema(conn)

    for key, iso3, iso2, name, region in [
        (1, "KEN", "KE", "Kenya", "East Africa"),
        (2, "NGA", "NG", "Nigeria", "West Africa"),
        (3, "NER", "NE", "Niger", "West Africa"),
    ]:
        conn.execute(
            """
            INSERT INTO dim_country (
                country_key, iso3_code, iso2_code, country_name, region
            ) VALUES (?, ?, ?, ?, ?)
            """,
            [key, iso3, iso2, name, region],
        )

    for key, code, short, name, unit in [
        (1, GDP_CODE, "gdp", "PIB", "US$"),
        (2, POP_CODE, "population", "Population", "count"),
    ]:
        conn.execute(
            """
            INSERT INTO dim_indicator (
                indicator_key, indicator_code, indicator_name,
                category, unit, short_name
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            [key, code, name, "Economy", unit, short],
        )

    year_keys = {}
    for key, year in [(1, 2022), (2, 2023), (3, 2024)]:
        conn.execute(
            "INSERT INTO dim_date (date_key, year) VALUES (?, ?)",
            [key, year],
        )
        year_keys[year] = key

    for country_key, country_id in [(1, 1), (2, 2), (3, 3)]:
        for indicator_key, base in [(1, 100e9), (2, 50e6)]:
            for year in (2022, 2023, 2024):
                conn.execute(
                    """
                    INSERT INTO fact_indicators (
                        country_key, indicator_key, date_key, value, is_imputed
                    ) VALUES (?, ?, ?, ?, FALSE)
                    """,
                    [
                        country_key,
                        indicator_key,
                        year_keys[year],
                        base * (1 + 0.05 * (year - 2022)) + country_key,
                    ],
                )
    conn.close()


@pytest.fixture
def copilot_client(tmp_path):
    db_path = tmp_path / "warehouse.duckdb"
    _seed(db_path)

    def override():
        connection = duckdb.connect(str(db_path), read_only=True)
        try:
            yield connection
        finally:
            connection.close()

    app.dependency_overrides[get_connection] = override
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def test_copilot_profile_uses_country_intelligence(copilot_client):
    response = copilot_client.post(
        "/v1/copilot/ask",
        json={"question": "Donne-moi le profil du Kenya"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["intent"] == "profile"
    assert "Kenya" in body["answer"]
    assert "country_intelligence" in body["tools_used"]
    assert body["citations"]
    assert body["mode"] == "deterministic"


def test_copilot_indicator_answer(copilot_client):
    response = copilot_client.post(
        "/v1/copilot/ask",
        json={"question": "Quel est le PIB du Nigeria ?"},
    )

    body = response.json()
    assert body["intent"] == "indicator"
    assert "Nigeria" in body["answer"]
    assert "PIB" in body["answer"]


def test_copilot_compare_answer(copilot_client):
    response = copilot_client.post(
        "/v1/copilot/ask",
        json={"question": "Compare le Kenya et le Nigeria"},
    )

    body = response.json()
    assert body["intent"] == "compare"
    assert "Kenya" in body["answer"]
    assert "Nigeria" in body["answer"]


def test_country_matching_does_not_confuse_niger_and_nigeria(copilot_client):
    response = copilot_client.post(
        "/v1/copilot/ask",
        json={"question": "Compare le Kenya et le Nigeria"},
    )

    body = response.json()
    assert re.search(r"\bNiger\b", body["answer"]) is None


def test_copilot_help_when_no_country_or_indicator(copilot_client):
    response = copilot_client.post(
        "/v1/copilot/ask",
        json={"question": "Bonjour, que peux-tu faire ?"},
    )

    body = response.json()
    assert body["intent"] == "help"
    assert "Exemples" in body["answer"]
    assert body["citations"] == []


def test_copilot_rejects_too_short_question(copilot_client):
    response = copilot_client.post(
        "/v1/copilot/ask",
        json={"question": "a"},
    )

    assert response.status_code == 422
