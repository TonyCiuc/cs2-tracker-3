
FOLDER LAYOUT
-------------
  start.bat              double-click this to run the app
  .env                   your API keys (never shared, never in the zip)
  cs2tracker.db          your recorded price history
  CS2 Inventory Book.xlsx    your investments workbook

  app/                   the application code
  tools/                 dev scripts (selftest, workbook generator)
  web/                   index.html (loader) + vendor/ (the interface)
  data/                  item catalog + pattern archive
  docs/                  these readmes
  backups/               older copies of the database

Everything the app writes stays in the root or in data/. Only code moved.

═══════════════════════════════════════════════════════════════════════
  CS2 PORTFOLIO TRACKER  —  START HERE  (clean install)
═══════════════════════════════════════════════════════════════════════

This is a fresh, empty copy. It contains the app only — no holdings, no
database, no API keys. Everything runs locally on your machine.

-----------------------------------------------------------------------
 1. REQUIREMENTS
-----------------------------------------------------------------------
  • Windows with Python 3.10+ installed (https://www.python.org/downloads/).
    During install, tick "Add Python to PATH".
  • No pip install needed — the app uses only the Python standard library.

-----------------------------------------------------------------------
 2. (OPTIONAL) ADD A CSFLOAT API KEY
-----------------------------------------------------------------------
  The app works without a key, but live CSFloat prices/valuations will show
  as "unavailable" until you add one.

  • Copy ".env.example" to a new file called ".env"
  • Open ".env" and paste your key:   CSFLOAT_API_KEY=your_key_here
  • Get a key from CSFloat: Profile -> Developer / API.

  Your key stays in .env only. It is never shown in the app, logs, or URLs.

-----------------------------------------------------------------------
 3. ADD YOUR ITEMS
-----------------------------------------------------------------------
  A blank workbook ships with this build:  "CS2 Inventory Book.xlsx"

  Open it in Excel (or any spreadsheet app) and add your items under the
  matching sheet:
     Skins & Knives · Stickers · Charms · Containers · Sticker Capsules
  Items you are selling go on the "For Sale" sheet.

  For each item, the useful columns are:
     Item Name      – the exact market name, e.g. "AK-47 | Redline (Field-Tested)"
     Quantity       – how many you own
     Buy Price (£)  – what you paid per unit
     Category       – (optional) defaults to the sheet name
  The "Skins & Knives" sheet also has "Seed" and "Float Value" columns for
  pattern-archive items (you can also fill these later, in-app, via Edit).

  Save the file when done. To start over with a blank book, run:
     python tools\make_blank_workbook.py

-----------------------------------------------------------------------
 4. RUN IT
-----------------------------------------------------------------------
  • Double-click  start.bat   (or run:  python app\server.py )
  • Your browser opens at:  http://localhost:5000
  • Press Ctrl+C in the window to stop.

  On first run the app creates a local database ("cs2tracker.db") for its
  price cache and history. That file is yours and never leaves your PC.

-----------------------------------------------------------------------
 5. WHAT'S INSIDE (quick tour)
-----------------------------------------------------------------------
  • Investments – your holdings, valued from CSFloat. Each row has small
    buttons: refresh (fetch that item's price), edit (name/buy/qty, plus
    Float/Seed for pattern-archive items), and sell (records a sale with the
    2% CSFloat fee and moves it to Sold).
  • Analysis    – CSFloat price movement (up/down) for your tracked items,
    filterable by category and sortable by any metric.
  • Pattern Archive – reference data for special seed/float patterns. Items
    it recognises get a red "add float/seed" flag in Investments.

-----------------------------------------------------------------------
 6. VERIFY THE INSTALL (optional)
-----------------------------------------------------------------------
     python tools\selftest_feature.py
  Expect "PASS 44 · FAIL 0". This is a self-contained offline check —
  no network, no API key, no data required.

-----------------------------------------------------------------------
 PRIVACY
-----------------------------------------------------------------------
  Nothing is uploaded anywhere. The only outbound requests are read-only
  price lookups to CSFloat / the public Steam market and a currency-rate
  service. Your workbook and database stay on your machine.
═══════════════════════════════════════════════════════════════════════
