"""Silver & gold layers: run versioned SQL models in dependency order (a mini-dbt).

* `sql/staging/*.sql` — typing, cleaning, deduplication (one model per source table)
* `sql/marts/NN_*.sql`  — business models, executed in numeric order

Models may use `{{ref_date}}` (analysis reference date = end of simulation window).
"""

from __future__ import annotations

import time
from pathlib import Path

from novashop.config import get_logger, load_config
from novashop.pipeline.ingest import connect

log = get_logger("transform")
SQL_DIR = Path(__file__).resolve().parents[1] / "sql"


def render(sql: str) -> str:
    cfg = load_config()
    return sql.replace("{{ref_date}}", cfg["simulation"]["end_date"])


def run_models(layer: str) -> None:
    con = connect()
    schema = "staging" if layer == "staging" else "marts"
    con.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
    for path in sorted((SQL_DIR / layer).glob("*.sql")):
        t0 = time.perf_counter()
        con.execute(render(path.read_text(encoding="utf-8")))
        log.info("%-8s %-34s %6.2fs", layer, path.name, time.perf_counter() - t0)
    con.close()


def main() -> None:
    run_models("staging")
    run_models("marts")


if __name__ == "__main__":
    main()
