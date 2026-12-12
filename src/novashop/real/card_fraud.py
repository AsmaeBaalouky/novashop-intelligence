"""Real data (ULB): credit-card fraud detection with a cost-optimised threshold.

284,807 real transactions made by European cardholders over two days (Sept. 2013), 492 frauds
(0.17 %). V1..V28 are PCA components released by the bank for confidentiality, so business
rules on raw fields are impossible: the baseline is a logistic regression.

Same method as the simulated track:
* chronological split (first ~60 % of time = train, next 20 % = threshold selection, last 20 % = test);
* the decision threshold minimises total cost = missed fraud + review cost + customer friction;
* with only ~80 frauds in the test window, metrics come with bootstrap confidence intervals.
"""

from __future__ import annotations

import json

import joblib
import lightgbm as lgb
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, precision_recall_curve, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from novashop.config import get_logger, get_paths, load_config
from novashop.ml.fraud import best_threshold, summarize
from novashop.real.paths import get_real_paths
from novashop.viz import NEUTRAL, SERIES, TEXT_2, apply_style, save

log = get_logger("card-fraud")
PCA = [f"V{i}" for i in range(1, 29)]
FEATURES = PCA + ["log_amount", "hour"]


def load(path=None) -> pd.DataFrame:
    df = pd.read_csv(path or get_real_paths().creditcard_csv)
    df["log_amount"] = np.log1p(df["Amount"])
    df["hour"] = (df["Time"] // 3600) % 24
    return df.sort_values("Time", kind="stable").reset_index(drop=True)


def bootstrap_ci(y, p, metric, n=500, seed=0) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(n):
        i = rng.integers(0, len(y), len(y))
        if y[i].sum() > 0:
            vals.append(metric(y[i], p[i]))
    return round(float(np.percentile(vals, 2.5)), 3), round(float(np.percentile(vals, 97.5)), 3)


def main() -> None:
    cfg = load_config()["real"]["creditcard"]
    rp = get_real_paths()
    rc, fc = cfg["review_cost_eur"], cfg["friction_cost_eur"]
    apply_style()
    df = load()
    t1, t2 = df.Time.quantile(0.6), df.Time.quantile(0.8)
    tr, va, te = df[df.Time <= t1], df[(df.Time > t1) & (df.Time <= t2)], df[df.Time > t2]
    for name, part in (("train", tr), ("valid", va), ("test", te)):
        log.info("%-5s %8s tx | %3d frauds (%.3f%%) | fraud volume %s EUR", name, f"{len(part):,}",
                 part.Class.sum(), 100 * part.Class.mean(), f"{part.loc[part.Class == 1, 'Amount'].sum():,.0f}")

    logreg = make_pipeline(StandardScaler(), LogisticRegression(C=0.1, max_iter=3000)).fit(tr[FEATURES], tr.Class)
    model = lgb.LGBMClassifier(n_estimators=3000, learning_rate=0.02, num_leaves=15, min_child_samples=50,
                               subsample=0.8, subsample_freq=1, colsample_bytree=0.7, reg_lambda=2.0,
                               random_state=42, verbose=-1, deterministic=True, force_col_wise=True, n_jobs=4)
    model.fit(tr[FEATURES], tr.Class, eval_set=[(va[FEATURES], va.Class)], eval_metric="average_precision",
              callbacks=[lgb.early_stopping(200, verbose=False)])

    y, amt = te.Class.values, te.Amount.values
    out = {}
    for name, m in (("logistic_regression", logreg), ("lightgbm", model)):
        p_va = m.predict_proba(va[FEATURES])[:, 1]
        p_te = m.predict_proba(te[FEATURES])[:, 1]
        thr, _ = best_threshold(va.Class.values, p_va, va.Amount.values, rc, fc)
        out[name] = {
            "roc_auc": round(roc_auc_score(y, p_te), 4), "pr_auc": round(average_precision_score(y, p_te), 4),
            "pr_auc_ci95": bootstrap_ci(y, p_te, average_precision_score),
            "threshold": round(thr, 5), "decision": summarize(y, amt, p_te >= thr, rc, fc), "_p": p_te,
        }
        log.info("%-20s PR-AUC %.3f (95%% CI %s) | ROC-AUC %.4f | recall %.0f%% | precision %.0f%% | cost %s EUR",
                 name, out[name]["pr_auc"], out[name]["pr_auc_ci95"], out[name]["roc_auc"],
                 100 * out[name]["decision"]["recall"], 100 * out[name]["decision"]["precision"],
                 f"{out[name]['decision']['total_cost_eur']:,.0f}")
    none = summarize(y, amt, np.zeros(len(y), bool), rc, fc)

    # Figures
    fig, ax = plt.subplots(figsize=(6.4, 4.6))
    for r, color, label in zip(out.values(), (SERIES[1], SERIES[0]), ("Logistic regression", "LightGBM")):
        prec, rec, _ = precision_recall_curve(y, r["_p"])
        ax.plot(rec, prec, color=color, label=f"{label} (PR-AUC {r['pr_auc']:.2f})")
        d = r["decision"]
        ax.scatter([d["recall"]], [d["precision"]], s=60, color=color, edgecolor="white", lw=2, zorder=5)
    ax.axhline(y.mean(), ls="--", color=NEUTRAL, lw=1, label=f"Random ({y.mean():.2%})")
    ax.annotate("dots = cost-optimal thresholds", (0.02, 0.06), fontsize=9, color=TEXT_2)
    ax.set(xlabel="Recall (share of fraud caught)", ylabel="Precision (share of alerts that are fraud)",
           title="Card fraud — real ULB data, out-of-time test", xlim=(0, 1.02), ylim=(0, 1.05))
    ax.legend(loc="lower left", bbox_to_anchor=(0, 0.08))
    save(fig, rp.figures_dir / "card_fraud_precision_recall.png")

    imp = pd.Series(model.booster_.feature_importance("gain"), index=FEATURES).sort_values().tail(10)
    fig, ax = plt.subplots(figsize=(6.5, 4))
    ax.barh(imp.index, imp.values / imp.values.sum(), color=SERIES[0], height=0.6)
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    ax.set(xlabel="Share of total split gain", title="Most useful components (anonymised by the bank)")
    ax.grid(axis="y", visible=False)
    save(fig, rp.figures_dir / "card_fraud_importance.png")

    metrics = {
        "dataset": "ULB credit-card fraud — 284,807 real transactions, Sept. 2013",
        "test_transactions": len(te), "test_frauds": int(y.sum()), "test_fraud_rate": round(float(y.mean()), 5),
        "test_fraud_volume_eur": round(float(amt[y == 1].sum()), 0),
        "no_screening": none,
        "models": {k: {kk: vv for kk, vv in v.items() if kk != "_p"} for k, v in out.items()},
        "cost_assumptions": {"review_cost_eur": rc, "friction_cost_eur": fc},
        "n_trees": int(model.best_iteration_),
    }
    (rp.reports_dir / "card_fraud_metrics.json").write_text(json.dumps(metrics, indent=2))
    get_paths().models_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": model, "features": FEATURES, "threshold": out["lightgbm"]["threshold"]},
                get_paths().models_dir / "card_fraud_model.joblib")


if __name__ == "__main__":
    main()
