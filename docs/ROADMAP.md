# CS2 Tracker — feature roadmap

Aimed at one thing: **less manual scanning, faster answers to "what should I buy and
is it moving?"**. Ordered by value-per-effort.

*Last updated 2026-08-23. Items 5 and 7 have since shipped, along with a second
market (Skinport), the Arbitrage rebuild, the Daily Digest, the History tab and a
run of price-correctness work — see "Shipped since the merge" below.*

The app's unfair advantage is holding three datasets almost nothing else combines:

* **exact float + paint seed** for every item in a public inventory
  (Steam returns these in `asset_properties` — no key, no inspect API, no extra request)
* a **71,058-seed pattern archive** covering 940 skins across 15 families
* **cost basis** for everything owned, from the investment workbook

Most tools have market data *or* pattern data *or* portfolio data. Features 1, 9 and the
float-aware valuation only exist because we have all three.

---

## Status

| # | Feature | Status |
|---|---------|--------|
| 1 | Pattern-aware inventory scan | ✅ **shipped** |
| 2 | Pump detector (Market Pulse tab) | ✅ **shipped** — needs history to mature |
| 3 | Liquidity score | ✅ **shipped 2026-08-02** |
| 4 | Watchlist + alerts | ⏳ shared piece with the P&L app |
| 5 | Price percentile | ✅ **shipped** — on trending rows + item cards |
| 6 | Spread (ask vs recent sales) | ✅ **shipped 2026-08-02** |
| 7 | Case & collection ROI | ✅ **shipped 2026-08-20** — Case ROI tab (csroi.com) |
| 8 | Sticker / craft detection | ✅ **shipped** |
| 9 | "Hit list" from the archive | ✅ **shipped 2026-08-25** — as a per-item chip, not a tab |
| 10 | Seed Workbench | ⏳ |
| 11 | Confidence panel | ✅ **shipped 2026-08-25** |
| 12 | Grail score | ⏳ |
| 13 | Wear-band economics | ✅ **shipped 2026-08-23** |
| 14 | Archive coverage map | ⏳ |
| 8b | Craft value | ✅ **shipped 2026-09-16** — "Craft value" button on stickered inventory cards |
| — | Investments (portfolio P&L) | ✅ **merged in 2026-07-31** |
| — | Analysis (CSFloat price trend) | ✅ **merged in 2026-07-31** |

---

## The merge (2026-07-31)

The separate P&L fork is folded in; there is now one app. Both sides survived intact —
nothing was reimplemented and nothing was overwritten.

**What came across:** 9 stdlib-only modules (`storage`, `investments`, `csfloat_adapter`,
`jobs`, `valuation`, `pattern_gate`, `workbook_writer`, `float_inspect`, `market_history`),
41 server functions, 13 API routes, the Investments + Analysis tabs, a Diagnostics screen,
and the Excel-workbook holdings pipeline.

**How the conflict was handled.** Six functions existed on both sides
(`steam_top_items`, `store_price`, `get_price_history_db`, `steam_inventory`,
`steam_price_overview`, `_parse_inv_item`). His fork predated a week of price-pipeline
work, so **mine were kept wholesale** — the FX fix, the `estimated` flag, the
`HISTORY_CURRENCY` guard, `_asset_props_map` and `_parse_applied` all stay. His only
genuine additions in those six were hand-ported: two tables (`inv_snapshots`,
`inv_price_cache`) and an `asset_id` field. Everything else he wrote is additive and was
lifted verbatim after checking that **none of his 40 new top-level functions collided with
any of mine**, and that his `pf-`/`an-` CSS and JS namespaces are disjoint from mine.

**Keys moved to `.env`.** `config.py` no longer holds any key. The revoked placeholder is
now listed in `_DEAD_KEYS` and neutralised, so a stale copy can't report "key present".
Both keys are optional — without them the app still does market data, inventory reads,
the pattern archive and holdings; only live valuation goes quiet.

**Verified:** 44/44 feature selftests, all 10 tabs render with zero console errors, all 13
new endpoints return 200, the archive still validates at 940 / 376 seeded / 71,058 seeds,
and the wear bar, float-cap chip, sticker/charm hover cards and Market Pulse all still work
(checked against the real cached inventory, not fixtures).

