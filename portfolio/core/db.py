"""core/db.py -- the app's single SQLite database (data/portfolio.db).

Created on first run, in WAL mode. The schema is a list of numbered
migrations; init() applies the ones not yet in `schema_version`, in order,
at boot. A migration is never edited once committed: add a new one.

Secrets never go in here -- the DB gets copied for backups and support.
They live in the secrets folder (core/secrets.py).
"""
import os
import sqlite3
import threading
import time

from core import config

# (version, [statements]). Append only.
MIGRATIONS = [
    (1, [
        '''CREATE TABLE app_settings (
               key        TEXT PRIMARY KEY,
               value      TEXT,
               updated_at INTEGER NOT NULL)''',
    ]),
    # Slice 2: the fetch seams (core/backoff.py, core/request_log.py).
    (2, [
        '''CREATE TABLE provider_backoff (
               source    TEXT NOT NULL,
               family    TEXT NOT NULL,
               until_ts  REAL NOT NULL,
               set_at    REAL NOT NULL,
               refusals  INTEGER NOT NULL DEFAULT 1,
               reason    TEXT,
               PRIMARY KEY (source, family))''',
        '''CREATE TABLE request_log (
               hour_ts          INTEGER NOT NULL,
               source           TEXT NOT NULL,
               family           TEXT NOT NULL,
               sent             INTEGER NOT NULL DEFAULT 0,
               ok               INTEGER NOT NULL DEFAULT 0,
               refused          INTEGER NOT NULL DEFAULT 0,
               other            INTEGER NOT NULL DEFAULT 0,
               latency_ms_sum   INTEGER NOT NULL DEFAULT 0,
               latency_n        INTEGER NOT NULL DEFAULT 0,
               latency_ms_max   INTEGER NOT NULL DEFAULT 0,
               last_status      INTEGER,
               last_at          INTEGER,
               last_refused_at  INTEGER,
               PRIMARY KEY (hour_ts, source, family))''',
    ]),
    # Slice 3: the Steam accounts signed in here (steam/accounts.py).
    (3, [
        '''CREATE TABLE accounts (
               steamid          TEXT PRIMARY KEY,
               account_name     TEXT,
               status           TEXT NOT NULL DEFAULT 'active',
               is_current       INTEGER NOT NULL DEFAULT 0,
               added_at         INTEGER NOT NULL,
               updated_at       INTEGER NOT NULL,
               removed_at       INTEGER,
               last_scan_at     INTEGER,
               last_scan_status TEXT,
               last_scan_error  TEXT,
               last_scan_count  INTEGER)''',
    ]),
    # Slice 4: the book (portfolio/holdings.py). A holdings row IS the
    # Holding; holding_assets links each copy to it by asset id.
    (4, [
        '''CREATE TABLE holdings (
               id               INTEGER PRIMARY KEY,
               steamid          TEXT NOT NULL,
               market_hash_name TEXT NOT NULL,
               name             TEXT,
               type             TEXT,
               exterior         TEXT,
               rarity           TEXT,
               rarity_color     TEXT,
               icon             TEXT,
               marketable       INTEGER NOT NULL DEFAULT 0,
               tradable         INTEGER NOT NULL DEFAULT 0,
               quantity         INTEGER NOT NULL DEFAULT 0,
               status           TEXT NOT NULL DEFAULT 'draft',
               buy_price        REAL,
               buy_currency     TEXT,
               created_at       INTEGER NOT NULL,
               updated_at       INTEGER NOT NULL,
               UNIQUE (steamid, market_hash_name))''',
        '''CREATE TABLE holding_assets (
               steamid        TEXT NOT NULL,
               asset_id       TEXT NOT NULL,
               holding_id     INTEGER NOT NULL REFERENCES holdings(id),
               float          REAL,
               paint_seed     INTEGER,
               present        INTEGER NOT NULL DEFAULT 1,
               first_seen_at  INTEGER NOT NULL,
               last_seen_at   INTEGER NOT NULL,
               PRIMARY KEY (steamid, asset_id))''',
        'CREATE INDEX idx_holding_assets_holding ON holding_assets(holding_id)',
    ]),
    # Slice 5: the Fetch status panel's last error per (source, family), and
    # the sends inside a marketplace's rate window (core/ratelimit.py).
    (5, [
        '''CREATE TABLE fetch_errors (
               source  TEXT NOT NULL,
               family  TEXT NOT NULL,
               at      INTEGER NOT NULL,
               status  INTEGER,
               code    TEXT NOT NULL,
               detail  TEXT,
               PRIMARY KEY (source, family))''',
        '''CREATE TABLE window_sends (
               source  TEXT NOT NULL,
               ts      REAL NOT NULL)''',
        'CREATE INDEX idx_window_sends ON window_sends(source, ts)',
    ]),
    # Slice 6: marketplace keys (metadata only: the keys are in secrets/) and
    # every price read (portfolio/pricing.py).
    (6, [
        '''CREATE TABLE marketplace_keys_meta (
               id                TEXT PRIMARY KEY,
               fields            TEXT,
               added_at          INTEGER NOT NULL,
               updated_at        INTEGER NOT NULL,
               last_check_at     INTEGER,
               last_check_result TEXT)''',
        '''CREATE TABLE price_points (
               id               INTEGER PRIMARY KEY,
               market_hash_name TEXT NOT NULL,
               source           TEXT NOT NULL,
               kind             TEXT NOT NULL,
               win              TEXT,
               ts               INTEGER NOT NULL,
               price            REAL NOT NULL,
               currency         TEXT NOT NULL,
               quantity         INTEGER,
               volume           INTEGER)''',
        'CREATE INDEX idx_price_points_item ON price_points(market_hash_name, source, kind, ts)',
    ]),
    # Slice 7: Steam Market purchases and sales (steam/market_account.py),
    # the older-history read (steam/market_backfill.py), and proposed price
    # corrections keyed on holding_id (portfolio/corrections.py).
    (7, [
        '''CREATE TABLE market_sales (
               id                INTEGER PRIMARY KEY,
               steamid           TEXT NOT NULL,
               purchaseid        TEXT NOT NULL,
               listingid         TEXT,
               sold_ts           INTEGER NOT NULL,
               market_hash_name  TEXT,
               received_amount   INTEGER NOT NULL,
               received_currency TEXT NOT NULL,
               buyer_paid        INTEGER,
               buyer_currency    TEXT,
               fetched_ts        INTEGER NOT NULL,
               UNIQUE (steamid, purchaseid))''',
        '''CREATE TABLE market_purchases (
               id                INTEGER PRIMARY KEY,
               steamid           TEXT NOT NULL,
               purchaseid        TEXT NOT NULL,
               listingid         TEXT,
               asset_id          TEXT,
               bought_ts         INTEGER NOT NULL,
               market_hash_name  TEXT,
               paid_amount       INTEGER NOT NULL,
               paid_currency     TEXT NOT NULL,
               fetched_ts        INTEGER NOT NULL,
               UNIQUE (steamid, purchaseid))''',
        'CREATE INDEX idx_market_purchases_asset ON market_purchases(steamid, asset_id)',
        '''CREATE TABLE market_backfill (
               steamid TEXT PRIMARY KEY,
               state   TEXT NOT NULL)''',
        '''CREATE TABLE market_backfill_events (
               steamid     TEXT NOT NULL,
               idx         INTEGER NOT NULL,
               event_key   TEXT NOT NULL,
               kind        TEXT NOT NULL,
               listingid   TEXT,
               purchaseid  TEXT,
               time_event  INTEGER,
               PRIMARY KEY (steamid, idx))''',
        '''CREATE TABLE price_corrections (
               id                  INTEGER PRIMARY KEY,
               holding_id          INTEGER NOT NULL REFERENCES holdings(id),
               steamid             TEXT NOT NULL,
               source              TEXT NOT NULL,
               asset_ids           TEXT NOT NULL,
               matched_count       INTEGER NOT NULL,
               total_count         INTEGER NOT NULL,
               current_buy_price   REAL,
               suggested_buy_price REAL NOT NULL,
               currency            TEXT NOT NULL DEFAULT 'GBP',
               source_note         TEXT,
               tournament          TEXT,
               status              TEXT NOT NULL DEFAULT 'pending',
               previous_buy_price  REAL,
               previous_currency   TEXT,
               detected_at         INTEGER NOT NULL,
               applied_at          INTEGER,
               UNIQUE (holding_id, source))''',
    ]),
    # Slice 8: CS2 Major tokens (steam/tokens.py): what was paid, what was
    # redeemed (per asset id), and each account's read state.
    (8, [
        '''CREATE TABLE token_purchases (
               id           INTEGER PRIMARY KEY,
               steamid      TEXT NOT NULL,
               purchased_at INTEGER NOT NULL,
               description  TEXT,
               amount       REAL NOT NULL,
               currency     TEXT NOT NULL,
               quantity     INTEGER,
               tournament   TEXT,
               dedup_key    TEXT NOT NULL UNIQUE,
               recorded_at  INTEGER NOT NULL)''',
        '''CREATE TABLE token_redemptions (
               id               INTEGER PRIMARY KEY,
               steamid          TEXT NOT NULL,
               asset_id         TEXT NOT NULL,
               transaction_date INTEGER NOT NULL,
               item_description TEXT,
               tokens           INTEGER NOT NULL,
               action           TEXT,
               balance_after    INTEGER,
               tournament       TEXT,
               refunded_at      INTEGER,
               refunded_tokens  INTEGER,
               recorded_at      INTEGER NOT NULL,
               UNIQUE (steamid, asset_id))''',
        '''CREATE TABLE token_meta (
               steamid                TEXT PRIMARY KEY,
               display_name           TEXT,
               purchases_checked_at   INTEGER,
               purchases_success_at   INTEGER,
               purchases_complete     INTEGER NOT NULL DEFAULT 0,
               purchases_error        TEXT,
               redemptions_checked_at INTEGER,
               redemptions_success_at INTEGER,
               redemptions_complete   INTEGER NOT NULL DEFAULT 0,
               redemptions_error      TEXT)''',
    ]),
    # Slice 9: inventory history (portfolio/history.py), Steam's own
    # inventory-history events (steam/inv_history.py), copies acknowledged
    # as in a Storage Unit, and a holding's cost state (an estimate, or left
    # blank on purpose) for the grouped confirmations.
    (9, [
        '''CREATE TABLE inventory_changes (
               id            INTEGER PRIMARY KEY,
               steamid       TEXT NOT NULL,
               asset_id      TEXT NOT NULL,
               holding_id    INTEGER REFERENCES holdings(id),
               name          TEXT NOT NULL,
               change        TEXT NOT NULL,
               last_seen_at  INTEGER,
               noticed_at    INTEGER NOT NULL,
               cls           TEXT,
               evidence      TEXT,
               status        TEXT NOT NULL DEFAULT 'open',
               decision      TEXT,
               amount        REAL,
               currency      TEXT,
               user_undone   INTEGER NOT NULL DEFAULT 0,
               decided_at    INTEGER,
               UNIQUE (steamid, asset_id, change, noticed_at))''',
        'CREATE INDEX idx_inventory_changes ON inventory_changes(steamid, status)',
        '''CREATE TABLE inv_events (
               id           INTEGER PRIMARY KEY,
               steamid      TEXT NOT NULL,
               event_ts     INTEGER NOT NULL,
               kind         TEXT NOT NULL,
               description  TEXT,
               items_out    TEXT NOT NULL,
               items_in     TEXT NOT NULL,
               dedup_key    TEXT NOT NULL UNIQUE,
               fetched_ts   INTEGER NOT NULL)''',
        'ALTER TABLE holding_assets ADD COLUMN in_storage INTEGER NOT NULL DEFAULT 0',
        'ALTER TABLE holding_assets ADD COLUMN origin TEXT',
        'ALTER TABLE holdings ADD COLUMN cost_state TEXT',
    ]),
    # Slice 9b: a "this was not used" answer on a used item (the class the
    # user denied), so a refresh asks again as unexplained instead.
    (10, [
        'ALTER TABLE inventory_changes ADD COLUMN user_denied TEXT',
    ]),
    # Slice 9b: flags (portfolio/flags.py). Data that may be wrong stays in
    # use, flagged with a reason; the user corrects it or dismisses the flag.
    (11, [
        '''CREATE TABLE flags (
               id              INTEGER PRIMARY KEY,
               kind            TEXT NOT NULL,
               subject         TEXT NOT NULL,
               steamid         TEXT,
               holding_id      INTEGER,
               name            TEXT,
               reason          TEXT NOT NULL,
               detail          TEXT,
               status          TEXT NOT NULL DEFAULT 'open',
               user_value      REAL,
               previous_value  REAL,
               created_at      INTEGER NOT NULL,
               updated_at      INTEGER NOT NULL,
               resolved_at     INTEGER,
               UNIQUE (kind, subject))''',
        'CREATE INDEX idx_flags_status ON flags(status)',
    ]),
    # Exchange rates (core/fx.py, Frankfurter): one row per (base, quote),
    # with the day the rate is for and when it was fetched.
    (12, [
        '''CREATE TABLE fx_rates (
               base        TEXT NOT NULL,
               quote       TEXT NOT NULL,
               rate        REAL NOT NULL,
               source      TEXT,
               rate_date   TEXT,
               fetched_at  INTEGER NOT NULL,
               PRIMARY KEY (base, quote))''',
    ]),
    # Slice 12b: daily rollups of price_points (portfolio/price_history.py):
    # per item x source x series (kind, window; '' for none) x UTC day.
    (13, [
        '''CREATE TABLE price_daily (
               market_hash_name TEXT NOT NULL,
               source           TEXT NOT NULL,
               kind             TEXT NOT NULL,
               win              TEXT NOT NULL DEFAULT '',
               day              TEXT NOT NULL,
               open             REAL NOT NULL,
               close            REAL NOT NULL,
               min              REAL NOT NULL,
               max              REAL NOT NULL,
               median           REAL NOT NULL,
               count            INTEGER NOT NULL,
               currency         TEXT,
               volume           INTEGER,
               first_ts         INTEGER NOT NULL,
               last_ts          INTEGER NOT NULL,
               PRIMARY KEY (market_hash_name, source, kind, win, day))''',
        'CREATE INDEX idx_price_points_ts ON price_points(ts)',
    ]),
    # v1.1: one exchange rate per currency pair per day (core/fx.py keeps
    # every rate it already fetches under its ECB day); seeded from fx_rates.
    (14, [
        '''CREATE TABLE fx_daily (
               base        TEXT NOT NULL,
               quote       TEXT NOT NULL,
               day         TEXT NOT NULL,
               rate        REAL NOT NULL,
               source      TEXT,
               fetched_at  INTEGER NOT NULL,
               PRIMARY KEY (base, quote, day))''',
        'INSERT OR IGNORE INTO fx_daily (base, quote, day, rate, source, fetched_at) '
        'SELECT base, quote, rate_date, rate, source, fetched_at FROM fx_rates WHERE rate_date IS NOT NULL',
    ]),
    # v1.1.1 (owner): a proposal whose holding went or changed is 'withdrawn'
    # with a plain reason (kept, never deleted; back if the holding returns),
    # and a holding can get a new average proposal per new unboxed / trade-up
    # copy, so (holding_id, source) is no longer unique. Rebuilt; rows kept.
    (15, [
        '''CREATE TABLE price_corrections_new (
               id                  INTEGER PRIMARY KEY,
               holding_id          INTEGER NOT NULL REFERENCES holdings(id),
               steamid             TEXT NOT NULL,
               source              TEXT NOT NULL,
               asset_ids           TEXT NOT NULL,
               matched_count       INTEGER NOT NULL,
               total_count         INTEGER NOT NULL,
               current_buy_price   REAL,
               suggested_buy_price REAL NOT NULL,
               currency            TEXT NOT NULL DEFAULT 'GBP',
               source_note         TEXT,
               tournament          TEXT,
               status              TEXT NOT NULL DEFAULT 'pending',
               previous_buy_price  REAL,
               previous_currency   TEXT,
               detected_at         INTEGER NOT NULL,
               applied_at          INTEGER,
               withdrawn_reason    TEXT,
               withdrawn_kind      TEXT,
               withdrawn_at        INTEGER)''',
        'INSERT INTO price_corrections_new (id, holding_id, steamid, source, asset_ids, matched_count, total_count, '
        'current_buy_price, suggested_buy_price, currency, source_note, tournament, status, previous_buy_price, '
        'previous_currency, detected_at, applied_at) SELECT id, holding_id, steamid, source, asset_ids, '
        'matched_count, total_count, current_buy_price, suggested_buy_price, currency, source_note, tournament, '
        'status, previous_buy_price, previous_currency, detected_at, applied_at FROM price_corrections',
        'DROP TABLE price_corrections',
        'ALTER TABLE price_corrections_new RENAME TO price_corrections',
        'CREATE INDEX price_corrections_holding ON price_corrections (holding_id, source, status)',
    ]),
    # v1.2 step 6: your own trades read from the marketplaces you trade on
    # (portfolio/venues.py), one row per item of a trade; nothing dropped: a
    # row that matches no copy keeps matched NULL and is flagged. A copy
    # bought on a marketplace is tagged with where and when.
    (16, [
        '''CREATE TABLE venue_trades (
               id          INTEGER PRIMARY KEY,
               source      TEXT NOT NULL,
               kind        TEXT NOT NULL,
               asset_id    TEXT,
               name        TEXT,
               price       REAL,
               fee         REAL,
               currency    TEXT,
               at          INTEGER,
               status      TEXT,
               raw_id      TEXT NOT NULL,
               inferred    TEXT,
               problem     TEXT,
               steamid     TEXT,
               matched     TEXT,
               raw         TEXT,
               fetched_at  INTEGER NOT NULL,
               UNIQUE (source, kind, raw_id, asset_id))''',
        'CREATE INDEX idx_venue_trades_asset ON venue_trades(asset_id)',
        'ALTER TABLE holding_assets ADD COLUMN bought_source TEXT',
        'ALTER TABLE holding_assets ADD COLUMN bought_at INTEGER',
    ]),
    # v1.2 step 7: Steam's own trade history (IEconService/GetTradeHistory,
    # optional, with your own Steam Web API key): each asset given, with the
    # trade's time and the asset id it got on the other side.
    (17, [
        '''CREATE TABLE steam_trades (
               tradeid       TEXT NOT NULL,
               asset_id      TEXT NOT NULL,
               direction     TEXT NOT NULL,
               new_asset_id  TEXT,
               time_init     INTEGER,
               status        INTEGER,
               fetched_at    INTEGER NOT NULL,
               PRIMARY KEY (tradeid, asset_id, direction))''',
    ]),
    # v1.2.1: "suggested match: same item, same day" for a marketplace
    # purchase no asset id matches (portfolio/venues.py). Worked out from
    # stored rows only; this keeps your Apply / Dismiss answers, and the
    # index keeps the per-purchase lookup by item name cheap.
    (18, [
        'CREATE INDEX idx_holdings_name ON holdings(market_hash_name)',
        '''CREATE TABLE venue_suggestions (
               trade_id    INTEGER PRIMARY KEY REFERENCES venue_trades(id),
               status      TEXT NOT NULL,
               steamid     TEXT,
               asset_id    TEXT,
               at          INTEGER NOT NULL)''',
    ]),
    # v1.3.0 (owner): every arriving copy's origin, confirmed by you (one per
    # copy: a column, so never two); one copy takes at most one applied
    # purchase suggestion; your answers on possible duplicates.
    (19, [
        'ALTER TABLE holding_assets ADD COLUMN came_from TEXT',
        'ALTER TABLE holding_assets ADD COLUMN came_from_detail TEXT',
        'ALTER TABLE holding_assets ADD COLUMN came_from_at INTEGER',
        "CREATE UNIQUE INDEX idx_venue_suggestions_copy ON venue_suggestions(steamid, asset_id) "
        "WHERE status = 'applied'",
        "CREATE INDEX idx_inventory_changes_change ON inventory_changes(change, steamid, asset_id)",
        '''CREATE TABLE dupe_answers (
               group_key   TEXT PRIMARY KEY,
               status      TEXT NOT NULL,
               keep        TEXT,
               at          INTEGER NOT NULL)''',
    ]),
    # v1.3.1 (owner): a record you confirmed as a duplicate, kept read-only for
    # the record (what was detected, why, when, who confirmed) and never counted.
    (20, [
        '''CREATE TABLE dupe_confirmed (
               ref          TEXT PRIMARY KEY,
               group_key    TEXT NOT NULL,
               kind         TEXT NOT NULL,
               name         TEXT,
               title        TEXT,
               what         TEXT,
               why          TEXT,
               detected_at  INTEGER,
               confirmed_at INTEGER NOT NULL,
               confirmed_by TEXT NOT NULL)''',
    ]),
    # 21 is skipped: the 1.5.0 build that ran on the Pi on 2026-10-05 used it
    # (its item_icons table is still in that DB), so a 21 here would never run
    # there.
    # Phase 7: an applied proposal is a real cost, so it clears the holding's
    # "estimated" / "left blank" mark; the mark is kept here for revert(). A
    # stored copy that a copy taken out of a Storage Unit stands for is no
    # longer counted; storage_retired_by is that copy's asset id (Undo).
    (22, [
        'ALTER TABLE price_corrections ADD COLUMN previous_cost_state TEXT',
        'ALTER TABLE holding_assets ADD COLUMN storage_retired_by TEXT',
    ]),
    # Phase 7c: the 5 Aug workbook is the book; a Steam copy it does not cover
    # is not counted: 'baseline' (already there on the cut-off day, hidden),
    # 'pending' (new since, waiting for you), 'kept' (counted) or 'dismissed'.
    (23, [
        'ALTER TABLE holding_assets ADD COLUMN review TEXT',
    ]),
    # The pictures phase (2026-10-09), from Portfolio 1.5.0 (steam/icons.py): a
    # picture per item name from every reply that carries one, so an item no
    # inventory read showed (the 5 Aug workbook's) still has one. The Pi's DB
    # already has this table from the 1.5.0 build (its migration 21): kept.
    (24, [
        '''CREATE TABLE IF NOT EXISTS item_icons (
               market_hash_name TEXT PRIMARY KEY,
               icon             TEXT NOT NULL,
               seen_at          INTEGER NOT NULL)''',
        "INSERT OR IGNORE INTO item_icons (market_hash_name, icon, seen_at) "
        "SELECT market_hash_name, icon, updated_at FROM holdings WHERE icon IS NOT NULL AND icon != ''",
    ]),
    # The full build (19 Oct 2026): Storage Units read through CS2's Game
    # Coordinator (steam/storage_read.py), each read kept for its report and
    # Undo; trade offers (steam/trade_offers.py); Snipes (portfolio/snipes.py);
    # and the alerts the shared pop-up shows (portfolio/alerts.py).
    (25, [
        '''CREATE TABLE storage_units (
               steamid      TEXT NOT NULL,
               unit_id      TEXT NOT NULL,
               name         TEXT,
               item_count   INTEGER,
               loaded_count INTEGER,
               read_at      INTEGER NOT NULL,
               PRIMARY KEY (steamid, unit_id))''',
        '''CREATE TABLE storage_reads (
               id           INTEGER PRIMARY KEY,
               steamid      TEXT NOT NULL,
               at           INTEGER NOT NULL,
               status       TEXT NOT NULL,
               detail_json  TEXT)''',
        'CREATE INDEX idx_storage_reads ON storage_reads(steamid, at)',
        '''CREATE TABLE trade_offers (
               steamid          TEXT NOT NULL,
               offer_id         TEXT NOT NULL,
               incoming         INTEGER NOT NULL,
               partner          TEXT,
               state            INTEGER,
               message          TEXT,
               items_give       TEXT,
               items_get        TEXT,
               time_created     INTEGER,
               time_updated     INTEGER,
               expires_at       INTEGER,
               escrow_end       INTEGER,
               first_seen_at    INTEGER NOT NULL,
               last_seen_at     INTEGER NOT NULL,
               PRIMARY KEY (steamid, offer_id))''',
        '''CREATE TABLE snipe_targets (
               id           INTEGER PRIMARY KEY,
               name         TEXT NOT NULL,
               def_index    INTEGER,
               paint_index  INTEGER,
               float_min    REAL,
               float_max    REAL,
               seeds        TEXT,
               tiers        TEXT,
               phases       TEXT,
               price_min    REAL,
               price_max    REAL,
               good_price   REAL,
               currency     TEXT,
               markets      TEXT,
               every_min    INTEGER NOT NULL DEFAULT 10,
               paused       INTEGER NOT NULL DEFAULT 0,
               position     INTEGER NOT NULL DEFAULT 0,
               created_at   INTEGER NOT NULL,
               updated_at   INTEGER NOT NULL,
               deleted_at   INTEGER,
               checked_at   INTEGER)''',
        '''CREATE TABLE snipe_hits (
               id            INTEGER PRIMARY KEY,
               target_id     INTEGER NOT NULL REFERENCES snipe_targets(id),
               market        TEXT NOT NULL,
               listing_id    TEXT NOT NULL,
               name          TEXT,
               price         REAL,
               currency      TEXT,
               float         REAL,
               paint_seed    INTEGER,
               phase         TEXT,
               tier          TEXT,
               url           TEXT,
               good          INTEGER NOT NULL DEFAULT 0,
               first_seen_at INTEGER NOT NULL,
               last_seen_at  INTEGER NOT NULL,
               UNIQUE (target_id, market, listing_id))''',
        'CREATE INDEX idx_snipe_hits_seen ON snipe_hits(last_seen_at)',
        '''CREATE TABLE alerts (
               id          INTEGER PRIMARY KEY,
               kind        TEXT NOT NULL,
               ref         TEXT NOT NULL,
               steamid     TEXT,
               title       TEXT NOT NULL,
               body        TEXT,
               url         TEXT,
               url_label   TEXT,
               detail      TEXT,
               created_at  INTEGER NOT NULL,
               seen_at     INTEGER,
               UNIQUE (kind, ref))''',
        'CREATE INDEX idx_alerts_seen ON alerts(seen_at)',
        'ALTER TABLE holding_assets ADD COLUMN storage_unit_id TEXT',
    ]),
    # Full build, Step 4 (19 Oct 2026, portfolio/trade_costs.py): a cost your
    # trades filled by itself (applied_by 'auto'), and a purchase linked to
    # its copy by name and day by itself (auto 1); both with Undo.
    (26, [
        'ALTER TABLE price_corrections ADD COLUMN applied_by TEXT',
        'ALTER TABLE venue_suggestions ADD COLUMN auto INTEGER',
    ]),
    # The Changes rework (20 Oct 2026, portfolio/timeline.py): your trade
    # history as one list, rebuilt from the tables it is read from (key ->
    # its source row), so it never holds anything they don't.
    (27, [
        '''CREATE TABLE timeline (
               id         INTEGER PRIMARY KEY,
               key        TEXT NOT NULL UNIQUE,
               steamid    TEXT,
               ts         INTEGER NOT NULL,
               kind       TEXT NOT NULL,
               source     TEXT NOT NULL,
               title      TEXT,
               items_in   TEXT NOT NULL DEFAULT '[]',
               items_out  TEXT NOT NULL DEFAULT '[]',
               amount     REAL,
               currency   TEXT,
               detail     TEXT)''',
        'CREATE INDEX idx_timeline_ts ON timeline(ts, id)',
        'CREATE INDEX idx_timeline_account ON timeline(steamid, ts)',
        'CREATE INDEX idx_timeline_kind ON timeline(kind, ts)',
    ]),
    # The platform redesign, step 1 (20 Oct 2026, portfolio/copy_costs.py): a
    # cost on each Copy (where it came from, and a recorded cost kept beside a
    # typed or workbook one), the holding's cost the average of its Copies'
    # (cost_known = how many have one), every change logged for Undo; the
    # stickers and charms a read saw (applied); watched accounts (step 2).
    # Backfill: every Copy of a costed holding gets that cost and its source
    # (one not counted, waiting or Not mine, stays without: it was never part
    # of the holding's cost), so every total stays the same, and a Copy that
    # left keeps the cost it left with; waiting proposals (not your CSV imports)
    # become per-copy costs, so they are set aside here. Questions are
    # answered by themselves from now on (owner, Q5/Q11).
    (28, [
        'ALTER TABLE holding_assets ADD COLUMN cost REAL',
        'ALTER TABLE holding_assets ADD COLUMN cost_currency TEXT',
        'ALTER TABLE holding_assets ADD COLUMN cost_source TEXT',
        'ALTER TABLE holding_assets ADD COLUMN cost_ref TEXT',
        'ALTER TABLE holding_assets ADD COLUMN cost_at INTEGER',
        'ALTER TABLE holding_assets ADD COLUMN found_cost REAL',
        'ALTER TABLE holding_assets ADD COLUMN found_currency TEXT',
        'ALTER TABLE holding_assets ADD COLUMN found_source TEXT',
        'ALTER TABLE holding_assets ADD COLUMN found_ref TEXT',
        'ALTER TABLE holding_assets ADD COLUMN applied TEXT',
        'ALTER TABLE holdings ADD COLUMN cost_known INTEGER',
        'ALTER TABLE price_corrections ADD COLUMN copy_batch TEXT',
        '''CREATE TABLE copy_cost_log (
               id          INTEGER PRIMARY KEY,
               batch       TEXT NOT NULL,
               steamid     TEXT NOT NULL,
               asset_id    TEXT NOT NULL,
               holding_id  INTEGER,
               was         TEXT NOT NULL,
               now         TEXT NOT NULL,
               why         TEXT,
               at          INTEGER NOT NULL,
               undone_at   INTEGER)''',
        'CREATE INDEX idx_copy_cost_log_batch ON copy_cost_log(batch)',
        'CREATE INDEX idx_copy_cost_log_copy ON copy_cost_log(steamid, asset_id)',
        '''CREATE TABLE watched_accounts (
               steamid     TEXT PRIMARY KEY,
               name        TEXT,
               added_at    INTEGER NOT NULL,
               updated_at  INTEGER NOT NULL)''',
        "UPDATE holding_assets SET "
        "cost = (SELECT h.buy_price FROM holdings h WHERE h.id = holding_assets.holding_id), "
        "cost_currency = (SELECT COALESCE(h.buy_currency, 'GBP') FROM holdings h WHERE h.id = holding_assets.holding_id), "
        "cost_source = (SELECT CASE WHEN h.cost_state = 'estimate' THEN 'estimate' ELSE COALESCE("
        "  (SELECT CASE c.source WHEN 'token' THEN 'token' WHEN 'token_name' THEN 'token' WHEN 'purchase' THEN 'market' "
        "          WHEN 'venue' THEN 'trade' WHEN 'unboxing' THEN 'unbox' WHEN 'trade_up' THEN 'trade_up' "
        "          WHEN 'import' THEN 'workbook' END "
        "   FROM price_corrections c WHERE c.holding_id = h.id AND c.status = 'applied' "
        "   AND abs(c.suggested_buy_price - h.buy_price) < 0.00005 ORDER BY c.applied_at DESC, c.id DESC LIMIT 1), "
        "  'typed') END FROM holdings h WHERE h.id = holding_assets.holding_id), "
        "cost_ref = 'migration:28', cost_at = CAST(strftime('%s', 'now') AS INTEGER) "
        "WHERE holding_id IN (SELECT id FROM holdings WHERE buy_price IS NOT NULL) "
        "AND COALESCE(review, '') NOT IN ('pending', 'baseline', 'dismissed')",
        "UPDATE holdings SET cost_known = CASE WHEN buy_price IS NULL THEN 0 ELSE quantity END",
        "UPDATE price_corrections SET status = 'withdrawn', withdrawn_kind = 'per_copy', "
        "withdrawn_reason = 'Costs are kept on each copy now: a recorded cost is set on its copy by itself, and one "
        "that differs from yours is shown beside it.', withdrawn_at = CAST(strftime('%s', 'now') AS INTEGER) "
        "WHERE source != 'import' AND (status = 'pending' OR (status = 'withdrawn' AND withdrawn_kind = 'holding'))",
        "INSERT INTO app_settings (key, value, updated_at) VALUES ('changes.auto', '1', "
        "CAST(strftime('%s', 'now') AS INTEGER)) ON CONFLICT(key) DO UPDATE SET value = '1', "
        "updated_at = excluded.updated_at",
    ]),
    # The platform redesign, step 4 (20 Oct 2026): Changes is your history
    # only, and an answer made by itself says so in its event's window
    # (evidence.auto, set by portfolio/auto_answers.py from now on). Marked
    # here: the first automatic run, and every answer since it was turned on
    # that you had not undone before (there was no other way to answer then:
    # each question was answered at the refresh that found it). An answer you
    # undid and gave again yourself is yours.
    (29, [
        "UPDATE inventory_changes SET evidence = json_set(CASE WHEN json_valid(evidence) THEN evidence ELSE '{}' END, "
        "'$.auto', 1) WHERE status = 'done' AND change IN ('gone', 'never_seen', 'unregistered') "
        "AND decision IN ('keep', 'sold', 'traded', 'trade_up', 'used', 'ignore') AND COALESCE(user_undone, 0) = 0 "
        "AND (id IN (SELECT CAST(j.value AS INTEGER) FROM app_settings s, json_each(s.value, '$.ids') j "
        "            WHERE s.key = 'changes.auto.batch' AND json_valid(s.value)) "
        "     OR decided_at >= (SELECT CAST(json_extract(value, '$.at') AS INTEGER) FROM app_settings "
        "                       WHERE key = 'changes.auto.batch' AND json_valid(value)))",
    ]),
    # Market Search (23 Oct 2026): a whole-market read saves a price only when
    # it changed, so its row's time is when it last changed. This keeps when a
    # read last CONFIRMED each item's price (pricing.mark_seen).
    (30, [
        '''CREATE TABLE IF NOT EXISTS price_seen (
               source           TEXT NOT NULL,
               market_hash_name TEXT NOT NULL,
               ts               INTEGER NOT NULL,
               PRIMARY KEY (source, market_hash_name)) WITHOUT ROWID''',
    ]),
    # 24 Oct 2026, the Asking price (marketplaces/asking.py): a marketplace that
    # answers for named items (DMarket) leaves out one with nothing listed. This
    # keeps when a read was asked for an item and left it out, so the item reads
    # "none listed" until a later read prices it again (pricing.mark_unlisted).
    (31, [
        '''CREATE TABLE IF NOT EXISTS price_unlisted (
               source           TEXT NOT NULL,
               market_hash_name TEXT NOT NULL,
               ts               INTEGER NOT NULL,
               PRIMARY KEY (source, market_hash_name)) WITHOUT ROWID''',
    ]),
    # 26 Oct 2026: each item's latest price on each marketplace, one row per
    # (item, marketplace, kind, window). Finding it in price_points read every
    # price ever recorded for the item (1.4 million rows on the Pi, growing every
    # day): the flags check 9 s, the first page after a start 18 s. Kept by
    # triggers, so every writer keeps it: a newer read replaces the row, and a
    # deleted latest read (compact never deletes one) is replaced by the next.
    # wkey tells no window (NULL) from any window, which the key can't hold.
    (32, [
        '''CREATE TABLE IF NOT EXISTS price_latest (
               market_hash_name TEXT NOT NULL,
               source           TEXT NOT NULL,
               kind             TEXT NOT NULL,
               wkey             TEXT NOT NULL,
               id               INTEGER NOT NULL,
               win              TEXT,
               ts               INTEGER NOT NULL,
               price            REAL NOT NULL,
               currency         TEXT NOT NULL,
               quantity         INTEGER,
               volume           INTEGER,
               PRIMARY KEY (market_hash_name, source, kind, wkey)) WITHOUT ROWID''',
        'CREATE INDEX IF NOT EXISTS idx_price_latest_id ON price_latest(id)',
        '''INSERT OR IGNORE INTO price_latest (market_hash_name, source, kind, wkey, id, win, ts, price, currency, quantity, volume)
           SELECT market_hash_name, source, kind, CASE WHEN win IS NULL THEN '-' ELSE 'w:' || win END,
                  id, win, ts, price, currency, quantity, volume
           FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY market_hash_name, source, kind, win
                                              ORDER BY ts DESC, id DESC) AS rn FROM price_points)
           WHERE rn = 1''',
        '''CREATE TRIGGER IF NOT EXISTS price_latest_ins AFTER INSERT ON price_points BEGIN
               INSERT INTO price_latest (market_hash_name, source, kind, wkey, id, win, ts, price, currency, quantity, volume)
               VALUES (NEW.market_hash_name, NEW.source, NEW.kind,
                       CASE WHEN NEW.win IS NULL THEN '-' ELSE 'w:' || NEW.win END,
                       NEW.id, NEW.win, NEW.ts, NEW.price, NEW.currency, NEW.quantity, NEW.volume)
               ON CONFLICT (market_hash_name, source, kind, wkey) DO UPDATE SET
                   id=excluded.id, win=excluded.win, ts=excluded.ts, price=excluded.price,
                   currency=excluded.currency, quantity=excluded.quantity, volume=excluded.volume
               WHERE excluded.ts > price_latest.ts OR (excluded.ts = price_latest.ts AND excluded.id > price_latest.id);
           END''',
        '''CREATE TRIGGER IF NOT EXISTS price_latest_del AFTER DELETE ON price_points
           WHEN EXISTS (SELECT 1 FROM price_latest WHERE id = OLD.id) BEGIN
               DELETE FROM price_latest WHERE id = OLD.id;
               INSERT OR IGNORE INTO price_latest (market_hash_name, source, kind, wkey, id, win, ts, price, currency, quantity, volume)
               SELECT market_hash_name, source, kind, CASE WHEN win IS NULL THEN '-' ELSE 'w:' || win END,
                      id, win, ts, price, currency, quantity, volume
               FROM price_points
               WHERE market_hash_name = OLD.market_hash_name AND source = OLD.source AND kind = OLD.kind
                     AND win IS OLD.win
               ORDER BY ts DESC, id DESC LIMIT 1;
           END''',
    ]),
    # 2 Nov 2026, the trade-detection round (reliability overhaul):
    #  * holding_assets.context: the Steam inventory context a copy was last
    #    read in. '16' is Valve's Trade Protection context (items received in
    #    a trade, for 7 days), which only a signed-in read sees; a copy last
    #    seen there is never taken for gone by a read that did not look there.
    #    protected_until: when Steam says its protection ends (NULL: not said).
    #  * steam_trades.steamid / partner: GetTradeHistory is read per account
    #    now (each account's own sign-in), so a trade knows whose it is and
    #    who with (a move between your own accounts is told from a trade).
    #  * inv_events times: Steam renders the inventory history in US Pacific
    #    time; they were read as the Pi's local time (7-8 h off). Repaired in
    #    place, with each row's dedup key recomputed so a later read of the
    #    same page stores nothing twice; the timeline rebuilds from them.
    (33, [
        'ALTER TABLE holding_assets ADD COLUMN context TEXT',
        'ALTER TABLE holding_assets ADD COLUMN protected_until INTEGER',
        # 'steamid:asset_id' of the copy this one became (portfolio/moves.py): the same item, moved to your
        # other account or given a new asset id, proven by Steam's trade history or the same float + Pattern
        'ALTER TABLE holding_assets ADD COLUMN moved_to TEXT',
        'ALTER TABLE steam_trades ADD COLUMN steamid TEXT',
        'ALTER TABLE steam_trades ADD COLUMN partner TEXT',
        'CREATE INDEX IF NOT EXISTS idx_steam_trades_new ON steam_trades(new_asset_id)',
        lambda conn: _pacific_history_times(conn),
        "DELETE FROM app_settings WHERE key='timeline.fp'",
    ]),
]

