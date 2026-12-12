"""NovaShop Intelligence — interactive dashboard.

    streamlit run dashboard/app.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import duckdb
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from novashop.config import get_paths  # noqa: E402

BLUE, ORANGE, AQUA, GREY = "#257de0", "#f47230", "#00b894", "#9c9c9c"
BLUES = ["#eaf2fc", "#c3dbf7", "#8fbdf0", "#5b9ee8", "#257de0", "#1c62b2", "#134784"]
PATHS = get_paths()

st.set_page_config(page_title="NovaShop Intelligence", page_icon="📊", layout="wide")
st.markdown("""<style>
  .block-container {padding-top: 1.6rem;}
  [data-testid="stMetricValue"] {font-size: 1.7rem;}
</style>""", unsafe_allow_html=True)


@st.cache_data
def sql(query: str) -> pd.DataFrame:
    with duckdb.connect(str(PATHS.warehouse), read_only=True) as con:
        return con.execute(query).df()


@st.cache_data
def metrics(name: str) -> dict:
    return json.loads((PATHS.reports_dir / f"{name}.json").read_text())


def layout(fig: go.Figure, h: int = 360) -> go.Figure:
    fig.update_layout(height=h, margin=dict(l=10, r=10, t=40, b=10), plot_bgcolor="white",
                      font=dict(family="Inter, sans-serif", size=12), legend_title_text="",
                      hoverlabel=dict(bgcolor="white"))
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(gridcolor="#eeeeee")
    return fig


def fmt_eur(x: float) -> str:
    return f"{x / 1e6:.1f} M€" if abs(x) >= 1e6 else f"{x / 1e3:.0f} k€"


ins, churn_m, fraud_m = metrics("insights"), metrics("churn_metrics"), metrics("fraud_metrics")

st.title("NovaShop Intelligence")
st.caption(f"Plateforme d'analyse client & risque · {ins['period']} · données simulées")

REAL = PATHS.reports_dir / "real"
tab1, tab2, tab3, tab4, tab5 = st.tabs(["📈 Vue d'ensemble", "👥 Clients", "🔮 Churn", "🛡️ Fraude",
                                        "🌍 Données réelles"])

# ============================================================================ overview
with tab1:
    kpi = sql("SELECT * FROM marts.monthly_kpis ORDER BY month")
    last, prev = kpi.iloc[-1], kpi.iloc[-13]
    c = st.columns(5)
    c[0].metric("CA total", fmt_eur(ins["revenue_total_eur"]), f"+{ins['yoy_growth']:.0%} vs 2024")
    c[1].metric("Clients acheteurs", f"{ins['customers']:,}".replace(",", " "))
    c[2].metric("Panier moyen (déc.)", f"{last.aov:.0f} €", f"{last.aov / prev.aov - 1:+.1%} sur un an")
    c[3].metric("Marge brute", f"{ins['gross_margin_rate']:.1%}")
    c[4].metric("Retards (pic Nov-Déc)", f"{ins['late_rate_peak']:.1%}",
                f"{ins['late_rate_peak'] - ins['late_rate_rest']:+.1%} vs reste de l'année", delta_color="inverse")

    left, right = st.columns([3, 2])
    fig = px.bar(kpi, x="month", y="revenue", labels={"month": "", "revenue": "CA (€)"},
                 title="Chiffre d'affaires mensuel", color_discrete_sequence=[BLUE])
    left.plotly_chart(layout(fig), width="stretch")
    fig = px.line(kpi, x="month", y=["new_customers", "active_customers"], title="Clients actifs et nouveaux",
                  labels={"month": "", "value": "clients", "variable": ""}, color_discrete_sequence=[ORANGE, BLUE])
    fig.for_each_trace(lambda t: t.update(name={"new_customers": "Nouveaux", "active_customers": "Actifs"}[t.name]))
    right.plotly_chart(layout(fig), width="stretch")

    exp = sql("SELECT * FROM marts.first_order_experience WHERE first_review <> 'No review'")
    fig = px.bar(exp, x="first_review", y="repurchase_rate_90d", color="first_delivery", barmode="group",
                 title="Réachat à 90 jours selon la première expérience",
                 labels={"first_review": "Avis sur la 1re commande", "repurchase_rate_90d": "Taux de réachat"},
                 color_discrete_map={"On time": BLUE, "Late delivery": ORANGE},
                 category_orders={"first_review": ["Positive (4-5)", "Neutral (3)", "Negative (1-2)"],
                                  "first_delivery": ["On time", "Late delivery"]})
    fig.update_yaxes(tickformat=".0%")
    st.plotly_chart(layout(fig), width="stretch")
    st.info(f"**Insight :** un premier colis en retard fait passer le réachat à 90 jours de "
            f"{ins['repurchase_90d_on_time_first']:.0%} à {ins['repurchase_90d_late_first']:.0%}. "
            f"Or le taux de retard grimpe à {ins['late_rate_peak']:.0%} pendant le pic où l'on recrute le plus.")

# ============================================================================ customers
with tab2:
    coh = sql("SELECT * FROM marts.cohort_retention WHERE month_offset BETWEEN 1 AND 12 "
              "AND cohort_month <= DATE '2025-06-01'")
    mat = coh.pivot(index="cohort_month", columns="month_offset", values="retention_rate")
    mat.index = pd.to_datetime(mat.index).strftime("%b %Y")
    fig = px.imshow(mat, color_continuous_scale=BLUES, zmin=0, zmax=0.5, text_auto=".0%", aspect="auto",
                    labels=dict(x="Mois après le 1er achat", y="Cohorte", color="Rétention"),
                    title="Rétention par cohorte d'acquisition")
    st.plotly_chart(layout(fig, 520), width="stretch")

    left, right = st.columns(2)
    rfm = sql("SELECT segment, count(*) AS clients, sum(monetary) AS ca, avg(recency_days) AS recence "
              "FROM marts.rfm GROUP BY 1 ORDER BY ca")
    fig = px.bar(rfm, x="ca", y="segment", orientation="h", title="Segments RFM — CA cumulé",
                 hover_data={"clients": ":,", "recence": ":.0f"}, labels={"ca": "CA (€)", "segment": ""},
                 color_discrete_sequence=[BLUE])
    left.plotly_chart(layout(fig), width="stretch")
    ch = sql("SELECT * FROM marts.channel_performance ORDER BY margin_180d_per_customer")
    fig = px.bar(ch, x="margin_180d_per_customer", y="acquisition_channel", orientation="h",
                 hover_data={"repeat_rate_180d": ":.0%", "customers": ":,"},
                 title="Marge par client à 180 jours, par canal", color_discrete_sequence=[BLUE],
                 labels={"margin_180d_per_customer": "Marge (€)", "acquisition_channel": ""})
    right.plotly_chart(layout(fig), width="stretch")

# ============================================================================ churn
with tab3:
    m = churn_m["models"]
    c = st.columns(4)
    c[0].metric("ROC-AUC (test hors période)", f"{m['lightgbm']['roc_auc']:.3f}",
                f"{m['lightgbm']['roc_auc'] - m['rule_recency']['roc_auc']:+.3f} vs règle")
    c[1].metric("Lift top 10 %", f"×{m['lightgbm']['lift_top10']:.2f}")
    c[2].metric("Clients à contacter", f"{churn_m['campaign']['LightGBM']['customers_targeted']:,}".replace(",", " "))
    c[3].metric("Marge préservée / campagne", fmt_eur(churn_m["campaign"]["LightGBM"]["net_profit_eur"]))

    scores = sql("SELECT * FROM ml.churn_scores")
    left, right = st.columns([2, 3])
    band = scores.groupby("risk_band", as_index=False).agg(clients=("customer_id", "count"),
                                                         valeur=("value_at_risk_eur", "sum"))
    fig = px.bar(band, x="risk_band", y="valeur", text="clients", title="Marge à risque par niveau de risque",
                 category_orders={"risk_band": ["Low", "Medium", "High", "Critical"]},
                 labels={"risk_band": "", "valeur": "Marge à risque (€)"}, color_discrete_sequence=[BLUE])
    fig.update_traces(texttemplate="%{text:,} clients", textposition="outside")
    left.plotly_chart(layout(fig), width="stretch")
    right.image(str(PATHS.figures_dir / "churn_profit_curve.png"), width="stretch")

    st.subheader("Liste de ciblage CRM")
    f1, f2 = st.columns([1, 3])
    minp = f1.slider("Probabilité de churn minimale", 0.0, 1.0, 0.5, 0.05)
    channels = f2.multiselect("Canal d'acquisition", sorted(scores.acquisition_channel.unique()))
    view = scores[scores.churn_probability >= minp]
    if channels:
        view = view[view.acquisition_channel.isin(channels)]
    st.dataframe(view.sort_values("value_at_risk_eur", ascending=False)
                 [["customer_id", "churn_probability", "risk_band", "value_at_risk_eur", "top_reasons",
                   "recency_days", "n_orders", "acquisition_channel"]].head(500),
                 width="stretch", hide_index=True,
                 column_config={"churn_probability": st.column_config.ProgressColumn("Risque", min_value=0, max_value=1),
                                "value_at_risk_eur": st.column_config.NumberColumn("Marge à risque", format="%.0f €")})
    st.download_button("Exporter la liste (CSV)", view.to_csv(index=False), "churn_targets.csv")

# ============================================================================ fraud
with tab4:
    preds = sql("SELECT * FROM ml.fraud_test_predictions")
    rc = fraud_m["cost_assumptions"]["review_cost_eur"]
    fc = fraud_m["cost_assumptions"]["friction_cost_eur"]
    st.markdown("Ajustez le seuil d'alerte et observez l'arbitrage **fraude manquée ↔ revues manuelles** "
                f"(revue = {rc:.0f} €, client légitime bloqué = {fc:.0f} €). Trimestre de test, hors entraînement.")
    thr = st.slider("Seuil de probabilité de fraude", 0.001, 0.9, float(fraud_m["threshold"]), 0.001, format="%.3f")
    flag = preds.fraud_probability >= thr
    y = preds.is_fraud == 1
    missed = preds.amount_eur[y & ~flag].sum()
    cost = missed + flag.sum() * rc + (~y & flag).sum() * fc
    c = st.columns(5)
    c[0].metric("Alertes", f"{flag.sum():,}".replace(",", " "), f"{flag.mean():.1%} des paiements", delta_color="off")
    c[1].metric("Fraude détectée (rappel)", f"{(y & flag).sum() / y.sum():.1%}")
    c[2].metric("Précision des alertes", f"{(y & flag).sum() / max(1, flag.sum()):.1%}")
    c[3].metric("Fraude manquée", fmt_eur(missed))
    c[4].metric("Coût total", fmt_eur(cost),
                f"{cost - fraud_m['scenarios']['rules_baseline']['total_cost_eur']:+,.0f} € vs règles".replace(",", " "),
                delta_color="inverse")

    left, right = st.columns(2)
    sweep = pd.DataFrame({"seuil": [i / 1000 for i in range(1, 900, 3)]})
    sweep["coût"] = [preds.amount_eur[y & (preds.fraud_probability < t)].sum()
                     + (preds.fraud_probability >= t).sum() * rc
                     + (~y & (preds.fraud_probability >= t)).sum() * fc for t in sweep.seuil]
    fig = px.line(sweep, x="seuil", y="coût", log_x=True, title="Coût total selon le seuil",
                  color_discrete_sequence=[BLUE], labels={"coût": "Coût (€)", "seuil": "Seuil (échelle log)"})
    fig.add_vline(x=thr, line_dash="dash", line_color=GREY)
    left.plotly_chart(layout(fig), width="stretch")
    caught = preds[y].assign(détectée=flag[y]).groupby("fraud_type", as_index=False)["détectée"].mean()
    caught["fraud_type"] = caught.fraud_type.map({"account_takeover": "Prise de contrôle de compte",
                                                 "fraud_ring": "Réseau de faux comptes"})
    fig = px.bar(caught, x="fraud_type", y="détectée", title="Taux de détection par mécanisme de fraude",
                 color_discrete_sequence=[BLUE], labels={"fraud_type": "", "détectée": "Rappel"})
    fig.update_yaxes(tickformat=".0%", range=[0, 1])
    right.plotly_chart(layout(fig), width="stretch")
    st.image(str(PATHS.figures_dir / "fraud_shap_importance.png"), width=620)

# ============================================================================ real data
with tab5:
    if not (REAL / "olist_insights.json").exists():
        st.info("Lancez `make real` pour télécharger Olist et ULB et générer cette page.")
        st.stop()
    oi = json.loads((REAL / "olist_insights.json").read_text())
    dm = json.loads((REAL / "delivery_metrics.json").read_text())
    cf = json.loads((REAL / "card_fraud_metrics.json").read_text())
    st.caption("Olist : 99 000 vraies commandes d'une marketplace brésilienne (2017-2018) · "
               "ULB : 284 807 vraies transactions par carte. Aucune donnée simulée sur cette page.")
    c = st.columns(5)
    c[0].metric("Commandes Olist", f"{oi['orders']:,}".replace(",", " "))
    c[1].metric("Note si livré à temps", f"{oi['review_on_time']:.2f} ★")
    c[2].metric("Note si en retard", f"{oi['review_late']:.2f} ★",
                f"{oi['review_late'] - oi['review_on_time']:+.2f}", delta_color="normal")
    c[3].metric("Clients qui recommandent", f"{oi['repeat_customer_share']:.1%}")
    c[4].metric("Retards dus au transporteur", f"{oi['late_cause_carrier_share']:.0%}")

    with duckdb.connect(str(PATHS.warehouse.parent / "olist.duckdb"), read_only=True) as con:
        dvr = con.execute("SELECT * FROM marts.delay_vs_review ORDER BY delay_bucket").df()
        states = con.execute("SELECT * FROM marts.state_performance WHERE orders >= 300").df()
    dvr["bucket"] = dvr.delay_bucket.str.split(". ", n=1, regex=False).str[1]
    dvr["statut"] = ["Retard" if "late" in b else "À temps" for b in dvr.bucket]
    left, right = st.columns(2)
    fig = px.bar(dvr, x="bucket", y="avg_review", color="statut", title="Note moyenne selon la ponctualité",
                 hover_data={"orders": ":,", "share_negative": ":.0%"},
                 color_discrete_map={"À temps": BLUE, "Retard": ORANGE},
                 labels={"bucket": "", "avg_review": "Note moyenne", "statut": ""})
    left.plotly_chart(layout(fig), width="stretch")
    fig = px.scatter(states, x="median_distance_km", y="late_rate", size="orders", text="customer_state",
                     title="Retards par État : la distance ne fait pas tout",
                     hover_data={"avg_delivery_days": ":.1f", "avg_review": ":.2f"},
                     labels={"median_distance_km": "Distance médiane vendeur-client (km)", "late_rate": "Taux de retard"},
                     color_discrete_sequence=[BLUE])
    fig.update_traces(textposition="top center", textfont_size=9)
    fig.update_yaxes(tickformat=".0%")
    right.plotly_chart(layout(fig), width="stretch")

    st.subheader("Prédire les retards (test avril-août 2018)")
    rows = [{"Approche": {"rule_slack": "Règle « marge de sécurité »", "logistic_regression": "Régression logistique",
                          "lightgbm": "LightGBM"}[k], "ROC-AUC": v["roc_auc"], "PR-AUC": v["pr_auc"],
             "Retards captés (top 10 %)": v["late_captured_top10"]} for k, v in dm["models"].items()]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                 column_config={"Retards captés (top 10 %)": st.column_config.NumberColumn(format="percent")})
    st.warning("Sur données réelles, la règle simple bat le modèle ML hors période : LightGBM, choisi en validation "
               "pendant la crise logistique du T1 2018, a appris des signaux qui ne tenaient plus ensuite.")
    st.image(str(REAL / "figures" / "delivery_gain_curve.png"), width=640)

    st.subheader("Fraude carte bancaire (ULB)")
    g, n0 = cf["models"]["lightgbm"], cf["no_screening"]
    c = st.columns(4)
    c[0].metric("PR-AUC LightGBM", f"{g['pr_auc']:.2f}", f"IC 95 % [{g['pr_auc_ci95'][0]:.2f} ; {g['pr_auc_ci95'][1]:.2f}]",
                delta_color="off")
    c[1].metric("Fraudes détectées", f"{g['decision']['recall']:.0%}")
    c[2].metric("Précision des alertes", f"{g['decision']['precision']:.0%}")
    c[3].metric("Coût de la fraude", f"{g['decision']['total_cost_eur']:,.0f} €".replace(",", " "),
                f"{g['decision']['total_cost_eur'] / n0['total_cost_eur'] - 1:+.0%} vs aucun contrôle", delta_color="inverse")
    st.image(str(REAL / "figures" / "card_fraud_precision_recall.png"), width=560)