---

## ✅ 1. Pattern-aware inventory scan — SHIPPED

Cross-references every paint seed in an inventory against the archive, and every float
against that skin's own cap range. **Zero Steam requests** — both datasets are local, so
it works even while the IP is rate-limited.

* 88,482-key seed index; ranks multiple hits by rarity (41 seed pairs hit two families)
* Card badge → click through to the full archive entry
* LOW/HIGH float flag = position inside the skin's *own* range, not the raw number
* Filter (All / Collector highlights / Pattern hits / Notable floats) + "Sort: Collector value"
* Works on **other people's inventories**, so you can vet a trade before accepting
* Doppler phases solved without a server change: phase entries are also indexed under
  their base name, so a card reports "High Tier · Black Pearl / Ruby / Sapphire"

Tested on a collector inventory: ~36 hits, vs 1 on a budget inventory — it discriminates.

## ✅ 2. Pump detector — SHIPPED (Market Pulse tab)

Reads **only local SQLite** — no Steam requests.

* History collapsed to **one median point per day**, so uneven sampling can't skew a verdict
* Each item judged against **its own** baseline (a £2 case moving 20% is noise)
* **Accumulation** scored loudest: volume ≥2× while price is still flat — that's *before* the move
* Also flags pumping / dumping / price spike / drop / busy
* Confidence pill from day-count (high ≥21d, medium ≥10d) and the header states how much
  history the verdicts rest on, so a thin baseline is never dressed up as a signal

**Caveat: needs time.** History is ~5 days of a 90-day window, so everything reads "low"
confidence for now. It sharpens every day the app runs.

## ✅ 3. Liquidity score — SHIPPED (2026-08-02)

`priceoverview` already returns **24h sold**; search already returns **listed count**. The
ratio is exit speed. A £500 skin selling twice a week is a different asset from one selling
40×/day, and price alone hides that. **Zero new Steam requests** — measured identical before
and after (a `knives count=6` pull is 12 requests either way).

A coloured chip on every trending row — Instant / Fast / Moderate / Slow / Frozen — with
days-to-clear, a 0–100 meter on hover, and a "Sort: Liquidity" option that re-orders rows
already in memory rather than refetching.

**How it scores.** Days-to-clear (`listed / volume24h`) is the headline because it is
scale-free — otherwise every knife ranks as terrible purely because cases trade 100k/day.
Absolute volume then applies as a multiplier, because a 2-listed/1-sold item "clears in
2 days" on paper yet can only absorb one unit a day. Calibrated against 31 real items from
this app's own cache (volume 0–125,793/day, listings 1–651,138, days-to-clear 1.4–7.5).

The band is derived **from** the score, never computed separately — the first revision
scored and labelled independently, which let an item labelled "fast" sort below one labelled
"moderate".

**Two real bugs this surfaced:**

* `_enrich()` set `volume24h = 0` when a price lookup *failed*, making a rate-limited item
  indistinguishable from a dead one. Proven: Hydra Gloves | Rattler reported 0 while local
  history held 45 sales, and Sticker | Gloves On 375. Now carries an explicit `volumeKnown`
  flag, and unknown renders neutral grey — never as "illiquid".
* Progressive enrichment joined names with `%7C`, but **every weapon skin name contains a
  pipe**, and `encodeURIComponent` encodes that pipe to `%7C` as well. The server could not
  tell name-pipe from separator-pipe and shredded every skin into fragments that resolve to
  nothing. Enrichment had therefore only ever worked for pipe-free names like "Kilowatt
  Case" — silently, since a failed lookup just leaves the estimate in place. Separator is
  now `\x1f`, which cannot occur in a market_hash_name.

## ⏳ 4. Watchlist + alerts — the shared piece

Pin 20–30 items and poll only those. Fits the rate-limit reality (30 items = 30 requests).
Alert on % move, volume spike, or "listed below my target".

**Agree this one with the P&L app early** — both sides want it and it's where they meet.

## ✅ 5. Price percentile — SHIPPED

