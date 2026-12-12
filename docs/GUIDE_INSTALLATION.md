# Guide pratique : installer, télécharger les données, tester, publier sur GitHub

Ce guide part de zéro : tu viens de décompresser `novashop-intelligence.zip` et tu veux
(1) faire tourner le projet, (2) récupérer les vraies données, (3) vérifier que tout marche,


---

## 1. Prérequis

| Outil | Version | Vérifier |
|---|---|---|
| Python | 3.11 ou plus (3.12 conseillé) | `python --version` |
| Git | n'importe quelle version récente | `git --version` |
| Make | facultatif (absent sous Windows : voir § 6) | `make --version` |
| Docker | facultatif, seulement pour `docker compose` | `docker --version` |

Espace disque : environ 1 Go (données réelles + entrepôts DuckDB + environnement Python).

> **macOS uniquement** : LightGBM a besoin d'OpenMP. Si l'import de `lightgbm` échoue : `brew install libomp`.

## 2. Installation

```bash
cd novashop-intelligence

# environnement virtuel isolé (recommandé)
python -m venv .venv
source .venv/bin/activate          # Windows PowerShell : .venv\Scripts\Activate.ps1

pip install --upgrade pip
pip install -r requirements-dev.txt
```

## 3. Lancer le volet simulé (aucun téléchargement)

```bash
make all
```

Ce que tu dois voir à la fin, en environ 1 minute :

```
quality | Data-quality gate passed (20 checks).
churn   | lightgbm   ROC-AUC 0.727 | PR-AUC 0.684 | lift@10% 1.86
fraud   | lightgbm   flagged 713 | recall 89.3% | precision 40.0% | total cost 16,178 EUR
novashop | Done in ...
```

Résultats créés : `data/raw/*.csv`, `data/warehouse/novashop.duckdb`, `models/*.joblib`,
`reports/RAPPORT_BUSINESS.md` et `reports/figures/*.png`.

## 4. Télécharger les vraies données

### Méthode automatique (recommandée)

```bash
make real-data     # télécharge seulement
make real          # télécharge (si besoin) puis lance tout le volet réel
```

Le script `src/novashop/real/download.py` fait ceci :

