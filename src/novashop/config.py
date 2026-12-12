"""Configuration loading and project paths."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = Path(os.environ.get("NOVASHOP_CONFIG", PROJECT_ROOT / "configs" / "config.yaml"))


@dataclass(frozen=True)
class Paths:
    raw_dir: Path
    warehouse: Path
    models_dir: Path
    reports_dir: Path

    @property
    def figures_dir(self) -> Path:
        return self.reports_dir / "figures"

    def ensure(self) -> None:
        for p in (self.raw_dir, self.warehouse.parent, self.models_dir, self.figures_dir):
            p.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def load_config() -> dict[str, Any]:
    with open(CONFIG_PATH, encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    # Environment overrides make CI runs fast (smaller simulated world).
    if n := os.environ.get("NOVASHOP_N_CUSTOMERS"):
        cfg["simulation"]["n_customers"] = int(n)
        cfg["simulation"]["fraud_ring_accounts"] = max(40, int(n) // 50)
    return cfg


def get_paths() -> Paths:
    p = load_config()["paths"]
    root = Path(os.environ.get("NOVASHOP_HOME", PROJECT_ROOT))
    return Paths(
        raw_dir=root / p["raw_dir"],
        warehouse=root / p["warehouse"],
        models_dir=root / p["models_dir"],
        reports_dir=root / p["reports_dir"],
    )


def get_logger(name: str) -> logging.Logger:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )
    return logging.getLogger(name)
