.PHONY: install data pipeline models report all real real-data test lint api dashboard docker clean

PY := PYTHONPATH=src python3 -W ignore

install:            ## Install dependencies
	pip install -r requirements-dev.txt

data:               ## Simulate raw source exports (data/raw/*.csv)
	$(PY) -m novashop data

pipeline:           ## raw -> staging -> marts + data-quality gate
	$(PY) -m novashop ingest
	$(PY) -m novashop transform
	$(PY) -m novashop quality

models:             ## Train & evaluate churn and fraud models
	$(PY) -m novashop churn
	$(PY) -m novashop fraud

report:             ## Figures + executive report (reports/RAPPORT_BUSINESS.md)
	$(PY) -m novashop insights
	$(PY) -m novashop report

all: data pipeline models report   ## Full run from scratch (~1 min)

real-data:          ## Download the real datasets (Olist + ULB, ~250 MB, pinned & checksummed)
	$(PY) -m novashop real-data

real:               ## Download real data, then Olist pipeline, analysis, late-delivery model, card fraud, report
	$(PY) -m novashop real

test:               ## Test suite on a small simulated world
	$(PY) -m pytest -q

lint:
	ruff check src tests dashboard

api:                ## REST API -> http://localhost:8000/docs
	PYTHONPATH=src uvicorn novashop.api.main:app --reload

dashboard:          ## Interactive dashboard -> http://localhost:8501
	streamlit run dashboard/app.py

docker:             ## Build & run API + dashboard
	docker compose up --build

clean:
	rm -rf data/raw data/warehouse models reports/*.json reports/*.md reports/figures/*.png reports/real .pytest_cache
