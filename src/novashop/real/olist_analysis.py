"""Real data (Olist): descriptive analysis, figures and machine-readable insights."""

from __future__ import annotations

import json

import matplotlib.dates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from novashop.config import get_logger
from novashop.real.olist_pipeline import connect
from novashop.real.paths import get_real_paths
from novashop.viz import CRITICAL, NEUTRAL, SERIES, TEXT_2, apply_style, save

log = get_logger("olist-analysis")


def main() -> None:
    rp = get_real_paths()
    apply_style()
    con = connect(read_only=True)
    q = lambda s: con.execute(s).df()  # noqa: E731
    kpi = q("SELECT * FROM marts.monthly_kpis WHERE month >= DATE '2017-01-01' ORDER BY month")
    dvr = q("SELECT * FROM marts.delay_vs_review ORDER BY delay_bucket")
    states = q("SELECT * FROM marts.state_performance WHERE orders >= 300 ORDER BY late_rate")
    cause = q("SELECT * FROM marts.lateness_root_cause WHERE cause <> 'Unknown'")
    rep = q("SELECT * FROM marts.repurchase_by_experience")
    cats = q("SELECT * FROM marts.category_performance")
    delays = q("SELECT delay_days, promised_days, delivery_days FROM marts.fct_orders WHERE is_measurable_delivery")
    tot = q("""SELECT count(*) AS orders, count(DISTINCT customer_unique_id) AS customers,
                      sum(payment_value) FILTER (WHERE status NOT IN ('canceled','unavailable')) AS gmv,
                      avg(is_late::INT) FILTER (WHERE is_measurable_delivery) AS late_rate,
                      avg(review_score) AS avg_review,
                      avg(review_score) FILTER (WHERE is_measurable_delivery AND is_late) AS review_late,
                      avg(review_score) FILTER (WHERE is_measurable_delivery AND NOT is_late) AS review_on_time,
                      avg((review_score <= 2)::INT) FILTER (WHERE is_measurable_delivery AND is_late) AS neg_late,
                      avg((review_score <= 2)::INT) FILTER (WHERE is_measurable_delivery AND NOT is_late) AS neg_on_time
               FROM marts.fct_orders""").iloc[0]
    repeat = q("SELECT avg((n_orders > 1)::INT) AS r FROM marts.dim_customers").r.iat[0]
    late_share_reviews = q("""SELECT sum((is_late AND review_score <= 2)::INT) / sum((review_score <= 2)::INT) AS s
                              FROM marts.fct_orders WHERE is_measurable_delivery AND review_score IS NOT NULL""").s.iat[0]
    con.close()

    # 1. punctuality vs satisfaction ------------------------------------------------------------
    fig, ax = plt.subplots(figsize=(8.5, 4.2))
    labels = [b.split(". ")[1].replace(" days ", " days\n") for b in dvr.delay_bucket]
    colors = [SERIES[0] if "early" in b else SERIES[1] for b in dvr.delay_bucket]
    bars = ax.bar(labels, dvr.avg_review, color=colors, width=0.62)
    for b_, v, n in zip(bars, dvr.avg_review, dvr.orders):
        ax.text(b_.get_x() + b_.get_width() / 2, v + 0.06, f"{v:.1f}★", ha="center", fontsize=9, color=TEXT_2)
        ax.text(b_.get_x() + b_.get_width() / 2, 0.15, f"{n:,}", ha="center", fontsize=7.5, color="white")
    ax.set(ylim=(0, 5.2), ylabel="Average review score (1-5)",
           title="Olist (real data): one late delivery wipes out customer satisfaction")
    ax.tick_params(axis="x", labelsize=8.5)
    ax.grid(axis="x", visible=False)
    save(fig, rp.figures_dir / "olist_delay_vs_review.png")

    # 2. activity and late rate — two panels, never a dual axis ---------------------------------
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(9, 5.4), sharex=True, gridspec_kw={"height_ratios": [1.2, 1]})
    kpi["month"] = pd.to_datetime(kpi["month"])
    a1.bar(kpi.month, kpi.orders, width=22, color=SERIES[0])
    a1.set(ylabel="Orders", title="Monthly orders and late-delivery rate (Olist, real data)")
    a1.grid(axis="x", visible=False)
    a2.plot(kpi.month, kpi.late_rate, color=SERIES[1], marker="o", ms=4)
    a2.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    a2.set(ylabel="Late deliveries")
    peak = kpi.loc[kpi.late_rate.idxmax()]
    a2.annotate(f"{peak.month:%b %Y}: {peak.late_rate:.0%}", (peak.month, peak.late_rate), xytext=(12, -4),
                textcoords="offset points", fontsize=9, color=TEXT_2)
    kpi["month"] = pd.to_datetime(kpi["month"])
    bf = kpi[kpi.month == pd.Timestamp("2017-11-01")]
    if len(bf):
        a1.annotate("Black Friday 2017", (bf.month.iat[0], bf.orders.iat[0]), xytext=(-118, -2),
                    textcoords="offset points", fontsize=9, color=TEXT_2)
    a2.xaxis.set_major_locator(matplotlib.dates.MonthLocator(bymonth=[1, 4, 7, 10]))
    a2.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%b %Y"))
    save(fig, rp.figures_dir / "olist_monthly.png")

    # 3. geography ---------------------------------------------------------------------------
    fig, ax = plt.subplots(figsize=(8, 6))
    worst = set(states.nlargest(5, "late_rate").customer_state)
    ax.barh(states.customer_state, states.late_rate,
            color=[SERIES[1] if s in worst else SERIES[0] for s in states.customer_state], height=0.65)
    for y_, (r, d, km) in enumerate(zip(states.late_rate, states.avg_delivery_days, states.median_distance_km)):
        ax.text(r + 0.003, y_, f"{r:.0%} · {d:.0f} days · {km:,.0f} km", va="center", fontsize=8, color=TEXT_2)
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    ax.set(xlabel="Late-delivery rate", xlim=(0, states.late_rate.max() * 1.55),
           title="Late deliveries by customer state (≥ 300 orders)")
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", labelsize=8.5)
    save(fig, rp.figures_dir / "olist_states.png")

    # 4. promise vs reality -----------------------------------------------------------------
    fig, ax = plt.subplots(figsize=(8, 3.8))
    d = delays.delay_days.clip(-45, 30)
    bins = np.arange(-45, 31, 1)
    ax.hist(d[d <= 0], bins=bins, color=SERIES[0], label="On time / early")
    ax.hist(d[d > 0], bins=bins, color=SERIES[1], label="Late")
    ax.axvline(0, color=CRITICAL, lw=1)
    med = float(delays.delay_days.median())
    ax.annotate(f"Median: delivered {abs(med):.0f} days\nbefore the promised date", (med, ax.get_ylim()[1] * 0.85),
                xytext=(-160, 0), textcoords="offset points", fontsize=9, color=TEXT_2,
                arrowprops=dict(arrowstyle="-", color=NEUTRAL, lw=0.8))
    ax.set(xlabel="Days between promised and actual delivery (negative = early; tails grouped at -45 / +30)",
           ylabel="Orders",
           title=f"Olist promises very conservative dates — yet {tot.late_rate:.0%} of orders still arrive late")
    ax.legend(loc="upper right")
    save(fig, rp.figures_dir / "olist_promise_vs_actual.png")

    on_time = rep[rep.first_delivery == "On time"]
    late = rep[rep.first_delivery == "Late"]
    insights = {
        "orders": int(tot.orders), "customers": int(tot.customers), "gmv_brl": round(float(tot.gmv), 0),
        "period": "Jan 2017 – Aug 2018",
        "late_rate": round(float(tot.late_rate), 4), "avg_review": round(float(tot.avg_review), 3),
        "review_on_time": round(float(tot.review_on_time), 2), "review_late": round(float(tot.review_late), 2),
        "negative_share_on_time": round(float(tot.neg_on_time), 4), "negative_share_late": round(float(tot.neg_late), 4),
        "late_share_of_negative_reviews": round(float(late_share_reviews), 4),
        "repeat_customer_share": round(float(repeat), 4),
        "repurchase_180d_on_time_first": round(float((on_time.customers * on_time.repurchase_rate_180d).sum()
                                                     / on_time.customers.sum()), 4),
        "repurchase_180d_late_first": round(float((late.customers * late.repurchase_rate_180d).sum()
                                                  / late.customers.sum()), 4),
        "median_days_early": round(abs(med), 1),
        "median_promised_days": round(float(delays.promised_days.median()), 1),
        "median_delivery_days": round(float(delays.delivery_days.median()), 1),
        "worst_month": f"{peak.month:%b %Y}", "worst_month_late_rate": round(float(peak.late_rate), 4),
        "late_cause_carrier_share": round(float(cause.set_index("cause").late_orders.get("Carrier delay", 0)
                                                / cause.late_orders.sum()), 4),
        "sp_late_rate": float(states.set_index("customer_state").late_rate.get("SP", np.nan)),
        "worst_states": states.nlargest(3, "late_rate")[["customer_state", "late_rate", "avg_delivery_days"]]
                              .to_dict(orient="records"),
        "worst_category_by_review": cats.nsmallest(1, "avg_review")[["category", "avg_review", "late_rate"]]
                                        .to_dict(orient="records")[0],
    }
    (rp.reports_dir / "olist_insights.json").write_text(json.dumps(insights, indent=2, default=str))
    log.info("Olist: %s orders | late %.1f%% | review %.2f on time vs %.2f late | repeat customers %.1f%%",
             f"{insights['orders']:,}", 100 * insights["late_rate"], insights["review_on_time"],
             insights["review_late"], 100 * insights["repeat_customer_share"])


if __name__ == "__main__":
    main()
