"""Tests for the ML imputation module — hermetic, uses a throwaway DuckDB file."""

import duckdb
import pytest

from pipeline.load import create_schema
from pipeline.imputation import DataImputer
from pipeline.config import INDICATORS

ECONOMY_CODES = ["NY.GDP.MKTP.CD", "SP.POP.TOTL", "FP.CPI.TOTL.ZG"]


def _seed_warehouse(db_path: str, n_countries: int, n_years: int) -> None:
    """Build a minimal Economy-pole warehouse with predictable gaps.

    Every (country, year, indicator) cell is populated except FP.CPI.TOTL.ZG
    on country index 0, which is left NULL — that's the gap imputation must fill.
    """
    conn = duckdb.connect(db_path)
    create_schema(conn)

    for i in range(n_countries):
        conn.execute(
            "INSERT INTO dim_country (country_key, iso3_code, iso2_code, country_name, region) VALUES (?, ?, ?, ?, ?)",
            [i + 1, f"C{i:02d}", f"C{i}", f"Country {i}", "Test Region"],
        )
    for i, code in enumerate(ECONOMY_CODES):
        conn.execute(
            "INSERT INTO dim_indicator (indicator_key, indicator_code, indicator_name, category, unit, short_name) VALUES (?, ?, ?, ?, ?, ?)",
            [i + 1, code, code, "Economy", "unit", INDICATORS[code]["short"]],
        )
    years = list(range(2000, 2000 + n_years))
    for y in years:
        conn.execute("INSERT INTO dim_date (date_key, year, decade, is_recent) VALUES (?, ?, ?, ?)", [y, y, "2000s", False])

    for ci in range(n_countries):
        for yi, y in enumerate(years):
            for indi, code in enumerate(ECONOMY_CODES):
                is_gap = code == "FP.CPI.TOTL.ZG" and ci == 0
                value = None if is_gap else float(1000 * (ci + 1) + 10 * yi + indi)
                conn.execute(
                    "INSERT INTO fact_indicators (country_key, indicator_key, date_key, value) VALUES (?, ?, ?, ?)",
                    [ci + 1, indi + 1, y, value],
                )
    conn.close()


@pytest.fixture
def seeded_db(tmp_path):
    db_path = str(tmp_path / "test_warehouse.duckdb")
    _seed_warehouse(db_path, n_countries=6, n_years=10)
    return db_path


def test_impute_indicator_fills_gaps_and_flags_them(seeded_db):
    imputer = DataImputer(db_path=seeded_db)
    result = imputer.impute_indicator("FP.CPI.TOTL.ZG", method="knn")

    assert result.total_missing == 10  # 10 years, all gapped for country 0
    assert result.imputed == 10
    assert result.skipped_reason is None

    conn = duckdb.connect(seeded_db, read_only=True)
    row = conn.execute("""
        SELECT COUNT(*) FROM fact_indicators f
        JOIN dim_indicator di ON f.indicator_key = di.indicator_key
        JOIN dim_country dc ON f.country_key = dc.country_key
        WHERE di.indicator_code = 'FP.CPI.TOTL.ZG' AND dc.iso3_code = 'C00'
          AND f.value IS NOT NULL AND f.is_imputed AND f.imputation_method = 'knn'
    """).fetchone()
    assert row[0] == 10
    conn.close()


def test_impute_indicator_never_touches_real_values(seeded_db):
    imputer = DataImputer(db_path=seeded_db)
    imputer.impute_indicator("FP.CPI.TOTL.ZG", method="knn")

    conn = duckdb.connect(seeded_db, read_only=True)
    real_untouched = conn.execute("""
        SELECT COUNT(*) FROM fact_indicators f
        JOIN dim_indicator di ON f.indicator_key = di.indicator_key
        WHERE di.indicator_code = 'NY.GDP.MKTP.CD' AND f.is_imputed
    """).fetchone()[0]
    assert real_untouched == 0
    conn.close()


def test_impute_indicator_no_missing_values_is_a_noop(seeded_db):
    imputer = DataImputer(db_path=seeded_db)
    result = imputer.impute_indicator("NY.GDP.MKTP.CD", method="knn")
    assert result.total_missing == 0
    assert result.imputed == 0
    assert result.skipped_reason == "no missing values"


def test_impute_indicator_skips_when_pole_too_small(tmp_path):
    db_path = str(tmp_path / "tiny_warehouse.duckdb")
    _seed_warehouse(db_path, n_countries=2, n_years=2)  # 4 rows < MIN_ROWS_FOR_IMPUTATION
    imputer = DataImputer(db_path=db_path)
    result = imputer.impute_indicator("FP.CPI.TOTL.ZG", method="knn")

    assert result.total_missing == 2
    assert result.imputed == 0
    assert result.skipped_reason == "not enough rows in pole"


