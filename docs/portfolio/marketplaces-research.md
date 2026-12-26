# Marketplaces for slice 11: what their own docs confirm

Read on 2026-10-01, on each marketplace's own documentation site (WebFetch and
a browser used as a reader only: no sign-in, no "Try it" buttons, no API
endpoint called). An official GitHub organisation of the marketplace is used
only to supplement its docs. Third-party pages and search snippets are not
counted as confirmation.

**v1.2:** your own trades, sales and long price history (Skinport transactions,
DMarket closed offers and last-sales, Waxpeer my-history, CSFloat, Steam,
paid services) are in [marketplace-history-research.md](marketplace-history-research.md).

**The bar for a manifest.** A marketplace gets a manifest only when its own
site confirms all of: the base URL, the auth scheme, an account endpoint to
check a key (whoami), a price endpoint that can value CS2 holdings **with its
price units and currency stated**, and a documented rate limit. Fees are
recorded when documented. Anything less is listed in Settings as "not
supported yet: docs not confirmed" (`marketplaces/waiting.json`) and gets no
endpoints.

| Marketplace | Result | Key reason |
|---|---|---|
| DMarket | **Confirmed** (manifest added) | every fact on docs.dmarket.com and support.dmarket.com |
| CSFloat | Not confirmed | no account endpoint, no rate limits in its docs |
| SteamApis | Not confirmed | price currency not stated; only monthly quotas, no request window |
| Waxpeer | **Manifest added (2026-10-01, owner)** with our own limit marked `documented: false` | everything but a rate limit on docs.waxpeer.com |
| ShadowPay | Not confirmed | no rate limits; price currency not stated |
| SkinBaron | Not confirmed | no rate limits or currency; API needs SkinBaron's approval |
| Pricempire | Not confirmed | no key-check endpoint, no rate limits, price units not stated |
| CSGOSkins.gg | Not confirmed | no key-check endpoint; price currency/units not stated |

Unchanged from the research note: Buff163 (no public technical spec), CS.Money
(no official API) and BitSkins (closed June 2026) stay excluded.

---

## DMarket: Confirmed

Sources:
- API reference: <https://docs.dmarket.com/v1/swagger.html> (Redoc, "DMarket trading API (v2.0.0)")
- Rate limits: <https://support.dmarket.com/hc/en-us/articles/25269064897297-What-are-the-rate-limits-for-requests> (DMarket Help Center)
- Official signing clients: <https://github.com/dmarket/dm-trading-tools> (`signature-builder/python/dmarket_client.py`, `ci/verify_signing.py`)

| Fact | What the docs say | Source |
|---|---|---|
| Base URL | `https://api.dmarket.com` (every request sample) | swagger |
| Auth | Three headers. `X-Api-Key`: the public key, "a hex string in lowercase". `X-Sign-Date`: unix timestamp, "must not be older than 2 minutes". `X-Request-Sign`: `dmar ed25519 <signature>`. The signed string is `(HTTP Method) + (Route path + HTTP query params) + (body string) + (timestamp)`; path parameters decoded, query as transmitted; Ed25519 (NaCl `sign`) with the secret key; the 64-byte signature hex-encoded | swagger |
| Key format | Public key = 32 bytes hex (64 chars); secret key = seed + public key, 64 bytes hex (128 chars), as `crypto_sign` takes it | dm-trading-tools `ci/verify_signing.py` (`SECRET_KEY = (KEY.encode() + KEY.verify_key.encode()).hex()`), `dmarket_client.py` |
| Whoami | `GET /account/v1/user` "Getting general user profile information" (also `GET /account/v1/balance`) | swagger |
| Prices | `POST /marketplace-api/v1/aggregated-prices`, body `{"filter": {"game": "a8db", "titles": [...]}, "limit": "100"}`; per title `offerBestPrice` / `orderBestPrice` as `{Currency: "3 letter currency code, USD", Amount: "integer value in coins (cents for USD)"}`, `offerCount`, `orderCount`; `includeP2p` defaults to true. CS2 game id `a8db` | swagger |
| Sales history | `GET /trade-aggregator/v1/last-sales?gameId&title&limit (1-20)`, price "Sale price per item in USD, as a decimal string with 2 decimal places"; one request per item, not used yet | swagger |
| Rate limits (signed in, account-based) | Sign-in 20 RPM; Fee 110 RPS; **Last sales 6 RPS**; Market items 10 RPS; Other methods (cumulative) 20 RPS. Anonymous (IP-based): Sign-in 20 RPM, Fee 2 RPS, Market items 2 RPS, other 6 RPS. Each reply carries `X-RateLimit-Limit-Second`, `X-RateLimit-Remaining-Second`, `RateLimit-Remaining`, `RateLimit-Limit`, `RateLimit-Reset` | help-centre article |
| Retry-After | not documented | — |
| Fees | `GET /exchange/v1/customized-fees` (signed): "Get the list of items with lower fees. The new list of items every day." Query `gameId` (required), `offerType` (dmarket / p2p, default dmarket), `limit` (default 10, no maximum stated), `offset`. Reply `defaultFee {fraction (string), minAmount}` and `reducedFees [{title, fraction, minPrice, maxPrice, expiresAt}]`; the units of minPrice / maxPrice / minAmount are not stated. No other fee endpoint; dmarket.com/faq gives no percentage (re-read 2026-10-01; support.dmarket.com search answered 403). Slice 12: the default fee is used for every item; a held item's reduced fee is flagged, not applied | swagger, dmarket.com/faq |

