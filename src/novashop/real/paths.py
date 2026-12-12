"""Locations of the real-data track (kept separate from the simulated warehouse)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from novashop.config import PROJECT_ROOT, load_config


@dataclass(frozen=True)
class RealPaths:
    data_dir: Path
    warehouse: Path
    reports_dir: Path

    @property
    def olist_dir(self) -> Path:
        return self.data_dir / "olist"

    @property
    def creditcard_csv(self) -> Path:
        return self.data_dir / "creditcard.csv"

    @property
    def figures_dir(self) -> Path:
        return self.reports_dir / "figures"

    def ensure(self) -> None:
        for p in (self.data_dir, self.warehouse.parent, self.figures_dir):
            p.mkdir(parents=True, exist_ok=True)


def get_real_paths() -> RealPaths:
    r = load_config()["real"]
    root = Path(os.environ.get("NOVASHOP_HOME", PROJECT_ROOT))
    return RealPaths(root / r["data_dir"], root / r["warehouse"], root / r["reports_dir"])
