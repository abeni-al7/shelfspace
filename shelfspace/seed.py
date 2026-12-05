"""Synthetic catalog and campaigns. Every brand and advertiser here is made up.

    python -m shelfspace.seed            # upsert into $DATABASE_URL
"""

from __future__ import annotations

import os
import random

import psycopg

CATALOG = {
    "coffee": (
        ["Ridgefire Roasters", "Highland Crate", "Morning Dock", "Bluebank"],
        ["whole bean coffee", "espresso roast", "decaf coffee", "cold brew concentrate", "single origin coffee",
         "ground coffee", "coffee pods", "light roast coffee"],
        (899, 2899),
    ),
    "running": (
        ["Stridewell", "Paceline", "Altitude Nine", "Kipto"],
        ["road running shoes", "trail running shoes", "running socks", "running shorts", "hydration vest",
         "running jacket", "race day shoes", "recovery sandals"],
        (1499, 17999),
    ),
    "skincare": (
        ["Dewlab", "Shea & Stone", "Cleanform", "Orra"],
        ["daily moisturizer", "mineral sunscreen", "gentle cleanser", "vitamin c serum", "night cream",
         "lip balm", "hydrating toner", "eye cream"],
        (699, 5499),
    ),
    "pet": (
        ["Tailwind Pet", "Good Paws", "Barkley Farm", "Whisker Co"],
        ["dry dog food", "grain free dog food", "cat litter", "dog chew toys", "cat food pouches",
         "puppy training pads", "pet shampoo", "dog leash"],
        (499, 6999),
    ),
    "audio": (
        ["Soundgate", "Lumen Audio", "Echo Valley", "Fieldnote"],
        ["wireless earbuds", "noise cancelling headphones", "bluetooth speaker", "studio headphones",
         "sport earbuds", "portable speaker", "usb microphone", "kids headphones"],
        (1999, 34999),
    ),
    "kitchen": (
        ["Ironleaf", "Panhandle", "Copperline", "Mesob Home"],
        ["cast iron skillet", "nonstick pan", "chef knife", "cutting board", "pour over kettle",
         "french press", "stand mixer", "dutch oven"],
        (1299, 29999),
    ),
}


def build(seed: int = 7):
    rng = random.Random(seed)
    products, campaigns = [], []
    for cat, (brands, items, (lo, hi)) in CATALOG.items():
        for i, item in enumerate(items):
            for j, brand in enumerate(brands):
                if rng.random() < 0.35:
                    continue
                pid = f"{cat[:3]}-{i:02d}{j}"
                price = int(round(rng.uniform(lo, hi) / 100) * 100 - 1)
                products.append((pid, f"{brand} {item}", brand, cat, max(price, 99), round(rng.random(), 3)))
    by_cat: dict[str, list[tuple]] = {}
    for p in products:
        by_cat.setdefault(p[3], []).append(p)
    n = 0
    for cat, ps in by_cat.items():
        for p in rng.sample(ps, k=min(7, len(ps))):
            n += 1
            title_words = p[1].lower().split()[len(p[2].split()):]  # item words without the brand
            kws = [" ".join(title_words), title_words[-1]]
            if rng.random() < 0.5:
                kws.append(cat)
            bid = rng.choice([15, 20, 25, 30, 40, 55, 70, 90, 120])
            budget = rng.choice([300, 500, 800, 1200, 2000, 3500, 6000])
            campaigns.append(
                (f"cmp-{n:03d}", p[2], p[0], list(dict.fromkeys(kws)), [cat], bid, budget, True)
            )
    return products, campaigns


def main() -> None:
    products, campaigns = build()
    with psycopg.connect(os.environ["DATABASE_URL"], prepare_threshold=None) as conn:
        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO products (id, title, brand, category, price_cents, popularity)
                   VALUES (%s, %s, %s, %s, %s, %s)
                   ON CONFLICT (id) DO UPDATE SET title = EXCLUDED.title, brand = EXCLUDED.brand,
                     category = EXCLUDED.category, price_cents = EXCLUDED.price_cents,
                     popularity = EXCLUDED.popularity""",
                products,
            )
            cur.executemany(
                """INSERT INTO campaigns (id, advertiser, product_id, keywords, categories, max_bid_cents,
                                          daily_budget_cents, active)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (id) DO UPDATE SET advertiser = EXCLUDED.advertiser, product_id = EXCLUDED.product_id,
                     keywords = EXCLUDED.keywords, categories = EXCLUDED.categories,
                     max_bid_cents = EXCLUDED.max_bid_cents, daily_budget_cents = EXCLUDED.daily_budget_cents,
                     active = EXCLUDED.active""",
                campaigns,
            )
    print(f"seeded {len(products)} products, {len(campaigns)} campaigns")


if __name__ == "__main__":
    main()
