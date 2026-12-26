═══════════════════════════════════════════════════════
  CS2 SKIN TRACKER — Setup & Usage Guide  (Steam-only build)
═══════════════════════════════════════════════════════

WHAT THIS BUILD IS
─────────────────
This tracker is Steam-centric. All live market data (trending,
volume, spot prices, price history) comes from the Steam
Community Market. CSFloat and Buff163 market-data pulls have
been removed:

  • CSFloat is kept as a LINK-ONLY convenience. Several places
    in the app ("Go to page" rows, the compare-card header, the
    no-results fallback, and clicking any trending/volume item)
    open CSFloat's own search page in a new tab — but no prices
    are fetched from CSFloat. It's just a quick way to inspect
    an item there alongside Steam.

  • Buff163 has no public API, so no Buff data is fetched. On
    the main page the Buff trending column is gone entirely;
    in Price Compare the Buff row is a "Go to page" link to its
    market search (no price shown), matching the CSFloat row.

  • Skinport IS now a live second source. Its market is public
    (no key, no account) and ships in bulk, so the app downloads
    the whole thing once and refreshes it at most daily. That is
    what makes the Arbitrage tab, the market index and the
    underpriced scanner possible — none of them cost a single
    Steam request.

WHAT'S IN THIS FOLDER
─────────────────────
  start.bat     ← Windows one-click launcher (start here)
  .env          ← Your API keys. See RESTORE.txt for the exact format.
  cs2tracker.db ← SQLite database (auto-created on first run)
  CS2 Inventory Book.xlsx ← the investments workbook

  app/          ← the application (server.py, config.py, skinport.py …)
  tools/        ← selftest + workbook generator
  web/          ← index.html (loader) + vendor/ (the interface)
  data/         ← catalog.json and the pattern archive
  docs/         ← these readmes
  backups/      ← older copies of the database

  catalog.json (in data/) is the item catalog built from CSFloat's schema —
  it powers search and exact CSFloat links. It ships ready to use and the
  server refreshes it in the background if it is ever more than 14 days old.

─────────────────────────────────────────────────────
  WHAT EACH TAB DOES  (quick rundown)
─────────────────────────────────────────────────────

OVERVIEW
  Daily digest      What changed since you last opened the app: biggest
                    genuine price moves, unusual activity, cross-market
                    count, and a data-health line. Tick it to mark read;
                    it collapses to a "Show today's digest" button.
                    The window buttons (New / 24h / 7d) and Scan re-read a
                    FIXED period without moving your place, so marking it
                    read is no longer a one-way door.
  Market index      One number for the whole market. 100 = the market
                    sitting exactly at its own 90-day level, so 97 means
                    3% below. Value-weighted across ~1,900 liquid items.
  Steam Trending    Top items by activity. Each row carries small chips:
                    liquidity (how fast it clears), spread (ask vs recent
                    sales after fees), SP (Skinport price + sales), and
                    "vs mkt" (this item against the index — a skin down
                    3% while the market is down 8% is outperforming).
                    A diamond chip appears on any row whose skin has
                    documented collector patterns, tinted by the best one
                    it has. Hover it for the top tiers and how rare each
                    is ("1 in 1001" means a single one of the 1,001
                    possible paint seeds); click it to open that skin's
                    archive entry, where every seed links straight to a
                    CSFloat search for that exact pattern. Local archive
                    data — it costs no requests.
                    Hover the "?" beside the heading for the full legend.
                    Each category is cached for an hour and the header
                    says how old the prices are, so touring All -> Guns ->
                    Knives -> ... and coming back costs no requests. The
                    Refresh button in the top bar always forces a live
                    pull.

PRICE COMPARE       One item across marketplaces, with fees applied.

VOLUME LEADERS      What is actually selling. The 12h/24h/7d/1month
                    buttons select a real window of recorded sales; if
                    history does not reach that far back it says so and
                    shows the longest window it has.

GAINERS & LOSERS    Real price movement over 24h/7d/30d. Measured on the
                    median SALE price where available — the series Steam's
                    own chart draws — not the lowest listing, which jumps
                    several percent whenever one seller undercuts.

