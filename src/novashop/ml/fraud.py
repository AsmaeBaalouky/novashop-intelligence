"""Payment fraud detection with a cost-optimised decision threshold.

Design choices worth defending in an interview:
* Only information available at authorisation time (customer history = *prior* orders).
* Chronological split: train -> validation (threshold choice) -> test (reported once).
* ~1% positives: accuracy is meaningless, we report PR-AUC and recall at the chosen threshold.
* The threshold is not 0.5: it minimises total cost = missed fraud + review cost + friction.
* Benchmarked against the "if amount > X and new device" rules most shops start with.
"""

from __future__ import annotations

import json

import joblib
import lightgbm as lgb
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import shap
from sklearn.metrics import average_precision_score, precision_recall_curve, roc_auc_score

from novashop.config import get_logger, get_paths, load_config
from novashop.ml.features import FRAUD_CATEGORICAL, FRAUD_FEATURES, fraud_dataset
from novashop.pipeline.ingest import connect
from novashop.viz import NEUTRAL, SERIES, TEXT_2, apply_style, save

log = get_logger("fraud")

LGB_PARAMS = dict(n_estimators=3000, learning_rate=0.02, num_leaves=15, min_child_samples=40,
                  subsample=0.8, subsample_freq=1, colsample_bytree=0.7, reg_lambda=2.0,
                  random_state=42, verbose=-1, deterministic=True, force_col_wise=True, n_jobs=4)

READABLE = {
    "amount_eur": "Amount", "log_amount": "Amount (log)", "hour": "Hour of day", "is_night": "Night-time (0-5h)",
    "installments": "Installments", "n_attempts": "Payment attempts", "is_new_device": "New device",
    "shipping_address_changed": "Shipping address changed", "ip_card_mismatch": "IP country ≠ card country",
    "ip_foreign": "Foreign IP", "account_age_hours": "Account age", "is_disposable_email": "Disposable e-mail",
    "n_prior_orders": "Prior orders", "prior_avg_amount": "Usual basket", "amount_vs_prior_avg": "Amount vs. usual basket",
    "hours_since_prev_order": "Hours since previous order", "orders_last_24h": "Orders in last 24h",
    "gift_card_share": "Gift-card share of basket", "electronics_share": "Electronics share of basket",
    "n_units": "Units", "n_lines": "Basket lines", "used_promo": "Promo code", "payment_method": "Payment method",
    "ip_country": "IP country", "acquisition_channel": "Acquisition channel",
}


def total_cost(y, amount, flagged, review_cost, friction_cost) -> float:
    missed = amount[(y == 1) & ~flagged].sum()
    return float(missed + flagged.sum() * review_cost + ((y == 0) & flagged).sum() * friction_cost)


def best_threshold(y, p, amount, review_cost, friction_cost) -> tuple[float, float]:
    grid = np.unique(np.quantile(p, np.linspace(0.90, 0.9999, 400)))
    costs = [total_cost(y, amount, p >= t, review_cost, friction_cost) for t in grid]
    i = int(np.argmin(costs))
    return float(grid[i]), float(costs[i])


def rule_baseline(df: pd.DataFrame) -> np.ndarray:
    """What a fraud analyst writes on day one."""
    return (((df.amount_eur > 400) & (df.is_new_device == 1))
            | ((df.ip_foreign == 1) & (df.is_night == 1))
            | (df.n_attempts >= 3)).values


def summarize(y, amount, flagged, review_cost, friction_cost) -> dict:
    tp = int(((y == 1) & flagged).sum())
    return {
        "flagged": int(flagged.sum()), "flag_rate": round(float(flagged.mean()), 4),
        "recall": round(tp / max(1, y.sum()), 4), "precision": round(tp / max(1, flagged.sum()), 4),
        "fraud_eur_caught": round(float(amount[(y == 1) & flagged].sum()), 0),
        "fraud_eur_missed": round(float(amount[(y == 1) & ~flagged].sum()), 0),
        "total_cost_eur": round(total_cost(y, amount, flagged, review_cost, friction_cost), 0),
    }


