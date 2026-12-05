"""In-process benchmark: organic ranking + sponsored auction on the seed catalog, no HTTP, no database.

    python loadtest/bench_auction.py --n 20000
"""

import argparse
import json
import random
import statistics
import time
from datetime import datetime, timezone

from shelfspace.auction import Campaign, CampaignIndex, Delivery, run_auction
from shelfspace.catalog import Product, organic
from shelfspace.seed import build

QUERIES = ["coffee", "running shoes", "dog food", "headphones", "lip balm", "kettle", "socks", "speaker",
           "decaf coffee", "cast iron skillet", "nothing matches this"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20_000)
    ap.add_argument("--campaigns", type=int, default=0, help="repeat the seed campaigns up to this many")
    a = ap.parse_args()
    prows, crows = build()
    products = [Product(*p) for p in prows]
    camps = [Campaign(c[0], c[1], c[2], tuple(c[3]), tuple(c[4]), c[5], c[6], c[7]) for c in crows]
    if a.campaigns > len(camps):
        base = camps
        camps = [Campaign(f"{c.id}-{i}", c.advertiser, c.product_id, c.keywords, c.categories, c.max_bid_cents,
                          c.daily_budget_cents) for i in range(a.campaigns // len(base) + 1) for c in base][: a.campaigns]
    rng = random.Random(1)
    delivery = {c.id: Delivery(rng.randint(0, c.daily_budget_cents // 2), rng.randint(0, 5000), rng.randint(0, 150))
                for c in camps}
    index = CampaignIndex(camps)
    now = datetime.now(timezone.utc)
    xs = []
    for i in range(a.n):
        q = QUERIES[i % len(QUERIES)]
        t = time.perf_counter()
        organic(products, q, None)
        cands = index.candidates(q, None)
        run_auction(cands, delivery, q, None, 2, now, [rng.random() for _ in cands])
        xs.append((time.perf_counter() - t) * 1e6)
    xs.sort()
    print(json.dumps({"campaigns": len(camps), "products": len(products), "searches": a.n,
                      "p50_us": round(statistics.median(xs), 1), "p99_us": round(xs[int(0.99 * len(xs))], 1),
                      "max_us": round(xs[-1], 1)}))


if __name__ == "__main__":
    main()
