"""Point-in-time correctness: no feature may peek into the future."""

import shutil

import duckdb
import numpy as np
import pandas as pd

from novashop.config import get_paths
from novashop.ml.features import CHURN_NUMERIC, add_fraud_derived, churn_snapshot, fraud_dataset

SNAPSHOT = "2025-06-30"


def test_churn_features_ignore_future_orders(project, tmp_path):
    """Deleting every order after the snapshot must not change a single feature value."""
    src = get_paths().warehouse
    copy = tmp_path / "truncated.duckdb"
    shutil.copy(src, copy)
    with duckdb.connect(str(src), read_only=True) as c:
        full = churn_snapshot(c, SNAPSHOT, None)
    with duckdb.connect(str(copy)) as c:
        c.execute(f"DELETE FROM marts.fct_orders WHERE order_ts > TIMESTAMP '{SNAPSHOT} 23:59:59'")
        truncated = churn_snapshot(c, SNAPSHOT, None)
    a = full.set_index("customer_id").sort_index()[CHURN_NUMERIC]
    b = truncated.set_index("customer_id").sort_index()[CHURN_NUMERIC]
    pd.testing.assert_frame_equal(a, b, check_dtype=False)


def test_churn_population_is_active_customers(con):
    df = churn_snapshot(con, SNAPSHOT, 90)
    assert df.recency_days.between(0, 180).all()
    assert df.customer_id.is_unique
    assert set(df.churned.unique()) <= {True, False}


def test_fraud_history_uses_prior_orders_only(con):
    df = fraud_dataset(con)
    first = df.sort_values("order_ts").groupby("customer_id").head(1)
    assert (first.n_prior_orders == 0).all()
    assert first.prior_avg_amount.isna().all()
    assert (df.orders_last_24h >= 0).all()


def test_derived_fraud_features_are_deterministic():
    raw = pd.DataFrame({"amount_eur": [100.0, 50.0], "hour": [3, 14], "ip_country": ["RO", "FR"],
                        "card_country": ["FR", "FR"], "prior_avg_amount": [50.0, np.nan],
                        "payment_method": ["card", "paypal"], "acquisition_channel": ["email", "email"]})
    out = add_fraud_derived(raw)
    assert out.is_night.tolist() == [1, 0]
    assert out.ip_card_mismatch.tolist() == [1, 0]
    assert out.amount_vs_prior_avg.iloc[0] == 2.0 and np.isnan(out.amount_vs_prior_avg.iloc[1])
