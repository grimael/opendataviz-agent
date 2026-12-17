"""Deterministic multi-model forecasts for annual indicator series."""

import logging
from dataclasses import dataclass
from time import monotonic

import duckdb
import numpy as np
import pandas as pd

from .config import DB_PATH, DQ_THRESHOLDS
from .load import create_schema

logger = logging.getLogger(__name__)

PROJECTION_HORIZON = 5
MIN_HISTORY_YEARS = 8
MIN_RELIABLE_HISTORY = 10
BACKTEST_FOLDS = 3
MAX_PUBLISHABLE_LAG = 3
MAX_RELIABLE_LAG = 2
MAX_RELIABLE_MASE = 0.95
DAMPING_FACTOR = 0.9
Z_80 = 1.2816
Z_95 = 1.96
MIN_SIGMA = 1e-9

# A forecast may not leave a factor-3 envelope around the last real
# observation without losing both plausibility and reliability.
MAX_PLAUSIBLE_RATIO = 3.0
MIN_PLAUSIBLE_RATIO = 1.0 / MAX_PLAUSIBLE_RATIO

MODEL_NAMES = (
    "naive",
    "drift",
    "linear",
    "damped_linear",
)
TIE_BREAK_ORDER = (
    "naive",
    "linear",
    "damped_linear",
    "drift",
)


class NonFiniteForecastError(ValueError):
    """Raised internally when a model produces a non-finite value."""

    def __init__(self, target_year: int | float):
        self.target_year = int(target_year)
        super().__init__(
            f"Non-finite forecast for year {self.target_year}"
        )


@dataclass
class ProjectionResult:
    indicator_code: str
    short_name: str
    countries_projected: int
    countries_skipped: int
    countries_unreliable: int
    countries_implausible: int
    method: str


