# Track2-Portfolio

The Portfolio dashboard and the Tokens area of Track2, as a small standalone
app for owner and his friends. Each person runs their own copy, signs in with
their own Steam account(s), and starts with no data.

- Python standard library only (pytest for tests). No build step.
- One SQLite database in a data folder that is created on first run and is
  never committed.
- Steam sign-in is by QR code in the Steam mobile app. This app never sees a
  password.

## Start it

**Windows:** double-click `start.bat`. The first run creates `.venv`; then the
app opens at <http://127.0.0.1:5070/>.

**Linux / Raspberry Pi:** `./start.sh`, then open <http://127.0.0.1:5070/>.
As a service on a Pi: `sudo ./install-pi.sh` (see `deploy/track2-portfolio.service`).

Friends: read `FRIEND-GUIDE.md`. Releases: `docs/RELEASE.md` (`python -m tools.make_release`).

**By hand:** `python app.py` (Python 3.11+).

### Settings (environment or `.env`)

| Variable | Default | Meaning |
|---|---|---|
| `TRACK2P_PORT` | `5070` | Port. Track2's ports (5000, 5001, 5055-5058) are refused. |
| `TRACK2P_HOST` | `127.0.0.1` | Bind address. Keep it on this machine unless you know why not. |
| `TRACK2P_DATA` | `./data` | Data folder: `portfolio.db` and `secrets/`. |
| `TRACK2P_FAKE_STEAM` | off | `1` serves Steam, Skinport, DMarket, Waxpeer and Frankfurter (exchange rates) from fakes and test fixtures, fully offline (for demos and checks). |

## Where your data lives

`data/` (or `TRACK2P_DATA`):

- `portfolio.db`: holdings, accounts, request log, waits. No secrets.
- `secrets/`: Steam sign-in tokens and cookies, one file each, readable by
  your user only (an owner-only ACL on Windows, mode 0600/0700 elsewhere).
  If the app finds this folder readable by anyone else, it shows a red banner
  and refuses to talk to Steam.

- `backups/`: automatic copies of `portfolio.db` (v1.1), made every 2 weeks
  (since 22 Oct 2026; daily before) while the app runs with SQLite's online
  backup API (consistent even while the app writes), plus Settings → Backups →
  "Back up now", which also moves the next automatic one to 2 weeks after it.
  The newest 6 copies are kept; older ones are deleted, but only files named
  `portfolio-backup-YYYYMMDD-HHMMSS.sqlite3.gz` (compressed since Phase D; older
  ones end `.sqlite3`). Anything else you put in the folder is left alone. A copy
  is made only when the disk has the database's size plus 1 GB free. `secrets/`
  is never copied, so a backup holds no Steam sign-ins or keys.

**To restore a backup:** stop the app, copy `data/portfolio.db` somewhere as a
spare, then unpack the backup you want from `data/backups/` over
`data/portfolio.db` (`gunzip -c portfolio-backup-<date>.sqlite3.gz > portfolio.db`;
an older `.sqlite3` copy is copied over as it is), delete `portfolio.db-wal` and
`portfolio.db-shm` if present, and start the app again.

**Updating on Windows:** close the app and run `update.bat C:\Downloads\track2-portfolio-X.Y.Z.zip`
from the app folder (or drag the zip onto it). It copies the new release's files
over the app and never touches `data/`, `.env` or `.venv`; it downloads nothing.
A 1.0.0 folder has no `update.bat`: copy it out of the new zip first.
On the Pi: unzip the new release and run `sudo ./install-pi.sh` again (data lives
in `/var/lib/track2-portfolio` and is kept).

**Never delete `data/`** when updating. Don't put this folder in OneDrive,
Dropbox or another synced folder: syncing has corrupted git and SQLite files.

## Steam, politely

Every Steam request goes through one seam (`core/http.py`) that:

1. refuses to send while Steam has asked us to wait (`core/backoff.py`:
   Retry-After honoured, 60 s .. 24 h; otherwise 5 min doubling to 2 h);
2. keeps to an hourly budget (`core/budget.py`: 80% of the lowest refused
   hour, between 30 and 150);
3. logs every request per source, family and hour, with latency
   (`core/request_log.py`), with URLs redacted (`core/redact.py`);
4. honours a marketplace's documented window (`core/ratelimit.py`: Skinport
   8 requests per 5 minutes) across restarts;
5. sends nothing to Steam in **Steam-off** (`core/fetch_mode.py`): automatic
   while Steam asks for a wait of an hour or more; **Conserve** holds the
   spare-budget jobs after a wait or when the hour's budget runs low. Settings
   can override the mode.

**Settings → Fetch status** shows each source's requests, 429s, waits and
why, budget left, ETA, latency, and the last error with what to do. The chip
in the top bar summarises it.

## Costs from your Steam Market history

After sign-in the app reads your Market history by itself: the newest pages
once a day, and the older history once, paced (at most 10 pages an hour,
from spare Steam budget only, never in Conserve or Steam-off). Settings →
Steam Market history has the switch to turn the older read off, and Stop /
Continue. Each purchase costs the copy it bought (by asset id only), as
below. Sign-in cookies are renewed in the
background from the stored sign-in, every 30 minutes as needed.

## A cost on each copy (platform redesign, step 1, 20 Oct 2026)

