# Progress

Build plan: Track2 `.scratch/research/standalone-portfolio-app.md` §8.

## Done

- [x] **1. Skeleton:** `app.py` (stdlib server, port 5070, `/health` and `/api/health`), page shell
  with Portfolio / Tokens / Settings, `core/db.py` (WAL, numbered migrations, `schema_version`),
  `start.bat` / `start.sh`, `.gitignore` for data and secrets, the no-network conftest.

- [x] **2. Core seams:** `core/http.py` (one fetch seam, injectable transport: backoff, then budget,
  then send, then log, then react), `core/backoff.py` and `core/request_log.py` generalised per source,
  `core/budget.py` (80% / 30 / 150), `core/redact.py`, `core/clock.py`, `/api/fetch/status`.
- [x] **3. Steam QR sign-in, several accounts:** vendored `steam/auth.py` and `secure_file.py`;
  `core/secrets.py` (owner-only folder, refuses sign-in when not private); `steam/sessions.py`;
  `steam/accounts.py` (add, list, switch, remove, re-add; expiry from the token's `exp`, warn at
  14 and 3 days); routes `/api/steam/qr/*`, `/api/accounts*`; Settings card and QR modal;
  `steam/fake.py` + fixtures (`TRACK2P_FAKE_STEAM=1` runs the whole flow offline).
- [x] **4. Inventory to draft holdings:** vendored `steam/inventory.py` parsers; `holdings` and
  `holding_assets` (migration 4); one draft holding per account and name, every copy linked by asset
  id; only complete reads mark copies gone; routes `/api/inventory/sync`, `/api/holdings`; the
  Portfolio list with an account filter, PC and phone layouts.
