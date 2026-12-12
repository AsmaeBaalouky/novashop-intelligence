# NovaShop Intelligence

**Plateforme d'analyse client & risque pour un site e-commerce, de la donnée brute à l'API en production.**

![Python](https://img.shields.io/badge/Python-3.12-3776AB) ![DuckDB](https://img.shields.io/badge/DuckDB-SQL_warehouse-FFF000) ![LightGBM](https://img.shields.io/badge/LightGBM-SHAP-2c7a7b) ![FastAPI](https://img.shields.io/badge/FastAPI-API-009688) ![Streamlit](https://img.shields.io/badge/Streamlit-dashboard-FF4B4B) ![Tests](https://img.shields.io/badge/tests-23_passing-brightgreen) ![Real data](https://img.shields.io/badge/donn%C3%A9es_r%C3%A9elles-Olist_%2B_ULB-blueviolet)

NovaShop est un e-commerçant français fictif (25 000 clients, 116 000 commandes, 25,6 M€ de CA sur 2 ans).
Le projet répond à trois questions que se pose réellement une direction e-commerce :

| Question | Réponse livrée | Résultat (test hors période) |
|---|---|---|
| **Où perdons-nous nos clients, et pourquoi ?** | Cohortes, segmentation RFM, analyse de la 1re expérience | Un 1er colis en retard fait chuter le réachat à 90 j de **71 % à 52 %** |
| **Qui va partir dans les 90 jours, et faut-il agir ?** | Modèle de churn + courbe de profit de la campagne | **89 k€** de marge préservée par campagne, contre 39 k€ avec une règle simple au même volume de contacts |
| **Comment arrêter la fraude sans bloquer les bons clients ?** | Modèle de fraude avec seuil optimisé en euros | Coût de la fraude **÷ 4,7 vs les règles manuelles** (76 k€ → 16 k€ par trimestre), 2,7 fois moins d'alertes |

Le rapport complet pour la direction, généré automatiquement : **[reports/RAPPORT_BUSINESS.md](reports/RAPPORT_BUSINESS.md)**.

### Deux volets : un monde simulé, puis de vraies données

| | Volet simulé (`make all`) | **Volet données réelles (`make real`)** |
|---|---|---|
| Données | E-commerce fictif, mécanismes connus | **Olist** : 99 421 vraies commandes d'une marketplace brésilienne (2017-2018) · **ULB** : 284 807 vraies transactions par carte |
| Rôle | Démontrer toute la chaîne et vérifier que les méthodes retrouvent des effets connus | Confronter les mêmes méthodes à la réalité : vrais défauts, vraie dérive, vraies performances |
| Rapport | [RAPPORT_BUSINESS.md](reports/RAPPORT_BUSINESS.md) | **[RAPPORT_DONNEES_REELLES.md](reports/real/RAPPORT_DONNEES_REELLES.md)** |

**Ce que montrent les vraies données :**

* Un colis en retard fait tomber la note moyenne de **4,29★ à 2,27★**. Les retards ne touchent que 6,8 % des commandes, mais causent **32 % de tous les avis négatifs**, et 72 % d'entre eux viennent du transporteur.
* Seuls **3 % des clients Olist recommandent** : un modèle de churn n'aurait aucun sens. Le projet prédit donc plutôt **les retards au moment de l'achat**.
* Résultat le plus instructif : **la règle métier simple bat le machine learning hors période.** LightGBM, le meilleur en validation pendant la crise logistique du début 2018, se fait dépasser quelques mois plus tard par une seule variable bien construite (la marge entre le délai promis et le temps récent de la route). Marquer 10 % des commandes avec cette règle cible un groupe à **15 % de retards, contre 3 %** pour le reste.
* **Fraude carte (ULB)** : PR-AUC **0,80 [IC 95 % : 0,72 ; 0,88]** contre 0,69 pour la régression logistique ; 75 % des fraudes détectées avec 89 % de précision, et un coût de la fraude réduit de 61 %.

---

## Architecture

```mermaid
flowchart LR
    A[Exports sources<br/>CSV bruts, avec défauts] --> B[(DuckDB<br/>raw)]
    B -->|SQL staging<br/>typage, dédoublonnage,<br/>quarantaine| C[(staging)]
    C -->|SQL marts| D[(marts<br/>fct_orders, dim_customers,<br/>cohortes, RFM, KPI)]
    C -.-> Q{{20 contrôles<br/>qualité}}
    D -.-> Q
    D --> E[Features<br/>point-in-time]
    E --> F[Churn<br/>LightGBM]
    E --> G[Fraude<br/>LightGBM]
    F --> H[(ml.churn_scores)]
    G --> I[models/*.joblib]
    H --> J[FastAPI]
    I --> J
    D --> K[Dashboard Streamlit]
    H --> K
    D --> L[Rapport business<br/>+ figures]
```

| Couche | Ce qui s'y passe |
|---|---|
| **Données** (`data/generate.py`) | Simulateur comportemental : saisonnalité (Black Friday, soldes), canaux d'acquisition de valeur inégale, churn causé par les retards et les mauvais avis, deux mécanismes de fraude distincts, **et des défauts réalistes** dans les exports bruts. |
| **Ingénierie** (`pipeline/`, `sql/`) | Architecture médaillon dans DuckDB. Le brut est chargé en texte, tout le typage et le nettoyage sont en SQL versionné. Lignes invalides en **quarantaine** plutôt que corrigées en silence. **Contrôle qualité bloquant** : le pipeline s'arrête si un contrat est violé. |
| **Analyse** (`analytics/`) | KPI mensuels, rétention par cohorte, RFM, valeur à 180 jours par canal, impact de la première expérience. |
| **Machine learning** (`ml/`) | Features calculées à date (aucune fuite du futur, **vérifié par un test**), validation temporelle, comparaison à des baselines, explications SHAP, décisions traduites en euros. |
| **Production** (`api/`, `dashboard/`) | API REST documentée, dashboard interactif, Docker, CI GitHub Actions, 23 tests (dont 5 sur les données réelles). |

## Résultats

### 1. Ingénierie & qualité des données

Les exports bruts contiennent **1 953 défauts** volontairement réalistes. Tous sont détectés, documentés et traités :

| Défaut source | Traitement |
|---|---|
| 695 commandes rejouées par l'ingestion | Dédoublonnage sur la clé |
| 234 dates au format legacy `dd/mm/YYYY` | Double parsing explicite |
| 176 lignes avec prix ou quantité ≤ 0 | Table de quarantaine avec motif de rejet |
| 594 avis modifiés (plusieurs versions) | Dernière version conservée |
| 254 clients sans région, villes mal saisies | Normalisation, valeur `Unknown` |
| 3 coûts produit manquants (en plus des 1 953) | Imputés par la marge médiane de la catégorie, **et signalés** |

Parmi les 20 contrôles : unicité, intégrité référentielle, bornes, et un **rapprochement financier** (montant payé = panier + frais de port, à 5 centimes près).

### 2. Analyse

![Cohortes](reports/figures/cohort_retention.png)

* **Rétention** : 39 % des clients rachètent le mois suivant leur 1re commande, 20 % sont encore actifs à 12 mois.
* **Première expérience** : un retard sur la 1re livraison coûte 19 points de réachat. Or le taux de retard passe de 9 % à **16 % en novembre-décembre**, au moment où l'entreprise recrute le plus.
* **Canaux** : un client recommandé (`referral`) rapporte **2,7 fois plus de marge** à 180 jours qu'un client `paid_social`.
* **Concentration** : les segments Champions et Loyal font 66 % du CA avec 40 % des clients.

![Première expérience](reports/figures/first_order_experience.png)

### 3. Churn à 90 jours

Population : clients ayant acheté dans les 180 derniers jours (inclure les clients partis depuis un an gonflerait l'AUC sans rien apprendre).
Entraînement sur 4 photos trimestrielles (33 914 lignes), test sur une photo **ultérieure** (12 713 clients).

| Modèle | ROC-AUC | PR-AUC | Lift top 10 % |
|---|---:|---:|---:|
| Règle « jours depuis la dernière commande » | 0,681 | 0,632 | 1,70 |
| Régression logistique | 0,720 | 0,672 | 1,78 |
| **LightGBM** | **0,727** | **0,684** | **1,86** |

**Lecture honnête :** LightGBM ne bat la régression logistique que de peu, ce qui est normal pour du churn, où une grande partie du départ est imprévisible.
La valeur vient de la décision : on classe les clients par **risque × valeur** et la **courbe de profit** donne le nombre de clients à contacter (6 430) pour un coût de 8 € par contact.

![Profit](reports/figures/churn_profit_curve.png)

Chaque client scoré reçoit ses **3 raisons principales** (contributions SHAP), exploitables directement par l'équipe CRM :
`Last order delivered late, Acquisition channel, Last review score`.

### 4. Fraude au paiement

Découpage chronologique : entraînement (jusqu'à juin 2025), validation pour **choisir le seuil**, test sur le dernier trimestre (27 745 transactions, 1,15 % de fraude).

| Stratégie | Alertes | Fraude détectée | Précision | Coût total* |
|---|---:|---:|---:|---:|
| Aucun contrôle | 0 | 0 % | – | 176 k€ |
| Règles manuelles | 1 931 | 52 % | 9 % | 76 k€ |
| **LightGBM + seuil optimisé** | **713** | **89 %** | **40 %** | **16 k€** |

<sub>*fraude non détectée + 6 € par revue manuelle + 4 € de marge perdue par client légitime bloqué.</sub>

Le seuil retenu n'est pas 0,5 : c'est celui qui **minimise le coût total** sur la période de validation (≈ 0,027).
Les prises de contrôle de compte sont plus difficiles à détecter (78 % de rappel) que les réseaux de faux comptes (97 %) : le fraudeur hérite de l'historique d'un vrai client.

![PR](reports/figures/fraud_precision_recall.png)

## Lancer le projet

>
> Guide détaillé pas à pas (installation, téléchargement des données, tests, Windows) : **[docs/GUIDE_INSTALLATION.md](docs/GUIDE_INSTALLATION.md)**.

```bash
git clone <repo> && cd novashop-intelligence
pip install -r requirements-dev.txt

make all          # volet simulé : données -> pipeline -> qualité -> modèles -> rapport (≈ 1 min)
make real         # volet réel : télécharge Olist + ULB (≈ 250 Mo, versions figées et vérifiées) puis tout le pipeline
make test         # 23 tests (les 5 tests sur données réelles s'exécutent si `make real` a été lancé)
make api          # http://localhost:8000/docs
make dashboard    # http://localhost:8501
# ou tout en conteneur :
docker compose up --build
```

Exemple d'appel à l'API :

```bash
curl -X POST localhost:8000/fraud/score -H "Content-Type: application/json" -d '{
  "amount_eur": 849, "hour": 3, "is_new_device": true, "ip_country": "RO",
  "account_age_hours": 0.5, "gift_card_share": 0.4, "electronics_share": 0.6, "n_attempts": 2}'
# -> {"fraud_probability": 0.99..., "decision": "review",
#     "top_reasons": [{"feature": "IP country", ...}, {"feature": "New device", ...}, ...]}
```

| Endpoint | Rôle |
|---|---|
| `GET /health` | État du service et version des modèles |
| `GET /customers/at-risk?limit=50` | Liste de ciblage CRM, triée par marge à risque |
| `GET /customers/{id}/churn` | Risque, niveau, marge à risque et raisons pour un client |
| `POST /fraud/score` | Score temps réel d'un paiement avec décision et raisons |

Le dashboard a 4 onglets : vue d'ensemble, clients (cohortes, RFM, canaux), churn (liste de ciblage filtrable et exportable) et fraude (**curseur de seuil** qui recalcule en direct alertes, rappel et coût).

![Dashboard — vue d'ensemble](docs/dashboard_overview.png)

![Dashboard — fraude](docs/dashboard_fraud.png)

Un 5e onglet présente les résultats sur données réelles :

![Dashboard — données réelles](docs/dashboard_real_data.png)

## Structure

```
├── configs/config.yaml          # tous les paramètres (dates, coûts métier, seuils)
├── src/novashop/
│   ├── data/generate.py         # simulateur de données + injection de défauts
│   ├── pipeline/                # ingest (raw), transform (SQL), quality (contrôles)
│   ├── sql/staging/*.sql        # nettoyage, une table source = un modèle
│   ├── sql/marts/NN_*.sql       # modèles métier, exécutés dans l'ordre
│   ├── analytics/               # figures + rapport business généré
│   ├── ml/features.py           # features point-in-time (partagées entraînement / API)
│   ├── ml/churn.py, fraud.py    # entraînement, évaluation, SHAP, décision en €
│   ├── api/main.py              # FastAPI
│   ├── real/                    # volet réel : téléchargement, pipeline Olist, analyse,
│   │                            #   modèle de retard, fraude ULB, rapport
│   └── sql/olist/               # modèles SQL staging + marts pour Olist
├── dashboard/app.py             # Streamlit
├── tests/                       # qualité, anti-fuite temporelle, modèles, API
├── reports/                     # rapport, métriques JSON, figures
├── Dockerfile, docker-compose.yml, Makefile, .github/workflows/ci.yml
```

## Choix techniques

* **DuckDB plutôt que Postgres** : entrepôt analytique en un fichier, zéro serveur, SQL standard. La logique SQL se porterait telle quelle vers BigQuery ou Snowflake (ou vers dbt).
* **Brut chargé en texte** : aucun typage implicite. Chaque règle de nettoyage est écrite, versionnée et testée.
* **Une seule fonction de features partagée** entre l'entraînement et l'API, pour éviter l'écart classique entre entraînement et production.
* **Test anti-fuite** : on supprime toutes les commandes postérieures à la date de photo et on vérifie que pas une seule feature ne change.
* **Métriques adaptées** : PR-AUC et coût en euros pour la fraude (1 % de positifs, l'accuracy n'a pas de sens), lift et profit pour le churn.
* **Reproductible** : graine fixe, versions figées, `make all` régénère tout à l'identique.

## Limites et suite

* **Simulé vs réel** : aucun jeu public ne combine commandes, paiements, avis *et* labels de fraude, d'où les deux volets. Sur le volet simulé, la fraude est plus facile à détecter qu'en vrai ; le volet réel donne les ordres de grandeur réalistes.
* **ULB** : les variables sont anonymisées (ACP) et ne couvrent que deux jours, ce qui donne peu de fraudes en test (75), d'où les intervalles de confiance. Étape suivante : IEEE-CIS (Kaggle), plus riche.
* **Corrélation n'est pas causalité** : l'effet des retards devrait être confirmé par un test A/B (livraison express offerte aux nouveaux clients en novembre, par exemple).
* **Uplift** : le taux de succès de la campagne de rétention (25 %) est une hypothèse. Un groupe témoin permettrait un modèle d'uplift, qui cible les clients *persuadables* plutôt que les plus risqués.
* **MLOps** : suivi de dérive (PSI), réentraînement planifié, registre de modèles (MLflow).