A position bar on every trending row, plus a hover card showing the item's own 30-day
range. Computed on **daily medians** of the median-sale series, so uneven sampling and
lowest-ask churn cannot skew the position, and it returns *nothing* rather than 50%
when the range is flat or the history is too thin.

## ✅ 6. Spread: ask vs recent sales — SHIPPED (2026-08-02)

`priceoverview` returned `median_price` on every single call and the app parsed it and threw
it away. Now surfaced as a chip beside liquidity. **Zero new Steam requests.**

**The original premise here was wrong and the data corrected it.** This entry used to read
"the gap **is** the instant-flip margin". It isn't. Steam's `median_price` is the median of
recent **sales**, not the median of live listings — proven against 105 cached records, where
**54% had the lowest ask ABOVE the median**, which is impossible for a median-of-listings
(that can never sit below the lowest listing). So the number compares *what people recently
paid* against *what you can buy at now* — related to a flip margin, but not equal to it.

The chip shows the **gap**; the hover shows the fee-aware truth. Buying at `lowest` and
selling means a buyer pays `median`, of which Steam keeps 15%, so the real take is
`median/1.15 − lowest`. Break-even is a +15% gap, not 0% — verified arithmetically.

Deliberately shows the gap rather than the net on the chip: in an efficient market ask ≈
median, so net is ≈ −15% on nearly every row, and twenty rows of red reads as alarm rather
than information.

**Three gates, each learned from real data:**

* `volume < 5` — a median off a handful of sales is noise. A Falchion Doppler scored +77%
  net off **three** sales.
* `median < 50p` — Steam's 1p tick *is* the percentage down there. A PP-Bizon at £0.05 ask
  vs £0.07 median scored "+22% net", which is 1.1 pence.
* `net < 20p` — a big percentage on a cheap item still isn't actionable.

Result on 105 real items: **66% fair, 26% unreliable, 6% over-ask, 2% bargain**. The market
is mostly efficient, and the feature's main job is to say so — protecting against acting on
noise. The "Sort: Spread" option sinks everything flagged unreliable to the bottom, because
the biggest raw gaps are almost always the least trustworthy.

The hover states plainly that a cheap ask is usually a worse float, a duller pattern or a bad
Doppler phase — a prompt to look, never free money.

**Also fixed:** `fmtNative()` rendered negatives as `£-0.15` instead of `-£0.15`, affecting
any negative currency anywhere in the app.

## ✅ 7. Case & collection ROI — SHIPPED (2026-08-20)

Integrated csroi.com as a **separate, clearly-attributed** source rather than folding it
into our own numbers: 409 containers, every drop type and marketplace, unbox ROI +
investing ROI across 1M/3M/6M/1Y/2Y. ETag-cached, re-checked once a day, with a stale-row
prune so a delisted container cannot linger.

Two scaling traps in their feed, both verified against their own cards: `ROI`/`Profit`
arrive as **fractions** (0.7222 = 72.22%) while `iROI` is already a **percentage**.

⚠ **Their data is never redistributed** — the zip excludes it, and their robots.txt
signals `use=reference`, `ai-train=no`.

## ✅ 8. Sticker / craft detection — SHIPPED (2026-07-29)

Applied stickers, charms and patches now parse out of the inventory response and
render on the card. **Zero extra Steam requests** — the data was already in the
response we make, just never read.

* `_parse_applied()` reads each `<img>`'s **`title` attribute** rather than the
  trailing comma-joined line: it pairs every name to its own image and can't be
  broken by a name containing a comma
* handles all five real label types — Sticker, Charm, **Souvenir Charm**,
  **Sticker Slab**, Patch — bucketed into `stickers` / `charms` / `patches`
* notable stickers (Kato 2014 holos etc.) get a gold ring + star, matched against
  the archive's `stickers` family by rebuilding the base name from the applied
  form ("Titan (Holo) | Katowice 2014" → "Sticker | Katowice 2014 (Holo)")
* each icon links to its own Steam market listing

**Verified against a real 494-item collector inventory**: 165 stickers, 20 charms,
3 patches across 58 items, **0 name mismatches** against an independent
extraction, and 19 real Katowice 2014 stickers correctly flagged.

