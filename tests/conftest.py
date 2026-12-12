"""Run the full pipeline once, on a small simulated world, in an isolated directory."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


@pytest.fixture(scope="session")
def project(tmp_path_factory) -> Path:
    home = tmp_path_factory.mktemp("novashop")
    os.environ["NOVASHOP_HOME"] = str(home)
    os.environ["NOVASHOP_N_CUSTOMERS"] = os.environ.get("NOVASHOP_TEST_CUSTOMERS", "2500")
    from novashop.config import load_config

    load_config.cache_clear()
    from novashop.__main__ import _steps

    for step in _steps().values():
        step()
    yield home
    shutil.rmtree(home, ignore_errors=True)


@pytest.fixture()
def con(project):
    import duckdb

    from novashop.config import get_paths

    c = duckdb.connect(str(get_paths().warehouse), read_only=True)
    yield c
    c.close()
