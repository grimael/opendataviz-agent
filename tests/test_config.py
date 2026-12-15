"""Tests for dynamic World Bank extraction dates."""

from datetime import date

import pytest

from pipeline.config import get_wb_date_range
from pipeline.extract import _build_url


def test_date_range_defaults_to_previous_calendar_year(
    monkeypatch,
):
    monkeypatch.delenv("WB_END_YEAR", raising=False)

    assert get_wb_date_range(
        today=date(2027, 1, 1),
    ) == "2000:2026"


def test_date_range_uses_environment_override(
    monkeypatch,
):
    monkeypatch.setenv("WB_END_YEAR", "2024")

    assert get_wb_date_range(
        today=date(2030, 6, 1),
    ) == "2000:2024"


def test_explicit_end_year_has_priority(
    monkeypatch,
):
    monkeypatch.setenv("WB_END_YEAR", "2024")

    assert get_wb_date_range(
        today=date(2030, 6, 1),
        end_year=2028,
    ) == "2000:2028"


def test_date_range_rejects_inverted_window(
    monkeypatch,
):
    monkeypatch.delenv("WB_END_YEAR", raising=False)

    with pytest.raises(ValueError):
        get_wb_date_range(end_year=1999)


def test_build_url_uses_dynamic_range(monkeypatch):
    monkeypatch.setenv("WB_END_YEAR", "2025")

    assert "date=2000:2025" in _build_url(
        "SP.POP.TOTL"
    )


def test_build_url_accepts_explicit_range():
    assert "date=2000:2023" in _build_url(
        "SP.POP.TOTL",
        date_range="2000:2023",
    )