MARKET PULSE        Unusual activity in your own recorded history:
                    accumulation (volume up, price still flat — the early
                    one), pumping, dumping, price spikes. Hover the legend
                    for what each signal means and the exact threshold.

ARBITRAGE           Cross-market opportunities, priced honestly:
                    • Real cash — buy on Steam, sell on Skinport. The only
                      direction that pays money you can withdraw.
                    • Steam credit — buy on Skinport, sell on Steam.
                      Profits in wallet funds you CANNOT cash out.
                    • Underpriced on Skinport — listings below what the
                      item actually sells for. Single venue, so no trade
                      hold and no credit catch.
                    • Check the data — rows that cannot carry a trade
                      (stale price, too few sales, ask far above reality).
                    Rows are colour-coded by net edge after fees and
                    demoted if the item is hard to exit. Hover "How to
                    read this" for the full legend, including the 7-day
                    Steam trade hold that applies to every cash trade.

CASE ROI            Container return data from csroi.com, kept deliberately
                    separate from our own prices: 409 containers, every
                    drop type and marketplace, unbox ROI plus investing
                    ROI over 1M/3M/6M/1Y/2Y. Re-checked once a day. It is
                    their research, shown for convenience, and it is never
                    mixed into the Steam or Skinport figures elsewhere.

HISTORY             Every item this app has ever priced, searchable, with
                    a chart of what it did.
                    • Two Steam lines, never merged: solid = the median
                      SALE (what it sold for, the line Steam's own chart
                      draws), faint dashed = the lowest LISTING at the
                      moment we looked. On a busy item the bottom of the
                      book turns over in seconds, so they are different
                      numbers and are drawn as such.
                    • Orange = Skinport.
                    • Wear ladder: every exterior the skin can exist in,
                      what each is worth, and the price CLIFF between
                      them. "-55.3% at 0.07" means crossing that float
                      line costs 55% — two items either side look
                      identical. Exteriors a skin's float caps rule out
                      are greyed rather than left blank, and the "Update
                      from Steam" button only pays for the ones that can
                      exist (a knife capped at 0.00-0.08 costs 2 requests,
                      not 5).
                    • If we know your float and it sits in the tail, it
                      says whether the band price is a floor or a ceiling
                      for it — and never invents a number, because Steam
                      does not publish float on market listings at all.
                      "Find listings near this float" queries CSFloat,
                      the one source that does, and says whether float
                      actually moves the price on that skin.
                    Hover "How to read this" for all of it.

PATTERN ARCHIVE     Hand-researched collector patterns: rare seeds, phases,
                    tiers. Cross-referenced against your inventory.
                    Every entry states how much it can be trusted —
                    verified (cross-checked across 2+ independent
                    sources), sourced (one cited guide), or community
                    (subjective grading) — with the source count. That is
                    a different axis from the premium badges: premium is
                    how DESIRABLE a pattern is, confidence is how SURE
                    anyone is that the grading is right. A very-high
                    premium on a single-source community entry is the
                    combination worth checking yourself.

MY INVENTORY        Your Steam inventory with float, paint seed and
                    pattern-archive hits. Plus cash-out: what the whole
                    inventory is worth to EXIT, as real cash on Skinport
                    versus Steam wallet credit — two different numbers and
                    two different kinds of money. Items that would take
                    months to sell are flagged, so you can see how much
                    capital is parked somewhere you cannot easily leave.
                    Items carrying stickers, charms or patches get a
                    "Craft value" button — see CRAFT VALUE below.

INVESTMENTS        P&L against the workbook's cost basis, plus a value
                    curve over time. The gap between the value line and
                    the cost line is your profit; the shape tells you
                    whether it came from your trades or the market moving.

ANALYSIS            Longer-run trends across what the app has recorded.

SETTINGS            Currency, marketplace fees (these feed the arbitrage
                    and cash-out maths directly), refresh interval, and
                    Diagnostics — Steam rate-limit status, cache ages,
                    Skinport sync state and archive coverage.

A NOTE ON HONESTY
  Where a number is estimated rather than measured, the app says so and
  explains how it was derived. Where there is not enough data, it says
  that instead of showing a confident-looking guess. Steam prices only
  exist for items the app has personally sampled; Skinport ships its whole
  market, so the two do not cover the same items unless stated.

