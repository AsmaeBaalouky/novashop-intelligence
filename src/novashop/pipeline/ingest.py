"""Bronze layer: load raw CSV exports into DuckDB *as strings*.

Raw data is never trusted — every column lands as VARCHAR together with lineage
metadata. Typing, cleaning and deduplication happen in the staging SQL models,
where each rule is explicit, versioned and testable.
"""

from __future__ import annotations

import duckdb

from novashop.config import get_logger, get_paths

log = get_logger("ingest")
TABLES = ["customers", "products", "orders", "order_items", "payments", "reviews"]


def connect(read_only: bool = False) -> duckdb.DuckDBPyConnection:
    paths = get_paths()
    paths.ensure()
    return duckdb.connect(str(paths.warehouse), read_only=read_only)


def main() -> None:
    paths = get_paths()
    con = connect()
    con.execute("CREATE SCHEMA IF NOT EXISTS raw")
    for t in TABLES:
        src = paths.raw_dir / f"{t}.csv"
        if not src.exists():
            raise FileNotFoundError(f"{src} missing — run `make data` first")
        con.execute(f"""
            CREATE OR REPLACE TABLE raw.{t} AS
            SELECT *, '{src.name}' AS _source_file, now() AS _loaded_at
            FROM read_csv('{src.as_posix()}', all_varchar = true, header = true)
        """)
        n = con.execute(f"SELECT count(*) FROM raw.{t}").fetchone()[0]
        log.info("raw.%-12s <- %-16s %9s rows", t, src.name, f"{n:,}")
    con.close()


if __name__ == "__main__":
    main()
