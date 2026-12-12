"""Real data (Olist): predict, at purchase time, which orders will be delivered late.

Why this model and not churn? Profiling showed only ~3 % of Olist customers ever order twice:
a churn model would predict "everyone leaves" and be useless. Late deliveries, on the other hand,
are the #1 driver of 1-2 star reviews — and they can be anticipated.

Design choices:
* Features known at purchase time only. Seller and region history use deliveries completed
  *before* the purchase (point-in-time joins in SQL).
* Chronological split: train <= 2017, validation Q1 2018, test Apr-Aug 2018.
  Q1 2018 had a logistics crisis (late rate x2.3): a real stress test of drift.
* Hyper-parameters are chosen on validation only; the chosen model is then refitted on
  train + validation and evaluated ONCE on the test period.
* Key engineered signal: the "slack" = promised delivery time minus the time this route
  (seller state -> customer state) actually took over the previous 90 days.
"""

from __future__ import annotations

import json

import joblib
import lightgbm as lgb
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import shap
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from novashop.config import get_logger, get_paths, load_config
from novashop.real.olist_pipeline import connect
from novashop.real.paths import get_real_paths
from novashop.viz import NEUTRAL, SERIES, TEXT_2, apply_style, save

log = get_logger("delivery")

CATEGORICAL = ["customer_state", "seller_state", "main_category", "main_payment_type"]
NUMERIC = [
    "promised_days", "handling_days", "items_value", "freight_value", "freight_ratio", "n_items", "n_sellers",
    "weight_g", "volume_cm3", "distance_km", "same_state", "installments", "purchase_dow", "purchase_hour",
    "seller_hist_orders", "seller_hist_late_rate", "seller_hist_dispatch_late_rate", "seller_hist_delivery_days",
    "state_late_rate_30d", "state_deliveries_30d", "national_late_rate_30d",
    "route_hist_delivery_days", "route_hist_p90_days", "slack_days", "slack_p90_days", "seller_slack_days",
]
FEATURES = NUMERIC + CATEGORICAL
READABLE = {
    "promised_days": "Promised delivery time", "handling_days": "Seller handling deadline",
    "items_value": "Basket value", "freight_value": "Freight paid", "freight_ratio": "Freight / basket",
    "n_items": "Items", "n_sellers": "Sellers in order", "weight_g": "Weight", "volume_cm3": "Volume",
    "distance_km": "Seller-customer distance", "same_state": "Same state", "installments": "Installments",
    "purchase_dow": "Day of week", "purchase_hour": "Hour", "seller_hist_orders": "Seller's past deliveries",
    "seller_hist_late_rate": "Seller's past late rate", "seller_hist_dispatch_late_rate": "Seller's past late dispatch",
    "seller_hist_delivery_days": "Seller's past delivery time", "state_late_rate_30d": "Region late rate, last 30 days",
    "state_deliveries_30d": "Region volume, last 30 days", "national_late_rate_30d": "National late rate, last 30 days",
    "route_hist_delivery_days": "Route's recent delivery time", "route_hist_p90_days": "Route's recent slowest 10 %",
    "slack_days": "Slack: promise - route's usual time", "slack_p90_days": "Slack vs route's slowest 10 %",
    "seller_slack_days": "Slack vs seller's usual time",
    "customer_state": "Customer state", "seller_state": "Seller state", "main_category": "Category",
    "main_payment_type": "Payment type",
}

