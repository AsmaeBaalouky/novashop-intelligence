"""Churn prediction: who will stop buying in the next 90 days — and is it worth acting?

Design choices worth defending in an interview:
* Population = customers active in the last 180 days (customers gone for a year are
  not a prediction problem, and including them inflates AUC for free).
* Several monthly snapshots stacked for training, strict out-of-time test snapshot.
* Two baselines (a recency rule and a logistic regression) — ML must beat them to exist.
* Model quality is translated into euros with a profit curve, which picks how many
  customers the CRM team should actually contact.
"""

from __future__ import annotations

import json

import joblib
import lightgbm as lgb
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import shap
from sklearn.calibration import calibration_curve
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from novashop.config import get_logger, get_paths, load_config
from novashop.ml.features import CHURN_CATEGORICAL, CHURN_FEATURES, CHURN_NUMERIC, churn_snapshot
from novashop.pipeline.ingest import connect
from novashop.viz import NEUTRAL, SERIES, TEXT_2, apply_style, save

log = get_logger("churn")

LGB_PARAMS = dict(n_estimators=2000, learning_rate=0.03, num_leaves=31, min_child_samples=60,
                  subsample=0.8, subsample_freq=1, colsample_bytree=0.8, reg_lambda=1.0,
                  random_state=42, verbose=-1, deterministic=True, force_col_wise=True, n_jobs=4)

READABLE = {
    "recency_days": "Days since last order", "recency_vs_gap": "Recency vs. usual purchase rhythm",
    "tenure_days": "Customer tenure", "n_orders": "Number of orders", "orders_90d": "Orders, last 90 days",
    "orders_prev_90d": "Orders, 90-180 days ago", "order_trend": "Order trend", "revenue_total": "Lifetime revenue",
    "revenue_180d": "Revenue, last 180 days", "aov": "Average basket", "mean_gap_days": "Usual days between orders",
    "late_rate": "Share of late deliveries", "last_order_late": "Last order delivered late",
    "late_last_3": "Late deliveries in last 3 orders", "avg_review": "Average review score",
    "last_review": "Last review score", "has_negative_review": "Has left a 1-2 star review",
    "return_rate": "Return rate", "cancel_rate": "Cancellation rate", "promo_share": "Share of orders with promo",
    "n_categories": "Categories bought", "app_share": "Share of orders on app",
    "newsletter_optin": "Newsletter opt-in", "acquisition_channel": "Acquisition channel",
    "region": "Region", "age_band": "Age band",
}


def lift_at(y: np.ndarray, score: np.ndarray, frac: float = 0.1) -> float:
    k = max(1, int(len(y) * frac))
    top = np.argsort(-score)[:k]
    return float(y[top].mean() / y.mean())


def evaluate(y: np.ndarray, p: np.ndarray) -> dict[str, float]:
    return {"roc_auc": round(roc_auc_score(y, p), 4), "pr_auc": round(average_precision_score(y, p), 4),
            "brier": round(brier_score_loss(y, p), 4) if p.max() <= 1 else None,
            "lift_top10": round(lift_at(y, p, 0.10), 3), "precision_top10": round(float(
                y[np.argsort(-p)[: int(len(y) * 0.1)]].mean()), 4)}


def profit_curve(y: np.ndarray, score: np.ndarray, value: np.ndarray, cost: float, success: float):
    """Net € of a retention campaign that targets the top-k% customers by score."""
    order = np.argsort(-score)
    gain = np.cumsum(y[order] * value[order] * success)
    k = np.arange(1, len(y) + 1)
    return k / len(y), gain - k * cost


