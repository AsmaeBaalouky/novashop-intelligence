"""Generate the executive business report (Markdown) from the pipeline outputs.

Every number in the report is read from the JSON artefacts produced by the pipeline,
so the narrative can never drift from the data.
"""

from __future__ import annotations

import json
from datetime import date

from novashop.config import get_logger, get_paths, load_config

log = get_logger("report")


def eur(x: float, unit: str = "") -> str:
    if unit == "M":
        return f"{x / 1e6:,.1f} M€".replace(",", " ").replace(".", ",")
    if unit == "k":
        return f"{x / 1e3:,.0f} k€".replace(",", " ")
    return f"{x:,.0f} €".replace(",", " ")


def n(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ")


def pct(x: float, d: int = 0) -> str:
    return f"{100 * x:.{d}f} %".replace(".", ",")


def main() -> None:
    paths, cfg = get_paths(), load_config()
    r = paths.reports_dir
    ins = json.loads((r / "insights.json").read_text())
    ch = json.loads((r / "churn_metrics.json").read_text())
    fr = json.loads((r / "fraud_metrics.json").read_text())
    dq = json.loads((r / "data_quality.json").read_text())

    gb, lr, rule = ch["models"]["lightgbm"], ch["models"]["logistic_regression"], ch["models"]["rule_recency"]
    camp, camp_rule = ch["campaign"]["LightGBM"], ch["campaign"]["Recency rule"]
    camp_rand = ch["campaign"]["Random targeting"]
    fs = fr["scenarios"]
    raw_defects = sum(c["failing_rows"] for c in dq if c["layer"] == "raw")
    n_checks = len(dq)
    late_gap = ins["repurchase_90d_on_time_first"] - ins["repurchase_90d_late_first"]

    md = f"""# NovaShop — Rapport d'analyse client & risque

*Généré automatiquement le {date.today():%d/%m/%Y} par `make report` · période analysée : {ins['period']}*

> **Note.** Données simulées par un générateur comportemental (voir README). Les chiffres
> illustrent la méthode ; la démarche est identique sur des données réelles.

## Synthèse pour la direction

| Indicateur | Valeur |
|---|---|
| Chiffre d'affaires reconnu (2 ans) | **{eur(ins['revenue_total_eur'], 'M')}** |
| Croissance 2025 vs 2024 | **+{pct(ins['yoy_growth'])}** |
| Taux de marge brute | {pct(ins['gross_margin_rate'], 1)} |
| Clients acheteurs | {n(ins['customers'])} |
| Part du CA 2025 réalisée au T4 | {pct(ins['q4_share_2025'])} |
| Rétention des cohortes à M+1 / M+6 / M+12 | {pct(ins['retention_m1'])} / {pct(ins['retention_m6'])} / {pct(ins['retention_m12'])} |
| Pertes de fraude (chargebacks, 2 ans) | {eur(ins['fraud_loss_eur'], 'k')} |

**Cinq recommandations, chiffrées :**

1. **Fiabiliser la livraison pendant le pic de fin d'année.** Le taux de retard passe de
   {pct(ins['late_rate_rest'], 1)} à {pct(ins['late_rate_peak'], 1)} en novembre-décembre, précisément quand
   on recrute le plus de nouveaux clients. Un premier colis en retard fait chuter le réachat à 90 jours
   de {pct(ins['repurchase_90d_on_time_first'])} à {pct(ins['repurchase_90d_late_first'])}
   (**−{late_gap * 100:.0f} points**).
2. **Réallouer le budget d'acquisition.** Un client `{ins['best_channel']}` génère
   {eur(ins['best_channel_margin_180d'])} de marge sur 180 jours, contre {eur(ins['worst_channel_margin_180d'])}
   pour `{ins['worst_channel']}` — un écart de ×{str(round(ins['best_channel_margin_180d'] / ins['worst_channel_margin_180d'], 1)).replace('.', ',')}
   à comparer au coût d'acquisition de chaque canal.
3. **Lancer une campagne de rétention ciblée par le modèle de churn.** Contacter les
   {n(camp['customers_targeted'])} clients ({pct(camp['target_share'])} de la base active) au plus fort
   risque × valeur rapporte **{eur(camp['net_profit_eur'], 'k')} de marge nette préservée par campagne**.
   Avec le même nombre de contacts, une règle « jours depuis la dernière commande » rapporte
   {eur(camp_rule['net_profit_at_model_volume_eur'], 'k')} et un ciblage aléatoire
   {eur(camp_rand['net_profit_at_model_volume_eur'], 'k')}.
4. **Remplacer les règles anti-fraude par le modèle.** Sur le trimestre de test, le coût total de la fraude
   (pertes + revues manuelles + clients bloqués à tort) passe de {eur(fs['rules_baseline']['total_cost_eur'], 'k')}
   à **{eur(fs['lightgbm']['total_cost_eur'], 'k')}**, en levant {n(fs['lightgbm']['flagged'])} alertes au lieu de
   {n(fs['rules_baseline']['flagged'])}.
5. **Protéger les segments Champions et Loyal**, qui pèsent {pct(ins['top_segments_revenue_share'])} du chiffre
   d'affaires pour {pct(ins['top_segments_customer_share'])} des clients.

## 1. Ingénierie des données

Pipeline `raw → staging → marts` dans DuckDB, entièrement en SQL versionné, protégé par
**{n_checks} contrôles qualité** (unicité, intégrité référentielle, bornes, rapprochement financier
paiement ↔ panier). **{n(raw_defects)} défauts** des systèmes sources ont été détectés et traités
explicitement : lignes rejouées par l'ingestion, deux formats de date, prix négatifs mis en
quarantaine, avis modifiés, coûts produit manquants imputés et signalés. Détail : `reports/data_quality.md`.

## 2. Analyse descriptive

![Revenue](figures/revenue_monthly.png)

![Cohorts](figures/cohort_retention.png)

La rétention se stabilise autour de {pct(ins['retention_m6'])} à six mois : la base active se renouvelle
vite, ce qui rend la qualité de la première expérience déterminante.

![Experience](figures/first_order_experience.png)

![Channels](figures/channel_value.png)

![RFM](figures/rfm_segments.png)

## 3. Prédiction du churn (90 jours)

* **Population** : {ch['population']} — {n(ch['train_rows'])} lignes d'entraînement (4 photos trimestrielles),
  {n(ch['test_rows'])} clients en test hors période (photo du {cfg['churn']['test_snapshot']}).
* **Taux de churn** : {pct(ch['test_churn_rate'], 1)} en test.

| Modèle | ROC-AUC | PR-AUC | Lift top 10 % |
|---|---:|---:|---:|
| Règle « récence » | {rule['roc_auc']:.3f} | {rule['pr_auc']:.3f} | {rule['lift_top10']:.2f} |
| Régression logistique | {lr['roc_auc']:.3f} | {lr['pr_auc']:.3f} | {lr['lift_top10']:.2f} |
| **LightGBM** | **{gb['roc_auc']:.3f}** | **{gb['pr_auc']:.3f}** | **{gb['lift_top10']:.2f}** |

Lecture honnête : le gradient boosting ne bat la régression logistique que de peu. Le gain métier
vient surtout du **ciblage risque × valeur** et du choix du volume de contacts par la courbe de profit
(valeur d'un client retenu = sa marge des 6 derniers mois projetée sur les 6 suivants ;
hypothèses : {eur(cfg['churn']['campaign_cost_eur'])} par contact, {pct(cfg['churn']['campaign_success_rate'])}
de churners retenus).

![Profit](figures/churn_profit_curve.png)

Principaux facteurs (SHAP) : {', '.join(ch['top_drivers'][:5])}.

![SHAP churn](figures/churn_shap_importance.png)

![Calibration](figures/churn_calibration.png)

## 4. Détection de fraude au paiement

* Découpage chronologique : entraînement → validation (choix du seuil) → test ({fr['test_period']}).
* {n(fr['test_transactions'])} transactions en test, dont {pct(fr['test_fraud_rate'], 2)} frauduleuses.
* **PR-AUC {fr['pr_auc']:.2f}** (un classement aléatoire obtiendrait {fr['pr_auc_random']:.2f}) · ROC-AUC {fr['roc_auc']:.3f}.

| Stratégie | Alertes | Rappel | Précision | Coût total |
|---|---:|---:|---:|---:|
| Aucun contrôle | 0 | 0 % | – | {eur(fs['no_screening']['total_cost_eur'])} |
| Règles manuelles | {n(fs['rules_baseline']['flagged'])} | {pct(fs['rules_baseline']['recall'])} | {pct(fs['rules_baseline']['precision'])} | {eur(fs['rules_baseline']['total_cost_eur'])} |
| **LightGBM + seuil optimisé** | **{n(fs['lightgbm']['flagged'])}** | **{pct(fs['lightgbm']['recall'])}** | **{pct(fs['lightgbm']['precision'])}** | **{eur(fs['lightgbm']['total_cost_eur'])}** |

Rappel par mécanisme : prise de contrôle de compte {pct(fr['recall_by_fraud_type'].get('account_takeover', 0))},
réseaux de faux comptes {pct(fr['recall_by_fraud_type'].get('fraud_ring', 0))}. Les prises de contrôle restent les plus
difficiles : le fraudeur hérite de l'historique d'un vrai client.

![PR](figures/fraud_precision_recall.png)

![Cost](figures/fraud_cost_comparison.png)

![SHAP fraud](figures/fraud_shap_importance.png)

## 5. Limites et prochaines étapes

* Données simulées : les signaux de fraude y sont plus nets qu'en production (PR-AUC typique
  en conditions réelles : 0,3 à 0,7). Prochaine étape : rejouer le pipeline sur un jeu public (Olist, IEEE-CIS).
* L'effet du retard de livraison est une **corrélation** observée ; un test A/B (ex. livraison
  express offerte aux nouveaux clients en novembre) mesurerait l'effet causal.
* Le taux de succès de la campagne de rétention ({pct(cfg['churn']['campaign_success_rate'])}) est une hypothèse,
  à mesurer avec un groupe témoin (uplift modeling).
* En production : réentraînement mensuel, suivi de dérive (PSI) des variables, monitoring du taux d'alertes.
"""
    (r / "RAPPORT_BUSINESS.md").write_text(md, encoding="utf-8")
    log.info("Report written to %s", r / "RAPPORT_BUSINESS.md")


if __name__ == "__main__":
    main()
