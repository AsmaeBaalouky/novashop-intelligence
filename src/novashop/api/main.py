"""REST API serving both models.

    uvicorn novashop.api.main:app --reload      ->  http://localhost:8000/docs

* GET  /health                          liveness + model versions
* GET  /customers/{customer_id}/churn   pre-computed churn risk, value at risk, top reasons
* GET  /customers/at-risk               retention target list (sorted by value at risk)
* POST /fraud/score                     real-time scoring of a payment, with decision & reasons
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Literal

import duckdb
import joblib
import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from novashop import __version__
from novashop.config import get_paths
from novashop.ml.features import FRAUD_FEATURES, add_fraud_derived

STATE: dict = {}


@asynccontextmanager
async def lifespan(_: FastAPI):
    paths = get_paths()
    STATE["fraud"] = joblib.load(paths.models_dir / "fraud_model.joblib")
    con = duckdb.connect(str(paths.warehouse), read_only=True)
    STATE["churn_scores"] = con.execute("SELECT * FROM ml.churn_scores").df().set_index("customer_id")
    con.close()
    yield
    STATE.clear()


app = FastAPI(title="NovaShop Intelligence API", version=__version__, lifespan=lifespan,
              description="Churn risk & payment fraud scoring for the NovaShop e-commerce platform.")


# ------------------------------------------------------------------------- schemas
class Transaction(BaseModel):
    amount_eur: float = Field(..., gt=0, examples=[849.0])
    hour: int = Field(..., ge=0, le=23, examples=[3])
    payment_method: Literal["card", "paypal", "apple_pay", "klarna", "gift_card"] = "card"
    installments: int = Field(1, ge=1, le=12)
    n_attempts: int = Field(1, ge=1, examples=[2])
    is_new_device: bool = Field(False, examples=[True])
    shipping_address_changed: bool = False
    card_country: str = Field("FR", min_length=2, max_length=2)
    ip_country: str = Field("FR", min_length=2, max_length=2, examples=["RO"])
    account_age_hours: float = Field(..., ge=0, examples=[0.5])
    is_disposable_email: bool = False
    n_prior_orders: int = Field(0, ge=0)
    prior_avg_amount: float | None = Field(None, gt=0)
    hours_since_prev_order: float | None = Field(None, ge=0)
    orders_last_24h: int = Field(0, ge=0)
    gift_card_share: float = Field(0, ge=0, le=1, examples=[0.4])
    electronics_share: float = Field(0, ge=0, le=1, examples=[0.6])
    n_units: int = Field(1, ge=1)
    n_lines: int = Field(1, ge=1)
    used_promo: bool = False
    acquisition_channel: str = "organic_search"


class Reason(BaseModel):
    feature: str
    impact: float


class FraudDecision(BaseModel):
    fraud_probability: float
    decision: Literal["approve", "review"]
    threshold: float
    top_reasons: list[Reason]


class ChurnRisk(BaseModel):
    customer_id: str
    snapshot_date: str
    churn_probability: float
    risk_band: str
    value_at_risk_eur: float
    top_reasons: list[str]
    recency_days: int
    n_orders: int


# ------------------------------------------------------------------------- routes
@app.get("/health")
def health() -> dict:
    fm = STATE["fraud"]["metrics"]
    return {"status": "ok", "version": __version__,
            "fraud_model": {"pr_auc_test": fm["pr_auc"], "threshold": STATE["fraud"]["threshold"]},
            "churn_scores": len(STATE["churn_scores"])}


@app.get("/customers/at-risk", response_model=list[ChurnRisk])
def at_risk(limit: int = Query(20, ge=1, le=500), min_probability: float = Query(0.5, ge=0, le=1)):
    df = STATE["churn_scores"]
    df = df[df.churn_probability >= min_probability].nlargest(limit, "value_at_risk_eur")
    return [_churn_row(cid, row) for cid, row in df.iterrows()]


@app.get("/customers/{customer_id}/churn", response_model=ChurnRisk)
def churn(customer_id: str):
    df = STATE["churn_scores"]
    if customer_id not in df.index:
        raise HTTPException(404, f"{customer_id} is not an active customer (no purchase in the last 180 days)")
    return _churn_row(customer_id, df.loc[customer_id])


@app.post("/fraud/score", response_model=FraudDecision)
def score_fraud(tx: Transaction):
    bundle = STATE["fraud"]
    model, thr, readable = bundle["model"], bundle["threshold"], bundle["readable"]
    raw = pd.DataFrame([tx.model_dump()])
    for c in ("is_new_device", "shipping_address_changed", "is_disposable_email", "used_promo"):
        raw[c] = raw[c].astype(int)
    raw["prior_avg_amount"] = raw["prior_avg_amount"].astype(float)
    raw["hours_since_prev_order"] = raw["hours_since_prev_order"].astype(float)
    X = add_fraud_derived(raw)[FRAUD_FEATURES]  # same code path as training
    p = float(model.predict_proba(X)[:, 1][0])
    contrib = model.predict(X, pred_contrib=True)[0, :-1]
    top = np.argsort(-contrib)[:3]
    return FraudDecision(
        fraud_probability=round(p, 5), decision="review" if p >= thr else "approve", threshold=round(thr, 5),
        top_reasons=[Reason(feature=readable.get(FRAUD_FEATURES[i], FRAUD_FEATURES[i]),
                            impact=round(float(contrib[i]), 3)) for i in top if contrib[i] > 0],
    )


def _churn_row(cid: str, row: pd.Series) -> ChurnRisk:
    return ChurnRisk(customer_id=cid, snapshot_date=str(row.snapshot_date)[:10],
                     churn_probability=round(float(row.churn_probability), 4), risk_band=row.risk_band,
                     value_at_risk_eur=float(row.value_at_risk_eur), top_reasons=row.top_reasons.split(", "),
                     recency_days=int(row.recency_days), n_orders=int(row.n_orders))