Decisions in the manifest (`marketplaces/manifests/dmarket.json`):
- The app's window is the tightest documented one, 6 requests per second.
- Prices are the best offer (`offerBestPrice.Amount`, cents → units), USD only.
  100 titles per request: the limit in DMarket's own request sample (no
  maximum is documented; an open question).
- No published signature vector exists (the official CI generates throwaway
  keys per run), so `marketplaces/ed25519.py` is tested with RFC 8032 §7.1
  TEST 1-3 (<https://www.rfc-editor.org/rfc/rfc8032.txt>) and the DMarket
  signing with a pinned self-consistent vector (RFC TEST 1 key, DMarket's
  documented example timestamp 1605619994).
- Logo: the coloured letter badge (no logo downloaded; its licence is not stated).

## CSFloat: Not confirmed

Source: <https://docs.csfloat.com/> (one page: Introduction, Authentication, Listings, Errors).
- Base URL `https://csfloat.com/api/v1`; auth header `Authorization: <API-KEY>`.
- Price: `GET /listings` with `market_hash_name`, `sort_by=lowest_price`, `limit` (max 50); `price` in cents (currency not stated, the filters say "in cents").
- **Whoami: none documented.** **Rate limits: none** (only the template "429 Too Many Requests").
- Fees are on <https://csfloat.com/faq> (already in `marketplaces/fees.py`), not in the API docs.

## SteamApis: Not confirmed

Sources: <https://docs.steamapis.com/getting-started/quick-start>, <https://docs.steamapis.com/account>,
<https://docs.steamapis.com/items/app-list>, <https://docs.steamapis.com/items/prices>, <https://docs.steamapis.com/market-data/rest>.
- Base URL `https://api.steamapis.com/v2/...` (sample); `x-api-key` header (or `?key=`).
- Whoami: `GET /v2/account` (balance, subscriptions, usage).
- Prices: `GET /v2/steam/items/{appid}/list` (302 to a pre-generated CDN file with 7d/30d/... medians) — **the currency of these prices is not stated**.
- Limits: plan quotas per month (Free, €4.99 ... ) and a 429 code, **no request window**. The separate third-party market-data host (`marketplaceapi.steamapis.com/v2/`, €49.99/month) says "There are no client-side rate limits".
- Note: the market-data "Reference" docs page loads a live coverage table from SteamApis' API by itself; it was not revisited.

## Waxpeer: manifest with our own limit (owner, 2026-10-01)

Sources (re-read 2026-10-01): <https://docs.waxpeer.com/authentication>, <https://docs.waxpeer.com/api/buy-items/prices>,
<https://docs.waxpeer.com/api/user/user>, <https://docs.waxpeer.com/llms.txt>.
- Base URL `https://api.waxpeer.com`; auth: "Pass your key as the query parameter api. This is not a Bearer token."
  No key length or format is given (so Detect only knows "one part").
- Prices: `GET /v1/prices` (no key; `game` csgo / tf2 / rust / dota2, optional `min_price`, `max_price`, `search`,
  `minified`, `single`, `highest_offer`, `include_hold`); `items[]` with `name`, `count`, `min`, `steam_price`, ...;
  "1000 = $1.00 USD".
- Whoami: `GET /v1/user?api=...` (`wallet`, `sell_fees` e.g. 0.95 = 95% payout, ...); 403 `{"success": false, "msg": "Missing API"}`.
- **Rate limits: none** on any docs page or `llms.txt`. owner approved a manifest with a self-imposed limit:
  **1 request per 10 s**, `documented: false` with its reason, shown in Settings as "not documented: our own
  cautious limit". Prices are bulk (one request for every item) and reused for 5 minutes (also ours).
- Fees: per account (`sell_fees`), no published figure: not modelled.

## Frankfurter (exchange rates)

Sources (2026-10-01): <https://frankfurter.dev/> and <https://api.frankfurter.dev/v2/openapi.json> (API 2.1.1), read as docs.
- `GET https://api.frankfurter.dev/v2/rates?base=..&quotes=..&expand=providers`: a list of `{date, base, quote, rate}`;
  with expand=providers each row has `providers: [{key, date, rate, excluded?}]`; ECB's own data at `/v2/providers/ecb/rates`.
- No key. "Requests are rate-limited to prevent abuse, but there are no monthly or daily caps" (no figure).
- Errors: JSON `{"status": 422, "message": "invalid currency: ABC"}` (400 / 404 / 422 listed).
- The app: one request a base per 6 h, its own hourly budget of 12, ECB's rate where ECB publishes the pair (Track2's rule).

