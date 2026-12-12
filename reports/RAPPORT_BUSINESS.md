# NovaShop — Rapport d'analyse client & risque

*Généré automatiquement le 05/12/2026 par `make report` · période analysée : Jan 2024 – Dec 2025*

> **Note.** Données simulées par un générateur comportemental (voir README). Les chiffres
> illustrent la méthode ; la démarche est identique sur des données réelles.

## Synthèse pour la direction

| Indicateur | Valeur |
|---|---|
| Chiffre d'affaires reconnu (2 ans) | **25,6 M€** |
| Croissance 2025 vs 2024 | **+153 %** |
| Taux de marge brute | 21,2 % |
| Clients acheteurs | 22 354 |
| Part du CA 2025 réalisée au T4 | 33 % |
| Rétention des cohortes à M+1 / M+6 / M+12 | 39 % / 27 % / 20 % |
| Pertes de fraude (chargebacks, 2 ans) | 758 k€ |

**Cinq recommandations, chiffrées :**

1. **Fiabiliser la livraison pendant le pic de fin d'année.** Le taux de retard passe de
   9,4 % à 15,7 % en novembre-décembre, précisément quand
   on recrute le plus de nouveaux clients. Un premier colis en retard fait chuter le réachat à 90 jours
   de 71 % à 52 %
   (**−19 points**).
2. **Réallouer le budget d'acquisition.** Un client `referral` génère
   299 € de marge sur 180 jours, contre 109 €
   pour `paid_social` — un écart de ×2,7
   à comparer au coût d'acquisition de chaque canal.
3. **Lancer une campagne de rétention ciblée par le modèle de churn.** Contacter les
   6 430 clients (51 % de la base active) au plus fort
   risque × valeur rapporte **89 k€ de marge nette préservée par campagne**.
   Avec le même nombre de contacts, une règle « jours depuis la dernière commande » rapporte
   39 k€ et un ciblage aléatoire
   30 k€.
4. **Remplacer les règles anti-fraude par le modèle.** Sur le trimestre de test, le coût total de la fraude
   (pertes + revues manuelles + clients bloqués à tort) passe de 76 k€
   à **16 k€**, en levant 713 alertes au lieu de
   1 931.
5. **Protéger les segments Champions et Loyal**, qui pèsent 66 % du chiffre
   d'affaires pour 40 % des clients.

## 1. Ingénierie des données

Pipeline `raw → staging → marts` dans DuckDB, entièrement en SQL versionné, protégé par
**20 contrôles qualité** (unicité, intégrité référentielle, bornes, rapprochement financier
paiement ↔ panier). **1 953 défauts** des systèmes sources ont été détectés et traités
explicitement : lignes rejouées par l'ingestion, deux formats de date, prix négatifs mis en
quarantaine, avis modifiés, coûts produit manquants imputés et signalés. Détail : `reports/data_quality.md`.

## 2. Analyse descriptive

![Revenue](figures/revenue_monthly.png)

![Cohorts](figures/cohort_retention.png)

La rétention se stabilise autour de 27 % à six mois : la base active se renouvelle
vite, ce qui rend la qualité de la première expérience déterminante.

![Experience](figures/first_order_experience.png)

![Channels](figures/channel_value.png)

![RFM](figures/rfm_segments.png)

## 3. Prédiction du churn (90 jours)

* **Population** : customers with a purchase in the last 180 days — 33 914 lignes d'entraînement (4 photos trimestrielles),
  12 713 clients en test hors période (photo du 2025-09-30).
* **Taux de churn** : 44,3 % en test.

| Modèle | ROC-AUC | PR-AUC | Lift top 10 % |
|---|---:|---:|---:|
| Règle « récence » | 0.681 | 0.632 | 1.70 |
| Régression logistique | 0.720 | 0.672 | 1.78 |
| **LightGBM** | **0.727** | **0.684** | **1.86** |

Lecture honnête : le gradient boosting ne bat la régression logistique que de peu. Le gain métier
vient surtout du **ciblage risque × valeur** et du choix du volume de contacts par la courbe de profit
(valeur d'un client retenu = sa marge des 6 derniers mois projetée sur les 6 suivants ;
hypothèses : 8 € par contact, 25 %
de churners retenus).

![Profit](figures/churn_profit_curve.png)

Principaux facteurs (SHAP) : Days since last order, Acquisition channel, Last order delivered late, Usual days between orders, Number of orders.

![SHAP churn](figures/churn_shap_importance.png)

![Calibration](figures/churn_calibration.png)

## 4. Détection de fraude au paiement

* Découpage chronologique : entraînement → validation (choix du seuil) → test (after 2025-09-30).
* 27 745 transactions en test, dont 1,15 % frauduleuses.
* **PR-AUC 0.88** (un classement aléatoire obtiendrait 0.01) · ROC-AUC 0.986.

| Stratégie | Alertes | Rappel | Précision | Coût total |
|---|---:|---:|---:|---:|
| Aucun contrôle | 0 | 0 % | – | 176 199 € |
| Règles manuelles | 1 931 | 52 % | 9 % | 76 087 € |
| **LightGBM + seuil optimisé** | **713** | **89 %** | **40 %** | **16 178 €** |

Rappel par mécanisme : prise de contrôle de compte 78 %,
réseaux de faux comptes 97 %. Les prises de contrôle restent les plus
difficiles : le fraudeur hérite de l'historique d'un vrai client.

![PR](figures/fraud_precision_recall.png)

![Cost](figures/fraud_cost_comparison.png)

![SHAP fraud](figures/fraud_shap_importance.png)

## 5. Limites et prochaines étapes

* Données simulées : les signaux de fraude y sont plus nets qu'en production (PR-AUC typique
  en conditions réelles : 0,3 à 0,7). Prochaine étape : rejouer le pipeline sur un jeu public (Olist, IEEE-CIS).
* L'effet du retard de livraison est une **corrélation** observée ; un test A/B (ex. livraison
  express offerte aux nouveaux clients en novembre) mesurerait l'effet causal.
* Le taux de succès de la campagne de rétention (25 %) est une hypothèse,
  à mesurer avec un groupe témoin (uplift modeling).
* En production : réentraînement mensuel, suivi de dérive (PSI) des variables, monitoring du taux d'alertes.
