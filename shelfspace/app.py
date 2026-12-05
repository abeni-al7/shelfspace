"""HTTP service. Request handlers are `async def` so they all run on the one event loop thread (FastAPI
would run plain `def` handlers in a thread pool, and then two clicks could race on the budget check).
They work only on memory; two background tasks talk to Postgres:
  refresher  reloads campaigns and products every few seconds
  flusher    writes queued events in batches (write-behind)
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import secrets
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field

from . import metrics as m
from .auction import RESERVE_CPC_CENTS, Campaign, CampaignIndex, Delivery, query_terms, day_fraction, estimated_ctr, pace_probability, run_auction
from .catalog import Product, organic
from .ledger import Ledger
from .ratelimit import RateLimiter
from .store import Store
from .tokens import BadToken, Placement, sign, verify

log = logging.getLogger("shelfspace")
WEB = Path(__file__).resolve().parent.parent / "web"


class EventIn(BaseModel):
    event_id: uuid.UUID  # chosen by the client, so a retry carries the same id
    token: str = Field(max_length=600)


class Settings:
    def __init__(self) -> None:
        self.database_url = os.environ["DATABASE_URL"]
        secret = os.environ.get("CLICK_TOKEN_SECRET", "")
        if not secret:
            # Single-instance demo: a random per-process key. Tokens issued before a restart stop working,
            # which is safe (a click is refused, never mis-charged). Several instances must share one key.
            secret = secrets.token_hex(32)
            log.warning("CLICK_TOKEN_SECRET not set; using a random key for this process")
        if len(secret) < 32:
            raise RuntimeError("CLICK_TOKEN_SECRET must be at least 32 characters")
        self.secret = secret.encode()
        self.rate = float(os.environ.get("RATE_LIMIT_RPS", "10"))
        self.burst = float(os.environ.get("RATE_LIMIT_BURST", "30"))
        self.flush_interval = float(os.environ.get("FLUSH_INTERVAL_S", "0.5"))
        self.batch = int(os.environ.get("FLUSH_BATCH", "2000"))
        self.refresh_interval = float(os.environ.get("REFRESH_INTERVAL_S", "5"))


class State:
    def __init__(self, s: Settings):
        self.s = s
        self.store = Store(s.database_url)
        self.ledger = Ledger(datetime.now(timezone.utc).date())
        self.products: list[Product] = []
        self.product_by_id: dict[str, Product] = {}
        self.campaigns: list[Campaign] = []
        self.campaign_by_id: dict[str, Campaign] = {}
        self.index = CampaignIndex([])
        self.categories: list[str] = []
        self.loaded_at = 0.0
        self.flush_failing_since: float | None = None
        self.limiter = RateLimiter(s.rate, s.burst)
        self.rng = random.Random()

    async def refresh(self) -> None:
        products, campaigns = await self.store.products(), await self.store.campaigns()
        self.products = products
        self.product_by_id = {p.id: p for p in products}
        self.categories = sorted({p.category for p in products})
        self.campaigns = campaigns
        self.campaign_by_id = {c.id: c for c in campaigns}
        self.index = CampaignIndex(campaigns)
        self.loaded_at = time.monotonic()

    async def flush_once(self) -> int:
        batch = self.ledger.take(self.s.batch)
        if not batch:
            return 0
        t = time.perf_counter()
        try:
            inserted = await self.store.write(batch)
        except Exception:
            self.ledger.put_back(batch)
            m.FLUSH_ERRORS.inc()
            if self.flush_failing_since is None:
                self.flush_failing_since = time.monotonic()
            raise
        m.FLUSH_SECONDS.observe(time.perf_counter() - t)
        self.flush_failing_since = None
        dup = self.ledger.undo_duplicates(batch, inserted)
        m.FLUSH_ROWS.labels("inserted").inc(len(inserted))
        if dup:
            m.FLUSH_ROWS.labels("duplicate").inc(dup)
        return len(batch)


async def _refresher(st: State) -> None:
    while True:
        await asyncio.sleep(st.s.refresh_interval)
        try:
            await st.refresh()
        except Exception:
            log.exception("campaign refresh failed; serving the last good copy")


async def _flusher(st: State) -> None:
    backoff = st.s.flush_interval
    while True:
        await asyncio.sleep(backoff)
        try:
            while await st.flush_once() >= st.s.batch:
                pass  # a full batch means more is waiting
            backoff = st.s.flush_interval
        except Exception:
            log.exception("event flush failed; will retry")
            backoff = min(10.0, backoff * 2)


async def _gauges(st: State) -> None:
    while True:
        m.QUEUE.set(len(st.ledger.queue))
        m.CACHE_AGE.set(time.monotonic() - st.loaded_at if st.loaded_at else 0)
        q = st.ledger.queue
        m.OLDEST_UNFLUSHED.set((datetime.now(timezone.utc) - q[0].at).total_seconds() if q else 0)
        await asyncio.sleep(1)


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        st = State(settings or Settings())
        app.state.st = st
        await st.store.open()
        await st.refresh()
        st.ledger.load(st.ledger.day, await st.store.delivery(st.ledger.day))
        tasks = [asyncio.create_task(f(st)) for f in (_refresher, _flusher, _gauges)]
        try:
            yield
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            # Drain: write everything still queued before the process exits (Render sends SIGTERM first).
            for _ in range(20):
                try:
                    if await st.flush_once() == 0:
                        break
                except Exception:
                    log.exception("final flush failed")
                    await asyncio.sleep(0.5)
            await st.store.close()

    app = FastAPI(title="shelfspace", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")

    CSP = (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    ).encode()

    class Guard:
        """Rate limit for /api/* and security headers, as plain ASGI (BaseHTTPMiddleware is slow)."""

        def __init__(self, inner):
            self.inner = inner

        async def __call__(self, scope, receive, send):
            if scope["type"] != "http":
                return await self.inner(scope, receive, send)
            path = scope["path"]
            docs = path.startswith("/api/docs") or path == "/api/openapi.json"
            if path.startswith("/api/") and not docs:
                st: State = app.state.st
                headers = dict(scope["headers"])
                fwd = headers.get(b"x-forwarded-for", b"").decode()
                key = fwd.split(",")[0].strip() if fwd else (scope["client"][0] if scope.get("client") else "?")
                if not st.limiter.allow(key, time.monotonic()):
                    m.RATE_LIMITED.inc()
                    resp = JSONResponse({"detail": "Too many requests"}, status_code=429, headers={"Retry-After": "1"})
                    return await resp(scope, receive, send)

            async def send_with_headers(message):
                if message["type"] == "http.response.start":
                    h = list(message.get("headers", []))
                    h += [(b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"same-origin")]
                    if not docs:
                        h.append((b"content-security-policy", CSP))
                    message = {**message, "headers": h}
                await send(message)

            await self.inner(scope, receive, send_with_headers)

    app.add_middleware(Guard)

    def st_of(request: Request) -> State:
        return request.app.state.st

    def product_json(p: Product) -> dict:
        return {"id": p.id, "title": p.title, "brand": p.brand, "category": p.category, "price_cents": p.price_cents}

    @app.get("/api/search")
    async def search(
        request: Request,
        q: str = Query("", max_length=80),
        category: str | None = Query(None, max_length=40),
        user: str = Query("anon", max_length=40, pattern=r"^[A-Za-z0-9_-]+$"),
        slots: int = Query(2, ge=0, le=4),
    ):
        st = st_of(request)
        t = time.perf_counter()
        now = datetime.now(timezone.utc)
        st.ledger.roll(now)
        category = category or None
        org = organic(st.products, q, category)
        cands = st.index.candidates(q, category)
        terms = query_terms(q)
        rand = [st.rng.random() for _ in cands]
        out = run_auction(cands, st.ledger.delivery, q, category, slots, now, rand)
        auction_id = str(uuid.uuid4())
        issued = int(time.time())
        sponsored = []
        for w in out.winners:
            p = st.product_by_id.get(w.campaign.product_id)
            if p is None:
                continue
            pl = Placement(auction_id, w.campaign.id, p.id, w.slot, w.price_cents, user, issued)
            sponsored.append(
                {
                    "slot": w.slot,
                    "product": product_json(p),
                    "advertiser": w.campaign.advertiser,
                    "token": sign(pl, st.s.secret),
                }
            )
        taken = {s["product"]["id"] for s in sponsored}
        org = [p for p in org if p.id not in taken][:10]
        took = time.perf_counter() - t
        m.AUCTION_SECONDS.observe(took)
        m.AUCTIONS.labels(str(len(sponsored))).inc()
        # Campaigns the index never returned did not match this search at all.
        reasons: dict[str, int] = {"no_match": len(st.campaigns) - len(cands)} if len(st.campaigns) > len(cands) else {}
        for lo in out.losers:
            reasons[lo.reason] = reasons.get(lo.reason, 0) + 1
            m.LOSERS.labels(lo.reason).inc()
        if len(st.campaigns) > len(cands):
            m.LOSERS.labels("no_match").inc(len(st.campaigns) - len(cands))
        return {
            "auction_id": auction_id,
            "took_ms": round(took * 1000, 3),
            "sponsored": sponsored,
            "organic": [product_json(p) for p in org],
            "explain": {
                "reserve_cents": RESERVE_CPC_CENTS,
                "day_elapsed": round(day_fraction(now), 4),
                "winners": [
                    {
                        "campaign_id": w.campaign.id,
                        "advertiser": w.campaign.advertiser,
                        "product_id": w.campaign.product_id,
                        "bid_cents": w.campaign.max_bid_cents,
                        "pctr": round(w.pctr, 5),
                        "relevance": w.relevance,
                        "match": "keyword" if any(not t.isdisjoint(w.campaign.keyword_words) for t in terms) else "category",
                        "score": round(w.score, 4),
                        "next_score": round(w.next_score, 4),
                        "price_cents": w.price_cents,
                    }
                    for w in out.winners
                ],
                "losers": reasons,
                "outranked": [
                    {"campaign_id": lo.campaign_id, "advertiser": st.campaign_by_id[lo.campaign_id].advertiser,
                     "reason": lo.reason}
                    for lo in out.losers if lo.reason in ("outranked", "paced", "budget_spent")
                ][:8],
            },
        }

    def placement(st: State, token: str) -> tuple[Placement, Campaign]:
        try:
            p = verify(token, st.s.secret, int(time.time()))
        except BadToken as e:
            raise HTTPException(400, f"Invalid placement token: {e}") from None
        c = st.campaign_by_id.get(p.campaign_id)
        if c is None:
            raise HTTPException(400, "Unknown campaign")
        return p, c

    def event_response(kind: str, r) -> JSONResponse:
        m.EVENTS.labels(kind, r.status).inc()
        if r.status == "backpressure":
            return JSONResponse({"status": r.status}, status_code=503, headers={"Retry-After": "2"})
        code = 200 if r.status == "duplicate" else 202
        return JSONResponse({"status": r.status, "charged_cents": r.charged_cents}, status_code=code)

    @app.post("/api/events/impression")
    async def impression(request: Request, body: EventIn):
        st = st_of(request)
        try:
            p, _ = placement(st, body.token)
        except HTTPException:
            m.EVENTS.labels("impression", "invalid").inc()
            raise
        return event_response("impression", st.ledger.impression(str(body.event_id), p, datetime.now(timezone.utc)))

    @app.post("/api/events/click")
    async def click(request: Request, body: EventIn):
        st = st_of(request)
        try:
            p, c = placement(st, body.token)
        except HTTPException:
            m.EVENTS.labels("click", "invalid").inc()
            raise
        r = st.ledger.click(str(body.event_id), p, c.daily_budget_cents, datetime.now(timezone.utc))
        if r.charged_cents:
            m.CHARGED.inc(r.charged_cents)
        return event_response("click", r)

    @app.get("/api/campaigns")
    async def campaigns(request: Request):
        st = st_of(request)
        now = datetime.now(timezone.utc)
        st.ledger.roll(now)
        rows = []
        for c in st.campaigns:
            d = st.ledger.delivery.get(c.id)
            spent, imps, clicks = (d.spent_cents, d.impressions, d.clicks) if d else (0, 0, 0)
            rows.append(
                {
                    "id": c.id,
                    "advertiser": c.advertiser,
                    "product": st.product_by_id[c.product_id].title if c.product_id in st.product_by_id else c.product_id,
                    "keywords": list(c.keywords),
                    "bid_cents": c.max_bid_cents,
                    "budget_cents": c.daily_budget_cents,
                    "spent_cents": spent,
                    "impressions": imps,
                    "clicks": clicks,
                    "pctr": round(estimated_ctr(d or Delivery()), 5),
                    "pace": round(pace_probability(c.daily_budget_cents, spent, now), 3),
                    "active": c.active,
                }
            )
        return {"day": str(st.ledger.day), "day_elapsed": round(day_fraction(now), 4), "categories": st.categories,
                "campaigns": rows}

    @app.get("/healthz")
    async def healthz():
        return {"ok": True}

    @app.get("/readyz")
    async def readyz(request: Request):
        st = st_of(request)
        age = time.monotonic() - st.loaded_at
        failing = st.flush_failing_since is not None and time.monotonic() - st.flush_failing_since > 30
        ok = age < 60 and not failing
        body = {"ok": ok, "cache_age_s": round(age, 1), "queue": len(st.ledger.queue), "flush_failing": failing}
        return JSONResponse(body, status_code=200 if ok else 503)

    @app.get("/metrics")
    async def prom():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    if WEB.is_dir():
        app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app
