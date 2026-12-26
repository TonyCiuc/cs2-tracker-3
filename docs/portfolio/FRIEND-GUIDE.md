# Track2-Portfolio: a friendly guide

This app shows what your CS2 items are worth, what you paid for them, and how
much you are up or down. It runs **on your own computer**. Nothing is uploaded
anywhere, there is no account to create, and it starts empty: everything you see
comes from your own Steam account(s).

You need about 10 minutes the first time.

---

## 1. Install on Windows

1. **Install Python** (once). Go to <https://www.python.org/downloads/>, click
   the big yellow "Download Python" button (3.11 or newer), run it, and **tick
   "Add python.exe to PATH"** on the first screen before clicking Install.
2. **Unzip** the `track2-portfolio-x.y.z.zip` you were given into a normal
   folder, for example `Documents\Track2-Portfolio`.
   **Not** inside OneDrive, Dropbox or Google Drive (see Privacy below).
3. **Double-click `start.bat`.** The first time it takes a minute or two (it
   sets itself up). A black window stays open: that *is* the app. Your browser
   opens at <http://127.0.0.1:5070/>.
   If Windows shows "Windows protected your PC", click **More info** then
   **Run anyway** (the file is a plain text script; you can open it in Notepad
   to read it).
4. To stop the app, close the black window. To start it again, double-click
   `start.bat` again.

If the browser didn't open by itself, type `http://127.0.0.1:5070/` into it.
The address only works on this computer.

## 2. Install on a Raspberry Pi (optional)

Use this if you want the app always on. You need Raspberry Pi OS Bookworm or
newer.

1. Copy the zip to the Pi and unzip it: `unzip track2-portfolio-x.y.z.zip`
2. `cd track2-portfolio-x.y.z`
3. `sudo ./install-pi.sh`

That installs everything, creates a user called `track2p` just for this app,
keeps your data in `/var/lib/track2-portfolio`, and starts the app every time
the Pi boots. Open <http://127.0.0.1:5070/> in the Pi's browser.

Why a separate `track2p` user? The app runs as its own account that can only
touch its own data folder, so it can't read or change your files. (Advanced:
`sudo ./install-pi.sh --current-user` runs it as your own account instead.)

Want to open it from your phone or PC instead? Edit the settings file:
`sudo nano /etc/track2-portfolio.env`, change `TRACK2P_HOST=127.0.0.1` to
`TRACK2P_HOST=0.0.0.0`, save, then `sudo systemctl restart track2-portfolio`.
Now use `http://<the Pi's address>:5070/`. Only do this on your home network:
the app has no password of its own.

Useful commands: `systemctl status track2-portfolio` (is it running?),
`journalctl -u track2-portfolio -f` (what is it doing?).

---

## 3. Sign in with Steam (QR code)

1. Open **Settings → Steam accounts → Sign in with Steam**. A QR code appears.
2. On your phone, open the **Steam mobile app**, tap the shield (Steam Guard)
   and **scan the QR code**, then approve.
3. Done. The app now reads your inventory by itself.

**The app never sees your password.** You approve on your phone, the same way
you approve a login on a new PC. The sign-in is kept on your computer only, in
a folder only your Windows user can read. To sign out, remove the account in
Settings.

**More accounts:** press "Sign in with Steam" again and scan with the other
account's Steam app. Each account's items are kept apart; the Portfolio has an
account filter.

## 4. Marketplace prices and keys

Prices come from marketplaces. Pick one with the switch at the top of the
Portfolio.

- **Skinport** needs nothing from you. It just works.
- **DMarket** and **Waxpeer** work better with your own key (DMarket needs one
  for prices; Waxpeer gives prices without one, and with one it knows *your*
  selling fee).

Where to get a key: log in on the marketplace's own website, open your
**account / profile settings** and look for an **API** or **Trading API**
section. DMarket gives you a pair (a public key and a secret key); Waxpeer
gives one API key. Copy it.

Then in the app: **Settings → Marketplaces**, pick the marketplace, paste the
key.

- **Detect** only looks at what you pasted to guess which marketplace it is
  for. It sends nothing.
- **Check key with ...** sends the key to that one marketplace, once, to see
  that it works. It only happens when you press it.

Keys stay on your computer, in the same private folder as your Steam sign-in.
They are never shown again or written to any log. A DMarket secret key never
leaves your PC at all (only a signature made with it does).