─────────────────────────────────────────────────────
  STEP 1 — REQUIREMENTS
─────────────────────────────────────────────────────
You need Python 3.9 or newer. The app itself is standard library only.
Two optional packages make the Skinport side faster and more reliable:
    pip install brotli certifi
brotli reduces the download; certifi fixes TLS errors on older Python
builds. Neither is needed for the Steam side.

Check if you have it:
  1. Press Win+R, type: cmd, press Enter
  2. Type: python --version
  3. If you see "Python 3.x.x" you're good.

If not installed, download from: https://python.org
  → Tick "Add Python to PATH" during install, then restart your PC.

─────────────────────────────────────────────────────
  STEP 2 — API KEYS (BOTH OPTIONAL)
─────────────────────────────────────────────────────
Keys go in a file called ".env" in the project root folder (next to
start.bat). They are NEVER
written into the code, and ".env" is excluded from git and from any
zip you share — so you can hand this folder to someone without
leaking anything.

Copy ".env.example" to ".env" and fill in whichever you want:

  CSFLOAT_API_KEY=...    ← values the Investments tab + reads floats
  STEAM_API_KEY=...      ← only resolves /id/yourname profile URLs

Then restart the app. Settings → API Keys shows the same reminder.

The app runs fine with NEITHER key:
  • Market data (prices, trending, volume, history) comes from public
    Steam Community Market pages — no key, ever.
  • Your inventory reads from Steam's PUBLIC inventory endpoint —
    no key, just set your CS2 inventory to Public.
  • Without a CSFloat key the Investments tab still loads your
    holdings and buy prices; it just shows "no price" instead of a
    live valuation.
  • Without a Steam key, enter your SteamID64 (the 17-digit number)
    instead of a profile URL in the My Inventory tab.

WHERE TO GET THEM (both free):
  Steam   → https://steamcommunity.com/dev/apikey
            Log in, enter any domain (e.g. "localhost"), copy the key.
  CSFloat → https://csfloat.com/profile  (Developer / API section)

─────────────────────────────────────────────────────
  STEP 3 — START THE APP
─────────────────────────────────────────────────────
Double-click:  start.bat

This will:
  ✓ Start the local server on http://localhost:5000
  ✓ Open your browser automatically
  ✓ Start recording price history to SQLite

Leave the black terminal window open while using the app.
Close it (or press Ctrl+C) to stop.

─────────────────────────────────────────────────────
  NOTES ON PRICE CHARTS
─────────────────────────────────────────────────────
Price history charts build up over time as the server
records data on each refresh. After a few days of use
you'll have rolling 30-day charts for all tracked items.

The database (cs2tracker.db) stores up to 30 days of
price history and automatically prunes older data.

─────────────────────────────────────────────────────
  MARKETPLACE FEES (adjustable in app Settings)
─────────────────────────────────────────────────────
  Steam     15%   (set by platform — the only live price source)
  Skinport  12%   (approximate — varies by item)
  BitSkins  5%    (set by platform)
  CS.Money  7%    (approximate)
  CSFloat   2%    (link-only in this build — no price pulled)
  Buff163   2.5%  (link-only in this build — no price pulled)

Skinport / BitSkins / CS.Money rows in Price Compare are estimates
derived from the Steam price (a rough marketplace discount factor),
shown only as a guide and clearly labelled "est.". CSFloat and Buff
rows are link-only ("Go to page"). Only Steam's price is fetched
live. Adjust fees in the Settings panel (cog icon).

─────────────────────────────────────────────────────
  HOW "TRENDING" ACTUALLY WORKS
─────────────────────────────────────────────────────
Trending is Steam-only. Items are ranked by actual units sold in
the last 24 hours, taken straight from Steam's own priceoverview
data — a genuine sales-volume figure, not simulated.

