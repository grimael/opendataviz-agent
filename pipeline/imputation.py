"""ML-based imputation for missing values in fact_indicators.

Strategy: missing values are filled using multivariate imputation
(KNNImputer / IterativeImputer from scikit-learn) rather than indicator-by-
indicator interpolation. For a given indicator, all other indicators in the
same pole are pivoted into a wide (country, year) x indicator matrix and used
as correlated context features — e.g. under-5 mortality is imputed using health
expenditure, physicians density, immunization rates, etc. from the same
country-year.

Coverage: every indicator present in dim_indicator is imputed, whether it
comes from the World Bank (WDI) or from a secondary source (IMF, UNICEF, WHO,
ILOSTAT, UNESCO, FAOSTAT, ITU, Comtrade, AfDB). A cell is considered missing
when:

* it is an explicit NULL row returned by the source (the source declares the
  country-year as expected but unreported), or
* it has no row at all inside the country's active window, i.e. between the
  country's first observed value and the indicator's latest observed year
  (interior holes and trailing gaps).

Synthetic rows created for the second case are always imputed cells, flagged
is_imputed=TRUE, so observed data is never invented silently.

Real observed values are never modified: only cells whose value is NULL or
absent get written, and each imputed cell is flagged with is_imputed=TRUE and
the method used, so consumers (quality checks, API, dashboard) can always
distinguish observed from inferred data.
"""

import logging
import warnings
from collections import defaultdict
from dataclasses import dataclass

import duckdb
import numpy as np
import pandas as pd
from sklearn.experimental import enable_iterative_imputer  # noqa: F401  (registers IterativeImputer)
from sklearn.impute import IterativeImputer, KNNImputer
from sklearn.preprocessing import StandardScaler

from .config import DB_PATH, POLES
from .load import create_schema

logger = logging.getLogger(__name__)

# A pole needs at least this many (country, year) rows before we trust a
# multivariate model fit on it; below this, we skip rather than fabricate.
MIN_ROWS_FOR_IMPUTATION = 15

METHOD_SUFFIX_TIME_INTERP = "time_interp"
METHOD_SUFFIX_MEAN_FALLBACK = "mean_fallback"


@dataclass
class ImputationResult:
    indicator_code: str
    short_name: str
    method: str
    total_missing: int
    imputed: int
    skipped_reason: str | None = None


