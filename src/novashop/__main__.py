"""Command-line entry point:  python -m novashop <step>

Simulated track : data | ingest | transform | quality | insights | churn | fraud | report | all
Real-data track : real-data | real-pipeline | real-analysis | real-delivery | real-fraud | real-report | real
"""

from __future__ import annotations

import argparse
import time

from novashop.config import get_logger

log = get_logger("novashop")


def _steps():
    from novashop.analytics import insights, report
    from novashop.data import generate
    from novashop.ml import churn, fraud
    from novashop.pipeline import ingest, quality, transform

    return {
        "data": generate.main, "ingest": ingest.main, "transform": transform.main,
        "quality": quality.main, "insights": insights.main, "churn": churn.main,
        "fraud": fraud.main, "report": report.main,
    }


def _real_steps():
    from novashop.real import card_fraud, delivery_model, download, olist_analysis, olist_pipeline
    from novashop.real import report as real_report

    return {
        "real-data": download.main, "real-pipeline": olist_pipeline.main, "real-analysis": olist_analysis.main,
        "real-delivery": delivery_model.main, "real-fraud": card_fraud.main, "real-report": real_report.main,
    }


def main() -> None:
    steps = _steps()
    real = _real_steps()
    parser = argparse.ArgumentParser(prog="novashop", description="NovaShop Intelligence pipeline")
    parser.add_argument("step", choices=[*steps, "all", *real, "real"], help="pipeline step to run")
    args = parser.parse_args()
    steps |= real
    todo = {"all": [s for s in steps if not s.startswith("real")], "real": list(real)}.get(args.step, [args.step])
    t0 = time.perf_counter()
    for name in todo:
        log.info("━━━ %s ━━━", name.upper())
        steps[name]()
    log.info("Done in %.1fs", time.perf_counter() - t0)


if __name__ == "__main__":
    main()
