OBSOLETE (2026-10-03): the workbook Portfolio and Holding Trends tabs this file describes were
replaced by the merged Portfolio app (portfolio/, docs/portfolio/). The workbook stays on disk; the app no longer reads it.

═══════════════════════════════════════════════════════
  CS2 TRACKER — INVESTMENTS PORTFOLIO  (add-on)
═══════════════════════════════════════════════════════

A stock-portfolio-style tracker for YOUR OWN CS2 items, valued live from
CSFloat. It sits in a new "Investments" tab and does not change any of the
existing Steam market-status features (Overview, Volume, Gainers/Losers,
Arbitrage, Pattern Archive, My Inventory all work exactly as before).


─────────────────────────────────────────────────────
  1. SECURITY — READ FIRST
─────────────────────────────────────────────────────
• The CSFloat API key is read ONLY from an environment variable
  (CSFLOAT_API_KEY). It is never hard-coded, printed, logged, or committed.
• It lives in a local ".env" file, which ".gitignore" excludes from git.
• IMPORTANT: the key you pasted in chat should be treated as compromised —
  regenerate it on CSFloat and put the NEW key in ".env" (see below).


─────────────────────────────────────────────────────
  2. SETUP  (one line)
─────────────────────────────────────────────────────
1. Copy ".env.example" to ".env".
2. Open ".env" and set your key:

       CSFLOAT_API_KEY=your_new_key_here

3. Start the app as usual (start.bat / `python app\server.py`) and open the
   "Investments" tab.

(You can also set CSFLOAT_API_KEY as a normal Windows environment variable
instead of using .env — either works. A real OS env var wins over .env.)

No extra Python packages are needed — everything uses the standard library,
including a built-in .xlsx reader, so the "no pip install" promise still holds.


─────────────────────────────────────────────────────
  3. WHERE YOUR DATA COMES FROM
─────────────────────────────────────────────────────
Buy prices, quantities, categories and status all come from your workbook:

       CS2 Inventory Book.xlsx   (a READ-ONLY copy in this folder)

Your original file is never modified. Status is taken from which sheet a row
lives in — this reconciles exactly to your own Dashboard:

   Active holdings  → Skins & Knives, Stickers, Charms, Containers,
                       Sticker Capsules      (total invested £1,747.92)
   For Sale         → the "For Sale" sheet   (watchlist; £185.53)
   Sold             → the "Sold Items" sheet (realised P/L)

Excel column  →  tracker field
   Item Name             → item name (a cleaned copy is used to match CSFloat)
   Category              → portfolio / category
   Quantity              → quantity owned
   Buy Price (£)         → buy price paid       (READ-ONLY, never overwritten)
   Total Invested (£)    → total invested
   Quantity/Sell/Sold…   → realised P/L for the Sold view
   (no buy-date column exists → "Date bought" shows "Not recorded")


─────────────────────────────────────────────────────
  4. HOW VALUATION WORKS  (CSFloat only)
─────────────────────────────────────────────────────
• For each owned item the app fetches the CHEAPEST valid "buy now" CSFloat
  listing for that exact market_hash_name.
• CSFloat prices are in USD; they are converted to GBP with a live, cached
  exchange rate (frankfurter.app). Every price is tagged with its source and a
  timestamp, e.g.  "CSFloat (cheapest buy-now) · USD->GBP @ 0.79".
• If CSFloat has no valid listing, the item shows "Unavailable" with the
  reason. £0.00 is NEVER shown as a real price, and P/L is never computed
  without both a buy price and a live price.
• Float / pattern-sensitive skins & knives show their float, wear, paint seed,
  stickers and inspect link where available, plus a "manual pattern review
  required" flag — because the cheapest generic listing can't capture a special
  pattern or collector premium. Treat those figures as a reference.

Note: CSFloat's marketplace is strongest for skins & knives. Many stickers,
capsules and cases have few or no CSFloat listings, so they may legitimately
read "Unavailable" until a matching listing exists. That is by design (you
chose CSFloat-only valuation).


─────────────────────────────────────────────────────
  5. USING THE TAB
─────────────────────────────────────────────────────
• Dashboard cards: total invested, current value, unrealised P/L (£ and %),
  best & worst performer, best category, active-holding count, and how many
  items have no live price / need manual review.
• "Portfolios by category" cards — click one to jump to that category.
• Holdings table: search by name, filter by category, switch Active / For Sale
  / Sold, and sort by P/L, return %, value, invested, buy or current price.
• "Refresh prices" values the whole portfolio in the background, HIGHEST-VALUE
  items first, showing progress. Prices are cached ~30 min, so most reloads are
  instant. "Last valued" shows when it last ran.
• Click any row for a detail page: position, valuation, asset details and a
  per-item price-history chart.

Portfolio chart: plots total value, total invested and P/L over time. History
is built FORWARD from real snapshots (one per refresh) — nothing is fabricated.
Right after setup the chart says tracking starts from your first refresh; it
fills in as you use the app.


─────────────────────────────────────────────────────
  6. REFRESH, RATE LIMITS & RELIABILITY
─────────────────────────────────────────────────────
• Live pricing is used ONLY for your own portfolio — never for market-wide
  trending, arbitrage or search.
• Requests are rate-limited, cached in SQLite, and retried with exponential
  backoff on 429 / 5xx / timeouts. Every price records its source + timestamp.
• Tunables in config.py:
      CSFLOAT_MAX_PER_MINUTE   (default 30)   request budget
      CACHE_CSFLOAT_PRICE      (default 1800) price cache seconds
      CSFLOAT_SAMPLE_LISTINGS  (default 10)   listings sampled per item
  The first full valuation of ~440 items takes a while at 30/min; later
  refreshes are mostly cache hits. Raise the budget only if you're confident
  about CSFloat's limits.


─────────────────────────────────────────────────────
  7. VERIFY IT WORKS
─────────────────────────────────────────────────────
• Offline logic test (no internet needed):
      python selftest_investments.py       → 33 checks, should all pass

• Live CSFloat connection test (run on your PC, uses your key/network):
      python csfloat_test.py
      python csfloat_test.py "AK-47 | Redline (Field-Tested)"


─────────────────────────────────────────────────────
  8. FILES ADDED / CHANGED
─────────────────────────────────────────────────────
Added:
   investments.py           portfolio model + stdlib .xlsx reader
   csfloat_adapter.py       CSFloat valuation (cache, backoff, guards)
   csfloat_test.py          live connection tester (your machine)
   selftest_investments.py  offline test suite
   .env.example             key template   (.env holds your real key, ignored)
   .gitignore               excludes .env and *.db
   CS2 Inventory Book.xlsx  read-only copy of your workbook
Changed (additive only — nothing removed):
   config.py    reads CSFLOAT_API_KEY from env + loads .env
   server.py    new /api/inv/* routes, inv_snapshots table, background refresh
   index.html   new "Investments" tab, panel, charts and item modal
   style.css    pf- styles for the new tab


─────────────────────────────────────────────────────
  9. KNOWN LIMITATIONS
─────────────────────────────────────────────────────
• No buy dates exist in the workbook, so the "invested over time" line is a
  flat baseline until you add dates; value/P/L history still builds forward.
• Float / paint-seed / inspect data isn't in the workbook — it's pulled from
  the matched CSFloat listing when available.
• Some item names carry custom tags ("Purple T3", "Tradeup", "(Median Price)")
  that are stripped for matching; those get a manual-review flag so you can
  sanity-check the price yourself.
