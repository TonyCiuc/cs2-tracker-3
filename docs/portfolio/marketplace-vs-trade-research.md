# Marketplace delivery vs. ordinary trade: what the official docs say

Read on 2026-10-02, on each service's own documentation pages only (read as a
reader: no sign-in, no key, no API endpoint called). Same rules as
[marketplace-history-research.md](marketplace-history-research.md): search
snippets and third-party pages are **not** confirmation.

Legend: **Confirmed** = stated on the official page cited. **Unconfirmed** =
not found on an official page (reason given). **Inference** = our reading.

Question: Steam's inventory history says "traded" for both a marketplace
delivery and a person-to-person trade. Today (`portfolio/venues.py`,
`WINDOW_DAYS = 8`) a same-name purchase from the purchase day up to 8 days
before the arrival is *suggested* for a tap. Can we do better, with proof?

## 1. Steam IEconService (trade history / offers)

Source: <https://partner.steamgames.com/doc/webapi/IEconService>.
The Valve developer wiki (<https://developer.valvesoftware.com/wiki/Steam_Web_API/IEconService>) answered 403: not read.

| Fact | Status |
|---|---|
| `GetTradeHistory`: `key`, `max_trades`, `start_after_time`, `start_after_tradeid`, `navigating_back`, `get_descriptions`, `language`, `include_failed`, `include_total` | Confirmed |
| `GetTradeOffers` (`get_sent_offers`, `get_received_offers`, `active_only`, `historical_only`, `time_historical_cutoff`, ...), `GetTradeOffer` (`tradeofferid`), `GetTradeOffersSummary` | Confirmed |
| `GetTradeStatus` | **Not listed** on the page read |
| Return fields of all of these (`tradeid`, `steamid_other`, `time_init`, `assets_received[].assetid / new_assetid`, offer `message`) | **Not documented** on the page. The app's parser (`steam/trade_history.py`) already reads `tradeid`, `time_init`, `status`, `assets_given/received [{assetid, new_assetid}]` from a fixture, flagged `documented: false` |
| Partner steamid (`steamid_other`) usable to spot a marketplace bot | **Unconfirmed** field; and see 2: no marketplace documents its bot list |

## 2. Marketplace APIs: trade id, offer id, bot, asset id

| Service | Fact | Page | Status |
|---|---|---|---|
| Waxpeer | `my-history` trade: `trade_id` "Steam trade id (if trade was created)", `item_id` "Steam item id before trade", `created`, `date`, `status` 0-6, `action`, `is_released`, `release_date` | <https://docs.waxpeer.com/api/user/my-history> | Confirmed |
| Waxpeer | Bot / partner steamid, trade offer id, new asset id | same | **None documented** |
| Skinport | `transactions` `items[]`: `sale_id`, `asset_id`, `market_hash_name`, ... ; no trade offer id, bot steamid, new asset id, or trade-lock field | <https://docs.skinport.com/account/transactions> | Confirmed (absence) |
| DMarket | `user-targets/closed` / `user-offers/closed`: `AssetID`, `Status` (`successful` / `reverted` / `trade_protected`), no trade offer id, no bot id | <https://docs.dmarket.com/v1/swagger.html> | Confirmed |
| DMarket | `/exchange/v1/withdraw-assets` returns only `transferId` | same | Confirmed |
| DMarket | `deposit-status/{DepositID}` returns `SteamDepositInfo.TradeOfferID` but for **deposits into** DMarket, not deliveries to you | same | Confirmed |
| DMarket | `v2/offers` listing attribute `botId` (example `76561199000000001`), plus `tradeLockDays`, `unlockDate` | same | Confirmed (listings, not your purchases) |
| CSFloat | Only listings endpoints; no trades, offers, bot or seller steamid | <https://docs.csfloat.com/> | Confirmed (absence) |
| Any marketplace publishing its bot steamids | Not found on any page read | — | **Unconfirmed** |

## 3. Asset-id lineage (strongest proof)

| Fact | Status |
|---|---|
| Waxpeer `item_id` = pre-trade Steam asset id, `trade_id` = Steam trade id | Confirmed (Waxpeer page above) |
| Skinport `asset_id`, DMarket `AssetID`: which side's id (seller's pre-trade id vs. a DMarket-internal id) | **Not stated** |
| Steam `GetTradeHistory` `assets_received[].assetid -> new_assetid` | **Not documented** by Valve (fixture-based in the app) |

**Inference:** Waxpeer `trade_id` = Steam `tradeid`, and Waxpeer `item_id` =
`assets_received[].assetid` whose `new_assetid` is the copy you hold. That is
a certain link (two independent ids agree). For Skinport/DMarket, matching the
`asset_id` against `assets_received[].assetid` is a strong link *if* it holds;
it must be checked against one real trade before it is trusted.