def main() -> None:
    cfg, paths = load_config(), get_paths()
    ccfg = cfg["churn"]
    apply_style()
    con = connect(read_only=True)

    snaps = [churn_snapshot(con, s, ccfg["horizon_days"]) for s in ccfg["train_snapshots"]]
    test = churn_snapshot(con, ccfg["test_snapshot"], ccfg["horizon_days"])
    score_df = churn_snapshot(con, cfg["simulation"]["end_date"], None)  # today's customers, label unknown
    margin_rate = con.execute("SELECT sum(gross_margin) / sum(recognized_revenue) FROM marts.fct_orders").fetchone()[0]
    con.close()

    train = pd.concat(snaps, ignore_index=True)
    for c in CHURN_CATEGORICAL:  # align category levels across snapshots
        levels = sorted(set(train[c].astype(str)) | set(test[c].astype(str)) | set(score_df[c].astype(str)))
        for d in (train, test, score_df, *snaps):
            d[c] = pd.Categorical(d[c].astype(str), categories=levels)
    log.info("Train: %s rows over %d snapshots (churn rate %.1f%%) | Test %s: %s rows (churn rate %.1f%%)",
             f"{len(train):,}", len(snaps), 100 * train.churned.mean(), ccfg["test_snapshot"],
             f"{len(test):,}", 100 * test.churned.mean())

    X_tr, y_tr = train[CHURN_FEATURES], train["churned"].astype(int).values
    X_te, y_te = test[CHURN_FEATURES], test["churned"].astype(int).values
    results: dict[str, dict] = {}

    # ---- Baseline 1: a business rule (rank by days since last order)
    results["rule_recency"] = evaluate(y_te, test["recency_days"].values.astype(float))
    results["rule_recency"]["brier"] = None

    # ---- Baseline 2: regularised logistic regression
    pre = ColumnTransformer([
        ("num", make_pipeline(SimpleImputer(strategy="median"), StandardScaler()), CHURN_NUMERIC),
        ("cat", OneHotEncoder(handle_unknown="ignore"), CHURN_CATEGORICAL),
    ])
    logreg = make_pipeline(pre, LogisticRegression(C=0.5, max_iter=2000))
    logreg.fit(X_tr, y_tr)
    p_lr = logreg.predict_proba(X_te)[:, 1]
    results["logistic_regression"] = evaluate(y_te, p_lr)

    # ---- LightGBM: early stopping on the most recent training snapshot (time-aware), then refit on all
    early_tr = pd.concat(snaps[:-1], ignore_index=True)
    probe = lgb.LGBMClassifier(**LGB_PARAMS)
    probe.fit(early_tr[CHURN_FEATURES], early_tr["churned"].astype(int),
              eval_set=[(snaps[-1][CHURN_FEATURES], snaps[-1]["churned"].astype(int))],
              eval_metric="auc", callbacks=[lgb.early_stopping(100, verbose=False)])
    best_iter = int(probe.best_iteration_ * len(snaps) / (len(snaps) - 1))
    model = lgb.LGBMClassifier(**{**LGB_PARAMS, "n_estimators": best_iter})
    model.fit(X_tr, y_tr)
    p_gb = model.predict_proba(X_te)[:, 1]
    results["lightgbm"] = evaluate(y_te, p_gb)
    results["lightgbm"]["n_trees"] = best_iter
    for name, r in results.items():
        log.info("%-20s ROC-AUC %.3f | PR-AUC %.3f | lift@10%% %.2f", name, r["roc_auc"], r["pr_auc"], r["lift_top10"])

    # ---- Business translation: profit curve of a retention campaign on the test snapshot
    # value of keeping a customer = their next-6-months margin, projected from their last 6 months
    value = test["revenue_180d"].values * margin_rate
    cost, success = ccfg["campaign_cost_eur"], ccfg["campaign_success_rate"]
    curves = {
        "LightGBM": profit_curve(y_te, p_gb * value, value, cost, success),        # rank by expected loss
        "Logistic regression": profit_curve(y_te, p_lr * value, value, cost, success),
        "Recency rule": profit_curve(y_te, test["recency_days"].values.astype(float), value, cost, success),
    }
    rng = np.random.default_rng(0)
    curves["Random targeting"] = profit_curve(y_te, rng.random(len(y_te)), value, cost, success)
    best = {}
    for name, (frac, net) in curves.items():
        i = int(np.argmax(net))
        best[name] = {"target_share": round(float(frac[i]), 4), "customers_targeted": i + 1,
                      "net_profit_eur": round(float(net[i]), 0)}
    k_model = best["LightGBM"]["customers_targeted"] - 1
    for name, (_, net) in curves.items():  # fair comparison: same number of contacts as the model
        best[name]["net_profit_at_model_volume_eur"] = round(float(net[k_model]), 0)
    log.info("Best campaign (LightGBM): contact %s customers (%.0f%%) -> net %s EUR",
             f"{best['LightGBM']['customers_targeted']:,}", 100 * best["LightGBM"]["target_share"],
             f"{best['LightGBM']['net_profit_eur']:,.0f}")

    # ---- Explainability: SHAP on a test sample
    sample = X_te.sample(min(4000, len(X_te)), random_state=0)
    sv = shap.TreeExplainer(model).shap_values(sample)
    sv = sv[1] if isinstance(sv, list) else sv
    importance = (pd.Series(np.abs(sv).mean(0), index=CHURN_FEATURES).sort_values(ascending=False))

    # ---- Figures
    fig, ax = plt.subplots(figsize=(8, 4.6))
    styles = {"LightGBM": (SERIES[0], "-"), "Logistic regression": (SERIES[1], "-"),
              "Recency rule": (SERIES[2], "-"), "Random targeting": (NEUTRAL, "--")}
    for name, (frac, net) in curves.items():
        c, ls = styles[name]
        ax.plot(frac * 100, net / 1000, color=c, ls=ls, label=name)
    b = best["LightGBM"]
    ax.scatter([b["target_share"] * 100], [b["net_profit_eur"] / 1000], s=60, color=SERIES[0], zorder=5,
               edgecolor="white", linewidth=2)
    ax.annotate(f"Optimum: contact top {b['target_share']:.0%}\n→ {b['net_profit_eur'] / 1000:,.0f} k€ net",
                (b["target_share"] * 100, b["net_profit_eur"] / 1000), xytext=(0, -95),
                textcoords="offset points", fontsize=9, color=TEXT_2)
    ax.axhline(0, color=NEUTRAL, lw=0.8)
    ax.set(xlabel="Share of active customers contacted (%)", ylabel="Net campaign value (k€)",
           title=f"Retention campaign value — out-of-time test ({ccfg['test_snapshot']})")
    ax.legend(loc="lower right")
    save(fig, paths.figures_dir / "churn_profit_curve.png")

    top = importance.head(12)[::-1]
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    ax.barh([READABLE.get(i, i) for i in top.index], top.values, color=SERIES[0], height=0.6)
    ax.set(xlabel="Mean |SHAP value| (impact on churn log-odds)", title="What drives churn? (SHAP, test set)")
    ax.grid(axis="y", visible=False)
    save(fig, paths.figures_dir / "churn_shap_importance.png")

    fig, ax = plt.subplots(figsize=(5, 4.6))
    for p, name, c in ((p_gb, "LightGBM", SERIES[0]), (p_lr, "Logistic regression", SERIES[1])):
        fy, fx = calibration_curve(y_te, p, n_bins=10, strategy="quantile")
        ax.plot(fx, fy, marker="o", ms=5, color=c, label=name)
    ax.plot([0, 1], [0, 1], ls="--", color=NEUTRAL, lw=1, label="Perfect calibration")
    ax.set(xlabel="Predicted churn probability", ylabel="Observed churn rate", title="Calibration (test)")
    ax.legend(loc="upper left")
    save(fig, paths.figures_dir / "churn_calibration.png")

    # ---- Score today's customer base, with the top-3 reasons for each customer
    X_s = score_df[CHURN_FEATURES]
    score_df["churn_probability"] = model.predict_proba(X_s)[:, 1]
    contrib = model.predict(X_s, pred_contrib=True)[:, :-1]
    top_idx = np.argsort(-contrib, axis=1)[:, :3]
    score_df["top_reasons"] = [", ".join(READABLE[CHURN_FEATURES[j]] for j in row) for row in top_idx]
    score_df["value_at_risk_eur"] = (score_df["revenue_180d"] * margin_rate * score_df["churn_probability"]).round(2)
    score_df["risk_band"] = pd.cut(score_df["churn_probability"], [0, 0.2, 0.4, 0.6, 1.0],
                                   labels=["Low", "Medium", "High", "Critical"], include_lowest=True).astype(str)
    out = score_df[["customer_id", "snapshot_date", "churn_probability", "risk_band", "value_at_risk_eur",
                    "top_reasons", "recency_days", "n_orders", "revenue_180d", "acquisition_channel"]].copy()
    out["acquisition_channel"] = out["acquisition_channel"].astype(str)
    con = connect()
    con.execute("CREATE SCHEMA IF NOT EXISTS ml")
    con.register("scores", out)
    con.execute("CREATE OR REPLACE TABLE ml.churn_scores AS SELECT * FROM scores")
    con.close()

    metrics = {
        "population": "customers with a purchase in the last 180 days",
        "horizon_days": ccfg["horizon_days"],
        "train_rows": len(train), "test_rows": len(test),
        "train_churn_rate": round(float(y_tr.mean()), 4), "test_churn_rate": round(float(y_te.mean()), 4),
        "models": results, "campaign": best,
        "campaign_assumptions": {"cost_per_contact_eur": cost, "success_rate": success,
                                 "gross_margin_rate": round(margin_rate, 4)},
        "top_drivers": [READABLE[i] for i in importance.head(6).index],
        "scored_customers": len(out),
    }
    (paths.reports_dir / "churn_metrics.json").write_text(json.dumps(metrics, indent=2))
    joblib.dump({"model": model, "features": CHURN_FEATURES, "metrics": metrics}, paths.models_dir / "churn_model.joblib")
    log.info("Saved model, metrics and %s customer scores (ml.churn_scores).", f"{len(out):,}")


if __name__ == "__main__":
    main()
