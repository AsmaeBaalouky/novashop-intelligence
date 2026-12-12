"""Models must beat their baselines out of time — otherwise they should not ship."""

import json

from novashop.config import get_paths


def load(name):
    return json.loads((get_paths().reports_dir / f"{name}.json").read_text())


def test_churn_model_beats_random_and_is_reported(project):
    m = load("churn_metrics")["models"]
    assert m["lightgbm"]["roc_auc"] > 0.6
    assert m["lightgbm"]["lift_top10"] > 1.2


def test_fraud_model_beats_rules_on_cost(project):
    s = load("fraud_metrics")["scenarios"]
    assert s["lightgbm"]["total_cost_eur"] < s["rules_baseline"]["total_cost_eur"] < s["no_screening"]["total_cost_eur"]
