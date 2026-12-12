"""The warehouse contracts hold and source defects are handled, not hidden."""

import json

from novashop.config import get_paths
from novashop.pipeline.quality import run_checks


def test_quality_gate_has_no_blocking_failure(project):
    failed = [c.name for c in run_checks() if c.severity == "error" and not c.passed]
    assert failed == []


def test_source_defects_are_detected(project):
    raw = {c.name: c.failing_rows for c in run_checks() if c.layer == "raw"}
    assert raw["raw_orders_replayed_rows"] > 0
    assert raw["raw_orders_legacy_ts_format"] > 0


def test_replayed_orders_are_removed(con):
    raw_distinct = con.execute("SELECT count(DISTINCT order_id) FROM raw.orders").fetchone()[0]
    assert con.execute("SELECT count(*) FROM staging.orders").fetchone()[0] == raw_distinct


def test_invalid_lines_are_quarantined_with_a_reason(con):
    rows = con.execute("SELECT DISTINCT rejection_reason FROM staging.order_items_quarantine").fetchall()
    assert {r[0] for r in rows} <= {"non_positive_price", "non_positive_quantity"}
    assert len(rows) >= 1


def test_revenue_only_from_delivered_legit_orders(con):
    bad = con.execute("""SELECT count(*) FROM marts.fct_orders
                         WHERE recognized_revenue > 0 AND (status <> 'delivered' OR is_fraud)""").fetchone()[0]
    assert bad == 0


def test_monthly_kpis_reconcile_with_fact_table(con):
    a = con.execute("SELECT sum(revenue) FROM marts.monthly_kpis").fetchone()[0]
    b = con.execute("SELECT sum(recognized_revenue) FROM marts.fct_orders").fetchone()[0]
    assert abs(a - b) < 1


def test_every_buyer_gets_one_rfm_segment(con):
    n_rfm, n_distinct = con.execute("SELECT count(*), count(DISTINCT customer_id) FROM marts.rfm").fetchone()
    buyers = con.execute("SELECT count(*) FROM marts.dim_customers WHERE n_orders > 0 AND NOT is_fraud_account").fetchone()[0]
    assert n_rfm == n_distinct == buyers


def test_report_is_generated(project):
    report = (get_paths().reports_dir / "RAPPORT_BUSINESS.md").read_text()
    assert "Synthèse" in report and "{" not in report.split("## 1.")[0]
    assert json.loads((get_paths().reports_dir / "insights.json").read_text())["revenue_total_eur"] > 0
