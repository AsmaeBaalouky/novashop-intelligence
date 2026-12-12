"""Synthetic — but behaviourally realistic — e-commerce data generator.

Why synthetic? Real retail data with payments, reviews and fraud labels is never
public. Instead of a toy random table, this simulator encodes *mechanisms* that
real teams observe, so the downstream analysis has something true to discover:

* Acquisition channel drives customer value and loyalty (referral >> paid social).
* Late deliveries and bad reviews raise the probability that a customer churns.
* Strong seasonality: Black Friday, Christmas, French "soldes" (Jan / Jul), a quiet August.
* Fraud comes from two distinct mechanisms:
    1. Fraud rings  — fresh accounts, disposable e-mails, night-time, gift cards & electronics.
    2. Account takeover (ATO) — a real customer's account hijacked: new device,
       foreign IP, changed shipping address, basket far above their usual spend.
* Raw files contain real-world defects (replayed rows, mixed date formats, dirty
  text, impossible prices) that the pipeline must detect and clean.

The ground truth is hidden in the mechanisms, never handed to the models.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from novashop.config import get_logger, get_paths, load_config

log = get_logger("generate")

CATEGORIES = {
    #  name          (price_lo, price_hi, gross_margin, return_rate)
    "electronics": (40, 1200, 0.12, 0.05),
    "home": (12, 350, 0.35, 0.04),
    "fashion": (9, 160, 0.55, 0.14),
    "beauty": (5, 90, 0.60, 0.02),
    "sports": (15, 450, 0.40, 0.06),
    "books": (5, 45, 0.25, 0.01),
    "gift_cards": (25, 200, 0.02, 0.00),
}
CHANNELS = {
    #  name                (share, monthly_rate_mu, base_churn, promo_affinity)
    "organic_search": (0.34, 0.55, 0.11, 0.25),
    "paid_social": (0.24, 0.45, 0.21, 0.55),
    "referral": (0.12, 0.75, 0.07, 0.20),
    "email": (0.14, 0.65, 0.09, 0.35),
    "affiliate": (0.16, 0.50, 0.17, 0.60),
}
REGIONS = {
    # region                         share  late_delivery_multiplier  main cities
    "Île-de-France": (0.27, 0.9, ["Paris", "Boulogne-Billancourt", "Saint-Denis", "Versailles"]),
    "Auvergne-Rhône-Alpes": (0.13, 1.0, ["Lyon", "Grenoble", "Saint-Étienne", "Annecy"]),
    "Provence-Alpes-Côte d'Azur": (0.09, 1.1, ["Marseille", "Nice", "Toulon", "Aix-en-Provence"]),
    "Occitanie": (0.09, 1.1, ["Toulouse", "Montpellier", "Nîmes", "Perpignan"]),
    "Nouvelle-Aquitaine": (0.09, 1.1, ["Bordeaux", "Limoges", "Poitiers", "La Rochelle"]),
    "Hauts-de-France": (0.09, 1.0, ["Lille", "Amiens", "Roubaix", "Dunkerque"]),
    "Grand Est": (0.08, 1.0, ["Strasbourg", "Reims", "Metz", "Nancy"]),
    "Pays de la Loire": (0.06, 1.0, ["Nantes", "Angers", "Le Mans"]),
    "Bretagne": (0.05, 1.2, ["Rennes", "Brest", "Quimper"]),
    "Normandie": (0.04, 1.1, ["Rouen", "Caen", "Le Havre"]),
    "Corse": (0.01, 2.6, ["Ajaccio", "Bastia"]),
}
PAYMENT_METHODS = {"card": 0.62, "paypal": 0.18, "apple_pay": 0.08, "klarna": 0.07, "gift_card": 0.05}
LEGIT_EMAIL = ["gmail.com", "outlook.fr", "orange.fr", "free.fr", "yahoo.fr", "hotmail.fr", "icloud.com"]
DISPOSABLE_EMAIL = ["mailinator.com", "tempmail.net", "yopmail.com", "guerrillamail.com"]
FOREIGN_RISKY = ["NG", "RO", "BR", "VN", "UA", "ID", "PH"]
NEIGHBOURS = ["BE", "CH", "DE", "ES", "IT", "LU"]


def _season_curve(start: datetime, n_days: int) -> np.ndarray:
    """Daily demand multiplier: Black Friday, Christmas, soldes, August lull, weekends."""
    mult = np.ones(n_days)
    for i in range(n_days):
        d = start + timedelta(days=i)
        m, dd = d.month, d.day
        if m == 11 and dd >= 20:
            mult[i] = 2.6  # Black Friday / Cyber week
        elif m == 12 and dd <= 22:
            mult[i] = 1.9  # Christmas gifts
        elif (m == 1 and dd >= 8) or (m == 2 and dd <= 4) or (m == 6 and dd >= 25) or (m == 7 and dd <= 22):
            mult[i] = 1.45  # French sales seasons
        elif m == 8:
            mult[i] = 0.75
        if d.weekday() >= 5:
            mult[i] *= 1.12
    return mult


@dataclass
class World:
    start: datetime
    end: datetime
    season: np.ndarray
    rng: np.random.Generator
    rnd: random.Random

    @property
    def n_days(self) -> int:
        return (self.end - self.start).days + 1

    def season_at(self, ts: datetime) -> float:
        i = min(max((ts - self.start).days, 0), self.n_days - 1)
        return float(self.season[i])


def _legit_hour(rnd: random.Random) -> int:
    weights = [1, 0.6, 0.3, 0.2, 0.2, 0.3, 0.8, 1.5, 2.2, 2.8, 3.0, 3.4,
               4.2, 4.0, 3.2, 3.0, 3.0, 3.4, 4.0, 4.8, 5.4, 5.2, 3.8, 2.2]
    return rnd.choices(range(24), weights=weights)[0]


def _fraud_hour(rnd: random.Random) -> int:
    weights = [5, 6, 6, 5, 4, 3, 1.5, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1.5, 2, 2.5, 3, 4]
    return rnd.choices(range(24), weights=weights)[0]


def make_products(n: int, rng: np.random.Generator) -> pd.DataFrame:
    cats = list(CATEGORIES)
    weights = np.array([0.16, 0.20, 0.24, 0.14, 0.12, 0.11, 0.03])
    chosen = rng.choice(cats, size=n, p=weights / weights.sum())
    rows = []
    for i, cat in enumerate(chosen, start=1):
        lo, hi, margin, _ = CATEGORIES[cat]
        if cat == "gift_cards":
            price = float(rng.choice([25, 50, 100, 150, 200]))
        else:  # log-uniform: many cheap items, a long tail of expensive ones
            price = round(float(np.exp(rng.uniform(np.log(lo), np.log(hi)))), 2)
        rows.append({
            "product_id": f"P{i:05d}",
            "category": cat,
            "product_name": f"{cat.replace('_', ' ').title()} item {i}",
            "list_price": price,
            "unit_cost": round(price * (1 - margin) * rng.uniform(0.92, 1.08), 2),
        })
    return pd.DataFrame(rows)


def _signup_dates(world: World, n: int) -> list[datetime]:
    t = np.linspace(0, 1, world.n_days)
    intensity = (1 + 1.2 * t) * np.sqrt(world.season)  # growing business + seasonal acquisition
    days = world.rng.choice(world.n_days, size=n, p=intensity / intensity.sum())
    secs = world.rng.integers(0, 86400, size=n)
    return [world.start + timedelta(days=int(d), seconds=int(s)) for d, s in zip(days, secs)]


def simulate(cfg: dict) -> dict[str, pd.DataFrame]:
    sim = cfg["simulation"]
    seed = cfg["seed"]
    start = datetime.fromisoformat(sim["start_date"])
    end = datetime.fromisoformat(sim["end_date"]) + timedelta(hours=23, minutes=59)
    world = World(start, end, _season_curve(start, (end - start).days + 1),
                  np.random.default_rng(seed), random.Random(seed))
    rng, rnd = world.rng, world.rnd

    products = make_products(sim["n_products"], rng)
    by_cat = {c: list(zip(g.product_id, g.list_price.astype(float))) for c, g in products.groupby("category")}
    cat_names = list(CATEGORIES)

    customers, orders, items, payments, reviews = [], [], [], [], []
    order_seq = 0

    def new_order_id() -> str:
        nonlocal order_seq
        order_seq += 1
        return f"O{order_seq:07d}"

    def build_basket(order_id: str, affinity: np.ndarray, promo: bool, fraud: bool) -> tuple[float, str]:
        """Append order lines; return (basket value, category of the most expensive line)."""
        n_lines = 1 + rng.poisson(0.9 if not fraud else 1.4)
        total, top_price, top_cat = 0.0, -1.0, ""
        for cat in rng.choice(cat_names, size=n_lines, p=affinity):
            pid, price = by_cat[cat][rnd.randrange(len(by_cat[cat]))]
            qty = 1 + (rng.poisson(0.25) if not fraud else rng.poisson(0.6))
            discount = rnd.choice([0.1, 0.15, 0.2, 0.3]) if promo and cat != "gift_cards" else 0.0
            items.append({"order_id": order_id, "product_id": pid, "quantity": int(qty),
                          "unit_price": price, "discount_pct": discount})
            total += price * qty * (1 - discount)
            if price > top_price:
                top_price, top_cat = price, cat
        return total, top_cat

    def add_payment(order_id: str, ts: datetime, amount: float, *, method: str, card_country: str,
                    ip_country: str, device_id: str, new_device: bool, attempts: int,
                    addr_changed: bool, is_fraud: bool, fraud_type: str | None) -> None:
        payments.append({
            "payment_id": f"PAY{len(payments) + 1:07d}", "order_id": order_id,
            "payment_ts": ts + timedelta(seconds=rnd.randint(5, 240)),
            "payment_method": method, "amount_eur": round(amount, 2),
            "installments": rnd.choice([3, 4]) if method == "klarna" else 1,
            "card_country": card_country, "ip_country": ip_country, "device_id": device_id,
            "is_new_device": new_device, "n_attempts": attempts,
            "shipping_address_changed": addr_changed,
            "is_chargeback": is_fraud, "fraud_type": fraud_type,
        })

    # ------------------------------------------------------------------ legit customers
    n = sim["n_customers"]
    signups = _signup_dates(world, n)
    ch_names = list(CHANNELS)
    ch_p = np.array([CHANNELS[c][0] for c in ch_names])
    reg_names = list(REGIONS)
    reg_p = np.array([REGIONS[r][0] for r in reg_names])
    age_bands = ["18-24", "25-34", "35-44", "45-54", "55-64", "65+"]
    age_p = [0.14, 0.27, 0.23, 0.17, 0.12, 0.07]
    base_aff = np.array([0.16, 0.20, 0.25, 0.15, 0.12, 0.10, 0.02])

    for i in range(n):
        cid = f"C{i + 1:06d}"
        channel = ch_names[rng.choice(len(ch_names), p=ch_p)]
        region = reg_names[rng.choice(len(reg_names), p=reg_p)]
        _, mu_rate, base_churn, promo_aff = CHANNELS[channel]
        rate = float(np.clip(rng.lognormal(np.log(mu_rate), 0.55), 0.08, 4.0))  # orders / 30 days
        affinity = rng.dirichlet(base_aff * 12)
        devices = [f"D{rng.integers(10**9):09d}" for _ in range(1 + rng.binomial(2, 0.3))]
        signup = signups[i]
        customers.append({
            "customer_id": cid, "signup_ts": signup, "acquisition_channel": channel,
            "region": region, "city": rnd.choice(REGIONS[region][2]),
            "age_band": rnd.choices(age_bands, weights=age_p)[0],
            "email": f"user{i + 1}@{rnd.choice(LEGIT_EMAIL) if rnd.random() > 0.015 else rnd.choice(DISPOSABLE_EMAIL)}",
            "newsletter_optin": rnd.random() < (0.55 if channel == "email" else 0.3),
        })
        if rnd.random() < 0.10:  # registered but never bought
            continue

        t = signup + timedelta(hours=rng.exponential(60))
        n_orders = 0
        while t < end:
            t = t.replace(hour=_legit_hour(rnd), minute=rnd.randint(0, 59))
            oid = new_order_id()
            # ---- account takeover: the order is placed by a fraudster on a real account
            if n_orders >= 1 and rnd.random() < sim["account_takeover_rate"]:
                ts = t.replace(hour=_fraud_hour(rnd) if rnd.random() < 0.5 else _legit_hour(rnd))
                fraud_aff = np.array([0.55, 0.05, 0.05, 0.02, 0.05, 0.0, 0.28])
                aff = fraud_aff / fraud_aff.sum() if rnd.random() < 0.6 else affinity
                promo = rnd.random() < 0.35  # fraudsters happily stack available vouchers
                amount, _ = build_basket(oid, aff, promo, rnd.random() < 0.7)
                orders.append({"order_id": oid, "customer_id": cid, "order_ts": ts,
                               "platform": "app" if rnd.random() < 0.3 else "web",
                               "promo_code": rnd.choice(["SOLDES20", "BF30", "VIP15"]) if promo else None,
                               "promised_days": 3, "delivery_days": 3,
                               "status": "delivered", "shipping_fee": 0.0})
                r_ip = rnd.random()  # residential proxies make many ATOs look domestic
                ipc = "FR" if r_ip < 0.45 else (rnd.choice(NEIGHBOURS) if r_ip < 0.70 else rnd.choice(FOREIGN_RISKY))
                new_dev = rnd.random() < 0.65
                add_payment(oid, ts, amount, method=rnd.choice(["card", "card", "paypal", "apple_pay"]),
                            card_country="FR", ip_country=ipc,
                            device_id=f"D{rng.integers(10**9):09d}" if new_dev else rnd.choice(devices),
                            new_device=new_dev, attempts=rnd.choice([1, 1, 1, 2, 3]),
                            addr_changed=rnd.random() < 0.5, is_fraud=True, fraud_type="account_takeover")
                t += timedelta(days=rng.exponential(30 / rate))
                continue

            season = world.season_at(t)
            promo = rnd.random() < promo_aff * (1.6 if season > 1.4 else 1.0)
            amount, cat_of_main = build_basket(oid, affinity, promo, False)
            fee = 0.0 if amount >= 50 else 4.99
            promised = rnd.choice([2, 3, 3, 4, 5])
            p_late = 0.09 * REGIONS[region][1] * (2.2 if season > 1.8 else 1.0)
            late = rnd.random() < p_late
            delivery = promised + (rnd.randint(2, 9) if late else -rnd.choice([0, 0, 0, 1]))
            r = rnd.random()
            status = "canceled" if r < 0.025 else ("returned" if r < 0.025 + CATEGORIES[cat_of_main][3] else "delivered")
            orders.append({"order_id": oid, "customer_id": cid, "order_ts": t,
                           "platform": "app" if rnd.random() < 0.42 else "web",
                           "promo_code": rnd.choice(["WELCOME10", "SOLDES20", "BF30", "VIP15"]) if promo else None,
                           "promised_days": promised, "delivery_days": None if status == "canceled" else delivery,
                           "status": status, "shipping_fee": fee})

            # payment (legit)
            method = rnd.choices(list(PAYMENT_METHODS), weights=list(PAYMENT_METHODS.values()))[0]
            travelling = rnd.random() < 0.04
            legit_new_device = rnd.random() < 0.07  # new phone, work laptop, partner's tablet...
            add_payment(oid, t, amount + fee, method=method,
                        card_country="FR" if rnd.random() < 0.96 else rnd.choice(NEIGHBOURS),
                        ip_country=rnd.choice(NEIGHBOURS) if travelling else "FR",
                        device_id=f"D{rng.integers(10**9):09d}" if legit_new_device else rnd.choice(devices),
                        new_device=legit_new_device,
                        attempts=1 if rnd.random() < 0.90 else rnd.choice([2, 2, 3, 4]),
                        addr_changed=rnd.random() < 0.05, is_fraud=False, fraud_type=None)

            # review
            score = None
            if status != "canceled" and rnd.random() < 0.55:
                mean = 2.1 if late else (3.2 if status == "returned" else 4.45)
                score = int(np.clip(round(rng.normal(mean, 0.9)), 1, 5))
                reviews.append({"order_id": oid, "review_score": score,
                                "review_ts": t + timedelta(days=delivery + rnd.randint(1, 10))})

            # churn hazard after this experience
            n_orders += 1
            hazard = base_churn * (1 + 1.6 * late + 1.2 * (score is not None and score <= 2)
                                   + 0.5 * (status == "returned")) * 0.86 ** min(n_orders, 6)
            if rnd.random() < min(hazard, 0.85):
                break
            gap_mean = 30 / rate
            t += timedelta(days=float(rng.exponential(gap_mean)) / world.season_at(t) + 0.5)

    # ------------------------------------------------------------------ fraud rings
    ring_start = start + timedelta(days=60)
    span = (end - ring_start).days
    # fraud waves intensify over time (concept drift the model must survive)
    ring_days = np.sort((rng.beta(1.6, 1.0, size=sim["fraud_ring_accounts"]) * span).astype(int))
    for k, d in enumerate(ring_days):
        cid = f"C{n + k + 1:06d}"
        signup = ring_start + timedelta(days=int(d), hours=_fraud_hour(rnd), minutes=rnd.randint(0, 59))
        region = reg_names[rng.choice(len(reg_names), p=reg_p)]
        customers.append({
            "customer_id": cid, "signup_ts": signup,
            "acquisition_channel": rnd.choice(["paid_social", "affiliate", "organic_search"]),
            "region": region, "city": rnd.choice(REGIONS[region][2]),
            "age_band": rnd.choice(["18-24", "25-34"]),
            "email": f"{rnd.choice(['shop', 'buy', 'deal', 'xx'])}{rng.integers(10**6)}@"
                     f"{rnd.choice(DISPOSABLE_EMAIL) if rnd.random() < 0.35 else rnd.choice(LEGIT_EMAIL)}",
            "newsletter_optin": False,
        })
        device = f"D{rng.integers(10**9):09d}"
        sleeper = rnd.random() < 0.35  # "aged" accounts: created weeks before being used
        t = signup + (timedelta(days=rnd.uniform(7, 90)) if sleeper else timedelta(minutes=rnd.randint(3, 600)))
        t = t.replace(hour=_fraud_hour(rnd) if rnd.random() < 0.55 else _legit_hour(rnd))
        careful = rnd.random() < 0.4  # sophisticated rings mimic normal baskets
        for j in range(1 + rng.binomial(2, 0.45)):
            oid = new_order_id()
            fraud_aff = np.array([0.50, 0.04, 0.06, 0.03, 0.04, 0.0, 0.33])
            aff = rng.dirichlet(base_aff * 12) if careful else fraud_aff / fraud_aff.sum()
            promo = rnd.random() < 0.4
            amount, _ = build_basket(oid, aff, promo, not careful)
            orders.append({"order_id": oid, "customer_id": cid, "order_ts": t,
                           "platform": "app" if rnd.random() < 0.25 else "web",
                           "promo_code": rnd.choice(["WELCOME10", "BF30"]) if promo else None,
                           "promised_days": 3, "delivery_days": 3, "status": "delivered", "shipping_fee": 0.0})
            r_ip = rnd.random()
            add_payment(oid, t, amount, method=rnd.choice(["card", "card", "card", "paypal", "apple_pay"]),
                        card_country="FR" if rnd.random() < 0.8 else rnd.choice(["US", "GB", "BE"]),
                        ip_country="FR" if r_ip < 0.55 else (rnd.choice(NEIGHBOURS) if r_ip < 0.65
                                                              else rnd.choice(FOREIGN_RISKY)),
                        device_id=device, new_device=(j == 0 and rnd.random() < 0.85),
                        attempts=rnd.choice([1, 1, 1, 2, 2, 3, 4]),
                        addr_changed=False, is_fraud=True, fraud_type="fraud_ring")
            t += timedelta(hours=rng.exponential(10))

    out = {
        "customers": pd.DataFrame(customers),
        "products": products,
        "orders": pd.DataFrame(orders),
        "order_items": pd.DataFrame(items),
        "payments": pd.DataFrame(payments),
        "reviews": pd.DataFrame(reviews),
    }
    # orders simulated after the window end are dropped (simulation horizon)
    o = out["orders"]
    keep = set(o.loc[o.order_ts <= end, "order_id"])
    for name in ("orders", "order_items", "payments", "reviews"):
        out[name] = out[name][out[name].order_id.isin(keep)].reset_index(drop=True)
    out["reviews"] = out["reviews"][out["reviews"].review_ts <= end].reset_index(drop=True)
    return out


def inject_defects(tables: dict[str, pd.DataFrame], rng: np.random.Generator) -> dict[str, int]:
    """Make the raw layer look like a real export: replays, mixed formats, typos, bad values."""
    stats: dict[str, int] = {}
    c = tables["customers"]
    idx = rng.choice(len(c), size=int(0.04 * len(c)), replace=False)
    c.loc[idx, "city"] = " " + c.loc[idx, "city"].str.upper() + "  "
    idx = rng.choice(len(c), size=int(0.01 * len(c)), replace=False)
    c.loc[idx, "region"] = None
    stats["customers_null_region"] = len(idx)
    idx = rng.choice(len(c), size=int(0.03 * len(c)), replace=False)
    c.loc[idx, "email"] = c.loc[idx, "email"].str.upper()

    o = tables["orders"]
    o["order_ts"] = o["order_ts"].dt.strftime("%Y-%m-%d %H:%M:%S")
    idx = rng.choice(len(o), size=int(0.002 * len(o)), replace=False)  # legacy export format
    o.loc[idx, "order_ts"] = pd.to_datetime(o.loc[idx, "order_ts"]).dt.strftime("%d/%m/%Y %H:%M")
    stats["orders_legacy_date_format"] = len(idx)
    dup = o.sample(frac=0.006, random_state=1)  # ingestion replay
    tables["orders"] = pd.concat([o, dup]).sample(frac=1, random_state=2).reset_index(drop=True)
    stats["orders_duplicated_rows"] = len(dup)

    it = tables["order_items"]
    idx = rng.choice(len(it), size=max(1, int(0.0005 * len(it))), replace=False)
    it.loc[idx, "unit_price"] = -it.loc[idx, "unit_price"]
    stats["items_negative_price"] = len(idx)
    idx = rng.choice(len(it), size=max(1, int(0.0003 * len(it))), replace=False)
    it.loc[idx, "quantity"] = 0
    stats["items_zero_quantity"] = len(idx)

    r = tables["reviews"]
    dup = r.sample(frac=0.01, random_state=3).copy()
    dup["review_ts"] = dup["review_ts"] + pd.Timedelta(hours=2)
    dup["review_score"] = np.clip(dup["review_score"] + 1, 1, 5)  # customer edited the review
    tables["reviews"] = pd.concat([r, dup]).reset_index(drop=True)
    stats["reviews_edited_duplicates"] = len(dup)

    p = tables["products"]
    idx = rng.choice(len(p), size=3, replace=False)
    p.loc[idx, "unit_cost"] = None
    stats["products_missing_cost"] = 3
    return stats


def main() -> None:
    cfg = load_config()
    paths = get_paths()
    paths.ensure()
    log.info("Simulating %s customers from %s to %s ...", f"{cfg['simulation']['n_customers']:,}",
             cfg["simulation"]["start_date"], cfg["simulation"]["end_date"])
    tables = simulate(cfg)
    if cfg["simulation"]["dirty_data"]:
        stats = inject_defects(tables, np.random.default_rng(cfg["seed"] + 1))
        log.info("Injected raw-data defects: %s", stats)
    for name, df in tables.items():
        df.to_csv(paths.raw_dir / f"{name}.csv", index=False)
        log.info("  raw/%-15s %9s rows", f"{name}.csv", f"{len(df):,}")


if __name__ == "__main__":
    main()
