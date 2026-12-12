# Données réelles — Olist (e-commerce) & ULB (fraude carte)

*Généré automatiquement le 05/12/2026 par `make real` · aucune donnée simulée dans ce rapport*

| Jeu de données | Contenu | Source |
|---|---|---|
| **Olist** | 99 421 vraies commandes, 96 090 clients, janv. 2017 – août 2018, 15 738 971 BRL de ventes | Publication officielle d'Olist (licence MIT) |
| **ULB Credit Card Fraud** | 284 807 vraies transactions de porteurs européens sur 2 jours, 492 fraudes | Université Libre de Bruxelles (licence ODbL) |

## Synthèse

1. **Le retard de livraison est le premier ennemi de la satisfaction.** Note moyenne de
   4,29★ quand le colis arrive à temps, **2,27★** quand il est en retard.
   Les avis négatifs (1-2★) passent de 9 % à 62 % ;
   les retards ne concernent que 6,8 % des commandes mais génèrent
   **32 % de tous les avis négatifs**.
2. **72 % des retards viennent du transporteur**, le reste de vendeurs qui expédient
   après leur date limite. Les États du Nord-Est sont les plus touchés (AL : 21 % de
   retards, contre 4 % à São Paulo).
3. **Olist promet des délais très prudents** (médiane promise : 23 jours, livraison réelle :
   10 jours), mais la marge ne protège pas des crises : 19 %
   de retards en mars 2018.
4. **La fidélité est quasi inexistante** : seuls 3,0 % des clients commandent deux fois.
   Un modèle de churn n'aurait aucun sens ici ; c'est pourquoi le projet prédit plutôt **les retards**.
5. **Fraude carte** : LightGBM détecte 75 % des fraudes avec 89 %
   de précision et réduit le coût de la fraude de **61 %**
   sur la période de test.

## 1. Qualité des données : les vrais défauts trouvés

Personne n'a « planté » ces défauts : ils ont été découverts en profilant l'export. Tous sont traités
dans la couche staging, puis 11 contrôles bloquants vérifient le résultat.

| Défaut constaté dans la source | Lignes |
|---|---:|
| Orders reviewed several times | 551 |
| review_id reused across orders | 814 |
| 'delivered' orders without a delivery date | 8 |
| Handed to carrier BEFORE being purchased (impossible timestamps) | 166 |
| Products without category | 610 |
| Products with a missing or 0 g weight | 6 |
| Categories missing from the translation table | 2 |
| Extra GPS points per zip prefix (collapsed to a median) | 981 148 |
| GPS points outside Brazil | 42 |
| Orders without any payment | 1 |
| Payments of 0 BRL | 9 |
| Zip codes that lost their leading zero (e.g. 1037 instead of 01037) | 25 022 |
| customer_id rows that are NOT distinct people (customer_id is per order) | 3 345 |

Le piège principal : **`customer_id` change à chaque commande**. Le vrai client est `customer_unique_id`.
Une analyse de fidélité construite sur `customer_id` conclurait à 0 % de clients récurrents.

## 2. Analyse

![Retard vs avis](figures/olist_delay_vs_review.png)

![Activité](figures/olist_monthly.png)

![Promesse vs réalité](figures/olist_promise_vs_actual.png)

![États](figures/olist_states.png)

## 3. Prédire les retards au moment de l'achat

* Population : commandes livrées et mesurables. Découpage chronologique : entraînement ≤ 2017
  (43 622 commandes), validation T1 2018 (20 534), test avril-août 2018 (32 314).
* Taux de retard : 5,6 % (entraînement), **12,8 % (validation,
  crise logistique)**, 4,5 % (test). La distribution change fortement d'une période à l'autre.
* Variable clé construite : la **marge de sécurité** (« slack ») = délai promis − temps réellement mis par la même
  route (État vendeur → État client) sur les 90 jours précédents.

| Approche | ROC-AUC | PR-AUC | Lift top 10 % | Retards captés dans le top 10 % |
|---|---:|---:|---:|---:|
| **Règle « marge de sécurité »** | **0,744** | **0,128** | **3,35** | **33 %** |
| Régression logistique | 0,723 | 0,106 | 2,71 | 27 % |
| LightGBM (choisi en validation) | 0,677 | 0,098 | 2,80 | 28 % |

<sub>PR-AUC d'un classement aléatoire : 0,045.</sub>

**Lecture honnête, et c'est le résultat le plus intéressant du projet.** En validation (T1 2018), LightGBM
était le meilleur (PR-AUC 0,305 contre 0,258
pour la règle). En test, c'est l'inverse : le modèle a appris des signaux propres à la crise de début 2018
(taux de retard national récent, États touchés) qui ne valaient plus quelques mois plus tard. La règle
métier, construite sur une seule variable bien pensée, généralise mieux.

**Recommandation :** déployer la règle tout de suite (simple, explicable, robuste). Signaler les 10 % de commandes
les plus risquées concentre 15 % de retards contre 3 % pour les autres :
c'est là qu'il faut prévenir le client, choisir un transporteur plus rapide ou relancer le vendeur. Le modèle ML
reviendra avec davantage d'historique et un suivi de dérive.

![Gain](figures/delivery_gain_curve.png)

![SHAP](figures/delivery_shap_importance.png)

## 4. Fraude carte bancaire (ULB)

* Les variables V1 à V28 sont des composantes anonymisées par la banque : impossible d'écrire des règles
  métier, la référence est donc une régression logistique.
* Découpage chronologique : 60 % / 20 % (choix du seuil) / 20 % (test : 56 962 transactions,
  **75 fraudes**). Avec si peu de fraudes, chaque métrique est donnée avec un intervalle de confiance
  à 95 % (bootstrap).

| Stratégie | PR-AUC [IC 95 %] | Alertes | Rappel | Précision | Coût total |
|---|---|---:|---:|---:|---:|
| Aucun contrôle | – | 0 | 0 % | – | 7 729 € |
| Régression logistique | 0,69 [0,57 ; 0,79] | 98 | 73 % | 56 % | 3 758 € |
| **LightGBM** | **0,80 [0,72 ; 0,88]** | **63** | **75 %** | **89 %** | **3 045 €** |

Les montants sont faibles car le jeu ne couvre que deux jours ; c'est le **ratio** qui compte. LightGBM lève
35 alertes de moins que la régression logistique pour un rappel équivalent.

![PR](figures/card_fraud_precision_recall.png)

## 5. Ce que les données réelles ont appris par rapport à la simulation

* Les vrais défauts sont différents de ceux qu'on imagine (zip codes sans zéro initial, BOM UTF-8,
  identifiant client par commande, horodatages impossibles).
* Les performances réelles sont plus modestes et **la dérive temporelle domine** : un modèle excellent en validation
  peut perdre contre une règle simple quelques mois plus tard.
* Une bonne variable métier vaut souvent plus qu'un modèle plus complexe.
