"""Point-in-time feature engineering.

Golden rule: a feature computed "as of" date S may only use events strictly
observable at S. Every query below filters on `order_ts <= S` (churn) or on
events *before* the transaction (fraud). Leakage tests live in tests/test_features.py.
"""

from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd

# ============================================================================ churn

CHURN_CATEGORICAL = ["acquisition_channel", "region", "age_band"]
CHURN_NUMERIC = [
    "recency_days", "tenure_days", "n_orders", "orders_90d", "orders_prev_90d", "order_trend",
    "revenue_total", "revenue_180d", "aov", "mean_gap_days", "recency_vs_gap",
    "late_rate", "last_order_late", "late_last_3", "avg_review", "last_review",
    "has_negative_review", "return_rate", "cancel_rate", "promo_share", "n_categories",
    "app_share", "newsletter_optin",
]
CHURN_FEATURES = CHURN_NUMERIC + CHURN_CATEGORICAL


def churn_snapshot(con: duckdb.DuckDBPyConnection, snapshot: str, horizon_days: int | None) -> pd.DataFrame:
    """One row per *active* customer at `snapshot` (purchased within the last 180 days).

    If `horizon_days` is given, adds the label `churned` = no purchase in (S, S + horizon].
    """
    label_sql = ""
    if horizon_days is not None:
        label_sql = f""",
        NOT EXISTS (
            SELECT 1 FROM orders_all f
            WHERE f.customer_id = a.customer_id
              AND f.order_ts >  TIMESTAMP '{snapshot} 23:59:59'
              AND f.order_ts <= TIMESTAMP '{snapshot} 23:59:59' + INTERVAL {horizon_days} DAY
        ) AS churned"""
    sql = f"""
    WITH orders_all AS (
        SELECT f.* FROM marts.fct_orders f
        JOIN marts.dim_customers d USING (customer_id)
        WHERE NOT d.is_fraud_account AND NOT f.is_fraud AND f.status <> 'canceled'
    ),
    hist AS (
        SELECT f.*, row_number() OVER (PARTITION BY customer_id ORDER BY order_ts DESC) AS rn_desc,
               date_diff('hour', lag(order_ts) OVER (PARTITION BY customer_id ORDER BY order_ts), order_ts) / 24.0 AS gap_days
        FROM marts.fct_orders f
        JOIN marts.dim_customers d USING (customer_id)
        WHERE NOT d.is_fraud_account AND NOT f.is_fraud
          AND f.order_ts <= TIMESTAMP '{snapshot} 23:59:59'
    ),
    a AS (
        SELECT customer_id,
            date_diff('day', max(order_ts) FILTER (WHERE status <> 'canceled'),
                      TIMESTAMP '{snapshot} 23:59:59')                                 AS recency_days,
            date_diff('day', min(order_ts), TIMESTAMP '{snapshot} 23:59:59')          AS tenure_days,
            count(*) FILTER (WHERE status <> 'canceled')                             AS n_orders,
            count(*) FILTER (WHERE status <> 'canceled' AND order_ts > TIMESTAMP '{snapshot}' - INTERVAL 90 DAY)  AS orders_90d,
            count(*) FILTER (WHERE status <> 'canceled' AND order_ts <= TIMESTAMP '{snapshot}' - INTERVAL 90 DAY
                                                       AND order_ts > TIMESTAMP '{snapshot}' - INTERVAL 180 DAY) AS orders_prev_90d,
            sum(recognized_revenue)                                                  AS revenue_total,
            sum(recognized_revenue) FILTER (WHERE order_ts > TIMESTAMP '{snapshot}' - INTERVAL 180 DAY) AS revenue_180d,
            avg(net_amount) FILTER (WHERE status <> 'canceled')                      AS aov,
            avg(gap_days)                                                            AS mean_gap_days,
            avg(is_late::INT) FILTER (WHERE status <> 'canceled')                    AS late_rate,
            max(is_late::INT) FILTER (WHERE rn_desc = 1)                             AS last_order_late,
            sum(is_late::INT) FILTER (WHERE rn_desc <= 3)                            AS late_last_3,
            avg(review_score)                                                        AS avg_review,
            arg_max(review_score, order_ts) FILTER (WHERE review_score IS NOT NULL)  AS last_review,
            max((review_score <= 2)::INT)                                            AS has_negative_review,
            avg((status = 'returned')::INT)                                          AS return_rate,
            avg((status = 'canceled')::INT)                                          AS cancel_rate,
            avg(used_promo::INT)                                                     AS promo_share,
            count(DISTINCT main_category)                                            AS n_categories,
            avg((platform = 'app')::INT)                                             AS app_share
        FROM hist GROUP BY 1
        HAVING max(order_ts) FILTER (WHERE status <> 'canceled') > TIMESTAMP '{snapshot}' - INTERVAL 180 DAY
    )
    SELECT a.*, c.acquisition_channel, c.region, c.age_band, c.newsletter_optin::INT AS newsletter_optin,
           DATE '{snapshot}' AS snapshot_date {label_sql}
    FROM a JOIN marts.dim_customers c USING (customer_id)
    """
    df = con.execute(sql).df()
    return add_churn_derived(df)


