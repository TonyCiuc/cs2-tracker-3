# CS2 Tracker

**Know what your Counter-Strike 2 skins are worth, what you paid, and what you actually made, without handing your account to anyone.**

CS2 Tracker is a self-hosted web app that runs on your own computer or Raspberry Pi. It reads your Steam inventory, prices every item across several marketplaces, and keeps a full record of what you bought, sold, traded and opened. Nothing is uploaded anywhere. Everyone who downloads it runs their own copy, adds their own accounts, and starts with an empty book.

## What it does

- **Portfolio.** Every item you hold, how many, what each copy cost, what it is worth now, and your profit or loss. A Home dashboard shows the whole picture at a glance.
- **Live prices from several marketplaces.** CSFloat, Skinport, DMarket, Waxpeer and the Steam Market. You pick one primary marketplace and every figure uses it, so the numbers are consistent. Prices are converted to your currency.
- **Float and pattern aware.** Valuation compares listings with a similar float, and a built-in Pattern Archive flags rare seeds (Doppler phases, Fade, Case Hardened and more) so special items are not priced like plain ones.
- **Your full history.** A Timeline of Historic Purchases: what you bought, sold, traded and opened, with costs worked out from your Steam trade and market history. Includes unboxings, trade-ups and gifts.
- **Cost tracking.** Each copy keeps its own cost. Costs are filled in from real records where they exist, and anything unknown is shown as "no cost yet" rather than guessed.
- **Several Steam accounts.** Track more than one account and keep their items separate.
- **Tokens and Storage Units.** Tracks token purchases and redemptions, and reads Storage Unit contents.
- **Price moves, alerts and targets.** See the biggest risers and fallers, and set snipe targets and good-buy prices.
- **Market search and 3D inspect.** Browse every CS2 item, see asking prices and savings, and inspect an item in an embedded 3D viewer.
- **Backups.** Automatic database backups every two weeks, plus a "Back up now" button. Backups never contain your sign-ins or keys.
- **Works on a phone.** One responsive interface for desktop and mobile.

## How it works

1. **Sign in with your own Steam account.** Steam sign-in is by QR code in the Steam mobile app. The app never sees your password.
2. **It reads your inventory and history.** Inventory reads plus your own trade and market history give it your items and what you paid.
3. **It prices everything.** A background job queue refreshes prices on a schedule (every 15 minutes by default), with request limits and a local cache. Price snapshots are saved so trends come from your own data.
4. **It stores everything locally.** A Python standard-library server (no `pip install` needed to run), SQLite databases, and a plain JavaScript front end. Your keys and sign-ins live in `data/secrets/`, readable only by your user.
5. **You use it in your browser** at <http://127.0.0.1:5000>.

## How it benefits you

- **Privacy.** It runs on your machine. No third-party account, no cloud database, and nobody else sees your holdings.
- **Real profit, not guesses.** Costs come from your actual purchases, so profit is what you really made, including fees.
- **One place for everything.** Several marketplaces, several accounts, history and prices in a single view, instead of spreadsheets and browser tabs.
- **Better buy and sell decisions.** Compare marketplaces, spot rare patterns, watch price moves and set targets.
- **Free and light.** Python standard library only, small enough to run on a Raspberry Pi, no subscription.
- **Yours to keep.** Your data is plain SQLite and workbook files; back it up or move it any time.

## Quick start

Needs Python 3.10+. No `pip install`.

```bash
git clone https://github.com/TonyCiuc/cs2-tracker-3.git cs2tracker
cd cs2tracker
cp .env.example .env      # Windows: copy .env.example .env
```

Open `.env` and fill in what you want (every key is optional; a missing key only switches off its feature):

- `CSFLOAT_API_KEY`: from csfloat.com, Profile, Developer. Powers valuations and trends.
- `STEAM_API_KEY`: only needed to turn a vanity profile URL into a SteamID64.
- `STEAM_ACCOUNTS`: your SteamID64s, comma-separated, if you track more than one.

Then run it:

- Windows: double-click `start.bat`
- Linux / Raspberry Pi as a service: `sudo ./install-pi.sh` (see `deploy/`)

Open <http://127.0.0.1:5000>. In Settings you add your Steam account(s) and any marketplace keys; they are stored locally in `data/secrets/`, never in git.

## Your data stays local

`.env`, `*.db`, `data/secrets/`, `data/portfolio/` and workbooks are git-ignored. More detail: `docs/README_START_HERE.txt` and `docs/portfolio/README.md`.
