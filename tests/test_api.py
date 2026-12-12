"""API contract tests."""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client(project):
    from novashop.api.main import app

    with TestClient(app) as c:
        yield c


SUSPICIOUS = dict(amount_eur=900, hour=3, is_new_device=True, ip_country="RO", account_age_hours=0.3,
                  gift_card_share=0.5, electronics_share=0.5, n_attempts=3)
REGULAR = dict(amount_eur=45, hour=19, account_age_hours=8000, n_prior_orders=10, prior_avg_amount=50,
               hours_since_prev_order=600)


def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["churn_scores"] > 0


def test_fraud_scoring_ranks_risky_above_regular(client):
    risky = client.post("/fraud/score", json=SUSPICIOUS).json()
    regular = client.post("/fraud/score", json=REGULAR).json()
    assert risky["fraud_probability"] > regular["fraud_probability"]
    assert regular["decision"] == "approve"


def test_fraud_payload_is_validated(client):
    assert client.post("/fraud/score", json={**REGULAR, "amount_eur": -5}).status_code == 422
    assert client.post("/fraud/score", json={**REGULAR, "hour": 25}).status_code == 422


def test_churn_endpoints(client):
    targets = client.get("/customers/at-risk", params={"limit": 3, "min_probability": 0}).json()
    assert 1 <= len(targets) <= 3
    one = client.get(f"/customers/{targets[0]['customer_id']}/churn").json()
    assert 0 <= one["churn_probability"] <= 1 and len(one["top_reasons"]) == 3
    assert client.get("/customers/UNKNOWN/churn").status_code == 404
