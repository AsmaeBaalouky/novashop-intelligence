"""Download the two public, real-world datasets used by the real-data track.

1. Olist Brazilian E-Commerce — ~100k real orders (2016-2018) published by Olist under the
   MIT licence: orders, items, payments, reviews, customers, sellers, products, geolocation.
   Source: github.com/olist/work-at-olist-data (also on Kaggle: olistbr/brazilian-ecommerce).
2. Credit Card Fraud Detection (ULB Machine Learning Group) — 284,807 real European card
   transactions over two days in Sept. 2013, 492 frauds. Features V1..V28 are PCA components
   (anonymised by the bank). Licence: ODbL. Kaggle: mlg-ulb/creditcardfraud.

Files are pinned (git commit / SHA-256) so every run analyses exactly the same data.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import tempfile
import urllib.request

from novashop.config import get_logger, load_config
from novashop.real.paths import get_real_paths

log = get_logger("download")
OLIST_FILES = [
    "olist_customers_dataset.csv", "olist_geolocation_dataset.csv", "olist_order_items_dataset.csv",
    "olist_order_payments_dataset.csv", "olist_order_reviews_dataset.csv", "olist_orders_dataset.csv",
    "olist_products_dataset.csv", "olist_sellers_dataset.csv", "product_category_name_translation.csv",
]


def sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_olist(cfg: dict) -> None:
    paths = get_real_paths()
    if all((paths.olist_dir / f).exists() for f in OLIST_FILES):
        log.info("Olist already present in %s", paths.olist_dir)
        return
    with tempfile.TemporaryDirectory() as tmp:
        log.info("Cloning %s ...", cfg["repo"])
        subprocess.run(["git", "clone", "--quiet", cfg["repo"], tmp + "/repo"], check=True)
        subprocess.run(["git", "-C", tmp + "/repo", "checkout", "--quiet", cfg["commit"]], check=True)
        paths.olist_dir.mkdir(parents=True, exist_ok=True)
        for f in OLIST_FILES:
            shutil.copy(f"{tmp}/repo/datasets/{f}", paths.olist_dir / f)
    log.info("Olist: %d files copied to %s", len(OLIST_FILES), paths.olist_dir)


def fetch_creditcard(cfg: dict) -> None:
    dest = get_real_paths().creditcard_csv
    if not dest.exists():
        log.info("Downloading credit-card fraud dataset (~100 MB) ...")
        urllib.request.urlretrieve(cfg["url"], dest)
    digest = sha256(dest)
    if digest != cfg["sha256"]:
        raise ValueError(f"Checksum mismatch for {dest}: {digest}")
    log.info("Credit-card dataset OK (sha256 verified)")


def main() -> None:
    cfg = load_config()["real"]
    get_real_paths().ensure()
    fetch_olist(cfg["olist"])
    fetch_creditcard(cfg["creditcard"])


if __name__ == "__main__":
    main()
