"""Load transformed data into DuckDB with a star schema."""

import logging

import duckdb

from .config import DB_PATH

logger = logging.getLogger(__name__)


def get_connection() -> duckdb.DuckDBPyConnection:
    """Get a DuckDB connection, creating the DB if needed."""
    return duckdb.connect(str(DB_PATH))


def create_schema(conn: duckdb.DuckDBPyConnection) -> None:
    """Create or additively migrate the warehouse schema."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS dim_country (
            country_key INTEGER PRIMARY KEY,
            iso3_code VARCHAR(3) NOT NULL,
            iso2_code VARCHAR(2),
            country_name VARCHAR NOT NULL,
            region VARCHAR,
            income_level VARCHAR,
            capital_city VARCHAR,
            latitude DOUBLE,
            longitude DOUBLE
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS dim_indicator (
            indicator_key INTEGER PRIMARY KEY,
            indicator_code VARCHAR NOT NULL,
            indicator_name VARCHAR NOT NULL,
            category VARCHAR,
            unit VARCHAR,
            short_name VARCHAR
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS dim_date (
            date_key INTEGER PRIMARY KEY,
            year INTEGER NOT NULL,
            decade VARCHAR,
            is_recent BOOLEAN
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS fact_indicators (
            country_key INTEGER,
            indicator_key INTEGER,
            date_key INTEGER,
            value DOUBLE,
            yoy_change DOUBLE,
            is_imputed BOOLEAN DEFAULT FALSE,
            imputation_method VARCHAR,
            extracted_at TIMESTAMP DEFAULT current_timestamp,
            PRIMARY KEY (country_key, indicator_key, date_key)
        )
    """)

    conn.execute("""
        ALTER TABLE fact_indicators
        ADD COLUMN IF NOT EXISTS is_imputed BOOLEAN DEFAULT FALSE
    """)
    conn.execute("""
        ALTER TABLE fact_indicators
        ADD COLUMN IF NOT EXISTS imputation_method VARCHAR
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS projections (
            country_key INTEGER,
            indicator_key INTEGER,
            year INTEGER,
            projected_value DOUBLE,
            method VARCHAR,
            confidence DOUBLE,
            lower_80 DOUBLE,
            upper_80 DOUBLE,
            lower_95 DOUBLE,
            upper_95 DOUBLE,
            mase DOUBLE,
            n_backtest INTEGER,
            is_reliable BOOLEAN DEFAULT FALSE,
            is_plausible BOOLEAN DEFAULT TRUE,
            was_clipped BOOLEAN DEFAULT FALSE,
            base_year INTEGER,
            generated_at TIMESTAMP DEFAULT current_timestamp,
            PRIMARY KEY (country_key, indicator_key, year)
        )
    """)

    projection_migrations = (
        "ALTER TABLE projections ADD COLUMN IF NOT EXISTS confidence DOUBLE",
        "ALTER TABLE projections ADD COLUMN IF NOT EXISTS lower_80 DOUBLE",
        "ALTER TABLE projections ADD COLUMN IF NOT EXISTS upper_80 DOUBLE",
        "ALTER TABLE projections ADD COLUMN IF NOT EXISTS lower_95 DOUBLE",
        "ALTER TABLE projections ADD COLUMN IF NOT EXISTS upper_95 DOUBLE",
        "ALTER TABLE projections ADD COLUMN IF NOT EXISTS mase DOUBLE",
        "ALTER TABLE projections ADD COLUMN IF NOT EXISTS n_backtest INTEGER",
        """
        ALTER TABLE projections
        ADD COLUMN IF NOT EXISTS is_reliable BOOLEAN DEFAULT FALSE
        """,
        """
        ALTER TABLE projections
        ADD COLUMN IF NOT EXISTS is_plausible BOOLEAN DEFAULT TRUE
        """,
        """
        ALTER TABLE projections
        ADD COLUMN IF NOT EXISTS was_clipped BOOLEAN DEFAULT FALSE
        """,
        "ALTER TABLE projections ADD COLUMN IF NOT EXISTS base_year INTEGER",
    )
    for statement in projection_migrations:
        conn.execute(statement)

    logger.info("Schema created/verified")


