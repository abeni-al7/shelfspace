"""Sponsored-slot auction. Pure functions only: no I/O, no clock, no randomness of its own.

Ranking: generalized second price on cost per click (CPC).
  score  = bid * pCTR * relevance
  price  = the lowest CPC that would still have kept this campaign above the next one,
           plus one cent, never more than its own bid and never less than the reserve.
An advertiser pays only when a shopper clicks, and never more than their bid.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

RESERVE_CPC_CENTS = 5
PRIOR_CTR = 0.02          # what we assume before a campaign has history
PRIOR_WEIGHT = 200        # how many impressions the prior is worth
KEYWORD_RELEVANCE = 1.0   # query shares a word with the campaign's keywords
CATEGORY_RELEVANCE = 0.6  # only the shopper's category matches


_WORD = re.compile(r"[a-z0-9]+")


def words(text: str) -> set[str]:
    """Lower-case word set, with a naive plural fold so 'shoes' matches 'shoe'."""
    out = set()
    for w in _WORD.findall(text.lower()):
        out.add(w)
        if len(w) > 3 and w.endswith("s"):
            out.add(w[:-1])
    return out


@dataclass(frozen=True)
class Campaign:
    id: str
    advertiser: str
    product_id: str
    keywords: tuple[str, ...]
    categories: tuple[str, ...]
    max_bid_cents: int
    daily_budget_cents: int
    active: bool = True
    keyword_words: frozenset[str] = field(default=frozenset(), compare=False, repr=False)

    def __post_init__(self) -> None:
        # Tokenize once when campaigns load, not on every auction.
        object.__setattr__(self, "keyword_words", frozenset(w for k in self.keywords for w in words(k)))


@dataclass
class Delivery:
    """Today's delivery for one campaign (UTC day)."""

    spent_cents: int = 0
    impressions: int = 0
    clicks: int = 0


@dataclass(frozen=True)
class Candidate:
    campaign: Campaign
    relevance: float
    pctr: float
    score: float


@dataclass(frozen=True)
class Winner:
    campaign: Campaign
    slot: int
    price_cents: int
    score: float
    pctr: float
    relevance: float
    next_score: float = 0.0  # score of the campaign ranked just below; sets the price


@dataclass(frozen=True)
class Loser:
    campaign_id: str
    reason: str  # no_match | budget_spent | paced | outranked | below_reserve | inactive


@dataclass
class Outcome:
    winners: list[Winner] = field(default_factory=list)
    losers: list[Loser] = field(default_factory=list)


def query_terms(text: str) -> list[set[str]]:
    """One set per word the shopper typed (the word and its plural fold)."""
    return [words(t) for t in _WORD.findall(text.lower())]


def relevance(c: Campaign, terms: list[set[str]], category: str | None) -> float:
    """Share of the shopper's words that the campaign's keywords cover, times KEYWORD_RELEVANCE.
    'running shoes' gives 1.0 to a 'trail running shoes' campaign and 0.5 to 'recovery sandals, running'.
    A category-only match counts CATEGORY_RELEVANCE."""
    if terms:
        hit = sum(1 for t in terms if not t.isdisjoint(c.keyword_words))
        if hit:
            return round(KEYWORD_RELEVANCE * hit / len(terms), 4)
    if category and category in c.categories:
        return CATEGORY_RELEVANCE
    return 0.0


def estimated_ctr(d: Delivery) -> float:
    """Click-through rate with a Bayesian prior, so one lucky click does not make a campaign look great."""
    return (d.clicks + PRIOR_CTR * PRIOR_WEIGHT) / (d.impressions + PRIOR_WEIGHT)


def day_fraction(now: datetime) -> float:
    now = now.astimezone(timezone.utc)
    return (now.hour * 3600 + now.minute * 60 + now.second) / 86_400


def pace_probability(budget_cents: int, spent_cents: int, now: datetime, slack: float = 0.05) -> float:
    """Even pacing. A campaign that has spent ahead of the clock enters fewer auctions, so a
    morning traffic spike does not use up the whole day's budget before noon.

    Returns the probability of entering this auction: 1.0 while on or behind schedule, falling
    towards 0 as spend gets ahead of the clock.
    """
    if spent_cents >= budget_cents:
        return 0.0
    target = min(1.0, day_fraction(now) + slack)
    used = spent_cents / budget_cents
    if used <= target:
        return 1.0
    # Ahead of schedule: back off in proportion to how far ahead.
    ahead = (used - target) / max(1e-9, 1.0 - target)
    return max(0.0, 1.0 - ahead) ** 2