SQL = """
WITH base AS (
    SELECT * FROM marts.fct_orders
    WHERE is_measurable_delivery AND main_seller_id IS NOT NULL
),
seller_hist AS (   -- seller's track record, using only deliveries completed before the purchase
    SELECT b.order_id,
           count(h.order_id)                                   AS seller_hist_orders,
           avg(h.is_late::INT)                                 AS seller_hist_late_rate,
           avg(h.seller_dispatched_late::INT)                  AS seller_hist_dispatch_late_rate,
           avg(h.delivery_days)                                AS seller_hist_delivery_days
    FROM base b
    LEFT JOIN base h ON h.main_seller_id = b.main_seller_id AND h.delivered_ts < b.purchase_ts
    GROUP BY 1
),
daily AS (         -- deliveries completed per state and day
    SELECT customer_state, CAST(delivered_ts AS DATE) AS d, count(*) AS n, sum(is_late::INT) AS late
    FROM base GROUP BY 1, 2
),
region AS (
    SELECT b.order_id, sum(dl.n) AS state_deliveries_30d, sum(dl.late) / sum(dl.n) AS state_late_rate_30d
    FROM base b
    LEFT JOIN daily dl ON dl.customer_state = b.customer_state
                      AND dl.d >= CAST(b.purchase_ts AS DATE) - 30 AND dl.d < CAST(b.purchase_ts AS DATE)
    GROUP BY 1
),
route AS (         -- how long this seller-state -> customer-state route took over the last 90 days
    SELECT b.order_id,
           avg(h.delivery_days)                    AS route_hist_delivery_days,
           quantile_cont(h.delivery_days, 0.9)     AS route_hist_p90_days
    FROM base b
    LEFT JOIN base h ON h.seller_state = b.seller_state AND h.customer_state = b.customer_state
                    AND h.delivered_ts < b.purchase_ts AND h.delivered_ts >= b.purchase_ts - INTERVAL 90 DAY
    GROUP BY 1
),
nat_daily AS (SELECT d, sum(n) AS n, sum(late) AS late FROM daily GROUP BY 1),
nation AS (
    SELECT b.order_id, sum(nd.late) / sum(nd.n) AS national_late_rate_30d
    FROM base b
    LEFT JOIN nat_daily nd ON nd.d >= CAST(b.purchase_ts AS DATE) - 30 AND nd.d < CAST(b.purchase_ts AS DATE)
    GROUP BY 1
)
SELECT b.order_id, b.purchase_ts, b.is_late::INT AS is_late, b.review_score, b.delay_days,
       b.promised_days, date_diff('hour', b.purchase_ts, b.shipping_limit_ts) / 24.0 AS handling_days,
       b.items_value, b.freight_value, b.freight_value / nullif(b.items_value, 0) AS freight_ratio,
       b.n_items, b.n_sellers, b.weight_g, b.volume_cm3, b.distance_km, b.same_state::INT AS same_state,
       b.installments, dayofweek(b.purchase_ts) AS purchase_dow, hour(b.purchase_ts) AS purchase_hour,
       s.* EXCLUDE (order_id), r.* EXCLUDE (order_id), n.* EXCLUDE (order_id), rt.* EXCLUDE (order_id),
       b.customer_state, b.seller_state, b.main_category, b.main_payment_type
FROM base b
JOIN seller_hist s USING (order_id)
JOIN region r USING (order_id)
JOIN nation n USING (order_id)
JOIN route rt USING (order_id)
ORDER BY b.purchase_ts, b.order_id
"""


def build_dataset(con) -> pd.DataFrame:
    df = con.execute(SQL).df()
    for c in CATEGORICAL:
        df[c] = df[c].fillna("unknown").astype("category")
    df["slack_days"] = df.promised_days - df.route_hist_delivery_days
    df["slack_p90_days"] = df.promised_days - df.route_hist_p90_days
    df["seller_slack_days"] = df.promised_days - df.seller_hist_delivery_days
    # Parallel SQL aggregations can differ in the last floating-point digit between runs;
    # rounding makes training bit-for-bit reproducible.
    df[NUMERIC] = df[NUMERIC].astype(float).round(6)
    return df


def lift_and_capture(y: np.ndarray, score: np.ndarray, frac: float = 0.1) -> tuple[float, float]:
    k = int(len(y) * frac)
    top = np.argsort(-score)[:k]
    return float(y[top].mean() / y.mean()), float(y[top].sum() / y.sum())


def evaluate(y, score) -> dict:
    lift, capture = lift_and_capture(y, score)
    return {"roc_auc": round(roc_auc_score(y, score), 4), "pr_auc": round(average_precision_score(y, score), 4),
            "lift_top10": round(lift, 2), "late_captured_top10": round(capture, 4)}


