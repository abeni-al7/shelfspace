"""Runs the real app against a real Postgres. Needs TEST_DATABASE_URL (CI starts a postgres service)."""

import asyncio
import os
import uuid
from pathlib import Path

import httpx
import psycopg
import pytest

from shelfspace.app import Settings, create_app
from shelfspace.seed import main as seed_main

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")


@pytest.fixture
def db(monkeypatch):
    with psycopg.connect(URL, autocommit=True) as c:
        c.execute(Path("db/schema.sql").read_text())
        c.execute("TRUNCATE events, spend_daily, campaigns, products")
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("CLICK_TOKEN_SECRET", "t" * 40)
    monkeypatch.setenv("RATE_LIMIT_RPS", "0")
    monkeypatch.setenv("FLUSH_INTERVAL_S", "3600")  # tests flush by hand
    seed_main()
    return URL


async def started(app):
    ctx = app.router.lifespan_context(app)
    await ctx.__aenter__()
    return ctx, httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


def q(sql, *args):
    with psycopg.connect(URL) as c:
        return c.execute(sql, args).fetchall()


async def test_search_click_flush_and_replay(db):
    app = create_app(Settings())
    ctx, client = await started(app)
    r = (await client.get("/api/search", params={"q": "running shoes", "user": "u1"})).json()
    assert r["sponsored"], r["explain"]
    ad = r["sponsored"][0]
    assert ad["product"]["id"] not in {p["id"] for p in r["organic"]}
    price = r["explain"]["winners"][0]["price_cents"]

    imp, clk = str(uuid.uuid4()), str(uuid.uuid4())
    assert (await client.post("/api/events/impression", json={"event_id": imp, "token": ad["token"]})).status_code == 202
    res = await client.post("/api/events/click", json={"event_id": clk, "token": ad["token"]})
    assert res.status_code == 202 and res.json()["charged_cents"] == price
    again = await client.post("/api/events/click", json={"event_id": clk, "token": ad["token"]})
    assert again.status_code == 200 and again.json()["status"] == "duplicate"

    await app.state.st.flush_once()
    cid = r["explain"]["winners"][0]["campaign_id"]
    assert q("SELECT spent_cents, impressions, clicks FROM spend_daily WHERE campaign_id = %s", cid) == [(price, 1, 1)]
    await client.aclose()
    await ctx.__aexit__(None, None, None)

    # Restart: memory is empty, the same click arrives again (a client retry). Not charged twice.
    app2 = create_app(Settings())
    ctx2, client2 = await started(app2)
    assert app2.state.st.ledger.delivery[cid].spent_cents == price
    res = await client2.post("/api/events/click", json={"event_id": clk, "token": ad["token"]})
    assert res.status_code == 202
    await app2.state.st.flush_once()
    assert q("SELECT spent_cents, clicks FROM spend_daily WHERE campaign_id = %s", cid) == [(price, 1)]
    assert app2.state.st.ledger.delivery[cid].spent_cents == price
    await client2.aclose()
    await ctx2.__aexit__(None, None, None)


async def test_forged_token_is_refused(db):
    app = create_app(Settings())
    ctx, client = await started(app)
    r = (await client.get("/api/search", params={"q": "coffee"})).json()
    token = r["sponsored"][0]["token"]
    body, mac = token.split(".")
    bad = await client.post("/api/events/click", json={"event_id": str(uuid.uuid4()), "token": body + "." + mac[::-1]})
    assert bad.status_code == 400
    await client.aclose()
    await ctx.__aexit__(None, None, None)


async def test_concurrent_clicks_never_overspend(db):
    with psycopg.connect(URL, autocommit=True) as c:
        c.execute("UPDATE campaigns SET daily_budget_cents = 200, max_bid_cents = 90 WHERE id = 'cmp-028'")
        c.execute("UPDATE campaigns SET active = false WHERE id <> 'cmp-028'")
    app = create_app(Settings())
    ctx, client = await started(app)
    tokens = []
    for _ in range(10):
        r = (await client.get("/api/search", params={"q": "dog food", "slots": 1})).json()
        tokens += [s["token"] for s in r["sponsored"]]
    assert tokens

    async def click(t):
        return (await client.post("/api/events/click", json={"event_id": str(uuid.uuid4()), "token": t})).json()

    results = await asyncio.gather(*[click(t) for t in tokens * 20])
    await app.state.st.flush_once()
    charged = sum(x["charged_cents"] for x in results)
    assert any(x["status"] == "over_budget" for x in results)
    rows = q("SELECT c.daily_budget_cents, s.spent_cents FROM spend_daily s JOIN campaigns c ON c.id = s.campaign_id")
    assert rows and all(spent <= budget for budget, spent in rows)
    assert sum(spent for _, spent in rows) == charged
    await client.aclose()
    await ctx.__aexit__(None, None, None)
