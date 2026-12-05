"""Postgres access. Only the background tasks call this; request handlers never wait on the database."""

from __future__ import annotations

from datetime import date

from psycopg_pool import AsyncConnectionPool

from .auction import Campaign
from .catalog import Product
from .ledger import Event, spend_increments


class Store:
    def __init__(self, url: str, max_size: int = 4):
        # Small pool: only the refresher, the flusher and the read-only stats endpoint use it.
        self.pool = AsyncConnectionPool(url, min_size=1, max_size=max_size, open=False, kwargs={"autocommit": True, "prepare_threshold": None})

    async def open(self) -> None:
        await self.pool.open(wait=True, timeout=30)

    async def close(self) -> None:
        await self.pool.close()

    async def ping(self) -> bool:
        async with self.pool.connection() as conn:
            await conn.execute("SELECT 1")
        return True

    async def products(self) -> list[Product]:
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT id, title, brand, category, price_cents, popularity FROM products ORDER BY id"
            )
            return [Product(*r) for r in await cur.fetchall()]

    async def campaigns(self) -> list[Campaign]:
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """SELECT id, advertiser, product_id, keywords, categories, max_bid_cents, daily_budget_cents, active
                   FROM campaigns ORDER BY created_at, id"""
            )
            return [
                Campaign(r[0], r[1], r[2], tuple(r[3]), tuple(r[4]), r[5], r[6], r[7]) for r in await cur.fetchall()
            ]

    async def delivery(self, day: date) -> list[tuple[str, int, int, int]]:
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT campaign_id, spent_cents, impressions, clicks FROM spend_daily WHERE day = %s", (day,)
            )
            return [(r[0], int(r[1]), int(r[2]), int(r[3])) for r in await cur.fetchall()]

    async def write(self, batch: list[Event]) -> set[str]:
        """Insert events and add their spend in one transaction. Returns the event ids really inserted."""
        if not batch:
            return set()
        async with self.pool.connection() as conn:
            async with conn.transaction():
                cur = await conn.execute(
                    """INSERT INTO events (event_id, kind, auction_id, campaign_id, user_key, price_cents, at)
                       SELECT * FROM unnest(%s::uuid[], %s::text[], %s::uuid[], %s::text[], %s::text[],
                                            %s::int[], %s::timestamptz[])
                       ON CONFLICT (event_id) DO NOTHING
                       RETURNING event_id::text""",
                    (
                        [e.event_id for e in batch],
                        [e.kind for e in batch],
                        [e.placement.auction_id for e in batch],
                        [e.placement.campaign_id for e in batch],
                        [e.placement.user_key for e in batch],
                        [e.price_cents for e in batch],
                        [e.at for e in batch],
                    ),
                )
                inserted = {r[0] for r in await cur.fetchall()}
                inc = spend_increments(batch, inserted)
                if inc:
                    keys = list(inc)
                    await conn.execute(
                        """INSERT INTO spend_daily AS s (campaign_id, day, spent_cents, impressions, clicks)
                           SELECT * FROM unnest(%s::text[], %s::date[], %s::bigint[], %s::bigint[], %s::bigint[])
                           ON CONFLICT (campaign_id, day) DO UPDATE SET
                             spent_cents = s.spent_cents + EXCLUDED.spent_cents,
                             impressions = s.impressions + EXCLUDED.impressions,
                             clicks      = s.clicks + EXCLUDED.clicks""",
                        (
                            [k[0] for k in keys],
                            [k[1] for k in keys],
                            [inc[k][0] for k in keys],
                            [inc[k][1] for k in keys],
                            [inc[k][2] for k in keys],
                        ),
                    )
        return inserted