STEAM_HISTORY_TZ = 'America/Los_Angeles'


def _pacific_history_times(conn):
    """Migration 33: each inv_events row's event_ts was Steam's US Pacific
    wall-clock time read as this machine's local time (time.mktime). Read the
    wall clock back the same way and place it in Pacific time. A row whose
    corrected key is already taken is left as it was (a duplicate before)."""
    import hashlib
    import json as _json
    from datetime import datetime
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(STEAM_HISTORY_TZ)
    rows = conn.execute('SELECT id, steamid, event_ts, description, items_out, items_in FROM inv_events').fetchall()
    for r in rows:
        wall = time.localtime(r[2])
        fixed = int(datetime(*wall[:6], tzinfo=tz).timestamp())
        if fixed == r[2]:
            continue
        raw = _json.dumps([r[1], fixed, r[3], _json.loads(r[4]), _json.loads(r[5])], sort_keys=True)
        key = hashlib.sha256(raw.encode('utf-8')).hexdigest()[:32]
        conn.execute('UPDATE OR IGNORE inv_events SET event_ts=?, dedup_key=? WHERE id=?', (fixed, key, r[0]))


_init_lock = threading.Lock()


def schema_target():
    return MIGRATIONS[-1][0]


# 3 Nov 2026, "database is locked" (31 Oct-2 Nov, 20 in one minute on 1 Nov):
# every call opens and closes its own connection, so whenever the LAST one
# closed, SQLite checkpointed the whole WAL into the database and deleted it,
# holding the database exclusively meanwhile. On the SD card that took longer
# than busy_timeout, and every new connection failed at its first PRAGMA.
# Measured on a scratch DB (266 MB WAL): the last close took 8.3 s and 12 of
# 32 opens failed; with one connection kept open the close took 0.00 s and
# 579 of 579 opened. So init() keeps one idle connection open for the life of
# the process (no transaction, so it never blocks anyone); the WAL is then
# checkpointed bit by bit as it is written (SQLite's automatic PASSIVE
# checkpoint, which never blocks readers) and journal_size_limit stops the
# file staying huge once it has been fully copied.
JOURNAL_SIZE_LIMIT = 64 * 1024 * 1024
_keepers = {}