## 4. Timing

| Fact | Status |
|---|---|
| CS2 Trade Protection: items received in a trade are protected 7 days, the trade can be reversed in that window | **Unconfirmed on a Valve page** (only third-party: <https://www.pcworld.com/article/2851576/steam-thwarts-counter-strike-scammers-with-new-trade-reversal-system.html>, <https://csdb.gg/cs2-trade-protection-update/>) |
| DMarket purchase `Status` can be `trade_protected` / `reverted` | Confirmed (swagger) |
| Waxpeer `release_date` = when the seller's funds are released | Confirmed; not a delivery time |
| Per-marketplace delivery delay (seller send window) | **None documented** on any page read |

**Inference:** trade protection delays the *seller's payout*, not the buyer's
receipt: Steam delivers at once (third-party sources). So the arrival should be
within hours of the purchase; 8 days mainly covers slow sellers (P2P sites like
CSFloat/Waxpeer) and the app's own polling gaps. Not tight-able on official
evidence; keep 8 days but rank by closeness (already done).

## 5. Other signals

| Signal | Status |
|---|---|
| Trade offer `message` text (bots often write the site name) | Field **not documented**; content not documented by any marketplace |
| Steam inventory "trade protected" flag | **Not documented** in IEconService |
| Inventory history descriptions | No official API (already known) |

## What the 8-day suggestion can get wrong

| Case | Today | Fixed by lineage (3) |
|---|---|---|
| Same item bought twice in 8 days / bought + traded-in copy | ambiguous, listed | Yes, every time a key + trade row exists |
| Item gifted / P2P-traded the same week as an unrelated purchase | wrong suggestion possible | Yes (no matching trade id / asset id) |
| Purchase delivered after 8 days | missed | Yes |
| Purchase reverted / cancelled but item arrived from a friend | wrong suggestion | DMarket `Status=reverted` and lineage both catch it |
| Storage-unit / craft moves (not trades) | rarely suggested (new asset id) | Yes |

## What was built (v1.3.1, owner approved 2026-10-02)

Options 1-3 below plus DMarket `reverted`, from stored rows only (no new request, no job):

| Option | Built as | Where |
|---|---|---|
| 1 Waxpeer trade id + item id | **linked by trade ID**, certain, in Confirm all | `portfolio/origins.py` `links()` |
| 2 Skinport / DMarket asset id | **linked by item ID**, strong, one tap each, not in Confirm all | same |
| 3 Steam trade time | ranks a copy received 1 h before to 24 h after the purchase first (8-day window kept) | `portfolio/venues.py` `_trade_hints()` |
| DMarket `reverted` | never suggested; listed in Where from? and flagged | `portfolio/origins.py` `reverted()` |
| 4 8-day suggestion | unchanged fallback without a Steam key | `portfolio/venues.py` |

v1.3.2 (owner): option 2 is now verified per marketplace from the data itself (`portfolio/link_trust.py`): one
purchase whose asset id Steam's lineage shows arriving as its matched copy (-1 h .. +8 days) verifies it, recorded,
and its item-ID links join Confirm all; a contradicting row un-verifies it and is flagged; "Don't trust item ID"
overrides. Option 3's window is learned per marketplace from confirmed links (>= 3 samples, 10th-90th percentile,
widened, clamped -1 h .. +8 days), with override / Reset. Tests: `tests/test_link_trust.py`.

Still unconfirmed: the Steam reply fields (`documented: false`) and which id Skinport / DMarket give; one
real row should be checked before item-ID links are trusted like trade-ID ones. Tests: `tests/test_trade_links.py`.

## Ranked recommendation

1. **Waxpeer `trade_id` = Steam `tradeid`, `item_id` -> `new_assetid`** — certain link. Needs the optional Steam Web API key (already supported) + Waxpeer key (already used). No new requests: both syncs exist; only a join in `portfolio/venues.py` matching. Risk: Steam reply fields undocumented (already flagged).
2. **Skinport / DMarket `asset_id` vs. `assets_received[].assetid`** — certain *if* the id is the pre-trade Steam id (unconfirmed). Same keys, no new requests; verify on one real row before trusting; until then show as "strong hint".
3. **Trade time window from `GetTradeHistory`** (trade `time_init` within minutes/hours of purchase, same item name, one item received) — strong hint; no extra request.
4. **Current 8-day same-name suggestion** — weak hint; keep as the no-key fallback.
5. Bot steamid lists, offer message text, trade-protected flag — **not usable**: undocumented.

Load: zero new endpoints; Steam `GetTradeHistory` is already one paged call per sync with the user's key. Code areas: `steam/trade_history.py` (keep `tradeid`), `portfolio/venues.py` (join before the suggestion step), tests in `tests/test_same_day_match.py`.
