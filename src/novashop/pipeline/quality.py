"""Data-quality gate.

Each check is a SQL query returning the number of offending rows.
* `error` checks break the pipeline (CI fails, nothing is published downstream).
* `warn`  checks document known defects of the source systems that the staging
  layer handles on purpose — they are reported, not hidden.

Results are written to reports/data_quality.json and reports/data_quality.md.
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass

from novashop.config import get_logger, get_paths
from novashop.pipeline.ingest import connect

log = get_logger("quality")


@dataclass
class Check:
    name: str
    layer: str
    severity: str  # "error" | "warn"
    sql: str
    description: str
    failing_rows: int | None = None

    @property
    def passed(self) -> bool:
        return self.failing_rows == 0


CHECKS: list[Check] = [
    # ---------------------------------------------------------------- raw (source defects, expected)
    Check("raw_orders_replayed_rows", "raw", "warn",
          "SELECT count(*) - count(DISTINCT order_id) FROM raw.orders",
          "Duplicated order rows caused by ingestion replays"),
    Check("raw_orders_legacy_ts_format", "raw", "warn",
          "SELECT count(*) FROM raw.orders WHERE try_strptime(order_ts, '%Y-%m-%d %H:%M:%S') IS NULL",
          "Timestamps exported in the legacy dd/mm/YYYY format"),
    Check("raw_items_impossible_values", "raw", "warn",
          "SELECT count(*) FROM raw.order_items WHERE CAST(unit_price AS DOUBLE) <= 0 OR CAST(quantity AS INT) <= 0",
          "Order lines with non-positive price or quantity (quarantined)"),
    Check("raw_reviews_multiple_versions", "raw", "warn",
          "SELECT count(*) - count(DISTINCT order_id) FROM raw.reviews",
          "Reviews edited by customers (several versions per order)"),
    Check("raw_customers_missing_region", "raw", "warn",
          "SELECT count(*) FROM raw.customers WHERE region IS NULL OR trim(region) = ''",
          "Customers without region"),
    # ---------------------------------------------------------------- staging contracts (must hold)
    Check("stg_orders_pk_unique", "staging", "error",
          "SELECT count(*) - count(DISTINCT order_id) FROM staging.orders", "order_id is unique"),
    Check("stg_orders_ts_parsed", "staging", "error",
          "SELECT count(*) FROM staging.orders WHERE order_ts IS NULL", "Every order timestamp is parsed"),
    Check("stg_orders_fk_customer", "staging", "error",
          "SELECT count(*) FROM staging.orders o ANTI JOIN staging.customers c USING (customer_id)",
          "Every order belongs to a known customer"),
    Check("stg_items_fk_order", "staging", "error",
          "SELECT count(*) FROM staging.order_items i ANTI JOIN staging.orders o USING (order_id)",
          "Every order line belongs to a known order"),
    Check("stg_items_fk_product", "staging", "error",
          "SELECT count(*) FROM staging.order_items i ANTI JOIN staging.products p USING (product_id)",
          "Every order line references a known product"),
    Check("stg_items_positive", "staging", "error",
          "SELECT count(*) FROM staging.order_items WHERE unit_price <= 0 OR quantity <= 0",
          "Prices and quantities are strictly positive"),
    Check("stg_discount_range", "staging", "error",
          "SELECT count(*) FROM staging.order_items WHERE discount_pct NOT BETWEEN 0 AND 0.9",
          "Discounts are within [0, 90%]"),
    Check("stg_reviews_one_per_order", "staging", "error",
          "SELECT count(*) - count(DISTINCT order_id) FROM staging.reviews", "One review per order"),
    Check("stg_reviews_score_range", "staging", "error",
          "SELECT count(*) FROM staging.reviews WHERE review_score NOT BETWEEN 1 AND 5", "Scores within 1-5"),
    Check("stg_products_cost_known", "staging", "error",
          "SELECT count(*) FROM staging.products WHERE unit_cost IS NULL OR unit_cost <= 0",
          "Every product has a cost (imputed if missing)"),
    Check("stg_payments_one_per_order", "staging", "error",
          "SELECT count(*) - count(DISTINCT order_id) FROM staging.payments", "One payment per order"),
    # ---------------------------------------------------------------- marts (business logic)
    Check("mart_payment_matches_basket", "marts", "error",
          """SELECT count(*) FROM marts.fct_orders
             WHERE paid_amount IS NOT NULL AND n_lines IS NOT NULL
               AND order_id NOT IN (SELECT order_id FROM staging.order_items_quarantine)
               AND abs(paid_amount - (net_amount + shipping_fee)) > 0.05""",
          "Paid amount reconciles with basket + shipping (finance reconciliation)"),
    Check("mart_revenue_non_negative", "marts", "error",
          "SELECT count(*) FROM marts.fct_orders WHERE recognized_revenue < 0", "No negative revenue"),
    Check("mart_no_future_orders", "marts", "error",
          "SELECT count(*) FROM marts.fct_orders WHERE order_ts > now()", "No orders in the future"),
    Check("mart_retention_bounds", "marts", "error",
          "SELECT count(*) FROM marts.cohort_retention WHERE retention_rate NOT BETWEEN 0 AND 1",
          "Retention rates are proportions"),
]


def run_checks() -> list[Check]:
    con = connect(read_only=True)
    for c in CHECKS:
        c.failing_rows = int(con.execute(c.sql).fetchone()[0])
    con.close()
    return CHECKS


def write_report(checks: list[Check]) -> None:
    paths = get_paths()
    payload = [{k: v for k, v in asdict(c).items() if k != "sql"} | {"passed": c.passed} for c in checks]
    (paths.reports_dir / "data_quality.json").write_text(json.dumps(payload, indent=2))
    lines = ["# Data quality report", "",
             "| Layer | Check | Severity | Offending rows | Status |", "|---|---|---|---:|---|"]
    for c in checks:
        status = "✅ pass" if c.passed else ("❌ FAIL" if c.severity == "error" else "⚠️ handled")
        lines.append(f"| {c.layer} | {c.description} | {c.severity} | {c.failing_rows:,} | {status} |")
    (paths.reports_dir / "data_quality.md").write_text("\n".join(lines) + "\n")


def main() -> None:
    checks = run_checks()
    write_report(checks)
    errors = [c for c in checks if c.severity == "error" and not c.passed]
    for c in checks:
        level = log.error if (c.severity == "error" and not c.passed) else log.info
        level("%-7s %-32s %8s rows  %s", c.layer, c.name, f"{c.failing_rows:,}",
              "OK" if c.passed else c.severity.upper())
    if errors:
        log.error("%d blocking data-quality check(s) failed — stopping the pipeline.", len(errors))
        sys.exit(1)
    log.info("Data-quality gate passed (%d checks).", len(checks))


if __name__ == "__main__":
    main()