**⚠ Sticker WEAR / scrape % is NOT obtainable.** The public inventory carries the
name and image only; per-sticker wear lives in the item protobuf behind the
inspect link (game coordinator), which needs a logged-in client or a keyed third
party. Nothing is estimated or faked — the field simply isn't shown.

## ✅ 8b. Craft value — SHIPPED (2026-09-16)

Shipped as a per-card "Craft value" popup, not the watchlist path. Opening it
costs no Steam requests: skin, stickers and charms are priced from local tables
via `cashout_for` + Skinport (bridged with the measured ratio, never above
Steam's $2,000 wallet cap). Permanent stickers keep a tiered 0–15% range
(matched 4x crafts lifted), charms/slabs keep 100%, souvenir stickers are not
double-counted. An opt-in button prices up to 5 unpriced names from Steam, sent
once with no retry. Model: `craft_value()` in server.py; tests:
`tools/test_craft_value.py`. Original note below.

### Original plan

The honest substitute for scrape %: price each applied sticker via
`priceoverview` and show the craft's sticker value beside the base skin value.
That is what actually makes a Kato craft worth 50× base. Costs one request per
distinct sticker, so it belongs behind the watchlist/on-demand path, not the
inventory load.

## ✅ 9. "Hit list" from the archive — SHIPPED (2026-08-25)

**Rebuilt the same day as a per-item chip.** The first cut was a standalone tab
listing all 2,146 tiers. The user's verdict was fair: a whole tab for a list you
scroll is not worth a tab, and the question does not arrive that way. It arrives
while looking at a trending row — *this skin is moving, does it have patterns
worth hunting?*

So the answer sits on the row. Any trending item the archive documents grows a
diamond chip tinted by its best tier; hovering previews the top tiers with their
rarity, and clicking opens the existing archive entry where every seed is
already one click from a CSFloat search filtered to that pattern.

Hover previews rather than links inside the popup, because the shared hover
popup closes on `mouseout` — anything clickable inside it is unreachable. The
archive modal already solves that and is already tested.

The tab, its panel, its filters and its 62 lines of CSS were removed cleanly:
`index.html` was restored from a pre-feature copy and re-patched, so no residue
survives. 416 skins indexed. Guarded by `scratchpad/test_pattern_chip.py`.

### The original standalone-tab version (superseded)

The archive answered "what are this skin's good seeds". Reversed, the same data
answers the better question: **what is worth hunting, and where do I click**.

**2,146 tiers** carrying **72,496 seeds**, ranked on three explainable axes
rather than a magic score:

1. **Premium** — how desirable the pattern is
2. **Evidence** — roadmap #11 doing real work here. Without it the 536
   community-graded entries would sit alongside the 39 verified ones at the top
   of a buy list, which is exactly how you overpay on a bad tier.
3. **Scarcity** — `1 in N`, since a paint seed is one of 1,001 values and the
   tier holds N of them. A single-seed tier is 1 in 1001.

Top of the list is AK-47 | Case Hardened Tier 1 — **seed 661**, the Blue Gem
crown, verified, 1 in 1001 — followed by the 100% Fades.

**Every seed chip is a CSFloat search filtered to that exact paint seed**, which
is the scanning workflow the roadmap asked for. Filters for type, premium,
evidence and rarity; typing a bare number finds the tier holding that seed,
which is the question you ask with a listing in front of you. Zero Steam
requests — it is all local archive data.

**Built additively on purpose**, because the ask was that nothing already
working should change: a new tab, a new panel, a new render function, reusing
`ARCHIVE`, `loadArchive()`, `openArchiveModal()` and `confGrade()`. The diff to
`index.html` was **213 lines added and exactly one line modified** (the shared
hover-popup trigger, extended to know about one more chip). No server change, no
new route. All twelve pre-existing tabs verified still rendering with zero
console errors. Guarded by `scratchpad/test_hitlist.py`.

## (original entry) 9. "Hit list" from the archive

Reverse the archive: top N seeds worth owning across all families, each a one-click CSFloat
deep-link. Turns 68,047 seeds from a reference into a scanning workflow.

---

# Round 2 — added 2026-07-29

Five more, written after a week of building the archive. Each one exists because
something in that work turned out to be a repeatable problem, not a one-off.

## ⏳ 10. Seed Workbench — grade a lead without leaving the app

**The problem it solves:** 9 skins now sit as *leads* — a motif is documented but
nobody has mapped which seeds show it (Five-SeveN Coolant's cat face, Sport Gloves
Violet Beadwork's Diamond-vs-X, Tec-9 Phoenix Chalk where all 1,000 are already on
video). These can't be searched for. Someone has to look.

Show a paged grid of all 1,001 seeds for one skin, each a deep-link to its CSFloat
/ pattern.wiki render. Click to tag T1/T2/T3/no. Export in the exact `=`-separated
shape the parsers already eat.

**Why it's top of round 2:** it produces data that does not exist anywhere else.
Every other feature re-presents information someone else published. Zero Steam
requests — pure local archive + links.

## ✅ 11. Confidence panel — SHIPPED (2026-08-25)

The archive always recorded how it knew what it knew; that never reached the
place the judgement is made. An inventory card said "Tier 1 · VERY HIGH" whether
the ranking was cross-checked against two independent guides or was one
person's taste.

The spread across 910 entries: **39 verified, 333 sourced, 536 community**
(59%), 2 seeds-pending — and **39 entries cite nothing at all**.

* an evidence chip on the inventory hit, deliberately quiet next to the loud
  premium badge, orange-ringed when the entry cites nothing or the tier calls
  itself a candidate
* hover explains the level in the archive's own words, gives the source count,
  and separates the two axes explicitly: **premium is how desirable, confidence
  is how sure**. A very-high premium on a single-source community entry is the
  expensive combination and the UI now says so
* the modal states the evidence *above* the tiers rather than as one word in
  the subtitle
* a "How to read this" legend on the archive tab covering all four levels

**Reassuring finding:** all 39 zero-source entries are unseeded, so the worst
combination — a grail claim with no evidence — cannot attach to an item you
own. Asserted in `scratchpad/test_confidence.py` so it stays that way.

**Near miss worth recording:** the first draft named its table `CONF_META`,
which Market Pulse already owns for a different idea entirely (how many DAYS of
history a verdict rests on). Two globals, one script scope. `node --check`
caught it; renamed to `ARCH_CONF`, and the test now asserts both survive.

## (original entry) 11. Confidence panel — how much should you trust this hit?

Not all hits are equal, and right now the UI shows them identically. Kukri Case
Hardened is *verified* (cross-checked against overlaps the guide named itself).
Sport Gloves Occult rests on **two** Steam guides plus skin.land. Dual Berettas
Shred is **one person's admittedly subjective taste ranking on a cheap skin**.
Brocade Flowers' pink-coverage figures come from **a single Reddit post**.

Surface `confidence` + source count + the entry note on the badge and in the modal:
"3 sources, cross-checked" vs "1 subjective guide". Colour it.

**Why it matters:** the failure mode of a pattern tool is overpaying on a bad tier.
The archive already stores everything needed — it just isn't shown.

## ⏳ 12. Grail score — one sortable number per item

The inventory scan produces pattern hits, float rank and (soon) liquidity as
separate signals. Combine into one 0-100: pattern premium × float rank × how
liquid the skin is × confidence from #11. Sort an inventory by it.

**Why:** on a 200-item inventory "36 hits" is still a wall. One column answers
*what is actually special here*, which is the question being asked.

## ✅ 13. Wear-band economics — SHIPPED (2026-08-23)

**It turned out to cost far less than 5 requests per skin.** `catalog.json`
already carries float caps (`mn`/`mx`) for all **2,126** skins, 1,703 of them
non-default, and 95 skins already had two or more exteriors in local price
history. So the whole feature loads for **zero Steam requests**; fetching a
missing band is an explicit button that states the count first.

**Wear ladder** in the price-history popup — every exterior the skin can exist
in, its float window, what it is worth, and the cliff between adjacent priced
bands. AK-47 | Crane Flight: `FN £53.62 → MW £23.99` is **−55.3% across the
0.07 line**. AK-47 | Redline: **−82% across 0.15**, and Factory New is greyed
out entirely because Redline's float floor is 0.10 — it cannot exist.

**Scarcity from the caps alone.** Intersecting a skin's caps with the exterior
boundaries gives how *wide* each band's window is. Black Laminate caps at 0.06,
so its Factory New spans 0.06–0.07 — **14% of a normal FN window**, flagged in
orange. That is pure catalog arithmetic, no prices needed.

**Boundary chip on inventory cards** for items within 2% of an edge. The test
is *relative* to the boundary, not an absolute float delta — 0.004 from 0.45 is
a near miss, 0.004 from 0.07 is not. Orange when the item just missed the better
exterior, green when it is clinging to the good side of its own. Hovering fills
in what that line is worth from local data.

### Extended after shipping (2026-08-23 -> 25)

* **Float comparables.** A band price covers a whole exterior, so it says
  nothing about a 0.0004. CSFloat is the only source that tags a listing with
  its float, and `csfloat_adapter.fetch_listings` already supported a float
  window — so the ladder offers real listings near your float, for any item
  whose float we know. On Crane Flight it returned £146 at 0.00006 against a
  £53.62 band price. Each result set also says whether float actually MOVES
  the price on that skin (spread <10% / 10-35% / >35%), which is usually the
  real question.
* **Tail floats never get a guessed price.** The ladder says whether the band
  price is a *floor* or a *ceiling* for that float, quantifies the rarity as a
  rank, and states the even-distribution assumption. Nothing is appraised.
* **The star prefix bug.** Steam names knives `★ Talon Knife | …`; catalog.json
  stores the plain name. **334 of 544** tracked names therefore missed their
  caps, fell back to 0.00-1.00, and offered requests for exteriors that cannot
  exist. Fixed, plus a per-phase fallback for Dopplers, whose market name
  carries no phase. Cap coverage went 210 -> **752 of 752**, and 170 impossible
  requests across the tracked set are now never made.
* **"Update from Steam" button.** The original button only filled MISSING
  bands, so once caps were right it vanished. The replacement re-reads every
  exterior a skin can have — building history on purpose — and its label states
  the cost, which the caps make honest: a Talon costs 2, not 5. An empty
  refresh keeps the price already held rather than blanking it.

Zero-width bands (Bloodsport caps at exactly 0.45, where Battle-Scarred starts)
are treated as non-existent rather than priced. Guarded by
`scratchpad/test_wearbands.py` — 30 checks, including that the server and the
browser return the same verdict for every item, since both appear in the UI.

## ⏳ 14. Archive coverage map

A visual of what the archive knows: 373 of 940 entries seeded, per family, with
the 233 already-investigated, 11 negatives and 9 leads marked. Effectively
`missing-pattern-guides.txt` as a screen, and it would have caught the duplicate
entries and the stale "no guide exists" flag far sooner.

**Why:** it turns the archive from a lookup table into something you can see the
shape of — and it makes gaps obvious instead of invisible.

---

## Shipped since the merge (2026-08-02 → 2026-08-23)

* **Skinport as a second market** — 24,567 items + 22,219 sales-history rows, keyless,
  ETag-cached so an unchanged day costs nothing. Hard data boundary: it never writes to
  the Steam series.
* **Arbitrage rebuilt on a real second source** — fee-aware both ways (Steam *adds* 15%,
  Skinport takes 12% *of* the sale), measured against the structural 1.44× Steam premium
  rather than treating that premium as free money, with liquidity gating and a cash vs
  credit split.
* **Daily Digest** — "what changed since you last looked", per-section read markers, plus
  fixed 24h/7d windows and a Scan button so acknowledging it is no longer a one-way door.
* **History tab** — searchable across everything we hold a price for, dual-line chart with
  a TradingView-style crosshair, per-source fun facts, recent look-ups, and a clock button
  on every inventory card (hidden for collectibles, which have no market).
* **Market index + relative strength**, **cash-out economics**, **folder restructure**.
* **Price-correctness run (21–23 Aug)** — the big one. Charts no longer splice lowest-ask
  and median-sale into one line (93% of items were affected, headline % off by 6.8pp
  median / 30pp worst); movers must now beat each item's *own* daily noise (2 standard
  errors) instead of a flat 1%; search ranks closeness of name over popularity; and the
  headline price is the median sale, never a bottom-of-book quote with a nine-second
  shelf life. Guarded by `scratchpad/test_price_basis.py` (33 checks) plus
  `tools/check_css.py` and `tools/check_icons.py`.