---

## 5. What each screen means

### Portfolio

- **The big numbers (hero):** what everything is worth at the marketplace you
  picked, what you would actually get after its fees, and your profit or loss
  after fees (only counting items that have both a price and a cost). Coverage
  tells you how many items are priced and costed.
- **Portfolio value over time:** a chart of what you hold today at each day's
  prices. Click any holding to see its own price chart. 7 days / 30 days /
  90 days / All.
- **Where your money is:** one coloured strip split by category (Skins, Knives
  & Gloves, Stickers, Cases & Capsules, Agents, Other). Width = share of value.
  Tap a chip to filter.
- **Best / Worst returns:** your biggest winners and losers in %.
  **Under £1** lists the cheap buys separately, because a few pence either way
  makes their % jump around.
- **Holdings:** one row per item (a card on a phone). Left to right:
  **Price** (and what you'd get after fees), **Float** (the wear value; if
  Steam doesn't give one, the wear name and "float not available"),
  **Bought** (the date and where), **Cost** (an estimate is labelled) and
  **P/L**, then a small line: the item's price over the last 7, 30 or 90 days
  (pick with the "Trend" buttons; green = up, red = down, with the %). "No
  history yet" means no prices stored for it yet. The grey line under the
  name says the category, copies and where it came from; **More details**
  opens everything else (price basis, fee, asset ids, flags...). "check
  price" / "check cost" means a figure looks odd (see Flags). **Sort** lets
  you order by value, price, P/L, % change, purchase date, float or name.
- **The item window** (tap an item's name): the same figures at the top with
  its own 7 / 30 / 90-day line, then its price on every marketplace and the
  full chart.
- **Unboxings, trade-ups & tokens** (the switch beside Holdings): one tab each
  for **Cases & Capsules** (filter All / Cases / Capsules), **Terminals**,
  **Souvenir packages**, **Other unboxables**, **Trade-ups** and **Tokens**
  (every token redemption: item, type, tokens, cost in £, value now, P/L).
  Each tab shows: total spent, how many, average cost each, value now, profit
  or loss after the marketplace's fees, and ROI %. An item whose cost isn't
  known is still listed and counted as "cost unknown". When you unbox (or
  trade up into) something you already own, the app proposes the new
  **average** cost for all your copies, but only if it knows what the others
  cost; if not, a flag asks you to type it.
- **Which marketplace?** Every value and chart says which marketplace priced it
  (for example "Skinport · 7-day sale median"). The value-over-time chart is
  what you own *today* at each day's prices, not what you held back then.
  Dollar prices are converted at that day's exchange rate when the app has it,
  otherwise at today's (the note under the chart says which).
- **CSV:** download your data for Excel, or **Import costs** from a CSV file
  (columns: Item, Account, Cost per copy, Currency).

### Changes

What left your inventory or arrived, and why. Each row leads with the item and the
short answer; the long explanation and ids are under **More details**.

- **Needs you:** things only you can answer ("sold?", "in a Storage Unit?",
  "use today's price as cost?"), usually one tap for a whole group. Everything
  can be undone.
- **Used items:** cases opened, keys used, stickers applied. Approve or Deny.
- **Where from?** ("Where did this come from?"): every copy that arrived, with
  where the app thinks it came from and why: bought on the Steam Market, bought
  on Skinport / DMarket / Waxpeer, unboxed (case, capsule, terminal, souvenir
  package), a trade-up, tokens, a trade, a drop. Tap **Confirm**, or pick
  another origin from the list. If nothing explains a copy it says "Unknown"
  and asks you: it never guesses. A marketplace purchase of the same item from
  up to 8 days before the copy first showed up (trade protection) is shown as
  "This one: Skinport 25 Sep ... (7 days before)": tap it if it is the one; if
  several could be it they are all listed and you pick. Your answer becomes a
  tag on the holding (found by search, in the CSV export). Undo takes it back.
  With a Steam Web API key the app can prove more: a Waxpeer purchase whose
  trade number matches Steam's trade shows **linked by trade ID** (sure, so
  Confirm all includes it); a Skinport or DMarket item number that matches
  shows **linked by item ID** (very likely: confirm it with its own tap). Once
  Steam's trade history proves one of that marketplace's purchases, Settings ->
  Marketplaces says **Item ID: verified** and Confirm all includes those too
  (tap "Don't trust item ID" if you'd rather tap each; Undo puts it back).
  One proof is enough; but if a purchase ever contradicted it, it needs two
  separate proofs before it counts as verified again (that happens by itself).
  The "Steam trade ... after the purchase" hint learns how long that
  marketplace usually takes from your own confirmed purchases (Settings shows
  the window; you can set your own or Reset); the first hour after a purchase
  is always included. A
  DMarket purchase it calls "reverted" is never suggested; it is listed
  under **Reverted purchases** so you can see it.
- **Flags:** figures that may be wrong (a price 10x normal, a cost of £0, ...).
  Nothing is hidden: type the right number or dismiss the flag.
- **History:** everything that came and went, plus older Market sales.
- **Sold on a marketplace:** if you switched on "I trade here" for Skinport,
  DMarket or Waxpeer, sales the app read from them show up here, matched to
  the exact copy that left, with the price, the marketplace's fee and what you
  got. Tap Confirm (or Confirm all). Nothing is recorded until you do.
- **Sold on CSFloat?:** CSFloat doesn't publish your sales history, so copies
  (skins, cases, stickers, anything) traded away from an account you marked as
  trading on CSFloat wait here. Type
  what it sold for: CSFloat's 2% fee is shown as you type and taken off. Not a
  CSFloat sale? Tap "Just traded". Selling a lot? Use the CSV panel's
  Import -> "Sales (CSFloat)" (columns Item, Account, Price, Currency, Asset
  id): it previews every row, then fills in the prices for you to confirm here.

### Tokens

What you paid for CS2 Major tokens and what you redeemed them for. Costs from
tokens are exact (100 tokens = £0.75).

### Settings

- **Steam accounts:** sign in, add or remove accounts, see when a sign-in
  needs renewing.
- **Steam Market history:** the app reads your Market purchases and sales to
  fill in what you paid. The switch turns the slow read of your *older* history
  off or on; Stop / Continue pause it.
- **Marketplaces:** keys (above). Each card leads with the key and item ID
  state; **More details** holds the item ID proof, the Steam-trade window,
  limits, fee notes and what the marketplace offers. Under each marketplace, **I trade here**:
  once its key check passed, the app reads your own purchases and sales there
  once an hour (only what is new). A purchase tags the copy you hold
  ("Skinport · 10 Sep 2026", also found by search and in the CSV export) and
  suggests its cost in Corrections; a sale waits in Changes. Trades that match
  no copy are listed under the card and flagged, never dropped. CSFloat is
  manual (it doesn't publish your sales history): its switch adds the
  "Sold on CSFloat?" group to Changes.
- **Suggested match: same item** (same day, or up to 8 days later): a
  marketplace purchase the app couldn't match (the copy got a new asset id when
  it was delivered) is shown next to the copies of the same item that first
  appeared from that day up to 8 days later (a marketplace's trade protection
  can hold a delivery that long), closest first. Tap Apply if it is the one,
  Dismiss if not; Undo takes either back. If several copies could be it you
  pick the right one. Nothing changes until you tap, and nothing is sent to any
  website to work this out. Applying it takes the purchase off the "match no
  copy" list.
- **Data checks -> Possible duplicates:** the same cost or sale arriving from
  two places (a purchase read twice, one copy costed by two purchases, one sale
  counted for two copies). Nothing is ever counted twice: only the first record
  is counted until you answer **Keep** (this one), **Merge** (they are the same
  thing) or **Dismiss** (not duplicates, count both). Undo takes it back. The
  Settings tab shows how many are waiting. **Mark as duplicate** (one record)
  or **Mark all as duplicates** (a group, or the whole list) moves the extra
  records to the **Confirmed duplicates** tab: kept there for the record, with
  what was found, why and when, and never counted anywhere. Undo brings them back.
- **On a phone** (narrower than 600 px) the long lists (trades that match no
  copy, Where from?, Possible duplicates) are a phone book: A to Z by item
  name, a letter stays at the top while you scroll, tap an entry to open it,
  and the letters on the right jump straight to one.
- **Your Steam Web API key (optional):** off unless you paste one. It lets the
  app read Steam's own trade history, to show the exact time each copy was
  traded and to match marketplace purchases that arrive under a new item id.
  It stays in your secrets folder and is hidden in every log.
- **Backups:** the daily copies of your database (the 5 newest are kept) and
  a **Back up now** button. Restoring one: section 8.
- **Fetch status:** how the app is getting on with Steam and each marketplace:
  requests this hour, any "please wait" from them, until when, and what to do
  about the last error. The coloured chip in the top bar is a summary.
  **Fetch modes:** *Normal*; *Conserve* (only the essentials, used after Steam
  asked us to wait or when this hour's allowance runs low); *Steam-off* (nothing
  is sent to Steam, used while Steam asks for a long wait). The app picks these
  by itself; you can override in Settings.

---

## 6. What is automatic, and what is up to you

**Automatic** (once you are signed in):

- your inventory
- Steam Market purchases and sales (they become *proposed* costs: you tap
  Apply)
- token purchases and redemptions
- marketplace prices
- exchange rates (for dollar prices)

**Manual:**

- what you paid **outside Steam** (CSFloat, other marketplaces, trades, a
  friend): type it on the holding, or use **CSV → Import costs**.
- **Storage Unit contents:** Steam doesn't let anyone see inside Storage Units,
  so items moved there stay in your portfolio as "in a Storage Unit" and the
  app can't check them.

---

## 7. Troubleshooting

- **Something isn't updating:** look at **Settings → Fetch status**. It says
  which source is stuck and why, usually "Steam asked us to wait until 14:30".
  That is normal; the app waits politely and carries on by itself. Please don't
  restart it over and over; the wait is remembered anyway.
- **No Skinport prices, Fetch status mentions brotli:** Skinport needs a small
  extra. Windows: delete the `.venv` folder and run `start.bat` again (it
  installs it). Pi: `sudo apt install python3-brotli` and restart.
- **"Python 3.11 or newer is needed":** install it from python.org (step 1),
  delete `.venv`, run `start.bat` again.
- **"cannot listen on 127.0.0.1:5070":** the app is already running (look for
  another black window), or another program uses port 5070.
- **Red banner about the secrets folder:** the private folder can be read by
  other users, so the app refuses to talk to Steam. Make sure `data\` is in
  your own user folder, not a shared one.

## 8. Updating without losing anything

Your data is the **`data`** folder next to `start.bat` (on the Pi:
`/var/lib/track2-portfolio`). Everything else can be replaced.

**Windows:** close the app (close its black window). Download the new zip, then
drag the zip onto **`update.bat`** (or run
`update.bat C:\Downloads\track2-portfolio-X.Y.Z.zip`). It copies the new files
over the old ones and keeps your `data` folder, `.env` and `.venv` exactly as
they are. It says "Updated from 1.0.0 to X.Y.Z" when done. Run `start.bat`.
If your app folder has no `update.bat` (version 1.0.0 didn't have one), open
the new zip, copy just `update.bat` from it into your app folder (next to
`start.bat`), then drag the zip onto it as above.

**Pi:** unzip the new version anywhere, `cd` into it, `sudo ./install-pi.sh`
again. Your data (`/var/lib/track2-portfolio`) is not touched. (`update.bat` is
for Windows only.)

**Backups (automatic):** the app copies its database into `data/backups` once a
day and keeps the **5 newest**, deleting older ones by itself. Settings →
Backups lists them and has **Back up now**. These copies never include your
Steam sign-ins or keys (those stay in `data/secrets`).

**To restore a backup:** close the app. In `data`, rename `portfolio.db` to
`portfolio-spare.db` (just in case), copy the backup you want from
`data/backups` into `data` and rename it to `portfolio.db`. Delete
`portfolio.db-wal` and `portfolio.db-shm` if you see them. Start the app.

**A full copy by hand:** close the app and copy the whole `data` folder
somewhere safe (a USB stick). That one *does* contain your Steam sign-in and
keys, so keep it private.

## 9. Privacy

- Everything stays on your computer. The app only talks to Steam, the
  marketplaces you use, and an exchange-rate service, and only to fetch
  your own data and prices.
- **Never put the `data` folder in OneDrive, Dropbox, Google Drive or another
  syncing folder.** It holds your Steam sign-in, and syncing can break the
  database.
- Don't send anyone your `data` folder, a backup of it, or your marketplace
  keys.