def add_churn_derived(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["order_trend"] = (df["orders_90d"] - df["orders_prev_90d"]) / (df["orders_prev_90d"] + 1)
    # "Is this customer late compared to their own rhythm?" — the single most useful churn signal.
    df["recency_vs_gap"] = df["recency_days"] / df["mean_gap_days"].clip(lower=1).fillna(df["tenure_days"].clip(lower=1))
    df["revenue_180d"] = df["revenue_180d"].fillna(0)
    for c in CHURN_CATEGORICAL:
        df[c] = df[c].astype("category")
    return df


# ============================================================================ fraud

FRAUD_CATEGORICAL = ["payment_method", "ip_country", "acquisition_channel"]
FRAUD_NUMERIC = [
    "amount_eur", "log_amount", "hour", "is_night", "installments", "n_attempts", "is_new_device",
    "shipping_address_changed", "ip_card_mismatch", "ip_foreign", "account_age_hours", "is_disposable_email",
    "n_prior_orders", "prior_avg_amount", "amount_vs_prior_avg", "hours_since_prev_order",
    "orders_last_24h", "gift_card_share", "electronics_share", "n_units", "n_lines", "used_promo",
]
FRAUD_FEATURES = FRAUD_NUMERIC + FRAUD_CATEGORICAL


def fraud_dataset(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """One row per payment with features known *at authorisation time* (customer history = prior orders only)."""
    sql = """
    WITH tx AS (
        SELECT p.payment_id, p.order_id, f.customer_id, p.payment_ts, f.order_ts,
               p.payment_method, p.amount_eur, p.installments, p.card_country, p.ip_country,
               p.is_new_device::INT AS is_new_device, p.n_attempts,
               p.shipping_address_changed::INT AS shipping_address_changed,
               f.gift_card_share, f.electronics_share, f.n_units, f.n_lines, f.used_promo::INT AS used_promo,
               c.signup_ts, c.acquisition_channel, c.is_disposable_email::INT AS is_disposable_email,
               p.is_chargeback::INT AS is_fraud, p.fraud_type
        FROM staging.payments p
        JOIN marts.fct_orders f USING (order_id)
        JOIN staging.customers c ON c.customer_id = f.customer_id
    )
    SELECT tx.*,
        count(*) OVER w_prior                                                  AS n_prior_orders,
        avg(amount_eur) OVER w_prior                                           AS prior_avg_amount,
        date_diff('minute', lag(order_ts) OVER (PARTITION BY customer_id ORDER BY order_ts, payment_id), order_ts) / 60.0
                                                                               AS hours_since_prev_order,
        count(*) OVER (PARTITION BY customer_id ORDER BY order_ts
                       RANGE BETWEEN INTERVAL 24 HOUR PRECEDING AND CURRENT ROW) - 1 AS orders_last_24h
    FROM tx
    WINDOW w_prior AS (PARTITION BY customer_id ORDER BY order_ts, payment_id
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING)
    ORDER BY order_ts, payment_id  -- total order => reproducible training
    """
    df = con.execute(sql).df()
    df["n_prior_orders"] = df["n_prior_orders"].fillna(0)
    df["account_age_hours"] = (df["order_ts"] - df["signup_ts"]).dt.total_seconds() / 3600
    df["hour"] = df["order_ts"].dt.hour
    return add_fraud_derived(df)


def add_fraud_derived(df: pd.DataFrame) -> pd.DataFrame:
    """Derived features shared by training AND the API (single source of truth = no training/serving skew)."""
    df = df.copy()
    df["log_amount"] = np.log1p(df["amount_eur"])
    df["is_night"] = df["hour"].between(0, 5).astype(int)
    df["ip_card_mismatch"] = (df["ip_country"] != df["card_country"]).astype(int)
    df["ip_foreign"] = (df["ip_country"] != "FR").astype(int)
    df["amount_vs_prior_avg"] = df["amount_eur"] / df["prior_avg_amount"]
    for c in FRAUD_CATEGORICAL:
        df[c] = df[c].astype("category")
    return df
