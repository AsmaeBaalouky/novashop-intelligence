"""Olist (real data): raw -> staging -> marts in a dedicated DuckDB warehouse + quality gate.

Same architecture as the simulated track. Here nobody planted the defects: they are the
genuine quirks of a production export, discovered while profiling the data.
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import asdict
from pathlib import Path

import duckdb

from novashop.config import get_logger, load_config
from novashop.pipeline.quality import Check
from novashop.real.paths import get_real_paths

log = get_logger("olist")
SQL_DIR = Path(__file__).resolve().parents[1] / "sql" / "olist"
SOURCES = {
    "customers": "olist_customers_dataset.csv", "geolocation": "olist_geolocation_dataset.csv",
    "order_items": "olist_order_items_dataset.csv", "payments": "olist_order_payments_dataset.csv",
    "reviews": "olist_order_reviews_dataset.csv", "orders": "olist_orders_dataset.csv",
    "products": "olist_products_dataset.csv", "sellers": "olist_sellers_dataset.csv",
    "category_translation": "product_category_name_translation.csv",
}

CHECKS: list[Check] = [
    # ---------------------------------------------------------------- genuine defects of the source
    Check("raw_reviews_multiple_per_order", "raw", "warn",
          "SELECT count(*) - count(DISTINCT order_id) FROM raw.reviews", "Orders reviewed several times"),
    Check("raw_reviews_shared_review_id", "raw", "warn",
          "SELECT count(*) - count(DISTINCT review_id) FROM raw.reviews", "review_id reused across orders"),
    Check("raw_delivered_without_date", "raw", "warn",
          "SELECT count(*) FROM raw.orders WHERE order_status = 'delivered' AND order_delivered_customer_date IS NULL",
          "'delivered' orders without a delivery date"),
    Check("raw_carrier_before_purchase", "raw", "warn",
          """SELECT count(*) FROM raw.orders
             WHERE TRY_CAST(order_delivered_carrier_date AS TIMESTAMP) < CAST(order_purchase_timestamp AS TIMESTAMP)""",
          "Handed to carrier BEFORE being purchased (impossible timestamps)"),
    Check("raw_products_no_category", "raw", "warn",
          "SELECT count(*) FROM raw.products WHERE product_category_name IS NULL", "Products without category"),
    Check("raw_products_zero_weight", "raw", "warn",
          "SELECT count(*) FROM raw.products WHERE TRY_CAST(product_weight_g AS DOUBLE) = 0 OR product_weight_g IS NULL",
          "Products with a missing or 0 g weight"),
    Check("raw_categories_untranslated", "raw", "warn",
          """SELECT count(DISTINCT product_category_name) FROM raw.products p
             ANTI JOIN raw.category_translation t USING (product_category_name)
             WHERE product_category_name IS NOT NULL""", "Categories missing from the translation table"),
    Check("raw_geoloc_duplicate_points", "raw", "warn",
          "SELECT count(*) - count(DISTINCT geolocation_zip_code_prefix) FROM raw.geolocation",
          "Extra GPS points per zip prefix (collapsed to a median)"),
    Check("raw_geoloc_outside_brazil", "raw", "warn",
          """SELECT count(*) FROM raw.geolocation
             WHERE NOT (CAST(geolocation_lat AS DOUBLE) BETWEEN -34 AND 5.3
                        AND CAST(geolocation_lng AS DOUBLE) BETWEEN -74 AND -34)""", "GPS points outside Brazil"),
    Check("raw_orders_without_payment", "raw", "warn",
          "SELECT count(*) FROM raw.orders o ANTI JOIN raw.payments p USING (order_id)", "Orders without any payment"),
    Check("raw_zero_value_payments", "raw", "warn",
          "SELECT count(*) FROM raw.payments WHERE CAST(payment_value AS DOUBLE) = 0", "Payments of 0 BRL"),
    Check("raw_zip_lost_leading_zero", "raw", "warn",
          """SELECT (SELECT count(*) FROM raw.customers WHERE length(customer_zip_code_prefix) < 5)
                  + (SELECT count(*) FROM raw.sellers WHERE length(seller_zip_code_prefix) < 5)""",
          "Zip codes that lost their leading zero (e.g. 1037 instead of 01037)"),
    Check("raw_customer_id_is_per_order", "raw", "warn",
          "SELECT count(*) - count(DISTINCT customer_unique_id) FROM raw.customers",
          "customer_id rows that are NOT distinct people (customer_id is per order)"),
    # ---------------------------------------------------------------- contracts after cleaning
    Check("stg_orders_pk", "staging", "error",
          "SELECT count(*) - count(DISTINCT order_id) FROM staging.orders", "order_id is unique"),
    Check("stg_one_review_per_order", "staging", "error",
          "SELECT count(*) - count(DISTINCT order_id) FROM staging.reviews", "At most one review per order"),
    Check("stg_items_fk_order", "staging", "error",
          "SELECT count(*) FROM staging.order_items ANTI JOIN staging.orders USING (order_id)", "Items -> orders"),
    Check("stg_items_fk_product", "staging", "error",
          "SELECT count(*) FROM staging.order_items ANTI JOIN staging.products USING (product_id)", "Items -> products"),
    Check("stg_items_fk_seller", "staging", "error",
          "SELECT count(*) FROM staging.order_items ANTI JOIN staging.sellers USING (seller_id)", "Items -> sellers"),
    Check("stg_prices_positive", "staging", "error",
          "SELECT count(*) FROM staging.order_items WHERE price <= 0 OR freight_value < 0", "Prices > 0, freight >= 0"),
    Check("stg_geoloc_in_brazil", "staging", "error",
          "SELECT count(*) FROM staging.geolocation WHERE lat NOT BETWEEN -34 AND 5.3 OR lng NOT BETWEEN -74 AND -34",
          "Every kept GPS point is inside Brazil"),
    Check("stg_zip_5_digits", "staging", "error",
          "SELECT count(*) FROM staging.customers WHERE length(zip_prefix) <> 5", "Zip prefixes have 5 digits"),
    Check("mart_one_row_per_order", "marts", "error",
          "SELECT count(*) - count(DISTINCT order_id) FROM marts.fct_orders", "Fact table is order-grain"),
    # Real payments do not always equal items + freight (vouchers, interest on installments).
    # Rule enforced: the gap stays under 5 % for at least 99 % of delivered orders.
    Check("mart_payment_reconciles", "marts", "error",
          """SELECT CASE WHEN avg(gap::INT) > 0.01 THEN count(*) FILTER (WHERE gap) ELSE 0 END
             FROM (SELECT abs(payment_value - (items_value + freight_value)) / (items_value + freight_value) > 0.05 AS gap
                   FROM marts.fct_orders
                   WHERE status = 'delivered' AND payment_value IS NOT NULL AND items_value > 0)""",
          "Paid amount = items + freight (±5 %) for at least 99 % of orders"),
    Check("mart_distance_plausible", "marts", "error",
          "SELECT count(*) FROM marts.fct_orders WHERE distance_km < 0 OR distance_km > 4500",
          "Customer-seller distance within Brazil's size"),
]


def connect(read_only: bool = False) -> duckdb.DuckDBPyConnection:
    paths = get_real_paths()
    paths.ensure()
    return duckdb.connect(str(paths.warehouse), read_only=read_only)


def ingest(con: duckdb.DuckDBPyConnection) -> None:
    paths = get_real_paths()
    con.execute("CREATE SCHEMA IF NOT EXISTS raw")
    for table, fname in SOURCES.items():
        src = paths.olist_dir / fname
        if not src.exists():
            raise FileNotFoundError(f"{src} missing — run `make real-data` first")
        con.execute(f"""CREATE OR REPLACE TABLE raw.{table} AS
                        SELECT * FROM read_csv('{src.as_posix()}', all_varchar = true, header = true)""")
        # The translation file starts with a UTF-8 BOM that pollutes its first column name.
        for (col,) in con.execute(f"SELECT column_name FROM information_schema.columns WHERE table_schema='raw' "
                                  f"AND table_name='{table}' AND column_name LIKE '﻿%'").fetchall():
            con.execute(f'ALTER TABLE raw.{table} RENAME COLUMN "{col}" TO "{col.lstrip(chr(0xFEFF))}"')
            log.info("Removed UTF-8 BOM from raw.%s.%s", table, col.lstrip(chr(0xFEFF)))
        n = con.execute(f"SELECT count(*) FROM raw.{table}").fetchone()[0]
        log.info("raw.%-22s %10s rows", table, f"{n:,}")


def transform(con: duckdb.DuckDBPyConnection) -> None:
    cutoff = load_config()["real"]["olist"]["analysis_cutoff"]
    for layer in ("staging", "marts"):
        con.execute(f"CREATE SCHEMA IF NOT EXISTS {layer}")
        for path in sorted((SQL_DIR / layer).glob("*.sql")):
            t0 = time.perf_counter()
            con.execute(path.read_text(encoding="utf-8").replace("{{analysis_cutoff}}", cutoff))
            log.info("%-8s %-34s %5.2fs", layer, path.name, time.perf_counter() - t0)


def quality(con: duckdb.DuckDBPyConnection) -> list[Check]:
    paths = get_real_paths()
    for c in CHECKS:
        c.failing_rows = int(con.execute(c.sql).fetchone()[0])
    payload = [{k: v for k, v in asdict(c).items() if k != "sql"} | {"passed": c.passed} for c in CHECKS]
    (paths.reports_dir / "data_quality.json").write_text(json.dumps(payload, indent=2))
    lines = ["# Olist — data quality report (real data)", "",
             "| Layer | Check | Severity | Rows | Status |", "|---|---|---|---:|---|"]
    for c in CHECKS:
        status = "✅ pass" if c.passed else ("❌ FAIL" if c.severity == "error" else "⚠️ handled")
        lines.append(f"| {c.layer} | {c.description} | {c.severity} | {c.failing_rows:,} | {status} |")
    (paths.reports_dir / "data_quality.md").write_text("\n".join(lines) + "\n")
    return CHECKS


def main() -> None:
    con = connect()
    ingest(con)
    transform(con)
    checks = quality(con)
    con.close()
    for c in checks:
        (log.error if c.severity == "error" and not c.passed else log.info)(
            "%-7s %-34s %10s  %s", c.layer, c.name, f"{c.failing_rows:,}", "OK" if c.passed else c.severity.upper())
    if any(c.severity == "error" and not c.passed for c in checks):
        log.error("Blocking data-quality failure on Olist — stopping.")
        sys.exit(1)
    log.info("Olist warehouse ready (%d checks passed or handled).", len(checks))


if __name__ == "__main__":
    main()
