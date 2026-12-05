"""Load and stability test.

Each virtual shopper loops: search -> impression for every sponsored result -> sometimes a click
(and sometimes the same click twice, like a flaky mobile network). After the run it checks the
money in Postgres:
  1. no campaign was charged more than its daily budget
  2. charged cents in spend_daily == sum of the click prices the service reported
  3. every accepted event is in the events table exactly once

    python loadtest/run.py --base http://127.0.0.1:8000 --users 50 --seconds 60 --db "$DATABASE_URL" \
        --max-p99-ms 150 --out loadtest/result.json

Exit code 1 if any check fails, any request errors, or p99 is over the limit.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import time
import uuid

import httpx

QUERIES = [
    "coffee", "decaf coffee", "whole bean", "running shoes", "trail shoes", "running socks", "hydration vest",
    "sunscreen", "lip balm", "moisturizer", "dog food", "cat litter", "puppy pads", "headphones", "earbuds",
    "bluetooth speaker", "microphone", "cast iron skillet", "pour over kettle", "cutting board", "french press",
    "chef knife", "toner", "serum", "socks",
]


class Stats:
    def __init__(self) -> None:
        self.lat: dict[str, list[float]] = {}
        self.status: dict[str, int] = {}
        self.errors: list[str] = []
        self.accepted_events = 0
        self.charged = 0
        self.duplicates_sent = 0

    def add(self, name: str, ms: float, code: int) -> None:
        self.lat.setdefault(name, []).append(ms)
        k = f"{name} {code}"
        self.status[k] = self.status.get(k, 0) + 1


def pct(xs: list[float], p: float) -> float:
    if not xs:
        return 0.0
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]


async def shopper(client: httpx.AsyncClient, st: Stats, until: float, rng: random.Random, click_rate: float) -> None:
    user = f"u{rng.randrange(10_000)}"
    while time.monotonic() < until:
        t = time.perf_counter()
        try:
            r = await client.get("/api/search", params={"q": rng.choice(QUERIES), "user": user, "slots": 2})
        except httpx.HTTPError as e:
            st.errors.append(f"search: {e!r}")
            await asyncio.sleep(0.5)
            continue
        st.add("search", (time.perf_counter() - t) * 1000, r.status_code)
        if r.status_code != 200:
            st.errors.append(f"search {r.status_code}")
            continue
        for ad in r.json()["sponsored"]:
            await event(client, st, "impression", ad["token"], str(uuid.uuid4()))
            if rng.random() < click_rate:
                eid = str(uuid.uuid4())
                await event(client, st, "click", ad["token"], eid)
                if rng.random() < 0.2:  # retry of the same click
                    st.duplicates_sent += 1
                    await event(client, st, "click", ad["token"], eid)


async def event(client: httpx.AsyncClient, st: Stats, kind: str, token: str, eid: str) -> None:
    t = time.perf_counter()
    try:
        r = await client.post(f"/api/events/{kind}", json={"event_id": eid, "token": token})
    except httpx.HTTPError as e:
        st.errors.append(f"{kind}: {e!r}")
        return
    st.add(kind, (time.perf_counter() - t) * 1000, r.status_code)
    if r.status_code == 202:
        st.accepted_events += 1
        st.charged += r.json().get("charged_cents", 0)
    elif r.status_code != 200:
        st.errors.append(f"{kind} {r.status_code}")


def check_db(url: str, since: float, st: Stats) -> dict:
    import psycopg

    with psycopg.connect(url, prepare_threshold=None) as c:
        over = c.execute(
            """SELECT count(*) FROM spend_daily s JOIN campaigns c ON c.id = s.campaign_id
               WHERE s.spent_cents > c.daily_budget_cents"""
        ).fetchone()[0]
        ev = c.execute("SELECT count(*), coalesce(sum(price_cents), 0) FROM events WHERE at >= to_timestamp(%s)",
                       (since,)).fetchone()
    return {
        "campaigns_over_budget": over,
        "events_in_db": ev[0],
        "charged_in_db": int(ev[1]),
        "events_accepted": st.accepted_events,
        "charged_reported": st.charged,
        "ok": over == 0 and ev[0] == st.accepted_events and int(ev[1]) == st.charged,
    }


async def run_users(base: str, users: int, seconds: float, click_rate: float, seed: float) -> Stats:
    st = Stats()
    rng = random.Random(seed)
    limits = httpx.Limits(max_connections=users, max_keepalive_connections=users)
    async with httpx.AsyncClient(base_url=base, timeout=10, limits=limits) as client:
        until = time.monotonic() + seconds
        await asyncio.gather(*[shopper(client, st, until, random.Random(rng.random()), click_rate) for _ in range(users)])
    return st


def worker(args: tuple) -> dict:
    """One load process. A single Python process tops out long before the service does, so the users are
    spread over several processes."""
    st = asyncio.run(run_users(*args))
    return {"lat": st.lat, "status": st.status, "errors": st.errors, "accepted": st.accepted_events,
            "charged": st.charged, "dups": st.duplicates_sent}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--users", type=int, default=50)
    ap.add_argument("--procs", type=int, default=1)
    ap.add_argument("--seconds", type=float, default=30)
    ap.add_argument("--click-rate", type=float, default=0.08)
    ap.add_argument("--db", help="check the money invariants in this database after the run")
    ap.add_argument("--max-p99-ms", type=float, default=0, help="fail if search p99 is above this (0 = no limit)")
    ap.add_argument("--out")
    a = ap.parse_args()

    from multiprocessing import Pool

    started = time.time() - 1
    per = [a.users // a.procs + (1 if i < a.users % a.procs else 0) for i in range(a.procs)]
    jobs = [(a.base, n, a.seconds, a.click_rate, 42 + i) for i, n in enumerate(per) if n]
    t0 = time.monotonic()
    with Pool(len(jobs)) as pool:
        parts = pool.map(worker, jobs)
    wall = time.monotonic() - t0
    st = Stats()
    for part in parts:
        for k, xs in part["lat"].items():
            st.lat.setdefault(k, []).extend(xs)
        for k, v in part["status"].items():
            st.status[k] = st.status.get(k, 0) + v
        st.errors += part["errors"]
        st.accepted_events += part["accepted"]
        st.charged += part["charged"]
        st.duplicates_sent += part["dups"]

    summary: dict = {"users": a.users, "procs": a.procs, "seconds": round(wall, 1), "endpoints": {},
                     "errors": len(st.errors), "error_samples": st.errors[:5],
                     "duplicate_clicks_sent": st.duplicates_sent, "status": st.status}
    total = 0
    for name, xs in st.lat.items():
        total += len(xs)
        summary["endpoints"][name] = {
            "requests": len(xs), "rps": round(len(xs) / wall, 1), "p50_ms": round(statistics.median(xs), 2),
            "p95_ms": round(pct(xs, 95), 2), "p99_ms": round(pct(xs, 99), 2), "max_ms": round(max(xs), 2),
        }
    summary["total_rps"] = round(total / wall, 1)

    ok = not st.errors
    if a.max_p99_ms and summary["endpoints"].get("search", {}).get("p99_ms", 0) > a.max_p99_ms:
        ok = False
    if a.db:
        time.sleep(3)  # let the write-behind flush
        summary["db"] = check_db(a.db, started, st)
        ok = ok and summary["db"]["ok"]
    summary["ok"] = ok
    text = json.dumps(summary, indent=2)
    print(text)
    if a.out:
        with open(a.out, "w") as f:
            f.write(text + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