Every copy carries its own cost and where it came from (`portfolio/copy_costs.py`, migration 28): a **recorded**
cost (its Token Redemption, its Steam Market purchase by asset id, its purchase on a marketplace you trade on, or the
sum of an opening's or trade-up's parts when every part has one), **yours** (typed, your 5 Aug workbook's, a CSV you
applied), or an **estimate** (today's price). A holding's cost is the average of its counted copies' costs, and
paid and profit count only the copies that have one; a copy with **no cost yet** is in the value, never in the profit.

- A recorded cost fills a copy with no cost, or only an estimate, by itself. It never replaces yours, except when
  yours is that exact cost rounded to the penny (workbook £0.01, Token £0.0075); otherwise it is kept **beside**
  yours, and the item window will offer "Use exact costs".
- Typing an item's cost sets every copy, but asks first when some copies have a recorded cost; the recorded one is
  kept beside, to bring back. A CSV import sets only the copies with no recorded cost.
- A cost follows its copy: a Storage Units read's real copy takes the cost of the stand-in it replaces, a copy taken
  out of a unit takes the stored copy's. A copy that left keeps the cost it left with, so past sales keep their
  profit.
- Every change is logged with its Undo; a recorded cost you undo is never set again by itself (it stays beside).
  The migration gave each copy its holding's cost, so every total stayed the same. `/api/holding/copies?id=` lists
  a holding's copies with their costs, `/api/copy_cost` changes one (or every copy, or uses the recorded ones), and
  Export → copies.csv has one row per copy.

## Tokens

The **Tokens** tab reads, once a day per signed-in account, what you paid for
CS2 Major tokens (your Steam store purchase history) and what you redeemed
them for (the CS2 "Credits Audit" page), through the same polite fetch rules.
Each redeemed item's cost is exact (the rate you paid for that tournament's
tokens, less any refund) and goes on its copy by itself (a copy matched only by
name gets one of that item's copies with no recorded cost), as above.
The per-tournament table is a sanity check by name only.

## The Portfolio dashboard

The top of the Portfolio tab shows the total value (by the marketplace picked in its switch), what you would receive after Skinport's
fees, and the P/L after fees on everything that has both a price and a cost. **Where your money is** shows your
categories as one strip (width = share of value; switch to colour by return), chips to filter by category, and a
scrolling **Best / Worst returns** list, all valued by the same marketplace. Best and Worst leave out buys that cost under
£1 (a % off pennies swings wildly); the **Under £1** tab beside them lists exactly those, with their returns. Below it, every holding with its value,
value after fees, cost (an estimate is labelled) and P/L after fees.

**Holdings rows** (v1.4): each item leads with its price on the chosen marketplace (after fees beside it), its
float (the wear value Steam's inventory gives; where it gives none, the wear name and "float not available"), its
date of purchase (marketplace, Steam Market, or when a copy with a confirmed origin arrived), cost and P/L, and a
small line of its price over the last 7, 30 or 90 days (one toggle for the list; green up, red down, with the %
change; "no history yet" when nothing is stored). Category, copies, account and origin are on one quiet line;
everything else (price basis, fee, bought on, asset ids, flags, type) is under **More details**, grouped Value /
Origin & purchase / Flags & checks / Technical. **Sort** by value (default), price, P/L, % change, purchase date,
float or name; the choice and the toggle are remembered in this browser. The lines come from one request
(`/api/history/sparklines`) of prices already stored: nothing new is fetched. On a phone the same order, as cards.

**Search** (v1.2): the box above the holdings finds items by name, skin, wear or
category (case and accents don't matter, every word must match: "ak redline"),
together with the account and category filters. The same search term also
filters the Unboxings lists and every list on the Changes tab. A search never
hides anything quietly: the box says "3 of 40 match" with a Clear link, and a
Changes group thinned by the search says so (its "all" button still answers
every item in the group).

**Unboxings** (the switch beside Holdings): every case, capsule or terminal you opened, with three ribbons: what
you spent on cases and keys, the P/L of the unboxed items after the chosen marketplace's fees, and what they are
worth now. The unboxed item's cost is **proposed** as case + key (Apply / Dismiss / Undo), only from what you
actually paid: a Steam Market purchase, tokens, or a cost on the case or key. Never from market prices. A part with
no recorded cost (a key bought from the Steam store is not in Market history) proposes nothing; it is shown as
"cost unknown", counted as such in the ribbons, flagged, and you can type its cost right there. A terminal or
capsule opened with no key listed by Steam needs no key.

## Changes: your history (20 Oct 2026; platform redesign, step 4)

**Changes** is your accounts' history and nothing else: two tabs, **Timeline** and **Graphs**, no badge, no
questions (the owner's Q5/Q11). The Timeline lists every Steam Market purchase and sale, trade, trade offer (with its
state), case opened, trade-up, drop, token and Storage Units read, newest first and grouped by day, with item photos
and the money in (green) or out (red). Filter by kind, account, marketplace, period, category (Knives & Gloves,
Skins, Stickers, Charms, Cases & Capsules, Other), in or out, "with a price only", and a trade offer's state; or
search an item. **Graphs** shows money in and out and profit from sales per month (each sale less the item's
recorded cost; a sale of an item with no cost is left out and counted), the portfolio's value and the most traded
items. Watched accounts never appear here: they are never Portfolio accounts.

Tap an event for its window (`GET /api/timeline/event`):

- what was **paid or received** (the event's own figure);
- each item's **price that day** (Q13): the recorded daily price on the event's day, else the nearest earlier day
  within a week (its day named), your primary marketplace's first, another one's named; older or none: "Price that
  day: not recorded". **Today's** price (its best place to sell) is apart from it and always labelled "Today ·
  estimate"; a historical price is never shown as today's;
- **each copy** it moved, by asset id (the event's own record, or Steam's history matched to the inventory reads):
  category, wear, float, Pattern, stickers and charms (`holding_assets.applied`), its cost and where it is now, with
  **Open in Portfolio** (its item window) and **Show in Inventory**;
- **what the Portfolio did** about each copy: "Answered automatically" (or "Your answer") with **Undo**; once undone,
  the answers to choose (Sold, with a price unless Steam's or a marketplace's payout is known, or "Sold on CSFloat"
  for a CSFloat account, its fee taken off; Traded; Used; Used in a trade-up; Left, reason unknown; for a copy not
  in your 5 Aug workbook, Keep or Not mine). A copy a Storage Units read settled is undone with that read, in
  Inventory.

It is built from what is already stored (`portfolio/timeline.py`, table `timeline`), rebuilt in place when a source
changes (an event keeps its id, so links to it stay valid): Steam Market purchases and sales, Steam's inventory
history, Web API trades it lacks, trade offers, Skinport / DMarket / Waxpeer buys and sells (once their keys are
saved), tokens, applied Storage Units reads and copies that left with no explanation. Nothing is sent to build it.

**Answered by themselves** (`portfolio/auto_answers.py`; on for good since step 1): a copy not in your 5 Aug
workbook counts; a sale is recorded at Steam's or the marketplace's payout (with no price: traded); a trade-up input
or used item leaves at its own cost; a copy that left with no explanation shows as "left, reason unknown". Each
answer made by itself is marked (`evidence.auto`; migration 29 marked the ones made before step 4), and an answer you
undo is never given again by itself. A **CSFloat sales CSV** (Portfolio -> CSV) records the sale on a copy traded
away from a CSFloat account, also one already answered "traded" by itself; each sale is undone in its event.

The price **flags** moved to **Portfolio Settings -> Data checks -> Checks** (below); Storage Units reads
and their Undo are in Inventory (step 2); "How you got them" and No cost yet are on the Portfolio (step 3). The
answers' own code (`portfolio/confirmations.py`, `/api/confirmations/*`, `/api/needs`) stays: the automatic answers
and the event window use it.

## What left, what arrived (the answers underneath)

From the second complete inventory read on, every copy that left or arrived is recorded (`inventory_changes`), with
what explains it: a Steam Market sale (Steam's payout), Steam's own inventory history (traded, trade-up, moved to a
Storage Unit), or nothing. What Steam's history says went into or came out of a Storage Unit is information and
never counted by inference: your next Storage Units read counts each copy where it is. Each kind is answered by
itself as above; before step 4 these were the Changes tabs below, kept here for what each answer means.

Until step 4 the Changes area had these tabs:

- **Needs you**: the groups above, and **trade-up results**: what came out of a trade-up gets the summed cost of
  the items Steam says went in **proposed** (Apply / Dismiss / Undo). If any input has no cost, nothing is proposed
  and a flag says which input.
- **Used items**: copies Steam's history says were used (a case or capsule opened, and the key; a sticker applied;
  an item used up). Approve one or all (it leaves at its own cost) or Deny one or all (it is asked again under
  "Left with no explanation"). Every answer can be undone.
- **Flags** (since step 4: Settings -> Data checks -> **Checks**): nothing is dropped or hidden. A figure that may be wrong (a price 10x the same marketplace's 30-day
  median, or 3x when a median is from only 1-2 sales (only sale medians carry a sale count; asks keep 10x), an
  unboxing part with no recorded cost, a price of £0, a cost of £0, copies only partly costed by Market purchases, a trade-up without a full
  cost, a sale or a Steam history line that no inventory read matched) stays in use and is listed here with the
  reason. Type the right figure or dismiss the flag; both can be undone. Flagged rows on the Portfolio say
  "check price" / "check cost".
- **Where from?** (v1.3.0, "Where did this come from?"): every copy that ARRIVED, with its origin worked out from
  stored rows only (`portfolio/origins.py`, `GET/POST /api/origins`, no request): token redemption, Steam Market
  purchase (both by asset id), a marketplace purchase (by asset id, or one you picked), unboxed (case / capsule /
  terminal / souvenir package, from the container's name), trade-up, a marketplace purchase of the same item from
  up to 8 days before the copy was first seen (listed for you to pick, closest first; several = flagged, never
  picked for you), trade (Steam's history or trade history), drop, other; nothing = "Unknown", asked. Confirm one,
  "Confirm all detected" (never the unknown or suggested ones), or pick another origin; Undo. Stored on the copy
  (`holding_assets.came_from`, migration 19: one per copy), shown as a tag on the holding, searchable, CSV column
  "Came from".
  v1.3.1 (owner): before that suggestion, a purchase is LINKED from stored rows: a Waxpeer purchase whose
  `trade_id` is the Steam trade (your Steam Web API key) and whose `item_id` went in on it is **linked by trade
  ID** (certain, Confirm all takes it); a Skinport / DMarket asset id matched to the copy (via Steam's
  `assets_received` -> `new_assetid`, or the same id) is **linked by item ID** (strong, one tap each, not in
  Confirm all). A copy received in a Steam trade soon after the purchase ranks first among suggestions.
  v1.3.2 (owner): a marketplace's item ID becomes **verified** automatically once Steam's trade history shows one
  of its purchase ids arriving as the copy it is matched to (row and date kept; Settings -> Marketplaces shows it,
  with "Don't trust item ID" / Undo); its item-ID links then join Confirm all. A row whose lineage points to a
  different copy un-verifies it and is flagged. The Steam-trade window is learned per marketplace from your
  confirmed links (3 or more; 10th-90th percentile, widened, within 1 h before .. 8 days after), recomputed when
  Where from? is opened, with an override and Reset in Settings. v1.4: after a contradiction it takes two
  independent proofs to be verified again (automatic), and the window always also covers 0 .. +1 h after the
  purchase. Stored rows only. DMarket
  purchases marked `reverted` are never suggested; they are listed under "Reverted purchases" and flagged.
- **History**: every copy that left or arrived, and below it one collapsed **Older sales (N)** list: Market
  sales from before your first inventory read (no read saw those copies), 50 at a time. Worked out from the
  history already read; it sends nothing to Steam.

## One Copy, counted once (20 Oct 2026)

owner asked that no item is ever counted twice and that everything Steam shows is picked up by itself
(`portfolio/copy_guard.py`). A Copy is one asset id on one account (the database's own key); checked on 20 Oct:
no asset id counted twice or on two accounts, no float + Pattern twice, no Storage Unit counted above what Steam
says.

- **Taken out of a Storage Unit**: the item gets a new asset id in the inventory and counts at once, while the
  stored Copy the last read saw would still count until the next Storage Units read. Each refresh now retires that
  stored Copy when it is certainly the same item: the same float and Pattern, or Steam's history saying "Retrieved
  from Storage Unit" for it. Its cost follows it, and its event (Changes -> Timeline) shows "Taken out of a Storage
  Unit" with Undo (an undone one is never settled again by itself).
- **The standing check** (Settings -> Data checks -> Checks, kind "Copies that may be counted twice", after every
  scan): the same float and Pattern counted twice; a Storage Unit with more counted copies than Steam says; a new
  copy with a stored one of the same item still counting and nothing to say where it came from (likely taken out,
  not proven: never guessed; your next Storage Units read settles it).
- **Nothing hidden**: the copies hidden on 9 Oct (Phase 7c, "baseline": in Steam then, not in the 5 Aug workbook)
  count once (the marketable ones; a medal, a coin or a default weapon has no price), each an answered Keep marked
  automatic, with their recorded costs where any are stored, else No cost yet. `POST /api/copies/hidden
  {"action": "undo"}` hides them again, whole. A copy the workbook does not cover is never hidden again: it is asked
  and answered Keep by itself.

## Storage Units, read through CS2 (full build, 19 Oct 2026)

Steam's web inventory never lists what is inside a Storage Unit, so the Pi reads them through CS2's Game
Coordinator, as a Steam client: Portfolio Settings → Steam accounts → **Sign in for Storage Units** (a QR code
approved in the Steam app; the sign-in is kept in `secrets/steam_client_auth.json` and goes to the reader on stdin
only), then **Read Storage Units** in the Inventory tab, beside the account (since the platform redesign's step 2),
whenever you like (a button: nothing reads them by itself). The reader
(`gc/read_storage.js`, Node + steam-user + globaloffensive, installed with `npm ci --ignore-scripts`) signs in
invisible, opens CS2 for about a minute and only reads. It never kicks a running game: close CS2 first.

A read is applied only when every unit loaded completely and the main inventory it read matches Steam's own list
copy for copy (asset id and name). Items the game keeps itself and Steam doesn't list (unclaimed weekly drops,
pets) are left out of that check. A blocked read names the first copy that didn't match, with both names. A copy an
earlier read named wrongly takes its right name at the next read. Then every copy in a unit is counted in its unit with its float and pattern, the
5 Aug workbook's stored copies on that account stop counting (each one a real copy replaces is linked to it), and an
item the account never held gets a holding at today's price, marked as an estimate. Inventory → the account's
Storage Units → Past reads lists each read with what it counted and one **Undo** (newest first). The read also keeps
the stickers, charms and name tag it saw on each copy (`holding_assets.applied`; the web read keeps them too). A copy missing from its unit at a later read counts as
taken out when it is back in the inventory, otherwise it stops counting. An account you have not read yet keeps its
5 Aug workbook copies ("from your 5 Aug workbook: not read yet" on Home).

## Costs from your trades

A copy's cost comes from a purchase on a marketplace you trade on (matched by asset id, or by name and day when
exactly one copy of the item showed up that day), else from a Steam Market purchase, on each copy (above): a blank
or estimated cost is filled by itself, with Undo; one you have (typed, or your 5 Aug workbook's) keeps it, the
purchase shown beside. A new account's copies start at today's GBP price, as an estimate, until their trades
replace it. CSFloat publishes no trades endpoint, and no documented history carries a float or a pattern, so neither
is used.

## Trade offer alerts and tradable dates

Every 2 minutes the Pi asks Steam's documented `IEconService/GetTradeOffers` for each account's offers (with your
Steam Web API key for the account it belongs to, or the account's web sign-in while "Read my signed-in Steam pages by
themselves" is on; **Check now** always may). The checks use the Web API's own documented limit (100,000 calls a
day; the Pi keeps itself to 600 an hour), not the hourly Steam budget, so price reads keep all of it. A new offer, or
one accepted, declined, countered or expired, pops up
with both sides priced and **Open trade on Steam**; copies coming out of escrow or trade protection say "tradable
now", one alert a day. Read-only: nothing here accepts, declines or sends an offer.

## Snipes

The Snipes tab keeps the listings you are waiting for: an item with a float window, Pattern Archive tiers or typed
patterns (or Doppler phases), a price range and a "good buy" price. The Pi checks CSFloat's documented listings
search in the background (the item, its float window and price range; about 3 checks a minute, since Snipes take at
most half of CSFloat's own limit of one request per 10 s, so every 10 minutes holds for about 30 Snipes), matches
patterns and phases itself, and a good buy pops up with **Open listing**. The editor can ask CSFloat for listings near
your float to suggest the good-buy price. Home can show "Snipes: good buys now" (Customise Home).

## Inventory: your accounts and the ones you watch (platform redesign, step 2, 20 Oct 2026)

The picker at the top of Inventory lists your accounts (from the Portfolio, the same on every device), then the
accounts you **watch** (eye), then **Watch or look up**.

- **Your account** shows what the Portfolio stored (`/api/inventory/view`, `portfolio/inventory_view.py`): its last
  inventory read and every copy its Storage Units read found, each with its unit, and with its state and its own cost
  in the Portfolio. Nothing is read from Steam to show it; **Refresh** asks the Portfolio for a new read. Copies with
  nothing of their own (no float, Pattern or stickers) in one unit at one cost are one tile with their count (a unit
  of cases would otherwise be hundreds of the same tile); **Where** shows the inventory or the Storage Units only.
  Beside it: the units, **Read Storage Units** with its progress, and the past reads with Undo.
- **A watched account** (`/api/watched`, `steam/watched.py`, table `watched_accounts`: name and SteamID, at most 20,
  never one of yours) is read from Steam's public inventory, cached as ever. It is never part of your Portfolio: no
  marks, costs or Storage Units, never in Worth, Changes or Tokens. Rename it or stop watching it from its header;
  signing it in makes it yours. A private, empty or busy inventory says so in words.
- **Just look** shows any public inventory (a profile link, a SteamID64 or a vanity name) once, read again after 10
  minutes, with links to their Steam profile and inventory, and keeps nothing.

"Add public account" is gone: someone else's account is watched, never added. The cash-out totals count each copy
(they counted each item name once), and each inventory gets its own (they kept the first one's). Pending friend
requests are not shown: Steam's documented Web API has no way to read them.

## How you got them, No cost yet (platform redesign, step 3, 20 Oct 2026)

Portfolio → **How you got them** (it replaced the Unboxings page; an old link or saved tab to it lands here) puts
every copy you hold in one group by its Origin (`portfolio/how_got.py`, `/api/how_got`): the one you confirmed, else
its asset id (a Token Redemption, a Steam Market or marketplace purchase), else its recorded cost (an opening's or a
trade-up's sum), else Steam's history of its arrival (opened, crafted, traded, dropped), else **Not recorded** (your
5 Aug workbook's, found by a Storage Units read, or already there at the first read). Unboxed is split by what was
opened. Each group has the six ribbons below, valued at your **primary marketplace** (`markets.primary`: Skinport
until you choose another in Settings; Worth stays each item's best place to sell), and the groups add up to the
Portfolio: every copy once, an unknown cost counted, never dropped. Under them, **Every opening, trade-up and
token** is the old Unboxings tab, every one, also what you no longer hold.

**No cost yet** sits folded at the bottom of Holdings, only when a counted copy has no cost, and is counted nowhere
(no badge, no Home line, not a Changes group) until you open it (`/api/no_cost`): type what each cost (only the copies
with none take it), use today's price as an estimate, or leave it blank. A holding's row says what its copies cost by
where from ("2 Token @ £0.0075 · 3 Steam Market @ £1.00"), and its item window lists each copy with its cost, to change
one, set them all (asked first over a recorded cost) or **Use exact costs** (the recorded ones kept beside yours).

## Getting started, Settings, Tokens (platform redesign, step 5, 20 Oct 2026)

**No account yet:** Home, Portfolio, Changes and Tokens show one **Connect your Steam account** card and no figures
(`/api/summary` says `connected: false`). Settings opens on **Getting started** (`portfolio/setup.py`, `/api/setup`):
sign in with Steam (QR) → a marketplace key (Skip: prices need none) → your primary marketplace (Keep, or choose
another) → after an account's first inventory read, **its Storage Units** (sign in as a Steam client, then read them
in Inventory; "Not now" hides the offer for that account). It is worked out from what is stored, never a "finished"
flag, so an account added later is offered only what it still needs, and the card is gone once everything is done.

**Settings** puts Steam accounts first, then **Marketplaces**: the **primary marketplace** picker at the top (only a
ticked marketplace that prices items; Steam credit can't be one), the primary one listed first, each key as "Key
saved ··ab12" (the last 4 characters of its first part, worked out on the Pi; the key itself never reaches a page, a
log line or the DB), and **Test key** where the marketplace documents a key check (`whoami`), else "saved, not
tested". A refused key is marked on its own marketplace only and deleted from nothing. The other cards follow,
unchanged.

**Removed accounts** (Settings → Remove) keep their holdings stored but count nowhere: Portfolio, Home, Tokens,
progress (`holdings.ACTIVE`). Signing the account in again brings them back.

**Tokens** is valued at your primary marketplace (so is the chart line while the total is "each best marketplace").
Your items come first, then the purchases, the cost proposals and the accounts' read state (folded). Each item says
its Token cost and the cost each (or "no rate yet" with its Tokens) and opens its holding ("Open in Portfolio").

## Your primary marketplace everywhere, the marketplace logos, the item chart (21 Oct 2026)

**Every figure is on your primary marketplace** (Settings → Marketplaces, default Skinport): Home's portfolio card,
the Portfolio's big number, its rows, profit, the chart line, the movers, Tokens and the Inventory's tile prices
(`dashboard.view_default()`; `/api/portfolio` and `/api/summary` with no `source`). An item the primary has no price
for is **unpriced**: it is left out of the totals and never filled from another marketplace; the totals say how many
are priced ("prices 559 of 690"). Each item's best place to sell is still one `source=best` away (the old default).

**The marketplace logos** (`portfolio/market_strip.py`, `web/js/mkstrip.js`, `web/css/mkstrip.css`, also loaded by
the tracker page): a row of small logos (each marketplace's own, bundled in `marketplaces/logos/`, never fetched by
the app) sits on every Portfolio row, the Home card and each Inventory tile; the primary is first and ringed, a
marketplace with no price for that item is dimmed. Tapping one shows that ONE marketplace's price, after-fees figure
and P/L on that row only; tapping it again goes back. On Home the logos show the whole card on that marketplace and
offer **Make it my primary**; the Portfolio's big number has the same, asking first. The switch beside Sort turns the
row logos off (kept per device).

- `GET /api/market_strip?steamid=`: `{sources, currency, rows: {source: {holding_id: [price, net_each, net_total,
  pl, pct]}}}` for every ticked marketplace but the primary, each from that marketplace's own `dashboard.view()`
  (so a row on Waxpeer equals the Portfolio on Waxpeer); kept a minute, dropped by any change you make.
- `POST /api/market_strip/names {names}`: `{name: {source: [price, net]}}`, for the Inventory (items need not be
  held).
- `GET /api/summary?source=`: Home's card on one ticked marketplace (records no look); `markets` lists the logos.

**The item chart** (`GET /api/item_chart?holding=|name=&source=&range=`) shows one marketplace at a time, the primary
first, in the Portfolio's item window, the Inventory's inspect window and the price history window: the latest price
and its after-fees figure, the change over the range (£ and %), the high and low, what you paid each (a dashed line),
your buys (dots) and sales (crosses) from the Timeline, one mark a day. A day with no price is not a point: the line
has a gap with a faint dotted bridge, and reading that day says "not recorded". 7D, 1M, 3M, 1Y, All; the logos
switch the marketplace; "Show every day as a table" lists each price with its after-fees figure. Stored reads only.

Tests: `tools/test_market_strip.py` (figures, coverage, the badges against each marketplace's own view, by name,
the chart's points, change, marks; nothing sent) and `tools/test_mkstrip_ui.py` (a browser: rows, item window,
Home, Inventory, the hero's Make primary, 360/390 px, 44 px targets).

## Colour schemes, chosen per browser (21 Oct 2026, branch platform-8)

- **Settings (the gear) → Colours:** Original (app.css's own colours, the default), Graphite & Teal, Midnight & Amber and
  Slate & Indigo, each with a dark and a light version (the Theme switch beside it). They're the three palettes from
  the redesign canvas (`.scratch/ui-redesign-2`, ticket 01), and owner asked for all three to be selectable.
- **Kept in the viewer's browser, never on the Pi:** `localStorage` `cs2t_palette`. The head script of
  `web/vendor/ui-new.html` sets `<html data-palette>` before first paint, next to `cs2t_theme`. A junk value is
  ignored; another tab of the same browser follows a change (`storage` event).
- **One file, both pages:** `web/vendor/palettes.css` sets the tracker's tokens (`--s0..s4`, `--line`, `--t0..t3`,
  `--acc*`, `--up`/`--down`, `--ring`) per scheme and mode, then points the framed Portfolio's own names (`--bg0..`,
  `--text0..`, `--accent`) at them. It loads after `embed-new.css`, so it wins over those fixed values.
  - The frame gets `&palette=` in its address (`portfolio/web/index.html`), and `pfSyncTheme` keeps it in step when
    the scheme changes while the frame is open.
  - The accent tints written as fixed amber in `app.css` (hover fills, selection, glows) became
    `color-mix(… var(--acc) …)`, so they follow the scheme.
- **Tests:** `tools/test_palettes.py`:
  - text, accent and up/down contrast for every scheme and mode, read from the CSS itself;
  - in Chromium: pick, repaint, the marked button, stored only in the browser (no request), a reload, Light, the
    frame following (also while open), back to Original, junk values;
  - at 360 px: 44 px buttons and no sideways scroll.

## Five fixes after the logos went live (21 Oct 2026, branch platform-7)

- **Inventory: one small column per marketplace.** The cash-out cards ("Cash out on Skinport", "Sell on Steam") became
  a row of small columns, one per ticked marketplace (`/api/cashout`'s `markets`), each with its logo, what the
  copies would pay there after its fee, how many copies it prices, and cash or Steam wallet credit; your primary is
  first and marked, then the biggest; Steam keeps its estimate for copies with no recorded Steam price; "Best of all"
  (each copy at its own best place) is last.
- **The Portfolio chart's logos only look.** Above "Value over time", the logos show the line and what everything is
  worth on ONE other marketplace now (`/api/summary?source=&points=1`), with how many holdings it prices. They never
  ask to change your primary; the big number's logos still do that.
- **Changes is called Historic Purchases** (the tab, the page title and the text that points at it; the route and
  ids stay `changes`).
- **A stack shows what one copy is worth**: every Portfolio row and Bulk row of more than one copy says "£x each ·
  paid £y" under its total.
- **Identical copies are one row in the item window**: copies on the same account with the same cost, source and
  place, and no float or Pattern of their own, are one row ("10 × £0.03 Token, in a Storage Unit") whose "Change
  all 10" sets them together in one change (`POST /api/copy_cost {action: 'copies', copies: [{steamid, asset_id}]}`,
  `copy_costs.set_copies`, one Undo). After a cost change the window's Paid, Profit and the chart's paid line follow.
- **One odd price can't throw off a day's figure** (`pricing._hold_odd`, inside `value_of`): a marketplace's latest
  read more than 4x above or below its own median of the week before (same series), that no other marketplace's
  fresh price backs within 40%, is held back. The item is valued at that week's median, the hero's ⓘ counts them
  and the item window names the odd read. Seen live: Waxpeer's four listings of a £0.02 sticker, the cheapest
  £24.29. The flag scan and best-price ranking still see raw reads (`corrected=False`).

Tests: `tools/test_price_guard.py`, the group case in `tools/test_copy_costs.py`, and `tools/test_mkstrip_ui.py`
(the columns, the chart's logos, the rename, "each", the grouped copies, 360/390 px).

## Unboxings, trade-ups and tokens (v1.1)

Portfolio → How you got them → **Every opening, trade-up and token** has six tabs, each with its own
data and the same six ribbons (total spent, number opened, average cost each,
value now, P/L after the chosen marketplace's fees, ROI %):
**Cases & Capsules** (one summary, filter All / Cases / Capsules),
**Terminals**, **Souvenir packages**, **Other unboxables** (anything else
opened), **Trade-ups** and **Tokens** (every redemption: item, type, tokens,
£ cost, value now, P/L). The container's kind comes from the name in Steam's
history (`portfolio/containers.py`, a tested table). Costs are recorded costs
only (Market purchases, tokens, a cost you typed or applied); an unknown cost is
listed and counted, never dropped or guessed. `GET /api/unboxings?tab=&kind=`,
`/api/tradeups`, `/api/tokens/tab`.

**Per copy (platform step 1):** the unboxed or trade-up item's cost (the sum of
its parts, each with a recorded cost, never an estimate) goes on its own copy by
itself; a holding with other copies simply averages them, so there is no
`average_cost` flag any more.

**Marketplace labels:** every value, chart, tooltip and caption names the
marketplace that priced it ("Skinport · 7-day sale median"); only the
marketplaces in the switch (confirmed manifests) are used.

**Daily exchange rates:** every rate already fetched (once a base per 6 h) is
also kept under its own ECB day (`fx_daily`). Charts convert each day at that
day's rate (or the last working day's, up to 4 days back), else at today's rate
and say so. No extra requests; nothing is backfilled.

## Price history, charts and CSV

Every price read is kept. Each day's reads are summed up per item and marketplace (open, close, low, high, median,
how many reads); reads older than 30 days are folded into that daily summary only after it counts them, and the
newest read of every price is always kept. **Portfolio value over time** sits under the hero, and clicking a
holding opens its price chart; both have 7 days / 30 days / 90 days / 1 year / All and show pounds. The portfolio
chart uses the marketplace picked in the switch (Steam's lifetime series when Steam is picked). The item chart (v1.2)
draws **one line per price source** with a legend, each its own colour; hovering a day lists every source's price
that day by name, and "Show these prices as a table" gives the same numbers as text. Steam's lines go back to the
item's release (its price history, read once per held item with your Steam sign-in, then only new days); DMarket's
go back up to 12 months (its last sales, with your DMarket key); every other source grows a day at a time, as its
prices are saved daily. With a paid **SteamApis** key (optional, Settings → Marketplaces) a "Buff163 (via
SteamApis)" line is added. A line that can't be put in pounds (no exchange rate yet) is listed under the chart with
why. The chart's prices are shown: dollar prices converted at the stored rate, its date under the chart. A price that was
flagged stays in the line, ringed, and the tooltip says why.

The **CSV** button on the Portfolio opens exports (holdings with costs, values, after fees, P/L and flags; price
history; your Changes answers; unboxings), as UTF-8 that Excel opens with £ signs, with cells that start like a
formula made harmless. **Import costs** takes a CSV of `Item, Account, Cost per copy, Currency` (account may be
blank when one account holds the item; blank currency = GBP). A preview lists every row: will be proposed, check
(looks wrong, e.g. £0 or 10x today's value), same cost, or can't use, with the reason. Proposing makes proposals
only: Apply, Dismiss or Undo each one. The Holdings export reads back in.

## Marketplaces and prices

Each marketplace the app knows is a reviewed manifest in
`marketplaces/manifests/` (docs, auth, documented endpoints, limits, each with
its source URL). Today: **Skinport** (prices and sales history need no key),
**DMarket** (every request signed with your DMarket key pair, Ed25519; prices
in US dollars; after fees from the default fee DMarket's own API lists, read
with the prices) and **Waxpeer** (keyless prices in US dollars; the key goes in
the URL and is masked in every log; Waxpeer documents no rate limit, so the app
keeps to its own cautious 1 request per 10 s, labelled "not documented" in
Settings; after fees and P/L once you check your Waxpeer key in Settings, from
your account's own `sell_fees`, else value only) and **CSFloat** (v1.2: its
documented listings search with your CSFloat key, the lowest buy-now price of
each held item, in US dollars, read by itself a few items every 10 minutes,
each at most twice a day; CSFloat documents no rate limit, so the app keeps to
its own 1 request per 10 s, labelled "not documented"; after fees with
CSFloat's 2%). DMarket's last sales are read the same way, one held item at a
time, once a day. Every source's current price is saved once a day, so its line
on the charts keeps growing.
The Portfolio's marketplace switch picks which one values the whole page; it
offers only marketplaces that have prices (v1.2). The **Price sources** strip
under the total lists every source, Steam included, with its state: prices
(and when they were read), no key, waiting (until when, and why), not read yet,
or off, each with a plain fix ("Add a DMarket key in Settings.") and a Settings,
"Fetch now" or "Turn back on" button. Building the strip sends nothing.

**Steam Market as a price source** (v1.2, carefully). Steam publishes no price
API, so this uses two JSON endpoints Steam's own Market pages load, recorded
as "not officially documented" (`marketplaces/manifests/steam.json`):
`priceoverview` (lowest listing and median sale price, signed out) and
`pricehistory` (the daily series, only with your Steam sign-in). The app reads
only items you hold, by itself, at most 6 an hour and only from the hour's
spare Steam budget (what is left after Conserve's line and one Market history
pass); never from a button. Conserve and Steam-off hold it. Three refusals in a
row turn Steam prices off: the strip shows "off" with why and a "Turn back on"
button; they come back on by themselves 24 hours later. Price history reads
share the same 6 an hour. After fees uses Steam's own fee rule (5% + 10%). A price Steam writes
that the app can't read is not used, and is shown as the source's problem.

**Price on each marketplace** (v1.2): tap a holding and its window shows, above
the chart, its price on every source that has one (Steam included): the price,
which price it is and when it was read, the exchange rate for a dollar
marketplace, what you would get after that marketplace's fees, and the P/L on
the copies you hold. The best after-fees price is marked. Sources with no price
are listed underneath with why (no key, not read yet, off, or no price for this
item). Steam's row says "Steam wallet credit only (can't be withdrawn)" and is
never marked best: best is chosen among marketplaces that pay out cash. It uses stored prices only: opening it sends nothing.

Exchange rates come from Frankfurter (ECB's rate where ECB publishes it; no
key), at most one request a currency every 6 hours, with their own wait and
hourly budget in Fetch status. A dollar marketplace's values are converted to
pounds with the rate and its date shown on the hero, every row and the footer;
a rate more than 4 days old is still used, shown and flagged; with no rate,
values stay in dollars with no P/L. The same rates cost Steam Market purchases
made in other currencies (still proposals, the note gives the rate and date)
and place Skinport's 6% line (EUR 1,000) in pounds and dollars.
Marketplaces whose docs did not confirm what the app needs are listed in
Settings as "not supported yet" (`docs/marketplaces-research.md` says why). Skinport requires Brotli, so install it once: `pip install brotli`
(Pi: `sudo apt install python3-brotli`); without it the app sends nothing to
Skinport and Fetch status says why.

Keys (Settings → Marketplaces): pick the marketplace, paste the key. Keys
live in `secrets/marketplace_keys.json`, are never shown again and never
logged. "Detect" only looks at a key's shape; a key is sent to one
marketplace, once, only when you confirm the check. A DMarket secret key
never leaves this PC: only signatures do.

### Your own trades (v1.2)

Settings → Marketplaces → **I trade here** (only after that marketplace's key
check passed): the app reads your own trades there once an hour, only what is
new: Skinport `/v1/account/transactions`, DMarket `user-offers/closed` and
`user-targets/closed` (signed), Waxpeer `POST /v1/my-history` (the path on the
endpoint itself; its docs' sidebar says `/v1/user/my-history`). None of them
documents a rate limit for these, so each has our own labelled pause.
Everything is matched by Steam asset id: a purchase tags the copy (shown on the
holding, searchable, in the CSV export) and proposes its cost (source `venue`);
a sale is proposed in Changes as "Sold on <marketplace>" with price and fee.
Nothing is applied without a tap; unmatched rows are listed and flagged.

**Suggested match: same item** (v1.2.1; v1.3.0: up to 8 days). Without a Steam
Web API key a bought copy usually arrives under a new asset id, so its purchase
matches nothing. Settings -> Marketplaces then lists it next to the held copies
of the same item the app first saw from the purchase's (UTC) day up to 8 days
after it (trade protection), closest first: Apply, Dismiss, Undo. Worked out
from what is already stored, when the card is opened: no request is sent.
Several candidate copies are all listed and flagged, never guessed. Applying one
takes the purchase off the "match no copy" list.

**Possible duplicates** (v1.3.0, Settings -> Data checks, `portfolio/dupes.py`,
`GET/POST /api/dupes`). One copy costed by more than one record (Steam Market,
marketplace, tokens, or the same purchase read twice), one purchase linked to
two copies, a purchase applied yet still unmatched, one sale counted twice (a
marketplace sale read twice, one Steam Market sale answered for two copies). Only
the first record stored is counted (so a duplicate arriving never changes a
total); the rest are left out of cost proposals, sales, Unboxings parts and the
exports (the Changes CSV has "Counted in totals") until you answer Keep / Merge /
Dismiss (Undo). The database also refuses one copy taking two applied purchase
suggestions (unique index). `tests/test_duplicates.py` sums every total with and
without duplicates seeded.

**Confirmed duplicates** (v1.3.1): in Possible duplicates each extra record (one
not counted) has **Mark as duplicate**; each group and the whole list have **Mark
all as duplicates**; Undo takes any back. Confirmed records move to the
**Confirmed duplicates** tab beside it (phone book on phones), read-only, with what
was detected, why, when and who confirmed it (`dupe_confirmed`, migration 20).
They are never counted (profit, totals, cost, sales, Unboxings, charts, exports'
totals); `GET /api/export/duplicates.csv` lists them, flagged "duplicate, not
counted". Keep / Merge / Dismiss still work for the records not confirmed.

**Phone book** (v1.3.0): below 600 px the unmatched trades, Where from? and
Possible duplicates lists are alphabetical with sticky letter headers, compact
cards that open on tap, and a letter index (`pbList` in `web/js/app.js`,
`phoneBook()` in `model.js`). The desktop keeps its table / rows.

CSFloat is manual: it doesn't publish your sales history. Copies traded away
from accounts marked as trading on CSFloat wait in Changes → "Sold on CSFloat?"
for a typed price (CSFloat's fee from `marketplaces/fees.py`) or a "sales" CSV
import (preview, then proposals). An optional Steam Web API key (off unless
pasted; `secrets/steam_web_api_key.json`; redacted in logs) reads Steam's
documented `IEconService/GetTradeHistory` for exact trade times and delivered
asset ids; its reply fields are not in Steam's docs, so the manifest marks them
`documented: false`.

## One look, step 1: the sidebar and the shared parts (21 Oct 2026, branch platform-9)

UI redesign 2 (`.scratch/ui-redesign-2/`, plan in `plan.md`) moves every page
onto one set of parts, one step and one deploy at a time. Step 1:

- **Sidebar.** Basic (Home, Inventory, Portfolio, Settings) first; the other
  11 pages under a folded Advanced with four small headings (Your history,
  Market, Opportunities, Research). Every page opens on a click. The pin
  beside an Advanced page adds it to Basic as a shortcut, between Portfolio
  and Settings. Folded/open and pins are kept in each browser
  (`localStorage cs2t_nav`); a browser that used the app before starts with
  Advanced open. Folded, the open page's own row still shows. Icons only
  (Collapse, or 641-860 px wide) Advanced is one ⋯ More icon that pops the
  list out. The number keys keep their pages (`KB_TAB_ORDER`).
  "Portfolio Settings" is called Settings; the gear's panel is "App settings"
  until step 3 merges the two.
- **Shared colours.** `web/vendor/tokens.css` holds every colour, shape and
  type token, dark and light, and is loaded by both front ends. The framed
  Portfolio no longer has its own copy of the colours: `kit.css` points its
  names (`--bg0`, `--text0`, `--accent` ...) at the shared ones, in every
  colour scheme.
- **Shared parts.** `web/vendor/kit.css` holds one version of each part from
  the page kit (`k-` classes: title bar, number cards, filter bar and chips,
  segmented switch, switch, tabs, list box with the 7-row scroll box, tiles,
  pills, notices, Connect card, side panel, buttons). Pages move onto them
  in steps 2 to 6.

Tests: `tools/test_sidebar.py` (the sidebar in a real browser), and
`tools/test_kit.py` (each part looks the same in both front ends, in all four
colour schemes, dark and light).

## One look, step 2: Home, Inventory, Portfolio and the item panel (21 Oct 2026, branch platform-9)

- **Home** has the shared title bar; Customise Home is its one action. Its
  own cards are unchanged (the Portfolio card already leads with the
  figures, so there is no separate row of number cards).
- **Inventory**: title + Refresh, four number cards (Items, Worth on the
  primary from the marketplace columns, Pattern hits, Notable floats; the
  last two filter the list), the marketplace columns, the filter bar, then
  the list. Views: Tiles, Cards and the new **Table** (`cs2t_inv_view`).
  Every view sits in the list box: exactly 7 table rows tall
  (`invSizeBox`, re-measured when rows resize), scrolling inside, headings
  staying put, a count under it; Tiles and Cards use the same height.
- **Portfolio**: every holding is in the same 7-row box (`pfSizeBox`); the
  old "first 20 + Show the other N" cap is gone.
- **Item panel**: the item window, the pattern window, Inventory's panel,
  price history and craft value all slide in from the right at full height
  (the whole screen on a phone). Escape closes only the top one; Back on a
  phone closes it (`K_PANELS` pushes one history entry per open panel and
  takes it back off when closed with ✕). The Portfolio's own item window
  (`#chModal`, charts.js) is the same panel inside the Portfolio's area,
  with the same closing rules.

Test: `tools/test_page_kit_basic.py`.

## One look, step 3: the one Settings page (21 Oct 2026, branch platform-9)

- The gear, the sidebar's Settings, the command palette and old links
  (`#pf_settings`) open one page (`#panel-settings`, tab `settings`); the
  gear's side panel and the sidebar's "App settings" are gone.
- Layout A: title + **Find a setting** (every setting on the page and the
  Portfolio's cards, names ranked first), a Getting started line while it is
  not done, four status cards (Steam accounts, Primary marketplace, Steam
  speed with this hour's requests, Last backup / data checks), then a section
  list beside one section at a time (`setShow`; on a phone the list, then
  the section with "← Settings"). Last section kept per browser
  (`cs2t_set_sec`).
- Sections: Getting started (until done), Steam accounts, Marketplaces, Look
  & sidebar, Updates & Steam speed, Backups & checks, Help & diagnostics. The
  app's own settings moved in unchanged (same ids, same saving); the
  Portfolio's cards show below, in `#setFrame` at `#settings/<section>`
  (app.js, data-sec in index.html, embed-new.css), sized to their content; a
  window it opens (Steam sign-in) takes the whole screen.
- One **Steam speed**: the Portfolio's own fetch-mode and budget controls are
  gone (Request speed already set both through `pf_bridge`).
- **Matching** your marketplace trades to copies is the "To match" card on
  Historic Purchases (`#matchCard`); the **Steam Web API key** sits under
  Steam accounts; marketplaces not supported yet fold under More options.
- Only per-browser settings carry a THIS BROWSER tag (Theme, Colours, the
  sidebar's pins and Advanced, Reset this browser).
- Home gained its four number cards (Worth, Paid, Profit, Items; owner,
  21 Oct 2026), and Portfolio rows are compact inside the box (logos on the
  item's line; 7 rows about 480 px).

Test: `tools/test_settings_page.py`.

## One look, step 4: first run (22 Oct 2026, branch platform-9)

- **The guide** (`#frGuide`, ui-new.html "FIRST RUN"): while no Steam account
  is stored and nothing is watched (`/api/setup` connected, `/api/watched`),
  a short guide sits over the app: Welcome with "Show money in" (the
  all-devices currency) → 1 Add your Steam account (the Portfolio's QR
  sign-in, drawn in the tracker with `/pf/vendor/qrcode.js`, or watch a
  public profile: the Inventory's watch list) → 2 Where would you sell?
  (the ticked marketplaces that price items, not Steam; each with the
  inventory's worth from `/api/summary?source=`; the choice saved with
  `/api/markets/primary`) → 3 Ready (items read, the worth, and the optional
  Storage Units, keys and colours). "Look around first", ✕ or Escape close it
  for this visit only (sessionStorage `cs2t_fr_closed`); pages don't change
  under it.
- **The first read starts at once** after a sign-in (`/api/inventory/sync`,
  the same request as "Read inventories now"); a bar over every page says so
  until it ends.
- **One Connect card** (kit.css `.k-empty`) on Home, Inventory and the
  Portfolio's pages; its button opens the guide at step 1 (the Portfolio on
  its own opens the Steam sign-in instead). Inventory keeps "look at any
  public inventory" under it.
- **The keys window no longer opens by itself**; its "Windows user" wording
  now says keys are saved encrypted on this computer.
- **Home's set-up banner**: the optional steps left (marketplace keys, the
  primary, Storage Units) with Finish setting up and Hide; hidden for the
  whole app (`setup.banner_hidden`, `POST /api/setup/banner`).

Test: `tools/test_first_run.py`.

## One look, step 5: the market pages (22 Oct 2026, branch platform-9)

Compare, Most Traded, Movers, Signals, Price Gaps, Unboxing Value and Snipes
(tracker page, ui-new.html) are built from the shared parts (kit.css): the
title bar with the page's actions, a filter bar (a swipe bar on a phone),
number cards (`kCell`), then one list (`.k-list`, a `.k-table`). Where the
filters change the figures (period, how unusual, marketplace) they come
before the cards. Nothing they fetch or calculate changed.

- **Tabs where a page had several lists**: Movers is Gainers | Losers;
  Price Gaps is Real cash | Steam credit only | Every marketplace |
  Underpriced on Skinport | Check the data (each list still arrives on its
  own request); Snipes is All | Good buys now | Paused. Each tab shows its
  count. Until you pick a tab, Movers and Price Gaps open on the first list
  that has something in it (never on "Check the data").
- **New number cards**: Signals (items tracked, days recorded, notable now,
  most common signal) and Snipes (Snipes, good buys now, how often each is
  checked, paused), from what the page already loaded.
- **Rows open the item panel** (`openHistory`, the price-history panel)
  instead of opening Steam and CSFloat in two new tabs. The panel now carries
  those two links (`#hpLinks`); rows keep their own marketplace links (Most
  Traded: Steam, Skinport, CSFloat; Price Gaps: Steam, Skinport, or the
  listing). Unboxing Value's table rows open the panel for a container you can
  buy, csroi.com otherwise (with a csroi.com link in every row); its Cards and
  Inventory views still open csroi.com.
- **Movers on a phone**: each row is two lines (name and change, then
  was / now and Skinport) instead of six squeezed columns.

Test: `tools/test_page_kit_market.py`.

## One look, step 6: the last pages, and the tidy-up (22 Oct 2026, branch platform-9)

- **Historic Purchases** (the Portfolio app, `changes.js`): the shared title
  bar with Read inventories now; four number cards (Events, Bought, Sold, To
  match) from the history's own counts (`/api/timeline?limit=1` facets) and
  `/api/venues`; then one list with **Timeline | Graphs | To match** as tabs.
  The Timeline's filters are the shared filter bar (search, menus, the kinds
  as chips); Graphs' totals are number cards. **To match** is the matching
  that moved here from Settings in step 3 (`#matchCard`, filled by
  `renderMarketplacesCard`); its count is on the tab and the card, and the
  card opens it. It loads its own lists now: before, they only filled if
  Settings had been opened first. An event's window slides in from the right
  like the item panel.
- **Tokens**: four number cards (Paid for Tokens, Tokens redeemed, Cost of
  what you redeemed, Still held with its P/L) and one line with the rest
  (Tokens left per account, unpaid tokens, what is held and proven, the
  marketplace it is valued on); then one list whose tabs are the item kinds,
  **Purchases** (the rate you paid per tournament, then each purchase) and,
  while there are some, **Exact costs**. Accounts stays folded below.
- **Price History** (tracker): four number cards from what is stored
  (`history_counts()`: items with Steam history, Steam prices stored and
  since when, items on Skinport; and your recent look-ups), the filter bar,
  the recent look-ups as chips, one list; a row opens the item panel.
- **Patterns**: four number cards (Entries, With paint seeds, Needs seeds,
  Not seed-based) that set the Data filter; one filter bar (search, the
  categories as chips, Pattern type, tier or phase, Data, Cards | Showcase);
  the family chips; one list.
- **One switch**: every segmented switch is `.k-seg` and every tab row
  `.k-tabs` (Home's chart style and digest period, the item panel's range,
  the theme, Patterns' view, the Portfolio's chart range, All | Bulk,
  Holdings | How you got them, the Unboxings tabs). They say which one is on
  with `aria-pressed` / `aria-selected`. The old `.vol-toggle`, `.seg`,
  `.seg-toggle` and `.pu-seg` are gone, and so are the old category pills.
- **One dialog**: the Portfolio app's popups (the sign-in QR, the item and
  event windows) are kit.css `.k-dialog` (`.k-side` slides in from the
  right), so `.modal` now means only the tracker's own. The Portfolio's
  titles are the shared `.k-title`; its pages load tokens.css and kit.css
  framed or not.
- **Unused styles removed**: about 200 rules no page or script uses, from
  both `app.css` files.
- **Wording**: Underpriced on Skinport no longer says "no trade hold" (the
  item arrives by a Steam trade, and Steam holds it before it can be listed
  again). The Steam accounts card says how sign-ins are kept on this computer
  (`secrets_encrypted` in `/api/accounts`): encrypted for your Windows user
  on Windows, a private folder only the app's own user can read elsewhere.

- **Readable in every colour scheme** (the look audit): every text colour
  is now at least 4.5:1 on every surface, dark and light, in all four
  schemes (WCAG AA). The smallest changes that get there: the hint grey
  (`--t3`) lighter on dark and darker on light, Original's secondary grey a
  touch more; the accent a shade deeper in Original light, Teal light and
  Midnight & Amber light (and a touch lighter in Slate & Indigo dark), with
  the hover darker than the accent in light schemes so white on it stays
  readable; green, red, warning, info and teal a shade deeper on light.
  Pattern tier badges mix their rarity colour toward the page's own text
  colour; the sidebar's shortcut numbers and a filtering card's sub-line use
  the secondary grey.

Tests: `tools/test_page_kit_rest.py`; the look audit `tools/check_looks.py`
(every page at 360, 390 and 1400 px, in all four colour schemes, dark and
light: no sideways scroll, no text under 13 px, AA contrast, 44 px parts on a
phone).

## Tests

```
.venv\Scripts\python -m pytest
```

Tests never touch the network: a conftest blocks every non-loopback
connection, and Steam replies come from `tests/fixtures/`.

## Layout

```
app.py              server + router
core/               config, db, secrets, http seam, backoff, budget, request log, redact, fx (Frankfurter)
steam/              QR sign-in (auth), sessions, accounts, inventory, fake Steam
portfolio/          holdings built from inventories, pricing (price_points), price_history (daily rollups), csvio
marketplaces/       manifests/*.json, waiting.json, logos/, manifest.schema.json, client, keys, ed25519, fakes
docs/               marketplaces-research.md (what each marketplace's own docs confirm)
web/                index.html, css, js, vendor/qrcode.js
tests/              pytest + recorded fixtures
tools/              check_model.js, diff_vendored.py (vs Track2), make_release.py
deploy/             track2-portfolio.service (systemd unit for install-pi.sh)
```

See `PROGRESS.md` for what is built, and `VENDORED.md` for what was copied
from Track2.