---

## Also shipped along the way (not on the original list)

* **A category tour no longer re-pulls itself (2026-08-25).** The daily habit is
  All -> Guns -> Knives -> Gloves -> Stickers -> Charms with a safe pause
  between each, about 20 minutes end to end. Both governing TTLs were 15
  minutes, so arriving back at All started the whole pull again. `CACHE_TOP_ITEMS`
  and `CACHE_PRICE_OVERVIEW` are now an hour — both matter, because a cached
  list still carries `estimated: true` on the rows progressive enrichment had
  not reached, and those lookups re-fire on every view.

  Each category keeps its OWN hour (the key is `steam_top_<n>_<category>_<cur>`),
  verified by expiring one and confirming only that one re-pulls. Measured on a
  simulated tour: **85 requests -> 0** on the second pass. Refresh still forces a
  live pull, and the trending header now says `prices 34 min ago · cached` so an
  hour-old view can never pass for a live one. Guarded by
  `scratchpad/test_cache_tour.py`.


* **Price accuracy overhaul** — `search/render` returns **USD and ignores `&currency=`**;
  only `priceoverview` honours it. 60% of every category list was showing USD behind a £
  sign (~34% high). Now: search = discovery + listing counts only, priceoverview = all
  prices, with FX-converted estimates (0.3% accurate) replaced by exact values via
  **progressive enrichment** (batches of 4 every 22s, updated in place). Estimates render
  dimmed with a `~` so an inexact number is never shown as exact.