## ShadowPay: Not confirmed

Sources: <https://doc.shadowpay.com/docs/shadowpay/z27wkb4ayjbwx-v2>, <https://doc.shadowpay.com/docs/shadowpay/6d63adddb51eb-get-item-prices>,
<https://doc.shadowpay.com/docs/shadowpay/o7u9n4g00b1ts-get-balance>, <https://doc.shadowpay.com/docs/shadowpay/exzwva1ffol3c-response-codes>.
- Base URL `https://api.shadowpay.com/api/v2/`; `Authorization: Bearer <token>`.
- Prices: `GET /user/items/prices?project=csgo` (`steam_market_hash_name`, `price` float, `volume`) — **currency not stated**.
- Whoami-like: `GET /user/balance`.
- **Rate limits: none** documented (the response-codes page lists none).

## SkinBaron: Not confirmed

Sources: <https://skinbaron.de/misc/apidoc/> (Swagger, `apiDoc.yaml`), <https://skinbaron.de/en/sbapi>.
- Base URL `api.skinbaron.de`; every call is a POST with `{"apikey": ...}` in the JSON body plus `x-requested-with: XMLHttpRequest`.
- Prices: `POST /GetPriceList` (`lowestPrice`) — **currency not stated**. Whoami-like: `POST /GetBalance`.
- **Rate limits: none.** "You need our approval to use the API."

## Pricempire: Not confirmed

Source: <https://pricempire.com/docs> (read in a browser; a plain fetch gets 403).
- Base `https://api.pricempire.com`; `Authorization: Bearer` or `?api_key=`; paid plans.
- Prices: `GET /v4/paid/items/prices?app_id=730&sources=...&currency=...` (prices per provider; **units not stated**, the samples look like cents).
- **No key-check endpoint. No rate limits** on the docs page. A price source, not a marketplace.

## CSGOSkins.gg: Not confirmed

Source: <https://csgoskins.gg/docs/>.
- Base `https://csgoskins.gg`; `Authorization: Bearer {KEY}`; a paid subscription.
- Prices: `GET /api/v1/prices` (Pro/Business), "10 req/min rate limit"; `X-RateLimit-*` headers.
- **No key-check endpoint**; **price currency/units not stated**. Its terms forbid showing individual markets' prices in public applications.

---

# 1 Nov 2026: more marketplaces (owner: "add them, every single market place available")

Read on 2026-11-01 on each marketplace's own documentation (WebFetch, curl of a
docs page, or headless Chromium in a clean profile as a reader only: no sign-in,
no "Try it", no private endpoint). Each documented public price file was then
fetched ONCE from the Pi, as the app will fetch it, to confirm its shape (the
docs show the request but not always the reply). Copies of those three lists
were kept outside the repo; tools/test_more_markets.py maps them when
MORE_MARKETS_SAMPLES points at them.

The bar is the one above, with two decisions for this round:
- a missing rate limit gets our own cautious one (`documented: false`, 1 per 10 s,
  the Waxpeer precedent of 2026-10-01);