The Overview tab shows a single prominent Steam trending column
(laid out as two side-by-side lists on wide screens), now filling to
20 items per category (or as close as Steam's live catalogue allows).
The category buttons (All / Guns / Knives / Gloves / Stickers /
Charms / Cases) filter the Steam trending list.

Below it are two charts: a live "Top 10 by 24h Volume" bar chart
(always populated) and a 30-day price-history chart for the top 10
items (fills in as the server records data over time).

An info icon (ⓘ) next to the category buttons summarises this
in the app too.

─────────────────────────────────────────────────────
  CLICKING AN ITEM OPENS STEAM + CSFLOAT
─────────────────────────────────────────────────────
On the Overview trending list, Volume Leaders, and Gainers/Losers,
clicking an item opens BOTH the Steam listing and the CSFloat
search page at the same time (two new tabs), so you can check the
item on both simultaneously.

Browsers sometimes block the second tab from a single click. If
that happens, a small "Open CSFloat" fallback link appears in the
bottom-right corner — click it to open the CSFloat page manually.

In Price Compare and the item detail modal, CSFloat appears as a
"Go to page" link instead of a price (no price is fetched).

─────────────────────────────────────────────────────
  RATE LIMITS & PACING
─────────────────────────────────────────────────────
Every trending category (All / Guns / Knives / Gloves / Stickers /
Charms) needs a batch of live price+volume lookups from Steam. To make
that fast AND avoid Steam's rate limit, three things happen:

  1. PREWARM — on startup the server quietly fetches all six categories
     in the background, so by the time you click one it's already loaded
     with accurate prices and real volume (instant, from cache).

  2. LONG CACHE (15 min) — browsing between categories and the auto-
     refresh serve from cache instead of re-fetching, so the app barely
     touches Steam during a session.

  3. TOKEN BUCKET (config.py) — Steam tolerates a short BURST but blocks
     a sustained flood. So the app allows a burst (STEAM_BURST, enough
     for one full category = instant) and then refills gently
     (STEAM_REFILL_SECONDS). One category is instant; rapidly stacking
     many auto-throttles instead of getting blocked.

It also no longer calls Steam's price-history endpoint (needs a login,
only ever returned HTTP 400), and if a 429 ever happens it reuses the
last good price rather than showing a wrong number or "0 sold".

ABOUT 429s: Steam only 429-blocks after a LOT of requests in a short
time — e.g. a heavy testing session. That block is temporary but it
only clears after the app has been CLOSED for ~30-60 min (any request
while blocked, even the auto-refresh, resets the timer). Normal spread-
out use won't trigger it. If you're stuck seeing 429s: close the app
completely for ~an hour, then reopen. To be safer/slower, lower
STEAM_BURST or raise STEAM_REFILL_SECONDS in config.py.

─────────────────────────────────────────────────────
  STEAM PRICES NOW MATCH STEAM'S OWN SITE
─────────────────────────────────────────────────────
Steam prices are fetched directly in your selected currency (GBP by
default) using Steam's own regional pricing, rather than always
fetching in USD and converting afterward. Steam's regional prices
include VAT and other adjustments that a pure currency conversion
can't replicate, so this is the real number Steam itself would show
you — not an approximation.

Gainers & Losers and price history are tracked internally in GBP
regardless of which currency you're currently viewing, so % change
figures stay consistent over time even if you switch currencies
mid-session — only the displayed current price adjusts to match
your selection. Live FX rates (for the non-Steam estimate rows)
come from frankfurter.app (free, no key).

─────────────────────────────────────────────────────
  SEARCH COVERAGE  (skins + stickers + charms + cases)