| Jeu | D'où il vient | Où il arrive | Vérification |
|---|---|---|---|
| **Olist** (9 fichiers CSV, ~125 Mo) | `git clone` de [github.com/olist/work-at-olist-data](https://github.com/olist/work-at-olist-data) | `data/real/olist/` | commit figé `d9e4980…` (dans `configs/config.yaml`) |
| **ULB Credit Card Fraud** (`creditcard.csv`, ~100 Mo) | copie publique sur GitHub (URL dans `configs/config.yaml`) | `data/real/creditcard.csv` | empreinte SHA-256 vérifiée |

Si le fichier est déjà présent, il n'est pas retéléchargé. Si l'empreinte ne correspond pas,
le script s'arrête : c'est voulu, pour que tes résultats restent identiques à ceux du rapport.

### Méthode manuelle (si GitHub est bloqué chez toi, par exemple sur un réseau d'école)

1. **Olist** : sur Kaggle, télécharge [olistbr/brazilian-ecommerce](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce)
   (compte gratuit), dézippe et place les 9 fichiers dans `data/real/olist/`. Il faut exactement ces noms :

   ```
   data/real/olist/
   ├── olist_customers_dataset.csv
   ├── olist_geolocation_dataset.csv
   ├── olist_order_items_dataset.csv
   ├── olist_order_payments_dataset.csv
   ├── olist_order_reviews_dataset.csv
   ├── olist_orders_dataset.csv
   ├── olist_products_dataset.csv
   ├── olist_sellers_dataset.csv
   └── product_category_name_translation.csv
   ```

2. **ULB** : sur Kaggle, télécharge [mlg-ulb/creditcardfraud](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud),
   dézippe et place `creditcard.csv` dans `data/real/`.
3. Lance `make real` : le script voit que les fichiers sont là et passe directement à la vérification.

> Si la version Kaggle d'un fichier diffère de la copie figée, la vérification SHA-256 échoue.
> Dans ce cas, mets à jour la ligne `sha256:` de `configs/config.yaml` avec la valeur affichée dans l'erreur.
> Les chiffres peuvent alors légèrement différer de ceux du rapport.

### Ce que tu dois voir après `make real`

```
olist      | Olist warehouse ready (24 checks passed or handled).
delivery   | rule_slack           ROC-AUC 0.744 | PR-AUC 0.128 | lift@10% 3.35
delivery   | lightgbm             ROC-AUC 0.677 | PR-AUC 0.098 | lift@10% 2.80
card-fraud | lightgbm             PR-AUC 0.803 (95% CI (0.717, 0.883)) | ...
```

Résultats créés : `data/warehouse/olist.duckdb`, `reports/real/RAPPORT_DONNEES_REELLES.md`,
`reports/real/figures/*.png`.

## 5. Tester

```bash
make test     # 23 tests
make lint     # style du code (ruff)
```

| Fichier | Ce qu'il vérifie |
|---|---|
| `tests/test_pipeline.py` | Contrats de l'entrepôt, défauts détectés, rapprochement des KPI |
| `tests/test_features.py` | **Aucune fuite du futur** : supprimer les commandes futures ne change aucune feature |
| `tests/test_models.py` | Les modèles battent leurs références |
| `tests/test_api.py` | Réponses et validation des entrées de l'API |
| `tests/test_real_data.py` | Les 5 tests sur Olist et ULB (**ignorés** si `make real` n'a pas été lancé) |

Résultat attendu : `23 passed`. Sans les données réelles : `18 passed, 5 skipped`, ce qui est normal.

Les tests simulés tournent sur un petit monde de 2 500 clients, dans un dossier temporaire :
ils ne touchent pas à tes données.

### Tester l'API et le dashboard à la main

```bash
make api          # puis ouvre http://localhost:8000/docs et clique sur « Try it out »
make dashboard    # puis ouvre http://localhost:8501 (5 onglets)
```

Test rapide de l'API dans un autre terminal :

```bash
curl http://localhost:8000/health
curl "http://localhost:8000/customers/at-risk?limit=3"
```

### Tout reconstruire de zéro

```bash
make clean && make all && make real && make test
```

Les résultats doivent être **identiques** au chiffre près : graines fixes, versions figées, entraînement déterministe.

## 6. Sous Windows (sans `make`)

Chaque cible du Makefile correspond à une commande Python. Dans PowerShell, à la racine du projet :

```powershell
$env:PYTHONPATH = "src"

python -m novashop all          # = make all
python -m novashop real         # = make real (téléchargement compris)
python -m pytest -q             # = make test
uvicorn novashop.api.main:app --reload   # = make api
streamlit run dashboard/app.py           # = make dashboard
```

Étapes une par une si tu veux voir chaque couche :
`data`, `ingest`, `transform`, `quality`, `churn`, `fraud`, `insights`, `report`
puis `real-data`, `real-pipeline`, `real-analysis`, `real-delivery`, `real-fraud`, `real-report`.

## 7. Docker (facultatif)

```bash
docker compose up --build
# API : http://localhost:8000/docs · Dashboard : http://localhost:8501
```

L'image construit le volet simulé au moment du build. Le volet réel n'y est pas inclus, pour garder une image légère.

---

## 8. Problèmes fréquents

| Symptôme | Cause | Solution |
|---|---|---|
| `ModuleNotFoundError: novashop` | `PYTHONPATH` non défini | Passe par `make`, ou `export PYTHONPATH=src` (Windows : `$env:PYTHONPATH="src"`) |
| `FileNotFoundError ... data/raw` | Volet simulé jamais lancé | `make all` |
| `FileNotFoundError ... data/real/olist` | Données réelles absentes | `make real-data` ou méthode manuelle (§ 4) |
| `Checksum mismatch` | Autre version du CSV ULB | Voir l'encadré du § 4 |
| `OSError: libomp` (macOS) | OpenMP manquant pour LightGBM | `brew install libomp` |
| Le dashboard affiche « Lancez make real » | Volet réel non construit | `make real`, puis recharge la page |
| `git push` refusé : *file exceeds 100 MB* | Un fichier de données a été ajouté | `git rm --cached <fichier>`, vérifie le `.gitignore`, puis `git commit --amend` |
| `Address already in use` | Port 8000 ou 8501 déjà pris | Arrête l'autre programme, ou `uvicorn ... --port 8001` |
