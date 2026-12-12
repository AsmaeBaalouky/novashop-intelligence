"""Executive report on the real datasets (Olist + ULB), generated from the pipeline's JSON outputs."""

from __future__ import annotations

import json
from datetime import date

from novashop.config import get_logger
from novashop.real.paths import get_real_paths

log = get_logger("real-report")


def n(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ")


def pct(x: float, d: int = 0) -> str:
    return f"{100 * x:.{d}f} %".replace(".", ",")


def num(x: float, d: int = 2) -> str:
    return f"{x:.{d}f}".replace(".", ",")


def main() -> None:
    r = get_real_paths().reports_dir
    ins = json.loads((r / "olist_insights.json").read_text())
    dm = json.loads((r / "delivery_metrics.json").read_text())
    cf = json.loads((r / "card_fraud_metrics.json").read_text())
    dq = json.loads((r / "data_quality.json").read_text())

    m = dm["models"]
    rule, lr, gb = m["rule_slack"], m["logistic_regression"], m["lightgbm"]
    b_rule = dm["business"]["rule_slack"]
    cl, cg, none = cf["models"]["logistic_regression"], cf["models"]["lightgbm"], cf["no_screening"]
    dq_rows = "\n".join(f"| {c['description']} | {n(c['failing_rows'])} |" for c in dq if c["layer"] == "raw")
    n_checks = sum(1 for c in dq if c["layer"] != "raw")
    ws = ins["worst_states"]

    fr_months = {"Jan": "janv.", "Feb": "févr.", "Mar": "mars", "Apr": "avr.", "May": "mai", "Jun": "juin",
                 "Jul": "juil.", "Aug": "août", "Sep": "sept.", "Oct": "oct.", "Nov": "nov.", "Dec": "déc."}
    for key in ("period", "worst_month"):
        for en, fr in fr_months.items():
            ins[key] = ins[key].replace(en, fr)

    md = f"""# Données réelles — Olist (e-commerce) & ULB (fraude carte)

*Généré automatiquement le {date.today():%d/%m/%Y} par `make real` · aucune donnée simulée dans ce rapport*

| Jeu de données | Contenu | Source |
|---|---|---|
| **Olist** | {n(ins['orders'])} vraies commandes, {n(ins['customers'])} clients, {ins['period']}, {n(ins['gmv_brl'])} BRL de ventes | Publication officielle d'Olist (licence MIT) |
| **ULB Credit Card Fraud** | 284 807 vraies transactions de porteurs européens sur 2 jours, 492 fraudes | Université Libre de Bruxelles (licence ODbL) |

## Synthèse

1. **Le retard de livraison est le premier ennemi de la satisfaction.** Note moyenne de
   {num(ins['review_on_time'])}★ quand le colis arrive à temps, **{num(ins['review_late'])}★** quand il est en retard.
   Les avis négatifs (1-2★) passent de {pct(ins['negative_share_on_time'])} à {pct(ins['negative_share_late'])} ;
   les retards ne concernent que {pct(ins['late_rate'], 1)} des commandes mais génèrent
   **{pct(ins['late_share_of_negative_reviews'])} de tous les avis négatifs**.
2. **{pct(ins['late_cause_carrier_share'])} des retards viennent du transporteur**, le reste de vendeurs qui expédient
   après leur date limite. Les États du Nord-Est sont les plus touchés ({ws[0]['customer_state']} : {pct(ws[0]['late_rate'])} de
   retards, contre {pct(ins['sp_late_rate'])} à São Paulo).
3. **Olist promet des délais très prudents** (médiane promise : {num(ins['median_promised_days'], 0)} jours, livraison réelle :
   {num(ins['median_delivery_days'], 0)} jours), mais la marge ne protège pas des crises : {pct(ins['worst_month_late_rate'])}
   de retards en {ins['worst_month']}.
4. **La fidélité est quasi inexistante** : seuls {pct(ins['repeat_customer_share'], 1)} des clients commandent deux fois.
   Un modèle de churn n'aurait aucun sens ici ; c'est pourquoi le projet prédit plutôt **les retards**.
5. **Fraude carte** : LightGBM détecte {pct(cg['decision']['recall'])} des fraudes avec {pct(cg['decision']['precision'])}
   de précision et réduit le coût de la fraude de **{pct(1 - cg['decision']['total_cost_eur'] / none['total_cost_eur'])}**
   sur la période de test.

## 1. Qualité des données : les vrais défauts trouvés

Personne n'a « planté » ces défauts : ils ont été découverts en profilant l'export. Tous sont traités
dans la couche staging, puis {n_checks} contrôles bloquants vérifient le résultat.

| Défaut constaté dans la source | Lignes |
|---|---:|
{dq_rows}

Le piège principal : **`customer_id` change à chaque commande**. Le vrai client est `customer_unique_id`.
Une analyse de fidélité construite sur `customer_id` conclurait à 0 % de clients récurrents.

## 2. Analyse

![Retard vs avis](figures/olist_delay_vs_review.png)

![Activité](figures/olist_monthly.png)

![Promesse vs réalité](figures/olist_promise_vs_actual.png)

![États](figures/olist_states.png)

## 3. Prédire les retards au moment de l'achat

* Population : commandes livrées et mesurables. Découpage chronologique : entraînement ≤ 2017
  ({n(dm['train_rows'])} commandes), validation T1 2018 ({n(dm['valid_rows'])}), test avril-août 2018 ({n(dm['test_rows'])}).
* Taux de retard : {pct(dm['late_rate']['train'], 1)} (entraînement), **{pct(dm['late_rate']['valid'], 1)} (validation,
  crise logistique)**, {pct(dm['late_rate']['test'], 1)} (test). La distribution change fortement d'une période à l'autre.
* Variable clé construite : la **marge de sécurité** (« slack ») = délai promis − temps réellement mis par la même
  route (État vendeur → État client) sur les 90 jours précédents.

| Approche | ROC-AUC | PR-AUC | Lift top 10 % | Retards captés dans le top 10 % |
|---|---:|---:|---:|---:|
| **Règle « marge de sécurité »** | **{num(rule['roc_auc'], 3)}** | **{num(rule['pr_auc'], 3)}** | **{num(rule['lift_top10'])}** | **{pct(rule['late_captured_top10'])}** |
| Régression logistique | {num(lr['roc_auc'], 3)} | {num(lr['pr_auc'], 3)} | {num(lr['lift_top10'])} | {pct(lr['late_captured_top10'])} |
| LightGBM (choisi en validation) | {num(gb['roc_auc'], 3)} | {num(gb['pr_auc'], 3)} | {num(gb['lift_top10'])} | {pct(gb['late_captured_top10'])} |

<sub>PR-AUC d'un classement aléatoire : {num(dm['random_pr_auc'], 3)}.</sub>

**Lecture honnête, et c'est le résultat le plus intéressant du projet.** En validation (T1 2018), LightGBM
était le meilleur (PR-AUC {num(dm['validation_pr_auc']['lightgbm'], 3)} contre {num(dm['validation_pr_auc']['rule_slack'], 3)}
pour la règle). En test, c'est l'inverse : le modèle a appris des signaux propres à la crise de début 2018
(taux de retard national récent, États touchés) qui ne valaient plus quelques mois plus tard. La règle
métier, construite sur une seule variable bien pensée, généralise mieux.

**Recommandation :** déployer la règle tout de suite (simple, explicable, robuste). Signaler les 10 % de commandes
les plus risquées concentre {pct(b_rule['late_rate_flagged'])} de retards contre {pct(b_rule['late_rate_others'])} pour les autres :
c'est là qu'il faut prévenir le client, choisir un transporteur plus rapide ou relancer le vendeur. Le modèle ML
reviendra avec davantage d'historique et un suivi de dérive.

![Gain](figures/delivery_gain_curve.png)

![SHAP](figures/delivery_shap_importance.png)

## 4. Fraude carte bancaire (ULB)

* Les variables V1 à V28 sont des composantes anonymisées par la banque : impossible d'écrire des règles
  métier, la référence est donc une régression logistique.
* Découpage chronologique : 60 % / 20 % (choix du seuil) / 20 % (test : {n(cf['test_transactions'])} transactions,
  **{cf['test_frauds']} fraudes**). Avec si peu de fraudes, chaque métrique est donnée avec un intervalle de confiance
  à 95 % (bootstrap).

| Stratégie | PR-AUC [IC 95 %] | Alertes | Rappel | Précision | Coût total |
|---|---|---:|---:|---:|---:|
| Aucun contrôle | – | 0 | 0 % | – | {n(none['total_cost_eur'])} € |
| Régression logistique | {num(cl['pr_auc'])} [{num(cl['pr_auc_ci95'][0])} ; {num(cl['pr_auc_ci95'][1])}] | {n(cl['decision']['flagged'])} | {pct(cl['decision']['recall'])} | {pct(cl['decision']['precision'])} | {n(cl['decision']['total_cost_eur'])} € |
| **LightGBM** | **{num(cg['pr_auc'])} [{num(cg['pr_auc_ci95'][0])} ; {num(cg['pr_auc_ci95'][1])}]** | **{n(cg['decision']['flagged'])}** | **{pct(cg['decision']['recall'])}** | **{pct(cg['decision']['precision'])}** | **{n(cg['decision']['total_cost_eur'])} €** |

Les montants sont faibles car le jeu ne couvre que deux jours ; c'est le **ratio** qui compte. LightGBM lève
{n(cl['decision']['flagged'] - cg['decision']['flagged'])} alertes de moins que la régression logistique pour un rappel équivalent.

![PR](figures/card_fraud_precision_recall.png)

## 5. Ce que les données réelles ont appris par rapport à la simulation

* Les vrais défauts sont différents de ceux qu'on imagine (zip codes sans zéro initial, BOM UTF-8,
  identifiant client par commande, horodatages impossibles).
* Les performances réelles sont plus modestes et **la dérive temporelle domine** : un modèle excellent en validation
  peut perdre contre une règle simple quelques mois plus tard.
* Une bonne variable métier vaut souvent plus qu'un modèle plus complexe.
"""
    (r / "RAPPORT_DONNEES_REELLES.md").write_text(md, encoding="utf-8")
    log.info("Report written to %s", r / "RAPPORT_DONNEES_REELLES.md")


if __name__ == "__main__":
    main()