- [x] **5. Fetch mode, Fetch status panel, troubleshooting map:** `core/fetch_mode.py` (Normal / Conserve /
  Steam-off, automatic from stored waits and the budget, with a Settings override; Steam-off holds every Steam
  request in the seam); `core/ratelimit.py` (a marketplace's documented window, persisted); `core/troubleshoot.py`
  (pure classifier + plain-English fixes); `core/eta.py`; `core/fetch_status.py` (per source: requests, 429s,
  waiting until and why, budget left, ETA, latency, last error with its fix; `fetch_errors`, migration 5);
  routes `/api/fetch/status`, `/api/fetch/mode`, `/api/fetch/budget`; the top-bar chip and the Settings card.
- [x] **6. Manifest registry, Skinport valuation, `price_points`:** `marketplaces/manifests/skinport.json`
  (facts read today from docs.skinport.com: `/v1/items` and `/v1/sales/history` keyless, 8 requests per 5 min,
  cached 5 min, Brotli mandatory; Basic auth; `/v1/account/transactions` as the key check), its bundled logo
  and `manifest.schema.json` (checked by a small stdlib validator plus rules: undocumented = no endpoints, fixed
  transforms, every fee/limit/endpoint has a source URL); `marketplaces/client.py` (one manifest-driven client
  through the fetch seam; nothing is sent when the transport can't read Brotli; 406 = "install brotli");
  `marketplaces/keys.py` (pick from the list, paste; keys in `secrets/marketplace_keys.json`, metadata only in
  the DB; Detect is shape-only and sends nothing; a check probes one confirmed marketplace once);
  `portfolio/pricing.py` (Skinport refresh into `price_points` for held items, migration 6; ladder 7/30/90-day
  sale median, then lowest ask); `marketplaces/fake.py` (offline Skinport, also behind `TRACK2P_FAKE_STEAM=1`);
  Settings "Marketplaces" card; Portfolio value column and "Update prices".
- [x] **7. Steam Market purchases and sales, paced backfill, proposed corrections, progress card:**
  `steam/authfetch.py` (signed-in pages through the fetch seam; a bounce to Steam's sign-in is
  `session_expired` and marks the cookie refused); vendored `steam/market_account.py` parsers and the daily
  read (8 pages, stops at a known page); `steam/market_backfill.py` adapted from Track2 R33 (same walk, ledger,
  overlap, verification, completeness and spare-budget allowance; **starts by itself after sign-in**, with a
  Settings switch; Stop holds it; held in Conserve and Steam-off; at most 10 pages an hour);
  `portfolio/corrections.py` (all-or-nothing proposals keyed on `holding_id`, apply / dismiss / undo, apply
  all; non-GBP purchases wait for FX); `portfolio/progress.py` (the card and its ETA, also the Fetch status
  ETA); `core/scheduler.py` + `steam/jobs.py` (renewal every 30 min via the restored `renew_due()`, the daily
  read, the backfill tick); migration 7; `steam/fake_history.py` (offline demo: 600 events, the oldest buy the
  demo AK-47s and AWP). Portfolio progress card with "Costs from your Steam purchases"; Settings
  "Steam Market history" card.
- [x] **8. Tokens area:** vendored `steam/tokens.py` (Track2 `steam_tokens.py` parsers verbatim: the store
  purchase history and the GCPD Credits Audit, refunds, 100 tokens = £0.75); reads through `steam/authfetch.py` as
  `(steam, tokens)` (Steam-off, waits, budget, request log apply); `token_purchases`, `token_redemptions`,
  `token_meta` (migration 8); `steam/jobs.py` reads each signed-in account once a day (a held read is retried at
  the next look) and proposes token costs; `portfolio/tokens.py` (summary, per-tournament comparison by name only,
  redeemed items with exact cost and "still here" by asset id, all-or-nothing token proposals through
  `portfolio/corrections.py`); routes `/api/tokens`, `/api/tokens/sync`; the Tokens page (summary, "Costs from
  tokens" apply / dismiss, by tournament, redeemed items grouped and sortable, fully refunded ones shown as
  "refunded", each account's read state); the Portfolio progress card points to token proposals; offline fixtures
  for the fake account.
- [x] **9. Inventory history and grouped confirmations:** `portfolio/history.py` (after an account's first complete
  read, each later read records copies that GONE (complete reads only) or ARRIVED, per account, by asset id, in
  `inventory_changes`, migration 9; a pure classifier: gone = Sold (a Market sale of that name since the last
  sighting, Steam's payout), Traded / Trade-up / Storage (Steam's inventory history, by name and time), else
  Unexplained; arrived = Steam purchase / tokens / No cost; never seen = a Market purchase no read has seen and not
  sold since, defaulting to Storage); vendored `steam/inv_history.py` (Track2 `steam/history.py` parsers, read through
  `steam/authfetch.py` as `(steam, invhistory)` only after a read that changed something); `portfolio/confirmations.py`
  (refresh, groups, apply-all per group, per-item answers, undo; Storage from Steam's history is acknowledged by
  itself and the copy stays held via `holding_assets.in_storage`; a sale is never recorded without a price; "No cost
  yet" holdings: use today's price as a labelled estimate, set a price, or leave blank); routes
  `/api/confirmations*`; the **Changes** tab (badge, storage summary with Undo, groups, answered list, history);
  `POST /api/fake/advance` (fake mode only) steps the offline demo between two reads.
- [x] **10. Portfolio dashboard:** vendored `marketplaces/fees.py` (Track2 `market/fees.py`, the one fee model; no
  stored FX, so Skinport's 6% line applies in EUR only); `portfolio/pricing.value_of()` now values from ONE source;
  `portfolio/dashboard.py` + `GET /api/portfolio` (per holding: value, after the source's fees, invested, P/L after
  fees and %; the hero's totals, P/L only on holdings both priced and costed); the Portfolio page: the hero, the top
  panel "Where your money is" ported from Track2's uncommitted slice A (category strip with Share / Return %, chips
  that filter, a scrolling Best / Worst returns list; `pfPanelModel()` in `web/js/model.js` works out the categories
  AND the returns from the same rows, so both are always priced by the same marketplace), and the holdings table
  (after fees, cost with an "Estimated cost" pill, P/L after fees). Categories come from the item's Steam type.

- [x] **11. More marketplaces:** every candidate's docs read on its own site on 2026-10-01
  (`docs/marketplaces-research.md`, one section each, with sources). The bar for a manifest: base URL, auth, a
  key-check endpoint, a price endpoint with its units and currency, and a documented rate limit, all on the
  marketplace's own site. **Only DMarket met it:** `marketplaces/manifests/dmarket.json` (signed
  `GET /account/v1/user` as the key check; prices from the signed `POST /marketplace-api/v1/aggregated-prices`,
  100 titles a request, integer cents USD; 6 requests per second, the tightest limit in DMarket's help centre; no
  fee: it varies per item); `marketplaces/ed25519.py` (RFC 8032, stdlib only, tested on the RFC's vectors; DMarket
  publishes no signature vector, so a pinned self-consistent one); POST capabilities with a documented body and
  batching in the schema; Detect stays shape-first (DMarket's exact hex lengths win over Skinport's "any two
  parts"; the pair is checked locally, nothing sent) and Check sends one signed request to DMarket only;
  `pricing.refresh(source)` and `dashboard.view(source)` value from the one chosen source; a DMarket view is in
  dollars and shows no after-fees value or P/L (no fee model, no FX) with notes saying why; a fake DMarket that
  verifies signatures like the API (`TRACK2P_FAKE_STEAM=1`). The Portfolio hero has a **marketplace switch**
  (Skinport / DMarket) that drives the hero, the panel, Best returns and the table together (`pfSourceChoice`,
  remembered in the browser). Fix: the holdings table's "After fees" is now per copy, like "Value each"
  (`pfHoldingCells`).

- [x] **9b. the owner's slice 9/10 answers (2026-10-01):**
  - **Used items:** `portfolio/history.py` has a `used` class (Steam's "Unlocked a container" / "Unsealed", "Sticker
    applied / removed", "Used": the case AND its key, the sticker, the item); `portfolio/confirmations.py` a `used`
    group: Approve one or all (it leaves at its own cost), Deny one or all (asked again under "Left with no
    explanation", and a refresh never puts it back), every answer undoable (migration 10:
    `inventory_changes.user_denied`). The Changes area has tabs: **Needs you / Used items / Flags / History**
    (`changesTabs()` in model.js); the tab badge counts what waits in Needs you and Used items.
  - **Trade-up output cost:** `portfolio/tradeups.py` finds each output Steam's history names ("Crafted"), its inputs
    (the departing copies matched to that event) and their holdings' cost per copy, and proposes the sum as a
    `trade_up` correction (Apply / Dismiss / Undo; never applied by itself; the note lists the inputs and costs).
    An input with no cost, in another currency, or never seen leaving: nothing is proposed, and a flag says which
    and why (Track2 read a missing cost as £0; here it is never a silent partial sum). Shown on Changes, Needs you.
  - **Under £1:** Best returns still leaves out buys under £1; a third tab beside Best / Worst, "Under £1 (N)",
    lists exactly those with their returns (a £0 cost shows its P/L and "no %"). A 0% return over £1 is now
    listed last in Best (it used to fall between Best and Worst).
  - **Flags (the owner's data rule):** `portfolio/flags.py` + migration 11 `flags` (kind, subject, reason, detail,
    status open / dismissed / corrected / cleared, user value, previous value, timestamps). Flagged data stays in
    use; the user types a fix (a price, or a cost per copy) or dismisses; both undoable; a flag whose data is fine
    again is cleared by the next scan; a dismissed or corrected one is never re-opened by itself. Routes
    `/api/flags`, `/api/flags/{dismiss,correct,undo}`; the Changes, Flags tab with counts; the Portfolio hero links
    to it and a flagged row shows "check price" / "check cost" (or "your price" once corrected).
  - Offline demo (`POST /api/fake/advance`): also a Kilowatt Case opened with a key no read saw, the Titan sticker
    applied, an AK-47 and the AWP traded up into a StatTrak M4A1-S, and (demo Skinport only) a Kilowatt Case
    7-day median 10x its 30-day median.
  - Fix found on the way: `holdings.recount()` rewrote every holding's `updated_at` on each refresh (a flaky
    idempotence test); it now touches only rows whose quantity changed.

- [x] **12. Exchange rates, DMarket fees, Waxpeer (the owner's approvals, 2026-10-01):**
  - **FX:** `core/fx.py` vendors Track2 `market/fx.py` (Frankfurter v2, ECB's own rate else the blend, 6 h reuse,
    stale fallback) onto `core/http.py` as source `frankfurter` with its own backoff and hourly budget (12);
    rates in `fx_rates` (migration 12) with ECB's day; older than 4 days = stale (used, shown, flagged
    `fx_stale`); no rate = nothing converted. Facts re-read at frankfurter.dev and its OpenAPI (2.1.1).
    `FakeFrankfurter` in `TRACK2P_FAKE_STEAM=1`. Non-GBP Steam Market purchases are now **proposed** in GBP (the
    note: "Paid $64.00 at $1 = £0.7460 (ECB, date)"); `waiting_fx` only counts those with no rate.
  - **DMarket fees:** the manifest's new `fees` capability, `GET /exchange/v1/customized-fees` (signed; docs.dmarket.com),
    read with the prices (`pricing.fees_for`): the default fee (`defaultFee.fraction`), rounded up to the cent,
    gives "after fees" and P/L. A reduced fee DMarket lists for a held item is NOT applied (the docs don't give the
    units of `minPrice`/`maxPrice`) and is flagged (`fee`, "check fee"). DMarket and Waxpeer values are converted to
    GBP per copy (fee first, in dollars), the rate and date on the hero, each row ("$16.12" under "£12.03") and the
    footer.
  - **Skinport 6%:** `fees.skinport_high_value_over()` reads the stored rates (`fx.cross_rates()`), so the 6% line
    applies in pounds and dollars (EUR 1,000 at today's rate); tested at £874.56 / $1,172.33.
  - **Waxpeer:** `marketplaces/manifests/waxpeer.json` from docs.waxpeer.com (re-read): keyless `GET /v1/prices?game=csgo`
    (`min`, "1000 = $1.00", new `mills_to_units` transform, fixed USD), `GET /v1/user?api=` as the key check (auth
    style `query`). Its rate limit is **ours**: 1 request per 10 s, `documented: false` with a `why`; the schema and
    `registry.validate()` allow an undocumented limit only with a reason and no looser than 0.5 requests/s, so every
    other limit still needs its docs. Settings shows "1 request per 10 s (not documented: our own cautious limit)"
    and the reason. `core/redact.py` masks `api=`; a test checks the key is in no DB table and no log line. Detect:
    a one-part key is Waxpeer's (Skinport and DMarket are two parts). Prices reused 5 min (our own). `FakeWaxpeer`.
    In the marketplace switch; out of "not supported yet".

- [x] **9c. the owner's answers (2026-10-01): unboxings, thin prices, older sales, Waxpeer fees:**
  - **Unboxing cost:** `portfolio/unboxings.py`: for every "Unlocked a container" / "Unsealed" in Steam's history, each
    part (case, key) is costed only from recorded data: its holding's cost (typed or applied; an *estimate* is today's
    price and does not count), the Market purchase of that copy, or for a part no read saw (a key bought and used
    between reads) an unused Market purchase of that name before the opening (one purchase pays one part), a token
    redemption, or a cost typed for that part. The unboxed item's cost = the sum, proposed as source `unboxing`
    (Apply / Dismiss / Undo; a pending one is withdrawn when a typed part is undone). A part with no recorded cost:
    nothing proposed, flag `unboxing_part` (fix: type the part's cost, undoable). A part is a key when its name ends
    in "Key"; an opening with no key listed needs none ("Steam's history lists no key").
  - **Unboxings view** on the Portfolio page (Holdings / Unboxings switch, same marketplace switch): ribbons for spent
    on cases and keys, P/L after the marketplace's fees, and value now (`unboxRibbons()` in model.js); the proposals;
    every opening with its parts, cost (or "cost unknown", counted, never dropped), value, after fees and P/L; a
    missing part's cost typed in place. `GET /api/unboxings?source=`. Phone: one column.
  - **Price checks:** 10x as before, 3x (or a third) when a compared sale median is from only 1-2 sales
    (Skinport's `volume`); asks have no sale count, so whether they are thin can't be told and 10x stays (DMarket,
    Waxpeer).
  - **Older sales:** `portfolio/older_sales.py` + `GET /api/older_sales?offset=&limit=` (50 a page, at most 200):
    Market sales before an account's first inventory read that no copy matched, in one collapsed list under
    Changes, History ("Older sales (N) · £x paid out", Show more). Local data only; a test checks no request is
    sent. An account with no inventory read yet lists none.
  - **Waxpeer fees:** the manifest's `whoami.account_fee` (`user.sell_fees`, the fraction paid out); a successful
    key check keeps it (0 < x <= 1, else removed) and Waxpeer's after fees and P/L use it, the basis saying "your
    Waxpeer account's fee ... (sell_fees 0.95 from Waxpeer's account check, date)". Without it: value only. The
    Best returns footnote says "after X's fees" only when X's fee is known (`pfReturnsNote()`). `marketplaces/fees.py`
    (vendored) gained a `waxpeer` branch beside `dmarket`'s.
  - Demo: a Revolution Case and its key bought on the Market and opened (MAC-10, £2.71 proposed) beside the
    Kilowatt Case opened with a key no record covers (flagged).

- [x] **12b. Price history, charts, CSV (2026-10-01):**
  - **Daily rollups:** `portfolio/price_history.py` + migration 13 `price_daily`: per item x source x series (kind,
    window) x UTC day: open, close, min, max, median, count, the close's currency and sale count. `rollup()` is
    idempotent and never replaces a day with fewer points than it already counted; `compact()` deletes raw
    `price_points` older than 30 days only when their day's rollup counts them, and always keeps the latest point
    of every series (valuation and flags read it). Scheduler job `prices.rollup` every 6 h. Tests: nothing is lost
    (min/max/count survive, valuation unchanged, a late point blocks compaction until rolled up).
  - **Charts:** `GET /api/history/holding?id=&source=&range=` and `/api/history/portfolio` (7d / 30d / 90d / all):
    one value a day by the valuation ladder, from the selected marketplace; converted to GBP at the stored
    Frankfurter rate, its date in the note; flagged prices (any flag status) stay in the line and are marked with
    the flag's reason. Portfolio value = what you hold today at each day's prices (a holding with no price that day
    uses its last earlier one, counted). Hand-written SVG (`web/js/charts.js`), geometry and tooltip words in
    `chartModel()` / `niceTicks()` / `chartTip()` (model.js, checked by `tools/check_model.js`). Portfolio value
    over time under the hero; click a holding for its chart. Crosshair + tooltip; on a phone the tooltip is a
    readout under the chart. Colours are the page's tokens (light and dark).
  - **CSV:** `portfolio/csvio.py`. Export: holdings (costs, values, after fees, P/L, flags), price history, Changes
    answers, unboxings; UTF-8 with a BOM; a text cell starting with `= + - @` (or tab / CR) gets a leading
    apostrophe, numbers stay numbers. `GET /api/export/{holdings,history,changes,unboxings}.csv`. Import of costs
    (Item, Account, Cost per copy, Currency): `POST /api/import/costs/preview` shows every row as ok / check / same /
    problem with a reason (no such holding, with a "did you mean"; two accounts hold it; not a number; negative; no
    exchange rate; unknown account; the same holding twice; £0 or 10x / a tenth of today's value = "check"), then
    `.../propose` makes `import` proposals (Apply / Dismiss / Undo; never applied by itself). Our holdings export
    reads back in. The CSV card is behind the Portfolio's "CSV" button.
  - **Flag fix:** "Steam's history that no read saw" clears by itself for a case / key opening whose parts are all
    costed in Unboxings, and comes back if a typed part cost is undone.
  - Offline demo: `POST /api/fake/price_history` (fake mode only) adds 90 days of made-up daily prices behind each
    latest read.

#- [x] **v1.1.0 (the owner's decisions, 2026-10-01):**
  - **Unboxing tabs** (`portfolio/containers.py`, `portfolio/ribbons.py`): Cases & Capsules (filter case /
    capsule), Terminals, Souvenir packages, Other unboxables, Trade-ups (`tradeups.view`), Tokens
    (`tokens.tab_view`); six ribbons each; container kind from Steam's name (tested table); unknown costs listed
    and counted; each tab lists only its own proposals.
  - **Duplicates:** `unboxings.average_costs()`: other copies costed at the holding's recorded cost, so the
    proposal is the new average; otherwise flag `average_cost` (type the other copies' cost).
  - **Daily FX:** migration 14 `fx_daily` (seeded from `fx_rates`), written by `fx.ensure()` from the same reply
    (idempotent upsert); `fx.rate_on(base, to, day)` (that day, else the last stored day within 4 days);
    charts convert per day, else today's rate with the note. No extra requests, no backfill.
  - **Marketplace labels:** rows carry `priced_by` ("Skinport · 7-day sale median"); chart points carry `market`;
    tooltip and captions name it; portfolio chart: "What you own today, at Skinport's price on each day".
  - **Backups:** `core/backup.py`: SQLite online backup into `data/backups/` daily (scheduler, once a UTC day),
    keeps 5, deletes only `portfolio-backup-YYYYMMDD-HHMMSS.sqlite3`; never `secrets/`; Settings card with
    Back up now (`GET /api/backups`, `POST /api/backups/now`). Restore steps in README and FRIEND-GUIDE.
  - **`update.bat`:** unpacks a release zip into %TEMP%, robocopies it over the app excluding `data`, `.venv`,
    `.git`, `.env`; refuses a zip without `app.py`; downloads nothing. Tested by running it on a temp folder.
    Pi: rerun `install-pi.sh` (data in /var/lib is kept).
  - **Fix found on the way:** Steam's history page HTML-escapes names ("Lil&#x27; Squirt"), so an item with an
    apostrophe never matched; `inv_history.events()` now unescapes on read (stored rows fixed too).
  - Demo: a capsule, a terminal and a souvenir package bought and opened; a MAC-10 unboxed beside a
    Market-bought one (average flagged until the other's cost is known).

## v1.2 (plan: search, sources, per-marketplace prices, long price history, history import, CSFloat sales)

- [x] **0. Research note:** `docs/marketplace-history-research.md` (official docs read 2026-10-02: CSFloat has no
  history endpoint; Skinport `/v1/account/transactions`; DMarket `user-offers/closed`, `user-targets/closed`,
  `last-sales`; Waxpeer `my-history`; Steam has no official price API, `GetTradeHistory` confirmed; Pricempire /
  SteamApis paid, not used), linked from `docs/marketplaces-research.md`.
- [x] **1. Search (Q2):** `pfFilterRows(rows, {cat, q})` / `pfSearchKey` in `web/js/model.js` (name, skin, wear,
  category; case and accents ignored; every word must match), checked in `tools/check_model.js`. One search term
  (`appQuery`, `searchBox()` in `app.js`) for the Holdings table (with the account and category filters), the
  Unboxings lists and every Changes list. Never hides unseen: "N of M match" + Clear; a Changes group thinned by
  the search says so and its "all" button still answers every item. (The collapsed "Older sales" list is not
  filtered: it loads 50 at a time from the server.)
- [x] **2. Source status strip (Q3):** `pricing.price_sources()` gives each source `state` (`ok` with `last_at`,
  `no_key`, `waiting` with until / why, `never_fetched`), `has_prices`, an unresolved `problem` and a plain `fix`,
  from `keys.status()`, `fetch_status.panel()` and the `prices.<src>.prices.last` setting (sends nothing);
  `pricing.source_strip()` adds Steam as `not_set_up` (step 3). `/api/portfolio` carries `source_strip`. The
  marketplace switch offers only sources with prices (`pfSwitchSources`, `pfSourceChoice`); a "Price sources"
  strip under the hero (`pfSourceStrip` in model.js) lists every source with its state, the fix, and "Settings" or
  "Fetch now". `off` is reserved for Steam (Steam-off / turned off), which arrives in step 3.
  Tests: `tests/test_source_status.py`.
- [x] **3. Steam as a price source:** `marketplaces/manifests/steam.json` (`engine: steam`, `documented: false`
  with `documented_why`, each endpoint `documented: false` + `why`; `registry.validate` allows endpoints on an
  undocumented manifest only that way; `registry.load_all()` leaves it out, so no key or Settings card;
  `registry.manifest()` / `title()` reach it). `steam/prices.py`: `tick()` (scheduler `steam.prices`, every 10 min)
  reads `priceoverview` signed out through `core/http.py` as (steam, price) for held items only, least recently
  read first, each at most every 12 h, at most 6 an hour, only from the hour's spare Steam budget (left - Conserve's
  line - one Market history pass), 15 s apart; stores `ask` (lowest) and `sale_agg 24h` (median, volume) in
  `price_points`; the ladder gains "24-hour sale median" after 90-day. Held in Conserve and Steam-off; 3 refusals in
  a row (429 / HTTP error / `success: false`) turn it off (`state 'off'` in the strip, "Turn back on" =
  `POST /api/steam/prices/resume`); a success resets the count. `read_history(steamid, name)` reads `pricehistory`
  with the sign-in cookie through `steam/authfetch.py` (storing it is step 5); unreadable rows are returned, never
  dropped; an unreadable priceoverview price is not used and shown as Steam's `problem`. Fees: `fees.proceeds('steam')`.
  Update prices with Steam picked sends nothing and says why. Fake Steam answers both (made-up prices).
  Fixtures `tests/fixtures/steam/priceoverview.json`, `pricehistory.json` (fake values). Tests:
  `tests/test_steam_prices.py`; Steam's strip row in `tools/check_model.js`.
- [x] **4. Price on each marketplace (Q4):** `GET /api/holding/prices?id=` (`portfolio/holding_prices.py`, built on
  `pricing.value_of` per source, Steam included, and the Portfolio's own fee and FX rules): per source the unit
  price in the book's currency, which price it is, when it was read, the rate used (with the original price), after
  fees, P/L for the copies held, open flags, a note when there is no fee or no rate, and `missing` with the reason for
  a source with no price (no key / not read yet / off / waiting / no price for this item); `best` = the highest
  after-fees figure. Sends nothing. The item window (`charts.js` `chRenderPrices`, `pfPriceTable` in model.js) shows
  the table above the chart, best first and marked "best after fees", Steam marked "not officially documented",
  then the sources with no price and why. Tests: `tests/test_holding_prices.py`, `tools/check_model.js`.
- [x] **5. Long price history (Q5):** `steam/prices.py` `history_tick()`: what is left of the same 6 Steam reads
  an hour (priceoverview first) reads `pricehistory` with the first signed-in account for held items, never-read
  first, each at most daily; `store_lifetime()` writes the whole lifetime once into `price_daily` (source `steam`,
  kind `sale_daily`, Steam's hourly recent rows folded into one median a day), then only the days from the last
  stored one on. Unreadable rows are kept as Steam's `problem` in the strip. **Turned off by itself -> back on by
  itself 24 h later** (`OFF_RESUME_S`, owner), "Turn back on" still there. DMarket `GET /trade-aggregator/v1/last-sales`
  (documented, signed, 20 a request) is the manifest's `sales_history`, `per_item: true`, read by
  `portfolio/item_reads.py` (scheduler `prices.items`, every 10 min, 3 held items a source a tick, each item at most
  daily, only with the key; never from Update prices) and rolled into one row a day (`price_history.group_days` /
  `store_days`; an unreadable sale is kept in the source's `unreadable` list). `pricing.LADDER` gains "daily sale
  median (its price history)" before the lowest ask. Range **1y** (`RANGES`, `CH_RANGES`). Every series point
  carries `source` and `market`. `GET /api/history/holding_lines?id=&range=` (`series_all`): one line per source
  in the book's currency; a line with no exchange rate is listed in `apart` with why, never drawn on another axis.
  The item chart (`chDrawLines`, `chartLines()` in model.js) draws one line per source on one price axis, colour
  fixed per source (`--ser-0..6`, dataviz reference palette, validated dark and light), a legend, a hover listing
  every source's price that day by name, and a "Show these prices as a table" view. The portfolio chart uses
  Steam's lifetime series when Steam is picked. Tests: `tests/test_long_history.py`, `tools/check_model.js`.
- [x] **5b. CSFloat and other sites' price history:** `marketplaces/manifests/csfloat.json` (documented
  `GET /api/v1/listings`, `Authorization: <key>`, `market_hash_name`, `sort_by=lowest_price`, `limit=1`, prices in
  US cents; our own limit 1 request / 10 s labelled "not documented"; each held item at most every 12 h, read by
  `item_reads`; key check = one documented listings request; Detect stays shape-first: a one-part key is offered
  as CSFloat, SteamApis or Waxpeer and nothing is sent). CSFloat is off "not supported yet". After fees: CSFloat's
  2% (fees.py). **Every source's price saved daily:** scheduler `prices.daily` (`item_reads.daily()`) runs Update
  prices for every bulk source that can be read, then rolls into `price_daily`. **SteamApis** (paid, optional):
  `marketplaces/manifests/steamapis.json`, documented `GET /v2/price-history` on `marketplaceapi.steamapis.com`,
  `X-API-Key`, `marketplace=Buff163`, `game=CS2`; off unless a key is pasted; stored as its own line
  `buff163_steamapis`, titled "Buff163 (via SteamApis)"; a row with no `priceUSD` is kept as unreadable. **CSFloat
  sales graph: not built** (its JSON is not in CSFloat's docs and its shape could not be confirmed from the public
  pages; see the research note). **Steam in the per-marketplace table** carries "Steam wallet credit only (can't be
  withdrawn)" (`wallet_only`) and is never "best after fees": best is chosen among cash-out marketplaces. Fakes:
  `FakeCSFloat`, `FakeSteamApis`, DMarket last-sales; fixtures `tests/fixtures/csfloat/listings.json`,
  `steamapis/price_history.json`, `dmarket/last_sales.json` (fake values).
- [x] **6. Marketplace history import (Q6):** `portfolio/venues.py`. Settings -> Marketplaces: an **"I trade
  here"** switch per marketplace (`POST /api/venues/trading`), refused until that marketplace's key check passed
  (`keys.status().last_check_result == 'ok'`). New manifest capabilities `trades` / `purchases` (registry +
  schema): Skinport `GET /v1/account/transactions` (`page`, `limit=100`, `order=desc`); DMarket
  `user-offers/closed` (sales, `OfferClosed.From`) and `user-targets/closed` (purchases, `Closed.From`), signed;
  Waxpeer `POST /v1/my-history` (`skip`, `start`, `sort=ASC`; **path:** the endpoint's own heading says
  `/v1/my-history`, the sidebar `/v1/user/my-history`: the heading is used, `path_note` in the manifest). Each has
  an `own_limit` labelled not documented (Skinport 1 page a minute, DMarket and Waxpeer 1 per 10 s) as the pause
  between pages, inside `core/http.py`'s windows; at most 3 requests a capability per hourly tick (scheduler
  `venues.trades`, or "Read my trades now", `POST /api/venues/read`). **Incremental:** Skinport stops at the
  first stored transaction id; DMarket / Waxpeer start from the last stored close time / date. `client.fetch(...,
  fill=)` fills `{page}` / `{since}` / `{skip}` / `{since_iso}`; an empty filter is not sent. Migration 16:
  `venue_trades` (source, kind buy / sell / other, asset_id, name, price, fee, currency, at, status, raw_id,
  inferred, problem, steamid, matched, raw) and `holding_assets.bought_source` / `bought_at`. **Matching by asset id
  only:** a purchase -> the held copy (or the asset id it got on delivery, from Steam's trade history, step 7):
  tagged, and its cost a proposal with source `venue` ("Bought on Skinport 2026-09-10"; other currencies through
  Frankfurter's stored rate, as for Market purchases); a sale -> the change of the copy that left: a new Changes
  group **"Sold on a marketplace"** (`venue_sold`), each "Sold on <marketplace>: price, fee, you got", confirmed
  only with a tap (Confirm all, or per item), Undo as always. **Nothing dropped:** every row is stored; unmatched,
  unreadable (no price / date / asset id, DMarket `reverted`) and not-a-trade rows (a Skinport `withdraw`) are
  listed under the Marketplaces card; unmatched and unreadable ones flagged `venue_unmatched`; a Skinport `credit`
  read as a sale and Waxpeer's fee read as `price - give_amount` are flagged `venue_inferred` (dismiss / Undo in
  Flags). **Tags:** holdings carry `bought` [{source, title, at}] (`holdings.list_holdings`), shown as a pill
  ("Skinport · 10 Sep 2026", `pfBoughtTags`), found by search (`pfSearchText`), and in the holdings CSV export
  ("Bought on", "Bought at"). Fakes answer each endpoint from new fixtures (fake values):
  `skinport/account_transactions.json`, `dmarket/user_offers_closed.json`, `dmarket/user_targets_closed.json`,
  `waxpeer/my_history.json`. Tests: `tests/test_venue_trades.py`, `tools/check_model.js`.
- [x] **7. CSFloat sales (Q1):** CSFloat is a **manual** "I trade here" venue (`manual_trades` in its manifest;
  `trades` / `purchases` null with "CSFloat doesn't publish your sales history"); its switch needs no key check
  because nothing is read, and can be limited to some accounts (`steamids`). Copies Steam says were **traded** away
  from those accounts move from "Traded away" to a new **"Sold on CSFloat?"** group: type the price, CSFloat's fee
  (2%, `fees.proceeds('csfloat')`) is shown as you type (`csfloatFee` in model.js) and taken off; the answer keeps
  price, fee and what you got; "Just traded" answers it as a trade; no "all" button (each sale needs its price).
  `act(..., venue='csfloat')`; Undo takes the sale back whole. **Sales CSV** (CSV panel -> Import -> "Sales
  (CSFloat)": `Item, Account, Price, Currency, Asset id`): `csvio.preview_sales` lists every row (ok / problem, with
  why) and the copy it goes to (by asset id, else the oldest unclaimed copy of that name); `propose_sales` only writes
  each price onto its copy as a proposal, shown in the group and confirmed with one tap. **Optional Steam Web API
  key** (`steam/trade_history.py`, Settings -> Marketplaces): `IEconService/GetTradeHistory/v1/` (documented
  endpoint, reply fields not listed: `capabilities.trades` in `steam.json` with `documented: false` and why; parser
  from `tests/fixtures/steam/trade_history.json`). Off unless a key is pasted; stored in
  `secrets/steam_web_api_key.json`; sent only in the documented `key` parameter (redacted in logs, test checks the
  DB and request log never hold it); read at most every 6 h from the last stored trade time (scheduler
  `steam.trade_history`), held in Steam-off. Migration 17: `steam_trades`. Gives each "Sold on CSFloat?" copy its
  exact trade time, and the new asset id a delivered copy got (so a marketplace purchase made under the seller's
  asset id matches the copy you hold). Tests: `tests/test_csfloat_sales.py`, `tools/check_model.js`.
- [x] 8. Release v1.2.0: 576 passed, 2 skipped; check_model and diff_vendored ok; zip built, fresh unzip run in fake mode on 5070 with a dead proxy, screenshots at 1366 and 375; tagged v1.2.0 locally.

## v1.2.1 (the owner's decisions, 2026-10-02)

- [x] 1. 375 px leftovers: the Changes tabs wrap onto a second line on a phone (no sideways scroll, "History"
  fully visible); History's state labels ("needs you", "in storage (auto)") stay on one line; the empty Steam Web
  API key form keeps the same gap before the next heading as the saved one. Tests: `tests/test_layout_narrow.py`.
- [x] 2. "suggested match: same item, same day" (`portfolio/venues.py`, migration 18: `venue_suggestions` and an
  index on `holdings(market_hash_name)`): a marketplace purchase no asset id matched is suggested the held copies of
  the same item first seen the same UTC day. Worked out from stored rows only when Settings' venues view is read
  (no request, no job); at most 200 purchases, one indexed lookup each, at most 5 copies shown. Never applied
  without a tap (Apply / Dismiss / Undo in Settings -> Marketplaces); several copies that day = listed and flagged
  "several copies that day", you pick one, never guessed. Apply tags the copy; its cost proposal follows at the next
  hourly read (not at once, so the tap itself never triggers an FX request) and still waits for a tap. The offline
  demo adds two of today's purchases under new asset ids (one plain, one ambiguous). Tests:
  `tests/test_same_day_match.py`, `tests/test_demo_trades.py`.
- [x] 3. "Sold on CSFloat?" covers every item type: a test proves a case and a sticker are listed next to a skin
  (it already worked; no code change). Test: `tests/test_csfloat_sales.py`.

## v1.3.0 (the owner's decisions, 2026-10-02)

- [x] 1. **"Where did this come from?"** (`portfolio/origins.py`, Changes -> **Where from?** tab, `GET/POST
  /api/origins`): every arrived copy with its origin worked out from stored rows (token redemption, Steam Market
  purchase, marketplace purchase by asset id or your pick, unboxed with the container's kind, trade-up, a
  same-item marketplace purchase from up to 8 days before it was first seen, trade, drop, other) and the evidence;
  Confirm / Confirm all detected / pick another origin / Undo; unknown = asked; a suggested purchase is always
  yours to pick (several listed, closest first, flagged). Migration 19: `holding_assets.came_from`,
  `came_from_detail`, `came_from_at` (one per copy). Picking a purchase applies it (`venues.apply_suggestion`),
  which takes it off "match no copy". Tags on holdings (`pfOriginTags`), search, CSV "Came from". The same-item
  window in `portfolio/venues.py` is now the purchase's UTC day up to 8 days after it (`WINDOW_DAYS`), closest
  first, with "N days later" labels. Tests: `tests/test_origins.py`, `tests/test_same_day_match.py`.
- [x] 2. **No duplicate data** (`portfolio/dupes.py`, Settings -> **Data checks** -> Possible duplicates, a count
  badge on Settings, `GET/POST /api/dupes`): one copy with more than one cost record, one purchase on two copies, a
  purchase applied yet unmatched, a sale counted twice. The first record stored is counted, the rest are left out of
  proposals (`corrections.from_purchases`, `tokens.propose`, `venues.propose`), sales (`venues.sales`), Unboxings parts
  and the Changes CSV ("Counted in totals") until Keep / Merge / Dismiss (Undo; `dupe_answers`, migration 19).
  DB: a unique index refuses one copy taking two applied purchase suggestions; one origin and one matched copy are
  single columns. `tests/test_duplicates.py` sums every total (hero, holdings costs, CSV invested and sales,
  Unboxings spent, proposals) with and without duplicates seeded and proves they are equal (and that they differ
  when the exclusion is switched off).
- [x] 3. **Phone book below 600 px** (`pbList` in `web/js/app.js`, `phoneBook()` / `pbLetter()` in model.js): the
  unmatched trades, Where from? and Possible duplicates lists: A-Z by item name (accents folded, '#' last), sticky
  letter headers under the top bar, compact cards (name; marketplace / origin, date, price) that expand on tap for
  the details and buttons, a side letter index. The desktop keeps its table / rows. Tests:
  `tests/test_layout_narrow.py`, `tools/check_model.js`.
- Offline demo: the demo step adds a token-redeemed sticker, a game drop, a USP-S traded in, an AK-47 | Slate
  bought on the Steam Market, a Glock bought on Skinport 7 days before it arrives, and the Fracture Case purchase
  and the AK-47 sale read twice (possible duplicates). Test: `tests/test_demo_trades.py`.

## v1.4.0 (the owner's decisions, 2026-10-02)

- [x] **A. Item ID trust** (`portfolio/link_trust.py`, `tests/test_link_trust.py`): one proven purchase verifies a
  marketplace. Once it has been contradicted, it needs a SECOND independent proof (another purchase, another Steam
  trade) to be verified again; still automatic, no tap. Settings shows "contradicted (N of 2 proofs)" and, once
  re-verified, "re-verified by 2 proofs after a contradiction".
- [x] **B. Hint window** (`link_trust.window`, `venues._trade_hints`): always the union of the learned (default or
  your) range and 0 .. +1 h after the purchase. The manual override still cannot start more than 1 h before.
- [x] **C. Readable data screens.** Holdings are rows (cards on a phone) that lead with price (and after fees),
  float, date of purchase, cost and P/L, plus a sparkline of that item's stored daily prices with one shared
  7 / 30 / 90-day toggle (trend colour and % change; "no history yet" when none). Everything else is on one
  quiet line or under **More details**, grouped Value / Origin & purchase / Flags & checks / Technical.
  Sort: value (default), price, P/L, % change (per toggle), purchase date, float, name; remembered in this
  browser. The item window opens with the same lead figures and its own 7/30/90 toggle; per-marketplace notes
  moved under More details. Where from?, Changes rows, Unboxings and the Settings marketplace cards got the same
  lead line + More details treatment.
  - Float: from the inventory's `asset_properties` (Wear Rating), already stored per copy in
    `holding_assets.float`; nothing new is fetched. No float: the wear name and "float not available".
  - Date of purchase (`holdings._purchased`): a marketplace purchase (`bought_at`), else the Steam Market purchase
    (`market_purchases.bought_ts`), else, for a copy with a confirmed origin, when it first showed up.
  - `GET /api/history/sparklines`: ONE batched reply for the holdings in view (90 days of one price a day by the
    valuation ladder, from `price_daily` only, one query); the page slices 7/30/90 without another request.
    `sparkModel`, `pfSortRows`, `pfFloatText`, `pfDetailGroups` in `model.js`, checked in `tools/check_model.js`.
    Tests: `tests/test_v14_rows.py` (including query work not growing from 5 to 300 holdings).

## v1.3.2 (the owner's decisions, 2026-10-02)

- [x] **Item ID verified by Steam lineage** (`portfolio/link_trust.py`, `tests/test_link_trust.py`): Skinport or
  DMarket becomes "item ID verified" when one of its matched purchases has an asset id that Steam's trade history
  shows in `assets_received[].assetid` of a received trade whose `new_assetid` IS the matched copy, from 1 h before
  to 8 days after the purchase. The proving row (purchase, copy, Steam trade) and the date are stored. Verified and
  not overridden: its "linked by item ID (verified)" links are `detected` and Confirm all takes them (the count
  says how many). A row whose lineage points to a different copy un-verifies it at once, is shown in Settings and
  flagged in Data checks (`item_id_contradicted`). Settings -> Marketplaces: "Item ID: verified on <date> by
  <purchase>" / "not yet verified" / "not verified (contradicted)", with **Don't trust item ID** and Undo
  (`POST /api/venues/item_id`). Worked out when Where from? is opened, from stored rows.
- [x] **Learned Steam-trade hint window** (same module): per marketplace, from your confirmed links (trade time
  minus purchase time). Under 3: default 1 h before to 24 h after. 3 or more: 10th to 90th percentile (nearest
  rank, so one very late delivery doesn't stretch it), widened by max(1 h, a quarter of that range), clamped to
  1 h before .. 8 days after. Recomputed only when Where from? is opened. Settings shows it ("default" /
  "learned from N links" / "set by you") with a manual override (hours before 0-1, after up to 192) and Reset
  (`POST /api/venues/hint_window`). Ranks and labels only; never picks.

## v1.3.1 (the owner's decisions, 2026-10-02)

- [x] **Confirmed duplicates** (`portfolio/dupes.py` `confirm` / `confirm_group` / `confirm_all` / `unconfirm*`,
  `POST /api/dupes` actions confirm, confirm_group, confirm_all, unconfirm, unconfirm_group, unconfirm_all; migration
  20 `dupe_confirmed`): Possible duplicates has Mark as duplicate per extra record and Mark all as duplicates per
  group and for the whole list, with Undo. Confirmed records leave their group (a group left with one record drops
  off the list) and are listed read-only in Settings -> Data checks -> **Confirmed duplicates** (phone book below
  600 px) with what was detected, why, when detected (latest record's stored time), when confirmed and by what
  ("you (this record)", "you (Mark all in this group)", "you (Mark all, whole list)"). Never counted (they are in
  `dupes.excluded()`); `duplicates` CSV export flagged "duplicate, not counted"; the Changes CSV says so too. The
  record counted in a group cannot be marked. Keep / Merge / Dismiss still work for the rest. Tests:
  `tests/test_duplicates.py` (per-item and select-all confirm, undo, totals unchanged, export, no request).
- [x] **Where from? links purchases with proof** (owner approved 2026-10-02, options 1-3 of
  `docs/marketplace-vs-trade-research.md` plus DMarket "reverted"; `portfolio/origins.py` `links()` /
  `reverted()`, `portfolio/venues.py` `_trade_hints()`), from stored rows only, before the suggestion step:
  1. Waxpeer `trade_id` = Steam `tradeid` AND `item_id` = that trade's `assets_received[].assetid` -> its
     `new_assetid` copy: **linked by trade ID** (certain; "Confirm all detected" takes it).
  2. Skinport `asset_id` / DMarket `AssetID` (and a Waxpeer row Steam doesn't confirm by trade id) matched to
     the copy: **linked by item ID** (strong, status `linked`, one tap each, never in Confirm all, until a real
     row confirms the id semantics). This also covers a same-asset-id match without a Steam trade.
  3. A copy Steam's trade history says you received from 1 h before to 24 h after the purchase, same item,
     ranks first within the 8-day window ("Steam trade 30 min after the purchase"); still yours to pick.
  4. DMarket `Status: reverted` purchases are never suggested; listed in Where from? ("Reverted purchases")
     and flagged in Data checks (match no copy, reason "DMarket says 'reverted'").
  5. No Steam key: the 8-day same-name suggestion is unchanged.
  A purchase links to at most one copy (two candidate copies = not linked); two purchases on one copy show
  one link (the first stored, possible/confirmed duplicates skipped) and stay a possible duplicate.
  `steam/trade_history.py` keeps `tradeid` (`documented: false`). Tests: `tests/test_trade_links.py`;
  `tests/test_origins.py` now expects the Skinport asset-id copy as `linked` (Confirm all: 6, was 7).

## Places that dropped or hid data (audit, slice 9b) and how each is handled now

Covered:
- `marketplaces/client.map_rows()` dropped a price of zero or less: **kept** and flagged ("Price looks wrong:
  Skinport lowest ask is £0.00."). A missing price (null) is still "no price": nothing to keep.
- A price 10x (or a tenth of) the same marketplace's other figure was used without a word: still used,
  **flagged** with both figures (`price`); a typed price replaces that read only while it is the latest.
- A holding costed £0 had no return % and was missing from Best / Worst: in **Under £1** with its P/L, and
  **flagged** (`zero_cost`).
- Best returns dropped buys under £1 (counted only as "N more gainers") and every 0% return: **Under £1** tab, and
  0% listed in Best.
- `corrections._propose()` counted partial Market-purchase coverage and showed nothing: **flagged**
  (`partial_cost`, "1 of 2 copies was bought on the Steam Market (£12.50) ...").
- A trade-up output with an uncosted input arrived as "No cost yet" with no reason: **flagged** (`tradeup_no_cost`).
- A Market sale (after the first inventory read) that no copy matched was never shown: **flagged** (`orphan_sale`).
- Steam inventory-history events (after the first read) whose items no read saw leave were never shown:
  **flagged** (`unmatched_event`, e.g. the key used to open a case).
- Used items were lumped into "Left with no explanation": their own tab.

Deferred (listed, not built):
- `steam/inv_history.store_events()` skips an event whose date Steam renders in a format the parser does not
  know (vendored parser): should become a flag ("N history rows with a date the app cannot read").
- `holdings.apply_inventory()` skips an inventory item with no asset id or name (never seen in practice).
- Partial coverage by **token** redemptions is not flagged yet (only Market purchases).
- History events from before the first inventory read are history, not flagged (older Market sales are now
  listed, slice 9c).
- Price flags compare a marketplace with its own figures only (no cross-marketplace check, no FX).
- Non-GBP purchases with no stored rate stay "waiting for exchange rates" (progress card), not flags (slice 12:
  with a rate they are proposed; a stale rate is flagged).
- A corrected price flag stays listed as "corrected" after a newer read replaces the price it corrected.

## Marketplaces not supported yet (docs not confirmed, 2026-10-01)

Listed in Settings → Marketplaces as "not supported yet: docs not confirmed" (`marketplaces/waiting.json`); no
manifest, no endpoints. Why, with sources: `docs/marketplaces-research.md`.
- (v1.2 step 5b: CSFloat and SteamApis moved out of this list: CSFloat as a price source with our own labelled
  limit; SteamApis as an optional paid price-history line.)
- ShadowPay: no rate limits; price currency not stated.
- SkinBaron: no rate limits or currency; the API needs SkinBaron's approval.
- Pricempire, CSGOSkins.gg (paid price sources): no key-check endpoint; price units/currency not stated.
- Still excluded: Buff163 (no public technical spec), CS.Money (no official API), BitSkins (closed June 2026).
- Skinport fees: not in the manifest yet (the fee model in `marketplaces/fees.py` has them).

## Decided (owner, 2026-10-02, v1.4.1)

- The item window's top figures (price, after fees, cost, P/L, float, bought, sparkline %) always match its
  per-marketplace table: both come from ONE local read of `/api/holding/prices` (it now also carries the
  holding's lead fields and its daily series per source). While it loads, the list's figures show, marked
  "loading"; then they are replaced. Picking a marketplace in the table re-reads and shows that marketplace's
  figures at the top. `itemLead` in `model.js` (checked in `tools/check_model.js`);
  `tests/test_holding_prices.py`. **Done (v1.4.1).**
- Accepted as built (were open questions for v1.4.0):
  - After a contradiction, two independent proofs re-verify even while the contradicting row is still there (it
    stays listed in Settings as the past contradiction, no longer flagged).
  - The 0 .. +1 h "always" range is also added to a window you set by hand.
  - An item with several copies shows its float range (lowest-highest) and the earliest date of purchase; every
    copy's float is under More details.
  - Sparklines come from the daily summaries (rolled up every 6 h), so today's newest read may join the line a
    few hours late.

## Decided (owner, 2026-10-02, v1.4.0)

- One proven purchase verifies a marketplace's item ID; after a contradiction it takes a second independent proof
  to verify again, automatically. **Done (v1.4.0).**
- The Steam-trade hint window always includes 0 .. +1 h after the purchase (union with the learned range); the
  override's limit stays at most 1 h before. **Done (v1.4.0).**
- Data-heavy screens redesigned: lead figures (price, float, date of purchase, cost, P/L, sparkline), a quiet
  secondary line and grouped "More details"; sort by value by default with price, P/L, % change, purchase date,
  float and name. **Done (v1.4.0).**

## Decided (owner, 2026-10-02, v1.3.2)

- "Linked by item ID" (Skinport, DMarket) joins Confirm all once that marketplace's item id is verified
  automatically by Steam trade-history lineage (row and date recorded), with a manual "Don't trust item ID"
  (Undo); a contradicting row un-verifies it and is flagged. **Done (v1.3.2).**
- The Steam-trade hint window is learned per marketplace from your own confirmed links (default under 3),
  clamped to 1 h before .. 8 days after, with override and Reset; it only ranks. **Done (v1.3.2).**

## Decided (owner, 2026-10-02, v1.3.1)

- "Confirm all detected" in Where from? confirms only copies with a certain origin (asset id or Steam's history),
  never an unknown one or a suggested marketplace purchase: keep as is. **Decided, no change.**
- Duplicates: the first record keeps counting until you decide. Mark each extra record (or all, per group or the
  whole list) as a duplicate, with Undo; confirmed ones go to a read-only "Confirmed duplicates" tab with what /
  why / when / who, never counted anywhere; exports list them separately, flagged. **Done (v1.3.1).**
- Confirmed duplicates: both **Undo** (one record) and **Undo all** are kept. **Decided, no change.**
- A confirmed duplicate whose record later disappears from the stored data (e.g. after a re-import) stays listed
  in Confirmed duplicates as the record of what was confirmed. **Decided, no change.**
- Where from? linking (research note options 1-3 + DMarket "reverted"): approved and **Done (v1.3.1)**; Confirm
  all may take "linked by trade ID" only, never item-ID links or the 8-day fallback.

## Decided (owner, 2026-10-02, v1.3.0)

- Every arriving copy gets its origin verified from stored data in one "Where did this come from?" place; one tap
  confirms or you pick another; unknown = asked; marketplace matching window up to 8 days before first seen,
  closest first, several = listed and flagged, never auto-picked; stored per copy, a tag, searchable, in CSV.
  **Done (v1.3.0).**
- No duplicate data: one link per purchase / trade row, one cost source and one origin per copy, nothing counted
  twice; possible duplicates not counted and listed under Settings -> Data checks with Keep / Merge / Dismiss and
  Undo, with a count badge; a test sums every total with and without duplicates. **Done (v1.3.0).**
- Phone book layout below 600 px for the unmatched trades, origins and duplicates lists (sticky letters, compact
  cards that expand, a letter index); the desktop keeps the table. **Done (v1.3.0).**

## Decided (owner, 2026-10-01)

- Slice 9: items that left because a case was opened, a sticker applied or an item used get their own group and
  tab ("Used items"), approve / deny one or all, deny undoable. **Done (9b).**
- Slice 9: a trade-up's output gets the summed cost of its inputs **proposed** (Track2's rule); never auto-applied;
  an input without a cost is said and flagged, never a silent partial sum. **Done (9b).**
- Slice 9: Market purchases never seen in an inventory read default to Storage with one tap and Undo: keep.
- Slice 10: the categories (Skins, Knives & Gloves, Stickers, Cases & Capsules, Agents, Other): keep.
- Slice 12 (FX): vendor Track2's `market/fx.py` (Frankfurter) onto the fetch seam with its own budget/backoff and
  an offline fake; cost non-GBP Market purchases (still proposals) and convert DMarket USD to GBP; show the rate
  and its date; stale/missing = flagged, not guessed. **Done (12).**
- Slice 12 (DMarket fees): from DMarket's own docs; per-item where a documented endpoint gives it, else the
  documented default, flagged. Skinport's 6% line applied with FX. **Done (12)** (see open questions).
- Slice 12 (Waxpeer): manifest now, with a cautious self-imposed limit labelled "not documented" (`documented:
  false` in the schema), key redacted, shape-first Detect, fake, in the switch. **Done (12).**
- Slice 9c follow-up: hide "Steam's history that no read saw" once the opening is fully costed. **Done (12b).**
- Slice 10: Best returns keeps leaving out buys under £1, with an "Under £1" tab beside Best / Worst so nothing is
  hidden. **Done (9b).**
- Slice 9c: opening a case / capsule / terminal proposes the unboxed item's cost = case + key, from recorded
  purchases, tokens or a typed / applied cost only (never market prices); a missing part is flagged with a way to
  type it; Apply / Dismiss / Undo. **Done (9c).**
- Slice 9c: an Unboxings view (Portfolio page) with ribbons for spent, P/L after fees and value now; unknown costs
  counted as "cost unknown". **Done (9c).**
- Slice 9c: price checks 10x, 3x when the median is from 1-2 sales (where the source gives sale counts). **Done.**
- Slice 9c: older unmatched sales in one collapsed, paged list, no extra Steam requests. **Done (9c).**
- Slice 9c: the returns footnote is accurate without a fee model; Waxpeer uses a checked account's `sell_fees`;
  DMarket keeps the default fee + "check fee" flag; stale FX at 4 days kept. **Done (9c).**
- v1.1 (2026-10-01): Unboxing tabs (Cases & Capsules, Terminals, Souvenir packages, Other unboxables,
  Trade-ups, Tokens), each with spent / opened / average / value / P/L after fees / ROI; unknown costs listed
  and counted. **Done (v1.1).**
- v1.1: duplicates get the holding's new average proposed, only when every copy's cost is known; else
  flagged. **Done (v1.1).**
- v1.1: one exchange rate per currency per day; charts use that day's rate, else today's with a note; no
  extra requests. **Done (v1.1).**
- v1.1: every chart, price, value and tooltip names its marketplace; value over time stays "what you own
  today at past prices", labelled. **Done (v1.1).**
- v1.1: automatic daily backups, keep 5, Back up now in Settings; restore steps documented. **Done (v1.1).**
- v1.1: `update.bat` for Windows (data kept); Pi: rerun the installer. **Done (v1.1).**
- v1.1.1: a cost proposal whose holding has gone or changed is withdrawn automatically on the next refresh
  (status "withdrawn", plain reason, kept in history, never deleted) and comes back if the holding returns.
  **Done (v1.1.1).**
- v1.1.1: the progress card no longer shows "Costs found X of Y"; the hero's "costed N of M" is the one
  count. **Done (v1.1.1).**
- v1.1.1: Pi installer keeps the separate `track2p` user as the default; FRIEND-GUIDE says why in two
  sentences and names `--current-user` as advanced. **Done (v1.1.1).**
- v1.1.1: a new average proposal every time you unbox / trade up another copy of an item you hold; applied
  ones stay applied, dismissed ones stay dismissed. **Done (v1.1.1).**
- v1.1.1: "Total spent" on the unboxing tabs keeps the known parts and says "known costs only; N parts
  unknown". **Done (v1.1.1).**
- v1.1.1: `start.bat --no-browser` (no browser, no pauses) for checks; RELEASE.md step 7 uses it. **Done.**
- v1.1.1: past exchange rates are NOT backfilled (only stored from now on); the 4-day fallback stays. Kept.
- General: "All data should be used, no matter if it's false or negative ... If some data can be false, it can be
  flagged, reported and changed." Flags with reasons, a typed fix or dismiss, both undoable. **Done (9b)**; the
  audit is above.

- [x] **13. Packaging (v1.0.0):** `VERSION` (read by `app.py`); `start.bat` / `start.sh` create `.venv`,
  install `requirements.txt` (empty: stdlib only) and try `requirements-optional.txt` (brotli; failure is
  fine), check Python 3.11+, open the browser; `install-pi.sh` (idempotent: `track2p` system user or
  `--current-user`, app in `/opt/track2-portfolio`, venv with system site packages for apt's
  `python3-brotli`, data in `/var/lib/track2-portfolio`, `secrets/` 0700, settings in
  `/etc/track2-portfolio.env`, 127.0.0.1 by default) and `deploy/track2-portfolio.service`
  (Restart=on-failure, NoNewPrivileges, ProtectSystem=strict, ProtectHome=read-only, ReadWritePaths = the
  data folder, LAN access documented); `tools/diff_vendored.py`; `tools/make_release.py` (zip from
  `git archive HEAD`, tests left out via export-ignore, refuses forbidden paths, SHA-256 file);
  `docs/RELEASE.md`; `FRIEND-GUIDE.md` and `README.txt`. Tests: script lint (bash -n; shellcheck when
  installed), vendored diff and release build on temp git repos. Tag `v1.0.0` (local).

## Open questions for owner
- v1.2 step 6: marketplaces report a purchase under the asset id the item had **before** it was delivered to you; Steam
  gives a traded item a new asset id. So a marketplace purchase usually matches your copy only once Steam's trade
  history (your optional Steam Web API key) says which new id it got; without the key such purchases are listed and
  flagged "matches no copy". Sales match directly (you sold the copy with that id). (v1.2.1: answered, built as
  "suggested match: same item, same day".)
- v1.2.1: "same day" means the same UTC day, compared with the day the app FIRST SAW the copy in a read. A copy that
  arrived late in the evening and was first read after midnight UTC, or one held by a marketplace's trade
  protection for days, gets no suggestion (it stays listed as unmatched). Want a wider window (e.g. +/- 1 day, or
  up to 8 days for trade-protected deliveries)? Wider = more ambiguous days. (v1.3.0: answered, up to 8 days, closest first.)
- v1.2 step 6: Skinport's docs don't say a `credit` is a sale: the app reads it as one and flags each (dismiss once
  you have checked one). DMarket's docs give `Price` in USD but not its wrapper or units: read as dollars
  (`{Amount, Currency}` or a number). Waxpeer's `give_amount` meaning isn't stated: the fee is read as price minus it,
  flagged. A first real read will tell; nothing is costed or answered without your tap meanwhile.
- v1.2 step 7: "Sold on CSFloat?" holds every copy *traded away* from an account you marked as trading on CSFloat
  (all accounts unless you pick some). Is that the right net, or should only tradable skins (not cases) go there?

- v1.1.1: a new average is not proposed when it would equal the cost the holding already has (it would
  change nothing). Fine, or show it anyway?
- v1.1.1: an unboxed copy's parts are costed from the case holding's cost as it is now, so if you type a new
  case cost later, every earlier opening of that case uses the new one. Keep, or remember each opening's cost?
- v1.1: `update.bat` was tested on a copy here, not on a friend's PC. Try one real update first?

- Our Waxpeer limit is 1 request every 10 seconds (Waxpeer publishes none). Keep it, or ask Waxpeer?
- DMarket: the app asks for 100 items per price request (DMarket's own example) and doesn't read its "try again
  at" header yet (a refusal starts the usual wait). Fine?

- Price history keeps every read for 30 days, then one summary per day. Is 30 days right?
- v1.2 step 5b: our CSFloat limit is 1 request every 10 s, each held item at most twice a day (CSFloat publishes
  none). Keep it?
- v1.2 step 5b: SteamApis adds only Buff163's line (365 days). Want other sites too (each costs a request per item
  a day against your SteamApis quota)?
- v1.2 step 5b: CSFloat's own sales graph can't be read yet: its data is not in CSFloat's docs and we could not
  confirm its shape from its public pages. Leave it out until CSFloat documents it?

- The release zip leaves the tests out (smaller, nothing a friend needs). Fine?
- Neither the Pi installer nor the service has been run on a real Pi yet (only linted here). Try it on a
  spare Pi or SD card before giving it to a friend?
- The friend guide says where DMarket / Waxpeer keys are only roughly ("account settings, API section"):
  their sites weren't opened from this PC. Want exact click paths added after you check them?

- Item icons: decided, keep Steam's image server; cache locally later if simple (not done yet).

- v1.3.2: the window override is limited to the same bounds (up to 1 h before, 8 days after). Need earlier?
- v1.3.0: an arrival Steam's history calls a trade but that also has a same-item marketplace purchase in the
  8-day window is shown as the marketplace purchase to pick (deliveries look like trades). OK?

## To do


