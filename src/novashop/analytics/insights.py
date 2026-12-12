"""Descriptive analytics: executive figures + machine-readable insights for the report."""

from __future__ import annotations

import json

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap

from novashop.config import get_logger, get_paths
from novashop.pipeline.ingest import connect
from novashop.viz import BLUE_RAMP, SERIES, TEXT_2, apply_style, save

log = get_logger("insights")


def q(con, sql: str) -> pd.DataFrame:
    return con.execute(sql).df()


def main() -> None:
    paths = get_paths()
    apply_style()
    con = connect(read_only=True)
    kpi = q(con, "SELECT * FROM marts.monthly_kpis ORDER BY month")
    cohort = q(con, "SELECT * FROM marts.cohort_retention")
    rfm = q(con, "SELECT segment, count(*) AS customers, sum(monetary) AS revenue, avg(recency_days) AS recency "
                 "FROM marts.rfm GROUP BY 1 ORDER BY revenue DESC")
    channel = q(con, "SELECT * FROM marts.channel_performance")
    exp = q(con, "SELECT * FROM marts.first_order_experience")
    late_first = q(con, """
        SELECT first_delivery, sum(customers) AS customers,
               sum(customers * repurchase_rate_90d) / sum(customers) AS repurchase_rate_90d
        FROM marts.first_order_experience GROUP BY 1""").set_index("first_delivery")
    late_by_season = q(con, """
        SELECT CASE WHEN month(order_ts) IN (11, 12) THEN 'Nov-Dec peak' ELSE 'Rest of year' END AS period,
               avg(is_late::INT) AS late_rate
        FROM marts.fct_orders WHERE status <> 'canceled' AND NOT is_fraud GROUP BY 1""").set_index("period")
    totals = q(con, """
        SELECT sum(recognized_revenue) AS revenue, sum(gross_margin) AS margin,
               count(*) FILTER (WHERE recognized_revenue > 0) AS paid_orders,
               sum(fraud_loss) AS fraud_loss
        FROM marts.fct_orders""").iloc[0]
    n_customers = con.execute(
        "SELECT count(*) FROM marts.dim_customers WHERE n_orders > 0 AND NOT is_fraud_account").fetchone()[0]
    con.close()

    kpi["month"] = pd.to_datetime(kpi["month"])
    y24 = kpi[kpi.month.dt.year == 2024].revenue.sum()
    y25 = kpi[kpi.month.dt.year == 2025].revenue.sum()

    # ------------------------------------------------------------------ 1. revenue trend
    fig, ax = plt.subplots(figsize=(9, 4))
    ax.bar(kpi.month, kpi.revenue / 1e6, width=22, color=SERIES[0])
    for m in kpi[kpi.month.dt.month == 12].itertuples():
        ax.text(m.month, m.revenue / 1e6 + 0.04, f"{m.revenue / 1e6:.1f} M€", ha="center", fontsize=8, color=TEXT_2)
    ax.set(ylabel="Recognised revenue (M€)", title="Monthly revenue — growth with a strong Q4 seasonality")
    ax.grid(axis="x", visible=False)
    save(fig, paths.figures_dir / "revenue_monthly.png")

    # ------------------------------------------------------------------ 2. cohort heatmap
    mat = cohort[cohort.month_offset <= 12].pivot(index="cohort_month", columns="month_offset", values="retention_rate")
    mat = mat[pd.to_datetime(mat.index) <= "2025-06-01"]  # cohorts with >= 6 months of history
    fig, ax = plt.subplots(figsize=(10, 6))
    cmap = LinearSegmentedColormap.from_list("blue", BLUE_RAMP)
    shown = mat.iloc[:, 1:]  # month 0 is 100% by definition
    im = ax.imshow(shown.values, cmap=cmap, vmin=0, vmax=0.5, aspect="auto")
    ax.set_xticks(range(shown.shape[1]), [f"M+{c}" for c in shown.columns])
    ax.set_yticks(range(len(shown)), [pd.Timestamp(d).strftime("%b %Y") for d in shown.index])
    for i in range(shown.shape[0]):
        for j in range(shown.shape[1]):
            v = shown.values[i, j]
            if not np.isnan(v):
                ax.text(j, i, f"{v:.0%}", ha="center", va="center", fontsize=7,
                        color="white" if v > 0.33 else "#191919")
    ax.grid(False)
    ax.set(title="Cohort retention — share of each acquisition cohort still buying N months later")
    fig.colorbar(im, ax=ax, fraction=0.025, format=lambda x, _: f"{x:.0%}")
    save(fig, paths.figures_dir / "cohort_retention.png")

    # ------------------------------------------------------------------ 3. RFM segments
    fig, ax = plt.subplots(figsize=(8, 4.2))
    r = rfm.sort_values("revenue")
    ax.barh(r.segment, r.revenue / 1e6, color=SERIES[0], height=0.6)
    for y_, (rev, cust) in enumerate(zip(r.revenue, r.customers)):
        ax.text(rev / 1e6 + 0.1, y_, f"{rev / 1e6:.1f} M€ · {cust:,} customers", va="center", fontsize=8.5, color=TEXT_2)
    ax.set(xlabel="Lifetime revenue (M€)", title="RFM segments — where the value sits")
    ax.set_xlim(0, r.revenue.max() / 1e6 * 1.45)
    ax.grid(axis="y", visible=False)
    save(fig, paths.figures_dir / "rfm_segments.png")

    # ------------------------------------------------------------------ 4. channel unit economics
    fig, ax = plt.subplots(figsize=(8, 3.8))
    c = channel.sort_values("margin_180d_per_customer")
    ax.barh(c.acquisition_channel, c.margin_180d_per_customer, color=SERIES[0], height=0.6)
    for y_, (v, rr) in enumerate(zip(c.margin_180d_per_customer, c.repeat_rate_180d)):
        ax.text(v + 3, y_, f"{v:,.0f} €  ·  repeat {rr:.0%}", va="center", fontsize=8.5, color=TEXT_2)
    ax.set(xlabel="Gross margin per customer, first 180 days (€)", title="Acquisition channels — 180-day customer value")
    ax.set_xlim(0, c.margin_180d_per_customer.max() * 1.4)
    ax.grid(axis="y", visible=False)
    save(fig, paths.figures_dir / "channel_value.png")

    # ------------------------------------------------------------------ 5. first experience
    fig, ax = plt.subplots(figsize=(8, 3.8))
    e = exp[exp.first_review != "No review"].copy()
    order = ["Positive (4-5)", "Neutral (3)", "Negative (1-2)"]
    x = np.arange(len(order))
    for k, (label, color) in enumerate((("On time", SERIES[0]), ("Late delivery", SERIES[1]))):
        vals = [e[(e.first_delivery == label) & (e.first_review == o)].repurchase_rate_90d.squeeze() for o in order]
        vals = [float(v) if np.size(v) else np.nan for v in vals]
        bars = ax.bar(x + (k - 0.5) * 0.36, vals, width=0.34, color=color, label=label)
        for b_, v in zip(bars, vals):
            ax.text(b_.get_x() + b_.get_width() / 2, v + 0.01, f"{v:.0%}", ha="center", fontsize=8.5, color=TEXT_2)
    ax.set_xticks(x, [f"First review: {o}" for o in order])
    ax.set(ylabel="Repurchase within 90 days", ylim=(0, 1.0),
           title="A bad first experience costs repeat business")
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    ax.legend(title="First delivery", loc="upper center", ncol=2)
    ax.grid(axis="x", visible=False)
    save(fig, paths.figures_dir / "first_order_experience.png")

    insights = {
        "period": f"{kpi.month.min():%b %Y} – {kpi.month.max():%b %Y}",
        "revenue_total_eur": round(float(totals.revenue), 0),
        "gross_margin_rate": round(float(totals.margin / totals.revenue), 4),
        "paid_orders": int(totals.paid_orders),
        "customers": int(n_customers),
        "revenue_2024_eur": round(float(y24), 0), "revenue_2025_eur": round(float(y25), 0),
        "yoy_growth": round(float(y25 / y24 - 1), 4),
        "q4_share_2025": round(float(kpi[(kpi.month.dt.year == 2025) & (kpi.month.dt.month >= 10)].revenue.sum() / y25), 4),
        "fraud_loss_eur": round(float(totals.fraud_loss), 0),
        "retention_m1": round(float(cohort[cohort.month_offset == 1].retention_rate.mean()), 4),
        "retention_m6": round(float(cohort[cohort.month_offset == 6].retention_rate.mean()), 4),
        "retention_m12": round(float(cohort[cohort.month_offset == 12].retention_rate.mean()), 4),
        "repurchase_90d_on_time_first": round(float(late_first.loc["On time", "repurchase_rate_90d"]), 4),
        "repurchase_90d_late_first": round(float(late_first.loc["Late delivery", "repurchase_rate_90d"]), 4),
        "late_rate_peak": round(float(late_by_season.loc["Nov-Dec peak", "late_rate"]), 4),
        "late_rate_rest": round(float(late_by_season.loc["Rest of year", "late_rate"]), 4),
        "best_channel": channel.iloc[0].acquisition_channel,
        "best_channel_margin_180d": float(channel.iloc[0].margin_180d_per_customer),
        "worst_channel": channel.iloc[-1].acquisition_channel,
        "worst_channel_margin_180d": float(channel.iloc[-1].margin_180d_per_customer),
        "rfm": rfm.assign(revenue=rfm.revenue.round(0), recency=rfm.recency.round(0)).to_dict(orient="records"),
        "top_segments_revenue_share": round(float(rfm[rfm.segment.isin(["Champions", "Loyal"])].revenue.sum()
                                                  / rfm.revenue.sum()), 4),
        "top_segments_customer_share": round(float(rfm[rfm.segment.isin(["Champions", "Loyal"])].customers.sum()
                                                   / rfm.customers.sum()), 4),
    }
    (paths.reports_dir / "insights.json").write_text(json.dumps(insights, indent=2, default=str))
    log.info("Insights: revenue %.1f M€, YoY %+.0f%%, M+1 retention %.0f%%, late first order -> repurchase %.0f%% vs %.0f%%",
             insights["revenue_total_eur"] / 1e6, 100 * insights["yoy_growth"], 100 * insights["retention_m1"],
             100 * insights["repurchase_90d_late_first"], 100 * insights["repurchase_90d_on_time_first"])


if __name__ == "__main__":
    main()
