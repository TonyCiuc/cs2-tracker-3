# CS2 Tracker

A self-hosted Counter-Strike 2 skin price tracker and investment portfolio.
Python standard-library server (`app/`), SQLite, and a vanilla-JS web app (`web/`).
No accounts, keys or data ship with this repo: you add your own.

## Quick start

Needs Python 3.10+. No `pip install`.

```bash
git clone <this repo> cs2tracker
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

Open <http://127.0.0.1:5000>. In Settings you add your Steam account(s) and any
marketplace keys; they are stored locally in `data/secrets/`, never in git.

## Your data stays local

`.env`, `*.db`, `data/secrets/`, `data/portfolio/` and workbooks are git-ignored.
More detail: `docs/README_START_HERE.txt` and `docs/portfolio/README.md`.