class DataImputer:
    """Fills gaps in fact_indicators with multivariate ML imputation, per pole."""

    def __init__(self, db_path: str = str(DB_PATH)):
        self.db_path = db_path

    def _connect(self) -> duckdb.DuckDBPyConnection:
        conn = duckdb.connect(self.db_path)
        create_schema(conn)  # idempotent: ensures is_imputed/imputation_method exist
        return conn

    @staticmethod
    def _indicator_meta(
        conn: duckdb.DuckDBPyConnection, indicator_code: str
    ) -> tuple[int, str, str]:
        """Return (indicator_key, short_name, pole) from the warehouse catalogue."""
        row = conn.execute(
            """
            SELECT indicator_key, short_name, category
            FROM dim_indicator
            WHERE indicator_code = ?
            """,
            [indicator_code],
        ).fetchone()
        if row is None:
            raise ValueError(f"Indicator not loaded: {indicator_code}")
        return int(row[0]), str(row[1]), str(row[2])

    def _load_pole_matrix(
        self,
        conn: duckdb.DuckDBPyConnection,
        pole: str,
        extra_keys: list[tuple[str, int]] | None = None,
    ) -> pd.DataFrame:
        """Wide matrix: index=(country_iso3, year), columns=indicator short_name.

        ``extra_keys`` adds (iso3, year) rows that have no stored fact yet for
        any indicator of the pole, so cells absent from the warehouse can be
        imputed alongside the explicit NULL rows.
        """
        rows = conn.execute(
            """
            SELECT dc.iso3_code, dd.year, di.short_name, f.value
            FROM fact_indicators f
            JOIN dim_country dc ON f.country_key = dc.country_key
            JOIN dim_indicator di ON f.indicator_key = di.indicator_key
            JOIN dim_date dd ON f.date_key = dd.date_key
            WHERE di.category = ?
            """,
            [pole],
        ).fetchdf()
        # dropna=False matters: pandas' default silently drops (country, year)
        # rows that end up all-NaN across every indicator in the pole (e.g.
        # Somalia/South Sudan in years with zero reported data at all) — keeping
        # them lets the fallback below handle them explicitly.
        wide = rows.pivot_table(
            index=["iso3_code", "year"],
            columns="short_name",
            values="value",
            aggfunc="first",
            dropna=False,
        )
        if extra_keys:
            extra_index = pd.MultiIndex.from_tuples(
                sorted(set(extra_keys)), names=["iso3_code", "year"]
            )
            wide = wide.reindex(wide.index.union(extra_index))
        return wide

    def _observed_pairs(
        self, conn: duckdb.DuckDBPyConnection, indicator_key: int
    ) -> list[tuple[str, int]]:
        """(iso3, year) pairs with a real observed (non-imputed, non-null) value."""
        return conn.execute(
            """
            SELECT dc.iso3_code, dd.year
            FROM fact_indicators f
            JOIN dim_country dc ON f.country_key = dc.country_key
            JOIN dim_date dd ON f.date_key = dd.date_key
            WHERE f.indicator_key = ?
              AND f.value IS NOT NULL
              AND COALESCE(f.is_imputed, FALSE) = FALSE
            ORDER BY dc.iso3_code, dd.year
            """,
            [indicator_key],
        ).fetchall()

    def _observed_series(
        self, conn: duckdb.DuckDBPyConnection, indicator_key: int
    ) -> dict[str, tuple[list[int], list[float]]]:
        """Observed (year, value) series per country, used for time fallback."""
        rows = conn.execute(
            """
            SELECT dc.iso3_code, dd.year, f.value
            FROM fact_indicators f
            JOIN dim_country dc ON f.country_key = dc.country_key
            JOIN dim_date dd ON f.date_key = dd.date_key
            WHERE f.indicator_key = ?
              AND f.value IS NOT NULL
              AND COALESCE(f.is_imputed, FALSE) = FALSE
            ORDER BY dc.iso3_code, dd.year
            """,
            [indicator_key],
        ).fetchall()
        series: dict[str, tuple[list[int], list[float]]] = defaultdict(lambda: ([], []))
        for iso3, year, value in rows:
            series[iso3][0].append(int(year))
            series[iso3][1].append(float(value))
        return dict(series)

    def _missing_keys(
        self, conn: duckdb.DuckDBPyConnection, indicator_key: int
    ) -> list[tuple[str, int]]:
        """(iso3, year) cells that need an imputed value for this indicator.

        Includes both explicit NULL rows and absent (country, year) cells inside
        the active window [country's first observation, indicator's latest
        observed year]. Cells that already hold a non-null value (observed or
        previously imputed) are excluded, which keeps reruns idempotent.
        """
        observed = self._observed_pairs(conn, indicator_key)
        if not observed:
            return []

        filled = {
            (iso3, int(year))
            for iso3, year in conn.execute(
                """
                SELECT dc.iso3_code, dd.year
                FROM fact_indicators f
                JOIN dim_country dc ON f.country_key = dc.country_key
                JOIN dim_date dd ON f.date_key = dd.date_key
                WHERE f.indicator_key = ? AND f.value IS NOT NULL
                """,
                [indicator_key],
            ).fetchall()
        }
        null_rows = {
            (iso3, int(year))
            for iso3, year in conn.execute(
                """
                SELECT dc.iso3_code, dd.year
                FROM fact_indicators f
                JOIN dim_country dc ON f.country_key = dc.country_key
                JOIN dim_date dd ON f.date_key = dd.date_key
                WHERE f.indicator_key = ? AND f.value IS NULL
                """,
                [indicator_key],
            ).fetchall()
        }

        missing: set[tuple[str, int]] = set(null_rows)
        global_max_year = max(int(year) for _, year in observed)
        first_year_by_country: dict[str, int] = {}
        for iso3, year in observed:
            first_year_by_country[iso3] = min(
                first_year_by_country.get(iso3, int(year)), int(year)
            )
        for iso3, first_year in first_year_by_country.items():
            for year in range(first_year, global_max_year + 1):
                if (iso3, year) not in filled:
                    missing.add((iso3, year))
        return sorted(missing)

    def _build_imputer(self, method: str):
        if method == "knn":
            return KNNImputer(n_neighbors=5, weights="distance")
        if method == "iterative":
            return IterativeImputer(random_state=42, max_iter=15)
        raise ValueError(f"Unknown imputation method: {method!r} (expected 'knn' or 'iterative')")

    def impute_indicator(self, indicator_code: str, method: str = "knn") -> ImputationResult:
        """Impute missing values for one indicator, using its pole as context."""
        conn = self._connect()
        try:
            indicator_key, short, pole = self._indicator_meta(conn, indicator_code)
            missing_keys = self._missing_keys(conn, indicator_key)
            total_missing = len(missing_keys)

            if total_missing == 0:
                return ImputationResult(indicator_code, short, method, 0, 0, "no missing values")

            observed_series = self._observed_series(conn, indicator_key)
            if not observed_series:
                return ImputationResult(
                    indicator_code, short, method, total_missing, 0, "no observed values to learn from"
                )

            wide = self._load_pole_matrix(conn, pole, extra_keys=missing_keys)
            if len(wide) < MIN_ROWS_FOR_IMPUTATION:
                return ImputationResult(indicator_code, short, method, total_missing, 0, "not enough rows in pole")
            if short not in wide.columns:
                return ImputationResult(
                    indicator_code, short, method, total_missing, 0, "indicator not in pole matrix"
                )

            values = wide.to_numpy(dtype=float)
            scaler = StandardScaler()
            scaled = scaler.fit_transform(values)  # NaNs are preserved through scaling

            imputer = self._build_imputer(method)
            imputed_scaled = imputer.fit_transform(scaled)

            # KNN/Iterative can still leave a cell as NaN when its entire row has
            # no observed feature in the pole to compute neighbors/regressors from
            # (e.g. a country-year with zero data at all in that pole). Two
            # explicit fallbacks, in order:
            #   1. linear time interpolation on the indicator's own observed
            #      series for that country (tagged *_time_interp);
            #   2. column mean for countries that never observed the indicator
            #      (tagged *_mean_fallback).
            fallback_mask = np.isnan(imputed_scaled)
            if fallback_mask.any():
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", RuntimeWarning)
                    column_means = np.nanmean(imputed_scaled, axis=0)
                column_means = np.where(np.isnan(column_means), 0.0, column_means)
                fallback_rows, fallback_cols = np.where(fallback_mask)
                imputed_scaled[fallback_rows, fallback_cols] = column_means[fallback_cols]

            imputed = scaler.inverse_transform(imputed_scaled)
            result_df = pd.DataFrame(imputed, index=wide.index, columns=wide.columns)
            method_df = pd.DataFrame(
                np.where(fallback_mask, f"{method}_{METHOD_SUFFIX_MEAN_FALLBACK}", method),
                index=wide.index,
                columns=wide.columns,
            )

            target_col = wide.columns.get_loc(short)
            fallback_positions = np.flatnonzero(fallback_mask[:, target_col])
            for row_pos in fallback_positions:
                iso3, year = wide.index[row_pos]
                series_years, series_values = observed_series.get(iso3, ([], []))
                if series_years:
                    result_df.iat[row_pos, target_col] = float(
                        np.interp(float(year), series_years, series_values)
                    )
                    method_df.iat[row_pos, target_col] = f"{method}_{METHOD_SUFFIX_TIME_INTERP}"

            row_mask = result_df.index.isin(missing_keys)
            to_write_values = result_df.loc[row_mask, short]
            to_write_methods = method_df.loc[row_mask, short]

            written = self._write_back(conn, indicator_key, to_write_values, to_write_methods)
            return ImputationResult(indicator_code, short, method, total_missing, written)
        finally:
            conn.close()

    def _write_back(
        self,
        conn: duckdb.DuckDBPyConnection,
        indicator_key: int,
        values: pd.Series,
        methods: pd.Series,
    ) -> int:
        """Persist imputed cells: update explicit NULL rows, insert absent ones."""
        country_keys = dict(
            conn.execute("SELECT iso3_code, country_key FROM dim_country").fetchall()
        )
        existing_null = {
            (int(country_key), int(date_key))
            for country_key, date_key in conn.execute(
                "SELECT country_key, date_key FROM fact_indicators WHERE indicator_key = ? AND value IS NULL",
                [indicator_key],
            ).fetchall()
        }
        known_dates = {
            int(row[0]) for row in conn.execute("SELECT date_key FROM dim_date").fetchall()
        }

        updates: list[list[object]] = []
        inserts: list[list[object]] = []
        missing_dates: set[int] = set()
        for key, value in values.items():
            if value is None or (isinstance(value, (float, np.floating)) and np.isnan(value)):
                continue
            iso3, year = key
            country_key = country_keys.get(iso3)
            if country_key is None:
                continue
            year = int(year)
            cell_method = str(methods.loc[key])
            rounded = round(float(value), 4)
            if (country_key, year) in existing_null:
                updates.append([rounded, cell_method, indicator_key, year, country_key])
            else:
                if year not in known_dates:
                    missing_dates.add(year)
                inserts.append([country_key, indicator_key, year, rounded, cell_method])

        for year in sorted(missing_dates):
            conn.execute(
                "INSERT OR IGNORE INTO dim_date (date_key, year, decade, is_recent) VALUES (?, ?, ?, ?)",
                [year, year, f"{(year // 10) * 10}s", year >= 2020],
            )

        if updates:
            conn.executemany(
                """
                UPDATE fact_indicators
                SET value = ?, is_imputed = TRUE, imputation_method = ?
                WHERE indicator_key = ? AND date_key = ? AND country_key = ?
                  AND value IS NULL
                """,
                updates,
            )
        if inserts:
            conn.executemany(
                """
                INSERT INTO fact_indicators
                    (country_key, indicator_key, date_key, value, yoy_change, is_imputed, imputation_method)
                VALUES (?, ?, ?, ?, NULL, TRUE, ?)
                """,
                inserts,
            )

        written = len(updates) + len(inserts)
        if written:
            self._refresh_yoy(conn, indicator_key)
        return written

    @staticmethod
    def _refresh_yoy(conn: duckdb.DuckDBPyConnection, indicator_key: int) -> None:
        """Recompute year-over-year change on the completed series."""
        conn.execute(
            "UPDATE fact_indicators SET yoy_change = NULL WHERE indicator_key = ?",
            [indicator_key],
        )
        conn.execute(
            """
            UPDATE fact_indicators f
            SET yoy_change = ROUND((f.value - p.value) / ABS(p.value) * 100, 2)
            FROM fact_indicators p
            WHERE p.indicator_key = f.indicator_key
              AND p.country_key = f.country_key
              AND p.date_key = f.date_key - 1
              AND f.indicator_key = ?
              AND f.value IS NOT NULL
              AND p.value IS NOT NULL
              AND p.value <> 0
            """,
            [indicator_key],
        )

    def run_all(
        self,
        method: str = "knn",
        codes: list[str] | None = None,
    ) -> list[ImputationResult]:
        """Run imputation for every indicator loaded in the warehouse.

        Covers World Bank indicators as well as every secondary source synced
        into dim_indicator (IMF, UNICEF, WHO, ILOSTAT, UNESCO, FAOSTAT, ITU,
        Comtrade, AfDB). ``codes`` limits the run to a subset.
        """
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT DISTINCT di.indicator_code, di.category
                FROM dim_indicator di
                JOIN fact_indicators f ON f.indicator_key = di.indicator_key
                WHERE f.value IS NOT NULL
                ORDER BY di.category, di.indicator_code
                """
            ).fetchall()
        finally:
            conn.close()

        selected = set(codes) if codes is not None else None
        pole_order = {pole: index for index, pole in enumerate(POLES)}
        ordered = sorted(
            rows,
            key=lambda row: (pole_order.get(row[1], len(pole_order)), row[0]),
        )

        results = []
        for code, _pole in ordered:
            if selected is not None and code not in selected:
                continue
            res = self.impute_indicator(code, method=method)
            results.append(res)
            if res.skipped_reason:
                logger.info(f"{_pole}/{res.short_name}: skipped ({res.skipped_reason})")
            else:
                logger.info(
                    f"{_pole}/{res.short_name}: imputed {res.imputed}/{res.total_missing} missing values ({method})"
                )
        total_imputed = sum(r.imputed for r in results)
        total_missing = sum(r.total_missing for r in results)
        logger.info(f"Imputation complete: {total_imputed}/{total_missing} missing values filled")
        return results


def run_imputation(method: str = "knn") -> list[ImputationResult]:
    """Convenience entry point used by the CLI."""
    return DataImputer().run_all(method=method)