─────────────────────────────────────────────────────
Search now covers the FULL item catalogue — roughly 6,400+ items:
every weapon skin, plus stickers, charms (keychains) and cases /
capsules. It's built from CSFloat's own published schema (the exact
mapping CSFloat's website uses), so it's not a hand-curated subset
any more — it mirrors Valve's live catalogue and refreshes itself.

Search results are tagged by type (Skin / Sticker / Charm / Case) and
each opens a detail card with the live Steam price plus a CSFloat
"Go to" link. If something still isn't found, both search boxes keep
the "search Steam directly" / "search CSFloat directly" fallbacks.

─────────────────────────────────────────────────────
  CSFLOAT "GO TO" LINKS ARE NOW EXACT
─────────────────────────────────────────────────────
Every CSFloat link is built the exact way csfloat.com builds its own
search URLs, from real identifiers in catalog.json:

  • Skins    → category=1 & def_index & paint_index, plus the chosen
               wear's float bounds (e.g. Factory New = max_float=0.07).
  • Stickers → sticker_index=Cxxxxx  (holo / foil / gold are distinct).
  • Charms   → keychain_index=N.
  • Cases    → def_index=N.

This is what fixes "CSFloat says no results" — the old build guessed
paint indexes from a tiny hand-typed table and often sent CSFloat a
wrong number.

WEARS ARE FLOAT-ACCURATE:
Each item only shows the wear tabs it can actually exist in, taken
from Valve's real float caps in the schema. So float-capped items are
correct automatically — AK-47 Redline has no Factory New (min 0.10);
Doppler / Tiger Tooth knives cap at 0.08 so they're Factory New /
Minimal Wear only; AWP Asiimov starts at Field-Tested; and so on.

─────────────────────────────────────────────────────
  PATTERN ARCHIVE
─────────────────────────────────────────────────────
A full rare-pattern archive — 188 entries across 12 pattern types,
loaded from data/archive/archive.json (served at /archive.json).

  • Category tabs: All / Guns / Knives / Gloves / Stickers / Charms.
  • Live search (type a weapon, finish, pattern or even a seed like
    "661" and the grid filters as you type).
  • Filters: pick a Pattern type (Case Hardened, Doppler, Gamma,
    Fade, Marble Fade, Slaughter, Crimson Web, Heat Treated, …) and
    then a variant — gem Tier, Doppler/Gamma phase, or Fade % — e.g.
    "M4A1-S Fade, 95%+".
  • Each card links its weapon to its collection / case.
  • Open a card, CLICK a specific pattern (a blue-gem seed like 661,
    or a Doppler phase like Sapphire), then the Steam and CSFloat
    buttons open THAT exact pattern (CSFloat filters by paint seed /
    phase index; Steam has no pattern filter so it opens the item).

Coverage is honest: every entry maps to a real in-game item (checked
against catalog.json), blue-gem seeds are cited from community
databases, and anything not yet fully sourced is flagged rather than
invented. To regenerate the data see data/archive/README.md.

The archive is static reference data — it never touches live prices.

─────────────────────────────────────────────────────
  MY INVENTORY
─────────────────────────────────────────────────────
The "My Inventory" tab shows your own CS2 items — icon, name, condition
(Factory New / Minimal Wear / …), type, rarity and StatTrak/Souvenir —
each with a Steam Market and a CSFloat link.

TWO REQUIREMENTS (Steam, not this app):
  1. Your CS2 inventory must be PUBLIC:
       Steam → your profile → Edit Profile → Privacy Settings →
       "Inventory" → Public.
  2. You give it your SteamID64 or profile URL — either typed into the
     tab (remembered in your browser) or set as STEAM_ID in config.py.

NO API KEY is needed for this. Valve long ago disabled the Web-API that
returned inventories, so — like every inventory tool — this reads Steam's
PUBLIC inventory page. It's a single lightweight request (not the per-item
price lookups), so it won't cause rate-limiting.

IF THE INVENTORY WON'T LOAD — HTTP 429 IS USUALLY NOT A RATE LIMIT:
Valve serves /inventory/ to AJAX requests only. A request that is not marked
with the header "X-Requested-With: XMLHttpRequest" is refused with 429 every
single time — instantly, with no Retry-After, for every account including
strangers' — which is indistinguishable from an IP ban, except that waiting
never fixes it. Measured 17 Sep 2026, same IP, alternating 10 seconds apart:

      app headers as they were ....... 429  429
      + a Referer of the inventory ... 429  429
      + no Referer at all ............ 429  429
      + X-Requested-With ............. 200  200   <- the entire difference

The app now sends that header (INVENTORY_HEADERS in server.py). If inventories
start 429ing again, suspect the headers before you suspect your IP.

