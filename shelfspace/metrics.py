"""Prometheus metrics. Label sets are small and fixed, so cardinality stays bounded."""

from prometheus_client import Counter, Gauge, Histogram

AUCTION_SECONDS = Histogram(
    "shelfspace_auction_seconds",
    "Time to rank organic results and run the sponsored auction (in process, no database).",
    buckets=(0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25),
)
AUCTIONS = Counter("shelfspace_auctions_total", "Auctions by how many sponsored slots were filled.", ["filled"])
LOSERS = Counter("shelfspace_auction_losers_total", "Campaigns that did not win, by reason.", ["reason"])
EVENTS = Counter("shelfspace_events_total", "Impression and click events by result.", ["kind", "result"])
CHARGED = Counter("shelfspace_charged_cents_total", "Cents charged to advertisers for clicks.")
QUEUE = Gauge("shelfspace_event_queue_depth", "Events waiting to be written to Postgres.")
FLUSH_SECONDS = Histogram(
    "shelfspace_flush_seconds",
    "Time to write one batch of events and spend counters.",
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
)
FLUSH_ROWS = Counter("shelfspace_flushed_events_total", "Events written, by outcome.", ["outcome"])
FLUSH_ERRORS = Counter("shelfspace_flush_errors_total", "Batches that failed to write and were kept for retry.")
CACHE_AGE = Gauge("shelfspace_campaign_cache_age_seconds", "Seconds since campaigns were last loaded from Postgres.")
OLDEST_UNFLUSHED = Gauge("shelfspace_oldest_unflushed_event_seconds", "Age of the oldest event not yet in Postgres.")
RATE_LIMITED = Counter("shelfspace_rate_limited_total", "Requests refused by the per-client rate limit.")