def keep_open(path=None):
    """Open (once per DB file) the idle connection described above."""
    path = os.path.abspath(path or config.db_path())
    if path in _keepers:
        return _keepers[path]
    k = sqlite3.connect(path, timeout=15, check_same_thread=False)
    k.execute('PRAGMA journal_size_limit=%d' % JOURNAL_SIZE_LIMIT)
    k.execute('SELECT 1 FROM sqlite_master LIMIT 1').fetchall()   # opens the file and the WAL index
    _keepers[path] = k
    import atexit
    atexit.register(_close_keeper, path)
    return k


def release(path=None):
    """Close the kept connection (keep_open) before the DB FILE itself is
    replaced or its -wal/-shm removed (a test restoring a raw copy): an open
    connection must not have its files swapped under it ("disk I/O error").
    The next init() opens it again. Nothing in the app replaces the file: the
    workbook import restores through SQLite's backup API, which is safe."""
    _close_keeper(os.path.abspath(path or config.db_path()))


def _close_keeper(path):
    k = _keepers.pop(path, None)
    if k is not None:
        try:
            k.close()
        except sqlite3.Error:
            pass


# 20 Nov 2026 (stage 6, owner: "yes"): 22 "database is locked" in 36 hours, on both databases, from many
# jobs at no set times, and the writes that were measured are already short (100-row chunks). Before a fix,
# find the cause: every write that waits SLOW_WRITE_S or more for the database, and every write transaction
# that holds it that long, is logged with the job or thread that made it ([DB] slow write ...).
SLOW_WRITE_S = 5.0
_WRITES = ('INSERT', 'UPDATE', 'DELETE', 'REPLACE', 'BEGIN', 'CREATE', 'DROP', 'ALTER')


