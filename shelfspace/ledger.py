"""Delivery ledger: today's spend per campaign, the budget gate for clicks, and write-behind to Postgres.

Hot path (no database): the auction reads `delivery` and clicks are gated against it. The check and the
charge run with no `await` between them, so inside one process two clicks cannot both pass the gate
for the last cents of a budget.

Write-behind: events wait in a queue and are written in batches. Postgres stays the source of truth:
an event is counted in `spend_daily` only if its row was really inserted (event_id is the primary key),
so a retried or replayed event is never charged twice, even after a restart has emptied the
in-memory duplicate filter. If the database says an event was a duplicate, its in-memory effect is
undone.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from datetime import date, datetime, timezone

from .auction import Delivery
from .tokens import Placement

SEEN_MAX = 200_000


@dataclass(frozen=True)
class Event:
    event_id: str
    kind: str  # impression | click
    placement: Placement
    price_cents: int  # charged amount; 0 for impressions and for clicks over budget
    at: datetime

    @property
    def day(self) -> date:
        return self.at.astimezone(timezone.utc).date()


@dataclass(frozen=True)
class Result:
    status: str  # accepted | duplicate | over_budget | backpressure
    charged_cents: int = 0


class Ledger:
    def __init__(self, today: date, max_queue: int = 50_000):
        self.day = today
        self.delivery: dict[str, Delivery] = {}
        self._seen: OrderedDict[str, None] = OrderedDict()
        self.queue: list[Event] = []
        self.max_queue = max_queue

    # ---- loading and day roll-over -------------------------------------------------------------
    def load(self, day: date, rows: list[tuple[str, int, int, int]]) -> None:
        """Replace today's numbers with what Postgres has (campaign_id, spent, impressions, clicks)."""
        self.day = day
        self.delivery = {cid: Delivery(spent, imps, clicks) for cid, spent, imps, clicks in rows}

    def roll(self, now: datetime) -> None:
        today = now.astimezone(timezone.utc).date()
        if today != self.day:
            self.day = today
            self.delivery = {}

    def _d(self, cid: str) -> Delivery:
        d = self.delivery.get(cid)
        if d is None:
            d = self.delivery[cid] = Delivery()
        return d

    def _remember(self, event_id: str) -> bool:
        """True if new. Keeps the most recent SEEN_MAX ids."""
        if event_id in self._seen:
            self._seen.move_to_end(event_id)
            return False
        self._seen[event_id] = None
        if len(self._seen) > SEEN_MAX:
            self._seen.popitem(last=False)
        return True

    # ---- events ---------------------------------------------------------------------------------
    def impression(self, event_id: str, p: Placement, now: datetime) -> Result:
        if len(self.queue) >= self.max_queue:
            return Result("backpressure")
        if not self._remember(event_id):
            return Result("duplicate")
        self.roll(now)
        self._d(p.campaign_id).impressions += 1
        self.queue.append(Event(event_id, "impression", p, 0, now))
        return Result("accepted")

    def click(self, event_id: str, p: Placement, budget_cents: int, now: datetime) -> Result:
        if len(self.queue) >= self.max_queue:
            return Result("backpressure")
        if not self._remember(event_id):
            return Result("duplicate")
        self.roll(now)
        d = self._d(p.campaign_id)
        d.clicks += 1
        if d.spent_cents + p.price_cents > budget_cents:
            # The shopper still gets the click; the advertiser is not charged past the budget.
            self.queue.append(Event(event_id, "click", p, 0, now))
            return Result("over_budget")
        d.spent_cents += p.price_cents
        self.queue.append(Event(event_id, "click", p, p.price_cents, now))
        return Result("accepted", p.price_cents)

    # ---- write-behind ---------------------------------------------------------------------------
    def take(self, n: int) -> list[Event]:
        batch, self.queue = self.queue[:n], self.queue[n:]
        return batch

    def put_back(self, batch: list[Event]) -> None:
        """A flush failed: keep the events, oldest first, for the next try."""
        self.queue = batch + self.queue

    def undo_duplicates(self, batch: list[Event], inserted: set[str]) -> int:
        """Postgres refused some rows as duplicates (seen before a restart). Remove their effect."""
        undone = 0
        for e in batch:
            if e.event_id in inserted or e.day != self.day:
                continue
            d = self._d(e.placement.campaign_id)
            if e.kind == "impression":
                d.impressions -= 1
            else:
                d.clicks -= 1
                d.spent_cents -= e.price_cents
            undone += 1
        return undone


def spend_increments(batch: list[Event], inserted: set[str]) -> dict[tuple[str, date], list[int]]:
    """Per (campaign, day): [spent, impressions, clicks] for the rows Postgres really inserted."""
    inc: dict[tuple[str, date], list[int]] = {}
    for e in batch:
        if e.event_id not in inserted:
            continue
        row = inc.setdefault((e.placement.campaign_id, e.day), [0, 0, 0])
        if e.kind == "impression":
            row[1] += 1
        else:
            row[0] += e.price_cents
            row[2] += 1
    return inc