def main() -> None:
    cfg, paths = load_config(), get_paths()
    fcfg = cfg["fraud"]
    rc, fc = fcfg["review_cost_eur"], fcfg["friction_cost_eur"]
    apply_style()
    con = connect(read_only=True)
    df = fraud_dataset(con)
    con.close()

    tr = df[df.order_ts <= fcfg["train_end"]]
    va = df[(df.order_ts > fcfg["train_end"]) & (df.order_ts <= fcfg["valid_end"])]
    te = df[df.order_ts > fcfg["valid_end"]]
    for name, part in (("train", tr), ("valid", va), ("test", te)):
        log.info("%-5s %8s tx | fraud rate %.2f%% | fraud volume %s EUR", name, f"{len(part):,}",
                 100 * part.is_fraud.mean(), f"{part.loc[part.is_fraud == 1, 'amount_eur'].sum():,.0f}")

    model = lgb.LGBMClassifier(**LGB_PARAMS)
    model.fit(tr[FRAUD_FEATURES], tr.is_fraud, eval_set=[(va[FRAUD_FEATURES], va.is_fraud)],
              eval_metric="average_precision", categorical_feature=FRAUD_CATEGORICAL,
              callbacks=[lgb.early_stopping(150, verbose=False)])
    p_va = model.predict_proba(va[FRAUD_FEATURES])[:, 1]
    p_te = model.predict_proba(te[FRAUD_FEATURES])[:, 1]
    thr, _ = best_threshold(va.is_fraud.values, p_va, va.amount_eur.values, rc, fc)

    y, amt = te.is_fraud.values, te.amount_eur.values
    flagged_model = p_te >= thr
    flagged_rules = rule_baseline(te)
    scenarios = {
        "no_screening": summarize(y, amt, np.zeros(len(y), bool), rc, fc),
        "rules_baseline": summarize(y, amt, flagged_rules, rc, fc),
        "lightgbm": summarize(y, amt, flagged_model, rc, fc),
    }
    by_type = (te.assign(flag=flagged_model)[te.is_fraud == 1].groupby("fraud_type")["flag"].mean().round(4).to_dict())
    metrics = {
        "test_period": f"after {fcfg['valid_end']}", "test_transactions": len(te),
        "test_fraud_rate": round(float(y.mean()), 4),
        "roc_auc": round(roc_auc_score(y, p_te), 4), "pr_auc": round(average_precision_score(y, p_te), 4),
        "pr_auc_random": round(float(y.mean()), 4), "threshold": round(thr, 5), "n_trees": int(model.best_iteration_),
        "scenarios": scenarios, "recall_by_fraud_type": by_type,
        "savings_vs_no_screening_eur": scenarios["no_screening"]["total_cost_eur"] - scenarios["lightgbm"]["total_cost_eur"],
        "savings_vs_rules_eur": scenarios["rules_baseline"]["total_cost_eur"] - scenarios["lightgbm"]["total_cost_eur"],
        "cost_assumptions": {"review_cost_eur": rc, "friction_cost_eur": fc},
    }
    log.info("Test ROC-AUC %.4f | PR-AUC %.4f (random = %.4f) | threshold %.4f",
             metrics["roc_auc"], metrics["pr_auc"], metrics["pr_auc_random"], thr)
    for k, v in scenarios.items():
        log.info("%-14s flagged %6s | recall %5.1f%% | precision %5.1f%% | total cost %s EUR",
                 k, f"{v['flagged']:,}", 100 * v["recall"], 100 * v["precision"], f"{v['total_cost_eur']:,.0f}")
    log.info("Recall by fraud mechanism: %s", by_type)

    # ---- SHAP
    legit = te[te.is_fraud == 0]
    sample = pd.concat([te[te.is_fraud == 1], legit.sample(min(3000, len(legit)), random_state=0)])[FRAUD_FEATURES]
    sv = shap.TreeExplainer(model).shap_values(sample)
    sv = sv[1] if isinstance(sv, list) else sv
    importance = pd.Series(np.abs(sv).mean(0), index=FRAUD_FEATURES).sort_values(ascending=False)
    metrics["top_signals"] = [READABLE[i] for i in importance.head(6).index]

    # ---- Figures
    fig, ax = plt.subplots(figsize=(6.4, 4.6))
    prec, rec, _ = precision_recall_curve(y, p_te)
    ax.plot(rec, prec, color=SERIES[0], label=f"LightGBM (PR-AUC {metrics['pr_auc']:.2f})")
    r = scenarios["rules_baseline"]
    ax.scatter([r["recall"]], [r["precision"]], s=70, color=SERIES[1], zorder=5, edgecolor="white", lw=2,
               label="Hand-written rules")
    m = scenarios["lightgbm"]
    ax.scatter([m["recall"]], [m["precision"]], s=70, color=SERIES[0], zorder=5, edgecolor="white", lw=2)
    ax.annotate("Cost-optimal threshold", (m["recall"], m["precision"]), xytext=(-150, -30),
                textcoords="offset points", fontsize=9, color=TEXT_2,
                arrowprops=dict(arrowstyle="-", color=NEUTRAL, lw=0.8))
    ax.axhline(y.mean(), ls="--", color=NEUTRAL, lw=1, label=f"Random ({y.mean():.1%})")
    ax.set(xlabel="Recall (share of fraud caught)", ylabel="Precision (share of alerts that are fraud)",
           title="Fraud detection — out-of-time test", xlim=(0, 1.02), ylim=(0, 1.05))
    ax.legend(loc="lower left")
    save(fig, paths.figures_dir / "fraud_precision_recall.png")

    fig, ax = plt.subplots(figsize=(7, 4.2))
    names = ["No screening", "Hand-written rules", "LightGBM + cost threshold"]
    vals = [scenarios[k]["total_cost_eur"] / 1000 for k in ("no_screening", "rules_baseline", "lightgbm")]
    bars = ax.barh(names[::-1], vals[::-1], color=[SERIES[0], SERIES[1], NEUTRAL], height=0.55)
    for b_, v in zip(bars, vals[::-1]):
        ax.text(v + max(vals) * 0.01, b_.get_y() + b_.get_height() / 2, f"{v:,.0f} k€", va="center", fontsize=9,
                color=TEXT_2)
    ax.set(xlabel="Total cost on test quarter (k€): missed fraud + reviews + customer friction",
           title="What fraud costs NovaShop, per strategy")
    ax.grid(axis="y", visible=False)
    save(fig, paths.figures_dir / "fraud_cost_comparison.png")

    top = importance.head(12)[::-1]
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    ax.barh([READABLE.get(i, i) for i in top.index], top.values, color=SERIES[0], height=0.6)
    ax.set(xlabel="Mean |SHAP value|", title="Strongest fraud signals (SHAP, test set)")
    ax.grid(axis="y", visible=False)
    save(fig, paths.figures_dir / "fraud_shap_importance.png")

    preds = te[["payment_id", "order_ts", "amount_eur", "is_fraud", "fraud_type", "payment_method", "ip_country"]].copy()
    preds["fraud_probability"] = p_te
    preds = preds.astype({"payment_method": str, "ip_country": str})
    con = connect()
    con.execute("CREATE SCHEMA IF NOT EXISTS ml")
    con.register("preds", preds)
    con.execute("CREATE OR REPLACE TABLE ml.fraud_test_predictions AS SELECT * FROM preds")
    con.close()

    (paths.reports_dir / "fraud_metrics.json").write_text(json.dumps(metrics, indent=2))
    joblib.dump({"model": model, "features": FRAUD_FEATURES, "threshold": thr, "readable": READABLE,
                 "metrics": metrics}, paths.models_dir / "fraud_model.joblib")
    log.info("Savings vs rules: %s EUR on the test quarter.", f"{metrics['savings_vs_rules_eur']:,.0f}")


if __name__ == "__main__":
    main()