* **History 30 → 90 days**, rolling (day 91 pushes out day 1). Storage is trivial and the
  pump detector is only as good as its baseline.
* **Single canonical currency for history** — `HISTORY_CURRENCY`, a `currency` column, and
  a writer that refuses anything else. Previously USD rows leaked in at 1.34× and read as a
  34% rally.
* **Surgical history repair** — 146 USD-priced rows deleted, volume blanked on 13, found by
  their 1.3333 ± 0.024 clustering on the FX rate (clean rows sit at 1.000 ± 10%). DB backed up.
* **Client-side response cache** — tab switching costs nothing between syncs. Measured:
  warm all tabs = 34 calls, then **15 tab switches = 0**. Refresh intervals now up to 30 min.
* **Archive data-status colouring** — a card's coloured edge means "has real paint seeds";
  placeholders stay unpainted, non-seed-based skins get a dashed edge. Plus a Data filter
  (Has seeds / Needs seeds / Not seed-based). Currently **331 of 947 seeded**.
* **Tab bar restyle** — pill tabs, animated underline, accent-tinted active state.

---

## Known limitation — be honest about this

**The open market cannot be scanned for rare seeds.** Steam exposes float/paint-seed on
*inventory* items but not on market *listings*. That needs CSFloat's inspect API, which is
keyed (the old free `api.csfloat.com` endpoint no longer exists).

The merge changes the ceiling here but not the wall: `float_inspect.py` **can** read
float/seed/sticker-wear for a given inspect link with a CSFloat key. So per-item lookup is
now possible for items you point it at. What is still not buildable is the *sweep* —
"alert me when any Tier 1 seed hits the market" would mean inspecting every new listing,
which no rate limit permits. Targeted checks: yes. Market-wide seed scanning: no.

## Two things the merge unlocked that neither side had alone

* **Cost basis meets pattern data.** The archive knows a seed is Tier 1; the workbook knows
  what was paid. Nothing else joins those. That's the real prize — feature 12 (grail score)
  can now be *money*-weighted, not just rarity-weighted.
* **Trade-hold blindness is now fixable.** A bought item is trade-locked for 7 days and
  invisible in the public inventory for that whole window. The workbook doesn't care — it
  records the buy immediately. So holdings stay correct across the hold, which the
  inventory-only view never managed.
