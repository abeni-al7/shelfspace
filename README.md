# shelfspace

A small sponsored-placements service for ecommerce search. A shopper searches a store; the service returns
organic results plus up to two **sponsored slots** chosen by a second-price auction on cost per click, with even
budget pacing, signed click tokens and a write-behind spend ledger in PostgreSQL.

**Live demo:** https://shelfspace-wss5.onrender.com (free Render instance: the first request after a quiet period can
take about a minute while it wakes up). Search, click an ad, then send the same click again and watch the ledger.

All products, brands and advertisers are made up.

## What happens on one search

1. **Candidates and relevance.** An inverted index (keyword word → campaigns, category → campaigns) returns only
   the campaigns that can match. Relevance is the share of the shopper's words the campaign's keywords cover:
   for "running shoes", a "trail running shoes" campaign gets 1.0 and a "recovery sandals, running" campaign 0.5.
   A category-only match gets 0.6.
2. **Budget and pacing.** A campaign with less than the 5¢ reserve left sits out. A campaign that has spent faster
   than the clock (for example 75% of its budget by midday) enters only some auctions, with a probability that
   falls the further ahead it is, so its budget lasts the whole UTC day.
3. **Ranking.** score = bid × expected click rate × relevance. The expected click rate has a Bayesian prior
   (2% worth 200 impressions), so one lucky click does not make a campaign look great. One slot per product.
4. **Price (generalized second price).** A winner pays the lowest whole-cent price that still keeps it above the
   next campaign, plus one cent, never above its bid and never below the reserve. A campaign with a better click
   rate can win against a higher bid and pay less than its own bid.
5. **Signed placement token.** Each slot carries an HMAC-SHA256 token with the auction id, campaign, product,
   slot, price, user and time. Impressions and clicks must send it back, so a client cannot change the price or
   the campaign, and a token stops working after 30 minutes.

The auction, the ranking and the ledger are pure Python and run in memory: request handlers never wait on the
database.

## Money correctness

- **Never charged past the budget.** The budget check and the charge run with no `await` between them, and all
  handlers are `async def` on one event loop (FastAPI would run plain `def` handlers in a thread pool, where two
  clicks could race). A click that would pass the budget is recorded but not charged.
- **Never charged twice.** The client chooses the `event_id`. A repeated id is refused in memory; after a restart
  (empty memory) Postgres refuses it by primary key, spend is added only for rows really inserted, and the
  in-memory effect of the duplicate is undone.
- **Write-behind.** Events are written in batches (`INSERT ... SELECT unnest(...) ON CONFLICT DO NOTHING
  RETURNING`, then one upsert into `spend_daily`, in one transaction). A failed batch is kept in order and retried
  with backoff; a full queue answers 503 with `Retry-After` instead of growing without limit; on SIGTERM the
  service writes everything still queued before it exits.

These are tested: property tests on random click sequences, and integration tests against a real Postgres
(duplicate click, replay after a restart, 200 concurrent clicks on a small budget).

## Observability and operations

- `/metrics` (Prometheus): auction latency, fill, why campaigns lost, events by result, cents charged, queue depth,
  age of the oldest unflushed event, flush time and errors, campaign cache age, rate-limited requests.
- `ops/prometheus/alerts.yml`: 7 alert rules (slow auction, events not reaching Postgres, backpressure, flush
  errors, stale campaigns, invalid-token spike, fill-rate drop against yesterday). Checked by `promtool` in CI.
- `ops/grafana/shelfspace.json`: dashboard for the same metrics.
- `ops/cloudformation/service.yml`: the same container on ECS Fargate behind an ALB with CloudWatch alarms
  (5xx, p99 latency, healthy hosts) and secrets from Secrets Manager. Linted with `cfn-lint` in CI; not deployed.
  The live demo runs from `render.yaml`.
- `/healthz` (process up) and `/readyz` (campaigns fresh and flushes not failing for 30 s).
- Least privilege: the service connects with a role that can read and write rows but cannot create, drop or
  truncate tables.

## CI

- **test**: unit tests, integration tests against a Postgres service container, `cfn-lint`, `promtool`, and a
  Docker build.
- **stability** (separate job): seeds the database, runs the in-process auction benchmark, starts the real
  server, puts 40 virtual shoppers on it for 60 seconds (searches, impressions, clicks, and 20% of clicks sent
  twice), then checks in Postgres that no campaign is over budget and that events and charged cents match what
  the service reported exactly. Then it sends SIGTERM and checks that every accepted event reached Postgres.
  Results are uploaded as a build artifact.

## Numbers (CI stability run [47555752596](https://github.com/abeni-al7/shelfspace/actions/runs/47555752596), 5 Dec 2026)

One uvicorn process and Postgres 17 on a GitHub-hosted runner, with the Python load generator on the same machine
(so the HTTP latencies include the generator's own CPU use; they are an upper bound, not the service alone).

| What | Result |
|---|---|
| Auction + organic ranking in process, 42 campaigns | p50 32 µs, p99 60 µs |
| Same, 2,000 campaigns (index lookup) | p50 0.32 ms, p99 1.06 ms |
| HTTP, 40 virtual shoppers for 60 s | about 890 requests/s, 0 errors, search p50 24 ms, p99 218 ms |
| Campaigns charged over budget | 0 |
| Events and charged cents in Postgres vs reported by the service | 31,297 = 31,297 and 31,780¢ = 31,780¢ |
| Duplicate clicks sent (same event id) | 499, none charged |
| Events in Postgres after SIGTERM | all 31,297 |

The demo instance on Render's free plan is much smaller (a fraction of one CPU), so expect it to be slower.

## Run it

```bash
docker run -d --name pg -e POSTGRES_PASSWORD=pg -p 5432:5432 postgres:17-alpine
export DATABASE_URL=postgresql://postgres:pg@localhost:5432/postgres
python -m venv .venv && .venv/bin/pip install -e ".[test]"
.venv/bin/python -c "import os,psycopg,pathlib; psycopg.connect(os.environ['DATABASE_URL'],autocommit=True).execute(pathlib.Path('db/schema.sql').read_text())"
.venv/bin/python -m shelfspace.seed
CLICK_TOKEN_SECRET=$(openssl rand -hex 24) .venv/bin/uvicorn shelfspace.app:create_app --factory --port 8000
TEST_DATABASE_URL=$DATABASE_URL .venv/bin/pytest -q
.venv/bin/python loadtest/run.py --users 40 --procs 2 --seconds 60 --db "$DATABASE_URL"
```

## Scaling out (not done here)

Spend lives in one process, which is why the CloudFormation service runs one task and stops the old task before
starting a new one. To run several instances, the budget gate would move to a shared store (for example a Redis
Lua script that checks and increments in one step) with Postgres still the source of truth, and the duplicate
filter would move with it.

## Notes

The demo page design follows a newspaper ad dummy (see `DESIGN.md`). Fonts: Libre Franklin and DM Mono (SIL Open
Font License), self-hosted. I built this with an AI coding assistant and checked the numbers above by running
the tests and load tests myself.

MIT license.