def _who():
    import sys
    sched = sys.modules.get('core.scheduler')
    job = sched.in_job() if sched else None
    return f'job {job}' if job else f'thread {threading.current_thread().name}'


def _head(sql):
    return ' '.join(str(sql).split())[:90]


class _TimedConnection(sqlite3.Connection):
    """sqlite3.Connection that logs slow writes (see SLOW_WRITE_S). Nothing else changes."""
    _w0 = None
    _w_sql = None

    def _timed(self, run, sql, *a):
        write = str(sql).lstrip()[:7].upper().startswith(_WRITES)
        if not write:
            try:
                return run(sql, *a)
            finally:
                if self._w0 is not None and not self.in_transaction:     # a COMMIT/ROLLBACK statement
                    self._ended()
        fresh = not self.in_transaction
        t0 = time.monotonic()
        try:
            return run(sql, *a)
        finally:
            took = time.monotonic() - t0
            if took >= SLOW_WRITE_S:
                print(f'[DB] slow write: waited or ran {took:.1f} s ({_who()}): {_head(sql)}', flush=True)
            if fresh and self.in_transaction and self._w0 is None:
                self._w0, self._w_sql = time.monotonic(), sql      # held from when it got the database

    def execute(self, sql, *a):
        return self._timed(super().execute, sql, *a)

    def executemany(self, sql, *a):
        return self._timed(super().executemany, sql, *a)

    def _ended(self):
        if self._w0 is not None:
            held = time.monotonic() - self._w0
            if held >= SLOW_WRITE_S:
                print(f'[DB] slow write: held the database {held:.1f} s ({_who()}), from: {_head(self._w_sql)}',
                      flush=True)
            self._w0 = self._w_sql = None

    def commit(self):
        try:
            return super().commit()
        finally:
            self._ended()

    def rollback(self):
        try:
            return super().rollback()
        finally:
            self._ended()

    def __exit__(self, *exc):
        try:
            return super().__exit__(*exc)
        finally:
            if not self.in_transaction:
                self._ended()