def load_dimensions(
    conn: duckdb.DuckDBPyConnection,
    data: dict[str, list[dict]],
) -> None:
    """Upsert dimension tables without reassigning existing surrogate keys.

    Keeping existing keys matters on an incremental run: facts (and
    projections) loaded by an earlier run point at those keys. Deleting the
    dimensions would either orphan them or, worse, silently attach old facts
    to whichever indicator now owns the recycled key. Secondary-source
    indicators that are absent from ``data`` are left untouched.
    """
    existing_countries = dict(
        conn.execute("SELECT iso3_code, country_key FROM dim_country").fetchall()
    )
    used_country_keys = set(existing_countries.values())
    next_country_key = (max(used_country_keys) if used_country_keys else 0) + 1
    for row in data["dim_country"]:
        iso3 = row["iso3_code"]
        key = existing_countries.get(iso3)
        if key is not None:
            conn.execute(
                """
                UPDATE dim_country
                SET iso2_code = ?, country_name = ?, region = ?
                WHERE country_key = ?
                """,
                [row["iso2_code"], row["country_name"], row["region"], key],
            )
            continue
        key = row.get("country_key")
        if key is None or key in used_country_keys:
            key = next_country_key
        conn.execute(
            """
            INSERT INTO dim_country (
                country_key,
                iso3_code,
                iso2_code,
                country_name,
                region
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                key,
                iso3,
                row["iso2_code"],
                row["country_name"],
                row["region"],
            ],
        )
        existing_countries[iso3] = key
        used_country_keys.add(key)
        next_country_key = max(next_country_key, key + 1)
    logger.info("Loaded %s countries", len(data["dim_country"]))

    existing_indicators = dict(
        conn.execute("SELECT indicator_code, indicator_key FROM dim_indicator").fetchall()
    )
    next_indicator_key = (max(existing_indicators.values()) if existing_indicators else 0) + 1
    for row in data["dim_indicator"]:
        code = row["indicator_code"]
        if code in existing_indicators:
            conn.execute(
                """
                UPDATE dim_indicator
                SET indicator_name = ?, category = ?, unit = ?, short_name = ?
                WHERE indicator_key = ?
                """,
                [
                    row["indicator_name"],
                    row["category"],
                    row["unit"],
                    row["short_name"],
                    existing_indicators[code],
                ],
            )
            continue
        key = next_indicator_key
        next_indicator_key += 1
        conn.execute(
            """
            INSERT INTO dim_indicator (
                indicator_key,
                indicator_code,
                indicator_name,
                category,
                unit,
                short_name
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                key,
                code,
                row["indicator_name"],
                row["category"],
                row["unit"],
                row["short_name"],
            ],
        )
        existing_indicators[code] = key
    logger.info("Loaded %s indicators", len(data["dim_indicator"]))

    for row in data["dim_date"]:
        conn.execute(
            """
            INSERT INTO dim_date (date_key, year, decade, is_recent)
            VALUES (?, ?, ?, ?)
            ON CONFLICT (date_key) DO UPDATE SET
                year = EXCLUDED.year,
                decade = EXCLUDED.decade,
                is_recent = EXCLUDED.is_recent
            """,
            [
                row["date_key"],
                row["year"],
                row["decade"],
                row["is_recent"],
            ],
        )
    logger.info("Loaded %s date records", len(data["dim_date"]))


def load_facts(
    conn: duckdb.DuckDBPyConnection,
    facts: list[dict],
) -> None:
    """Load the fact table without dropping series that were not refreshed.

    A transient World Bank failure returns no records for one indicator. The
    previous implementation deleted the whole table first, so that single
    failure erased the indicator's entire history (this is how total GDP once
    disappeared from the warehouse). Facts are now replaced per indicator:
    indicators absent from this run keep their last known series.
    """
    incoming_codes = {
        row["indicator_code"]
        for row in facts
        if row.get("indicator_code")
    }
    indicator_keys = dict(
        conn.execute("SELECT indicator_code, indicator_key FROM dim_indicator").fetchall()
    )
    if incoming_codes:
        placeholders = ",".join("?" for _ in incoming_codes)
        conn.execute(
            f"""
            DELETE FROM fact_indicators
            WHERE indicator_key IN (
                SELECT indicator_key FROM dim_indicator
                WHERE indicator_code IN ({placeholders})
            )
            """,
            list(incoming_codes),
        )

    batch_size = 1000
    total = 0
    for index in range(0, len(facts), batch_size):
        batch = facts[index:index + batch_size]
        for row in batch:
            # Resolve the surrogate key from the warehouse so facts always
            # follow the dimension row, even if keys were preserved from an
            # earlier run rather than the deterministic transform mapping.
            key = indicator_keys.get(row.get("indicator_code"), row["indicator_key"])
            conn.execute(
                """
                INSERT INTO fact_indicators (
                    country_key,
                    indicator_key,
                    date_key,
                    value,
                    yoy_change
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    row["country_key"],
                    key,
                    row["date_key"],
                    row["value"],
                    row["yoy_change"],
                ],
            )
        total += len(batch)

    logger.info("Loaded %s fact records across %s refreshed indicators", total, len(incoming_codes))


def update_country_metadata(
    conn: duckdb.DuckDBPyConnection,
    metadata: dict[str, dict],
) -> None:
    """Update the country dimension with World Bank metadata."""
    for iso3, meta in metadata.items():
        conn.execute(
            """
            UPDATE dim_country
            SET
                income_level = ?,
                capital_city = ?,
                latitude = ?,
                longitude = ?
            WHERE iso3_code = ?
            """,
            [
                meta.get("income_level"),
                meta.get("capital_city"),
                meta.get("latitude", 0),
                meta.get("longitude", 0),
                iso3,
            ],
        )
    logger.info("Updated metadata for %s countries", len(metadata))


def load_all(
    data: dict[str, list[dict]],
    country_metadata: dict[str, dict] | None = None,
) -> None:
    """Create the schema and load all dimensions and facts."""
    conn = get_connection()
    try:
        create_schema(conn)
        load_dimensions(conn, data)
        load_facts(conn, data["facts"])
        if country_metadata:
            update_country_metadata(conn, country_metadata)

        count = conn.execute(
            "SELECT COUNT(*) FROM fact_indicators"
        ).fetchone()[0]
        logger.info(
            "Load complete. Total facts in warehouse: %s",
            count,
        )
    finally:
        conn.close()