def main() -> None:
    cfg = load_config()["real"]["olist"]
    rp = get_real_paths()
    apply_style()
    con = connect(read_only=True)
    df = build_dataset(con)
    con.close()

    ts = df.purchase_ts
    tr = df[ts <= cfg["train_end"]]
    va = df[(ts > cfg["train_end"]) & (ts <= cfg["valid_end"])]
    te = df[(ts > cfg["valid_end"]) & (ts <= pd.Timestamp(cfg["test_end"]) + pd.Timedelta(days=1))]
    for name, part in (("train", tr), ("valid", va), ("test", te)):
        log.info("%-5s %7s orders | late rate %.1f%%", name, f"{len(part):,}", 100 * part.is_late.mean())
    y_te = te.is_late.values
    results = {}

    trva = pd.concat([tr, va])

    # Baseline 1, an ops rule: "the less slack between promise and the route's usual time, the riskier"
    results["rule_slack"] = evaluate(y_te, -te.slack_days.fillna(te.slack_days.median()).values)
    # Baseline 2: logistic regression (refitted on train + validation)
    logreg = make_pipeline(
        ColumnTransformer([("num", make_pipeline(SimpleImputer(strategy="median"), StandardScaler()), NUMERIC),
                           ("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=50), CATEGORICAL)]),
        LogisticRegression(C=0.3, max_iter=3000))
    logreg.fit(trva[FEATURES], trva.is_late)
    p_lr = logreg.predict_proba(te[FEATURES])[:, 1]
    results["logistic_regression"] = evaluate(y_te, p_lr)

    # LightGBM: small grid, selected on the validation period only
    common = dict(learning_rate=0.03, n_estimators=400, subsample=0.8, subsample_freq=1, colsample_bytree=0.7,
                  reg_lambda=3.0, random_state=42, verbose=-1, deterministic=True, force_col_wise=True, n_jobs=4)
    grid = [dict(num_leaves=nl, min_child_samples=mc) for nl in (7, 15, 31) for mc in (200, 400)]
    selection = []
    for g in grid:
        m = lgb.LGBMClassifier(**common, **g).fit(tr[FEATURES], tr.is_late)
        selection.append((average_precision_score(va.is_late, m.predict_proba(va[FEATURES])[:, 1]), g))
    best_ap, best = max(selection, key=lambda x: x[0])
    # what each approach scored on validation (the only evidence available before deployment)
    validation = {
        "rule_slack": round(average_precision_score(va.is_late, -va.slack_days.fillna(va.slack_days.median())), 4),
        "lightgbm": round(best_ap, 4),
    }
    log.info("Selected on validation: %s (valid PR-AUC %.3f)", best, best_ap)
    model = lgb.LGBMClassifier(**common, **best).fit(trva[FEATURES], trva.is_late)
    p_gb = model.predict_proba(te[FEATURES])[:, 1]
    results["lightgbm"] = evaluate(y_te, p_gb)
    results["lightgbm"]["params"] = best
    for k, v in results.items():
        log.info("%-22s ROC-AUC %.3f | PR-AUC %.3f | lift@10%% %.2f | captures %.0f%% of late orders",
                 k, v["roc_auc"], v["pr_auc"], v["lift_top10"], 100 * v["late_captured_top10"])

    # Business reading: flag the 10 % riskiest orders (by each approach) vs the rest
    reviewed = te.review_score.notna().values
    neg = (te.review_score <= 2).values
    business = {}
    for name, score in (("lightgbm", p_gb), ("rule_slack", -te.slack_days.fillna(te.slack_days.median()).values)):
        top = score >= np.quantile(score, 0.9)
        business[name] = {
            "late_rate_flagged": round(float(y_te[top].mean()), 4),
            "late_rate_others": round(float(y_te[~top].mean()), 4),
            "negative_review_rate_flagged": round(float(neg[top & reviewed].mean()), 4),
            "negative_review_rate_others": round(float(neg[~top & reviewed].mean()), 4),
        }

    # SHAP
    sample = te[FEATURES].sample(min(5000, len(te)), random_state=0)
    sv = shap.TreeExplainer(model).shap_values(sample)
    sv = sv[1] if isinstance(sv, list) else sv
    imp = pd.Series(np.abs(sv).mean(0), index=FEATURES).sort_values(ascending=False)

    # Figures
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    t = imp.head(12)[::-1]
    ax.barh([READABLE[i] for i in t.index], t.values, color=SERIES[0], height=0.6)
    ax.set(xlabel="Mean |SHAP value|", title="What predicts a late delivery? (Olist, test 2018)")
    ax.grid(axis="y", visible=False)
    save(fig, rp.figures_dir / "delivery_shap_importance.png")

    fig, ax = plt.subplots(figsize=(7, 4.4))
    fr = np.linspace(0.01, 1, 100)
    order = {"LightGBM": np.argsort(-p_gb), "Logistic regression": np.argsort(-p_lr),
             "Slack rule": np.argsort(te.slack_days.fillna(te.slack_days.median()).values)}
    for (name, o), color in zip(order.items(), SERIES):
        cap = np.cumsum(y_te[o]) / y_te.sum()
        ax.plot(fr * 100, [cap[int(f * len(o)) - 1] for f in fr], color=color, label=name)
    ax.plot([0, 100], [0, 1], ls="--", color=NEUTRAL, lw=1, label="Random")
    ax.axvline(10, color=NEUTRAL, lw=0.8)
    c_rule, c_gb = results["rule_slack"]["late_captured_top10"], results["lightgbm"]["late_captured_top10"]
    ax.annotate(f"Flag 10 % of orders → catch {c_rule:.0%} of late\ndeliveries (slack rule) vs {c_gb:.0%} (LightGBM)",
                (10, c_rule), xytext=(25, -40), textcoords="offset points", fontsize=9, color=TEXT_2)
    ax.set(xlabel="Share of orders flagged (%), riskiest first", ylabel="Share of late deliveries caught",
           title="Cumulative gain — late-delivery model (test Apr-Aug 2018)")
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    ax.legend(loc="lower right")
    save(fig, rp.figures_dir / "delivery_gain_curve.png")

    metrics = {
        "train_rows": len(tr), "valid_rows": len(va), "test_rows": len(te),
        "late_rate": {"train": round(float(tr.is_late.mean()), 4), "valid": round(float(va.is_late.mean()), 4),
                      "test": round(float(y_te.mean()), 4)},
        "models": results, "validation_pr_auc": validation, "business": business, "random_pr_auc": round(float(y_te.mean()), 4),
        "top_drivers": [READABLE[i] for i in imp.head(6).index],
    }
    (rp.reports_dir / "delivery_metrics.json").write_text(json.dumps(metrics, indent=2))
    get_paths().models_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": model, "features": FEATURES, "metrics": metrics},
                get_paths().models_dir / "olist_delivery_model.joblib")
    for name, b in business.items():
        log.info("%-10s top 10%% flagged: late rate %.0f%% vs %.0f%% | negative reviews %.0f%% vs %.0f%%", name,
                 100 * b["late_rate_flagged"], 100 * b["late_rate_others"],
                 100 * b["negative_review_rate_flagged"], 100 * b["negative_review_rate_others"])


if __name__ == "__main__":
    main()
