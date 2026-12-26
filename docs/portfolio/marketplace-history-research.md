# Marketplace history, sales and price history: what the official docs say (v1.2)

Read on 2026-10-02, on each service's own documentation pages only (read as a
reader: no sign-in, no key, no API endpoint called). Search snippets and
third-party pages are **not** confirmation: anything only seen there is marked
**unconfirmed**. This note backs the v1.2 plan (questions 1, 5 and 6: CSFloat
sales, long price history, importing your own trades). The earlier note on
prices and keys is [marketplaces-research.md](marketplaces-research.md).

Legend: **Confirmed** = stated on the official page cited. **Unconfirmed** =
not found on an official page (the reason is given). **Inference** = our
reading of a confirmed page, not a statement on it.

| Service | Own trades / sales history | Price history | Used in v1.2 |
|---|---|---|---|
| CSFloat | **none documented** | none documented (site's sales graph: shape **not confirmed**) | lowest ask via `/api/v1/listings` (step 5b); manual sales, step 7 |
| Skinport | `GET /v1/account/transactions` (confirmed) | aggregates only (24 h / 7 / 30 / 90 days) | import, step 6 |
| DMarket | `user-offers/closed`, `user-targets/closed` (confirmed) | `last-sales`, up to 12 months (confirmed) | import (step 6), history (step 5) |
| Waxpeer | `my-history` (confirmed, path inconsistent in its docs) | none documented | import, step 6 |
| Steam | `IEconService/GetTradeHistory` (confirmed, return fields not listed) | **no official API**; `pricehistory` / `priceoverview` undocumented | prices + lifetime history (steps 3, 5), optional trade times (step 7) |
| Pricempire | — | paid, Enterprise only, 180 days (official GitHub) | not used |
| SteamApis | — | paid `GET /v2/price-history` (confirmed) | optional, off unless a key is pasted: Buff163 line (step 5b) |

**the owner's decision (2026-10-02): the free route.** Steam's own price JSON read
with the user's Steam sign-in, plus DMarket's `last-sales` with the DMarket
key. No paid service (Pricempire, SteamApis).

---

## CSFloat

Source: <https://docs.csfloat.com/> (one page).

| Fact | Status |
|---|---|
| Documented endpoints: `GET /api/v1/listings`, `GET /api/v1/listings/<ID>`, `POST /api/v1/listings` only | Confirmed |
| Auth: header `Authorization: <API-KEY>`; the key comes from the profile's "developer" tab | Confirmed |
| Rate limits | **None documented** |
| An endpoint for your own trades or sales | **None documented** |
| A price-history endpoint | **None documented** |
| Listing objects carry an `scm` (Steam Community Market) price | Confirmed |
| A sale is delivered by a Steam trade offer | **Unconfirmed**: <https://csfloat.com/how-it-works> and <https://csfloat.com/faq> could not be read; the blog <https://blog.csfloat.com/introducing-trade-2-0-and-affiliates/> only says the seller accepts or cancels before delivery |
| Seller sends a Steam trade offer within 1 h, 18 h to keep it open, credited about 8 days later | **Unconfirmed** (search snippet only) |

Consequence: the app cannot read CSFloat sales. A sold copy leaves the
inventory and shows as "Traded" (Steam's inventory history); v1.2 step 7 asks
the user to confirm it as "Sold on CSFloat?" with a typed price or a CSV.

## Skinport

Sources: <https://docs.skinport.com/account/transactions>, <https://docs.skinport.com/sales/history>.

| Fact | Status |
|---|---|
| `GET /v1/account/transactions`, HTTP Basic auth (client id : secret) | Confirmed |
| Query: `page`, `limit` (1–100), `order` | Confirmed |
| Fields: `id`, `type` (`credit` / `withdraw` / `purchase`), `sub_type`, `status`, `amount`, `fee`, `currency`, `created_at`, `updated_at`, `items[]` | Confirmed |
| `items[]`: `sale_id`, `market_hash_name`, `asset_id`, `wear`, `pattern`, `finish`, `amount`, `currency`, `seller_country`, `buyer_country` | Confirmed |
| A sale of yours is a `credit` row | **Inference** (not stated; to be checked against a real-shaped fixture) |
| Rate limit of this endpoint | **Not shown** on the page (a cautious limit of our own, labelled, will be used) |
| `GET /v1/sales/history`: aggregates only, `last_24_hours`, `last_7_days`, `last_30_days`, `last_90_days`, each `min`, `max`, `avg`, `median`, `volume`; no auth; 8 requests / 5 min; Brotli mandatory; cached 5 min | Confirmed |
| A daily time series | **None**: aggregates only |

## DMarket

Sources: <https://docs.dmarket.com/v1/swagger.html>; rate limits on
<https://support.dmarket.com/hc/en-us/articles/25269064897297-What-are-the-rate-limits-for-requests>
(already recorded in [marketplaces-research.md](marketplaces-research.md): Last sales 6 RPS, other methods 20 RPS cumulative).

| Fact | Status |
|---|---|
| Auth: `X-Api-Key`, `X-Sign-Date`, `X-Request-Sign` (Ed25519) | Confirmed |
| `GET /marketplace-api/v1/user-offers/closed` (your sales): `OfferID`, `AssetID`, `Price` (USD), `Title`, `OfferCreatedAt`, `OfferClosedAt`, `Status` (`successful` / `reverted` / `trade_protected`), `Fee`, `FinalizationTime` | Confirmed |
| Filters: `OfferCreated.From/.To`, `OfferClosed.From/.To`, `Finalization.From/.To`, `Status`, `Limit`, `OrderDir` | Confirmed |
| `GET /marketplace-api/v1/user-targets/closed` (your purchases by buy order): `OfferID`, `TargetID`, `AssetID`, `Price`, `Title`, `ClosedAt`, `Status`, `FinalizationTime` | Confirmed |
| `GET /trade-aggregator/v1/last-sales`: `gameId`, `title`, `filters`, `limit` (max 20), `offset`, `txOperationType`; each sale `price`, `date`, `type`; up to 12 months | Confirmed |

## Waxpeer

Sources: <https://docs.waxpeer.com/api/user/my-history>, <https://docs.waxpeer.com/api/user/user>,
<https://docs.waxpeer.com/api/buy-items/history>.

| Fact | Status |
|---|---|
| Auth: the `api` query parameter | Confirmed |
| `POST /v1/my-history` (and a faster `/v2/my-history`); body `skip`, `start`, `end`, `sort`, `all`, `incomings`, `spendings` | Confirmed, **but the path is inconsistent**: the sidebar says `/v1/user/my-history` |
| Trade fields: `id`, `trade_id`, `item_id` (the Steam asset id), `name`, `market_name`, `price` / `give_amount` (1000 = $1), `float`, `status` 0–6, `action` buy / sell, `date`, `created`, `is_released`, `release_date`; also `transactions[]` | Confirmed |
| `GET /v1/history`: your own recent purchases, 50 per page | Confirmed |
| Price history | **None documented** |
| Rate limits | **None documented** (the app already uses its own labelled limit, 1 request / 10 s) |

## Steam

Sources: <https://partner.steamgames.com/doc/webapi/IEconMarketService>, <https://partner.steamgames.com/doc/webapi/IEconService>.

| Fact | Status |
|---|---|
| An official Market price API | **None**: IEconMarketService lists only publisher methods |
| `steamcommunity.com/market/pricehistory` (daily series, needs sign-in) and `/market/priceoverview` | **Undocumented**: used carefully, manifest `documented: false` with this reason (step 3) |
| `GET https://api.steampowered.com/IEconService/GetTradeHistory/v1/`, the user's own Web API key; params `max_trades`, `start_after_time`, `start_after_tradeid`, `navigating_back`, `get_descriptions`, `language`, `include_failed`, `include_total` | Confirmed |
| GetTradeHistory's return fields | **Not listed** on that page: the parser will be built from a fixture and flagged `documented: false` |

## Step 6 / 7 decisions (2026-10-02)

Built from the confirmed rows above; no endpoint was called from this PC (fakes and fixtures with fake values).

| Point | Decision |
|---|---|
| Waxpeer my-history path | `POST /v1/my-history`: the path stated on the endpoint's own page. The sidebar's `/v1/user/my-history` is recorded as `path_note` in the manifest. |
| Skinport `credit` = a sale | **Inference**, kept: each such row is flagged `venue_inferred` until dismissed. |
| Skinport transactions rate limit | Not shown: our own 1 page a minute (`own_limit`, `documented: false`), under Skinport's documented 8 / 5 min. |
| DMarket closed offers / targets reply wrapper and `Price` units | Fields confirmed, wrapper and units **not shown**: the parser takes the first list (`Trades`, `objects` or `items`) and reads `Price` / `Fee` as dollars, `{Amount, Currency}` or a number. |
| Waxpeer fee | `price - give_amount` (both in thousandths of a dollar): **inference**, flagged. |
| Steam GetTradeHistory reply | Parser from a fixture: `response.trades[] {tradeid, time_init, status, assets_given / assets_received [{assetid, new_assetid}]}`; `documented: false` on the capability. |
| Matching | By Steam asset id only. A marketplace purchase carries the seller-side asset id; the copy you hold gets a new one when delivered, so without Steam's trade history (optional key) a purchase is listed and flagged rather than guessed by name. |

## Paid price-history services (not used)

| Service | Fact | Status |
|---|---|---|
| Pricempire | Docs pages answer 403. Official GitHub <https://github.com/pricempire/pricempire> shows `getPricesHistory` under `/v4/paid`, Enterprise plan only, at most 180 days | Confirmed on its official GitHub |
| SteamApis | <https://docs.steamapis.com/market-data/rest/price-history>: `GET /v2/price-history` (`marketplace`, `game`, `name`, `days` default 15, `dataPoints` default 100), header `X-API-Key`, paid | Confirmed |
| SteamApis pricing | <https://steamapis.com/pricing>: Steam history free = latest only; €4.99 / month 30 days; €19.99 180 days; €29.99 full; third-party market data €49.99–79.99 / month | Confirmed |

owner chose not to pay for either. v1.2 step 5b (owner, 2026-10-02) adds SteamApis as an **optional** key for
anyone who pays: nothing is sent without one.

## Step 5 / 5b re-reads (2026-10-02)

Read as a reader with WebFetch: no key, no sign-in, no endpoint called.

| Fact | Page | Status |
|---|---|---|
| DMarket `GET /trade-aggregator/v1/last-sales`: `gameId`, `title`, `filters`, `txOperationType` (`Offer` / `Target`), `limit` 1–20, `offset`; reply `{sales: [{price (dollars as a string, e.g. "15.99"), date (unix seconds), txOperationType, offerAttributes, orderAttributes}]}`; signed | <https://docs.dmarket.com/v1/swagger.html> | Confirmed |
| CSFloat `GET /api/v1/listings`: `cursor`, `limit` (default 50, max 50), `sort_by` (`lowest_price`, `highest_price`, `most_recent`, `expires_soon`, `lowest_float`, `highest_float`, `best_deal`, `highest_discount`, `float_rank`, `num_bids`), `market_hash_name`, `type`, `min_price` / `max_price` and others; reply a top-level array of listings; `price` in cents (example 260000 = $2,600); `item.market_hash_name`; header `Authorization: <API-KEY>`; no rate limit stated | <https://docs.csfloat.com/> | Confirmed |
| CSFloat's sales-graph JSON (what csfloat.com's item pages load) | csfloat.com public pages | **Not confirmed**: the reader returns the page text without its script bundles, so neither the path nor the reply shape could be read. Not built (listed under "not possible yet"). The endpoint itself was never called. |
| SteamApis REST v2 base `https://marketplaceapi.steamapis.com/v2/`; header `X-API-Key` (or `apiKey` query); flat JSON; errors `{error, code}` with non-2xx; "no client-side rate limits", cached 10 s | <https://docs.steamapis.com/market-data/rest> | Confirmed |
| SteamApis `GET /v2/price-history`: `marketplace`, `game`, `name` required, `days` (15), `dataPoints` (100); reply `{name, marketplace, game, history: [{timestamp (unix), priceUSD, priceEUR, priceCNY, priceRUB}]}`, prices may be null | <https://docs.steamapis.com/market-data/rest/price-history> | Confirmed |
| SteamApis marketplace values (`Buff163`, `CSFloat`) and game `CS2` | <https://docs.steamapis.com/market-data/rest/marketplaces> | Confirmed |

