"""Tests on the REAL datasets. Skipped unless `make real` has been run (they need ~250 MB of data)."""

import json
import shutil
from pathlib import Path

import duckdb
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
WAREHOUSE = ROOT / "data" / "warehouse" / "olist.duckdb"
REPORTS = ROOT / "reports" / "real"
pytestmark = pytest.mark.skipif(not WAREHOUSE.exists(), reason="real data not built (run `make real`)")


def test_olist_quality_gate_passed():
    checks = json.loads((REPORTS / "data_quality.json").read_text())
    assert [c["name"] for c in checks if c["severity"] == "error" and not c["passed"]] == []
    assert any(c["layer"] == "raw" and c["failing_rows"] > 0 for c in checks)  # real defects were found


def test_customer_identity_uses_unique_id():
    with duckdb.connect(str(WAREHOUSE), read_only=True) as con:
        per_order, people = con.execute(
            "SELECT count(DISTINCT customer_id), count(DISTINCT customer_unique_id) FROM staging.customers").fetchone()
        dim = con.execute("SELECT count(*) FROM marts.dim_customers").fetchone()[0]
    assert people < per_order          # several orders per person exist
    assert dim <= people               # the customer dimension is built on the real person


def test_delivery_features_ignore_future_deliveries(tmp_path):
    """Erasing every delivery after T must not change the features of orders purchased & delivered before T."""
    from novashop.real.delivery_model import FEATURES, SQL

    cutoff = "2017-10-01"
    copy = tmp_path / "olist.duckdb"
    shutil.copy(WAREHOUSE, copy)
    with duckdb.connect(str(WAREHOUSE), read_only=True) as con:
        full = con.execute(SQL).df()
    with duckdb.connect(str(copy)) as con:
        con.execute(f"DELETE FROM marts.fct_orders WHERE delivered_ts >= TIMESTAMP '{cutoff}' "
                    f"OR purchase_ts >= TIMESTAMP '{cutoff}'")
        trunc = con.execute(SQL).df()
    num = [c for c in FEATURES if c in trunc.columns and pd.api.types.is_numeric_dtype(trunc[c])]
    a = full[full.order_id.isin(trunc.order_id)].set_index("order_id").sort_index()[num].round(6)
    b = trunc.set_index("order_id").sort_index()[num].round(6)
    assert len(b) > 10_000
    pd.testing.assert_frame_equal(a, b, check_dtype=False)


def test_models_report_honest_baselines():
    d = json.loads((REPORTS / "delivery_metrics.json").read_text())
    assert {"rule_slack", "logistic_regression", "lightgbm"} <= set(d["models"])
    assert all(m["pr_auc"] > d["random_pr_auc"] for m in d["models"].values())
    f = json.loads((REPORTS / "card_fraud_metrics.json").read_text())
    gb = f["models"]["lightgbm"]
    assert gb["pr_auc_ci95"][0] <= gb["pr_auc"] <= gb["pr_auc_ci95"][1]
    assert gb["decision"]["total_cost_eur"] < f["no_screening"]["total_cost_eur"]


def test_card_fraud_split_is_chronological():
    from novashop.real.card_fraud import load

    df = load(ROOT / "data" / "real" / "creditcard.csv")
    assert df.Time.is_monotonic_increasing
    assert len(df) == 284_807 and df.Class.sum() == 492