class CampaignIndex:
    """Inverted index: keyword word -> campaigns, category -> campaigns. Built once per campaign reload, so a
    search scores only the campaigns that can match instead of scanning every campaign."""

    def __init__(self, campaigns: list[Campaign]):
        self.campaigns = campaigns
        self._order = {c.id: i for i, c in enumerate(campaigns)}
        self._by_word: dict[str, list[Campaign]] = {}
        self._by_cat: dict[str, list[Campaign]] = {}
        for c in campaigns:
            for w in c.keyword_words:
                self._by_word.setdefault(w, []).append(c)
            for cat in c.categories:
                self._by_cat.setdefault(cat, []).append(c)

    def candidates(self, query: str, category: str | None) -> list[Campaign]:
        seen: dict[str, Campaign] = {}
        for w in words(query):
            for c in self._by_word.get(w, ()):
                seen[c.id] = c
        if category:
            for c in self._by_cat.get(category, ()):
                seen[c.id] = c
        return sorted(seen.values(), key=lambda c: self._order[c.id])


def run_auction(
    campaigns: list[Campaign],
    delivery: dict[str, Delivery],
    query: str,
    category: str | None,
    slots: int,
    now: datetime,
    rand: float | list[float] | None = None,
    exclude_products: set[str] | None = None,
) -> Outcome:
    """Pick up to `slots` sponsored products for a search.

    `rand` gives the pacing coin flips (one value in [0, 1) per campaign, in input order, or one
    value for all). It is passed in so tests and replays are deterministic.
    """
    terms = query_terms(query)
    out = Outcome()
    cands: list[Candidate] = []
    exclude_products = exclude_products or set()
    for i, c in enumerate(campaigns):
        if not c.active:
            out.losers.append(Loser(c.id, "inactive"))
            continue
        rel = relevance(c, terms, category)
        if rel == 0.0 or c.product_id in exclude_products:
            out.losers.append(Loser(c.id, "no_match"))
            continue
        if c.max_bid_cents < RESERVE_CPC_CENTS:
            out.losers.append(Loser(c.id, "below_reserve"))
            continue
        d = delivery.get(c.id) or Delivery()
        if d.spent_cents + RESERVE_CPC_CENTS > c.daily_budget_cents:
            out.losers.append(Loser(c.id, "budget_spent"))
            continue
        p = pace_probability(c.daily_budget_cents, d.spent_cents, now)
        r = rand[i] if isinstance(rand, list) else (rand if rand is not None else 0.0)
        if r >= p:
            out.losers.append(Loser(c.id, "paced"))
            continue
        ctr = estimated_ctr(d)
        cands.append(Candidate(c, rel, ctr, c.max_bid_cents * ctr * rel))

    # Highest score first; ties go to the older id so the order is stable.
    cands.sort(key=lambda x: (-x.score, x.campaign.id))

    # One slot per product: two advertisers bidding on the same product cannot fill both slots.
    seen_products: set[str] = set()
    ranked: list[Candidate] = []
    for cand in cands:
        if cand.campaign.product_id in seen_products:
            out.losers.append(Loser(cand.campaign.id, "outranked"))
            continue
        seen_products.add(cand.campaign.product_id)
        ranked.append(cand)

    for i, cand in enumerate(ranked):
        if i >= slots:
            out.losers.append(Loser(cand.campaign.id, "outranked"))
            continue
        below = ranked[i + 1].score if i + 1 < len(ranked) else 0.0
        # Smallest whole-cent bid that still beats the next campaign: floor(need) + 1.
        need = math.floor(below / (cand.pctr * cand.relevance)) + 1 if below > 0 else 0
        price = min(cand.campaign.max_bid_cents, max(RESERVE_CPC_CENTS, need))
        out.winners.append(
            Winner(cand.campaign, len(out.winners), price, cand.score, cand.pctr, cand.relevance, below)
        )
    return out
