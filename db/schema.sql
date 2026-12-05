-- shelfspace: sponsored placements in ecommerce search (synthetic catalog).

CREATE TABLE IF NOT EXISTS products (
  id          text PRIMARY KEY,
  title       text    NOT NULL,
  brand       text    NOT NULL,
  category    text    NOT NULL,
  price_cents integer NOT NULL CHECK (price_cents > 0),
  popularity  real    NOT NULL DEFAULT 0          -- organic ranking prior, 0..1
);

CREATE TABLE IF NOT EXISTS campaigns (
  id                 text PRIMARY KEY,
  advertiser         text    NOT NULL,
  product_id         text    NOT NULL REFERENCES products (id),
  keywords           text[]  NOT NULL DEFAULT '{}',
  categories         text[]  NOT NULL DEFAULT '{}',
  max_bid_cents      integer NOT NULL CHECK (max_bid_cents > 0),     -- cost per click ceiling
  daily_budget_cents integer NOT NULL CHECK (daily_budget_cents > 0),
  active             boolean NOT NULL DEFAULT true,
  created_at         timestamptz NOT NULL DEFAULT now()
);

-- Spend and delivery per campaign per UTC day. Written in batches by the service (write-behind).
CREATE TABLE IF NOT EXISTS spend_daily (
  campaign_id  text   NOT NULL REFERENCES campaigns (id),
  day          date   NOT NULL,
  spent_cents  bigint NOT NULL DEFAULT 0,
  impressions  bigint NOT NULL DEFAULT 0,
  clicks       bigint NOT NULL DEFAULT 0,
  PRIMARY KEY (campaign_id, day)
);

-- Impression and click events. event_id is chosen by the client, so retries are harmless.
CREATE TABLE IF NOT EXISTS events (
  event_id     uuid PRIMARY KEY,
  kind         text NOT NULL CHECK (kind IN ('impression', 'click')),
  auction_id   uuid NOT NULL,
  campaign_id  text NOT NULL REFERENCES campaigns (id),
  user_key     text NOT NULL,
  price_cents  integer NOT NULL DEFAULT 0,       -- charged on click (CPC)
  at           timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS events_campaign_at_idx ON events (campaign_id, at DESC);