- a missing currency is taken only with its reason (`currency_documented: false`,
  `why_currency`) AND checked on every read against the other marketplaces'
  latest asks for the same items (`units_check`, pricing.units_problem: median
  ratio within 0.5-2.0 over up to 600 items); outside it, or with too few items
  in common, nothing is stored and the Fetch status panel says why. Every new
  manifest has units_check on; one whose docs state the currency is held back
  only by a clear mismatch.
- `history: "tracked"`: a history only for held and watched items; every other
  item keeps its latest price in price_latest (id 0, no price_points row).
  Waxpeer's whole-market history adds ~330,000 rows a day (portfolio.db copy,
  1 Nov); five more like it would have added millions.

| Marketplace | Result | Key facts and sources |
|---|---|---|
| Market.CSGO | **Added**, no key | <https://market.csgo.com/en/api>: "Price list (best offers) ... https://market.csgo.com/api/v2/prices/USD.json"; "If you send more than 5 requests per second to our server, your key will be deleted." Reply (fetched once): `{success, time, currency: "USD", items: [{market_hash_name, volume: "371", price: "26.704"}]}`, 26,923 items. Fee: not on its own pages (review sites: 5%). |
| White.market | **Added**, no key, our own limit | <https://api.white.market/docs_partner/5-skins-buy/prices.html>: `https://export.white.market/v1/prices/730.json`, "price - price value in USD", market_product_count; "The key of a record is the pair (market_hash_name, paint_index)" (Doppler phases: the cheapest row is taken, counts added). No rate limit given. 20,548 items in 21,064 rows. Fee: not on its own pages (review sites: 5%). |
| LIS-SKINS | **Added**, no key, currency checked | <https://lis-skins.stoplight.io/docs/lis-skins/l6th4ko9av64c-json-price-lists>: short list `https://lis-skins.com/market_export_json/csgo.json` ("price, quantity, and unlock price"); <https://lis-skins.stoplight.io/docs/lis-skins/jv12mbf8b11v7-rate-limiting>: "200 requests/per minute", retry-after. Currency not stated: 0.98 times White.market's dollar prices over 12,443 items. `unlocked_price` (tradable now) is the Asking price. 27,642 items. |
| CS.DEALS | **Added**, free key | <https://cs.deals/docs> (Quickstart, raw markdown): base `https://api.cs.deals`, `Authorization: Bearer csd_...`, "Every price, balance and amount in this API is an integer in cents. 4250 means $42.50"; `GET /public/v1/prices/all` "Every item price in one cached response", limit 30 a minute; `lowest_listing_price` (null when none listed), `stock`; key check `GET /public/v1/user` (60 a minute). Key: Settings, API on cs.deals, with a linked Discord or Telegram. Fee: not in its API docs (review sites: 2%). |
| ShadowPay | **Added**, key, our own limit, currency checked | Docs as on 2 Oct (above); unchanged: no rate limit, no currency. Rows per phase: the cheapest is taken. Key check `GET /api/v2/user/balance`. |
| CS.MONEY | **Can't be added** | No public API (its site and terms pages refuse a reader; nothing on its own pages or in search). Only paid price services carry its prices. |
| SkinSwap | **Can't be added** | No public API; skinswap.com/api 403s, its help centre documents none; its terms render only in a browser. Only paid price services carry its prices. |
| Skinbid, HaloSkins, Avan.market, Tradeit.gg, GamerPay, YouPin898 | Can't be added | No public API found on their own sites (searched 1 Nov). |
| BitSkins | Can't be added | Closed: stopped trading 30 June 2026. |
| SkinBaron, Pricempire, CSGOSkins.gg | Still waiting | As on 2 Oct. |

**Price services that carry CS.MONEY and SkinSwap (a paid choice for owner, not built):**
Skinstrack names both among 34 marketplaces, from $24.99 a month
(skinstrack.com/api-pricing, per search); its docs page is behind a Cloudflare block that
refused the reader, its GitHub README gives `x-api-key`, `GET /v2/paid/items?providers=...&currency=...`,
but no key-check endpoint and no rate limit for paid keys, so it doesn't meet the bar yet.
CSPriceAPI covers 13 marketplaces (not CS.MONEY or SkinSwap), $50 a month, 10 requests a second.