def test_run_all_covers_every_loaded_indicator(seeded_db):
    results = DataImputer(db_path=seeded_db).run_all(method="knn")
    assert {r.indicator_code for r in results} == set(ECONOMY_CODES)


def _seed_secondary(db_path: str) -> None:
    """Add a non-World-Bank indicator (ILOSTAT-style) with interior and trailing holes."""
    conn = duckdb.connect(db_path)
    create_schema(conn)
    conn.execute(
        "INSERT INTO dim_indicator (indicator_key, indicator_code, indicator_name, category, unit, short_name) "
        "VALUES (50, 'ILOSTAT_TEST', 'Test labour rate', 'Economy', '%', 'ilostat_test')"
    )
    for year in range(2000, 2011):
        conn.execute(
            "INSERT OR IGNORE INTO dim_date (date_key, year, decade, is_recent) VALUES (?, ?, ?, ?)",
            [year, year, "2000s", False],
        )
    # Six countries observed 2000-2005 and 2008-2010, with 2006-2007 absent
    # (no row at all) and country C05 stopping in 2004 (trailing gap 2005-2010).
    for ci in range(6):
        for year in list(range(2000, 2006)) + list(range(2008, 2011)):
            if ci == 5 and year > 2004:
                continue
            conn.execute(
                "INSERT INTO fact_indicators (country_key, indicator_key, date_key, value) VALUES (?, 50, ?, ?)",
                [ci + 1, year, float(40 + ci + (year - 2000) * 0.5)],
            )
    conn.close()


def test_secondary_source_indicator_absences_are_imputed(seeded_db):
    _seed_secondary(seeded_db)
    imputer = DataImputer(db_path=seeded_db)
    result = imputer.impute_indicator("ILOSTAT_TEST", method="knn")

    # 5 countries x 2 interior years (2006-2007) + C00..C04 trailing 2 years
    # (none, they run to 2010) + C05 trailing 2005-2010 (6 years).
    assert result.imputed == result.total_missing
    assert result.total_missing == 16
    assert result.skipped_reason is None

    conn = duckdb.connect(seeded_db, read_only=True)
    flags = conn.execute(
        """
        SELECT COUNT(*), COUNT(*) FILTER (WHERE is_imputed AND value IS NOT NULL),
               COUNT(*) FILTER (WHERE NOT is_imputed)
        FROM fact_indicators WHERE indicator_key = 50
        """
    ).fetchone()
    c05 = conn.execute(
        """
        SELECT dd.year, f.value, f.is_imputed
        FROM fact_indicators f JOIN dim_date dd ON f.date_key = dd.date_key
        JOIN dim_country dc ON f.country_key = dc.country_key
        WHERE f.indicator_key = 50 AND dc.iso3_code = 'C05' AND dd.year = 2010
        """
    ).fetchone()
    yoy = conn.execute(
        """
        SELECT COUNT(*) FROM fact_indicators
        WHERE indicator_key = 50 AND date_key = 2006 AND yoy_change IS NOT NULL
        """
    ).fetchone()[0]
    conn.close()
    assert flags[1] == 16
    assert flags[0] == flags[2] + flags[1]
    assert c05 is not None and c05[1] is not None and c05[2] is True
    assert yoy > 0


def test_absent_rows_outside_active_window_are_not_fabricated(seeded_db, tmp_path):
    _seed_secondary(seeded_db)
    imputer = DataImputer(db_path=seeded_db)
    imputer.impute_indicator("ILOSTAT_TEST", method="knn")

    conn = duckdb.connect(seeded_db, read_only=True)
    # Years before a country's first observation (e.g. 1999 for C00) are absent.
    early = conn.execute(
        "SELECT COUNT(*) FROM fact_indicators WHERE indicator_key = 50 AND date_key < 2000"
    ).fetchone()[0]
    # Years after the indicator's latest observed year (2010) are not invented.
    late = conn.execute(
        "SELECT COUNT(*) FROM fact_indicators WHERE indicator_key = 50 AND date_key > 2010"
    ).fetchone()[0]
    conn.close()
    assert early == 0
    assert late == 0


def test_imputation_rerun_is_idempotent(seeded_db):
    imputer = DataImputer(db_path=seeded_db)
    first = imputer.impute_indicator("FP.CPI.TOTL.ZG", method="knn")
    second = imputer.impute_indicator("FP.CPI.TOTL.ZG", method="knn")
    assert first.imputed == 10
    assert second.total_missing == 0
    assert second.imputed == 0
