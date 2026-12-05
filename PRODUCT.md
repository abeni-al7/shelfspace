# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
Primary: an engineer or engineering manager on Constructor's Retail Media team, reviewing a job applicant's
portfolio for 2 to 5 minutes. They know search, ads auctions, budgets and pacing far better than most people.
They want to see, quickly and with real numbers, whether the applicant understands how a sponsored placement is
chosen, priced, paced and billed, and whether the service would survive production (latency, retries, budgets,
observability).
Secondary: the applicant's other reviewers (backend engineers) who open the API docs, metrics and repo.

## Product purpose
shelfspace is a small sponsored-placements service for ecommerce search. A shopper searches a synthetic store;
the service returns organic results plus up to two sponsored slots chosen by a second-price auction on cost per
click, with even budget pacing, signed click tokens and a write-behind spend ledger in Postgres. The demo page
lets a reviewer run searches, click ads, and watch prices, pacing and spend change, with the auction's reasoning
shown next to the results.

## Brand personality
Precise, candid, engineered. A trading-desk ticket or an exchange's order book more than a shop. Every number is
real and explained; nothing is decoration.

## Anti-references
- Generic SaaS dashboard: gradient hero, KPI cards with icons, purple accents, glass panels.
- Fake ecommerce clone of a real retailer (no real brand look, no real logos; all brands are fictional).
- Casino or ad-tech marketing gloss.

## Design principles
1. Show the decision: each sponsored slot sits next to why it won and what it paid.
2. Money is exact: cents, tabular figures, never rounded into vagueness.
3. The store is a stage, not the product: the auction and the ledger are the product.
4. One screen tells the story; details are one click away.

## Accessibility & inclusion
WCAG 2.2 AA contrast; full keyboard use; state never shown by colour alone; reduced motion respected.