def connect():
    """A new connection to the data folder's DB. Callers close it."""
    conn = sqlite3.connect(config.db_path(), timeout=15, check_same_thread=False, factory=_TimedConnection)
    conn.row_factory = sqlite3.Row
    # the SD card can stall for seconds while it writes back a burst (25 Oct
    # 2026: "database is locked" here, with no long write running): wait it out
    conn.execute('PRAGMA busy_timeout=15000')
    conn.execute('PRAGMA foreign_keys=ON')
    # The Pi's SD card: FULL waited for the card on every commit (5.6 ms each,
    # measured); in WAL mode (set by init()) NORMAL is safe against corruption.
    conn.execute('PRAGMA synchronous=NORMAL')
    conn.execute('PRAGMA temp_store=MEMORY')
    conn.execute('PRAGMA cache_size=-16000')   # 16 MB
    conn.execute('PRAGMA journal_size_limit=%d' % JOURNAL_SIZE_LIMIT)
    return conn


def init():
    """Create the data folder and DB if missing and run pending migrations.
    Returns the schema version. Safe to call any number of times."""
    with _init_lock:
        os.makedirs(config.data_dir(), exist_ok=True)
        conn = connect()
        try:
            conn.execute('PRAGMA journal_mode=WAL')
            conn.execute('CREATE TABLE IF NOT EXISTS schema_version '
                         '(version INTEGER PRIMARY KEY, applied_at INTEGER NOT NULL)')
            done = {r[0] for r in conn.execute('SELECT version FROM schema_version')}
            for version, statements in MIGRATIONS:
                if version in done:
                    continue
                # one transaction per migration, begun by hand: the sqlite3 module opens one only
                # before an INSERT/UPDATE/DELETE, so an ALTER TABLE first used to commit by itself
                # and a migration cut off half-way left its first columns behind (platform step 1)
                conn.execute('BEGIN IMMEDIATE')
                try:
                    for stmt in statements:
                        if callable(stmt):          # migration 33 on: a step that needs Python
                            stmt(conn)
                        else:
                            conn.execute(stmt)
                    conn.execute('INSERT INTO schema_version (version, applied_at) VALUES (?,?)',
                                 (version, int(time.time())))
                    conn.commit()
                except BaseException:
                    conn.rollback()
                    raise
            keep_open()                     # before this connection closes: see JOURNAL_SIZE_LIMIT
            return conn.execute('SELECT MAX(version) FROM schema_version').fetchone()[0]
        finally:
            conn.close()


def schema_version():
    conn = connect()
    try:
        return conn.execute('SELECT MAX(version) FROM schema_version').fetchone()[0]
    finally:
        conn.close()


def get_setting(key, default=None):
    conn = connect()
    try:
        r = conn.execute('SELECT value FROM app_settings WHERE key=?', (key,)).fetchone()
    finally:
        conn.close()
    return r['value'] if r else default


def set_setting(key, value):
    conn = connect()
    try:
        with conn:
            conn.execute('INSERT INTO app_settings (key, value, updated_at) VALUES (?,?,?) '
                         'ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at',
                         (key, None if value is None else str(value), int(time.time())))
    finally:
        conn.close()