Genuine per-IP limits do exist on top of that, and Valve re-arms a real block
on every request sent during one, so the app also:
  • caches your inventory for 24 HOURS by default (Settings → Inventory cache:
    1h / 6h / 12h / 24h / 2 days / 7 days). Float, seeds, pattern hits, craft
    value and cash-out all work from the stored copy.
  • stops calling Steam entirely once it sees a block, and counts down on the
    Refresh button instead of letting you extend your own ban.
  • shows your LAST LOADED inventory when Steam refuses, labelled in orange
    with its age, rather than an empty tab.
  • has a Refresh button on the Inventory tab for a deliberate new pull.
The age chip beside the item count always says how old what you're looking at
is, so a cached inventory is never mistaken for a live one. If you're blocked,
just leave it alone for 30 minutes to a few hours.

NOTE: Steam's inventory data gives the CONDITION (FN/MW/…) but not the exact
float value — that isn't exposed there. Exact per-item float could be added
later via CSFloat's inspect service. Prices aren't pulled live here; the
Steam/CSFloat buttons take you to each item's page to see current prices.

─────────────────────────────────────────────────────
  CRAFT VALUE  (stickers, charms and patches on an item)
─────────────────────────────────────────────────────
Any inventory card with something applied shows a small "Craft value"
button at the end of its sticker row. It opens a breakdown with three
figures:

  • Item on its own          — the plain skin.
  • With everything at full  — skin + what every sticker and charm would
    price                      cost bought unapplied (the "sticker price").
  • Realistic value          — a LOW–HIGH range once application losses
                               are taken off.

WHY STICKERS LOSE VALUE: an applied sticker can't be peeled off and
resold — scraping it off destroys it — so a buyer only pays a slice of
its price. Traders call that slice the sticker percentage. Market guides
agree on a 5–10% working rule, lower for cheap stickers and higher for
rare ones, so the app uses bands by the sticker's own price:

      under £1        keeps  0 – 2%
      £1 – £10        keeps  3 – 7%
      £10 – £100      keeps  5 – 10%
      £100 and up     keeps  8 – 15%

  • 4 or more of the SAME sticker is a matched craft: the band is lifted
    x1.5 at the low end and x2 at the high end.
  • Charms and sticker slabs detach back into the inventory, so they keep
    100% (detaching needs a Charm Detachment; not deducted).
  • Patches are destroyed if removed, so they follow the sticker bands.
  • Souvenirs: their stickers came with the drop and are already in the
    souvenir's price, so they're listed but not added again.

PRICES are all on the Steam basis so skin and stickers add up in the same
units, and each line is badged with where its price came from:
  STEAM  recorded by this app
  EST.   Skinport's listing, converted with the measured market ratio
  EST.*  Skinport's own suggested price (nothing listed anywhere)
  CASH   worth more than Steam's $2,000 wallet limit — it can't trade on
         Steam, so Skinport's figure is used as it is
Anything without a price is listed and left out of the totals — never
counted as zero. Opening the popup makes NO Steam requests; the
"Price them from Steam" button only appears when something is unpriced,
looks up at most 5, and says how many requests it will send.

NOT INCLUDED: sticker position, scrape (Steam doesn't expose it) and how
well the stickers suit the skin — real crafts can sell outside the range.
Hover "How this is worked out" in the popup for the full legend.

─────────────────────────────────────────────────────
  RELIABILITY NOTES
─────────────────────────────────────────────────────
The server starts accepting connections immediately on launch —
it no longer waits on an initial Steam fetch before opening the
port, so the very first page load should work correctly without
needing a manual refresh.

The page polls the server for up to ~12 seconds before giving up,
and every API call retries automatically a couple of times on
transient failures. If you still see stale-looking numbers on a
brand new launch, just click Refresh once — this should now be rare.

─────────────────────────────────────────────────────
  TROUBLESHOOTING
─────────────────────────────────────────────────────
App shows "Cannot reach local server":
  → Make sure server.py is running (start.bat is open)
  → Check nothing else is using port 5000
  → Try running: python app\server.py (from the project root)

Steam data unavailable:
  → Steam occasionally rate-limits requests
  → Wait 1-2 minutes and click Refresh
  → Data already in the database will still show

Port 5000 already in use:
  → Open config.py and change PORT = 5000 to PORT = 5001
  → Then open index.html and change the first line:
      const API = 'http://localhost:5000';
    to:
      const API = 'http://localhost:5001';

─────────────────────────────────────────────────────