class Projector:
    """Forecast annual series using deterministic rolling-origin selection."""

    def __init__(
        self,
        db_path: str = str(DB_PATH),
        horizon: int = PROJECTION_HORIZON,
    ):
        self.db_path = db_path
        self.horizon = horizon

    def _connect(self) -> duckdb.DuckDBPyConnection:
        """Open the warehouse and apply additive schema migrations."""
        conn = duckdb.connect(self.db_path)
        create_schema(conn)
        return conn

    def _country_series(
        self,
        conn: duckdb.DuckDBPyConnection,
        indicator_code: str,
    ) -> pd.DataFrame:
        """Return observed, non-imputed series for one indicator."""
        return conn.execute(
            """
            SELECT
                dc.iso3_code,
                dc.country_key,
                dd.year,
                f.value
            FROM fact_indicators f
            JOIN dim_country dc
                ON f.country_key = dc.country_key
            JOIN dim_indicator di
                ON f.indicator_key = di.indicator_key
            JOIN dim_date dd
                ON f.date_key = dd.date_key
            WHERE di.indicator_code = ?
                AND f.value IS NOT NULL
                AND COALESCE(f.is_imputed, FALSE) = FALSE
            ORDER BY dc.iso3_code, dd.year
            """,
            [indicator_code],
        ).fetchdf()

    @staticmethod
    def _linear_components(
        years: np.ndarray,
        values: np.ndarray,
    ) -> tuple[float, float, float]:
        """Return centered OLS level, slope, and year center."""
        center = float(np.mean(years))
        x = years - center
        denominator = float(np.dot(x, x))
        level = float(np.mean(values))
        if denominator <= 0.0:
            return level, 0.0, center

        slope = float(
            np.dot(x, values - level) / denominator
        )
        return level, slope, center

    @staticmethod
    def _ensure_finite_predictions(
        predictions: np.ndarray,
        target_years: np.ndarray,
    ) -> np.ndarray:
        """Reject non-finite predictions before publication."""
        predictions = np.asarray(predictions, dtype=float)
        target_years = np.asarray(target_years, dtype=float)

        if predictions.shape != target_years.shape:
            raise ValueError(
                "Prediction and target-year shapes differ"
            )

        invalid = np.flatnonzero(~np.isfinite(predictions))
        if invalid.size:
            raise NonFiniteForecastError(
                target_years[int(invalid[0])]
            )
        return predictions

    @classmethod
    def _predict_model(
        cls,
        method: str,
        years: np.ndarray,
        values: np.ndarray,
        target_years: np.ndarray,
    ) -> np.ndarray:
        """Predict target years with one supported model."""
        if method not in MODEL_NAMES:
            raise ValueError(f"Unknown projection method: {method!r}")
        if len(years) == 0:
            raise ValueError("Cannot forecast an empty series")

        years = np.asarray(years, dtype=float)
        values = np.asarray(values, dtype=float)
        target_years = np.asarray(target_years, dtype=float)
        last_year = float(years[-1])
        last_value = float(values[-1])

        with np.errstate(
            over="ignore",
            invalid="ignore",
            divide="ignore",
        ):
            if method == "naive":
                predictions = np.full(
                    len(target_years),
                    last_value,
                    dtype=float,
                )
            elif method == "drift":
                elapsed = float(years[-1] - years[0])
                slope = (
                    float(values[-1] - values[0]) / elapsed
                    if elapsed > 0.0
                    else 0.0
                )
                predictions = last_value + slope * (
                    target_years - last_year
                )
            else:
                level, slope, center = cls._linear_components(
                    years,
                    values,
                )
                if method == "linear":
                    predictions = (
                        level + slope * (target_years - center)
                    )
                else:
                    steps = np.maximum(
                        target_years - last_year,
                        0.0,
                    )
                    damped_steps = (
                        DAMPING_FACTOR
                        * (
                            1.0
                            - np.power(DAMPING_FACTOR, steps)
                        )
                        / (1.0 - DAMPING_FACTOR)
                    )
                    predictions = (
                        last_value + slope * damped_steps
                    )

        return cls._ensure_finite_predictions(
            predictions,
            target_years,
        )

    @classmethod
    def _backtest(
        cls,
        years: np.ndarray,
        values: np.ndarray,
    ) -> dict[str, np.ndarray]:
        """Return signed rolling-origin errors for every model."""
        folds = min(BACKTEST_FOLDS, len(values) - 1)
        first_test_index = len(values) - folds
        errors: dict[str, list[float]] = {
            method: [] for method in MODEL_NAMES
        }

        for test_index in range(first_test_index, len(values)):
            train_years = years[:test_index]
            train_values = values[:test_index]
            target = np.asarray(
                [years[test_index]],
                dtype=float,
            )
            actual = float(values[test_index])

            for method in MODEL_NAMES:
                predicted = cls._predict_model(
                    method,
                    train_years,
                    train_values,
                    target,
                )[0]
                with np.errstate(
                    over="ignore",
                    invalid="ignore",
                ):
                    error = actual - float(predicted)
                if not np.isfinite(error):
                    raise NonFiniteForecastError(target[0])
                errors[method].append(error)

        return {
            method: np.asarray(method_errors, dtype=float)
            for method, method_errors in errors.items()
        }

    @staticmethod
    def _select_model(
        errors: dict[str, np.ndarray],
        values: np.ndarray,
    ) -> str:
        """Select the lowest-MAE model with deterministic tie-breaking."""
        maes: dict[str, float] = {}
        for method, method_errors in errors.items():
            with np.errstate(over="ignore", invalid="ignore"):
                mae = float(np.mean(np.abs(method_errors)))
            if not np.isfinite(mae):
                raise ValueError(
                    f"Non-finite backtest MAE for {method}"
                )
            maes[method] = mae

        best_mae = min(maes.values())
        scale = max(1.0, float(np.mean(np.abs(values))))
        tie_tolerance = scale * 1e-10

        tied = {
            method
            for method, mae in maes.items()
            if mae <= best_mae + tie_tolerance
        }
        return next(
            method
            for method in TIE_BREAK_ORDER
            if method in tied
        )

    @staticmethod
    def _mase(
        selected_errors: np.ndarray,
        naive_errors: np.ndarray,
        values: np.ndarray,
    ) -> float | None:
        """Return rolling-origin MAE ratio vs naive (MASE-style, not the canonical MASE)."""
        with np.errstate(over="ignore", invalid="ignore"):
            selected_mae = float(
                np.mean(np.abs(selected_errors))
            )
            naive_mae = float(
                np.mean(np.abs(naive_errors))
            )

        if not np.isfinite(selected_mae):
            raise ValueError("Non-finite selected-model MAE")
        if not np.isfinite(naive_mae):
            raise ValueError("Non-finite naive MAE")

        tolerance = (
            max(1.0, float(np.mean(np.abs(values))))
            * 1e-12
        )

        if (
            naive_mae <= tolerance
            and selected_mae <= tolerance
        ):
            return 0.0
        if naive_mae <= tolerance:
            return None

        mase = selected_mae / naive_mae
        if not np.isfinite(mase):
            raise ValueError("Non-finite MASE-style ratio")
        return float(mase)

    @staticmethod
    def _error_sigma(errors: np.ndarray) -> float:
        """Estimate forecast-error spread from backtest residuals."""
        if len(errors) >= 2:
            with np.errstate(over="ignore", invalid="ignore"):
                sigma = float(np.std(errors, ddof=1))
        elif len(errors) == 1:
            sigma = abs(float(errors[0]))
        else:
            sigma = 0.0

        if not np.isfinite(sigma):
            raise ValueError(
                "Non-finite backtest error spread"
            )
        return max(sigma, MIN_SIGMA)

    @staticmethod
    def _is_series_plausible(
        observed_values: np.ndarray,
        predicted_values: np.ndarray,
    ) -> bool:
        """Return whether every horizon point stays in a factor-3 envelope.

        The ratio is signed: a forecast that crosses zero relative to a
        negative last observation is implausible even when its absolute
        ratio would look acceptable. Every point in the forecast horizon
        is checked.

        The zero-last-observation branch compares the absolute forecast
        to the observed amplitude (max absolute history). It is
        defensive: the current deterministic models are anchored on the
        last value, so this branch is not expected to fire on real data.
        """
        observed_values = np.asarray(observed_values, dtype=float)
        predicted_values = np.asarray(predicted_values, dtype=float)

        if observed_values.size == 0 or predicted_values.size == 0:
            return True

        last_observed = float(observed_values[-1])

        if last_observed == 0.0:
            scale = float(np.max(np.abs(observed_values)))
            limit = MAX_PLAUSIBLE_RATIO * scale
            return bool(
                np.all(np.abs(predicted_values) <= limit)
            )

        if last_observed > 0.0:
            lower = (
                last_observed
                * MIN_PLAUSIBLE_RATIO
            )
            upper = (
                last_observed
                * MAX_PLAUSIBLE_RATIO
            )
        else:
            # Multiplying by 3 makes a negative bound more negative.
            lower = (
                last_observed
                * MAX_PLAUSIBLE_RATIO
            )
            upper = (
                last_observed
                * MIN_PLAUSIBLE_RATIO
            )

        return bool(
            np.all(
                (predicted_values >= lower)
                & (predicted_values <= upper)
            )
        )

    def project_indicator(
        self,
        indicator_code: str,
        method: str = "auto",
    ) -> ProjectionResult:
        """Replace projections for one indicator transactionally."""
        if method != "auto" and method not in MODEL_NAMES:
            raise ValueError(f"Unknown projection method: {method!r}")

        meta = {"short": indicator_code}
        threshold = DQ_THRESHOLDS.get(indicator_code)

        conn = self._connect()
        try:
            indicator_row = conn.execute(
                """
                SELECT indicator_key, short_name
                FROM dim_indicator
                WHERE indicator_code = ?
                """,
                [indicator_code],
            ).fetchone()
            if indicator_row is None:
                raise ValueError(
                    f"Indicator not loaded: {indicator_code}"
                )
            indicator_key = int(indicator_row[0])
            meta = {"short": indicator_row[1] or indicator_code}

            warehouse_row = conn.execute(
                "SELECT MAX(year) FROM dim_date"
            ).fetchone()
            if warehouse_row is None or warehouse_row[0] is None:
                raise ValueError("dim_date is empty")

            warehouse_base_year = int(warehouse_row[0])
            data = self._country_series(
                conn,
                indicator_code,
            )

            projected = 0
            skipped = 0
            unreliable = 0
            implausible = 0
            rows_to_insert: list[list[object]] = []

            for iso3, group in data.groupby(
                "iso3_code",
                sort=True,
            ):
                failure_year = warehouse_base_year

                try:
                    group = group.sort_values("year")
                    n_history = len(group)
                    if n_history < MIN_HISTORY_YEARS:
                        skipped += 1
                        continue

                    years = group["year"].to_numpy(dtype=float)
                    values = group["value"].to_numpy(dtype=float)
                    failure_year = int(years[-1])

                    invalid_history = np.flatnonzero(
                        ~np.isfinite(values)
                    )
                    if invalid_history.size:
                        raise NonFiniteForecastError(
                            years[int(invalid_history[0])]
                        )

                    base_year = int(years[-1])
                    if (
                        base_year
                        < warehouse_base_year
                        - MAX_PUBLISHABLE_LAG
                    ):
                        skipped += 1
                        continue

                    # Anchor the horizon on the series' own last observed year
                    # (not on the warehouse's max year, which can be a forecast
                    # year from another source): a series observed through 2025
                    # must project 2026..2030, never jump straight to 2027+ and
                    # leave a hole right after its last point.
                    target_years = np.arange(
                        base_year + 1,
                        base_year + self.horizon + 1,
                        dtype=float,
                    )

                    errors = self._backtest(years, values)
                    selected_method = (
                        self._select_model(errors, values)
                        if method == "auto"
                        else method
                    )
                    selected_errors = errors[selected_method]
                    n_backtest = len(selected_errors)
                    mase = self._mase(
                        selected_errors,
                        errors["naive"],
                        values,
                    )
                    sigma = self._error_sigma(
                        selected_errors
                    )
                    raw_predictions = self._predict_model(
                        selected_method,
                        years,
                        values,
                        target_years,
                    )

                    series_reliable = (
                        n_history >= MIN_RELIABLE_HISTORY
                        and n_backtest >= 2
                        and mase is not None
                        and mase <= MAX_RELIABLE_MASE
                        and base_year
                        >= warehouse_base_year
                        - MAX_RELIABLE_LAG
                    )
                    series_plausible = self._is_series_plausible(
                        values,
                        raw_predictions,
                    )

                    country_key = int(
                        group["country_key"].iloc[0]
                    )
                    country_rows: list[list[object]] = []
                    country_has_unreliable_row = False

                    for target_year, raw_prediction in zip(
                        target_years,
                        raw_predictions,
                    ):
                        failure_year = int(target_year)
                        point = float(raw_prediction)
                        was_clipped = False

                        if threshold is not None:
                            lower_limit = float(
                                threshold["min"]
                            )
                            upper_limit = float(
                                threshold["max"]
                            )
                            was_clipped = (
                                point < lower_limit
                                or point > upper_limit
                            )
                            point = float(
                                np.clip(
                                    point,
                                    lower_limit,
                                    upper_limit,
                                )
                            )

                        forecast_horizon = max(
                            int(target_year) - base_year,
                            1,
                        )
                        with np.errstate(
                            over="ignore",
                            invalid="ignore",
                        ):
                            spread = (
                                sigma
                                * np.sqrt(forecast_horizon)
                            )
                            lower_80 = point - Z_80 * spread
                            upper_80 = point + Z_80 * spread
                            lower_95 = point - Z_95 * spread
                            upper_95 = point + Z_95 * spread

                        interval_values = np.asarray(
                            [
                                point,
                                lower_80,
                                upper_80,
                                lower_95,
                                upper_95,
                            ],
                            dtype=float,
                        )
                        if not np.all(
                            np.isfinite(interval_values)
                        ):
                            raise NonFiniteForecastError(
                                target_year
                            )

                        row_reliable = bool(
                            series_reliable
                            and series_plausible
                            and not was_clipped
                        )
                        country_has_unreliable_row |= (
                            not row_reliable
                        )

                        # Intervals deliberately stay centered on the
                        # clipped point and may exceed DQ bounds.
                        country_rows.append([
                            country_key,
                            indicator_key,
                            int(target_year),
                            round(point, 4),
                            selected_method,
                            None,
                            round(float(lower_80), 4),
                            round(float(upper_80), 4),
                            round(float(lower_95), 4),
                            round(float(upper_95), 4),
                            (
                                float(mase)
                                if mase is not None
                                else None
                            ),
                            n_backtest,
                            row_reliable,
                            series_plausible,
                            was_clipped,
                            base_year,
                        ])

                    rows_to_insert.extend(country_rows)
                    projected += 1
                    if country_has_unreliable_row:
                        unreliable += 1
                    if not series_plausible:
                        implausible += 1

                except Exception as exc:
                    skipped += 1
                    logged_year = getattr(
                        exc,
                        "target_year",
                        failure_year,
                    )
                    logger.exception(
                        "Skipping projection series "
                        "indicator=%s country=%s year=%s: %s",
                        indicator_code,
                        iso3,
                        logged_year,
                        exc,
                    )
                    continue

            conn.execute("BEGIN TRANSACTION")
            try:
                conn.execute(
                    """
                    DELETE FROM projections
                    WHERE indicator_key = ?
                    """,
                    [indicator_key],
                )
                if rows_to_insert:
                    conn.executemany(
                        """
                        INSERT INTO projections (
                            country_key,
                            indicator_key,
                            year,
                            projected_value,
                            method,
                            confidence,
                            lower_80,
                            upper_80,
                            lower_95,
                            upper_95,
                            mase,
                            n_backtest,
                            is_reliable,
                            is_plausible,
                            was_clipped,
                            base_year
                        )
                        VALUES (
                            ?, ?, ?, ?, ?, ?,
                            ?, ?, ?, ?, ?, ?,
                            ?, ?, ?, ?
                        )
                        """,
                        rows_to_insert,
                    )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

            return ProjectionResult(
                indicator_code=indicator_code,
                short_name=meta["short"],
                countries_projected=projected,
                countries_skipped=skipped,
                countries_unreliable=unreliable,
                countries_implausible=implausible,
                method=method,
            )
        finally:
            conn.close()

    def run_all(
        self,
        method: str = "auto",
        codes: list[str] | None = None,
    ) -> list[ProjectionResult]:
        """Project every indicator of the warehouse (or a subset via ``codes``).

        Covers World Bank indicators and every secondary source synced into
        dim_indicator. Indicators without any observed value are skipped.
        """
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT di.indicator_code,
                       COUNT(*) FILTER (
                           WHERE COALESCE(f.is_imputed, FALSE) = FALSE
                       ) AS observed_rows
                FROM dim_indicator di
                JOIN fact_indicators f ON f.indicator_key = di.indicator_key
                WHERE f.value IS NOT NULL
                GROUP BY di.indicator_code
                ORDER BY di.indicator_code
                """
            ).fetchall()
        finally:
            conn.close()

        observed_codes = [code for code, observed_rows in rows if observed_rows > 0]
        if codes is None:
            selected = observed_codes
        else:
            available = {code for code, _ in rows}
            selected = [code for code in codes if code in available]

        results = []
        for code in selected:
            started_at = monotonic()
            result = self.project_indicator(
                code,
                method=method,
            )
            results.append(result)
            logger.info(
                "%s: projected=%s skipped=%s "
                "unreliable=%s implausible=%s duration=%.2fs",
                result.short_name,
                result.countries_projected,
                result.countries_skipped,
                result.countries_unreliable,
                result.countries_implausible,
                monotonic() - started_at,
            )
        return results


def run_projection(
    method: str = "auto",
) -> list[ProjectionResult]:
    """Run projections for every configured indicator."""
    return Projector().run_all(method=method)
