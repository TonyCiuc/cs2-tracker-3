#!/usr/bin/env python3
"""
CS2 Skin Tracker — Local Proxy Server
Handles CORS, fetches from Steam & CSFloat, caches in SQLite.
Run: python server.py
Then open: http://localhost:5000
"""

import http.server
import json
import sqlite3
import threading
import calendar
import time
import re
import random
import urllib.request
import urllib.parse
import urllib.error
import os
import sys
import gzip
import shutil
import math
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError as FuturesTimeoutError

# ── Load config ──
try:
    sys.path.insert(0, os.path.dirname(__file__))
    import config as _cfg
    from config import (STEAM_API_KEY, HISTORY_DAYS,
                        PORT, CACHE_PRICE_OVERVIEW, CACHE_PRICE_HISTORY,
                        CACHE_TOP_ITEMS,
    SKINPORT_ENABLED, SKINPORT_CURRENCY, SKINPORT_INTERVAL_HOURS,
    SKINPORT_SALES_INTERVAL_HOURS, SKINPORT_FEE_PERCENT,
    CSROI_ENABLED, CSROI_INTERVAL_HOURS)
except ImportError:
    print("ERROR: config.py not found. Make sure it's in the same folder as server.py")
    sys.exit(1)

# Pacing knob is optional in config.py — fall back to a fast default so an
# older config.py (without it) still starts fine. 0 disables pacing entirely.
STEAM_MAX_PER_SECOND = float(getattr(_cfg, 'STEAM_MAX_PER_SECOND', 20))
# Inventory cache bounds are read the same tolerant way, so an older config.py
# (or a user's edited copy) still starts and simply gets the defaults.
CACHE_INVENTORY      = int(getattr(_cfg, 'CACHE_INVENTORY', 86400))
CACHE_INVENTORY_MIN  = int(getattr(_cfg, 'CACHE_INVENTORY_MIN', 300))
CACHE_INVENTORY_MAX  = int(getattr(_cfg, 'CACHE_INVENTORY_MAX', 604800))
INVENTORY_STALE_MAX  = int(getattr(_cfg, 'INVENTORY_STALE_MAX', 1209600))
STEAM_ENRICH_TOP     = int(getattr(_cfg, 'STEAM_ENRICH_TOP', 8))
# priceoverview is throttled far harder than search/render — see config.py.
STEAM_PRICE_PER_MINUTE   = float(getattr(_cfg, 'STEAM_PRICE_PER_MINUTE', 10))
STEAM_PRICE_PER_HOUR     = int(getattr(_cfg, 'STEAM_PRICE_PER_HOUR', 60))
STEAM_PRICE_MAX_WAIT     = float(getattr(_cfg, 'STEAM_PRICE_MAX_WAIT', 12))
LADDER_DEADLINE_S        = 40      # 2026-10-14: a wear-ladder fetch stops after this
STEAM_MAX_CONCURRENT     = max(1, int(getattr(_cfg, 'STEAM_MAX_CONCURRENT', 2)))
STEAM_BREAKER_TRIP       = max(1, int(getattr(_cfg, 'STEAM_BREAKER_TRIP', 3)))
STEAM_BREAKER_COOLDOWN   = float(getattr(_cfg, 'STEAM_BREAKER_COOLDOWN', 600))
STEAM_BREAKER_MAX_COOLDOWN = float(getattr(_cfg, 'STEAM_BREAKER_MAX_COOLDOWN', 3600))
# Console verbosity for Steam requests: 0 quiet · 1 per live request · 2 also cache hits.
STEAM_LOG            = int(getattr(_cfg, 'STEAM_LOG', 1))

# Analysis ignores rows recorded before this. They are NOT deleted — the raw
# series stays intact — they are simply too unreliable to compare against.
def _trusted_from_ts():
    raw = getattr(_cfg, 'HISTORY_TRUSTED_FROM', None)
    if not raw:
        return 0
    try:
        return datetime.fromisoformat(str(raw)).timestamp()
    except Exception:
        print(f"[DB] HISTORY_TRUSTED_FROM is not a valid ISO datetime ({raw!r}) — ignoring")
        return 0
_TRUSTED_FROM_TS = _trusted_from_ts()

# Optional default SteamID64 / profile URL for the "My Inventory" tab. Can also
# be set in the tab itself (stored in the browser). No API key needed — the
# inventory is read from Steam's PUBLIC inventory endpoint.
STEAM_ID = str(getattr(_cfg, 'STEAM_ID', '') or '')

# Price history is stored in ONE currency so every comparison is apples to
# apples. Display currency is a frontend concern (converted via live FX); it
# must never change what lands in price_history.
HISTORY_CURRENCY = 'GBP'

from paths import rooted, ROOT as PROJECT_ROOT
import pf_bridge          # the Portfolio app under /pf/ (loaded lazily, never fatal)
import currencies         # what money can be shown in (app/currencies.py)
import request_speed      # Settings -> Request speed (presets, bounds, saved choice)
import keystore           # the ONE encrypted key store (DPAPI; data/secrets)
DB_PATH = rooted('cs2tracker.db')

# Second market source. Optional: if the module or its dependencies are missing
# the app runs exactly as before, just without Skinport columns.
try:
    import csroi as _csroi
    _CSROI_OK = True
except Exception as _e:
    _csroi = None
    _CSROI_OK = False
    print(f"[CSROI] disabled ({type(_e).__name__}: {_e})")

try:
    import skinport as _skinport
    _SKINPORT_OK = True
except Exception as _e:
    _skinport = None
    _SKINPORT_OK = False
    print(f"[SKINPORT] disabled ({type(_e).__name__}: {_e})")


# The old Portfolio / Holding Trends modules (investments, workbook_writer and
# the float/pattern valuation queue: storage, pattern_gate, valuation,
# market_history, jobs, float_inspect) were removed in the Portfolio merge
# (.scratch/portfolio-merge, step 07); portfolio/ replaces them. csfloat_adapter
# stays: floatcomps and craftvalue import it where they use it.


# ═══════════════════════════════════════════════════════
#  DATABASE SETUP
# ═══════════════════════════════════════════════════════
def _db_factory():
    """20 Nov 2026 (stage 6): the Portfolio's connection class that logs slow writes ([DB] slow write ...),
    once the Portfolio is loaded; a plain connection before that."""
    try:
        from core.db import _TimedConnection
        return _TimedConnection
    except Exception:
        return sqlite3.Connection


def get_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=15, factory=_db_factory())
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA journal_mode=WAL')  # allows concurrent reads while writing
    # wait instead of erroring on lock contention; the SD card can stall for seconds (25 Oct 2026)
    conn.execute('PRAGMA busy_timeout=15000')
    # The Pi's SD card: FULL waited for the card on every commit (5.6 ms each,
    # measured); in WAL mode NORMAL is safe against corruption (0.02 ms).
    conn.execute('PRAGMA synchronous=NORMAL')
    conn.execute('PRAGMA temp_store=MEMORY')
    conn.execute('PRAGMA cache_size=-16000')  # 16 MB
    conn.execute('PRAGMA journal_size_limit=67108864')   # see _keep_open
    return conn

# 3 Nov 2026: one idle connection kept open for the life of the process, so
# the last close never checkpoints the whole WAL while holding the database
# exclusively ("database is locked" for every other connection meanwhile;
# measured 8.3 s for a 266 MB WAL on the SD card). Same as the Portfolio's
# core/db.keep_open().
_KEEPER = {}


def _keep_open():
    if DB_PATH not in _KEEPER:
        k = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=15)
        k.execute('PRAGMA journal_size_limit=67108864')
        k.execute('SELECT 1 FROM sqlite_master LIMIT 1').fetchall()
        _KEEPER[DB_PATH] = k

def init_db():
    conn = get_db()
    _keep_open()
    c = conn.cursor()
    # API response cache
    c.execute('''CREATE TABLE IF NOT EXISTS cache (
        key       TEXT PRIMARY KEY,
        data      TEXT NOT NULL,
        fetched   INTEGER NOT NULL,
        expires   INTEGER NOT NULL
    )''')
    # Rolling price history (HISTORY_DAYS)
    c.execute('''CREATE TABLE IF NOT EXISTS price_history (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        market_hash TEXT NOT NULL,
        source      TEXT NOT NULL,
        price       REAL NOT NULL,
        volume      INTEGER,
        recorded    INTEGER NOT NULL,
        currency    TEXT
    )''')
    # migrate older DBs that predate the currency column
    cols = {r['name'] for r in c.execute('PRAGMA table_info(price_history)')}
    if 'currency' not in cols:
        c.execute('ALTER TABLE price_history ADD COLUMN currency TEXT')
        c.execute('UPDATE price_history SET currency=? WHERE currency IS NULL', (HISTORY_CURRENCY,))
    # `price` holds Steam's LOWEST ASK, which is what a buyer pays but a poor
    # measure of movement — one seller undercutting swings it several percent.
    # `median_sale` holds what the item actually sold for, which is the series
    # Steam's own price chart draws. Old rows keep NULL here; nothing can
    # backfill them, so consumers must handle the mix.
    cols = {r[1] for r in c.execute('PRAGMA table_info(price_history)')}
    if 'median_sale' not in cols:
        c.execute('ALTER TABLE price_history ADD COLUMN median_sale REAL')
        print('[DB] migrated price_history: added median_sale column')
    c.execute('CREATE INDEX IF NOT EXISTS idx_ph_hash ON price_history(market_hash, source, recorded)')
    # Findings from the daily integrity sweep. Advisory only — the sweep never
    # edits price_history, it just says what looks wrong.
    c.execute('''CREATE TABLE IF NOT EXISTS integrity_log (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        checked   INTEGER NOT NULL,
        day       TEXT NOT NULL,
        severity  TEXT NOT NULL,
        kind      TEXT NOT NULL,
        market_hash TEXT,
        detail    TEXT
    )''')
    c.execute('CREATE INDEX IF NOT EXISTS idx_integ_day ON integrity_log(day, kind)')
    # Gainers/losers snapshots
    c.execute('''CREATE TABLE IF NOT EXISTS price_snapshots (
        market_hash TEXT NOT NULL,
        source      TEXT NOT NULL,
        price       REAL NOT NULL,
        snapshot_ts INTEGER NOT NULL,
        PRIMARY KEY (market_hash, source, snapshot_ts)
    )''')
    # Small key/value store for app state that is not price data — currently
    # just "when did the user last read the digest".
    # One row per day: the market index level and what it was measured on.
    c.execute('''CREATE TABLE IF NOT EXISTS market_index (
        day        TEXT PRIMARY KEY,
        ts         INTEGER NOT NULL,
        level      REAL NOT NULL,
        basket     INTEGER,
        turnover   REAL,
        currency   TEXT
    )''')
    # Skinport price points over time. Skinport publishes no history endpoint,
    # so this is the only way a Skinport line can ever exist: one row per item
    # per sync, plus a one-time approximate seed from their window medians.
    # `approx` separates the two — a seeded point is an inference, not an
    # observation, and the chart must be able to say so.
    c.execute('''CREATE TABLE IF NOT EXISTS skinport_history (
        market_hash TEXT NOT NULL,
        ts          INTEGER NOT NULL,
        ask         REAL,
        median      REAL,
        volume      INTEGER,
        approx      INTEGER DEFAULT 0,
        currency    TEXT,
        PRIMARY KEY (market_hash, ts)
    )''')
    # Phase 9: idx_sph_hash repeated the primary key (market_hash, ts) exactly,
    # about 48 MB on the Pi; the primary key's own index serves every lookup.
    c.execute('DROP INDEX IF EXISTS idx_sph_hash')
    c.execute('''CREATE TABLE IF NOT EXISTS app_meta (
        key   TEXT PRIMARY KEY,
        value TEXT
    )''')
    # ── Investments: CSFloat price cache (also ensured by csfloat_adapter). ──
    c.execute('''CREATE TABLE IF NOT EXISTS inv_price_cache (
        key      TEXT PRIMARY KEY,
        data     TEXT NOT NULL,
        fetched  INTEGER NOT NULL,
        expires  INTEGER NOT NULL
    )''')
    conn.commit()
    conn.close()
    print(f"[DB] SQLite database ready: {DB_PATH}")

_SHARED = {}
_SHARED_LOCK = threading.Lock()


def shared_result(key, ttl, build):
    """build()'s answer, kept in memory for ttl seconds and shared by every
    request. An older answer is given at once and rebuilt on a background
    thread, one rebuild at a time (26 Oct 2026: the request that found it old
    used to wait for the rebuild, Price Gaps 2.4 s on the Pi); before there
    is one (or after shared_drop) the first request builds it and the others
    wait for it. Callers must not change what they get back."""
    with _SHARED_LOCK:
        ent = _SHARED.setdefault(key, {'at': 0.0, 'val': None, 'gen': 0, 'lock': threading.Lock()})
    if ent['val'] is not None and time.time() - ent['at'] < ttl:
        return ent['val']
    if ent['val'] is not None:
        if ent['lock'].acquire(blocking=False):      # else someone is rebuilding it already
            threading.Thread(target=_shared_rebuild, args=(key, ent, build, ent['gen']), daemon=True,
                             name='shared.rebuild').start()
        return ent['val']
    with ent['lock']:
        if ent['val'] is None or time.time() - ent['at'] >= ttl:
            ent['val'], ent['at'] = build(), time.time()
        return ent['val']


def _shared_rebuild(key, ent, build, gen):
    """shared_result's background rebuild; holds ent['lock'] (released here).
    Dropped meanwhile (shared_drop: the data changed): not kept."""
    try:
        val = build()
        if ent['gen'] == gen:
            ent['val'], ent['at'] = val, time.time()
    except Exception as e:                   # the previous answer stays; the next request tries again
        print(f'[SHARED] {key[0] if isinstance(key, tuple) else key}: rebuild failed: {type(e).__name__}: {e}', flush=True)
    finally:
        ent['lock'].release()


def shared_stale(name):
    """Mark every shared_result() answer whose key starts with `name` as due:
    the next call rebuilds it while the others still get the old answer
    (shared_drop makes them wait)."""
    with _SHARED_LOCK:
        for k in [k for k in _SHARED if k == name or (isinstance(k, tuple) and k and k[0] == name)]:
            _SHARED[k]['at'] = 0.0


def shared_drop(name):
    """Forget every shared_result() answer whose key starts with `name`: the
    next request rebuilds it (the data under it just changed)."""
    with _SHARED_LOCK:
        for k in [k for k in _SHARED if k == name or (isinstance(k, tuple) and k and k[0] == name)]:
            _SHARED[k]['val'] = None
            _SHARED[k]['gen'] = _SHARED[k].get('gen', 0) + 1


def cache_get(key, allow_stale=False):
    conn = get_db()
    row = conn.execute('SELECT data, expires FROM cache WHERE key=?', (key,)).fetchone()
    conn.close()
    if row and (allow_stale or time.time() < row['expires']):
        return json.loads(row['data'])
    return None

def cache_entry(key):
    """(data, fetched, expires) for a cache row, ignoring expiry — so a caller
    can fall back to a stale copy AND say how old it is. cache_get() alone
    cannot: it returns the data with no timestamp."""
    conn = get_db()
    row = conn.execute('SELECT data, fetched, expires FROM cache WHERE key=?',
                       (key,)).fetchone()
    conn.close()
    if not row:
        return None, None, None
    try:
        return json.loads(row['data']), row['fetched'], row['expires']
    except (ValueError, TypeError):
        return None, None, None


def cache_set(key, data, ttl_seconds):
    conn = get_db()
    now = int(time.time())
    conn.execute('INSERT OR REPLACE INTO cache VALUES (?,?,?,?)',
                 (key, json.dumps(data), now, now + ttl_seconds))
    conn.commit()
    conn.close()

def store_price(market_hash, source, price, volume=None, currency=None,
                median_sale=None):
    """Store a price datapoint and keep a HISTORY_DAYS rolling window.

    Every row records the currency it was priced in. History is only ever
    written in HISTORY_CURRENCY, but tagging makes a leak visible and
    filterable instead of silently corrupting the series — USD rows once got
    in this way and sat at 1.34x the real price, which read as a 34% rally.
    """
    currency = (currency or HISTORY_CURRENCY).upper()
    if currency != HISTORY_CURRENCY:
        return                       # never mix currencies in one series
    conn = get_db()
    now = int(time.time())
    conn.execute('INSERT INTO price_history '
                 '(market_hash,source,price,volume,recorded,currency,median_sale) '
                 'VALUES (?,?,?,?,?,?,?)',
                 (market_hash, source, price, volume, now, currency, median_sale))
    # Delete records older than HISTORY_DAYS
    cutoff = now - (HISTORY_DAYS * 86400)
    conn.execute('DELETE FROM price_history WHERE market_hash=? AND source=? AND recorded<?',
                 (market_hash, source, cutoff))
    conn.commit()
    conn.close()

def _hist_fx(target):
    """Multiplier converting a HISTORY_CURRENCY amount into `target`.

    Returns (rate, currency_actually_used). If rates are unavailable we return
    1.0 and HISTORY_CURRENCY rather than guessing — the caller then labels the
    number with the currency it really is, instead of stamping the wrong symbol
    on an unconverted value.
    """
    target = (target or HISTORY_CURRENCY).upper()
    if target == HISTORY_CURRENCY:
        return 1.0, HISTORY_CURRENCY
    fx = fetch_fx_rates('USD') or {}
    base, want = fx.get(HISTORY_CURRENCY), fx.get(target)
    if not base or not want:
        return 1.0, HISTORY_CURRENCY
    return want / base, target


def _hist_fx_by_day(target, from_ts):
    """(conv, currency) for a chart: conv(ts) is the multiplier from
    HISTORY_CURRENCY on that UTC day -- the day's own Frankfurter rate where
    one is stored (core/fx.backfill), else today's. conv.days_own counts the
    days that used their own. Charts only: signals and gainers keep ONE rate,
    or a currency swing would read as a price move."""
    rate, cur = _hist_fx(target)
    days = {} if cur == HISTORY_CURRENCY else pf_bridge.fx_day_rates(
        HISTORY_CURRENCY, cur, time.strftime('%Y-%m-%d', time.gmtime(max(0, int(from_ts)))))

    def conv(ts):
        r = days.get(time.strftime('%Y-%m-%d', time.gmtime(int(ts))))
        return r if r else rate
    conv.has_days = bool(days)
    return conv, cur


def get_price_history_db(market_hash, source='steam', days=None, currency=None):
    """Get stored price history from SQLite.

    Rows are always WRITTEN in HISTORY_CURRENCY, so `currency` converts on the
    way out. Without this the charts and the gainers/losers maths mixed a live
    EUR price against a GBP baseline and reported the exchange rate as a price
    move.
    """
    if days is None: days = HISTORY_DAYS
    conn = get_db()
    cutoff = int(time.time()) - (days * 86400)
    # Pre-cutoff rows are unreliable in BOTH price and volume (see
    # HISTORY_TRUSTED_FROM). They must not reach the gainers/losers maths, which
    # would otherwise report a ~33% "change" that was only a currency artifact.
    rows = conn.execute(
        'SELECT price, volume, recorded, median_sale FROM price_history '
        'WHERE market_hash=? AND source=? AND recorded>? AND recorded>=? '
        'AND (currency IS NULL OR currency=?) ORDER BY recorded ASC',
        (market_hash, source, cutoff, _TRUSTED_FROM_TS, HISTORY_CURRENCY)
    ).fetchall()
    conn.close()
    rate, cur = _hist_fx(currency)
    result = []
    for r in rows:
        dt = datetime.fromtimestamp(r['recorded'])
        result.append({
            'date':   dt.strftime('%b %d %Y'),
            'price':  round(r['price'] * rate, 2),
            # What the item actually SOLD for, when we have it. This is the
            # series to measure movement against; `price` is the lowest ask.
            'median': (round(r['median_sale'] * rate, 2)
                       if r['median_sale'] else None),
            'volume': r['volume'] or 0,
            # the caller needs this to say how far back it ACTUALLY measured
            'ts':     int(r['recorded']),
            # what the number above is really denominated in, so the UI cannot
            # stamp a € on a GBP value when rates are unavailable
            'currency': cur,
        })
    return result


def period_volume(days=1, category='all', limit=40, currency=None):
    """Units sold over a window, ranked — from LOCAL history, no Steam calls.

    The Volume Leaders table has only ever shown a live LISTING count, which has
    no time dimension, so its 12h/24h/7d/1month buttons could not do anything.
    This gives them something real to select: the median 24h sales figure
    recorded for each item inside the chosen window, plus how much that has
    moved against the window before it.

    Returns [] when there is not enough history, so the caller can fall back to
    the live listing view rather than showing an empty table.
    """
    now = int(time.time())
    start = now - int(days * 86400)
    prev_start = start - int(days * 86400)
    conn = get_db()
    # How far back trusted history reaches overall. This — not how sparsely a
    # given item happened to be sampled inside the window — is what decides
    # whether we can honour a 30-day request.
    _oldest = conn.execute(
        'SELECT MIN(recorded) FROM price_history WHERE source=? AND recorded>=?',
        ('steam', _TRUSTED_FROM_TS)).fetchone()[0]
    coverage = round((now - _oldest) / 86400.0, 1) if _oldest else 0.0
    rate, hist_cur = _hist_fx(currency)
    rows = conn.execute(
        'SELECT market_hash, volume, price, recorded FROM price_history '
        'WHERE source=? AND recorded>=? AND recorded>=? AND volume IS NOT NULL '
        'AND (currency IS NULL OR currency=?)',
        ('steam', prev_start, _TRUSTED_FROM_TS, HISTORY_CURRENCY)).fetchall()
    conn.close()
    cur, prev, price_now, oldest = {}, {}, {}, {}
    for r in rows:
        if r['recorded'] >= start:
            cur.setdefault(r['market_hash'], []).append(r['volume'])
            if r['market_hash'] not in price_now or r['recorded'] > price_now[r['market_hash']][0]:
                price_now[r['market_hash']] = (r['recorded'], r['price'])
            o = oldest.get(r['market_hash'])
            if o is None or r['recorded'] < o:
                oldest[r['market_hash']] = r['recorded']
        else:
            prev.setdefault(r['market_hash'], []).append(r['volume'])
    # Same name filter steam_top_items uses, so the category dropdown means the
    # same thing on both the sold and the listings view.
    out = []
    for name, vs in cur.items():
        if not cat_match(category, name):
            continue
        v = _median(vs)
        if v is None:
            continue
        pv = _median(prev.get(name, [])) if prev.get(name) else None
        chg = ((v - pv) / pv * 100.0) if pv else None
        out.append({
            'hashName': name, 'name': name,
            'volume': int(v), 'prevVolume': int(pv) if pv else None,
            'volumeChange': round(chg, 1) if chg is not None else None,
            'sellPrice': round(price_now.get(name, (0, 0))[1] * rate, 2),
            'currency': hist_cur,
            'points': len(vs),
            'spanDays': round((now - oldest.get(name, now)) / 86400.0, 1),
            # coverage is global and identical on every row; it answers "could
            # this window be honoured at all?"
            'historyDays': coverage,
        })
    # Phase 4: rank by sales on EVERY ticked marketplace that reports sales,
    # not Steam alone: Steam's 24h median plus Skinport's 24h. (DMarket,
    # CSFloat and Waxpeer give asking prices only, no sales count.) Every
    # candidate is counted, so a Skinport-heavy item is not cut by Steam first.
    # Second-source columns for the Volume Leaders table. Local read, no network.
    skinport_attach(out)
    for it in out:
        by = {'Steam': it['volume']}
        if it.get('spVol24'):
            by['Skinport'] = int(it['spVol24'])
        it['volumeBy'] = by
        it['volumeAll'] = sum(by.values())
    out.sort(key=lambda x: -x['volumeAll'])
    return out[:limit]

def _median(xs):
    xs = sorted(x for x in xs if x is not None)
    if not xs: return None
    n = len(xs)
    return xs[n//2] if n % 2 else (xs[n//2 - 1] + xs[n//2]) / 2

def market_pulse(min_days=3, recent_days=1, stale_hours=48, currency=None):
    """Detect unusual market activity from LOCAL history only — no Steam calls.

    The tell for a pump is VOLUME arriving, not price. Price alone lags and by
    the time it moves the information is worthless. So each item is compared
    against its OWN baseline (a £2 case moving 20% is noise; a £400 knife moving
    20% is an event), and the loudest flag is 'volume up, price still flat' —
    that's accumulation, i.e. before the move rather than after it.
    """
    # price_history is stored in HISTORY_CURRENCY; convert on the way out and
    # report what we actually managed to convert to.
    fx_rate, fx_cur = _hist_fx(currency)
    conn = get_db()
    rows = conn.execute(
        'SELECT market_hash, price, volume, recorded FROM price_history '
        'WHERE source=? AND recorded>? AND recorded>=? '
        'AND (currency IS NULL OR currency=?) '
        'ORDER BY market_hash, recorded ASC',
        ('steam', int(time.time()) - HISTORY_DAYS * 86400, _TRUSTED_FROM_TS,
         HISTORY_CURRENCY)).fetchall()
    conn.close()

    series = {}
    for r in rows:
        series.setdefault(r['market_hash'], []).append(
            (r['recorded'], r['price'], r['volume']))
    now_ts = time.time()

    out = []
    for name, pts in series.items():
        # Collapse to ONE point per day (median), so an item sampled 23 times on
        # a busy day and once on a quiet day still weighs both days equally.
        days = {}
        for ts, pr, vol in pts:
            d = int(ts // 86400)
            days.setdefault(d, []).append((pr, vol))
        keys = sorted(days)
        if len(keys) < min_days:
            continue
        # `recent` used to mean "the last day with any data", however old that
        # was — so an item last priced 8 days ago was still reported as a
        # current move. Anything staler than the window has no present-tense
        # read and must not be spoken about as if it did.
        newest = max(t for t, _, _ in pts)
        age_h = (now_ts - newest) / 3600.0
        if age_h > stale_hours:
            continue
        daily = [(k, _median([x[0] for x in days[k]]), _median([x[1] for x in days[k]]))
                 for k in keys]
        recent, base = daily[-recent_days:], daily[:-recent_days]
        if not recent or len(base) < 2:
            continue

        v_now, v_base = _median([d[2] for d in recent]), _median([d[2] for d in base])
        p_now, p_base = _median([d[1] for d in recent]), _median([d[1] for d in base])
        if p_now is None or not p_base:
            continue
        price_chg = (p_now - p_base) / p_base * 100.0
        # v_base == 0 with sales now is the loudest case this tab exists to
        # catch (nothing trading -> suddenly trading). It previously produced
        # None, which the scorer treated as 1.0 and filed under "quiet".
        if v_now is None:
            vol_ratio = None
        elif v_base:
            vol_ratio = v_now / v_base
        elif v_now > 0:
            vol_ratio = float(v_now)      # from a standing start
        else:
            vol_ratio = None

        # where the latest price sits inside its own window (0 = window low)
        allp = [d[1] for d in daily]
        lo, hi = min(allp), max(allp)
        # No range at all means there is no position to report. Returning 50
        # here implied "mid-range", which is a claim the data cannot support.
        pctile = ((daily[-1][1] - lo) / (hi - lo) * 100.0) if hi > lo else None
        span_h = len(keys) * 24.0

        vr = vol_ratio or 1.0
        if   vr >= 2.0 and abs(price_chg) < 5:  sig, score = 'accumulation', 100 + vr * 12
        elif vr >= 1.8 and price_chg >= 8:      sig, score = 'pumping',       80 + vr * 10 + price_chg
        elif vr >= 1.8 and price_chg <= -8:     sig, score = 'dumping',       60 + vr * 8
        elif price_chg >= 15:                   sig, score = 'price spike',   50 + price_chg
        elif price_chg <= -15:                  sig, score = 'price drop',    40 + abs(price_chg)
        elif vr >= 1.5:                         sig, score = 'busy',          30 + vr * 5
        else:                                   sig, score = 'quiet',         max(0, vr * 3)

        # honesty: a verdict from 4 days is a hint, not a signal — say so
        nd = len(keys)
        conf = 'high' if nd >= 21 else 'medium' if nd >= 10 else 'low'

        out.append({
            'name': name, 'signal': sig, 'score': round(score, 1),
            # These come straight out of price_history, which is ALWAYS
            # HISTORY_CURRENCY. Saying so stops the UI guessing: it used to run
            # them through a USD->GBP converter and showed every pulse price 26%
            # low (Revolver Case as £2.28 against Steam's £3.12).
            'currency': fx_cur,
            'price': round(daily[-1][1] * fx_rate, 2), 'price_change': round(price_chg, 1),
            'volume_now': int(v_now) if v_now is not None else None,
            'volume_base': int(v_base) if v_base is not None else None,
            'volume_ratio': round(vol_ratio, 2) if vol_ratio else None,
            'percentile': (round(pctile) if pctile is not None else None),
            'points': len(pts), 'days': nd, 'confidence': conf,
            'age_hours': round(age_h, 1), 'last_seen': int(newest),
            'spark': [round(d[1], 2) for d in daily[-30:]],
        })
    out.sort(key=lambda x: -x['score'])
    return out

# ═══════════════════════════════════════════════════════
#  LIQUIDITY SCORE  (roadmap #3)
# ═══════════════════════════════════════════════════════

def liquidity_score(volume24h, listed, volume_known=True):
    """How fast could you actually get OUT of this item?

    Both inputs are already fetched, so this costs ZERO extra Steam requests:
      volume24h  units sold in 24h        — priceoverview
      listed     listings on the market   — search/render `sell_listings`

    Price alone hides exit risk: a £500 skin selling twice a week and one
    selling 40x a day are completely different assets.

    QUEUE — days to clear = listed / volume24h. Deliberately scale-free so a
    knife and a case are comparable; scoring on raw volume instead would rank
    every knife as terrible purely because cases trade 100k a day.

    CAPACITY — absolute volume, as a multiplier. A 2-listed / 1-sold item
    clears in "2 days" on paper but can only absorb ONE unit a day, so a
    flattering ratio on a dead market must not read as liquid.

    Returns None when volume is UNKNOWN (a rate-limited lookup), which is not
    the same as illiquid — see the volumeKnown flag set in _enrich().

    Calibrated against 31 real items from this app's own cache: volume spanned
    0–125,793/day, listings 1–651,138, days-to-clear 1.4–7.5.
    """
    if not volume_known or volume24h is None or listed is None:
        return None
    try:
        v, n = float(volume24h), float(listed)
    except (TypeError, ValueError):
        return None
    # Python's json module parses Infinity/NaN by default, so a malformed or
    # hostile response can put them here. Unguarded they reached int() and threw
    # OverflowError/ValueError, which turned one bad row into a 500 for the whole
    # trending list.
    if not (math.isfinite(v) and math.isfinite(n)) or n < 0:
        return None
    if v <= 0:
        return {'days': None, 'score': 0, 'band': 'frozen',
                'why': 'nothing sold in the last 24h'}
    days = (n / v) if n > 0 else 0.0

    # Queue score on a log curve (half a day -> 100, 60 days -> 0). Log because
    # 1 vs 3 days matters far more than 40 vs 42.
    d = max(days, 0.5)
    queue = max(0.0, min(100.0, 100.0 * (1.0 - math.log10(d / 0.5) / math.log10(120.0))))

    # Capacity reaches full weight around 200/day; a 1-a-day item keeps only a
    # tenth of its queue score.
    cap = min(1.0, math.log10(v + 1) / 2.3)
    score = int(round(queue * (0.10 + 0.90 * cap)))

    # Band is derived FROM the score, never computed independently — otherwise
    # the label and the sort order disagree (an item labelled "fast" could rank
    # below one labelled "moderate", which an earlier revision of this did).
    band = ('instant'  if score >= 70 else
            'fast'     if score >= 55 else
            'moderate' if score >= 35 else
            'slow'     if score >= 18 else
            'frozen')

    if n <= 0:
        why = f'{int(v)} sold in 24h with nothing listed against you'
    elif days < 1:
        why = f'{int(v)}/day sold vs {int(n)} listed — under a day to clear'
    else:
        why = f'{int(n)} listed, {int(v)}/day sold — about {days:.1f} days to clear'
    if v < 20:
        why += f'; thin market at {int(v)}/day'
    return {'days': round(days, 1), 'score': score, 'band': band, 'why': why}


def liquidity_all(steam, sp):
    """Exit speed across every marketplace that reports sales (Steam and
    Skinport; the others give asking prices only): the same score, on both
    markets' 24h sales and listings together. steam = liquidity_score()'s
    inputs as (volume24h, listed); sp = Skinport's row (vol24, listed) or None.
    Steam's own figure when Skinport has none or is unticked; kept beside it
    as 'steam' so the two can be told apart."""
    v, n = steam
    alone = liquidity_score(v, n, volume_known=True)
    if alone is None or not sp or sp.get('vol24') is None or not _skinport_shown():
        return alone
    both = liquidity_score(float(v) + float(sp['vol24'] or 0), float(n) + float(sp.get('listed') or 0))
    if both is None:
        return alone
    both['why'] += f" (Steam {int(float(v))} + Skinport {int(sp['vol24'] or 0)} sold in 24h)"
    both['steam'] = alone
    return both

# ═══════════════════════════════════════════════════════
#  PRICE PERCENTILE  (roadmap #5)
# ═══════════════════════════════════════════════════════

def price_percentile(market_hash, days=30, min_days=3, min_range_pct=2.0,
                     currency=None):
    """Where does today's price sit inside its OWN recent range?

    Reads local price_history only — ZERO Steam requests.

    "−15% today" is meaningless if the thing pumped 60% last week. This answers
    the missing half: near 0 means it is at the bottom of its own recent range,
    near 100 means the top.

    Returns None rather than a number when the answer would be noise:
      * fewer than `min_days` distinct days recorded
      * the range is flatter than `min_range_pct` (a £4.00–£4.02 item has no
        meaningful "position"; every reading would be 0 or 100 off rounding)

    market_pulse() computes a similar figure but falls back to 50.0 when
    high == low, which reads as "mid-range" when there is in fact no range at
    all. Unknown is deliberately not the middle here.
    """
    cutoff = int(time.time()) - days * 86400
    conn = get_db()
    try:
        # COALESCE prefers the median SALE price and falls back to the lowest
        # ask for rows recorded before the app started saving it. The ask series
        # swings on a single seller undercutting — measured at 17% of price on
        # Spectrum Case — which inflates the range and pushes every reading
        # toward the extremes. The median is the series Steam's chart draws.
        rows = conn.execute(
            'SELECT COALESCE(median_sale, price) AS price, recorded FROM price_history '
            'WHERE market_hash=? AND source=? AND recorded>? AND recorded>=? '
            'AND (currency IS NULL OR currency=?) ORDER BY recorded ASC',
            (market_hash, 'steam', cutoff, _TRUSTED_FROM_TS,
             HISTORY_CURRENCY)).fetchall()
    finally:
        conn.close()
    if not rows:
        return None

    # One point per day (median), so an item sampled 20 times on a busy day
    # doesn't outweigh a quiet day — same collapsing market_pulse uses.
    buckets = {}
    for r in rows:
        buckets.setdefault(int(r['recorded'] // 86400), []).append(r['price'])
    keys = sorted(buckets)
    if len(keys) < min_days:
        return None
    daily = [_median(buckets[k]) for k in keys]
    daily = [d for d in daily if d is not None and math.isfinite(d) and d > 0]
    if len(daily) < min_days:
        return None

    lo, hi, cur = min(daily), max(daily), daily[-1]
    if lo <= 0 or (hi - lo) / lo * 100.0 < min_range_pct:
        return None                       # effectively flat — no position to report

    # `cur` is TODAY'S MEDIAN, which is the right basis for a position inside a
    # daily range — but it is not "now". On a day sampled at 11:53 (1.23),
    # 13:47 (1.20) and 20:53 (1.27) it is 1.23, the middle reading, while the
    # card beside it showed the newest one. Two numbers, both called the
    # current price, differing by 5%. Report the latest reading separately so
    # the UI can label each for what it is.
    latest_row = rows[-1]

    pct = (cur - lo) / (hi - lo) * 100.0
    pct = max(0.0, min(100.0, pct))
    nd = len(keys)
    band = ('bottom' if pct <= 15 else 'low' if pct <= 35 else
            'mid' if pct < 65 else 'high' if pct < 85 else 'top')
    # Same rule as everywhere else: convert out of HISTORY_CURRENCY and say
    # what the numbers ended up in, so the UI never has to guess.
    fx_rate, fx_cur = _hist_fx(currency)
    return {
        'pct': round(pct),
        'currency': fx_cur,
        'low': round(lo * fx_rate, 2), 'high': round(hi * fx_rate, 2),
        'current': round(cur * fx_rate, 2),
        'latest': round(latest_row['price'] * fx_rate, 2),
        'latestAt': int(latest_row['recorded']),
        'days': nd, 'window': days, 'band': band,
        # 3 days is a hint, not a verdict — say so rather than implying rigour.
        'confidence': 'high' if nd >= 14 else 'medium' if nd >= 7 else 'low',
    }


# ═══════════════════════════════════════════════════════
#  WEAR-BAND ECONOMICS  (roadmap #13)
# ═══════════════════════════════════════════════════════
# The five exteriors are fixed float ranges, but a skin only exists inside its
# OWN cap range, so most skins cannot reach all five — and where a band's
# window is narrow, that band is scarce and carries a premium the float rank
# alone never shows.
#
# Reads catalog.json + local price history. Fetching a missing band's price is
# opt-in per call and never happens on a page load.
WEAR_BANDS = (
    ('Factory New',    0.00, 0.07),
    ('Minimal Wear',   0.07, 0.15),
    ('Field-Tested',   0.15, 0.38),
    ('Well-Worn',      0.38, 0.45),
    ('Battle-Scarred', 0.45, 1.00),
)
_WEAR_RX = re.compile(r'^(.*?)\s*\((' + '|'.join(w for w, _, _ in WEAR_BANDS) + r')\)\s*$')

# A band whose window is thinner than this is a rounding artefact of the caps,
# not a tradable exterior: AK-47 | Bloodsport caps at 0.45, and Battle-Scarred
# starts at 0.45, so its "BS" is a zero-wide window that does not exist.
_MIN_BAND_WIDTH = 0.001

# A band Steam has no price for is remembered, so an item whose caps we do not
# know cannot cost a request for the same dead exterior on every single visit.
_WEAR_MISS_KEY = 'wearmiss::'
_WEAR_MISS_TTL = 14 * 86400


def split_wear(market_hash_name):
    """'AK-47 | Redline (Field-Tested)' -> ('AK-47 | Redline', 'Field-Tested').

    Returns (name, None) when the name carries no exterior — cases, stickers,
    charms and knives-without-wear all land here and have no bands at all.
    """
    m = _WEAR_RX.match(market_hash_name or '')
    if not m:
        return (market_hash_name or '').strip(), None
    return m.group(1).strip(), m.group(2)


_FLOAT_CAPS = {'mtime': None, 'map': {}}


def float_caps_index():
    """{base skin name: (min, max)} from catalog.json, reloaded when it changes."""
    try:
        mt = os.path.getmtime(CATALOG_PATH)
    except OSError:
        return {}
    if _FLOAT_CAPS['mtime'] == mt:
        return _FLOAT_CAPS['map']
    out = {}
    try:
        with open(CATALOG_PATH, encoding='utf-8') as fh:
            cat = json.load(fh)
        for sk in cat.get('skins') or []:
            nm = sk.get('n')
            mn, mx = sk.get('mn'), sk.get('mx')
            if nm and mn is not None and mx is not None:
                out[nm] = (float(mn), float(mx))
    except Exception as e:
        print(f'[WEAR] could not read float caps: {type(e).__name__}: {e}')
        return _FLOAT_CAPS['map']
    _FLOAT_CAPS['mtime'] = mt
    _FLOAT_CAPS['map'] = out
    _PHASE_CAPS.clear()          # derived from the index; must not outlive it
    return out


# Steam prefixes a market_hash_name with any of these; catalog.json stores the
# plain skin name. They price separately but share the skin's float caps.
#
# The star is the one that mattered: it is on EVERY knife and glove, and
# omitting it made 334 of 544 tracked names fall back to a 0.00-1.00 cap range,
# which made all five exteriors look possible and sent requests for three that
# cannot exist. Knives are exactly the items with the tightest caps.
_NAME_PREFIXES = ('\u2605 ', 'StatTrak\u2122 ', 'Souvenir ')


def _base_skin_name(name):
    """('★ StatTrak™ Talon Knife | Tiger Tooth') -> ('Talon Knife | Tiger Tooth', '★ StatTrak™')

    Strips repeatedly, because the real forms combine: "★ StatTrak™ Karambit …".
    """
    n = (name or '').strip()
    found = []
    changed = True
    while changed:
        changed = False
        for pre in _NAME_PREFIXES:
            if n.startswith(pre):
                found.append(pre.strip())
                n = n[len(pre):].lstrip()
                changed = True
    return n, (' '.join(found) if found else None)


# Kept as an alias: float_rarity and wear_windows both called it by the old
# name, and nothing else should have to care that it grew.
_stat_trak_base = _base_skin_name


_PHASE_CAPS = {}


def _phase_caps(plain, idx):
    """Caps for a skin the catalog only stores per phase.

    Steam's market name for a Doppler carries no phase — it is
    "★ Bayonet | Doppler (Factory New)" — while catalog.json lists
    "Bayonet | Doppler (Phase 1)", "(Ruby)", "(Black Pearl)" and so on. Every
    phase of a given knife shares one cap range (verified across the catalog),
    so the union of them is exact rather than a guess; it is computed as a
    union anyway so an unexpected outlier widens the range instead of
    narrowing it, which would wrongly rule an exterior out.
    """
    if plain in _PHASE_CAPS:
        return _PHASE_CAPS[plain]
    stem = plain + ' ('
    found = [v for k, v in idx.items() if k.startswith(stem)]
    caps = (min(c[0] for c in found), max(c[1] for c in found)) if found else None
    _PHASE_CAPS[plain] = caps
    return caps


def wear_windows(base_name):
    """Which bands this skin can exist in, and how wide each window is.

    Zero Steam requests, zero database reads — pure catalog arithmetic.
    """
    plain, _ = _base_skin_name(base_name)
    idx = float_caps_index()
    caps = idx.get(plain) or idx.get(base_name) or _phase_caps(plain, idx)
    lo, hi = caps if caps else (0.0, 1.0)
    out = []
    for wear, wlo, whi in WEAR_BANDS:
        a, b = max(lo, wlo), min(hi, whi)
        width = round(b - a, 4)
        exists = width >= _MIN_BAND_WIDTH
        out.append({
            'wear': wear,
            'bandMin': wlo, 'bandMax': whi,
            'floatMin': round(a, 4) if exists else None,
            'floatMax': round(b, 4) if exists else None,
            'width': width if exists else 0.0,
            'fullWidth': round(whi - wlo, 4),
            # What share of this exterior's normal span the skin can actually
            # occupy. A Factory New that only spans 0.06-0.07 is one seventh of
            # a normal FN window, so FN copies are correspondingly scarce.
            'windowPct': (round(width / (whi - wlo) * 100, 1) if exists else 0.0),
            'exists': exists,
        })
    return {'base': base_name, 'caps': {'min': lo, 'max': hi},
            'capped': bool(caps) and (lo > 0 or hi < 1.0),
            'known': bool(caps), 'bands': out}


def _local_band_price(name):
    """Latest recorded price for one exact market_hash_name, with its age.

    Prefers the median SALE, same rule as everywhere else — a lowest ask on a
    liquid item is a quote with a shelf life of seconds and must never anchor a
    comparison between bands.
    """
    conn = get_db()
    try:
        r = conn.execute(
            'SELECT COALESCE(median_sale, price) AS v, median_sale, recorded '
            'FROM price_history WHERE market_hash=? AND source=? AND currency=? '
            'ORDER BY recorded DESC LIMIT 1', (name, 'steam', HISTORY_CURRENCY)).fetchone()
    finally:
        conn.close()
    if not r or not r['v']:
        return None
    return {'price': round(r['v'], 2),
            'basis': 'median' if r['median_sale'] else 'ask',
            'at': int(r['recorded']),
            'ageHours': round((time.time() - r['recorded']) / 3600.0, 1)}


# ── Extreme floats ───────────────────────────────────────────────────
# Where the wear ladder stops being able to tell you anything.
#
# A band price covers the whole exterior. Below this share of its band an item
# is not "a Factory New" in any pricing sense — it is a collector item whose
# comparables are a handful of sales a year, most of them private.
_TAIL_SHARE = 0.05          # bottom (or top) 5% of the band's float window
_TAIL_ABS   = 0.005         # or simply an absolute sub-0.005 float


def float_rarity(base_name, wear, value):
    """How unusual is this float, as a RANK — never as a price.

    Percentages assume floats are distributed evenly inside a band. That is an
    approximation (Valve weights the wear tiers themselves), so the figure is
    reported as "roughly", and it is only ever used to say how far into the
    tail something sits — never to derive a value.
    """
    if value is None or not wear:
        return None
    span = next((b for b in WEAR_BANDS if b[0] == wear), None)
    if not span:
        return None
    _idx = float_caps_index()
    _plain = _base_skin_name(base_name)[0]
    caps = _idx.get(_plain) or _phase_caps(_plain, _idx) or (0.0, 1.0)
    lo = max(caps[0], span[1])
    hi = min(caps[1], span[2])
    if hi <= lo:
        return None
    within = min(1.0, max(0.0, (value - lo) / (hi - lo)))
    # position across the skin's ENTIRE possible range, which is what a
    # collector actually cares about
    full = ((value - caps[0]) / (caps[1] - caps[0])
            if caps[1] > caps[0] else None)
    tail = (within <= _TAIL_SHARE or within >= (1 - _TAIL_SHARE)
            or value <= _TAIL_ABS)
    high_end = within >= (1 - _TAIL_SHARE)
    # "roughly 1 in N" of this exterior, on the even-distribution assumption
    share = (1 - within) if high_end else within
    one_in = int(round(1 / share)) if share > 0 else None
    return {
        'float': value,
        'wear': wear,
        'bandMin': round(lo, 4), 'bandMax': round(hi, 4),
        'withinBandPct': round(within * 100, 3),
        'withinSkinPct': (round(full * 100, 3) if full is not None else None),
        'tail': bool(tail),
        'end': 'high' if high_end else 'low',
        'oneIn': one_in,
        # The whole point: on a tail float the band price does not describe the
        # item — but the DIRECTION matters and is opposite at each end. A
        # 0.0004 Factory New is worth more than the band (floor); a 0.0699 is
        # the worst Factory New there is and sells at or under it (ceiling).
        'bandPriceApplies': not tail,
        'bandPriceIs': ('fair' if not tail else 'ceiling' if high_end else 'floor'),
        'assumption': 'even distribution inside the exterior',
    }


def float_comparables(market_hash_name, value, window=None, limit=12):
    """Real listings near this float, from the one source that exposes float.

    Steam never attaches a float to a market listing, so this is CSFloat or
    nothing. Requires the user's own CSFloat key in .env; without it this
    returns `unavailable` and the UI says so rather than guessing.

    The window widens with the float: +-25% of the value, floored at 0.0005,
    so a 0.0004 gets a meaningfully tight window while a 0.20 does not get an
    absurdly narrow one.
    """
    try:
        return _float_comparables(market_hash_name, value, window, limit)
    except Exception as e:          # 2026-10-14: always an answer with a reason, never a 500
        return {'status': 'unavailable', 'reason': f'CSFloat lookup failed ({type(e).__name__}).'}


def _float_comparables(market_hash_name, value, window, limit):
    if value is None:
        return {'status': 'unavailable', 'reason': 'no float on this item'}
    w = window if window is not None else max(0.0005, abs(value) * 0.25)
    # 2026-10-14: the Portfolio's CSFloat key and client first (one shared
    # wait and window, two taps = one request, 20 s at most); the tracker's
    # own .env key only when the Portfolio has none.
    res = pf_bridge.csfloat_listings(market_hash_name, max(0.0, value - w), value + w, limit)
    if res is None:
        try:
            from csfloat_adapter import fetch_listings, has_api_key
        except Exception as e:
            return {'status': 'unavailable', 'reason': f'{type(e).__name__}: {e}'}
        if not has_api_key():
            return {'status': 'unavailable',
                    'reason': 'No CSFloat key yet. Add your CSFloat key in Settings '
                              '(Marketplaces) to see listings near this float.'}
        res = fetch_listings(market_hash_name, min_float=max(0.0, value - w),
                             max_float=value + w, limit=limit)
    if res.get('status') != 'ok':
        return {'status': 'unavailable', 'reason': res.get('reason', 'lookup failed')}
    rate, fx_src = pf_bridge.usd_to_gbp(), 'ECB (Frankfurter)'
    if not rate:
        # get_usd_to_gbp returns (rate, source), not a bare float. Unpacking it as
        # one multiplied a string by a float and 500'd the route.
        try:
            from csfloat_adapter import get_usd_to_gbp
            rate, fx_src = get_usd_to_gbp()
        except Exception:
            rate, fx_src = None, None
    if not isinstance(rate, (int, float)) or not rate or rate <= 0:
        rate = None
    out = []
    for l in (res.get('listings') or [])[:limit]:
        it = l.get('item') or {}
        cents = l.get('price')
        out.append({
            'float': it.get('float_value'),
            'paintSeed': it.get('paint_seed'),
            'usd': round(cents / 100.0, 2) if cents else None,
            'gbp': (round(cents / 100.0 * rate, 2) if (cents and rate) else None),
        })
    out.sort(key=lambda r: (r['float'] is None, r['float']))
    return {
        'status': 'ok',
        'window': [round(max(0.0, value - w), 6), round(value + w, 6)],
        'count': len(out),
        'listings': out,
        'source': 'CSFloat',
        'fx': fx_src,
        'fetchedTs': res.get('fetched_ts'),
        'cacheAgeS': res.get('cache_age_s'),
        # Even this is only the part of the market that is listed publicly.
        'caveat': ('Buy-now listings only. The lowest floats are mostly traded '
                   'privately at negotiated prices, which no public feed records.'),
    }


_list_lock = threading.Lock()
_list_last = [0.0]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_list_opener = urllib.request.build_opener(_NoRedirect)


def _steam_listing_get(url):
    """One Steam listing page for steam_listings: (text, status, location).
    A redirect comes back with its location (Steam sends an item's name to
    its listing group). Behind STEAM_LIST_BREAKER, at most one every
    STEAM_LIST_GAP_S seconds."""
    if not STEAM_LIST_BREAKER.allow():
        return None, 429, None
    with _list_lock:
        wait = _list_last[0] + STEAM_LIST_GAP_S - time.time()
        if wait > 0:
            time.sleep(wait)
        _list_last[0] = time.time()
        t0 = time.time()
        text, status, loc = _listing_curl(url) if shutil.which('curl') else _listing_urllib(url)
    STEAM_LIST_BREAKER.record(429 if status == 429 else 200 if status in (200, 301, 302) else status)
    _log_steam('listing', urllib.parse.unquote(url.rsplit('/', 1)[-1])[:44],
               200 if status in (301, 302) else status,             # a redirect to its group is the answer
               int((time.time() - t0) * 1000))
    return text, status, loc


def _listing_curl(url):
    """Through curl: Steam's listing page answers Python's own client 429 every
    time (measured 24 Oct 2026, any User-Agent) and curl 200 / 302."""
    import subprocess
    try:
        p = subprocess.run(['curl', '-s', '--compressed', '-m', '25', '-A', BROWSER_HEADERS['User-Agent'],
                            '-H', 'Accept-Language: en-GB,en;q=0.9', '-w', '\n%{http_code} %{redirect_url}', url],
                           capture_output=True, timeout=30)
        body, _, tail = p.stdout.decode('utf-8', 'replace').rpartition('\n')
        code, _, loc = tail.partition(' ')
        status = int(code or 0)
        return (body if status == 200 else None), status, (loc.strip() or None)
    except Exception:
        return None, 0, None


def _listing_urllib(url):
    hdr = dict(BROWSER_HEADERS, Accept='text/html,application/xhtml+xml')
    try:
        with _list_opener.open(urllib.request.Request(url, headers=hdr), timeout=25) as r:
            raw = r.read()
            if r.info().get('Content-Encoding') == 'gzip':
                raw = gzip.decompress(raw)
            return raw.decode('utf-8', 'replace'), 200, None
    except urllib.error.HTTPError as e:
        return None, e.code, e.headers.get('Location')
    except Exception:
        return None, 0, None


def inspect_listings(market_hash_name):
    """Market Search's Inspect: the cheapest Steam Market listings of one
    item, each with its float, pattern, stickers, pictures and an Inspect in
    Game link (app/steam_listings.py), prices in GBP. Never raises."""
    import steam_listings
    try:
        res = steam_listings.listings(market_hash_name, _steam_listing_get)
        if res.get('status') != 'ok':
            return res
        rates = {'GBP': 1.0}
        out = []
        for l in res['listings']:
            cur = l.get('currency')
            if cur and cur not in rates:
                rates[cur] = (pf_bridge.fx_rates(cur) or {}).get('GBP')
            gbp = round(l['price'] * rates[cur], 2) if l.get('price') and cur and rates.get(cur) else None
            out.append(dict(l, gbp=gbp))
        return dict(res, listings=out)
    except Exception as e:
        return {'status': 'unavailable', 'reason': f'Steam\'s listings could not be read ({type(e).__name__}).'}


# 1 Nov 2026 (owner: "the servers kept disconnecting me, i'm done with the server side
# inspecting skin"): inspecting is the 3D viewer (3d.chainskins.net's embed, framed by
# the page). Inspect on a server and Inspect in game are gone.
def viewer3d(market_hash_name):
    """What the 3D viewer is told to show for one item (steam/itemlist.viewer):
    {status: 'ok', kind, def, paints, mn, mx | id}, or {status: 'none'|'wait',
    reason}. Local only: sends nothing, except that item list copies kept
    before the viewer's numbers start the item list's hourly read now."""
    try:
        il = _itemlist()
        v = il.viewer(market_hash_name)
        if v:
            return dict(v, status='ok')
        if il.missing():
            from steam import icons
            icons.list_job()
            return {'status': 'wait', 'reason': 'The CS2 item list is being read for the 3D viewer. '
                                                'Try again in a few minutes.'}
        return {'status': 'none', 'reason': 'The 3D viewer has no model for this kind of item '
                                            '(a case, a key, graffiti or a music kit).'}
    except Exception as e:
        return {'status': 'none', 'reason': f'The item could not be looked up ({type(e).__name__}).'}


def viewer3d_parts(kind, q):
    """Stickers or charms by name, for a Preview (steam/itemlist.parts)."""
    if kind not in ('sticker', 'charm'):
        return []
    try:
        return _itemlist().parts(kind, q)
    except Exception:
        return []


def viewer3d_preview(params):
    """A Preview's inspect link (app/inspect_link.preview) from the numbers
    the viewer window was set to: def, paint, float, seed, stickers
    ("id~slot~wear,..."), charm ("id~pattern"). -> {status, inspect | reason}"""
    import inspect_link

    def num(v, cast):
        try:
            return cast(v) if v not in (None, '') else None
        except (TypeError, ValueError):
            return None
    stickers, charms = [], []
    for part in [x for x in (params.get('stickers') or '').split(',') if x][:inspect_link.MAX_STICKERS + 1]:
        f = (part.split('~') + ['', '', ''])[:3]
        stickers.append({'id': num(f[0], int), 'slot': num(f[1], int) or 0, 'wear': num(f[2], float)})
    if params.get('charm'):
        f = (params['charm'].split('~') + [''])[:2]
        charms.append({'id': num(f[0], int), 'slot': 0, 'pattern': num(f[1], int)})
    if any(x['id'] is None for x in stickers + charms):
        return {'status': 'bad', 'reason': 'A sticker or charm is not one the list knows.'}
    link = inspect_link.preview(num(params.get('def'), int), num(params.get('paint'), int) or 0,
                                num(params.get('float'), float), num(params.get('seed'), int), stickers, charms)
    return {'status': 'ok', 'inspect': link} if link else {
        'status': 'bad', 'reason': 'Those numbers don\'t make an item (float 0-1, pattern 0-1000, '
                                   'at most five stickers and one charm).'}


# 1 Nov 2026 (owner: in the item window "recomend it's a good time to buy, sell or wait ... without making a
# bad mistake"; he chose Cautious, weeks to two months, Steam's whole sales history read for any item opened):
# portfolio/advice.py judges from every ticked marketplace's prices in pounds and Skinport's real sales (cash
# both); Steam's history is asked for (read when its hourly budget allows) for the chart.
def _skinport_sales_of(name):
    """Skinport's sales of one item: {v7_median, v7_volume, v30_..., v90_...} in pounds, or None."""
    conn = get_db()
    try:
        r = conn.execute('SELECT * FROM skinport_sales WHERE market_hash=?', (name,)).fetchone()
    except sqlite3.Error:
        r = None
    finally:
        conn.close()
    if not r or (r['currency'] or 'GBP') != 'GBP':
        return None
    return {k: r[k] for k in ('v7_median', 'v7_volume', 'v30_median', 'v30_volume', 'v90_median', 'v90_volume')}


def item_advice(name):
    """-> {status: 'ok', name, buy, sell, primary, facts, listings, steam, steam_history, currency: 'GBP'}
    or {status: 'unavailable', reason}"""
    d = (all_prices([name], 'both', 'GBP', confirmed=True) or {}).get(name) or {}
    res = pf_bridge.item_advice(name, d.get('rows') or [], _skinport_sales_of(name))
    if res is None:
        return {'status': 'unavailable', 'reason': 'The Portfolio is still starting. Try again in a minute.'}
    res.update(status='ok', name=name, currency='GBP', steam_history=pf_bridge.steam_history_want(name))
    return res


def float_search(market_hash_name, lo, hi):
    """30 Oct 2026, Floats (owner: "if there is an item that has such float or
    fits in that specific float, I wish for that float to be added and
    highlighted from the specific market"): one item's listings with a float
    in [lo, hi] on CSFloat,
    DMarket and Waxpeer (marketplaces/floats.py), prices in GBP, cheapest
    first, and one line a marketplace (how many, or why none). Steam's come
    from /api/inspect; the page puts both together. Never raises."""
    try:
        res = pf_bridge.floats(market_hash_name, lo, hi)
        if res is None:
            return {'status': 'unavailable', 'reason': 'The Portfolio is still starting. Try again in a minute.'}
        rate = pf_bridge.usd_to_gbp()
        rows, markets = [], []
        for mid, r in res['found'].items():
            m = {'id': mid, 'label': r.get('label') or mid, 'status': r.get('status'), 'reason': r.get('reason'),
                 'scanned': r.get('scanned'), 'ranged': bool(r.get('ranged')), 'count': 0}
            for x in r.get('rows') or []:
                gbp = round(x['price'] * rate, 2) if rate else None
                rows.append(dict(x, label=m['label'], gbp=gbp))
                m['count'] += 1
            markets.append(m)
        rows.sort(key=lambda x: (x['gbp'] is None, x['gbp'] if x['gbp'] is not None else x['price'], x['float']))
        pf_bridge.float_deals_mark(market_hash_name, rows)     # 1 Nov 2026: cheap for its float, and kept
        return {'status': 'ok', 'name': market_hash_name, 'lo': lo, 'hi': hi, 'listings': rows, 'markets': markets,
                'looks': res['looks']}
    except Exception as e:
        return {'status': 'unavailable', 'reason': f'The floats could not be read ({type(e).__name__}).'}


def wear_ladder(market_hash_name, currency=None, fetch=False, max_fetch=5,
                own_float=None, refresh=False):
    """Price every wear band of one skin, and the cliff between them.

    Three modes, in ascending cost:

      default        catalog + local history only. Zero Steam requests. This is
                     what a page load uses.
      fetch=True     look up only the exteriors with no local price at all.
      refresh=True   re-read EVERY exterior the skin can have, even ones we
                     already have a price for. Each read records a new
                     price_history row, which is how you deliberately build a
                     graph for an item you care about.

    Both fetching modes skip exteriors the skin's float caps rule out, so a
    knife capped at 0.00-0.08 costs two requests rather than five, and both are
    capped at `max_fetch`.

    Cliffs are computed between ADJACENT PRICED bands only. Skipping a missing
    band and comparing across the gap would attribute two boundaries' worth of
    difference to one line.
    """
    base, own_wear = split_wear(market_hash_name)
    win = wear_windows(base)
    _, variant = _stat_trak_base(base)
    fetched = 0
    # 2026-10-14: a fetch that can't go says why at once instead of queueing,
    # and a fetch stops after LADDER_DEADLINE_S (the window shows what's done).
    held = None
    if fetch or refresh:
        held = pf_bridge.gate('steam', 'price')
        if not held and not STEAM_PRICE_BUDGET.available():
            held = (f"this hour's Steam price allowance ({STEAM_PRICE_BUDGET.per_hour}) is used up; "
                    f"more in {max(1, STEAM_PRICE_BUDGET.seconds_until_free() // 60)} min")
        if held:
            fetch = refresh = False
    deadline = time.time() + LADDER_DEADLINE_S
    stopped_early = False
    refresh_failed = 0
    for b in win['bands']:
        b['name'] = f"{base} ({b['wear']})"
        b['isOwn'] = (b['wear'] == own_wear)
        if not b['exists']:
            b['price'] = None
            b['source'] = 'impossible'
            continue
        loc = _local_band_price(b['name'])
        dead = cache_get(_WEAR_MISS_KEY + b['name'])
        # A refresh re-reads even a band we already hold, because the POINT is
        # to add a new reading. It still respects the caps above and the
        # negative cache below, so it never spends a request on an exterior
        # that cannot exist or that Steam has already said it has no price for.
        want = refresh and not dead and fetched < max_fetch
        if loc and not want:
            b.update(loc)
            b['source'] = 'local'
        elif dead:
            # already asked; Steam had nothing. Do not ask again.
            b['price'] = None
            b['source'] = 'unpriced'
        elif (fetch or refresh) and fetched < max_fetch and time.time() >= deadline:
            stopped_early = True
            if loc:
                b.update(loc)
                b['source'] = 'local'
            else:
                b['price'] = None
                b['source'] = 'missing'
        elif (fetch or refresh) and fetched < max_fetch:
            po = steam_price_overview(b['name'], currency or HISTORY_CURRENCY,
                                      fresh=refresh)
            fetched += 1
            answered = getattr(_PO_LAST, 'answered', False)
            v = (po or {}).get('median') or (po or {}).get('lowest')
            if not answered:
                # Steam was not asked (pacing, allowance, a wait) or did not
                # answer: what came back is the last known price, not a new one.
                refresh_failed += 1
                if loc:
                    b.update(loc)
                    b['source'] = 'local'
                else:
                    b['price'] = None
                    b['source'] = 'missing'
            elif v:
                b['price'] = round(v, 2)
                b['basis'] = 'median' if (po or {}).get('median') else 'ask'
                b['at'] = int((po or {}).get('fetchedAt') or time.time())
                b['ageHours'] = 0.0
                b['source'] = 'fetched'
            elif loc:
                # The refresh came back empty (rate limited, most likely) but we
                # still hold a real price. Keep it rather than blanking the row,
                # and do NOT mark the band dead — it plainly is not.
                b.update(loc)
                b['source'] = 'local'
            else:
                b['price'] = None
                b['source'] = 'unpriced'
                # Steam has no price for this exterior — usually because the
                # skin cannot exist in it and our caps are incomplete. Remember
                # that, or every visit spends the request again.
                cache_set(_WEAR_MISS_KEY + b['name'], {'miss': int(time.time())},
                          _WEAR_MISS_TTL)
        else:
            b['price'] = None
            b['source'] = 'unpriced' if cache_get(_WEAR_MISS_KEY + b['name']) else 'missing'

    priced = [b for b in win['bands'] if b.get('price')]
    for i, b in enumerate(priced):
        if i == 0:
            b['cliffPct'] = None
            b['cliffFrom'] = None
            continue
        prev = priced[i - 1]
        b['cliffFrom'] = prev['wear']
        b['cliffPct'] = round((b['price'] - prev['price']) / prev['price'] * 100, 1)
        # The boundary float this cliff sits on — the number you are actually
        # gambling on when you buy near an edge.
        b['boundary'] = prev['bandMax']

    # The steepest boundary is the one worth knowing about.
    steep = None
    for b in priced:
        if b.get('cliffPct') is not None and (steep is None
                                              or abs(b['cliffPct']) > abs(steep['cliffPct'])):
            steep = b
    # If we know the item's own float, say plainly whether the band price
    # above means anything for it. On a tail float it does not.
    rarity = float_rarity(base, own_wear, own_float) if own_float is not None else None
    return {
        'name': market_hash_name,
        'base': base,
        'variant': variant,
        'ownWear': own_wear,
        'ownFloat': own_float,
        'rarity': rarity,
        'caps': win['caps'],
        'capped': win['capped'],
        'capsKnown': win['known'],
        'bands': win['bands'],
        'pricedCount': len(priced),
        'missing': [b['wear'] for b in win['bands'] if b['source'] == 'missing'],
        # exactly what a refresh would spend: exteriors that can exist and that
        # Steam has not already told us it has no price for
        'refreshCost': len([b for b in win['bands'] if b['exists']
                            and b['source'] != 'unpriced']),
        'fetched': fetched,
        'held': held,
        'stoppedEarly': stopped_early,
        'refreshFailed': refresh_failed,
        'paceS': round(STEAM_PRICE_LIMITER.min_interval, 1),
        'steepest': ({'wear': steep['wear'], 'from': steep['cliffFrom'],
                      'pct': steep['cliffPct'], 'boundary': steep['boundary']}
                     if steep else None),
        'currency': HISTORY_CURRENCY,
    }


def wear_edge(market_hash_name, asset_float, near=0.02):
    """Is this specific item sitting on a price cliff?

    `near` is a RELATIVE distance to the boundary (2% of the boundary value by
    default), not an absolute float delta — 0.002 away from 0.07 is a much
    tighter miss than 0.002 away from 0.45.

    Returns None when the item is comfortably inside its band, which is the
    common case and must not be dressed up as a finding.
    """
    if asset_float is None:
        return None
    base, own = split_wear(market_hash_name)
    if not own:
        return None
    band = next((b for b in WEAR_BANDS if b[0] == own), None)
    if not band:
        return None
    _, blo, bhi = band
    # Distance to each edge of the band this item is in.
    edges = []
    if blo > 0:
        edges.append(('better', blo, (asset_float - blo) / blo))
    if bhi < 1.0:
        edges.append(('worse', bhi, (bhi - asset_float) / bhi))
    hit = [e for e in edges if 0 <= e[2] <= near]
    if not hit:
        return None
    side, boundary, rel = min(hit, key=lambda e: e[2])
    return {
        'wear': own, 'float': asset_float, 'boundary': round(boundary, 4),
        'side': side,              # 'better' = just missed the nicer band
        'distance': round(abs(asset_float - boundary), 5),
        'relative': round(rel * 100, 2),
    }


# ═══════════════════════════════════════════════════════
#  SPREAD  (roadmap #6)
# ═══════════════════════════════════════════════════════

# Steam's cut is fixed at 15% (5% Steam + 10% CS2) — it is not negotiable and
# not the same thing as the per-marketplace FEES the Compare tab lets you edit.
STEAM_SELL_FEE_PERCENT = 15.0


def spread_signal(lowest, median, volume=None, fee_percent=None):
    """Cheapest current ASK vs recent median SALE price.

    Free: `priceoverview` already returns `median_price` on every call and the
    app was parsing it and throwing it away.

    ⚠ SEMANTICS — Steam's `median_price` is the median of recent SALES, NOT the
    median of live listings. Verified against 105 cached records: 54% had the
    lowest ask ABOVE the median, which is impossible for a median-of-listings
    (that can never sit below the lowest listing). So this is not an order-book
    spread; it is what people recently PAID versus what you can buy at now.

        gap_pct > 0   cheapest ask is BELOW recent sales  (possible bargain)
        gap_pct < 0   cheapest ask is ABOVE recent sales  (asking over the odds)

    `net_pct` is the honest number: you buy at `lowest`, and for you to get paid
    a buyer must pay `median`, of which Steam keeps `fee_percent`. So the real
    take is median/(1+fee) - lowest.

    Three gates, every one of them learned from the real data:
      * volume < 5   — a median off a handful of sales is noise. A Falchion
                       Doppler read +77% net off THREE sales.
      * median < 50p — Steam's 1p tick IS the percentage down there. A PP-Bizon
                       at £0.05 vs £0.07 scores "+22%", which is 1.1 pence.
      * net < 20p    — a big percentage on a cheap item still isn't actionable.

    Even a clean signal is only a prompt to LOOK. A cheap ask is very often a
    worse float, a duller pattern or a bad Doppler phase — not free money.
    """
    if not lowest or not median:
        return None
    if fee_percent is None:                 # Settings' shared fee table, else the config default
        fee_percent = pf_bridge.market_fee('steam', STEAM_SELL_FEE_PERCENT)
    try:
        lowest, median = float(lowest), float(median)
    except (TypeError, ValueError):
        return None
    # Same Infinity/NaN guard as liquidity_score — without it every derived
    # field came back inf/nan and rendered as "NaN%" in the UI.
    if not (math.isfinite(lowest) and math.isfinite(median)):
        return None
    if lowest <= 0 or median <= 0:
        return None
    if volume is not None:
        try:
            volume = float(volume)
            if not math.isfinite(volume):
                volume = None
        except (TypeError, ValueError):
            volume = None
    gap_pct = (median - lowest) / median * 100.0
    net = median / (1.0 + fee_percent / 100.0) - lowest
    net_pct = net / lowest * 100.0

    thin = (volume is None) or (volume < 5)
    penny = median < 0.50
    trivial = net < 0.20

    if penny:
        band, headline = 'unreliable', 'penny item — a 1p tick swamps the percentage'
    elif thin:
        band, headline = 'unreliable', 'too few recent sales to trust the median'
    elif net_pct >= 10 and not trivial:
        band, headline = 'bargain', f'{net_pct:.0f}% clear of fees if it really is comparable'
    elif net_pct >= 0:
        band, headline = 'slim', f'only {net_pct:.0f}% after the {fee_percent:.0f}% fee'
    elif gap_pct <= -10:
        band, headline = 'over-ask', 'asking well above what it has been selling for'
    else:
        band, headline = 'fair', 'ask and recent sales broadly agree'
    return {'gap_pct': round(gap_pct, 1), 'net_pct': round(net_pct, 1),
            'net_abs': round(net, 2), 'band': band, 'headline': headline,
            'lowest': round(lowest, 2), 'median': round(median, 2),
            'fee_percent': fee_percent, 'thin': bool(thin or penny)}



# ═══════════════════════════════════════════════════════
#  DAILY DATA INTEGRITY SWEEP
# ═══════════════════════════════════════════════════════

# Cross-rates a currency-contaminated row lands on. GBP is the storage
# currency, so a USD or EUR figure stored raw shows up as a step of roughly
# these sizes between two readings of the same item minutes apart.
_FX_BANDS = {'USD/GBP': (1.24, 1.40), 'EUR/GBP': (1.12, 1.22)}


_INTEGRITY_DAY_KEY = 'integrity_last_day'


def integrity_check(day_offset=1, quiet=False, force=False):
    """Audit one day of recorded history and log anything suspicious.

    day_offset=1 means yesterday (a full, closed day). Findings go into
    integrity_log; NOTHING is modified or deleted — this exists to tell you the
    data went wrong, not to guess at repairs.

    Checks, all learned from faults this database has actually had:
      fx_flip        same item stepping by a cross-rate within 24h — the bug
                     that made a calm item look like a 33% swing
      volume_shift   the day's median volume jumping >5x against the previous
                     week — the tell that the column changed meaning
                     (listing count vs 24h sales)
      bad_currency   a row tagged as anything but the storage currency
      bad_price      zero, negative or absurd
      median_slip    24h median under a fifth of the lowest listing — Steam
                     reporting a digit short (Talon Tiger Tooth, 3 Sep 2026)
      duplicate      same item, same second, more than once
      future_ts      recorded in the future
    """
    day_start = int((time.time() // 86400 - day_offset) * 86400)
    day_end = day_start + 86400
    label = datetime.fromtimestamp(day_start).strftime('%Y-%m-%d')
    # Each closed day is audited once: the daemon runs at every start, and a
    # restart re-printed (and re-stamped) the same day's findings.
    if not force and meta_get(_INTEGRITY_DAY_KEY) == label:
        return {'day': label, 'skipped': 'already audited'}
    conn = get_db()
    found = []

    def add(sev, kind, name, detail):
        found.append((sev, kind, name, detail))

    rows = conn.execute(
        'SELECT market_hash, price, volume, recorded, currency, median_sale FROM price_history '
        'WHERE source=? AND recorded>=? AND recorded<? ORDER BY market_hash, recorded',
        ('steam', day_start, day_end)).fetchall()

    if not rows:
        conn.close()
        meta_set(_INTEGRITY_DAY_KEY, label)
        if not quiet:
            print(f"[CHECK] {label}: no rows recorded, nothing to audit")
        return {'day': label, 'rows': 0, 'findings': []}

    # currency + value sanity
    seen_ts = {}
    by_item = {}
    for r in rows:
        if r['currency'] not in (None, HISTORY_CURRENCY):
            add('high', 'bad_currency', r['market_hash'],
                f"stored as {r['currency']}, expected {HISTORY_CURRENCY}")
        p = r['price']
        if p is None or p <= 0:
            add('high', 'bad_price', r['market_hash'], f"price={p}")
        elif p > 50000:
            add('med', 'bad_price', r['market_hash'], f"implausibly high price={p}")
        m = r['median_sale']
        if p and m and p >= 1.0 and m < p * _MEDIAN_SLIP_FLOOR:
            add('high', 'median_slip', r['market_hash'],
                f"median {m} vs lowest {p} (x{m / p:.3f}) — a digit short?")
        if r['recorded'] > time.time() + 3600:
            add('high', 'future_ts', r['market_hash'], f"recorded={r['recorded']}")
        k = (r['market_hash'], r['recorded'])
        seen_ts[k] = seen_ts.get(k, 0) + 1
        by_item.setdefault(r['market_hash'], []).append(r)

    for (name, ts), n in seen_ts.items():
        if n > 1:
            add('low', 'duplicate', name,
                f"{n} rows share timestamp {datetime.fromtimestamp(ts):%H:%M:%S}")

    # fx flips within the day
    for name, rs in by_item.items():
        for a, b in zip(rs, rs[1:]):
            if not a['price'] or not b['price']:
                continue
            gap_h = (b['recorded'] - a['recorded']) / 3600.0
            if gap_h > 24:
                continue
            ratio = b['price'] / a['price']
            norm = max(ratio, 1 / ratio) if ratio else 1
            for band, (lo, hi) in _FX_BANDS.items():
                if lo <= norm <= hi:
                    # a 1p tick on a penny item is a huge ratio and means nothing
                    if max(a['price'], b['price']) < 0.50:
                        break
                    # A currency mix-up scales EVERY figure in the reading. If
                    # the 24h median held still while the ask jumped, it was the
                    # thin bottom of the order book moving, not a currency —
                    # 8 of the first 9 flags were exactly that.
                    ma, mb = a['median_sale'], b['median_sale']
                    steady = bool(ma and mb) and not (lo <= max(mb / ma, ma / mb) <= hi)
                    add('low' if steady else 'high', 'fx_flip', name,
                        f"{a['price']} -> {b['price']} (x{norm:.3f}, {band} band) "
                        f"in {gap_h:.1f}h"
                        + (' · median steady, likely ask volatility' if steady else ''))
                    break

    # volume unit shift: this day vs the preceding week
    prev = conn.execute(
        'SELECT market_hash, volume FROM price_history '
        'WHERE source=? AND recorded>=? AND recorded<? AND volume IS NOT NULL',
        ('steam', day_start - 7 * 86400, day_start)).fetchall()
    prev_by = {}
    for r in prev:
        prev_by.setdefault(r['market_hash'], []).append(r['volume'])
    shifted = 0
    for name, rs in by_item.items():
        vols = [r['volume'] for r in rs if r['volume'] is not None]
        old = prev_by.get(name) or []
        if len(vols) >= 1 and len(old) >= 3:
            mv, mo = _median(vols), _median(old)
            if mo and mv is not None:
                ratio = mv / mo if mo else 0
                if ratio and (ratio > 5 or ratio < 0.2):
                    shifted += 1
                    add('med', 'volume_shift', name,
                        f"day median {mv:.0f} vs prior week {mo:.0f} (x{ratio:.2f})")
    # a handful is market movement; a broad shift means the column changed meaning
    if shifted >= 8:
        add('high', 'volume_shift', None,
            f"{shifted} items shifted volume by >5x on the same day — the column "
            f"may have changed meaning (listing count vs 24h sales)")

    now = int(time.time())
    conn.execute('DELETE FROM integrity_log WHERE day=?', (label,))
    conn.executemany(
        'INSERT INTO integrity_log (checked, day, severity, kind, market_hash, detail) '
        'VALUES (?,?,?,?,?,?)',
        [(now, label, sev, kind, name, detail) for sev, kind, name, detail in found])
    conn.commit()
    conn.close()
    meta_set(_INTEGRITY_DAY_KEY, label)

    if not quiet:
        if found:
            worst = 'high' if any(f[0] == 'high' for f in found) else 'med'
            counts = {}
            for sev, kind, _, _ in found:
                counts[kind] = counts.get(kind, 0) + 1
            print(f"[CHECK] {label}: {len(rows)} rows audited — "
                  f"{len(found)} finding(s) [{worst}]: "
                  + ', '.join(f'{k} x{v}' for k, v in sorted(counts.items())))
            for sev, kind, name, detail in found[:5]:
                if sev == 'high':
                    print(f"        ! {kind}: {(name or '')[:44]} {detail}")
        else:
            print(f"[CHECK] {label}: {len(rows)} rows audited — clean")
    return {'day': label, 'rows': len(rows),
            'findings': [{'severity': s_, 'kind': k, 'item': n, 'detail': d}
                         for s_, k, n, d in found]}


def integrity_recent(days=7):
    """Findings from the last N audited days, for the Diagnostics screen."""
    conn = get_db()
    rows = conn.execute(
        'SELECT day, severity, kind, market_hash, detail, checked FROM integrity_log '
        'WHERE checked > ? ORDER BY day DESC, severity',
        (int(time.time()) - days * 86400 - 86400,)).fetchall()
    conn.close()
    out = {}
    for r in rows:
        out.setdefault(r['day'], []).append(dict(r))
    return out


def _integrity_daemon():
    """Audit yesterday on startup, then once a day. Pure local reads."""
    try:
        integrity_check(day_offset=1)
    except Exception as e:
        print(f"[CHECK] integrity sweep failed (non-fatal): {type(e).__name__}: {e}")
    while True:
        time.sleep(24 * 3600)
        try:
            integrity_check(day_offset=1)
        except Exception as e:
            print(f"[CHECK] integrity sweep failed (non-fatal): {type(e).__name__}: {e}")


def csfloat_series(market_hash, days=30):
    """Raw locally-stored CSFloat price points (with epoch timestamps) for one
    item. Used by the Analysis tab to compute price trend over time. Read-only;
    never triggers a CSFloat fetch."""
    conn = get_db()
    cutoff = int(time.time()) - (days * 86400)
    rows = conn.execute(
        'SELECT price, volume, recorded FROM price_history '
        'WHERE market_hash=? AND source=? AND recorded>? ORDER BY recorded ASC',
        (market_hash, 'csfloat', cutoff)
    ).fetchall()
    conn.close()
    return [{'ts': r['recorded'], 'price': round(r['price'], 2), 'volume': r['volume']}
            for r in rows]


def prune_old_data():
    """Background thread: prune_once() every hour."""
    while True:
        time.sleep(3600)  # run hourly
        try:
            r = prune_once()
            if r['deleted']:
                print(f"[DB] Pruned {r['deleted']} old price records")
            if r['thinned'] and r['thinned']['deleted']:
                print(f"[DB] Thinned {r['thinned']['deleted']} Skinport history rows older than a year")
        except Exception as e:
            print(f"[DB] Prune error: {e}")


_THIN_DAY_KEY = 'sph_thinned_day'


def prune_once(now=None):
    """One hourly pass: Steam price history older than HISTORY_DAYS, expired
    cache rows, and once a UTC day the Skinport history thinning (Phase 9).
    The thinning runs only while the Portfolio says what you hold or watch:
    an empty answer (not loaded, or a failure) would thin every item."""
    now = int(time.time() if now is None else now)
    conn = get_db()
    try:
        deleted = conn.execute('DELETE FROM price_history WHERE recorded<?',
                               (now - HISTORY_DAYS * 86400,)).rowcount
        conn.execute('DELETE FROM cache WHERE expires<?', (now,))
        conn.commit()
        thinned = None
        day = time.strftime('%Y-%m-%d', time.gmtime(now))
        keep = pf_bridge.tracked_names() if pf_bridge.loaded() else set()
        if keep and _meta_get_h(conn, _THIN_DAY_KEY) != day:
            thinned = thin_history(conn, now, keep)
            _meta_set_h(conn, _THIN_DAY_KEY, day)
            conn.commit()
    finally:
        conn.close()
    return {'deleted': deleted, 'thinned': thinned}

# ═══════════════════════════════════════════════════════
#  HTTP FETCH HELPERS
# ═══════════════════════════════════════════════════════
BROWSER_HEADERS = {
    'User-Agent':      'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36',
    'Accept':          'application/json, text/plain, */*',
    'Accept-Language': 'en-GB,en;q=0.9',
    'Accept-Encoding': 'gzip, deflate',
    'Referer':         'https://steamcommunity.com/market/',
    'Connection':      'keep-alive',
}

# ⚠ /inventory/ is AJAX-ONLY. Valve answers it 429 — every time, instantly,
# with no Retry-After — unless the request is marked as an XHR. Measured
# 2026-09-17, same IP, alternating 10s apart, twice each:
#
#   app headers as-is ............ 429  429
#   + inventory Referer .......... 429  429
#   no Referer ................... 429  429
#   + X-Requested-With ........... 200  200   <- the whole difference
#
# This looks EXACTLY like an IP rate limit (429, no Retry-After, every account
# failing) and it is not one: waiting cannot fix it, because nothing is
# throttled. The Referer is set to the inventory page for good measure, but the
# matrix above shows it changes nothing on its own.
INVENTORY_HEADERS = {
    'X-Requested-With': 'XMLHttpRequest',
    'Referer':          'https://steamcommunity.com/',
}

# The last reply's Retry-After, per thread, for the shared seam (pf_bridge.
# account). Kept out of _http_get_json's return value so every caller and
# every test fake of it keeps its (data, status) shape.
_LAST_HTTP = threading.local()


def _http_get_json(url, headers=None, timeout=15):
    """Low-level GET → (data_or_None, status_code).

    status_code is the HTTP status (200, 429, 400, …), or 0 for a
    network/parse error. Callers decide how to react (retry, back off, etc.)."""
    h = {**BROWSER_HEADERS, **(headers or {})}
    _LAST_HTTP.retry_after = None
    try:
        req = urllib.request.Request(url, headers=h)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            if r.info().get('Content-Encoding') == 'gzip':
                raw = gzip.decompress(raw)
            return json.loads(raw.decode('utf-8')), 200
    except urllib.error.HTTPError as e:
        try:
            _LAST_HTTP.retry_after = e.headers.get('Retry-After') if e.headers else None
        except Exception:
            _LAST_HTTP.retry_after = None
        return None, e.code
    except Exception as e:
        print(f"[HTTP] Error {url[:80]}: {type(e).__name__}: {e}")
        return None, 0

def fetch_json(url, headers=None, timeout=15):
    """Fetch URL (non-Steam: FX, CSFloat schema). Returns parsed JSON or None."""
    data, status = _http_get_json(url, headers, timeout)
    if data is None and status not in (0,):
        print(f"[HTTP] {status} {url[:80]}")
    return data


# ═══════════════════════════════════════════════════════
#  RATE LIMITER — Steam Community Market
#
#  There's no official published quota for these endpoints (they're not
#  part of Valve's documented Web API — priceoverview/search are unofficial
#  community-market pages, not api.steampowered.com). Normal spread-out use
#  stays well under whatever the limit is, so we keep pacing light and fast
#  (a tiny gap, concurrent requests). Only sustained heavy bursts trip a 429,
#  and that's a temporary IP block that clears on its own — see config.py.
# ═══════════════════════════════════════════════════════
class SteamRateLimiter:
    """
    Simple sustained rate cap: at most `max_per_second` Steam requests per
    second, shared across every thread. Threads reserve evenly-spaced slots
    under a lock and then sleep to their slot OUTSIDE the lock, so requests
    still run concurrently — this just caps the throughput, it doesn't
    serialise them into a slow trickle.

    `max_per_second <= 0` disables pacing entirely (fire as fast as possible) —
    handy for seeing Steam's raw behaviour in the console when diagnosing.

    Deliberately NO burst/cooldown machinery: the previous token-bucket + 15s
    cooldown made the first boot crawl for minutes (a big prewarm at ~0.7 req/s,
    plus a 429 froze everything for 15s at a time). A flat cap is fast and
    predictable.
    """
    def __init__(self, max_per_second=20.0):
        self.min_interval = (1.0 / max_per_second) if max_per_second and max_per_second > 0 else 0.0
        self.lock = threading.Lock()
        self.next_time = 0.0

    def acquire(self, max_wait=None):
        """Wait for the next free slot. With `max_wait`, refuse instead of
        queueing longer than that: returns False and reserves nothing, so a
        pile-up of callers can't build a backlog that drains at full rate."""
        if self.min_interval <= 0:
            return True
        with self.lock:
            now = time.time()
            slot = self.next_time if self.next_time > now else now
            if max_wait is not None and slot - now > max_wait:
                return False
            self.next_time = slot + self.min_interval
        wait = slot - time.time()
        if wait > 0:
            time.sleep(wait)
        return True

    def penalize(self):   # kept for call-site compatibility; no-op now
        pass

STEAM_LIMITER = SteamRateLimiter(max_per_second=STEAM_MAX_PER_SECOND)
# priceoverview on its own, much slower clock. Evidence: search/render answered
# 200 all day while every priceoverview returned 429 — separate limits, so they
# need separate budgets.
STEAM_PRICE_LIMITER = SteamRateLimiter(max_per_second=STEAM_PRICE_PER_MINUTE / 60.0)
# Hard ceiling on simultaneous connections, on top of the rate caps. A burst of
# six is reportedly enough to trip a Market block from cold.
STEAM_GATE = threading.Semaphore(STEAM_MAX_CONCURRENT)


class SteamHourlyBudget:
    """Rolling one-hour cap on price lookups, on top of the per-minute pace.

    30 Sep 2026: a per-minute pace alone let the app spend 20 lookups in 82s
    and the block that followed lasted over a day. Measured from price_history,
    earlier days had tolerated up to 96 an hour — Steam's allowance is not a
    fixed per-minute number, so the app now also rations the hour. When the
    hour is spent, lookups are skipped and callers fall back to the last known
    price; nothing queues.

    Seeded from price_history on first use (every successful lookup writes a
    row there), so restarting the app does not hand out a fresh hour.
    """
    def __init__(self, per_hour):
        self.per_hour = int(per_hour or 0)
        self.lock = threading.Lock()
        self.sent = []
        self._seeded = False

    def _prune(self, now):
        # under the lock
        if not self._seeded:
            self._seeded = True
            try:
                conn = get_db()
                rows = conn.execute("SELECT recorded FROM price_history WHERE source='steam' "
                                    "AND recorded >= ?", (int(now) - 3600,)).fetchall()
                conn.close()
                self.sent.extend(sorted(float(r[0]) for r in rows))
            except Exception:
                pass
        cut = now - 3600
        while self.sent and self.sent[0] < cut:
            self.sent.pop(0)

    def used(self):
        with self.lock:
            self._prune(time.time())
            return len(self.sent)

    def available(self, keep_back=0.0):
        """True while spending one more stays inside the budget. `keep_back`
        is the fraction reserved for someone else (background work passes 0.5
        so the page you are looking at always has half the hour left)."""
        if self.per_hour <= 0:
            return True
        return self.used() < self.per_hour * (1.0 - keep_back)

    def spend(self):
        with self.lock:
            now = time.time()
            self._prune(now)
            self.sent.append(now)

    def seconds_until_free(self):
        with self.lock:
            self._prune(time.time())
            if self.per_hour <= 0 or len(self.sent) < self.per_hour:
                return 0
            return max(0, int(self.sent[0] + 3600 - time.time()))

STEAM_PRICE_BUDGET = SteamHourlyBudget(STEAM_PRICE_PER_HOUR)


class SteamBreaker:
    """Stops calling Steam once it starts refusing.

    A Market block reportedly lasts hours and RE-ARMS on every request made
    while blocked, so retrying into one converts a short throttle into an
    all-day outage. This app was doing exactly that: ~13 rejected requests a
    minute, indefinitely.

    open   → every call short-circuits, no request leaves the machine
    probe  → after the cooldown, ONE request is allowed through to test
    closed → normal
    Each re-trip doubles the cooldown, capped, so a stubborn block backs off
    instead of grinding.

    The open state is saved in the cache table. It used to live in memory
    only, so every restart of the app forgot the block and sent a fresh burst
    straight into it — which re-arms it. That is how one block on 29 Sep was
    still in force the next evening.
    """
    def __init__(self, name='steam'):
        self.name = name
        self.lock = threading.Lock()
        self.fails = 0
        self.opened_at = 0.0
        self.cooldown = STEAM_BREAKER_COOLDOWN
        self.probing = False
        self.blocked_calls = 0
        self._loaded = False

    def _key(self):
        return f'steam_breaker_{self.name}'

    def _load(self):
        # under the lock; once per process, lazily (the DB path is set by then)
        if self._loaded:
            return
        self._loaded = True
        try:
            saved = cache_get(self._key())
        except Exception:
            return
        if not saved or not saved.get('opened_at'):
            return
        self.opened_at = float(saved['opened_at'])
        self.cooldown = float(saved.get('cooldown') or STEAM_BREAKER_COOLDOWN)
        self.fails = int(saved.get('fails') or STEAM_BREAKER_TRIP)
        left = int(self.opened_at + self.cooldown - time.time())
        if left > 0:
            print(f"[STEAM] ⛔ {self.name}: Steam was blocking us when the app last ran — "
                  f"still pausing {self.name} requests for {left//60}m {left%60}s.")
        else:
            # Cooldown ran out while the app was closed: test with ONE request,
            # not a full burst.
            print(f"[STEAM] {self.name}: blocked when the app last ran — the next "
                  f"request is a single test before resuming.")

    def _save(self):
        # under the lock; only on state changes, never per request
        try:
            if self.opened_at:
                cache_set(self._key(), {'opened_at': self.opened_at, 'cooldown': self.cooldown,
                                        'fails': self.fails}, 7 * 86400)
            else:
                cache_set(self._key(), {}, 60)
        except Exception:
            pass

    def release(self):
        """allow() said yes but the request was not sent after all (skipped
        for pacing) — free the probe slot so the next call can test."""
        with self.lock:
            self.probing = False

    def state(self):
        with self.lock:
            self._load()
            if not self.opened_at:
                return 'closed', 0
            left = (self.opened_at + self.cooldown) - time.time()
            if left <= 0:
                return 'probe', 0
            return 'open', int(left)

    def allow(self):
        """False = do not make the request."""
        with self.lock:
            self._load()
            if not self.opened_at:
                return True
            left = (self.opened_at + self.cooldown) - time.time()
            if left > 0:
                self.blocked_calls += 1
                return False
            if self.probing:            # a probe is already in flight
                self.blocked_calls += 1
                return False
            self.probing = True         # let exactly one through
            return True

    def record(self, status):
        with self.lock:
            self._load()
            if status == 429:
                self.fails += 1
                if self.probing:        # probe failed — back off harder
                    self.probing = False
                    self.opened_at = time.time()
                    self.cooldown = min(self.cooldown * 2, STEAM_BREAKER_MAX_COOLDOWN)
                    print(f"[STEAM] {self.name}: still blocked — backing off for "
                          f"{self.cooldown/60:.0f} min")
                    self._save()
                elif self.fails >= STEAM_BREAKER_TRIP and not self.opened_at:
                    self.opened_at = time.time()
                    print(f"[STEAM] ⛔ {self.name}: {self.fails} rejections in a row — pausing "
                          f"{self.name} requests for {self.cooldown/60:.0f} min so the block can "
                          f"clear. Steam re-arms its ban on every request made while blocked. "
                          f"Other endpoints are UNAFFECTED.")
                    self._save()
            else:
                was_open = bool(self.opened_at)
                if self.opened_at or self.fails:
                    print(f"[STEAM] ✅ {self.name}: answering again — resuming normally.")
                self.fails = 0
                self.opened_at = 0.0
                self.probing = False
                self.cooldown = STEAM_BREAKER_COOLDOWN
                if was_open:
                    self._save()


# Separate breakers per endpoint family. Measured: search/render answered 200
# all day while every priceoverview returned 429 — they are independent limits.
# A single shared breaker meant price failures also cut off search, which killed
# the whole trending list instead of just leaving prices as estimates.
STEAM_PRICE_BREAKER = SteamBreaker('price')
STEAM_GEN_BREAKER   = SteamBreaker('search')
# Inventory has its own limit, tighter than either of the above, and its own
# breaker so a market block never hides the inventory and vice versa. Without
# this, pressing Retry on a rate-limited inventory sent a fresh request every
# time — and each one re-armed Valve's block.
STEAM_INV_BREAKER   = SteamBreaker('inventory')
# 24 Oct 2026: an item's listing page (Market Search's Inspect) is a page of
# its own, about 4 MB, and Steam limits it on its own: ten in a few minutes
# answered 429. Its own breaker, and a gap between two.
STEAM_LIST_BREAKER  = SteamBreaker('listing')
STEAM_LIST_GAP_S    = 4

def _breaker_for(kind):
    return STEAM_PRICE_BREAKER if kind == 'price' else STEAM_GEN_BREAKER

# Back-compat alias for the diagnostics payload / any older call site.
STEAM_BREAKER = STEAM_PRICE_BREAKER

# Diagnostic counters + throttled 429 log so a burst can't flood the console.
# `recent` is a rolling window of (timestamp, was_429) so the Diagnostics screen
# can answer the only question that matters here — "am I about to get blocked?"
# — rather than just showing a lifetime total that never resets.
_steam_stats = {'requests': 0, 'rate_limited': 0, 'recent': [], 'last_429': None}
_STATS_WINDOW = 600          # seconds of history kept for the live view
_stats_lock = threading.Lock()
_last_429_log = [0.0]
_last_pause_log = [0.0]
# Printing from several worker threads interleaves mid-line without this.
_log_lock = threading.Lock()

def _safe_url(url, limit=70):
    """Redact secrets before a URL is ever printed. ResolveVanityURL carries
    ?key=<STEAM_API_KEY>, so a raw truncated print leaked the first characters
    of the key on any non-200 response."""
    try:
        url = re.sub(r'(?i)([?&](?:key|api_?key|token|access_token)=)[^&]*',
                     r'\1<redacted>', url)
    except Exception:
        return '<url suppressed>'
    return url[:limit]

def _log_429(url):
    now = time.time()
    if now - _last_429_log[0] > 3.0:
        _last_429_log[0] = now
        print(f"[HTTP] 429 from Steam (rate-limited; reusing cached value) — {_safe_url(url, 55)}")

def _describe_steam_url(url):
    """Turn a Steam URL into a short '<kind> <what>' label for the console, so
    the log reads as item names rather than 200-character query strings."""
    try:
        parsed = urllib.parse.urlparse(url)
        q = urllib.parse.parse_qs(parsed.query)
        path = parsed.path
        name = urllib.parse.unquote(q.get('market_hash_name', [''])[0])
        if 'priceoverview' in path:
            return 'price', name
        if 'pricehistory' in path:
            return 'history', name
        if 'search/render' in path:
            start = q.get('start', ['0'])[0]
            tags = [v for k, v in q.items() if k.startswith('category_730_Type')]
            what = (tags[0][0].replace('tag_CSGO_Type_', '') if tags else
                    (q.get('query', [''])[0] or 'all'))
            return 'search', f"{what} @{start}"
        if '/inventory/' in path:
            return 'inventory', path.split('/inventory/')[-1].split('/')[0]
        if 'ResolveVanityURL' in path:
            return 'resolve', q.get('vanityurl', [''])[0]
        return 'steam', path[-40:]
    except Exception:
        return 'steam', url[:40]

def _log_steam(kind, what, status, ms, cached=False, paused=None):
    """One aligned line per Steam interaction. Level 0 stays silent unless
    something went wrong; level 2 also shows cache hits."""
    if paused is not None:
        # Throttled to one line every few seconds — a paused breaker can be hit
        # by dozens of calls a minute and would otherwise flood the console.
        now = time.time()
        if now - _last_pause_log[0] < 5.0:
            return
        _last_pause_log[0] = now
        with _log_lock:
            print(f"[STEAM] {datetime.now().strftime('%H:%M:%S')}  paused    "
                  f"{'requests held back':<44}  Steam block cooling down, "
                  f"{paused//60}m {paused%60}s left", flush=True)
        return
    if STEAM_LOG <= 0 and status in (200, 'HIT'):
        return
    if cached and STEAM_LOG < 2:
        return
    reqs, r429 = steam_stats_snapshot()
    ts = datetime.now().strftime('%H:%M:%S')
    tag = '[CACHE]' if cached else '[STEAM]'
    what = (what or '')[:44]
    if cached:
        line = f"{tag} {ts}  {kind:<9} {what:<44}  served locally, no Steam request"
    else:
        flag = ('  ← RATE LIMITED' if status == 429 else
                '' if status == 200 else '  ← FAILED')
        line = (f"{tag} {ts}  {kind:<9} {what:<44}  {str(status):>3}  "
                f"{ms:>4}ms  (#{reqs}, {r429}×429){flag}")
    with _log_lock:
        print(line, flush=True)

_last_held_log = [0.0]

def _log_held_back(why):
    """A price lookup the app chose not to send. Throttled like the paused
    line — a full list can hit this a dozen times in a second."""
    now = time.time()
    if now - _last_held_log[0] < 5.0:
        return
    _last_held_log[0] = now
    with _log_lock:
        print(f"[STEAM] {datetime.now().strftime('%H:%M:%S')}  held back {'price lookups':<44}  {why}",
              flush=True)

def steam_stats_snapshot():
    with _stats_lock:
        return _steam_stats['requests'], _steam_stats['rate_limited']


def steam_rate_health():
    """Live answer to "am I about to get 429'd?" — the only diagnostic that has
    ever actually mattered in this app.

    Steam's Market ban is reported to last hours AND to re-arm every time you
    hit it while banned, so the useful signals are the RECENT rate and whether
    rejections are happening right now — not lifetime totals.

    Pure local reads. Makes no Steam requests.
    """
    now = time.time()
    with _stats_lock:
        total, blocked = _steam_stats['requests'], _steam_stats['rate_limited']
        recent = [x for x in _steam_stats['recent'] if x[0] >= now - _STATS_WINDOW]
        last_429 = _steam_stats['last_429']
    last_60 = [x for x in recent if x[0] >= now - 60]
    last_300 = [x for x in recent if x[0] >= now - 300]
    r429_60 = sum(1 for x in last_60 if x[1])
    r429_300 = sum(1 for x in last_300 if x[1])

    # Steam's practical priceoverview ceiling is ~20/min; we pace at
    # STEAM_MAX_PER_SECOND but bursts are what trip it.
    br_state, br_left = STEAM_PRICE_BREAKER.state()
    gen_state, gen_left = STEAM_GEN_BREAKER.state()
    if br_state == 'open':
        level = 'paused'
        note = (f'Price lookups paused for {br_left//60}m {br_left%60}s so the block can clear — '
                f'the item list still loads, prices show as estimates')
    elif gen_state == 'open':
        level = 'paused'
        note = (f'Search paused for {gen_left//60}m {gen_left%60}s')
    elif br_state == 'probe':
        level, note = 'recovering', 'cooldown finished — sending one test request'
    elif r429_60:
        level, note = 'blocked', f'{r429_60} rejected in the last minute — Steam is refusing requests'
    elif r429_300:
        level, note = 'recovering', f'{r429_300} rejected in the last 5 min, none in the last minute'
    elif len(last_60) >= 20:
        level, note = 'warning', f'{len(last_60)} requests in the last minute — at Steam\'s ceiling'
    elif len(last_60) >= 12:
        level, note = 'busy', f'{len(last_60)} requests in the last minute'
    else:
        level, note = 'ok', f'{len(last_60)} requests in the last minute — well inside limits'

    return {
        'level': level, 'note': note,
        'requests_total': total, 'blocked_total': blocked,
        'requests_1m': len(last_60), 'requests_5m': len(last_300),
        'blocked_1m': r429_60, 'blocked_5m': r429_300,
        'ceiling_per_min': 20,
        'seconds_since_429': int(now - last_429) if last_429 else None,
        'paced_per_second': STEAM_MAX_PER_SECOND,
        'price_per_minute': STEAM_PRICE_PER_MINUTE,
        'price_per_hour': STEAM_PRICE_BUDGET.per_hour,
        'price_used_this_hour': STEAM_PRICE_BUDGET.used(),
        'max_concurrent': STEAM_MAX_CONCURRENT,
        'enrich_top': STEAM_ENRICH_TOP,
        'breaker': br_state,
        'breaker_seconds_left': br_left,
        'breaker_blocked_calls': STEAM_PRICE_BREAKER.blocked_calls,
        'search_breaker': gen_state,
        'search_breaker_seconds_left': gen_left,
    }


def steam_cache_state():
    """Which category lists are warm. A warm one costs ZERO Steam requests to
    open, so this tells you what is safe to browse while throttled."""
    out = []
    now = int(time.time())
    try:
        conn = get_db()
        rows = conn.execute(
            "SELECT key, fetched, expires FROM cache WHERE key LIKE 'steam_top_%' "
            "ORDER BY fetched DESC").fetchall()
        conn.close()
    except Exception:
        return out
    seen = set()
    for r in rows:
        parts = r['key'].split('_')
        cat = parts[3] if len(parts) > 3 else r['key']
        if cat in seen:
            continue
        seen.add(cat)
        out.append({
            'category': cat,
            'warm': now < r['expires'],
            'age_seconds': now - r['fetched'],
            'expires_in': max(0, r['expires'] - now),
        })
    return sorted(out, key=lambda x: x['category'])

def log_cache_hit(kind, what):
    """Called on the hot cache paths so level 2 can show what DIDN'T hit Steam."""
    if STEAM_LOG >= 2:
        _log_steam(kind, what, 'HIT', 0, cached=True)

def fetch_json_steam(url, headers=None, timeout=15):
    """Single paced Steam fetch. On a 429 (or any non-200) it returns None so
    the caller falls back to its cached value — deliberately NO retry: retrying
    a rate-limited request just DOUBLES the load and drives the IP deeper into
    Steam's block. One request in, one out."""
    _kind0, _what0 = _describe_steam_url(url)
    # Refuse to make the call at all while Steam is blocking us — every request
    # sent during a block restarts its timer.
    _breaker = _breaker_for(_kind0)
    if not _breaker.allow():
        _st, _left = _breaker.state()
        _log_steam(_kind0, _what0, 'PAUSED', 0, paused=_left)
        return None
    # The ONE shared limit (spec Q7): the Portfolio app's seam -- Steam-off, a
    # running wait (Retry-After honoured, persisted), the learned hourly budget
    # for every Steam request of the whole app. On top of the guards below.
    _fam = pf_bridge.STEAM_FAMILIES.get(_kind0, 'other')
    _shared_held = pf_bridge.gate('steam', _fam)
    if _shared_held:
        _breaker.release()
        _log_held_back(f'shared limit: {_shared_held}')
        return None
    # priceoverview runs on its own slow clock and hourly budget; search and
    # everything else on the general one. A price lookup that can't go soon is
    # SKIPPED (caller reuses the last known price) rather than queued — a queue
    # is just a burst that hasn't happened yet.
    if _kind0 == 'price':
        if not STEAM_PRICE_BUDGET.available():
            _breaker.release()
            _log_held_back(f"hourly allowance used ({STEAM_PRICE_BUDGET.per_hour}/h) — "
                           f"next in {STEAM_PRICE_BUDGET.seconds_until_free()//60}m, "
                           f"showing last known prices")
            return None
        if not STEAM_PRICE_LIMITER.acquire(max_wait=STEAM_PRICE_MAX_WAIT):
            _breaker.release()
            _log_held_back('pacing — skipped instead of queueing, showing last known price')
            return None
        STEAM_PRICE_BUDGET.spend()
    else:
        STEAM_LIMITER.acquire()
    _t0 = time.time()
    with STEAM_GATE:                      # cap simultaneous connections
        data, status = _http_get_json(url, headers, timeout)
    _ms = int((time.time() - _t0) * 1000)
    pf_bridge.account('steam', _fam, status, _t0, latency_ms=_ms,
                      retry_after=getattr(_LAST_HTTP, 'retry_after', None))
    _breaker.record(status)
    _now = time.time()
    with _stats_lock:
        _steam_stats['requests'] += 1
        if status == 429:
            _steam_stats['rate_limited'] += 1
            _steam_stats['last_429'] = _now
        _steam_stats['recent'].append((_now, status == 429))
        cutoff = _now - _STATS_WINDOW
        if len(_steam_stats['recent']) > 400:
            _steam_stats['recent'] = [x for x in _steam_stats['recent'] if x[0] >= cutoff]
    _kind, _what = _describe_steam_url(url)
    _log_steam(_kind, _what, status or 0, _ms)
    if status == 200:
        return data
    if status == 429:
        _log_429(url)
    elif status:
        print(f"[HTTP] {status} {_safe_url(url)}")
    return None

# ═══════════════════════════════════════════════════════
#  STEAM API FUNCTIONS
# ═══════════════════════════════════════════════════════
# Steam Community Market's own search sidebar exposes exactly these Type
# facet values (confirmed against a live search: category_730_Type[]=tag_CSGO_Type_Knife
# returns a correctly-titled "Knife" results page). The naming pattern is
# tag_CSGO_Type_<Label with spaces removed>, matching the visible sidebar
# label. We use this as the primary filter and fall back to matching on
# item name if a guessed tag ever comes back empty, so category filtering
# keeps working even if a particular tag string turns out to be wrong.
STEAM_TYPE_TAGS = {
    'guns':    ['tag_CSGO_Type_Rifle','tag_CSGO_Type_Pistol','tag_CSGO_Type_SMG',
                'tag_CSGO_Type_Shotgun','tag_CSGO_Type_Machinegun','tag_CSGO_Type_SniperRifle'],
    'knives':  ['tag_CSGO_Type_Knife'],
    'gloves':  ['tag_CSGO_Type_Gloves'],
    'stickers':['tag_CSGO_Type_Sticker'],
    'charms':  [],  # no confirmed tag — charms are a newer item class; text search handles this
}
# Regex — used to precision-filter whatever candidates get discovered,
# regardless of which discovery strategy found them.
STEAM_CAT_REGEX = {
    'guns':    re.compile(r'(AK-47|M4A|AWP|FAMAS|Galil|SG 553|AUG|G3SG1|SCAR-20|SSG|Glock|USP|Desert Eagle|P2000|P250|Five-SeveN|Tec-9|CZ75|R8 Revolver|Dual Berettas|MP5|MP7|MP9|MAC-10|UMP|P90|PP-Bizon|Nova|XM1014|MAG-7|Sawed-Off|M249|Negev)', re.I),
    'knives':  re.compile(r'(Karambit|Butterfly|Bayonet|Knife|Stiletto|Talon|Navaja|Nomad|Paracord|Bowie|Ursus|Falchion|Shadow|Gut|Flip|Huntsman|Skeleton|Survival)', re.I),
    'gloves':  re.compile(r'(Gloves|Wraps)', re.I),
    'stickers':re.compile(r'^Sticker \|', re.I),
    'charms':  re.compile(r'^Charm \|', re.I),
    'cases':   re.compile(r'(Case|Capsule|Package|Music Kit Box)$', re.I),
}

# A sticker, charm, patch or case DEPICTING a weapon is not that weapon. Without
# this, "Charm | Pocket AWP" ranked among AWPs and "Shadow Case" among knives.
STEAM_NON_ITEM_RE = re.compile(
    r'^(Sticker|Charm|Patch|Sealed Graffiti|Graffiti|Music Kit|Autograph Capsule)\s*\||'
    r'(Case|Capsule|Package|Music Kit Box)$', re.I)
STEAM_GLOVE_RE = re.compile(r'(Gloves|Wraps)', re.I)


def cat_match(category, name):
    """Does `name` genuinely belong to `category`?

    Knives and gloves are the reliable pair: on the Steam market both ALWAYS
    carry the ★ prefix, and they are distinguished from each other purely by
    whether the type is a glove. Verified against every recorded name — 182
    ★-prefixed items split exactly 120 knives / 62 gloves with no leftovers.
    """
    if not category or category == 'all':
        return True
    name = name or ''
    if category in ('knives', 'gloves'):
        if not name.startswith('★'):
            return False
        return bool(STEAM_GLOVE_RE.search(name)) == (category == 'gloves')
    pattern = STEAM_CAT_REGEX.get(category)
    if not pattern or not pattern.search(name):
        return False
    if category == 'guns' and STEAM_NON_ITEM_RE.search(name):
        return False
    return True

# Plain text search terms (Steam's own search-box mechanism) used as an
# ADDITIONAL discovery strategy for categories where the guessed facet tag
# above may be wrong or where items are too low-volume to reliably appear
# in a generic "top 150 popular" pull. Some categories need more than one
# term — glove-type items include both "... Gloves" and "Hand Wraps",
# which don't share a common word.
STEAM_QUERY_TERMS = {
    'gloves':   ['Gloves', 'Wraps'],
    'stickers': ['Sticker'],
    'charms':   ['Charm'],
    'cases':    ['Case'],
}

def _steam_search(query_params, count, currency='GBP'):
    """Steam market search/render, paginated.

    Steam now hard-caps each search page at 10 items (pagesize=10) regardless of
    the requested `count`, which is why category lists used to top out at ~10.
    To reach `count` we page through with `start` offsets and merge the results.
    Pages are capped so a single category never fires an unreasonable number of
    requests, and are issued through the shared Steam limiter for pacing."""
    curr_code = STEAM_CURRENCY_CODES.get(currency, 2)
    base_qs = urllib.parse.urlencode(query_params, doseq=True)
    pages = max(1, min((count + 9) // 10, 3))   # 10 items/page, capped at 3 pages (keep requests low)
    def _page(start):
        url = (f'https://steamcommunity.com/market/search/render/?appid=730&norender=1'
               f'&count=10&start={start}&sort_column=popular&sort_dir=desc&search_descriptions=0'
               f'&currency={curr_code}&{base_qs}')
        return fetch_json_steam(url)
    results, seen = [], set()
    with ThreadPoolExecutor(max_workers=min(pages, 5)) as pool:
        for d in pool.map(_page, [i * 10 for i in range(pages)]):
            if d and d.get('success') and d.get('results'):
                for r in d['results']:
                    hn = r.get('hash_name')
                    if hn and hn not in seen:
                        seen.add(hn)
                        results.append(r)
    # Steam's own picture of each item comes with the search: kept, so every
    # page can show it (25 Oct 2026, owner: a picture in every section)
    pf_bridge.remember_pictures([(r['hash_name'], STEAM_IMG + r['asset_description']['icon_url'])
                                 for r in results if (r.get('asset_description') or {}).get('icon_url')])
    return {'success': 1, 'results': results} if results else None

def steam_top_items(count=50, category='all', currency='GBP', fresh=False):
    """
    Fetch Steam's top items for a category, then re-rank the leading
    candidates by REAL 24h sales volume (via priceoverview) instead of
    Valve's undocumented 'popular' sort — this is what makes the result
    genuinely reflect trading activity rather than just listing count.

    Candidate discovery tries several independent strategies in parallel
    and merges whatever each one finds, rather than betting everything on
    one guessed Steam facet tag name (which can't be verified without live
    access, and is especially unreliable for lower-volume categories like
    gloves/stickers/charms that rarely surface in a generic "top 150
    popular" pull regardless of whether the tag guess was right).
    """
    ck = f'steam_top_{count}_{category}_{currency}'
    if not fresh:
        cached = cache_get(ck)
        if cached:
            log_cache_hit('trending', f'{category} ({currency})')
            return cached
    _built_at = int(time.time())

    _t0 = time.time(); _r0, _l0 = steam_stats_snapshot()   # for the console summary

    # How many candidates each discovery strategy pulls. Steam pages 10 at a
    # time, so these translate to (n/10) paginated requests. We only enrich a
    # small leading slice afterwards, so a big candidate pool would just waste
    # rate-limited requests — kept modest (≈3 pages) while still surfacing
    # enough items to show ~20 after regex-filtering and volume-ranking.
    primary_n = min(max(count, 20), 30)
    jobs = []  # list of (strategy_name, query_params, count) to run in parallel
    tags = STEAM_TYPE_TAGS.get(category, [])
    if tags:
        params = {f'category_730_Type[{i}]': t for i, t in enumerate(tags)}
        jobs.append(('tag', params, primary_n))
    for term in STEAM_QUERY_TERMS.get(category, []):
        jobs.append(('query', {'query': term}, primary_n))
    if category == 'all' or not jobs:
        jobs.append(('generic', {}, primary_n))
    # Lighter unfiltered safety net for non-'all' categories, unless one is
    # already queued.
    if category != 'all' and not any(j[0] == 'generic' for j in jobs):
        jobs.append(('generic', {}, 20))

    all_results = []
    seen_hash_names = set()
    with ThreadPoolExecutor(max_workers=max(len(jobs), 1)) as pool:
        futures = [pool.submit(_steam_search, params, n, currency) for _, params, n in jobs]
        for future in futures:
            try:
                data = future.result(timeout=20)
            except Exception:
                data = None
            if data and data.get('success') and data.get('results'):
                for r in data['results']:
                    hn = r.get('hash_name')
                    if hn and hn not in seen_hash_names:
                        seen_hash_names.add(hn)
                        all_results.append(r)

    if not all_results:
        _dr, _dl = steam_stats_snapshot()
        print(f"[STEAM] top '{category}': NO results · {_dr-_r0} requests"
              f"{f' · {_dl-_l0} rate-limited(429)' if (_dl-_l0) else ''} · {time.time()-_t0:.1f}s "
              f"(likely rate-limited — see 429s above)" if (_dl-_l0) else "")
        return None

    # Precision filter: apply the category regex regardless of which
    # strategy found a given item, so a broad "generic pull" fallback
    # doesn't let unrelated items slip through.
    if category not in ('all',):
        all_results = [r for r in all_results
                       if cat_match(category, r.get('name', '') or r.get('hashName', ''))]

    candidates = all_results
    if not candidates:
        return None

    # ⚠ Steam's search/render returns sell_price in USD CENTS and IGNORES the
    # `currency` parameter for anonymous requests — priceoverview is the only
    # endpoint that honours it. Showing sell_price raw put a USD number behind a
    # £ sign (~34% too high, e.g. Chroma 3 Case $5.17 shown as "£5.17" when the
    # real price was £3.87). So convert it here and mark it as an ESTIMATE;
    # progressive enrichment then replaces it with the exact regional price.
    fx = 1.0
    if currency != 'USD':
        rates = fetch_fx_rates('USD') or {}
        fx = rates.get(currency) or 1.0
    base = [{'name': i['name'], 'hashName': i['hash_name'],
             'sellPrice': round(i['sell_price'] / 100 * fx, 2),
             'priceUSD': i['sell_price'] / 100,
             'estimated': True,          # cleared once priceoverview confirms it
             'sellCount': i['sell_listings']}
            for i in candidates]

    # Candidates arrive in Steam's own "popular" order, and the search already
    # gave us a price (sell_price) + listing count (sell_listings) for FREE.
    # Steam's priceoverview endpoint only tolerates ~20 requests/minute, so we
    # look up the exact price + real 24h "units sold" volume for just the top
    # STEAM_ENRICH_TOP items (config, default 8) — enough for the headline
    # figures — and leave the rest on their free search price (shown as
    # "listed"). This keeps a whole trending load to a handful of Steam
    # requests instead of ~24, which is what was rate-limiting the IP.
    enrich_cap = max(0, min(len(base), STEAM_ENRICH_TOP))
    # List builds also run unseen (the Home page quietly rebuilds one other
    # category every refresh tick to grow price history). Past half the hourly
    # price budget, a build keeps its free search prices and leaves the rest
    # of the hour to the page you are actually looking at.
    if enrich_cap and not STEAM_PRICE_BUDGET.available(keep_back=0.5):
        print(f"[STEAM] top '{category}': over half the hourly price allowance used "
              f"({STEAM_PRICE_BUDGET.used()}/{STEAM_PRICE_BUDGET.per_hour}) — list keeps its search prices")
        enrich_cap = 0
    enrich_pool = base[:enrich_cap]
    def _enrich(item):
        po = steam_price_overview(item['hashName'], currency, fresh=fresh)
        if po:
            item['volume24h'] = po['volume']
            # The figure came back from Steam, so 0 here means a REAL zero:
            # nothing sold in 24h. Liquidity can trust it.
            item['volumeKnown'] = True
            # Median of recent SALES — already in the response, previously
            # parsed and discarded. Drives the spread (roadmap #6).
            item['medianPrice'] = po.get('median')
            # When the ask was taken. On a case selling 83/minute the cheapest
            # listing is only true for seconds, so the UI must be able to age it
            # rather than presenting it as the standing price.
            item['pricedAt'] = po.get('fetchedAt')
            if po['lowest']:
                item['sellPrice'] = po['lowest']   # real regional lowest listing
                item['estimated'] = False          # confirmed, no longer an FX guess
        else:
            # Lookup failed (usually a 429). Keep 0 so the existing volume sort
            # and the top-volume chart still work, but flag it as UNKNOWN —
            # otherwise a rate-limited item is indistinguishable from a dead
            # one. Measured: Hydra Gloves | Rattler reported 0 here while local
            # history had recorded 45 sales, and Sticker | Gloves On had 375.
            item['volume24h'] = 0
            item['volumeKnown'] = False
        return item
    if enrich_pool:
        # Was a hard-coded 6 — a burst that size from cold is very likely what
        # tripped the Market block. Now bounded by STEAM_MAX_CONCURRENT, and the
        # semaphore in fetch_json_steam enforces it globally anyway.
        with ThreadPoolExecutor(max_workers=min(STEAM_MAX_CONCURRENT, len(enrich_pool))) as pool:
            enriched = list(pool.map(_enrich, enrich_pool))
        enriched.sort(key=lambda x: x['volume24h'], reverse=True)
    else:
        enriched = []
    # Enriched items (accurate, volume-ranked) first, then the rest of the list
    # on their free search price/listing count, up to `count`.
    result = (enriched + base[enrich_cap:])[:count]

    # Liquidity (roadmap #3) — derived, never fetched. Un-enriched rows have no
    # volume figure at all, so they get None ("unknown") until progressive
    # enrichment supplies one; that is deliberately distinct from "illiquid".
    for it in result:
        it['liquidity'] = liquidity_score(
            it.get('volume24h'), it.get('sellCount'),
            volume_known=bool(it.get('volumeKnown')) and 'volume24h' in it)
        # Spread (roadmap #6) — also derived, also free. Only meaningful once
        # priceoverview has supplied a median, so un-enriched rows get None.
        it['spread'] = spread_signal(it.get('sellPrice') if not it.get('estimated') else None,
                                     it.get('medianPrice'), it.get('volume24h'))

    _dr, _dl = steam_stats_snapshot()
    # Second-source columns. Local table read, no network.
    skinport_attach(result)
    print(f"[STEAM] top '{category}' {currency}: {len(result)} items · {_dr-_r0} requests"
          f"{f' · {_dl-_l0} rate-limited(429)' if (_dl-_l0) else ''} · {time.time()-_t0:.1f}s")

    # Stamp every row with when this list was assembled, so a cache hit can
    # say "prices from 34 minutes ago" instead of looking freshly pulled.
    for it in result:
        it['listBuiltAt'] = _built_at
    cache_set(ck, result, CACHE_TOP_ITEMS)
    # NOTE: history is written by steam_price_overview() only — do NOT record
    # trending rows here. This used to store `sellPrice` (the search-page
    # "starting at" price) alongside `sellCount` (LISTING count) in the volume
    # column whenever an item wasn't enriched. That put two different price
    # definitions and two different quantities in the same columns, which made
    # a calm item look like it swung ±25% with a 7x volume collapse. The
    # enriched items were also being written twice per refresh.
    return result

# Steam's own currency codes (stable, long-documented across the CS2
# trading community). Requesting the price directly in the user's currency
# gets Steam's real regional price — which includes VAT/regional pricing
# quirks that a pure USD-times-exchange-rate approximation can't replicate,
# and was the cause of prices looking "wrong" compared to Steam's own site.
STEAM_CURRENCY_CODES = currencies.STEAM_CODES     # every currency Steam and Frankfurter share

# A reported 24h median below this fraction of the lowest listing is treated as
# a slipped digit. Across 5,826 stored readings the lowest genuine ratio was
# x0.328 (a Doppler whose one market name mixes cheap and expensive phases);
# the one slip was x0.104. 0.2 sits cleanly between them.
_MEDIAN_SLIP_FLOOR = 0.2

# 2026-10-14: did the last steam_price_overview() on this thread get an answer
# from Steam? A refused or held lookup returns the last known price (or None),
# which must not be shown as "just fetched" or taken as "Steam has no price".
_PO_LAST = threading.local()


def steam_price_overview(market_hash_name, currency='GBP', fresh=False):
    curr_code = STEAM_CURRENCY_CODES.get(currency, 2)
    ck = f'steam_po_{market_hash_name}_{currency}'
    _PO_LAST.answered = False
    if not fresh:
        cached = cache_get(ck)
        if cached:
            log_cache_hit('price', market_hash_name)
            _PO_LAST.answered = True          # a recent answer, still inside its cache window
            return cached
    name_enc = urllib.parse.quote(market_hash_name)
    url = f'https://steamcommunity.com/market/priceoverview/?appid=730&currency={curr_code}&market_hash_name={name_enc}'
    data = fetch_json_steam(url)
    _PO_LAST.answered = data is not None
    if not data or not data.get('success'):
        # Rate-limited or errored: reuse the last known-good value (even if its
        # cache window has expired) instead of returning nothing. Returning
        # None here is what previously let callers fall back to Steam's stale
        # search-page price and a "0 sold" volume.
        return cache_get(ck, allow_stale=True)
    result = {
        'lowest': _parse_price(data.get('lowest_price')),
        'median': _parse_price(data.get('median_price')),
        'volume': _parse_int(data.get('volume')),
        'currency': currency,
        # When Steam answered. Cached below for up to CACHE_PRICE_OVERVIEW, so
        # a later cache HIT must report this timestamp, not the time of the
        # hit — the lowest ask on a liquid item is only true for seconds and
        # the UI ages it on the strength of this field.
        'fetchedAt': int(time.time()),
    }
    # A median far BELOW the cheapest listing is not a price, it's a slip.
    # 3 Sep 2026: Talon Knife | Tiger Tooth (FN) came back lowest £494.64,
    # median £51.24 — exactly a digit short, and £447 by the next reading. Our
    # parser was fuzzed against 160k renderings and reads none of them that
    # way, so Steam sent it (most likely a £512.40 listing typed as £51.24 and
    # sniped). Nothing can sell for a fifth of the cheapest listing on a real
    # item, so drop the median rather than store it. Upward gaps are left
    # alone: a 24h median sitting above today's ask is what a genuine crash
    # (a new case on launch day) looks like. Penny items are exempt — at the
    # Steam minimum a 1p tick is a huge ratio and means nothing.
    if (result['lowest'] and result['median'] and result['lowest'] >= 1.0
            and result['median'] < result['lowest'] * _MEDIAN_SLIP_FLOOR):
        print(f"[STEAM] dropped implausible median for {market_hash_name}: "
              f"median {result['median']} vs lowest {result['lowest']}")
        result['median'] = None
    if result['lowest']:
        cache_set(ck, result, CACHE_PRICE_OVERVIEW)
        # Only persist to the shared price_history table when this is the
        # canonical storage currency (GBP, the app's default). Arbitrage
        # deliberately requests USD for cross-platform comparison math —
        # if that got stored under the same key, gainers/losers and the
        # history charts would end up comparing GBP prices against USD
        # ones as if they were the same units, which would corrupt every
        # % change calculation.
        store_price(market_hash_name, 'steam', result['lowest'], result['volume'],
                    currency=currency, median_sale=result['median'])
    return result


def _parse_int(s):
    """Digits-only integer parse. Steam groups volume ("1,234 sold"), so the
    separators must go before int()."""
    digits = ''.join(c for c in str(s or '0') if c.isdigit())
    try:
        return int(digits or 0)
    except ValueError:
        return 0


def _parse_price(s):
    """Parse one of Steam's LOCALISED price strings into a float.

    Steam formats priceoverview prices per currency, and not every locale uses
    a dot for the decimal point:

        GBP / USD   "£1,234.56"   "$0.04"      dot decimal, comma thousands
        EUR         "1.234,56€"   "0,04€"      COMMA decimal, dot thousands

    CONFIRMED, not assumed: in December 2025 Valve changed minimum prices and
    decimal display, and priceoverview now returns INCONSISTENT formats within
    a single response — reported live as lowest_price "26₴" (no decimal part)
    alongside median_price "26,60₴" (comma decimal). A parser that assumes a
    dot decimal reads that median as 2660 — a 100x error. So the separator is
    decided per string, by position, never assumed.

    The previous implementation kept only digits and dots, which is correct for
    GBP/USD and silently catastrophic elsewhere: "0,04€" became 4.0 (100x high)
    and "1.234,56€" became 1.23456. It could also raise ValueError outright on
    a double-separator string, since float("1.2.3") is not valid.

    So: strip everything but digits and separators, then decide which separator
    is the decimal point by position rather than by assumption — the rightmost
    one wins, unless it is followed by exactly three digits with no other
    separator present, which makes it a thousands grouping ("1.500" = 1500).
    """
    if s is None:
        return None
    txt = str(s)
    # NBSP and thin spaces are used as thousands separators in several locales
    cleaned = ''.join(c for c in txt if c.isdigit() or c in ',.')
    if not cleaned:
        return None
    last_c, last_d = cleaned.rfind(','), cleaned.rfind('.')
    if last_c >= 0 and last_d >= 0:
        # Both present: the RIGHTMOST is the decimal point.
        #   "1,234.56" -> '.'      "1.234,56" -> ','
        dec = ',' if last_c > last_d else '.'
    elif last_c >= 0 or last_d >= 0:
        pos = max(last_c, last_d)
        sep = cleaned[pos]
        tail = len(cleaned) - pos - 1
        # A lone separator with exactly three digits after it and digits before
        # it is a thousands grouping, not a decimal point: "1.500" = 1500.
        # Steam always prints a decimal part, so a real decimal never has 3.
        dec = None if (tail == 3 and pos > 0) else sep
    else:
        dec = None
    if dec:
        other = '.' if dec == ',' else ','
        cleaned = cleaned.replace(other, '').replace(dec, '.')
    else:
        cleaned = cleaned.replace(',', '').replace('.', '')
    try:
        val = float(cleaned or '0')
    except ValueError:
        return None
    if not math.isfinite(val) or val <= 0:
        return None
    return val


def steam_price_history(market_hash_name, currency='GBP'):
    """Get price history from our own SQLite store.

    NOTE: Steam's /market/pricehistory/ endpoint requires a logged-in session
    (steamLoginSecure cookie) and returns HTTP 400 for anonymous requests — it
    never worked in this local tool. We used to call it anyway on every chart
    load, which returned 400 (log spam) AND burned a rate-limited request slot
    that made the 429 problem worse. So we skip it entirely and serve the
    rolling history the server records itself on each refresh (built up in the
    price_history table). Charts fill in over time; no Steam call is made."""
    return get_price_history_db(market_hash_name, 'steam', HISTORY_DAYS,
                                currency) or None

# ═══════════════════════════════════════════════════════
#  SKIN REFERENCE LIST (used by the local fuzzy-search endpoint)
# ═══════════════════════════════════════════════════════
SKIN_LIST = [
    ('AK-47 | Redline', [2,3,4]),
    ('AK-47 | Slate', [0,1,2,3,4]),
    ('AK-47 | Case Hardened', [0,1,2,3,4]),
    ('AK-47 | Asiimov', [2,3,4]),
    ('AK-47 | Wild Lotus', [0,1,2,3]),
    ('AK-47 | Fire Serpent', [0,1,2,3,4]),
    ('AK-47 | Vulcan', [0,1,2,3,4]),
    ('AK-47 | Bloodsport', [0,1,2,3,4]),
    ('AK-47 | Neon Rider', [0,1,2,3,4]),
    ('AK-47 | The Empress', [0,1,2,3,4]),
    ('AK-47 | Jaguar', [0,1,2,3,4]),
    ('AK-47 | Point Disarray', [0,1,2,3,4]),
    ('AK-47 | Aquamarine Revenge', [0,1,2,3,4]),
    ('AK-47 | Legion of Anubis', [0,1,2,3,4]),
    ('AK-47 | Panthera Onca', [0,1,2,3,4]),
    ('AK-47 | Phantom Disruptor', [0,1,2,3,4]),
    ('AK-47 | Frontside Misty', [0,1,2,3,4]),
    ('AK-47 | Uncharted', [0,1,2,3,4]),
    ('AK-47 | Elite Build', [0,1,2,3,4]),
    ('AK-47 | X-Ray', [0,1,2,3,4]),
    ('AK-47 | Emerald Pinstripe', [0,1,2,3,4]),
    ('AK-47 | Nightwish', [0,1,2,3,4]),
    ('AK-47 | Ice Coaled', [0,1,2,3,4]),
    ('AK-47 | Head Shot', [0,1,2,3,4]),
    ('AK-47 | Safety Net', [0,1,2,3,4]),
    ('AK-47 | Rat Rod', [0,1,2,3,4]),
    ('AK-47 | Baroque Purple', [0,1,2,3,4]),
    ('AK-47 | Blue Laminate', [0,1,2,3,4]),
    ('AK-47 | Gold Arabesque', [0,1,2,3,4]),
    ('AK-47 | First Class', [0,1,2,3,4]),
    ('AK-47 | Leet Museo', [0,1,2,3,4]),
    ('AK-47 | Fuel Injector', [0,1,2,3,4]),
    ('AK-47 | Predator', [0,1,2,3,4]),
    ('M4A4 | Howl', [0,1,2,3,4]),
    ('M4A4 | Asiimov', [2,3,4]),
    ('Desert Eagle | Blaze', [0]),
    ('Desert Eagle | Heat Treated', [0,1,2,3,4]),
    ('Desert Eagle | Printstream', [0,1,2,3,4]),
    ('Desert Eagle | Code Red', [0,1,2,3,4]),
    ('Desert Eagle | Golden Koi', [0,1,2,3,4]),
    ('Desert Eagle | Mecha Industries', [0,1,2,3,4]),
    ('Desert Eagle | Ocean Drive', [0,1,2,3,4]),
    ('Desert Eagle | Kumicho Dragon', [0,1,2,3,4]),
    ('Desert Eagle | Conspiracy', [0,1,2,3,4]),
    ('Desert Eagle | Sunset Storm', [0,1,2,3,4]),
    ('Desert Eagle | Cobalt Disruption', [0,1,2,3,4]),
    ('Desert Eagle | Fennec Fox', [0,1,2,3,4]),
    ('Desert Eagle | Hypnotic', [0,1,2,3,4]),
    ('Desert Eagle | Crimson Web', [0,1,2,3,4]),
    ('Desert Eagle | Emerald Jörmungandr', [0,1,2,3,4]),
    ('MP5-SD | Oxide Oasis', [0,1,2,3,4]),
    ('MP5-SD | Phosphor', [0,1,2,3,4]),
    ('MP5-SD | Bahama Sea', [0,1,2,3,4]),
    ('MAC-10 | Neon Rider', [0,1,2,3,4]),
    ('MAC-10 | Bulldozer', [0,1,2,3,4]),
    ('Karambit | Fade', [0,1]),
    ('Karambit | Doppler', [0,1]),
    ('Karambit | Tiger Tooth', [0,1]),
    ('Karambit | Marble Fade', [0,1]),
    ('Karambit | Case Hardened', [0,1]),
    ('Karambit | Crimson Web', [0,1]),
    ('Karambit | Damascus Steel', [0,1]),
    ('Karambit | Rust Coat', [0,1]),
    ('Karambit | Blue Steel', [0,1]),
    ('Karambit | Stained', [0,1]),
    ('Karambit | Boreal Forest', [0,1]),
    ('Karambit | Urban Masked', [0,1]),
    ('Karambit | Safari Mesh', [0,1]),
    ('Karambit | Forest DDPAT', [0,1]),
    ('Karambit | Scorched', [0,1]),
    ('Karambit | Night', [0,1]),
    ('Karambit | Black Laminate', [0,1]),
    ('Karambit | Slaughter', [0,1]),
    ('Karambit | Autotronic', [0,1]),
    ('Karambit | Ultraviolet', [0,1]),
    ('Sport Gloves | Pandora\'s Box', [1,2,3,4]),
    ('Sport Gloves | Vice', [1,2,3,4]),
    ('Sport Gloves | Amphibious', [1,2,3,4]),
    ('Sport Gloves | Slingshot', [1,2,3,4]),
    ('Sport Gloves | Nocts', [1,2,3,4]),
    ('Sport Gloves | Arid', [1,2,3,4]),
    ('Sport Gloves | Bird\'s Nest', [1,2,3,4]),
    ('Driver Gloves | King Snake', [1,2,3,4]),
    ('Driver Gloves | Snow Leopard', [1,2,3,4]),
    ('Driver Gloves | Lunar Weave', [1,2,3,4]),
    ('Driver Gloves | Overtake', [1,2,3,4]),
    ('Driver Gloves | Racing Green', [1,2,3,4]),
]
def scan_arbitrage(min_profit=1.0, min_pct=3.0, cat_filter='all'):
    """Arbitrage requires comparing two markets. CSFloat was removed, so the
    Steam-only build has no second market to compare against — the endpoint
    stays mounted (so the UI tab still loads) but always reports as disabled."""
    return []


# ═══════════════════════════════════════════════════════
#  STEAM INVENTORY  (public inventory endpoint — no API key / login)
#
#  Valve disabled the IEconItems Web-API for CS:GO/CS2 long ago, so an API key
#  cannot read an inventory. Every tool uses the community endpoint
#  /inventory/<steamid64>/730/2 instead, which only requires the inventory to
#  be PUBLIC. We resolve a profile URL / vanity to a SteamID64 with the public
#  ?xml=1 profile endpoint (also no key), then read + parse the inventory JSON.
# ═══════════════════════════════════════════════════════
def _http_get_text(url, timeout=15):
    try:
        req = urllib.request.Request(url, headers=BROWSER_HEADERS)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            if r.info().get('Content-Encoding') == 'gzip':
                raw = gzip.decompress(raw)
            return raw.decode('utf-8', 'replace'), 200
    except urllib.error.HTTPError as e:
        return None, e.code
    except Exception:
        return None, 0

def _steam_web_key():
    """The Steam Web API key: the encrypted key store first (shared with the
    Portfolio app's trade history; Settings -> Keys), else config's env value.
    Read at call time: a key saved while the app runs applies at once."""
    try:
        k = keystore.steam_web_key()
        if k:
            return k
    except Exception:
        pass
    return STEAM_API_KEY


def _is_real_key(k):
    """True if config.py holds a plausible real Steam Web API key (32 hex),
    not the shipped dead placeholder."""
    k = (k or '').strip()
    return len(k) == 32 and bool(re.match(r'^[0-9A-Fa-f]{32}$', k)) and k.upper() != 'C8D96F1A08EAAD041DD47833B239E3F9'

def resolve_steamid(id_or_url):
    """Return a SteamID64 from a raw id, a /profiles/ URL, or an /id/ vanity.

    A vanity is resolved via the Web API (api.steampowered.com — NOT subject to
    the community-market 429 block) when a real API key is configured, falling
    back to the public profile XML (no key) otherwise. This is the one place the
    API key genuinely helps the inventory feature."""
    s = (id_or_url or '').strip()
    if not s:
        return None
    m = re.search(r'/profiles/(7656\d{13})', s) or re.search(r'^(7656\d{13})$', s) or re.search(r'(7656\d{13})', s)
    if m:
        return m.group(1)
    mv = re.search(r'/id/([^/?#]+)', s)
    vanity = mv.group(1) if mv else (s if re.match(r'^[A-Za-z0-9_.\-]{2,32}$', s) else None)
    if not vanity:
        return None
    _wkey = _steam_web_key()
    if _is_real_key(_wkey):
        data = fetch_json('https://api.steampowered.com/ISteamUser/ResolveVanityURL/v1/'
                          f'?key={_wkey}&vanityurl={urllib.parse.quote(vanity)}')
        if data and data.get('response', {}).get('success') == 1 and data['response'].get('steamid'):
            return data['response']['steamid']
    if pf_bridge.gate('steam', 'resolve'):
        return None                          # the shared limit says wait: send nothing
    _t0 = time.time()
    txt, status = _http_get_text(f'https://steamcommunity.com/id/{urllib.parse.quote(vanity)}/?xml=1')
    pf_bridge.account('steam', 'resolve', status, _t0, latency_ms=int((time.time() - _t0) * 1000))
    if txt:
        mm = re.search(r'<steamID64>(\d{17})</steamID64>', txt)
        if mm:
            return mm.group(1)
    return None

STEAM_IMG = 'https://community.cloudflare.steamstatic.com/economy/image/'

def _asset_props_map(data):
    """assetid -> {'float':.., 'paint_seed':..} from the inventory's
    `asset_properties` block. Steam now returns the exact Wear Rating
    (float) and Pattern Template (paint seed) in the PUBLIC inventory
    response — no login, no inspect API, no extra request needed."""
    out = {}
    for e in (data.get('asset_properties') or []):
        aid = e.get('assetid')
        if not aid:
            continue
        rec = {}
        for p in (e.get('asset_properties') or []):
            pid = p.get('propertyid')
            if pid == 1 and p.get('int_value') is not None:        # Pattern Template
                try: rec['paint_seed'] = int(p['int_value'])
                except (TypeError, ValueError): pass
            elif pid == 2 and p.get('float_value') is not None:    # Wear Rating
                try: rec['float'] = float(p['float_value'])
                except (TypeError, ValueError): pass
            elif pid == 6 and isinstance(p.get('string_value'), str):   # the item itself, for its 2026 inspect link
                rec['inspect_data'] = p['string_value']
        if rec:
            out[aid] = rec
    return out

# ════════════════════════════════════════════════════════
#  APPLIED STICKERS / CHARMS
#  Steam does not expose applied stickers as structured fields. It renders them
#  into one of the item's `descriptions` blocks as an HTML fragment:
#
#    <div id="sticker_info" name="sticker_info" title="Sticker">
#      <center><img src="...Kato14_titan_holo.png"><img src="...">
#      <br>Sticker: Titan (Holo) | Katowice 2014, Reason Gaming | Katowice 2014
#      </center></div>
#
#  Charms use the same shape with id="keychain_info" and a "Charm:" label.
#  We key on the id/name attribute and the label word rather than the exact
#  markup, because the styling attributes change and the block is cosmetic.
#
#  ⚠ SCRAPE / WEAR % IS NOT AVAILABLE HERE. The public inventory only carries
#  the sticker NAME and IMAGE. Per-sticker wear lives in the item's protobuf
#  behind the inspect link (game coordinator), which needs a logged-in client
#  or a keyed third party. We surface names + value instead of faking a number.
# ════════════════════════════════════════════════════════
_APPLIED_BLOCK = re.compile(
    r'(?is)<div[^>]*(?:id|name|class)\s*=\s*"(sticker_info|keychain_info)"[^>]*>(.*?)</div>')
_IMG_TAG = re.compile(r'(?is)<img[^>]*>')
_ATTR_SRC = re.compile(r'(?i)\bsrc\s*=\s*"([^"]*)"')
_ATTR_TITLE = re.compile(r'(?i)\btitle\s*=\s*"([^"]*)"')
# title is "<Type>: <Name>" — verified against real inventory data, where Type is
# one of Sticker / Charm / Souvenir Charm / Sticker Slab / Patch.
_TITLE_SPLIT = re.compile(r'^\s*(Sticker Slab|Souvenir Charm|Sticker|Charm|Patch)\s*:\s*(.+)$', re.I)
# fallback only: the trailing "<br>Sticker: a, b, c" line. Comma-joined, so a
# name containing a comma would split wrongly — that is exactly why the per-image
# title above is preferred (0 of 163 real stickers were missing one).
_TRAILING = re.compile(
    r'(?is)<br\s*/?>\s*(Sticker Slab|Souvenir Charm|Sticker|Charm|Patch)\s*:\s*(.*?)(?:</center>|</div>|$)')
_TAGS = re.compile(r'(?s)<[^>]+>')

# which bucket each label type belongs in
_APPLIED_BUCKET = {'sticker': 'stickers', 'sticker slab': 'stickers',
                   'charm': 'charms', 'souvenir charm': 'charms',
                   'patch': 'patches'}

_CATALOG_IDX = {'mtime': None, 'stickers': {}, 'charms': {}}


def _catalog_index():
    """{normalised name -> index} for stickers and charms, reloaded if the
    catalog file changes on disk. Used to turn an applied sticker's display
    name into a real CSFloat/Steam link."""
    try:
        mt = os.path.getmtime(CATALOG_PATH)
    except OSError:
        return _CATALOG_IDX
    if _CATALOG_IDX['mtime'] == mt:
        return _CATALOG_IDX
    try:
        cat = json.load(open(CATALOG_PATH, encoding='utf-8'))
    except Exception:
        return _CATALOG_IDX
    def norm(n): return re.sub(r'\s+', ' ', (n or '')).strip().lower()
    _CATALOG_IDX['stickers'] = {norm(s['n']): s.get('s') for s in cat.get('stickers', [])}
    _CATALOG_IDX['charms']   = {norm(s['n']): s.get('k') for s in cat.get('charms', [])}
    _CATALOG_IDX['mtime'] = mt
    return _CATALOG_IDX


def _parse_applied(desc):
    """-> {'stickers': [...], 'charms': [...], 'patches': [...]}, each entry
    {name, full_name, kind, icon, index}. Empty lists when the item has none, so
    the frontend can treat every item uniformly.

    Reads the per-image `title` attribute rather than the trailing comma-joined
    line: it pairs each name to its own image and cannot be broken by a name
    that contains a comma. The trailing line is kept as a fallback for blocks
    whose images somehow lack titles."""
    out = {'stickers': [], 'charms': [], 'patches': []}
    idx = _catalog_index()

    def add(kind, name, icon):
        kind_l = (kind or 'sticker').lower()
        bucket = _APPLIED_BUCKET.get(kind_l, 'stickers')
        # market_hash_name form: souvenir charms are still listed as "Charm | ..",
        # sticker slabs as "Sticker | .."
        prefix = 'Charm' if bucket == 'charms' else ('Patch' if bucket == 'patches' else 'Sticker')
        full = f'{prefix} | {name}'
        table = {'charms': idx['charms'], 'stickers': idx['stickers']}.get(bucket, {})
        # catalog.json only stores BASE sticker names ("Sticker | Imperial Esports
        # (Foil)"), never the tournament form ("... | Copenhagen 2024"), so the
        # index resolves for charms but rarely for stickers. It doesn't matter:
        # `full` IS the market_hash_name, which is all a market link needs.
        out[bucket].append({
            'name': name,                                  # "Titan (Holo) | Katowice 2014"
            'full_name': full,                             # market_hash_name form
            'kind': kind_l,                                # sticker / charm / patch / ...
            'icon': icon or None,
            'index': table.get(re.sub(r'\s+', ' ', full).strip().lower()),
            'steam_url': 'https://steamcommunity.com/market/listings/730/'
                         + urllib.parse.quote(full),
        })

    for b in (desc.get('descriptions') or []):
        val = b.get('value') or ''
        if 'sticker_info' not in val and 'keychain_info' not in val:
            continue
        for _kind, inner in _APPLIED_BLOCK.findall(val):
            got = 0
            for tag in _IMG_TAG.findall(inner):
                t = _ATTR_TITLE.search(tag)
                if not t:
                    continue
                m = _TITLE_SPLIT.match(t.group(1))
                if not m:
                    continue
                src = _ATTR_SRC.search(tag)
                add(m.group(1), m.group(2).strip(), src.group(1) if src else None)
                got += 1
            if got:
                continue
            m = _TRAILING.search(inner)          # fallback: no usable image titles
            if not m:
                continue
            for nm in [n.strip() for n in _TAGS.sub('', m.group(2)).split(',') if n.strip()]:
                add(m.group(1), nm, None)
    return out


def _parse_inv_item(asset, desc, steamid64, props=None):
    props = props or {}
    tags = {t.get('category'): t for t in desc.get('tags', []) if t.get('category')}
    def tag(cat): return (tags.get(cat) or {}).get('localized_tag_name')
    mhn   = desc.get('market_hash_name') or desc.get('name') or ''
    rarity_t = tags.get('Rarity') or {}
    quality  = tag('Quality')            # Normal / StatTrak™ / Souvenir / ★
    exterior = tag('Exterior')           # Factory New / Minimal Wear / ...
    # inspect link (fill in owner + asset placeholders)
    inspect = None
    for act in (desc.get('actions') or []):
        link = act.get('link') or ''
        if 'preview' in link.lower() or 'inspect' in (act.get('name','')).lower():
            inspect = (link.replace('%owner_steamid%', steamid64)
                           .replace('%assetid%', str(asset.get('assetid', '')))
                           .replace('%propid:6%', props.get('inspect_data') or ''))
            if re.search(r'%[a-z_]+(:\d+)?%', inspect) or inspect.endswith('%20'):
                inspect = None      # a placeholder Steam left unfilled (31 Oct 2026): no link, not a broken one
            break
    marketable = int(desc.get('marketable', 0)) == 1
    applied = _parse_applied(desc)
    return {
        # Steam's per-copy id — the only stable handle on an individual item.
        # Used by the Investments registry to build composite asset UIDs.
        'asset_id':        str(asset.get('assetid', '')),
        'name':            desc.get('name') or mhn,
        'market_hash_name': mhn,
        'type':            tag('Type'),
        'weapon':          tag('Weapon'),
        'exterior':        exterior,
        'quality':         quality,
        'rarity':          rarity_t.get('localized_tag_name'),
        'rarity_color':    ('#' + rarity_t['color']) if rarity_t.get('color') else None,
        'stattrak':        bool(quality and 'StatTrak' in quality),
        'souvenir':        bool(quality and 'Souvenir' in quality),
        'tradable':        int(desc.get('tradable', 0)) == 1,
        'marketable':      marketable,
        'icon':            STEAM_IMG + desc['icon_url'] if desc.get('icon_url') else None,
        'inspect':         inspect,
        'inspectable':     bool(inspect),
        'steam_url':       (f'https://steamcommunity.com/market/listings/730/{urllib.parse.quote(mhn)}'
                            if marketable and mhn else None),
        # CSFloat is a marketplace search — only meaningful for marketable items
        # (medals/coins/badges are Not Marketable, so no link/buttons for them).
        'csfloat_url':     (f'https://csfloat.com/search?market_hash_name={urllib.parse.quote(mhn)}'
                            if marketable and mhn else None),
        # Exact float (Wear Rating) + paint seed (Pattern Template), straight from
        # the public inventory data. None for un-floated items (cases/medals/etc.).
        'float':           props.get('float'),
        'paint_seed':      props.get('paint_seed'),
        # Applied stickers / charms, parsed out of the rendered HTML block.
        # Names + images only — Steam does not expose per-sticker wear here.
        'stickers':        applied['stickers'],
        'charms':          applied['charms'],
        'patches':         applied['patches'],
    }

def steam_inventory(steamid64, fresh=False, ttl=None):
    """Fetch + parse a public CS2 inventory. Returns {items, count} or
    {error, reason}. Rate-limit-light: one request per 5000 items.

    Three things guard Valve's strictest endpoint (see CACHE_INVENTORY):
      * the result is cached for `ttl` (default a day, user-configurable)
      * STEAM_INV_BREAKER refuses to call at all while blocked — retrying into
        a block is what turns a short throttle into an all-day one
      * a stale copy is served when Steam says no, labelled with its age,
        rather than showing an empty tab
    """
    ck = f'inv_{steamid64}'
    try:
        ttl = int(ttl) if ttl else CACHE_INVENTORY
    except (TypeError, ValueError):
        ttl = CACHE_INVENTORY
    ttl = max(CACHE_INVENTORY_MIN, min(CACHE_INVENTORY_MAX, ttl))

    cached, fetched_at, expires = cache_entry(ck)
    age = int(time.time() - fetched_at) if fetched_at else None

    def _stamp(data, stale, extra=None):
        out = dict(data)
        out['fetchedAt'] = fetched_at
        out['ageSeconds'] = age
        out['stale'] = stale
        out['ttl'] = ttl
        if extra:
            out.update(extra)
        return out

    def _fallback(reason, message):
        """Steam refused. Show the last good copy if we still have one."""
        _st, _left = STEAM_INV_BREAKER.state()
        if cached and cached.get('items') and age is not None and age <= INVENTORY_STALE_MAX:
            return _stamp(cached, True, {'reason': reason, 'message': message,
                                         'pausedFor': _left})
        return {'error': True, 'reason': reason, 'message': message,
                'pausedFor': _left}

    if not fresh and cached and expires and time.time() < expires:
        log_cache_hit('inventory', steamid64)
        return _stamp(cached, False)

    # Refuse to send anything while Valve is blocking us: each request made
    # during a block restarts its timer, so "Retry" used to dig the hole deeper.
    if not STEAM_INV_BREAKER.allow():
        _st, _left = STEAM_INV_BREAKER.state()
        _log_steam('inventory', steamid64, 'PAUSED', 0, paused=_left)
        return _fallback('paused',
                         f"Steam is rate-limiting inventory requests from this IP. Not sending "
                         f"any for another {max(1, _left // 60)} min — every request made during "
                         f"a block extends it. Your other data is unaffected.")
    # Valve rate-limits this endpoint VERY aggressively (it can return a bare
    # `null` — HTTP 200 or 429 — after only a few requests). count is capped at
    # 2000 per community best-practice to be gentler; we paginate if needed.
    RATE_HELP = ("Steam's inventory endpoint is heavily rate-limited by Valve and your IP is "
                 "currently throttled. Wait a while and retry, or restart your router for a fresh IP. "
                 "Also confirm your CS2 inventory is set to Public (Edit Profile → Privacy → Inventory → Public).")
    items, start, pages, complete = [], None, 0, False
    while pages < 12:                     # up to 24k items; almost always 1 page
        pages += 1
        url = f'https://steamcommunity.com/inventory/{steamid64}/730/2?l=english&count=2000'
        if start:
            url += f'&start_assetid={start}'
        # The ONE shared limit (spec Q7): the same (steam, inventory) wait and
        # hourly budget the Portfolio app's signed-in inventory reads use.
        _shared_held = pf_bridge.gate('steam', 'inventory')
        if _shared_held:
            STEAM_INV_BREAKER.release()
            if items:
                break
            return _fallback('paused', f"Not reading the inventory right now: {_shared_held}. "
                                       f"Your other data is unaffected.")
        STEAM_LIMITER.acquire()
        _t0 = time.time()
        data, status = _http_get_json(url, INVENTORY_HEADERS)
        _limited = status == 429 or (data is None and status == 200)
        pf_bridge.account('steam', 'inventory', status, _t0, latency_ms=int((time.time() - _t0) * 1000),
                          retry_after=getattr(_LAST_HTTP, 'retry_after', None),
                          soft_limited=(data is None and status == 200))
        with _stats_lock:
            _steam_stats['requests'] += 1
            if _limited:
                _steam_stats['rate_limited'] += 1
        # Feed the breaker: a 429 (or the tell-tale 200+`null`) counts as a
        # rejection, anything else clears it.
        STEAM_INV_BREAKER.record(429 if _limited else status)
        if status == 403:
            return {'error': True, 'reason': 'private',
                    'message': 'That inventory is private. Set Steam → Edit Profile → Privacy → "Inventory" to Public.'}
        if _limited:
            if items:
                break
            _log_429(url)
            return _fallback('rate_limited', RATE_HELP)
        if status == 0:
            if items:
                break
            return _fallback('network',
                             'Could not reach Steam (network issue). Check your connection and retry.')
        if not data:
            if items:
                break
            return _fallback('unavailable',
                             f'Steam returned an unexpected response (HTTP {status}). Wait a moment and retry.')
        descs = {f"{d.get('classid')}_{d.get('instanceid')}": d for d in (data.get('descriptions') or [])}
        aprops = _asset_props_map(data)          # exact float + paint seed per asset
        for a in (data.get('assets') or []):
            d = descs.get(f"{a.get('classid')}_{a.get('instanceid')}")
            if d:
                items.append(_parse_inv_item(a, d, steamid64, aprops.get(a.get('assetid'))))
        if data.get('more_items') and data.get('last_assetid'):
            start = data['last_assetid']
        else:
            complete = True               # Steam's last page: the whole inventory
            break
    # `complete` (merged app, Q11): only a whole read is handed to the Portfolio
    # app, where a missing item would otherwise read as one that left
    result = {'items': items, 'count': len(items), 'complete': complete}
    cache_set(ck, result, ttl)
    fetched_at, age = int(time.time()), 0
    return _stamp(result, False)


def fetch_fx_rates(base='USD'):
    """Fetch live FX rates — uses frankfurter.app (free, no key needed)."""
    ck = f'fx_{base}'
    cached = cache_get(ck)
    # Served while it has the three the app relies on: a rate Frankfurter
    # lacks today would otherwise send every call back to the fetcher.
    if cached and {'USD', 'GBP', 'EUR'} <= set(cached): return cached
    # Merged app (spec Q15): ONE exchange-rate fetcher for the whole app, the
    # Portfolio app's (Frankfurter v2, ECB's rate, at most once a base per 6 h,
    # through the shared seam). Only when it has no rate does the tracker ask
    # Frankfurter itself -- and then through the same wait and budget.
    shared = pf_bridge.fx_rates(base)
    if shared:
        cache_set(ck, shared, 3600)
        return shared
    if pf_bridge.gate('frankfurter', 'rates'):
        return None
    # Frankfurter is ECB-backed, free, no auth
    url = f"https://api.frankfurter.app/latest?from={base}&to={','.join(currencies.CURRENCIES)}"
    _t0 = time.time()
    data, _st = _http_get_json(url)
    pf_bridge.account('frankfurter', 'rates', _st, _t0, latency_ms=int((time.time() - _t0) * 1000),
                      retry_after=getattr(_LAST_HTTP, 'retry_after', None))
    if data and data.get('rates'):
        result = {base: 1.0, **data['rates']}
        cache_set(ck, result, 3600)  # cache 1 hour
        return result
    return None



# ═══════════════════════════════════════════════════════
#  THE PORTFOLIO APP (portfolio/, /pf/) — shared data and limits
#  (spec .scratch/portfolio-merge: Q7 one shared limit, Q15 read once)
# ═══════════════════════════════════════════════════════
_SKINPORT_SYNC_LOCK = threading.Lock()
SKINPORT_SHARED_MAX_AGE = 36 * 3600     # older than this, the Portfolio app reads Skinport itself


def _pf_skinport_shared(cap_name, names, cur):
    """The Portfolio app's Skinport refresh, answered from the tracker's own
    copy of Skinport's whole market, so Skinport is read ONCE for both.

    Brings the copy up to date first (free when it is fresh: min interval +
    ETag), then maps the held names exactly as the Portfolio app's Skinport
    manifest does: `prices` -> the lowest ask (with quantity); `sales_history`
    -> the 7/30/90-day sale medians (with volume). Doppler phases arrive
    already collapsed to the cheapest phase, as the Steam name means.
    -> {'points', 'ts', 'requests'}, or None (no fresh copy: it reads itself)."""
    if not (_SKINPORT_OK and SKINPORT_ENABLED) or str(cur).upper() != str(SKINPORT_CURRENCY).upper():
        return None
    conn = get_db()
    try:
        _skinport.ensure_tables(conn)
        with _SKINPORT_SYNC_LOCK:
            r = _skinport.sync(conn, SKINPORT_CURRENCY, SKINPORT_INTERVAL_HOURS, SKINPORT_SALES_INTERVAL_HOURS)
        sent = sum(1 for k in ('items', 'sales') if (r.get(k) or {}).get('status') not in (None, 'skipped', 'backoff'))
        meta_key = 'items_checked' if cap_name == 'prices' else 'sales_checked'
        row = conn.execute('SELECT value FROM skinport_meta WHERE key=?', (meta_key,)).fetchone()
        ts = int(row[0]) if row and row[0] else 0
        if not ts or time.time() - ts > SKINPORT_SHARED_MAX_AGE:
            return None
        names = sorted(n for n in (names or []) if n)
        points = []
        for i in range(0, len(names), 400):
            chunk = names[i:i + 400]
            q = ','.join('?' * len(chunk))
            if cap_name == 'prices':
                for x in conn.execute(f'SELECT market_hash, min_price, quantity, currency FROM skinport_items '
                                      f'WHERE market_hash IN ({q})', chunk):
                    if x['min_price'] is not None:
                        points.append({'market_hash_name': x['market_hash'], 'kind': 'ask', 'window': None,
                                       'price': x['min_price'], 'currency': x['currency'] or cur,
                                       'quantity': x['quantity'], 'volume': None})
            elif cap_name == 'sales_history':
                for x in conn.execute(f'SELECT market_hash, currency, v7_median, v7_volume, v30_median, v30_volume, '
                                      f'v90_median, v90_volume FROM skinport_sales WHERE market_hash IN ({q})', chunk):
                    for win in ('7', '30', '90'):
                        p = x[f'v{win}_median']
                        if p is not None:
                            points.append({'market_hash_name': x['market_hash'], 'kind': 'sale_agg',
                                           'window': f'{win}d', 'price': p, 'currency': x['currency'] or cur,
                                           'quantity': None, 'volume': x[f'v{win}_volume']})
            else:
                return None
        return {'points': points, 'ts': ts, 'requests': sent}
    finally:
        conn.close()


def _pf_overview_shared(name, cur):
    """The Portfolio app's Steam price read for one held item, answered from
    the tracker's own priceoverview cache when it holds a reading (the
    Portfolio app decides whether it is fresh enough). Never sends."""
    data, fetched, _exp = cache_entry(f'steam_po_{name}_{str(cur).upper()}')
    if not isinstance(data, dict) or not data.get('lowest'):
        return None
    ts = int(data.get('fetchedAt') or fetched or 0)
    pts = [{'kind': 'ask', 'window': None, 'price': float(data['lowest']), 'currency': str(cur).upper(),
            'volume': None}]
    if data.get('median'):
        pts.append({'kind': 'sale_agg', 'window': '24h', 'price': float(data['median']),
                    'currency': str(cur).upper(), 'volume': data.get('volume')})
    return {'points': pts, 'ts': ts}


def _pf_inventory_read(steamid):
    """The tracker's last WHOLE Inventory read of `steamid` (any age; the
    Portfolio app decides if it is fresh enough). Never sends."""
    data, fetched, _exp = cache_entry(f'inv_{steamid}')
    if not isinstance(data, dict) or not data.get('complete') or not isinstance(data.get('items'), list):
        return None
    return {'items': data['items'], 'count': len(data['items']), 'fetchedAt': int(fetched or 0)}


def _pf_inventory_push(steamid, result, signed_in):
    """A whole read made by the Portfolio app (its "Read inventories now"
    button or its daily read) replaces the Inventory tab's cached copy, so
    one Steam read serves both. Labelled, so the tab can say where it came from."""
    if not isinstance(result, dict) or not isinstance(result.get('items'), list):
        return
    cache_set(f'inv_{steamid}', {'items': result['items'], 'count': len(result['items']), 'complete': True,
                                 'readBy': 'signed_in' if signed_in else 'portfolio'}, CACHE_INVENTORY)


def _pf_resolve(text):
    r = resolve_steamid(text)
    return r if isinstance(r, str) and r.isdigit() and len(r) == 17 else None


def apply_request_speed(settings):
    """Settings -> Request speed, applied at once, no restart: the tracker's own
    Steam price pace and hourly cap here, the shared budget's ceiling and the
    fetch-mode override in the Portfolio app's seam."""
    STEAM_PRICE_LIMITER.min_interval = 60.0 / max(1, int(settings['per_min']))
    STEAM_PRICE_BUDGET.per_hour = int(settings['per_hour'])
    return pf_bridge.apply_speed(settings)


def _speed_dir():
    """Where request_speed.json lives: data/, or the offline server's throwaway folder."""
    return os.environ.get('CS2T_SPEED_DIR') or rooted('data')


def request_speed_status():
    s = request_speed.load(_speed_dir())
    out = request_speed.public(s)
    out['live'] = {
        'per_min': round(60.0 / STEAM_PRICE_LIMITER.min_interval, 1) if STEAM_PRICE_LIMITER.min_interval else None,
        'per_hour': STEAM_PRICE_BUDGET.per_hour,
        'price_used_hour': STEAM_PRICE_BUDGET.used(),
        'shared': pf_bridge.steam_status(),
    }
    return out


def diagnostics():
    """Settings -> Diagnostics (merged app). Local reads only: never a request,
    never a key value (only whether one is set). A part that fails says so
    instead of taking the panel down."""
    def safe(fn):
        try:
            return fn()
        except Exception as e:
            return {'error': f'{type(e).__name__}: {e}'}

    def db_counts():
        conn = get_db()
        try:
            def size(p):           # the database file and its write-ahead log
                return sum(os.path.getsize(p + x) for x in ('', '-wal') if os.path.exists(p + x))
            return {'price_points': conn.execute('SELECT COUNT(*) FROM price_history').fetchone()[0],
                    'cache_rows': conn.execute('SELECT COUNT(*) FROM cache').fetchone()[0],
                    'size_mb': round(size(DB_PATH) / 1e6, 1),
                    'portfolio_size_mb': round(size(os.path.join(pf_bridge.data_dir(), 'portfolio.db')) / 1e6, 1)}
        finally:
            conn.close()

    return {
        'steam_rate': safe(steam_rate_health),
        'steam_cache': safe(steam_cache_state),
        'shared': safe(pf_bridge.steam_status),
        'speed': safe(lambda: request_speed.load(_speed_dir())),
        'portfolio': safe(pf_bridge.diag),
        'skinport': safe(skinport_state),
        'csroi': safe(csroi_state),
        'keys': safe(lambda: {'csfloat': bool(keystore.csfloat_key()), 'steam_web': bool(_steam_web_key()),
                              'encrypted': keystore.encrypted(), 'private': keystore.private()}),
        'db': safe(db_counts),
        'server_time_utc': datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S'),
    }


def wire_portfolio():
    """Hand the Portfolio app the tracker's shared copies and route the
    tracker's Skinport sync through the shared limit, then apply the saved
    Request speed. Called at start (and by tests), after pf_bridge loads."""
    pf_bridge.share(skinport=_pf_skinport_shared, steam_overview=_pf_overview_shared,
                    inventory_read=_pf_inventory_read, inventory_push=_pf_inventory_push, resolve=_pf_resolve,
                    own_price_rows=own_price_rows,
                    asking_sources={'steam': ask_steam, 'skinport': ask_skinport})
    # Phase 9: the market database is backed up with the Portfolio's, into a
    # `backups` folder beside it (the installer never touches it).
    pf_bridge.back_up_too('Market data (cs2tracker.db)', DB_PATH,
                          os.path.join(os.path.dirname(DB_PATH), 'backups'), 'cs2tracker-backup-')
    if _SKINPORT_OK:
        _skinport.GATE = lambda fam: pf_bridge.gate('skinport', fam)
        _skinport.ACCOUNT = lambda fam, st, t0, ms, ra: pf_bridge.account(
            'skinport', fam, st, t0, latency_ms=ms, retry_after=ra)
    return apply_request_speed(request_speed.load(_speed_dir()))


# ═══════════════════════════════════════════════════════
#  SKINPORT — cross-market enrichment
# ═══════════════════════════════════════════════════════
SKINPORT_LOOP_S = getattr(_cfg, 'SKINPORT_LOOP_S', 600)


def _skinport_sync_daemon():
    """Sync Skinport in the background at startup, then daily.

    Deliberately a daemon thread: the first run downloads a couple of MB and
    must never delay the UI. Everything it touches is Skinport-only, so a
    failure here cannot affect Steam data or the rest of the app.
    """
    if not (_SKINPORT_OK and SKINPORT_ENABLED):
        return
    hour = None
    while True:
        try:
            conn = get_db()
            with _SKINPORT_SYNC_LOCK:     # the Portfolio app may ask for the same sync
                r = _skinport.sync(conn, SKINPORT_CURRENCY,
                                   SKINPORT_INTERVAL_HOURS,
                                   SKINPORT_SALES_INTERVAL_HOURS)
            conn.close()
            it, sa = r.get('items') or {}, r.get('sales') or {}
            # 24 Oct 2026: listings every 10 minutes; the day's history point
            # and the index level stay hourly (18,700 rows a write).
            if it.get('status') == 'updated':
                shared_stale('ms_index')      # rebuilt here, so a search never waits for it
                ms_index()
            now_hour = int(time.time()) // 3600
            if now_hour == hour:
                time.sleep(SKINPORT_LOOP_S)
                continue
            hour = now_hour
            # Skinport publishes no history, so this snapshot IS the history.
            # Bucketed by day; a one-time approximate seed runs on first sync.
            try:
                conn3 = get_db()
                skinport_history_seed(conn3)
                _h = skinport_history_record(conn3)
                conn3.close()
                if _h.get('written'):
                    print(f"[SKINPORT] history point stored for {_h['written']:,} items")
            except Exception as e:
                print(f"[SKINPORT] history record failed: {type(e).__name__}: {e}")

            # The index is derived from the data we just refreshed, so this
            # is the moment it is worth recording. Costs nothing extra.
            try:
                conn2 = get_db()
                mi = market_index_record(conn2)
                conn2.close()
                if mi.get('level') is not None:
                    print(f"[INDEX] market level {mi['level']} "
                          f"({mi['basket']:,} items)")
            except Exception as e:
                print(f"[INDEX] record failed: {type(e).__name__}: {e}")
            if r.get('status') != 'skipped':
                print(f"[SKINPORT] items {it.get('status')} "
                      f"({it.get('written', 0):,} rows) · sales {sa.get('status')} "
                      f"({sa.get('written', 0):,} rows) · {r.get('seconds')}s")
        except Exception as e:
            print(f"[SKINPORT] sync error: {type(e).__name__}: {e}")
        time.sleep(SKINPORT_LOOP_S)


def _skinport_tradable_from():
    """When Skinport's prices became its tradable listings (24 Oct 2026; before,
    trade-locked only, about 5% cheaper): the price chart marks the day. None
    before the first such read."""
    try:
        conn = get_db()
        try:
            v = _skinport._meta_get(conn, 'items_tradable_since')
        finally:
            conn.close()
        return int(v) if v else None
    except Exception:
        return None


def _skinport_shown():
    """Skinport data may be SHOWN: loaded, enabled, and ticked in Settings ->
    Marketplaces. Recording ignores the tick (the sync, the daily history
    snapshots, the market index, the Portfolio's share): unticking only
    hides, so ticking it back leaves no gap."""
    return bool(_SKINPORT_OK and SKINPORT_ENABLED) and pf_bridge.market_on('skinport')


def _sp_fee(sp_fee):
    """The Skinport fee: the caller's, else Settings' shared fee table, else
    the config default."""
    return float(sp_fee) if sp_fee is not None else pf_bridge.market_fee('skinport', SKINPORT_FEE_PERCENT)


def skinport_attach(items):
    """Add Skinport price/volume to a list of Steam items, in place.

    Adds nothing when Skinport data is absent, so every caller degrades to
    exactly its previous behaviour. Fields are namespaced `sp*` and are always
    rendered as Skinport in the UI — they are never blended into the Steam
    price.
    """
    if not (items and _skinport_shown()):
        return items
    try:
        conn = get_db()
        data = _skinport.lookup(conn, [i.get('hashName') for i in items])
        conn.close()
    except Exception as e:
        print(f"[SKINPORT] lookup failed: {type(e).__name__}: {e}")
        return items
    try:
        conn = get_db()
        _RS_CACHE = item_relative_strength([i.get('hashName') for i in items], conn)
        conn.close()
    except Exception:
        _RS_CACHE = {}
    for it in items:
        d = data.get(it.get('hashName'))
        if not d:
            continue
        it['spPrice']    = d['price']
        it['spMedian']   = d['median']
        it['spListed']   = d['listed']
        it['spVol24']    = d['vol24']
        it['spVol7']     = d['vol7']
        it['spVol30']    = d['vol30']
        it['spVol90']    = d['vol90']
        it['spUrl']      = d['url']
        it['spVariants'] = d.get('variants', 1)
        it['spCurrency'] = d['currency']
        _rs = _RS_CACHE.get(it.get('hashName'))
        if _rs:
            it['rs'] = _rs
        # Skinport liquidity uses the same scoring as Steam's so the two
        # columns are directly comparable — days-to-clear against listings.
        if d['vol24'] is not None:
            it['spLiquidity'] = liquidity_score(d['vol24'], d['listed'],
                                                volume_known=True)
            # Phase 4.5: the row's liquidity on both markets' sales together
            if it.get('liquidity') and it.get('volumeKnown'):
                it['liquidity'] = liquidity_all((it.get('volume24h') or 0, it.get('sellCount') or 0), d)
        # Per-row cross-market note: buy on Steam at its ask, sell on Skinport
        # at what actually trades there. Phase-split items are not comparable.
        if (d.get('variants') or 1) == 1:
            _sale = sale_price(d.get('median24'), d.get('vol24') or 0,
                               d.get('median7'), d.get('vol7') or 0,
                               d.get('median30'), d.get('vol30') or 0)
            arb = arbitrage_edge(it.get('sellPrice'), _sale,
                                 _sp_fee(None), 'of')
            if arb:
                it['arb'] = arb
    return items


def realisable_sale(sale_median, lowest_ask):
    """What you would ACTUALLY receive listing an item on that venue.

    Capped at the current lowest ask. To sell you have to meet the cheapest
    listing already there — if someone is asking less than recent sales fetched,
    the market has softened and the older median is no longer available to you.

    Measured on real data: on 264 tracked items the lowest ask sat BELOW the
    recent median sale, by up to 60%. Using the median alone invented that
    difference as profit.
    """
    if sale_median is None:
        return None
    if lowest_ask is None:
        return float(sale_median)
    return float(min(sale_median, lowest_ask))


def clearance_days(listed, volume30):
    """How long the listings already ahead of you would take to clear.

    Capital tied up for months is not a return, however good the percentage
    looks. None when nothing sells at all.
    """
    per_day = (volume30 or 0) / 30.0
    if per_day <= 0:
        return None
    return round((listed or 0) / per_day, 1)


def clearance_band(days):
    """Plain-language exit speed, derived from days-to-clear.

    Deliberately NOT liquidity_score(): that is calibrated against Steam's
    24-hour volumes, which run into the thousands. Feeding it a Skinport rate
    of ~2 sales a day made an item that clears in 4 days read as "frozen",
    which is the opposite of the truth.
    """
    if days is None:
        return {'band': 'no sales', 'label': 'nothing has sold in 30 days'}
    if days < 3:
        return {'band': 'fast', 'label': f'clears in about {days:.0f} days'}
    if days < 10:
        return {'band': 'steady', 'label': f'about {days:.0f} days of listings ahead'}
    if days < 30:
        return {'band': 'slow', 'label': f'about {days:.0f} days to clear — capital sits'}
    return {'band': 'illiquid', 'label': f'about {days:.0f} days to clear — effectively stuck'}


def sale_price(median24=None, vol24=0, median7=None, vol7=0,
               median30=None, vol30=0):
    """What an item actually SELLS for on a venue — not what someone asks.

    Prefers the most recent window that has real trades behind it, because a
    stale 90-day median describes a different market. Returns None when nothing
    has sold: with no trades there is no sale price, and inventing one is how a
    listing that will never sell becomes a "profit".
    """
    for med, vol, need in ((median24, vol24, 1), (median7, vol7, 2),
                           (median30, vol30, 3)):
        if med and (vol or 0) >= need:
            return float(med)
    return None


def arbitrage_edge(buy_ask, sell_sale, sell_fee_percent, sell_fee_mode='of'):
    """Net result of buying at an ASK and selling at a realised SALE price.

    `sell_fee_mode` differs by venue and the difference is material:
      'on_top' — Steam ADDS its cut to the seller's ask, so a listing showing
                 11.50 pays the seller 11.50 / 1.15.
      'of'     — Skinport takes a percentage OF the sale, so 11.50 pays 10.12.

    Returns None when the comparison cannot be made honestly: no ask, no
    realised sale price on the selling side, or a sub-£1 item where the 2dp
    price grid and fee rounding dominate any apparent edge.
    """
    if not buy_ask or not sell_sale or buy_ask <= 0 or sell_sale <= 0:
        return None
    if buy_ask < 1.0:
        return None
    if sell_fee_mode == 'on_top':
        proceeds = sell_sale / (1.0 + sell_fee_percent / 100.0)
    else:
        proceeds = sell_sale * (1.0 - sell_fee_percent / 100.0)
    net = proceeds - buy_ask
    return {
        'buyAt': round(buy_ask, 2), 'sellAt': round(sell_sale, 2),
        'proceeds': round(proceeds, 2),
        'grossPct': round((sell_sale - buy_ask) / buy_ask * 100.0, 1),
        'netProfit': round(net, 2),
        'netPct': round(net / buy_ask * 100.0, 1),
        'feePercent': round(sell_fee_percent, 1),
    }

def cross_market_ratio(conn=None, min_volume=5, min_price=0.05):
    """The market's own Steam/Skinport price ratio, measured live.

    Steam is dearer than Skinport on ~98% of items, by a median of about 1.44x.
    That is not an inefficiency waiting to be harvested — it is the standing
    price of the fact that Steam's 15% fee is inside the quoted price and that
    Steam wallet funds cannot be withdrawn to cash. Cash markets sit at a
    persistent discount to it.

    Measuring the norm rather than assuming it means the app adapts if that
    relationship shifts, and it gives every item a fair yardstick.
    """
    own = conn is None
    conn = conn or get_db()
    try:
        rows = conn.execute(
            'SELECT market_hash, price FROM price_history p '
            'WHERE source=? AND currency=? AND recorded>=? AND price>=? '
            'AND recorded=(SELECT MAX(recorded) FROM price_history q '
            '  WHERE q.market_hash=p.market_hash AND q.source=p.source)',
            ('steam', HISTORY_CURRENCY, _TRUSTED_FROM_TS, min_price)).fetchall()
        steam = {r['market_hash']: r['price'] for r in rows}
        sp = _skinport.lookup(conn, list(steam.keys())) if _SKINPORT_OK else {}
    finally:
        if own:
            conn.close()
    ratios = []
    for name, price in steam.items():
        d = sp.get(name)
        if not d or not d.get('price') or (d.get('variants') or 1) > 1:
            continue
        if (d.get('vol30') or 0) < min_volume:
            continue
        ratios.append(price / d['price'])
    ratios.sort()
    if len(ratios) < 20:
        # Too little overlap to trust a measured norm. Say so rather than
        # inventing one — a wrong yardstick makes every row wrong.
        return {'median': None, 'n': len(ratios)}
    n = len(ratios)
    return {
        'median': round(_median(ratios), 3),
        'p25': round(ratios[n // 4], 3),
        'p75': round(ratios[3 * n // 4], 3),
        'n': n,
    }


def arbitrage_list(limit=40, min_deviation=1.25, min_sp_volume30=5,
                   min_price=1.0, include_suspect=True, max_steam_age_hours=24,
                   currency=None, steam_fee=None, sp_fee=None,
                   min_net_pct=1.0, max_clearance_days=45):
    """Cross-market opportunities priced on what actually trades.

    Local tables only — no Steam and no Skinport requests.

    Each direction is costed separately, because you pay an ask but receive a
    sale price:

      * `cash`   — buy on Steam at its lowest ask, sell on Skinport at
        Skinport's recent median SALE, minus Skinport's fee. Real withdrawable
        money, and the only direction that pays you any.
      * `credit` — buy on Skinport at its lowest ask, sell on Steam at Steam's
        recent sale price, minus Steam's fee. Profits in Steam wallet funds,
        which cannot be cashed out.

    Rows are marked `suspect` rather than promoted when the numbers cannot
    carry a trade: a stale Steam price, too few sales behind the figure, or a
    lowest ask sitting far above what the item actually sells for (an
    aspirational listing that will simply never fill).
    """
    if not (_SKINPORT_OK and SKINPORT_ENABLED):
        return {'norm': None, 'items': []}
    if not _skinport_shown():
        return {'norm': None, 'items': [], 'off': 'Skinport is unticked in Settings → Marketplaces.'}
    conn = get_db()
    try:
        _skinport.ensure_tables(conn)
        norm = cross_market_ratio(conn, min_volume=min_sp_volume30)
        rows = conn.execute(
            'SELECT market_hash, price, median_sale, recorded FROM price_history p '
            'WHERE source=? AND currency=? AND recorded>=? AND recorded=('
            '  SELECT MAX(recorded) FROM price_history q '
            '  WHERE q.market_hash=p.market_hash AND q.source=p.source)',
            ('steam', HISTORY_CURRENCY, _TRUSTED_FROM_TS)).fetchall()
        steam = {r['market_hash']: (r['price'], r['median_sale'], r['recorded'])
                 for r in rows}
        sp = _skinport.lookup(conn, list(steam.keys()))
    finally:
        conn.close()

    base = norm.get('median')
    if not base:
        return {'norm': norm, 'items': [],
                'note': 'not enough overlap between recorded Steam items and '
                        'Skinport to measure the market norm yet'}

    # Both sides are stored in HISTORY_CURRENCY; convert once for display so
    # the tab does not quietly show GBP figures under a different symbol.
    rate, disp_cur = _hist_fx(currency)
    s_fee = pf_bridge.market_fee('steam', STEAM_SELL_FEE_PERCENT) if steam_fee is None else float(steam_fee)
    p_fee = _sp_fee(sp_fee)
    now = time.time()
    out = []
    for name, (ask, med_sale, rec) in steam.items():
        d = sp.get(name)
        if not d or not d.get('price') or not ask:
            continue
        if (d.get('variants') or 1) > 1:
            continue          # phases price differently on the two venues

        sp_ask = d['price']
        sp_med = sale_price(d.get('median24'), d.get('vol24') or 0,
                            d.get('median7'), d.get('vol7') or 0,
                            d.get('median30'), d.get('vol30') or 0)
        # You cannot sell above the cheapest listing already there.
        sp_sale = realisable_sale(sp_med, sp_ask)
        vol30 = d.get('vol30') or 0
        listed = d.get('listed') or 0
        clear_d = clearance_days(listed, vol30)
        sp_liq = clearance_band(clear_d)
        age_h = (now - rec) / 3600.0
        ratio = ask / sp_ask
        dev = ratio / base

        # An ask far above what the item actually sells for is a wish, not a
        # market. MP9 Latte Rush asked 43.24 while its last 24h sale was 29.98.
        # How far the asking price sits above what the item really trades at.
        overask = (sp_ask / sp_med) if sp_med else None
        stale = age_h > max_steam_age_hours
        thin = vol30 < min_sp_volume30 or listed < 2
        no_sales = sp_sale is None
        illiquid = clear_d is None or clear_d > max_clearance_days
        suspect = bool(stale or thin or no_sales or dev >= 3.0 or dev <= 0.34
                       or (overask and overask >= 1.20))

        # Only rows priced UNUSUALLY against the norm are opportunities; a row
        # sitting at the market's normal ratio is just the market behaving
        # normally. Suspect rows bypass this because their job is to surface
        # bad data, not to propose a trade.
        if not suspect and (1.0 / min_deviation) < dev < min_deviation:
            continue

        if dev >= 1.0:
            kind = 'credit'
            # sell on Steam: use its own realised sale price when we have one
            edge = arbitrage_edge(sp_ask, med_sale or ask, s_fee, 'on_top')
            sell_basis = ('Steam median sale' if med_sale
                          else 'Steam ask (median not recorded yet)')
        else:
            kind = 'cash'
            # sell on Skinport: what actually trades there, capped at the ask
            edge = arbitrage_edge(ask, sp_sale, p_fee, 'of')
            sell_basis = 'Skinport sale price, capped at the lowest ask'
        if not edge or edge['buyAt'] < min_price:
            continue
        # A sub-1% edge cannot survive the 7-day Steam trade hold or ordinary
        # price drift, so it is not an opportunity in any useful sense.
        if not suspect and edge['netPct'] < min_net_pct:
            continue
        if suspect and not include_suspect:
            continue

        reasons = []
        if stale:     reasons.append(f'Steam price is {age_h:.0f}h old')
        if no_sales:  reasons.append('nothing has sold on Skinport')
        if thin:      reasons.append(f'only {vol30} Skinport sales in 30d')
        if overask and overask >= 1.20:
            reasons.append(f'lowest ask is {100*(overask-1):.0f}% above what it sells for')
        if illiquid and not thin:
            reasons.append('would take months to clear' if clear_d is None
                           else f'{clear_d:.0f} days of listings ahead of you')
        if dev >= 3.0 or dev <= 0.34:
            reasons.append('price gap far outside the market norm')

        # Every money figure converted once, here, so the row is internally
        # consistent and labelled with the currency it is actually in.
        for k in ('buyAt', 'sellAt', 'proceeds', 'netProfit'):
            edge[k] = round(edge[k] * rate, 2)
        out.append({
            'name': name, 'hashName': name,
            'steamPrice': round(ask * rate, 2),
            'steamMedian': round(med_sale * rate, 2) if med_sale else None,
            'spPrice': round(sp_ask * rate, 2),
            'spSale': round(sp_sale * rate, 2) if sp_sale else None,
            'spMedianSale': round(sp_med * rate, 2) if sp_med else None,
            'ratio': round(ratio, 2), 'norm': base, 'deviation': round(dev, 2),
            'kind': kind, 'suspect': suspect, 'thin': thin, 'stale': stale,
            'illiquid': illiquid, 'clearanceDays': clear_d,
            'liquidity': sp_liq,
            'reasons': reasons, 'sellBasis': sell_basis,
            'overAskPct': round((overask - 1) * 100, 0) if overask else None,
            'spListed': listed, 'spVol24': d.get('vol24'),
            'spVol30': vol30, 'spUrl': d.get('url'),
            'steamAgeHours': round(age_h, 1), 'currency': disp_cur,
            'feeUsed': p_fee if kind == 'cash' else s_fee,
            **edge,
        })
    # Ranking reflects what actually matters: a row you can act on, that you
    # can get out of, with the biggest edge — not the biggest percentage.
    out.sort(key=lambda x: (x['suspect'], x['illiquid'], x['kind'] != 'cash',
                            -x['netPct']))
    return {'norm': norm, 'items': out[:limit],
            'fees': {'steam': s_fee, 'skinport': p_fee},
            'currency': disp_cur,
            'tradeHoldDays': 7}

def skinport_state():
    """Diagnostics payload."""
    if not _SKINPORT_OK:
        return {'enabled': False, 'reason': 'module unavailable'}
    if not SKINPORT_ENABLED:
        return {'enabled': False, 'reason': 'disabled in config'}
    conn = get_db()
    try:
        st = _skinport.state(conn)
    finally:
        conn.close()
    st['enabled'] = True
    return st



# ═══════════════════════════════════════════════════════
#  DAILY DIGEST — "what changed since you last looked"
# ═══════════════════════════════════════════════════════
def meta_get(key, default=None):
    conn = get_db()
    try:
        r = conn.execute('SELECT value FROM app_meta WHERE key=?', (key,)).fetchone()
    finally:
        conn.close()
    return r[0] if r else default


def meta_set(key, value):
    conn = get_db()
    try:
        conn.execute('INSERT OR REPLACE INTO app_meta (key,value) VALUES (?,?)',
                     (key, str(value)))
        conn.commit()
    finally:
        conn.close()


def _ago(seconds):
    """Human gap, erring on the side of plain language."""
    if seconds is None:
        return None
    def unit(n, word):
        return f"{n} {word}{'' if n == 1 else 's'} ago"
    m = seconds / 60.0
    if m < 90:
        return unit(max(1, int(round(m))), 'minute')
    h = m / 60.0
    if h < 36:
        return unit(int(round(h)), 'hour')
    return unit(int(round(h / 24.0)), 'day')


def _daily_levels(rows):
    """[(ts, value)] -> one value per calendar day, that day's median.

    Same collapsing as the history charts use, and for the same reason: we
    sample in bursts, so per-reading differences measure when we happened to
    look rather than what the price did.
    """
    by = {}
    for ts, v in rows:
        if not v:
            continue
        day = datetime.fromtimestamp(ts).strftime('%Y-%m-%d')
        b = by.setdefault(day, {'vals': [], 'ts': ts})
        b['vals'].append(v)
        b['ts'] = max(b['ts'], ts)
    out = []
    for day in sorted(by):
        vals = sorted(by[day]['vals'])
        n = len(vals)
        out.append({'ts': by[day]['ts'],
                    'v': vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2})
    return out


def _level_sigma(days):
    """Standard deviation of this item's day-to-day % moves — its own noise."""
    if len(days) < 4:
        return None
    r = [(days[i]['v'] - days[i - 1]['v']) / days[i - 1]['v'] * 100.0
         for i in range(1, len(days)) if days[i - 1]['v']]
    if len(r) < 3:
        return None
    mean = sum(r) / len(r)
    return math.sqrt(sum((x - mean) ** 2 for x in r) / len(r))


def _robust_move(win, full):
    """Older half's level vs newer half's, and the bar it must clear.

    Mirrors glMeasure() in index.html exactly — if these two ever disagree,
    the digest and the Gainers tab start contradicting each other about the
    same item on the same day.
    """
    n = len(win)
    if n < 2:
        return None
    h = max(1, n // 2)
    old = sorted(d['v'] for d in win[:h])
    new = sorted(d['v'] for d in win[n - h:])
    def _med(a):
        m = len(a)
        return a[m // 2] if m % 2 else (a[m // 2 - 1] + a[m // 2]) / 2
    frm, to = _med(old), _med(new)
    if not frm:
        return None
    pct = (to - frm) / frm * 100.0
    sd = _level_sigma(full)
    gate = 3.0 if sd is None else max(1.0, 2 * sd * math.sqrt(1 / len(old) + 1 / len(new)))
    return {'from': round(frm, 2), 'to': round(to, 2), 'pct': round(pct, 1),
            'gate': round(gate, 2), 'provisional': sd is None}


def digest_movers(since_ts, limit=5, min_pct=None):
    """Biggest genuine price moves since `since_ts`, from recorded history.

    Measured on the median SALE where we have it and the lowest ask otherwise,
    collapsed to daily levels, and required to beat the item's own day-to-day
    scatter. `min_pct` is accepted for backwards compatibility and applied as
    an extra floor on top of the per-item gate; it is not a substitute for it.
    """
    now = int(time.time())
    # Reach back further than the window: the noise estimate needs more than
    # the window's own points, or a two-day window makes its single change look
    # like the entire noise floor and nothing ever qualifies.
    lookback = max(int(since_ts), _TRUSTED_FROM_TS, now - 90 * 86400)
    conn = get_db()
    try:
        rows = conn.execute(
            'SELECT market_hash, price, median_sale, recorded FROM price_history '
            'WHERE source=? AND currency=? AND recorded>=? ORDER BY market_hash, recorded',
            ('steam', HISTORY_CURRENCY, min(lookback, int(since_ts)))).fetchall()
    finally:
        conn.close()
    by = {}
    for r in rows:
        by.setdefault(r['market_hash'], []).append(r)
    out = []
    for name, pts in by.items():
        use_median = any(p['median_sale'] for p in pts)
        series = [(p['recorded'], p['median_sale'] if use_median else p['price'])
                  for p in pts]
        full = _daily_levels(series)
        win = [d for d in full if d['ts'] >= int(since_ts)]
        if len(win) < 2:
            continue
        m = _robust_move(win, full)
        if not m:
            continue
        floor = max(m['gate'], float(min_pct or 0))
        if abs(m['pct']) < floor:
            continue
        out.append({'name': name, 'from': m['from'], 'to': m['to'], 'pct': m['pct'],
                    'basis': 'median' if use_median else 'asks',
                    'gate': m['gate'], 'provisional': m['provisional']})
    out.sort(key=lambda x: -abs(x['pct']))
    return out[:limit]


# How far back the digest will ever look. Without a cap, someone who never
# presses the tick opens the app after a month and is told a month of ordinary
# drift is "what changed" — technically true, useless as news.
DIGEST_MAX_WINDOW_DAYS = 14

# Sections that track their own "last seen". Pulse and cross-market are not
# here: they describe the market as it stands right now, not a window, so
# "since you looked" would be meaningless for them.
DIGEST_TRACKED = ('movers', 'portfolio')


def digest_roll_session():
    """Advance the digest window by one app session. Called once on startup.

    The window becomes "since the previous launch": open the app and you see
    what changed since you last ran it. Reloading the page does not move it —
    a refresh must not erase the news you opened the app to read.

    Without this the marker only ever moved when the user pressed the tick, so
    the digest reported the same stale window indefinitely.
    """
    now = int(time.time())
    prev = meta_get('digest_session_start')
    if prev:
        # Only roll forward, never back: a manual tick inside the last session
        # is more recent and should win.
        last_seen = meta_get('digest_last_seen')
        if not last_seen or int(prev) > int(last_seen):
            meta_set('digest_last_seen', prev)
            for sec in DIGEST_TRACKED:
                meta_set(f'digest_seen_{sec}', prev)
    meta_set('digest_session_start', now)
    return now


def _window_label(days):
    if days <= 1:
        return 'the last 24 hours'
    if days == 7:
        return 'the last 7 days'
    if days == 30:
        return 'the last 30 days'
    return f'the last {days} days'


def digest_since(section=None, window_days=None):
    """When this section was last acknowledged, and the label for it.

    Falls back to the overall marker so a brand-new section does not suddenly
    claim to have a month of news the first time it appears.

    `window_days` overrides all of that with a fixed period. That is what the
    re-scan control uses: it answers "what happened today" rather than "what
    happened since you last looked", and deliberately reads no markers, so
    asking the question can never cost you your place.
    """
    now = int(time.time())
    if window_days:
        days = max(1, min(DIGEST_MAX_WINDOW_DAYS, int(window_days)))
        return {
            'since': now - days * 86400,
            'sinceLabel': _window_label(days),
            'seen': True, 'own': False, 'capped': False,
            'fixed': True, 'windowDays': days,
        }
    overall = meta_get('digest_last_seen')
    mark = meta_get(f'digest_seen_{section}') if section else None
    raw = mark or overall
    if raw:
        since = int(raw)
    else:
        # First run: nothing to inherit. Anchor the default window to the
        # session start, not to `now` — recomputing `now - 86400` on every
        # call slid the window a second per page reload, so two renders of the
        # same digest could disagree about which readings fall inside it.
        sess = meta_get('digest_session_start')
        since = (int(sess) if sess else now) - 86400
    capped = False
    floor = now - DIGEST_MAX_WINDOW_DAYS * 86400
    if since < floor:
        since, capped = floor, True
    return {
        'since': since,
        'sinceLabel': _ago(now - since) if raw else 'the last 24 hours',
        'seen': bool(raw),
        'own': bool(mark),
        'capped': capped,
        'fixed': False,
        'windowDays': None,
    }


def daily_digest(mark_seen=False, mark_section=None, window_days=None):
    """One answer to "anything happen while I was away?".

    Local reads only. Every section degrades to an honest empty rather than a
    guess, because a digest that invents activity is worse than no digest.

    Each section reports `basis`:
      'window' — measured since you last acknowledged THAT section
      'now'    — the current state of the market, not a change since anything
    """
    now = int(time.time())
    # Looking at a fixed window is a read, never an acknowledgement. Marking
    # read while explicitly asking for "today" would move the baseline the user
    # was trying to look past.
    if window_days:
        mark_seen, mark_section = False, None
    overall = digest_since(None, window_days)
    d = {
        'now': now,
        'since': overall['since'],
        'sinceLabel': overall['sinceLabel'],
        'firstRun': not overall['seen'],
        'windowCapped': overall['capped'],
        'maxWindowDays': DIGEST_MAX_WINDOW_DAYS,
        'windowDays': overall.get('windowDays'),
        'fixedWindow': bool(window_days),
        'generated': now,
        'sections': {},
        'headline': None,
    }

    # ── portfolio ──
    # Phase U (2026-10-12): Home's own portfolio card shows it, read from
    # /pf/api/summary (the Portfolio's first screen), so the digest no longer
    # values the whole Portfolio a second time on every Home load.
    # pf_bridge.digest_portfolio() still gives the same figures on request.

    # ── movers (window) ──
    mv_w = digest_since('movers', window_days)
    try:
        items = digest_movers(mv_w['since'])
        d['sections']['movers'] = {'basis': 'window', **mv_w, 'items': items}
        if not items:
            d['sections']['movers']['empty'] = (
                'Nothing moved beyond the noise in ' + mv_w['sinceLabel'] + '.'
                if window_days else
                'No move bigger than the measurement noise of the source data '
                'since you last looked. Use the window buttons to re-scan a '
                'full day or week.')
    except Exception as e:
        d['sections']['movers'] = {'basis': 'window', 'error': f'{type(e).__name__}: {e}'}

    # ── pulse (now) ──
    try:
        p = market_pulse()
        top = sorted(p, key=lambda x: -(x.get('score') or 0))[:4]
        d['sections']['pulse'] = {
            'basis': 'now',
            'items': [{
                'name': x['name'], 'signal': x.get('signal'),
                'score': x.get('score'), 'volumeRatio': x.get('volume_ratio'),
                'priceChange': x.get('price_change'),
            } for x in top],
            'total': len(p),
        }
        if not top:
            d['sections']['pulse']['empty'] = 'Nothing unusual in recorded activity.'
    except Exception as e:
        d['sections']['pulse'] = {'basis': 'now', 'error': f'{type(e).__name__}: {e}'}

    # ── cross-market (now) — actual rows, not a count ──
    try:
        arb = arbitrage_list(limit=60)
        items = arb.get('items') or []
        cash = [i for i in items if i['kind'] == 'cash' and not i['suspect']]
        credit = [i for i in items if i['kind'] == 'credit' and not i['suspect']]
        # Real cash first: it is the only direction that pays withdrawable money.
        top = (cash + credit)[:3]
        d['sections']['arbitrage'] = {
            'basis': 'now',
            'cash': len(cash), 'credit': len(credit),
            'norm': (arb.get('norm') or {}).get('median'),
            'items': [{
                'name': i['name'], 'kind': i['kind'],
                'net': i['netProfit'], 'pct': i['netPct'],
                'currency': i['currency'],
                'illiquid': i.get('illiquid', False),
            } for i in top],
        }
        if not top:
            d['sections']['arbitrage']['empty'] = 'Nothing worth acting on right now.'
    except Exception as e:
        d['sections']['arbitrage'] = {'basis': 'now', 'error': f'{type(e).__name__}: {e}'}

    # ── health (window) ──
    try:
        conn = get_db()
        sampled = conn.execute(
            'SELECT COUNT(*) FROM price_history WHERE recorded>=?',
            (overall['since'],)).fetchone()[0]
        tracked = conn.execute(
            'SELECT COUNT(DISTINCT market_hash) FROM price_history '
            "WHERE source='steam'").fetchone()[0]
        conn.close()
        sp = skinport_state()
        rate = steam_rate_health()
        ig = integrity_recent(7) or {}
        flagged = [{'day': day, 'high': (info or {}).get('high')}
                   for day, info in (ig.items() if isinstance(ig, dict) else [])
                   if isinstance(info, dict) and info.get('high')]
        d['sections']['health'] = {
            'basis': 'window',
            'pricePointsRecorded': sampled,
            'itemsTracked': tracked,
            'skinportAgeHours': sp.get('itemsAgeHours'),
            'skinportItems': sp.get('items'),
            'steamBlocked': bool(rate.get('blocked') or rate.get('open')),
            'integrityFlags': flagged[:3],
        }
    except Exception as e:
        d['sections']['health'] = {'basis': 'window', 'error': f'{type(e).__name__}: {e}'}
    # Phase D (2026-10-13): the SD card and the backups. Nothing shows while all is well.
    st = pf_bridge.storage() or {}
    d['sections']['health'].update({'diskFreeGb': st.get('diskFreeGb'), 'diskLow': bool(st.get('diskLow')),
                                    'backupProblem': st.get('backupProblem')})

    # ── headline: the single most useful thing ──
    mv = (d['sections'].get('movers') or {}).get('items') or []
    ab = d['sections'].get('arbitrage') or {}
    pl = (d['sections'].get('pulse') or {}).get('items') or []
    if st.get('diskLow'):                # before anything else: backups stop when the card fills
        d['headline'] = f"SD card nearly full: {st['diskFreeGb']} GB free"
    elif st.get('backupProblem'):
        d['headline'] = st['backupProblem']
    elif mv:
        d['headline'] = f"{mv[0]['name']} moved {mv[0]['pct']:+.1f}%"
    elif ab.get('cash'):
        d['headline'] = f"{ab['cash']} cash opportunit{'y' if ab['cash']==1 else 'ies'} on the board"
    elif pl:
        d['headline'] = f"{len(pl)} items showing unusual activity"
    else:
        d['headline'] = 'Quiet — nothing needs your attention'

    if mark_section in DIGEST_TRACKED:
        meta_set(f'digest_seen_{mark_section}', now)
    if mark_seen:
        meta_set('digest_last_seen', now)
        # Marking everything read clears the per-section markers too, so the
        # sections cannot disagree with the header afterwards.
        for sec in DIGEST_TRACKED:
            meta_set(f'digest_seen_{sec}', now)
    return d


# ═══════════════════════════════════════════════════════
#  CASH-OUT — what a holding is really worth, and can you exit
# ═══════════════════════════════════════════════════════
def cashout_for(names, currency=None, steam_fee=None, sp_fee=None):
    """Per-item exit economics for a list of market_hash_names.

    Two numbers, deliberately not one:
      steamNet — Steam wallet CREDIT. Steam adds its cut on top of the ask, so
                 a listing at 11.50 pays the seller 11.50 / 1.15.
      spNet    — real CASH. Skinport takes a percentage OF the sale, and the
                 realisable price is capped at the current lowest ask because
                 you cannot sell above the cheapest listing already there.

    Steam prices exist only for items this app has sampled (~500), while
    Skinport ships its whole market (~22k). Without a bridge the two totals
    would describe different item sets — which is exactly the bug that made a
    single pair of gloves worth more than the entire reported Steam total. So
    where Steam has no record we estimate from the Skinport ask using the ratio
    measured across the user's own overlapping items, flag it, and gate it on
    Skinport having produced a value too.
    """
    names = [n for n in (names or []) if n]
    if not names:
        return {}
    rate, disp_cur = _hist_fx(currency)
    s_fee = pf_bridge.market_fee('steam', STEAM_SELL_FEE_PERCENT) if steam_fee is None else float(steam_fee)
    p_fee = _sp_fee(sp_fee)

    conn = get_db()
    norm = (cross_market_ratio(conn) or {}).get('median')
    try:
        out = {}
        for i in range(0, len(names), 400):
            chunk = names[i:i + 400]
            q = ','.join('?' * len(chunk))
            for r in conn.execute(
                    f'SELECT market_hash, price, median_sale, recorded FROM price_history p '
                    f'WHERE source=? AND currency=? AND recorded>=? '
                    f'AND market_hash IN ({q}) AND recorded=('
                    f'  SELECT MAX(recorded) FROM price_history z '
                    f'  WHERE z.market_hash=p.market_hash AND z.source=p.source)',
                    ('steam', HISTORY_CURRENCY, _TRUSTED_FROM_TS, *chunk)):
                out[r['market_hash']] = {'ask': r['price'], 'median': r['median_sale'],
                                         'recorded': r['recorded']}
        sp_on = _skinport_shown()
        sp = _skinport.lookup(conn, names) if sp_on else {}
    finally:
        conn.close()

    now = time.time()
    result = {}
    for name in names:
        st = out.get(name) or {}
        d = sp.get(name) or {}

        # Skinport first: it decides whether this item can be valued at all.
        sp_med = sale_price(d.get('median24'), d.get('vol24') or 0,
                            d.get('median7'), d.get('vol7') or 0,
                            d.get('median30'), d.get('vol30') or 0)
        sp_real = realisable_sale(sp_med, d.get('price'))
        sp_net = (sp_real * (1.0 - p_fee / 100.0)) if sp_real else None

        steam_ref = st.get('median') or st.get('ask')
        steam_est = False
        if not steam_ref and norm and d.get('price') and sp_net:
            steam_ref = d['price'] * norm
            steam_est = True
        steam_net = (steam_ref / (1.0 + s_fee / 100.0)) if steam_ref else None

        vol30 = d.get('vol30') or 0
        listed = d.get('listed') or 0
        clear = clearance_days(listed, vol30)

        better = None
        if steam_net and sp_net:
            better = 'skinport' if sp_net > steam_net else 'steam'
        elif steam_net:
            better = 'steam'
        elif sp_net:
            better = 'skinport'

        result[name] = {
            'steamPrice':  round(steam_ref * rate, 2) if steam_ref else None,
            'steamNet':    round(steam_net * rate, 2) if steam_net else None,
            'steamEstimated': steam_est,
            'normUsed':    norm if steam_est else None,
            'steamAgeHours': (round((now - st['recorded']) / 3600.0, 1)
                              if st.get('recorded') else None),
            'spPrice':     round(d['price'] * rate, 2) if d.get('price') else None,
            'spSale':      round(sp_real * rate, 2) if sp_real else None,
            'spNet':       round(sp_net * rate, 2) if sp_net else None,
            'spVol30':     vol30 or None,
            'spListed':    listed or None,
            'clearanceDays': clear,
            'exit':        clearance_band(clear),
            # Unknown is not illiquid: with Skinport unticked there is no
            # listing count to judge it by, and every row would say "stuck".
            'illiquid':    (clear is None or clear > 45) if sp_on else False,
            'variants':    d.get('variants', 1),
            'better':      better,
            'currency':    disp_cur,
            'fees':        {'steam': s_fee, 'skinport': p_fee},
        }
    return result


def own_price_rows(names, confirmed=False):
    """The tracker's own Steam and Skinport rows for each item, in
    HISTORY_CURRENCY, for marketplaces/best.py: {name: [row]}. Ticked
    marketplaces only. Also what the Portfolio's Best total ranks, so the
    item panel and the total agree. confirmed (Market Search): Skinport is
    dated by its last check, an unchanged answer included. Local tables only."""
    names = list(dict.fromkeys(n for n in (names or []) if n))
    own = {n: [] for n in names}
    if not names:
        return own
    shown = {m['id'] for m in ((pf_bridge.markets_view() or {}).get('markets') or []) if m.get('selected')}
    if not shown:                                     # Portfolio not loaded: Steam and Skinport as before
        shown = {'steam', 'skinport'}
    steam_fee = pf_bridge.market_fee('steam', STEAM_SELL_FEE_PERCENT)
    conn = get_db()
    try:
        if 'steam' in shown:
            for i in range(0, len(names), 400):
                chunk = names[i:i + 400]
                for r in conn.execute(
                        f'SELECT market_hash, price, median_sale, volume, recorded FROM price_history p '
                        f'WHERE source=? AND currency=? AND market_hash IN ({",".join("?" * len(chunk))}) AND recorded=('
                        f'  SELECT MAX(recorded) FROM price_history z WHERE z.market_hash=p.market_hash AND z.source=p.source)',
                        ('steam', HISTORY_CURRENCY, *chunk)):
                    own[r['market_hash']].append({
                        'id': 'steam', 'label': 'Steam', 'cash': False, 'fee_pct': steam_fee,
                        'ask': r['price'], 'sale': r['median_sale'], 'ts': r['recorded'], 'volume': r['volume'],
                        'url': 'https://steamcommunity.com/market/listings/730/' + urllib.parse.quote(r['market_hash'])})
        sp, sp_ts = {}, None
        if 'skinport' in shown and _skinport_shown():
            for i in range(0, len(names), 400):
                sp.update(_skinport.lookup(conn, names[i:i + 400]))
            sp_ts = _skinport_ts(conn, confirmed)
    finally:
        conn.close()
    sp_fee = _sp_fee(None) if sp else None
    for n, d in sp.items():
        if n not in own:
            continue
        sale = sale_price(d.get('median24'), d.get('vol24') or 0, d.get('median7'), d.get('vol7') or 0,
                          d.get('median30'), d.get('vol30') or 0)
        own[n].append({'id': 'skinport', 'label': 'Skinport', 'cash': True, 'fee_pct': sp_fee,
                       'ask': d.get('price'), 'sale': realisable_sale(sale, d.get('price')) if sale else None,
                       'ts': sp_ts, 'listed': d.get('listed'),
                       'volume': d.get('vol24') or 0,          # the "Sold 24h" column: 24 h, never a 7-day count
                       'recent': d.get('vol7') or 0,           # sold in 7 days: alive, even on a quiet day
                       'url': d.get('url')})
    return own


def ask_steam(names=None):
    """Steam's Asking price per item for marketplaces/asking.py: its lowest
    listing at the latest priceoverview read (price_history), GBP; names None:
    every item. Steam gives no listed count. Local table only."""
    out = {}
    conn = get_db()
    try:
        sql = ('SELECT market_hash, price, recorded FROM price_history p WHERE source=? AND currency=? {} AND '
               'recorded=(SELECT MAX(recorded) FROM price_history z WHERE z.market_hash=p.market_hash AND z.source=p.source)')
        if names is None:                              # every item: one pass (SQLite takes the MAX row's price)
            batches = [((), 'SELECT market_hash, price, MAX(recorded) AS recorded FROM price_history '
                            'WHERE source=? AND currency=? GROUP BY market_hash')]
        else:
            names = list(names)
            batches = [(tuple(names[i:i + 400]), sql.format('AND market_hash IN (%s)' % ','.join('?' * len(names[i:i + 400]))))
                       for i in range(0, len(names), 400)]
        for args, q in batches:
            for r in conn.execute(q, ('steam', HISTORY_CURRENCY, *args)):
                out[r['market_hash']] = {'price': r['price'], 'currency': HISTORY_CURRENCY, 'listed': None,
                                         'ts': r['recorded'],
                                         'url': 'https://steamcommunity.com/market/listings/730/' + urllib.parse.quote(r['market_hash'])}
    finally:
        conn.close()
    return out


def ask_skinport(names=None):
    """Skinport's Asking price per item for marketplaces/asking.py: its
    cheapest tradable listing (none listed: no price, 0 listed), dated by the
    last whole-market read that confirmed it; names None: every item. Local
    tables only."""
    if not (_SKINPORT_OK and SKINPORT_ENABLED) or not _skinport_shown():
        return {}
    out = {}
    conn = get_db()
    try:
        ts = _skinport_ts(conn, True)
        if names is None:
            got = conn.execute('SELECT market_hash, currency, min_price, quantity, item_page FROM skinport_items').fetchall()
        else:
            names, got = list(names), []
            for i in range(0, len(names), 400):
                chunk = names[i:i + 400]
                got += conn.execute('SELECT market_hash, currency, min_price, quantity, item_page FROM skinport_items '
                                    f'WHERE market_hash IN ({",".join("?" * len(chunk))})', chunk).fetchall()
    except sqlite3.OperationalError:
        return {}
    finally:
        conn.close()
    for r in got:
        out[r['market_hash']] = {'price': r['min_price'], 'currency': r['currency'] or SKINPORT_CURRENCY,
                                 'listed': r['quantity'] or 0, 'ts': ts, 'url': r['item_page']}
    return out


def _skinport_ts(conn, confirmed=False):
    """When Skinport's stored market was last read (None: never); confirmed:
    or last checked, an unchanged answer (304) included."""
    st = _skinport.state(conn) or {}
    age = st.get('itemsAgeHours')
    if confirmed and st.get('checkedAgeHours') is not None:
        age = st['checkedAgeHours'] if age is None else min(age, st['checkedAgeHours'])
    return int(time.time() - age * 3600) if age is not None else None


def all_prices(names, side='sell', currency=None, confirmed=False):
    """Phase 4: every ticked marketplace's price for each item and the best
    one (marketplaces/best.py rules), converted for display. Steam and
    Skinport rows come from this app's own tables; the rest from the
    Portfolio's reads. Local tables only, no requests.
    side 'both': ranked both ways from one read, with best_sell, best_buy
    and held (you own it: the panel highlights where to sell, else where to
    buy). confirmed: each price dated by the read that last confirmed it
    (Market Search). -> {name: {best, side, rows, currency, ...}}"""
    names = list(dict.fromkeys(n for n in (names or []) if n))[:800]
    if not names:
        return {}
    rate, disp_cur = _hist_fx(currency)
    own = own_price_rows(names, confirmed)
    sides = ('sell', 'buy') if side == 'both' else (side,)
    ranked = pf_bridge.best_prices(names, sides, own, confirmed)
    if ranked is None:                                # Portfolio not loaded: rank Steam/Skinport here
        rank = _best_module().rank
        ranked = {sd: {n: rank(own[n], sd, False) for n in names} for sd in sides}
    out = {sd: {} for sd in sides}
    for sd in sides:
        for n, r in ranked[sd].items():
            for row in r['rows']:
                for k in ('ask', 'sale', 'price', 'net'):
                    if row.get(k) is not None:
                        row[k] = round(row[k] * rate, 2)
            out[sd][n] = {'best': next((x for x in r['rows'] if x.get('best')), None), 'side': r['side'],
                          'rows': r['rows'], 'currency': disp_cur}
    if side != 'both':
        return out[side]
    held = pf_bridge.held_names()
    return {n: {**v, 'best_sell': v['best'], 'best_buy': (out['buy'].get(n) or {}).get('best'), 'held': n in held}
            for n, v in out['sell'].items()}


ARB_MIN_BUY = 1.0      # under about a pound, fees and the 2dp grid dominate
ARB_SUSPECT_PCT = 50.0 # a gap this wide is one name covering very different items, not free money


ARB_CACHE_S = 300


def arbitrage_all(currency=None, min_pct=3.0, limit=60):
    """arbitrage_all_build(), shared: it ranks every recorded item (seconds
    on a Pi), so it is rebuilt at most every ARB_CACHE_S, at once when
    Settings' marketplaces, fees or credit switch change."""
    v = pf_bridge.markets_view() or {}
    sig = json.dumps([v.get('selected'), v.get('best_includes_credit'),
                      [(m['id'], (m.get('fee') or {}).get('pct')) for m in v.get('markets') or []]])
    return shared_result(('arbitrage_all', currency, min_pct, limit, sig), ARB_CACHE_S,
                         lambda: arbitrage_all_build(currency, min_pct, limit))


ARB_WARM_DELAY_S = 120


def arbitrage_warm(delay_s=ARB_WARM_DELAY_S):
    """3 Nov 2026: after a start, Price Gaps' answer is worked out ahead (on
    the Pi the first open waited 16-28 s for it). Once there, shared_result
    hands it out at once and rebuilds it in the background. Waits first so
    the first pages and the Portfolio's warm-up go before it. Local tables
    only; never raises."""
    time.sleep(max(0, delay_s))
    try:
        cur = 'GBP'
        try:
            from core import currencies
            cur = currencies.display() or 'GBP'
        except Exception:
            pass
        t = time.time()
        arbitrage_all(cur, 3.0)          # the page's own query (ui-new.html: min=3, the display currency)
        print(f'[ARB] Price Gaps worked out ahead ({cur}, {time.time() - t:.1f} s)', flush=True)
    except Exception as e:
        print(f'[ARB] warm-up skipped: {type(e).__name__}: {e}', flush=True)


def arbitrage_all_build(currency=None, min_pct=3.0, limit=60):
    """Phase 4: buy on one ticked marketplace at its lowest ask, sell on
    another, after that one's fee -- every pair, not just Steam/Skinport.
    Items: what this app records Steam prices for, plus held and watched
    items. Fresh prices only (48 h); odd ones ('check') are skipped. Profit to
    Steam is wallet credit and labelled so. Local tables only."""
    conn = get_db()
    try:
        names = {r[0] for r in conn.execute("SELECT DISTINCT market_hash FROM price_history WHERE source='steam'")}
    finally:
        conn.close()
    names = sorted(names | pf_bridge.tracked_names())
    out, cur, suspect = [], None, 0
    for i in range(0, len(names), 800):
        for n, d in all_prices(names[i:i + 800], 'sell', currency).items():
            cur = d['currency']
            rows = [r for r in d['rows'] if not r.get('stale') and not r.get('check')]
            buys = [r for r in rows if r.get('ask') is not None and r.get('listed') != 0]
            # sell only where the price has SALES behind it: an asking price alone is
            # "list it and hope" (Waxpeer gives asks only), not a gap you can take
            sells = [r for r in rows if r.get('net') is not None and r.get('sale') is not None]
            best = None
            for a in buys:
                for b in sells:
                    if a['id'] == b['id'] or not a['ask'] or a['ask'] < ARB_MIN_BUY:
                        continue
                    gain = b['net'] - a['ask']
                    if best is None or gain > best['profit']:
                        best = {'name': n, 'buy': a['label'], 'buyId': a['id'], 'buyAt': a['ask'],
                                'sell': b['label'], 'sellId': b['id'], 'sellNet': b['net'],
                                'profit': round(gain, 2), 'pct': round(gain / a['ask'] * 100, 1),
                                'kind': 'cash' if b.get('cash') else 'credit',
                                'buyUrl': a.get('url'), 'sellUrl': b.get('url')}
            if best and best['pct'] >= ARB_SUSPECT_PCT:
                suspect += 1                 # counted, never listed as an opportunity
            elif best and best['pct'] >= min_pct:
                out.append(best)
    out.sort(key=lambda x: (x['kind'] != 'cash', -x['pct']))
    return {'items': out[:limit], 'checked': len(names), 'suspect': suspect,
            'currency': cur or (currency or HISTORY_CURRENCY)}


def cashout_markets(names, currency=None, qty=None):
    """Phase 4: what the same items would pay on each ticked marketplace,
    after its fee, and selling each at its own best place. Fresh prices only.
    qty: {name: copies held} (platform step 2), else one of each."""
    qty = qty or {}
    per, best_total, best_n, cur = {}, 0.0, 0, None
    for i in range(0, len(names), 800):
        for n, d in all_prices(names[i:i + 800], 'sell', currency).items():
            cur = d['currency']
            for r in d['rows']:
                if r.get('net') is None or r.get('stale'):
                    continue
                m = per.setdefault(r['id'], {'id': r['id'], 'label': r['label'], 'cash': bool(r.get('cash')),
                                             'total': 0.0, 'items': 0})
                m['total'] += r['net'] * qty.get(n, 1)
                m['items'] += qty.get(n, 1)
            if d.get('best'):
                best_total += d['best']['net'] * qty.get(n, 1)
                best_n += qty.get(n, 1)
    for m in per.values():
        m['total'] = round(m['total'], 2)
    return {'markets': sorted(per.values(), key=lambda m: -m['total']), 'best': round(best_total, 2),
            'bestItems': best_n, 'currency': cur}


MOVE_CONFIRM_PCT = 5.0


def cross_market_moves(names, steam_change=None):
    """Phase 4: every ticked marketplace's move for each item over the last
    day against its own recent days -- Skinport from this app's daily
    snapshots, the rest from the Portfolio. A move is 'confirmed' when two or
    more marketplaces (Steam included: steam_change {name: pct}) moved the
    same way by MOVE_CONFIRM_PCT or more. Local tables only.
    -> {name: {moves: [{market, change_pct, days}], confirmed}}"""
    names = list(dict.fromkeys(n for n in (names or []) if n))[:800]
    if not names:
        return {}
    out = {n: [] for n in names}
    if _skinport_shown():
        cutoff = int(time.time()) - 15 * 86400
        conn = get_db()
        try:
            for i in range(0, len(names), 400):
                chunk = names[i:i + 400]
                pts = {}
                for r in conn.execute(
                        f'SELECT market_hash, ts, median, ask FROM skinport_history WHERE ts>=? AND approx=0 '
                        f'AND market_hash IN ({",".join("?" * len(chunk))}) ORDER BY ts', (cutoff, *chunk)):
                    v = r['median'] or r['ask']
                    if v:
                        pts.setdefault(r['market_hash'], []).append(v)
                for n, vs in pts.items():
                    if len(vs) >= 4:
                        b = _median(vs[:-1])
                        if b:
                            out[n].append({'market': 'Skinport', 'change_pct': round((vs[-1] - b) / b * 100, 1),
                                           'days': len(vs)})
        except sqlite3.OperationalError:
            pass
        finally:
            conn.close()
    for n, ms in pf_bridge.market_moves(names).items():
        out.setdefault(n, []).extend({'market': m['market'], 'change_pct': m['change_pct'], 'days': m['days']}
                                     for m in ms)
    res = {}
    for n, ms in out.items():
        st = (steam_change or {}).get(n)
        every = [m['change_pct'] for m in ms] + ([st] if st is not None else [])
        conf = (sum(1 for c in every if c >= MOVE_CONFIRM_PCT) >= 2
                or sum(1 for c in every if c <= -MOVE_CONFIRM_PCT) >= 2)
        res[n] = {'moves': ms, 'confirmed': conf}
    return res


def cashout_summary(rows):
    """Totals across a set of cashout_for() rows. A row's `_q` is how many
    copies of it are held (platform step 2: an inventory sends its counts, so
    ten of a case are ten, not one); the counts are copies.

    Both headline figures deliberately cover the SAME items, so they can be
    compared. Where a Steam price had to be estimated that is counted and
    reported separately — an estimate is fine, an unmarked estimate is not.

    Nothing unknown is silently treated as zero, because that understates a
    portfolio and reads as a loss.
    """
    cur = rows[0]['currency'] if rows else HISTORY_CURRENCY
    q = lambda r: r.get('_q') or 1
    steam_real = sum(r['steamNet'] * q(r) for r in rows
                     if r.get('steamNet') and not r.get('steamEstimated'))
    steam_est = sum(r['steamNet'] * q(r) for r in rows
                    if r.get('steamNet') and r.get('steamEstimated'))
    n_real = sum(q(r) for r in rows if r.get('steamNet') and not r.get('steamEstimated'))
    n_est = sum(q(r) for r in rows if r.get('steamNet') and r.get('steamEstimated'))
    cash = sum(r['spNet'] * q(r) for r in rows if r.get('spNet'))
    n_cash = sum(q(r) for r in rows if r.get('spNet'))
    stuck = [r for r in rows if r.get('illiquid') and r.get('spNet')]
    both = [r for r in rows if r.get('spNet') and r.get('steamNet')]
    return {
        'steamCredit': round(steam_real + steam_est, 2),
        'steamReal': round(steam_real, 2), 'steamRealCount': n_real,
        'steamEstimated': round(steam_est, 2), 'steamEstimatedCount': n_est,
        'steamPriced': n_real + n_est,
        'skinportCash': round(cash, 2), 'skinportPriced': n_cash,
        'comparableCount': sum(q(r) for r in both),
        'unpriced': sum(q(r) for r in rows) - max(n_real + n_est, n_cash),
        'illiquidCount': sum(q(r) for r in stuck),
        'illiquidValue': round(sum(r['spNet'] * q(r) for r in stuck), 2),
        'total': sum(q(r) for r in rows), 'currency': cur,
    }


# ═══════════════════════════════════════════════════════
#  CRAFT VALUE (roadmap 8b) — what stickers and charms actually add
# ═══════════════════════════════════════════════════════
# An applied sticker cannot be peeled off and resold; it can only be scraped,
# which destroys it. So a buyer pays for a fraction of its market price, never
# the whole thing. Traders call that fraction SP% (sticker percentage). Market
# guides (SteamAnalyst, Pricempire, csboard, skin.land, 2026) agree on a 5-10%
# working rule, lower for cheap stickers and higher for rare ones, with best
# positions and matching 4x/5x crafts fetching roughly 2-3x the usual rate.
# Guides disagree at the edges, so this is a RANGE, never one number.
#
# Tiers are on the sticker's own price, Steam basis, in HISTORY_CURRENCY:
#   (upper bound, low, high)
_SP_TIERS = (
    (1.0,   0.00, 0.02),   # under £1: adds essentially nothing
    (10.0,  0.03, 0.07),
    (100.0, 0.05, 0.10),   # the classic 5-10% rule
    (None,  0.08, 0.15),   # rare / investment-grade stickers
)
# Four or more of the SAME sticker is a "matched" craft and prices higher.
_SP_MATCH_MIN = 4
_SP_MATCH_MULT = (1.5, 2.0)
# Charms and sticker slabs hang off the charm slot and can be detached back
# into the inventory (a Charm Detachment; three come free with each Armory
# charm), so they keep their value. Patches, like stickers, are destroyed on
# removal.
_CRAFT_DETACHABLE = ('charm', 'souvenir charm', 'sticker slab')
# Steam wallet ceiling: no single market sale can exceed it (the highest
# listing is ~$1,800 before fees). Used only to decide whether an item can
# carry the Steam premium at all. The fallback rate applies when live FX
# rates are unavailable; it only moves the cap, never a displayed price.
_STEAM_WALLET_CAP_USD = 2000.0
_USD_PER_GBP_FALLBACK = 1.35


def sticker_retention(price, matched=False):
    """(low, high) fraction of a PERMANENTLY applied sticker's price that
    survives into the item's value. None when the sticker has no price."""
    if not price or price <= 0:
        return None
    lo = hi = 0.0
    for top, lo, hi in _SP_TIERS:
        if top is None or price < top:
            break
    if matched:
        lo, hi = lo * _SP_MATCH_MULT[0], hi * _SP_MATCH_MULT[1]
    return lo, hi


def _craft_market_name(kind, name):
    """The parser stores slabs as "Sticker | X", but a slab is listed on the
    market as "Sticker Slab | X" — a different item at a different price."""
    if kind == 'sticker slab' and name.startswith('Sticker | '):
        return 'Sticker Slab | ' + name[len('Sticker | '):]
    return name


def _craft_prices(names):
    """{name: {'price', 'basis', 'ageHours'}} in HISTORY_CURRENCY, all on the
    STEAM basis so skin and stickers add up in the same units.

    Uses cashout_for's Steam record where we have one. Otherwise converts a
    Skinport figure with the measured market ratio — the same bridge the
    cash-out bar uses — and says so. Skinport's live ask comes before its
    'suggested' price, which is only its own estimate and is the sole figure
    for unlisted rarities like Katowice 2014 holos.
    """
    names = list(dict.fromkeys(n for n in names if n))
    if not names:
        return {}, None
    co = cashout_for(names)
    conn = get_db()
    try:
        norm = (cross_market_ratio(conn) or {}).get('median')
        sp = _skinport.lookup(conn, names) if _skinport_shown() else {}
    finally:
        conn.close()
    # The Steam premium only exists where Steam can trade the item. Steam's
    # wallet caps at $2,000, so nothing sells there above that; a £68k
    # Katowice 2014 holo trades for cash and scaling it by the wallet premium
    # invented ~£32k. Above the cap the Skinport figure stands unscaled.
    usd_per, fx_cur = _hist_fx('USD')
    cap = _STEAM_WALLET_CAP_USD / (usd_per if fx_cur == 'USD' else _USD_PER_GBP_FALLBACK)
    out = {}
    for n in names:
        c, d = co.get(n) or {}, sp.get(n) or {}
        single = (d.get('variants') or 1) == 1
        if c.get('steamPrice') and not c.get('steamEstimated'):
            out[n] = {'price': c['steamPrice'], 'basis': 'steam',
                      'ageHours': c.get('steamAgeHours')}
            continue
        sp_val, basis = ((d.get('price'), 'skinport_ask') if d.get('price')
                         else (d.get('suggested'), 'skinport_suggested'))
        if not (norm and single and sp_val):
            out[n] = {'price': None, 'basis': None}
        elif sp_val * norm > cap:
            out[n] = {'price': sp_val, 'basis': basis, 'aboveSteamCap': True}
        else:
            out[n] = {'price': sp_val * norm, 'basis': basis}
    return out, norm


def craft_value(item, parts, souvenir=False, currency=None, fetch=False, max_fetch=5):
    """Value an item together with everything applied to it.

    `parts` is [{'kind', 'name'}] as parsed from the inventory. Returns the
    item alone, every applied part at full market price, and a realistic
    LOW-HIGH range once permanent stickers are discounted. Unpriced parts are
    listed and left out of the totals, never counted as zero.

    Local tables only unless `fetch` is set, which prices at most `max_fetch`
    unpriced names from Steam, one request each.
    """
    parts = [{'kind': (p.get('kind') or 'sticker').lower(),
              'name': _craft_market_name((p.get('kind') or 'sticker').lower(), p.get('name') or '')}
             for p in (parts or []) if p.get('name')]
    wanted = [item] + [p['name'] for p in parts]
    prices, norm = _craft_prices(wanted)

    fetched = 0
    if fetch:
        for n in [n for n in dict.fromkeys(wanted) if n and not prices[n]['price']][:max_fetch]:
            steam_price_overview(n, 'GBP')
            fetched += 1
        if fetched:
            prices, norm = _craft_prices(wanted)

    rate, cur = _hist_fx(currency)
    money = lambda v: None if v is None else round(v * rate, 2)

    # group identical parts so a 4x craft reads as one line, x4
    groups = {}
    for p in parts:
        g = groups.setdefault((p['kind'], p['name']), {'kind': p['kind'], 'name': p['name'], 'count': 0})
        g['count'] += 1

    lines = []
    raw = low = high = 0.0
    unpriced = []
    for g in groups.values():
        pr = prices.get(g['name']) or {}
        unit = pr.get('price')
        detachable = g['kind'] in _CRAFT_DETACHABLE
        matched = (not detachable) and g['count'] >= _SP_MATCH_MIN
        if detachable:
            keep, why = (1.0, 1.0), 'detachable'
        elif souvenir and g['kind'] == 'sticker':
            # A souvenir's own market price already reflects the stickers it
            # dropped with; adding them again would count them twice.
            keep, why = (0.0, 0.0), 'souvenir'
        else:
            keep = sticker_retention(unit, matched)
            why = 'matched' if matched else 'applied'
        line = {'name': g['name'], 'kind': g['kind'], 'count': g['count'],
                'unit': money(unit), 'basis': pr.get('basis'), 'rule': why,
                'aboveSteamCap': bool(pr.get('aboveSteamCap')),
                'keepLow': None, 'keepHigh': None,
                'full': None, 'valueLow': None, 'valueHigh': None}
        if unit and why == 'souvenir':
            # shown for reference, kept out of every total
            line.update(full=money(unit * g['count']))
        elif unit and keep:
            full = unit * g['count']
            line.update(keepLow=round(keep[0], 4), keepHigh=round(keep[1], 4),
                        full=money(full), valueLow=money(full * keep[0]),
                        valueHigh=money(full * keep[1]))
            raw += full
            low += full * keep[0]
            high += full * keep[1]
        else:
            unpriced.append(g['name'])
        lines.append(line)

    base = prices.get(item) or {}
    skin = base.get('price')
    if not skin:
        unpriced.insert(0, item)
    kinds = ('sticker', 'patch')
    return {
        'item': item,
        'currency': cur,
        'skin': {'price': money(skin), 'basis': base.get('basis'),
                 'ageHours': base.get('ageHours')},
        'lines': lines,
        'extras': {'full': money(raw), 'low': money(low), 'high': money(high)},
        # "Stickers at full price": what the parts would cost bought unapplied
        'stickerPriceTotal': money(skin + raw) if skin else None,
        'realistic': ({'low': money(skin + low), 'high': money(skin + high)} if skin else None),
        # how much of the applied parts' price does NOT carry into the item
        'lossPct': ({'low': round((1 - high / raw) * 100, 1),
                     'high': round((1 - low / raw) * 100, 1)} if raw else None),
        'unpriced': unpriced,
        'complete': not unpriced,
        'souvenir': bool(souvenir),
        'hasPermanent': any(g['kind'] in kinds for g in groups.values()),
        'fetched': fetched,
        'normUsed': round(norm, 3) if norm else None,
        'tiers': [{'upTo': money(t) if t else None, 'low': lo, 'high': hi}
                  for t, lo, hi in _SP_TIERS],
        'matchMin': _SP_MATCH_MIN, 'matchMult': list(_SP_MATCH_MULT),
    }


# ═══════════════════════════════════════════════════════
#  MARKET INDEX — one number for the whole market
# ═══════════════════════════════════════════════════════
INDEX_MIN_VOL30 = 30
INDEX_MIN_VOL90 = 90


def market_index(conn=None):
    """Current index level, plus the basket it was measured on.

        level = 100 x SUM(v30 * median30) / SUM(v30 * median90)

    Read as "the market against its own 90-day level": 100 is unchanged.
    Returns level=None rather than a number when the basket is too small —
    an index computed on a handful of items is a confident-looking lie.
    """
    own = conn is None
    conn = conn or get_db()
    try:
        _skinport.ensure_tables(conn)
        rows = conn.execute(
            'SELECT market_hash, v30_volume, v30_median, v90_volume, v90_median '
            'FROM skinport_sales WHERE v30_volume>=? AND v90_volume>=? '
            'AND v30_median IS NOT NULL AND v90_median IS NOT NULL '
            'AND COALESCE(variants,1)=1',
            (INDEX_MIN_VOL30, INDEX_MIN_VOL90)).fetchall()
    finally:
        if own:
            conn.close()
    if len(rows) < 100:
        return {'level': None, 'basket': len(rows),
                'note': 'not enough liquid items with 90 days of history to '
                        'measure a market level yet'}
    num = den = turnover = 0.0
    for r in rows:
        w = (r['v30_volume'] or 0)
        num += w * r['v30_median']
        den += w * r['v90_median']
        turnover += w * r['v30_median']
    if den <= 0:
        return {'level': None, 'basket': len(rows)}
    level = 100.0 * num / den
    return {'level': round(level, 2), 'changePct': round(level - 100.0, 2),
            'basket': len(rows), 'turnover': round(turnover, 2),
            'currency': SKINPORT_CURRENCY}


def market_index_record(conn=None):
    """Persist today's level. One row per day; re-running refreshes it."""
    own = conn is None
    conn = conn or get_db()
    try:
        idx = market_index(conn)
        if idx.get('level') is None:
            return idx
        now = int(time.time())
        day = datetime.fromtimestamp(now).strftime('%Y-%m-%d')
        conn.execute(
            'INSERT OR REPLACE INTO market_index (day,ts,level,basket,turnover,currency) '
            'VALUES (?,?,?,?,?,?)',
            (day, now, idx['level'], idx['basket'], idx['turnover'], idx['currency']))
        conn.commit()
        idx['day'] = day
        return idx
    finally:
        if own:
            conn.close()


# ═══════════════════════════════════════════════════════
#  MARKET VALUE — the market in pounds, then and now
# ═══════════════════════════════════════════════════════
# owner, 2026-10-14: Home's "94" didn't say 94 out of what. The card now shows
# the market's value in pounds, its gains and what it was worth before; the
# index level above stays behind the "vs mkt" chips.
MV_DAYS = 90               # readings on the chart: Skinport history is daily for 90 days
MV_AGO = (1, 7, 30, 90)    # the "compared with" rows, in days
MV_FRESH = 0.10            # a day is a reading when over 10% of its sale prices moved
_MV_CACHE = {}


def market_value(conn=None, now=None):
    """The CS2 market in pounds, and what it was worth before.

    One basket, priced on each day: the index's liquid items (one variant,
    30+ Skinport sales in 30 days and 90+ in 90), each counted as many times
    as it sold in the last 30 days, at that day's sale price (Skinport
    history's median, i.e. sale_price(): the 24-hour median, else 7 or 30).
    Today's value is what the last 30 days of Skinport sales of those items
    come to at today's prices, and every earlier day prices the same items in
    the same numbers, so a change is a change in price and nothing else.

    A day is a reading when its sale prices were refreshed (over MV_FRESH of
    them moved since the reading before). The sales download runs about once
    a day, so a day it missed, and today until it has run, would only repeat
    the day before: it is left out, not drawn flat. An item with no price on
    a day keeps its last one; an item with no price by the first reading is
    left out of the basket, so every reading prices the same items.

    -> {'currency', 'items', 'sales', 'series': [{'day', 'value'}] oldest first,
        'compare': [{'days', 'day', 'value', 'change', 'pct', 'first'}] one per
        MV_AGO ('first': history is shorter, so the first reading is used),
        'high': {'day', 'value', 'change', 'pct'}, 'low': {...}}; change and
        pct are the latest reading's, against that one.
    With under two readings: {'series', 'note'}. Without conn (Home) the
    answer is kept for 10 minutes: Skinport history changes at most hourly.
    """
    if conn is None:
        hit = _MV_CACHE.get('v')
        if hit and time.time() - hit[0] < 600:
            return hit[1]
        conn = get_db()
        try:
            out = market_value(conn, now)
        finally:
            conn.close()
        _MV_CACHE['v'] = (time.time(), out)
        return out
    now = int(time.time() if now is None else now)
    _skinport.ensure_tables(conn)
    weight = dict(conn.execute(
        'SELECT market_hash, v30_volume FROM skinport_sales WHERE v30_volume>=? AND v90_volume>=? '
        'AND v30_median IS NOT NULL AND v90_median IS NOT NULL AND COALESCE(variants,1)=1',
        (INDEX_MIN_VOL30, INDEX_MIN_VOL90)))
    if len(weight) < 100:
        return {'series': [], 'note': 'not enough items that sell often on Skinport yet'}
    start = (now // 86400 - MV_DAYS) * 86400
    days, names = {}, sorted(weight)
    for i in range(0, len(names), 400):
        chunk = names[i:i + 400]
        # from 8 days earlier: past 90 days an unheld item keeps one row a week
        for n, ts, med in conn.execute(
                f'SELECT market_hash, ts, median FROM skinport_history WHERE approx=0 AND median>0 '
                f'AND ts>=? AND market_hash IN ({",".join("?" * len(chunk))})', (start - 8 * 86400, *chunk)):
            days.setdefault(ts, {})[n] = med
    price, basket, series = {}, None, []
    for ts in sorted(days):
        day = days[ts]
        seen = [n for n in day if n in price]
        fresh = not seen or sum(1 for n in seen if day[n] != price[n]) > MV_FRESH * len(seen)
        price.update(day)
        if ts < start or not fresh:
            continue
        if basket is None:
            basket = list(price)
        series.append({'day': time.strftime('%Y-%m-%d', time.gmtime(ts)),
                       'value': round(sum(weight[n] * price[n] for n in basket), 2)})
    if len(series) < 2:
        return {'series': series, 'note': 'the value is read once a day; the chart starts with the second reading'}
    last = series[-1]

    def to_now(p):
        return dict(p, change=round(last['value'] - p['value'], 2), pct=round((last['value'] / p['value'] - 1) * 100, 2))
    out = {'currency': SKINPORT_CURRENCY, 'items': len(basket), 'sales': sum(weight[n] for n in basket),
           'series': series, 'compare': [],
           'high': to_now(max(series, key=lambda p: p['value'])), 'low': to_now(min(series, key=lambda p: p['value']))}
    for k in MV_AGO:
        then = (datetime.strptime(last['day'], '%Y-%m-%d') - timedelta(days=k)).strftime('%Y-%m-%d')
        ref = next((p for p in reversed(series[:-1]) if p['day'] <= then), None)
        out['compare'].append(dict(to_now(ref or series[0]), days=k, first=ref is None))
    return out


def item_relative_strength(names, conn=None):
    """How each item is performing AGAINST the market, not in isolation.

    A skin down 3% while the market is down 8% is outperforming. Without the
    benchmark you cannot tell a bad item from a bad market.
    """
    names = [n for n in (names or []) if n]
    if not names:
        return {}
    own = conn is None
    conn = conn or get_db()
    try:
        base = (market_index(conn) or {}).get('level')
        if not base:
            return {}
        out = {}
        for i in range(0, len(names), 400):
            chunk = names[i:i + 400]
            q = ','.join('?' * len(chunk))
            for r in conn.execute(
                    f'SELECT market_hash, v30_median, v90_median, v30_volume '
                    f'FROM skinport_sales WHERE market_hash IN ({q}) '
                    f'AND v30_median IS NOT NULL AND v90_median IS NOT NULL '
                    f'AND v90_median>0', chunk):
                own_level = 100.0 * r['v30_median'] / r['v90_median']
                rs = own_level - base
                out[r['market_hash']] = {
                    'itemLevel': round(own_level, 1),
                    'marketLevel': round(base, 1),
                    'rs': round(rs, 1),
                    'band': ('outperforming' if rs >= 5 else
                             'lagging' if rs <= -5 else 'in line'),
                    'thin': (r['v30_volume'] or 0) < INDEX_MIN_VOL30,
                }
        return out
    finally:
        if own:
            conn.close()


# ═══════════════════════════════════════════════════════
#  UNDERPRICE SNIPER — asks below what the item really trades at
# ═══════════════════════════════════════════════════════
def underpriced(limit=40, min_discount=15.0, min_vol30=10, min_price=1.0,
                currency=None, sp_fee=None):
    """Skinport listings priced well under the item's own recent sales.

    Guards, each removing a specific way this becomes noise:
      * min_vol30 — an item that barely trades has no reliable "real" price
      * freshness — measured against the most recent window WITH trades; a
        30-day median is not evidence when the last 24h already sold lower
      * variants — a Doppler's median mixes phases
      * min_price — under about a pound, fees and the 2dp grid dominate
      * implausibility — a >=50% discount on an actively traded market is not a
        bargain nobody noticed; it is one market NAME covering items of very
        different value (float above all). Measured: those rows carry half the
        listing depth of the rest.
    """
    if not _skinport_shown():
        return []
    rate, disp_cur = _hist_fx(currency)
    fee = _sp_fee(sp_fee)
    conn = get_db()
    try:
        _skinport.ensure_tables(conn)
        rows = conn.execute(
            'SELECT i.market_hash, i.min_price, i.quantity, i.item_page, '
            '       COALESCE(i.variants,1) AS variants, '
            '       s.v24_volume, s.v24_median, s.v7_volume, s.v7_median, '
            '       s.v30_volume, s.v30_median '
            'FROM skinport_items i JOIN skinport_sales s '
            '  ON s.market_hash = i.market_hash '
            'WHERE i.min_price IS NOT NULL AND i.min_price>=? '
            '  AND s.v30_volume>=? AND COALESCE(i.variants,1)=1',
            (min_price, min_vol30)).fetchall()
    finally:
        conn.close()

    out = []
    for r in rows:
        ask = r['min_price']
        fresh = sale_price(r['v24_median'], r['v24_volume'] or 0,
                           r['v7_median'], r['v7_volume'] or 0,
                           r['v30_median'], r['v30_volume'] or 0)
        if not fresh or ask >= fresh:
            continue
        disc = (fresh - ask) / fresh * 100.0
        if disc < min_discount:
            continue
        moved = (r['v24_median'] and r['v24_volume']
                 and abs(r['v24_median'] - ask) / ask < 0.05)
        net = fresh * (1.0 - fee / 100.0) - ask
        if net <= 0:
            continue
        implausible = disc >= 50.0
        thin_book = (r['quantity'] or 0) < 4
        reasons = []
        if implausible:
            reasons.append('discount too large to be a simple mispricing — '
                           'almost certainly float, stickers or pattern')
        if thin_book:
            reasons.append(f"only {r['quantity'] or 0} listing(s) behind this price")
        if moved:
            reasons.append('recent sales are already at this level — the market moved')
        out.append({
            'suspect': bool(implausible or moved),
            'reasons': reasons,
            'name': r['market_hash'], 'hashName': r['market_hash'],
            'ask': round(ask * rate, 2),
            'sells': round(fresh * rate, 2),
            'discountPct': round(disc, 1),
            'netProfit': round(net * rate, 2),
            'netPct': round(net / ask * 100.0, 1),
            'listed': r['quantity'] or 0,
            'vol24': r['v24_volume'] or 0,
            'vol30': r['v30_volume'] or 0,
            'url': r['item_page'],
            'marketMoved': bool(moved),
            'feePercent': fee,
            'currency': disp_cur,
        })
    out.sort(key=lambda x: (x['suspect'], -x['netProfit']))
    return out[:limit]



# ═══════════════════════════════════════════════════════
#  CSROI — container ROI reference panel
# ═══════════════════════════════════════════════════════
def _csroi_sync_daemon():
    """Refresh csroi once a day in the background.

    Daemon thread: the first pull is ~242 KB and must never delay the UI. An
    unchanged day is a 304 costing nothing. Touches only csroi_* tables.
    """
    if not (_CSROI_OK and CSROI_ENABLED):
        return
    while True:
        try:
            conn = get_db()
            r = _csroi.sync(conn, CSROI_INTERVAL_HOURS)
            conn.close()
            if r.get('status') not in ('skipped',):
                print(f"[CSROI] {r.get('status')} "
                      f"({r.get('written', 0)} containers)"
                      + (f" — {r['reason']}" if r.get('reason') else ""))
        except Exception as e:
            print(f"[CSROI] sync error: {type(e).__name__}: {e}")
        time.sleep(3600)


def csroi_containers(**kw):
    if not (_CSROI_OK and CSROI_ENABLED):
        return []
    conn = get_db()
    try:
        return _csroi.containers(conn, **kw)
    finally:
        conn.close()


def csroi_kinds():
    if not (_CSROI_OK and CSROI_ENABLED):
        return []
    conn = get_db()
    try:
        return _csroi.kinds(conn)
    finally:
        conn.close()


def csroi_detail(name):
    if not (_CSROI_OK and CSROI_ENABLED):
        return None
    conn = get_db()
    try:
        return _csroi.detail(conn, name)
    finally:
        conn.close()


def csroi_state():
    if not _CSROI_OK:
        return {'enabled': False, 'reason': 'module unavailable'}
    if not CSROI_ENABLED:
        return {'enabled': False, 'reason': 'disabled in config'}
    conn = get_db()
    try:
        st = _csroi.state(conn)
    finally:
        conn.close()
    st['enabled'] = True
    return st



# ═══════════════════════════════════════════════════════
#  HISTORY — one merged series per item, from local data only
# ═══════════════════════════════════════════════════════
def skinport_history_record(conn=None, day_bucket=True):
    """Snapshot today's Skinport price for every item that has one.

    Called after each Skinport sync. Bucketed to the day so repeated syncs in
    one day overwrite rather than pile up — the chart wants a daily series, not
    a log of every refresh.
    """
    if not (_SKINPORT_OK and SKINPORT_ENABLED):
        return {'written': 0}
    own = conn is None
    conn = conn or get_db()
    try:
        now = int(time.time())
        ts = (now // 86400) * 86400 if day_bucket else now
        rows = conn.execute(
            'SELECT i.market_hash, i.min_price, i.currency, '
            '       s.v24_median, s.v7_median, s.v30_median, '
            '       s.v24_volume, s.v7_volume, s.v30_volume '
            'FROM skinport_items i LEFT JOIN skinport_sales s '
            '  ON s.market_hash = i.market_hash '
            'WHERE i.min_price IS NOT NULL').fetchall()
        out = []
        for r in rows:
            med = sale_price(r['v24_median'], r['v24_volume'] or 0,
                             r['v7_median'], r['v7_volume'] or 0,
                             r['v30_median'], r['v30_volume'] or 0)
            out.append((r['market_hash'], ts, r['min_price'], med,
                        r['v24_volume'] or 0, 0, r['currency']))
        # 20 Nov 2026 (stage 6): a commit every 1,000 rows. One commit of ~18,700 held cs2tracker.db's
        # write lock 39-45 s on the Pi; each row stands alone (one item's point for the day).
        for i in range(0, len(out), 1000):
            if i:
                time.sleep(0.1)          # a waiting write gets its turn between commits
            conn.executemany(
                'INSERT OR REPLACE INTO skinport_history '
                '(market_hash,ts,ask,median,volume,approx,currency) '
                'VALUES (?,?,?,?,?,?,?)', out[i:i + 1000])
            conn.commit()
        return {'written': len(out), 'ts': ts}
    finally:
        if own:
            conn.close()


# Phase D (owner, 2026-10-12): 90 days, not a year (~18,300 rows, 2.3 MB, a day).
HISTORY_THIN_AFTER_DAYS = 90
_THIN_KEY = 'sph_thinned_until'


def thin_history(conn, now=None, keep_names=None):
    """Phase 9 (owner, 2026-10-09: "thin after a year"; Phase D, 2026-10-12: after
    90 days). Skinport history older than HISTORY_THIN_AFTER_DAYS keeps one
    row per ISO week, that week's latest, for items not in keep_names; items
    you hold or watch keep every day. Only rows since the last run's cut-off
    are looked at (less 8 days,
    so a week the cut-off split is finished next time), so the first run
    after the cut-off moved thins the whole gap once. -> {'deleted': n}"""
    now = int(time.time() if now is None else now)
    cut = now - HISTORY_THIN_AFTER_DAYS * 86400
    since = max(0, int(float(_meta_get_h(conn, _THIN_KEY, 0) or 0)) - 8 * 86400)
    keep = set(keep_names or ())
    rows = [(n, t) for n, t in conn.execute(
        'SELECT market_hash, ts FROM skinport_history WHERE ts>=? AND ts<?', (since, cut)) if n not in keep]
    latest = {}
    for n, t in rows:
        wk = (n,) + tuple(datetime(*time.gmtime(t)[:3]).isocalendar())[:2]
        latest[wk] = max(latest.get(wk, t), t)
    gone = [(n, t) for n, t in rows
            if t != latest[(n,) + tuple(datetime(*time.gmtime(t)[:3]).isocalendar())[:2]]]
    for i in range(0, len(gone), 1000):                  # 20 Nov 2026: a commit every 1,000 (see the record above)
        if i:
            time.sleep(0.1)
        conn.executemany('DELETE FROM skinport_history WHERE market_hash=? AND ts=?', gone[i:i + 1000])
        conn.commit()
    _meta_set_h(conn, _THIN_KEY, cut)
    conn.commit()
    return {'deleted': len(gone)}


def skinport_history_seed(conn=None):
    """One-time approximate backfill from Skinport's own window medians.

    Their 7d / 30d / 90d medians are the only backward-looking numbers they
    publish. Placing each at the MIDPOINT of its window gives three rough
    anchors reaching ~45 days back, which makes the chart useful on day one
    instead of a single dot.

    Every seeded row is flagged `approx=1`. These are inferences from an
    aggregate, not prices we observed, and the chart draws them dashed and says
    so. Seeded rows are never written where a real point already exists.
    """
    if not (_SKINPORT_OK and SKINPORT_ENABLED):
        return {'written': 0}
    own = conn is None
    conn = conn or get_db()
    try:
        if _meta_get_h(conn, 'sp_seeded'):
            return {'written': 0, 'status': 'already seeded'}
        now = int(time.time())
        day = 86400
        # median of a window best represents its midpoint, not its edge
        WINDOWS = (('v7_median', 'v7_volume', 3.5),
                   ('v30_median', 'v30_volume', 15.0),
                   ('v90_median', 'v90_volume', 45.0))
        rows = conn.execute(
            'SELECT market_hash, currency, v7_median, v7_volume, v30_median, '
            '       v30_volume, v90_median, v90_volume FROM skinport_sales').fetchall()
        out = []
        for r in rows:
            for mkey, vkey, back in WINDOWS:
                med, vol = r[mkey], r[vkey] or 0
                if not med or vol < 2:
                    continue
                ts = int((now - back * day) // day * day)
                out.append((r['market_hash'], ts, None, float(med), vol, 1,
                            r['currency']))
        if out:
            # INSERT OR IGNORE: a real observation always wins over a seed
            conn.executemany(
                'INSERT OR IGNORE INTO skinport_history '
                '(market_hash,ts,ask,median,volume,approx,currency) '
                'VALUES (?,?,?,?,?,?,?)', out)
        _meta_set_h(conn, 'sp_seeded', now)
        conn.commit()
        return {'written': len(out), 'status': 'seeded'}
    finally:
        if own:
            conn.close()


def _meta_get_h(conn, key, default=None):
    r = conn.execute('SELECT value FROM app_meta WHERE key=?', (key,)).fetchone()
    return r[0] if r else default


def _meta_set_h(conn, key, value):
    conn.execute('INSERT OR REPLACE INTO app_meta (key,value) VALUES (?,?)',
                 (key, str(value)))


def _by_day(points):
    """One value per calendar day — that day's median reading.

    Readings arrive in bursts: a handful while the app is open, then nothing
    for a day or two. Plotting each one draws a sawtooth that is sampling
    noise, not price movement, so each day contributes a single value. This is
    also the granularity Steam's own chart uses.

    `points` is [(ts, value, volume)] ascending; the day is stamped with its
    LAST reading so the newest day sits at "now".
    """
    by = {}
    for ts, v, vol in points:
        if not v:
            continue
        day = datetime.fromtimestamp(ts).strftime('%Y-%m-%d')
        b = by.setdefault(day, {'vals': [], 'ts': ts, 'vol': 0})
        b['vals'].append(v)
        b['ts'] = max(b['ts'], ts)
        b['vol'] = max(b['vol'], vol or 0)
    out = []
    for day in sorted(by):
        b = by[day]
        vals = sorted(b['vals'])
        n = len(vals)
        med = vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2
        out.append({'ts': b['ts'], 'price': round(med, 2),
                    'volume': b['vol'], 'samples': n})
    return out


def _series_facts(series, basis):
    """Low / high / median / change for ONE series.

    Every figure here comes from a single measurement basis. The previous
    version computed these across a series that switched from ask to median
    part-way through, so "first" was an ask, "last" was a median, and the
    change between them was mostly the gap between the two — not a price move.
    """
    pts = [p for p in series if p['price']]
    if not pts:
        return None
    lo = min(pts, key=lambda p: p['price'])
    hi = max(pts, key=lambda p: p['price'])
    vals = sorted(p['price'] for p in pts)
    n = len(vals)
    med = vals[n // 2] if n % 2 else round((vals[n // 2 - 1] + vals[n // 2]) / 2, 2)
    first, last = pts[0], pts[-1]
    return {
        'points': n,
        'samples': sum(p.get('samples', 1) for p in pts),
        'basis': basis,
        'low': lo['price'], 'lowAt': lo['ts'],
        'high': hi['price'], 'highAt': hi['ts'],
        'median': med,
        'first': first['price'], 'firstAt': first['ts'],
        'last': last['price'], 'lastAt': last['ts'],
        'changePct': (round((last['price'] - first['price']) / first['price'] * 100, 1)
                      if first['price'] else None),
        'spanDays': round((last['ts'] - first['ts']) / 86400.0, 1),
    }


def item_history(name, days=365, currency=None):
    """Both markets for one item, plus the facts worth knowing about it.

    Steam comes back as TWO series, never merged:

      steamMedian — what the item actually sold for (Steam's median_price).
                    The line Steam's own chart draws, and the only one that
                    should be used to judge whether a price moved.
      steamAsk    — the cheapest listing at the moment we sampled. Right for
                    "what would this cost me", useless for movement: one
                    seller undercutting swings it several percent.

    We only began storing the median recently, so on most items the ask
    reaches further back. Both are returned with their own facts and the UI
    plots them as separate lines, rather than splicing them into one and
    reporting the join as a price change.

    Reads local tables only. No Steam or Skinport requests.
    """
    if not name:
        return None
    cutoff = int(time.time()) - int(days) * 86400
    conv, disp_cur = _hist_fx_by_day(currency, max(cutoff, _TRUSTED_FROM_TS))
    conn = get_db()
    try:
        asks, meds = [], []
        for r in conn.execute(
                'SELECT price, median_sale, volume, recorded FROM price_history '
                'WHERE market_hash=? AND source=? AND recorded>=? AND recorded>=? '
                'AND (currency IS NULL OR currency=?) ORDER BY recorded ASC',
                (name, 'steam', cutoff, _TRUSTED_FROM_TS, HISTORY_CURRENCY)):
            ts, vol = int(r['recorded']), (r['volume'] or 0)
            if r['price']:
                asks.append((ts, r['price'] * conv(ts), vol))
            if r['median_sale']:
                meds.append((ts, r['median_sale'] * conv(ts), vol))
        sp_raw = []
        try:
            for r in (conn.execute(
                    'SELECT ts, ask, median, volume, approx FROM skinport_history '
                    'WHERE market_hash=? AND ts>=? ORDER BY ts ASC',
                    (name, cutoff)) if _skinport_shown() else ()):
                v = r['median'] if r['median'] else r['ask']
                if not v:
                    continue
                sp_raw.append({'ts': int(r['ts']), 'price': round(v * conv(r['ts']), 2),
                               'approx': bool(r['approx']), 'volume': r['volume'] or 0})
        except sqlite3.OperationalError:
            sp_raw = []
    finally:
        conn.close()

    steam_ask = _by_day(asks)
    steam_med = _by_day(meds)
    for p in steam_ask:
        p['basis'] = 'ask'
    for p in steam_med:
        p['basis'] = 'median'

    # The primary line is the median wherever we have enough of it. Falling
    # back to the ask is honest only if it is LABELLED as the ask, which is
    # what `steamBasis` is for.
    primary_median = len(steam_med) >= 2
    primary = steam_med if primary_median else steam_ask
    basis = 'median' if primary_median else 'ask'

    others, markets_error = [], []
    for ln in pf_bridge.market_lines(name, skip=('steam', 'skinport'), errors=markets_error):
        pts = []
        for p in ln['points']:
            try:
                ts = int(calendar.timegm(time.strptime(p['day'], '%Y-%m-%d'))) + 43200   # the day's noon, UTC
            except (TypeError, ValueError):
                continue
            if ts >= cutoff and p['price'] is not None:
                pts.append({'ts': ts, 'price': round(p['price'] * conv(ts), 2)})
        if pts:
            others.append({'id': ln['source'], 'label': ln['market'], 'slot': ln['slot'], 'points': pts})

    return {
        'name': name,
        'currency': disp_cur,
        # `steam` stays the primary line so existing callers keep working, but
        # it is now one measurement throughout instead of a splice.
        'steam': primary,
        'steamBasis': basis,
        'steamMedian': steam_med,
        'steamAsk': steam_ask,
        'skinport': sp_raw,
        'skinportTradableFrom': _skinport_tradable_from() if sp_raw else None,
        'steamFacts': _series_facts(primary, basis),
        'steamMedianFacts': _series_facts(steam_med, 'median'),
        'steamAskFacts': _series_facts(steam_ask, 'ask'),
        'skinportFacts': _series_facts(sp_raw, 'skinport'),
        'approxCount': sum(1 for p in sp_raw if p['approx']),
        # Phase 3: every other ticked marketplace's daily line, from the
        # Portfolio's store (stored in GBP at each day's rate)
        'markets': others,
        # 2026-10-14: why the other marketplaces' lines are missing, when they failed
        'marketsError': markets_error[0] if markets_error else None,
        # what is recorded for CSFloat (it has no price history of its own)
        'csfloat': pf_bridge.csfloat_status(name),
        # every line is converted at each day's own exchange rate where one is stored
        'fxByDay': conv.has_days,
        'hasData': bool(steam_ask or steam_med or sp_raw or others),
    }


def history_search(q='', limit=25):
    """Search everything we hold any price for, Steam or Skinport.

    Ranked so an exact match wins, then a prefix, then a substring; and within
    that, items we have MORE history for come first — those are the ones where
    a chart will actually tell you something.
    """
    q = (q or '').strip().lower()
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT market_hash AS n, COUNT(*) AS c FROM price_history "
            "WHERE source='steam' GROUP BY market_hash").fetchall()
        steam_pts = {r['n']: r['c'] for r in rows}
        names = set(steam_pts)
        sp_names = set()
        try:
            if _skinport_shown():
                sp_names = {r[0] for r in conn.execute(
                    'SELECT market_hash FROM skinport_items WHERE min_price IS NOT NULL')}
                names |= sp_names
        except sqlite3.OperationalError:
            pass
    finally:
        conn.close()
    # Phase 3: every item any ticked marketplace has a stored price for
    others = pf_bridge.market_names([w for w in q.split() if len(w) >= 2][:4]) if q else {}
    names |= set(others)

    def row(n):
        mk = (['Skinport'] if n in sp_names else []) + [m for m in others.get(n, []) if m not in ('Steam', 'Skinport')]
        return {'name': n, 'steamPoints': steam_pts.get(n, 0), 'markets': mk}
    if q:
        names = [n for n in names if name_matches(q, n)]
    else:
        # no query: the items we know most about
        names = sorted(names, key=lambda n: -steam_pts.get(n, 0))[:limit]
        return [row(n) for n in names]

    return [row(n) for n in sorted(names, key=lambda n: name_rank(q, n, steam_pts.get(n, 0)))[:limit]]


def history_counts():
    """Price History's number cards (UI redesign 2, step 6): how many items
    have Steam history, how many Steam prices are stored and since when, and
    how many items Skinport prices. Local tables only."""
    conn = get_db()
    try:
        items, points, first = conn.execute(
            "SELECT COUNT(DISTINCT market_hash), COUNT(*), MIN(recorded) FROM price_history "
            "WHERE source='steam'").fetchone()
        sp = None
        if _skinport_shown():
            try:
                sp = conn.execute('SELECT COUNT(*) FROM skinport_items WHERE min_price IS NOT NULL').fetchone()[0]
            except sqlite3.OperationalError:
                sp = None
    finally:
        conn.close()
    return {'steamItems': items or 0, 'steamPoints': points or 0, 'since': first, 'skinportItems': sp}


def history_recent(add=None, limit=8):
    """The last few items looked at, so the tab is never a blank search box."""
    conn = get_db()
    try:
        raw = _meta_get_h(conn, 'history_recent') or '[]'
        try:
            lst = json.loads(raw)
        except Exception:
            lst = []
        if add:
            lst = [add] + [x for x in lst if x != add]
            lst = lst[:limit]
            _meta_set_h(conn, 'history_recent', json.dumps(lst))
            conn.commit()
        return lst[:limit]
    finally:
        conn.close()



# ═══════════════════════════════════════════════════════
#  SEARCH MATCHING — one implementation, used by every search box
# ═══════════════════════════════════════════════════════
# Traders type "ak red", "ak47 redline", "kara fade ft" — not
# "AK-47 | Redline (Field-Tested)". A literal substring test fails all three,
# because the punctuation the name carries ("-47 | ", the brackets) sits
# between the words the user typed.
_WEAR_ALIASES = {
    'fn': 'factory new', 'mw': 'minimal wear', 'ft': 'field tested',
    'ww': 'well worn', 'bs': 'battle scarred', 'st': 'stattrak',
}


def search_norm(s):
    """Lowercase, punctuation to spaces, collapsed.

    '★ AK-47 | Redline (Field-Tested)' -> 'ak 47 redline field tested'
    """
    s = (s or '').lower()
    s = re.sub(r'[^a-z0-9]+', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


def search_tokens(q):
    """Query words, with the wear shorthands traders use expanded."""
    out = []
    for t in search_norm(q).split():
        exp = _WEAR_ALIASES.get(t)
        out.extend(exp.split() if exp else [t])
    return out


def name_matches(query, name):
    """Do all the query's words appear in this name, in any order?

    Checked against both the spaced form and a squashed form, so "ak47" finds
    "AK-47" even though normalising splits it into "ak 47".
    """
    toks = search_tokens(query)
    if not toks:
        return True
    spaced = search_norm(name)
    squashed = spaced.replace(' ', '')
    return all(t in spaced or t in squashed for t in toks)


def name_rank(query, name, weight=0):
    """Sort key: exact, then prefix, then how completely it matched.

    `weight` lets a caller favour items it knows more about — for history, the
    ones with more recorded points are the ones worth charting.
    """
    q = search_norm(query)
    n = search_norm(name)
    toks = search_tokens(query)
    if n == q:
        tier = 0
    elif n.startswith(q):
        tier = 1
    elif all(any(w.startswith(t) for w in n.split()) for t in toks):
        tier = 2                      # every word matched a word start
    else:
        tier = 3
    # How much of the NAME the query never accounted for. "spectrum" matched
    # both "Spectrum Case" and "Spectrum 2 Case" at the same tier, so the
    # popularity weight below decided it — and Spectrum 2 Case, having more
    # recorded points, came out on top. Somebody looking up "the Spectrum
    # Case" opened a chart for a different case at a different price and had
    # no reason to suspect it. The name carrying fewer words the user never
    # typed is the closer answer, so it is ranked first.
    extra = sum(1 for w in n.split()
                if not any(w.startswith(t) or t.startswith(w) for t in toks))
    return (tier, extra, -weight, len(name))


# ═══════════════════════════════════════════════════════
#  MARKET SEARCH — every item on every ticked marketplace (Home, 23 Oct 2026)
#  .scratch/market-search/spec.md
# ═══════════════════════════════════════════════════════
MS_WEARS = {'Factory New': 'FN', 'Minimal Wear': 'MW', 'Field-Tested': 'FT', 'Well-Worn': 'WW',
            'Battle-Scarred': 'BS'}
MS_WEAPONS = {
    'pistol': ('Glock-18', 'USP-S', 'P2000', 'P250', 'Five-SeveN', 'Tec-9', 'CZ75-Auto', 'Desert Eagle',
               'Dual Berettas', 'R8 Revolver'),
    'rifle': ('AK-47', 'M4A4', 'M4A1-S', 'FAMAS', 'Galil AR', 'AUG', 'SG 553', 'AWP', 'SSG 08', 'SCAR-20', 'G3SG1'),
    'smg': ('MAC-10', 'MP9', 'MP7', 'MP5-SD', 'UMP-45', 'P90', 'PP-Bizon'),
    'heavy': ('Nova', 'XM1014', 'MAG-7', 'Sawed-Off', 'M249', 'Negev'),
}
MS_WEAPON_TYPE = {w: t for t, ws in MS_WEAPONS.items() for w in ws}
# the part before " | " that says what kind of thing it is, not a weapon
MS_KINDS = {'Sticker': 'sticker', 'Sticker Slab': 'charm', 'Charm': 'charm', 'Patch': 'other',
            'Sealed Graffiti': 'other', 'Graffiti': 'other', 'Music Kit': 'other', 'Zeus x27': 'other'}
MS_CONTAINER_ENDS = (' Case', ' Capsule', ' Package', ' Terminal')
MS_CONTAINER_RE = re.compile(r' (Legends|Challengers|Contenders|Champions)( \([^)]*\))?$')   # old capsules: 'Atlanta 2017 Legends (Holo-Foil)'
MS_WEAR_RE = re.compile(r'\s*\((Factory New|Minimal Wear|Field-Tested|Well-Worn|Battle-Scarred)\)$')
MS_TYPES = ('knife', 'gloves', 'pistol', 'rifle', 'smg', 'heavy', 'sticker', 'charm', 'agent', 'case', 'other')


def market_classify(name):
    """What a market_hash_name says about the item, for Market Search's filters
    and cards: {type, wear (FN..BS or None), weapon, skin, star, stattrak,
    souvenir}. From the name alone: every marketplace names items Steam's way."""
    n = (name or '').strip()
    star = n.startswith('★')
    rest = n.lstrip('★').strip()
    stattrak = rest.startswith('StatTrak™ ')
    if stattrak:
        rest = rest[len('StatTrak™ '):]
    souvenir = rest.startswith('Souvenir ')
    if souvenir:
        rest = rest[len('Souvenir '):]
    wear = None
    m = MS_WEAR_RE.search(rest)
    if m:
        wear = MS_WEARS[m.group(1)]
        rest = rest[:m.start()].rstrip()
    weapon, _, skin = rest.partition(' | ')
    skin = skin or None
    if star:
        typ = 'gloves' if 'Gloves' in weapon or weapon == 'Hand Wraps' else 'knife'
    elif weapon in MS_WEAPON_TYPE:
        typ = MS_WEAPON_TYPE[weapon]
    elif skin is not None:                 # an agent has no exterior; an unknown weapon does
        typ = MS_KINDS.get(weapon, 'other' if wear else 'agent')
    elif n.endswith(MS_CONTAINER_ENDS) or MS_CONTAINER_RE.search(n):
        typ, weapon = 'case', None
    else:
        typ, weapon = 'other', None
    return {'type': typ, 'wear': wear, 'weapon': weapon, 'skin': skin, 'star': star, 'stattrak': stattrak,
            'souvenir': souvenir}

MS_INDEX_S = 300          # the index is rebuilt at most every 5 minutes (and after Check prices now)
MS_SORTS = ('match', 'listed', 'price_asc', 'price_desc', 'saving', 'name')


def _best_module():
    """portfolio/marketplaces/best.py, the one ranking every page agrees on,
    importable even while the Portfolio app isn't loaded."""
    if rooted('portfolio') not in sys.path:
        sys.path.insert(0, rooted('portfolio'))
    from marketplaces import best as _best
    return _best


def _ticked_markets():
    """The marketplaces ticked in Settings ([] while the Portfolio isn't loaded)."""
    return [m for m in ((pf_bridge.markets_view() or {}).get('markets') or []) if m.get('selected')]


def _ms_saving(rows, cheapest):
    """The next up-to-date price above the cheapest, as a row, or None: two
    marketplaces sharing the cheapest price leave no saving."""
    others = [r for r in rows if r is not cheapest and not r['stale'] and not r['check'] and r['price'] is not None]
    nxt = min(others, key=lambda r: r['price'], default=None)
    return nxt if cheapest and nxt and nxt['price'] > cheapest['price'] else None


def _ms_sort_price(e, none):
    """The price an item sorts by: its up-to-date cheapest, else its last known."""
    p = e['low'] if e['low'] is not None else e.get('last')
    return none if p is None else p


def ms_index():
    """ms_index_build(), shared: about 30,000 items, so it is rebuilt at
    most every MS_INDEX_S, at once when the ticked marketplaces change.
    (Not market_index(), the Skinport index level: this name shadowed it
    from 24 Oct 2026 until the same day's fix.)"""
    v = pf_bridge.markets_view() or {}
    return shared_result(('ms_index', json.dumps(v.get('selected'))), MS_INDEX_S, ms_index_build)


def ms_index_build():
    """{name: {low, cheapest, ids, listed, saving_pct, cls}} for every item a
    ticked marketplace has a price for, in HISTORY_CURRENCY: the whole market
    ranked as the item window ranks one item ('buy': the least you pay,
    fresh prices only, odd ones skipped), each price dated by the read that
    last confirmed it. What Market Search filters and sorts; its cards are
    then priced exactly (all_prices). Local tables only."""
    rows = pf_bridge.market_rows_all()
    if rows is None:                                  # Portfolio not loaded: Steam and Skinport here
        rows = _ms_own_rows()
    rank = _best_module().rank
    now = time.time()
    out = {}
    for n, rs in rows.items():
        if not any(r.get('ask') is not None for r in rs):
            continue
        r = rank(rs, 'buy', False, now)
        b = r['best']
        nxt = _ms_saving(r['rows'], b)
        # last: the least of its out-of-date prices too, so an item with no up-to-date
        # price still sorts by price, after those with one (30 Oct 2026, owner: "the
        # lowest price to always show from the top to bottom")
        last = min((x['price'] for x in r['rows'] if x['price'] is not None and not x.get('check')
                    and not x.get('none_listed')), default=None)
        out[n] = {'low': b['price'] if b else None, 'last': last, 'cheapest': b['id'] if b else None,
                  'ids': frozenset(x['id'] for x in r['rows'] if x['price'] is not None),
                  'listed': sum(x.get('listed') or 0 for x in rs),
                  'saving_pct': round((nxt['price'] - b['price']) / nxt['price'] * 100, 1) if nxt else None,
                  'cls': market_classify(n)}
    return out


def _ms_own_rows():
    """Market Search's rows while the Portfolio isn't loaded: the tracker's
    own Steam and Skinport, ranked the old way."""
    shown = {m['id'] for m in _ticked_markets()} or {'steam', 'skinport'}
    rows = {}
    conn = get_db()
    try:
        if 'steam' in shown:
            for r in conn.execute(
                    'SELECT market_hash, price, median_sale, volume, MAX(recorded) AS recorded FROM price_history '
                    'WHERE source=? AND currency=? GROUP BY market_hash', ('steam', HISTORY_CURRENCY)):
                rows.setdefault(r['market_hash'], []).append({
                    'id': 'steam', 'label': 'Steam', 'cash': False, 'ask': r['price'], 'sale': r['median_sale'],
                    'ts': r['recorded'], 'volume': r['volume']})
        if 'skinport' in shown and _skinport_shown():
            try:
                sp_ts = _skinport_ts(conn, True)
                for r in conn.execute(
                        'SELECT i.market_hash, i.min_price, i.quantity, s.v24_volume, s.v7_volume FROM skinport_items i '
                        'LEFT JOIN skinport_sales s ON s.market_hash = i.market_hash WHERE i.min_price IS NOT NULL'):
                    rows.setdefault(r['market_hash'], []).append({
                        'id': 'skinport', 'label': 'Skinport', 'cash': True, 'ask': r['min_price'], 'ts': sp_ts,
                        'listed': r['quantity'], 'volume': r['v24_volume'] or 0, 'recent': r['v7_volume'] or 0})
            except sqlite3.OperationalError:
                pass
    finally:
        conn.close()
    return rows



def _ms_keep(q, types, cat, wears, lo, hi, on, rate):
    """Market Search's filters as a test of one index entry: keep(name, entry) -> bool (Smart uses it too)."""
    def keep(n, e):
        c = e['cls']
        if types and c['type'] not in types:
            return False
        if wears and c['wear'] not in wears:
            return False
        if cat == 'normal' and (c['star'] or c['stattrak'] or c['souvenir']):
            return False
        if cat in ('star', 'stattrak', 'souvenir') and not c[cat]:
            return False
        if on and not (on & e['ids']):
            return False
        if (lo is not None or hi is not None) and e['low'] is None:
            return False
        if lo is not None and e['low'] * rate < lo:
            return False
        if hi is not None and e['low'] * rate > hi:
            return False
        return not q or name_matches(q, n)
    return keep


def _ms_cards(page, idx, currency=None):
    """Market Search's cards for these names (also Smart's): each priced exactly as the item window
    prices it, cheapest first, with its picture, collection and float deal."""
    il = _itemlist()
    priced = all_prices(page, 'buy', currency, confirmed=True)
    ms_read_on_screen(page)
    pics = pf_bridge.pictures(page)
    fdeals = pf_bridge.float_deals(page)          # 1 Nov 2026: a listing cheap for its float, kept
    ticked = _ticked_markets()
    search_urls = {m['id']: m.get('search_url') or '' for m in ticked}
    items = []
    for n in page:
        d = priced.get(n) or {}
        rows = d.get('rows') or []
        rs = sorted((r for r in rows if r.get('price') is not None), key=lambda r: r['price'])   # cheapest on top
        b = d.get('best')
        nxt = _ms_saving(rs, b)
        rs += [r for r in rows if r.get('price') is None and r.get('none_listed')]   # Asking price: none listed
        for r in rs:             # no address of its own: the marketplace's search for it
            r['url'] = r.get('url') or search_urls.get(r['id'], '').replace('{q}', urllib.parse.quote(n)) or None
        fd = ((fdeals.get(n) or {}).get('deals') or [None])[0]
        items.append({'name': n, **idx[n]['cls'], 'icon': pics.get(n), 'collection': (il.collection_of(n) or [None])[0],
                      'float_deal': {k: fd.get(k) for k in ('pct', 'gbp', 'float', 'label')} if fd else None,
                      'cheapest': {k: b.get(k) for k in ('id', 'label', 'price', 'url')} if b else None,
                      'saving': {'vs': nxt['label'], 'amount': round(nxt['price'] - b['price'], 2),
                                 'pct': round((nxt['price'] - b['price']) / nxt['price'] * 100, 1)} if nxt else None,
                      'rows': [{'id': r['id'], 'label': r['label'], 'price': r['price'], 'age_h': r.get('age_h'),
                                'stale': bool(r.get('stale')), 'check': bool(r.get('check')),
                                'none': bool(r.get('none_listed')), 'listed': r.get('listed'),
                                'cheapest': r is b, 'url': r['url']} for r in rs]})
    return items


def market_search(q='', types=(), cat='', wears=(), lo=None, hi=None, on=(), sort='', offset=0, limit=12,
                  currency=None):
    """Market Search on Home: every item a ticked marketplace prices, filtered
    and sorted on the index, then one page of cards priced exactly as the
    item window prices them. lo/hi are in the display currency. Local tables
    only. -> {items: [card], total, offset, more, currency, markets}"""
    idx = ms_index()
    il = _itemlist()
    rate, disp_cur = _hist_fx(currency)
    q = (q or '').strip()
    types, wears, on = set(types or ()), set(wears or ()), set(on or ())
    # 30 Oct 2026 (owner: "the lowest price to always show from the top to
    # bottom. for all searches"): Lowest price unless another sort is picked
    sort = sort if sort in MS_SORTS and (q or sort != 'match') else 'price_asc'

    keep = _ms_keep(q, types, cat, wears, lo, hi, on, rate)
    names = [n for n, e in idx.items() if keep(n, e)]
    key = {'match': lambda n: name_rank(q, n, idx[n]['listed']),
           'listed': lambda n: (-idx[n]['listed'], n),
           'price_asc': lambda n: (idx[n]['low'] is None, _ms_sort_price(idx[n], float('inf')), n),
           'price_desc': lambda n: (idx[n]['low'] is None, -_ms_sort_price(idx[n], 0), n),
           'saving': lambda n: (idx[n]['saving_pct'] is None, -(idx[n]['saving_pct'] or 0), n),
           'name': lambda n: (n.lower(), n)}[sort]
    names.sort(key=key)
    offset, limit = max(0, int(offset or 0)), max(1, min(60, int(limit or 12)))
    page = names[offset:offset + limit]
    items = _ms_cards(page, idx, currency)
    ticked = _ticked_markets()
    # 1 Nov 2026 (owner: "display the full collection name based on search"): collections named by the words
    found = [{'id': c['id'], 'name': c['name'], 'count': len(c['keys'])} for c in il.collections()
             if len(q) >= 3 and name_matches(q, c['name'])][:4] if not offset else []
    return {'items': items, 'total': len(names), 'offset': offset, 'limit': limit,
            'more': offset + limit < len(names), 'currency': disp_cur, 'sort': sort, 'collections': found,
            'markets': [{'id': m['id'], 'label': m['label']} for m in ticked]}


# ═══════════════════════════════════════════════════════
#  Smart (21 Nov 2026, owner: "select all items that are trending, but for good to buy, good to sell,
#  Wait. Sort of like a bookshelf"): every item Market Search knows, on shelves by the item window's
#  own call (portfolio/advice.judge via portfolio/smart.py), worked out in the background every
#  SMART_EVERY_S and kept on disk for the next start. Market Search's filters; its cards.
# ═══════════════════════════════════════════════════════
SMART_EVERY_S = 6 * 3600
SMART_DELAY_S = 25 * 60          # after a start, once the Portfolio's warm-up is done
SMART_CHUNK = 250
SMART_PAUSE_S = 0.2              # between chunks: other work gets the databases
SMART_MAX_AGE_S = 2 * 86400      # a saved build older than this is not shown
SMART = {'at': 0.0, 'entries': None, 'building': False, 'took_s': None, 'error': None, 'done': 0, 'of': 0}
SMART_SHELVES = ('buy', 'sell', 'wait', 'check')


def _smart_path():
    return os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), 'smart.json')


def _skinport_sales_all():
    """Skinport's sales of every item, one read: {name: {v7_median, v7_volume, ...}} in pounds."""
    conn = get_db()
    try:
        rows = conn.execute('SELECT * FROM skinport_sales').fetchall()
    except sqlite3.Error:
        rows = []
    finally:
        conn.close()
    keys = ('v7_median', 'v7_volume', 'v30_median', 'v30_volume', 'v90_median', 'v90_volume')
    return {r['market_hash']: {k: r[k] for k in keys} for r in rows if (r['currency'] or 'GBP') == 'GBP'}


def smart_build():
    """Every item's call, on its shelves (SMART). Local tables only; read-only. -> True when built."""
    if not pf_bridge.loaded() or SMART['building']:
        return False
    from portfolio import smart as _smart
    SMART['building'] = True
    t0 = time.time()
    try:
        names = sorted(ms_index())
        SMART.update(done=0, of=len(names))
        sales = _skinport_sales_all()

        def prices_of(part):
            got = all_prices(part, 'both', 'GBP', confirmed=True)
            SMART['done'] += len(part)
            return got
        entries = _smart.build(names, prices_of, sales, chunk=SMART_CHUNK, pause_s=SMART_PAUSE_S,
                               log=lambda m: print(f'[SMART] {m}', flush=True))
        SMART.update(at=time.time(), entries=entries, took_s=round(time.time() - t0), error=None)
        try:
            tmp = _smart_path() + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump({'at': SMART['at'], 'took_s': SMART['took_s'], 'entries': entries}, f, separators=(',', ':'))
            os.replace(tmp, _smart_path())
        except OSError as e:
            print(f'[SMART] not saved: {e}', flush=True)
        n = {sh: sum(1 for e in entries.values() if sh in e['shelves']) for sh in SMART_SHELVES}
        print(f"[SMART] built {len(entries)} items in {SMART['took_s']} s: " +
              ', '.join(f'{k} {v}' for k, v in n.items()), flush=True)
        return True
    except Exception as e:
        SMART['error'] = f'{type(e).__name__}: {e}'
        print(f"[SMART] build failed: {SMART['error']}", flush=True)
        return False
    finally:
        SMART['building'] = False


def smart_load_saved(now=None):
    """The last build saved on disk, when it is younger than SMART_MAX_AGE_S. -> True when loaded."""
    try:
        with open(_smart_path(), encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        return False
    if (now or time.time()) - (d.get('at') or 0) > SMART_MAX_AGE_S or not isinstance(d.get('entries'), dict):
        return False
    SMART.update(at=d['at'], entries=d['entries'], took_s=d.get('took_s'))
    return True


def smart_daemon(delay_s=None):
    """After a start: the saved build at once, a new one after SMART_DELAY_S, then every SMART_EVERY_S."""
    smart_load_saved()
    time.sleep(SMART_DELAY_S if delay_s is None else delay_s)
    while True:
        if not smart_build() and SMART['entries'] is None:
            time.sleep(600)                     # the Portfolio isn't loaded yet: try again soon
            continue
        time.sleep(SMART_EVERY_S)


def smart_page(shelf='buy', trending=False, q='', types=(), cat='', wears=(), lo=None, hi=None, on=(),
               offset=0, limit=12, currency=None):
    """One shelf of Smart: the items whose call puts them there, Market Search's filters, strongest
    call first, then one page of Market Search's cards, each with its call.
    -> {status: 'ok'|'building', shelf, counts, trending_counts, none, items, total, more, at, ...}"""
    ents = SMART['entries']
    base = {'shelf': shelf, 'trending': bool(trending), 'building': SMART['building'],
            'done': SMART['done'], 'of': SMART['of'], 'every_h': SMART_EVERY_S // 3600}
    if ents is None:
        return {**base, 'status': 'building', 'items': [], 'total': 0, 'more': False}
    from portfolio import smart as _smart
    idx = ms_index()
    rate, disp_cur = _hist_fx(currency)
    keep = _ms_keep((q or '').strip(), set(types or ()), cat, set(wears or ()), lo, hi, set(on or ()), rate)
    counts, tcounts, none, names = dict.fromkeys(SMART_SHELVES, 0), dict.fromkeys(SMART_SHELVES, 0), 0, []
    for n, e in ents.items():
        ie = idx.get(n)
        if ie is None or not keep(n, ie):
            continue
        if not e['shelves']:
            none += 1
        for sh in e['shelves']:
            counts[sh] += 1
            if e['trending']:
                tcounts[sh] += 1
        if shelf in e['shelves'] and (not trending or e['trending']):
            names.append(n)
    names.sort(key=lambda n: _smart.order_key(shelf, n, ents[n]))
    offset, limit = max(0, int(offset or 0)), max(1, min(60, int(limit or 12)))
    page = names[offset:offset + limit]
    items = _ms_cards(page, idx, currency)
    for c in items:
        c['call'] = ents[c['name']]
    return {**base, 'status': 'ok', 'items': items, 'total': len(names), 'offset': offset, 'limit': limit,
            'more': offset + limit < len(names), 'counts': counts, 'trending_counts': tcounts, 'none': none,
            'at': SMART['at'], 'age_h': round((time.time() - SMART['at']) / 3600, 1), 'currency': disp_cur,
            'trend_up': _smart.TREND_UP,
            'markets': [{'id': m['id'], 'label': m['label']} for m in _ticked_markets()]}


# ═══════════════════════════════════════════════════════
#  Browse: every CS2 item by category (31 Oct 2026, owner: "Similarly how
#  csfloat has it, I want to have buttons ... about all skins in cs2
#  existance ... when I click on it, gives me the full availability of that
#  item, in terms of float, normal, star track, souvenir etc.")
#  .scratch/item-browser/spec.md. The items come from the public CS2 item
#  list (portfolio/steam/itemlist.py), their prices from Market Search's
#  index; nothing is fetched.
# ═══════════════════════════════════════════════════════
BROWSE_SORTS = ('price_asc', 'price_desc', 'rarity', 'name')


def _itemlist():
    if rooted('portfolio') not in sys.path:
        sys.path.insert(0, rooted('portfolio'))
    from steam import itemlist
    return itemlist


def _browse_from(g, idx):
    """A group's cheapest variant on Market Search's index: (price, id, listed,
    up to date); an item with only out-of-date prices goes by its last one."""
    best, listed, fresh = None, 0, False
    for v in g['variants']:
        e = idx.get(v['n'])
        if not e:
            continue
        listed += e['listed'] or 0
        p, up = (e['low'], True) if e['low'] is not None else (e.get('last'), False)
        if p is None:
            continue
        if best is None or (up, -p) > (fresh, -best[0]):
            best, fresh = (p, e['cheapest'] if up else None), up
    return (best[0] if best else None), (best[1] if best else None), listed, fresh


def browse_list(cat='', sub='', q='', sort='', offset=0, limit=24, currency=None):
    """One category of every CS2 item, one tile per item (all its exteriors,
    StatTrak and Souvenir together), priced from Market Search's index.
    -> {ready, cats, subs, items, total, offset, more, currency, sort}"""
    il = _itemlist()
    groups = il.groups()
    cats = {}
    for g in groups.values():
        cats[g['cat']] = cats.get(g['cat'], 0) + 1
    cats['collections'] = len(il.collections()) if groups else 0
    out = {'ready': bool(groups), 'cats': [{'id': c, 'label': lb, 'count': cats.get(c, 0)} for c, lb in il.CATS + (('collections', 'Collections'),)],
           'subs': [], 'items': [], 'total': 0, 'offset': 0, 'more': False, 'sort': sort}
    if groups and cat == 'collections' and cats['collections']:
        out.update(browse_collections(q, sub, sort, offset, limit))
        out['currency'] = _hist_fx(currency)[1]
        return out
    if not groups or cat not in cats:
        out['currency'] = _hist_fx(currency)[1]
        return out
    inside = [g for g in groups.values() if g['cat'] == cat]
    subs = {}
    for g in inside:
        if g['sub']:
            subs[g['sub']] = subs.get(g['sub'], 0) + 1
    out['subs'] = [{'id': s, 'count': n} for s, n in sorted(subs.items(), key=lambda x: (-x[1], x[0]))] if len(subs) > 1 else []
    idx = ms_index()
    rate, disp_cur = _hist_fx(currency)
    q = (q or '').strip()
    rows = []
    for g in inside:
        if sub and g['sub'] != sub:
            continue
        if q and not name_matches(q, g['name']):
            continue
        rows.append((g, _browse_from(g, idx)))
    sort = sort if sort in BROWSE_SORTS else 'price_asc'
    inf = float('inf')
    key = {'price_asc': lambda r: (r[1][0] is None, not r[1][3], r[1][0] if r[1][0] is not None else inf, r[0]['name']),
           'price_desc': lambda r: (r[1][0] is None, not r[1][3], -(r[1][0] or 0), r[0]['name']),
           'rarity': lambda r: (-il.RARITY_RANK.get(r[0]['rarity'], 0), r[0]['name']),
           'name': lambda r: (r[0]['name'].lower(), r[0]['name'])}[sort]
    rows.sort(key=key)
    offset, limit = max(0, int(offset or 0)), max(1, min(60, int(limit or 24)))
    out['items'] = _browse_tiles(rows[offset:offset + limit], rate, il)
    out.update(total=len(rows), offset=offset, limit=limit, more=offset + limit < len(rows), currency=disp_cur, sort=sort)
    return out


def _browse_tiles(rows, rate, il):
    """[(group, _browse_from)] -> Browse's tiles (and a collection's)."""
    pics = pf_bridge.pictures([g['variants'][0]['n'] for g, _ in rows])
    labels = {m['id']: m['label'] for m in _ticked_markets()}
    out = []
    for g, (p, mid, listed, fresh) in rows:
        out.append({
            'key': g['key'], 'name': g['name'], 'weapon': g['weapon'], 'skin': g['skin'], 'star': g['star'],
            'rarity': g['rarity'], 'color': g['color'], 'icon': pics.get(g['variants'][0]['n']),
            'first': g['variants'][0]['n'], 'variants': len(g['variants']), 'cls': market_classify(g['variants'][0]['n']),
            'stattrak': any(v['st'] for v in g['variants']), 'souvenir': any(v['sv'] for v in g['variants']),
            'phases': len(g['phases']), 'listed': listed, 'cat': g['cat'],
            'collection': (il.collection_of(g['variants'][0]['n']) or [None])[0],
            'from': {'price': round(p * rate, 2), 'id': mid, 'label': labels.get(mid), 'fresh': fresh} if p is not None else None})
    return out


# 1 Nov 2026 (owner: "items to be selected based on their collection ... browse the collection i want to
# browse"; all 110, weapon collections first, then the sticker, graffiti, charm and agent ones):
# Collections is a Browse category of its own; a collection opens its items by rarity, its cases'
# knives and gloves after them, each a Browse tile.
COLL_KINDS = (('weapons', 'Weapon collections'), ('other', 'Stickers, charms, graffiti and agents'))
COLL_SORTS = ('newest', 'name')


def browse_collections(q='', sub='', sort='', offset=0, limit=24):
    """Collections' tiles: name, release date, how many items, the rarest four's pictures."""
    il = _itemlist()
    groups = il.groups()
    cs = il.collections()
    labels = dict(COLL_KINDS)
    q = (q or '').strip()
    rows = [c for c in cs if (not sub or labels.get(c['kind']) == sub) and (not q or name_matches(q, c['name']))]
    sort = sort if sort in COLL_SORTS else 'newest'
    if sort == 'name':
        rows.sort(key=lambda c: c['name'].lower().removeprefix('the '))
    offset, limit = max(0, int(offset or 0)), max(1, min(60, int(limit or 24)))
    page = rows[offset:offset + limit]

    def rarest(c):
        ks = sorted((k for k in c['keys'] if k in groups), key=lambda k: -il.RARITY_RANK.get(groups[k]['rarity'], 0))
        return [groups[k]['variants'][0]['n'] for k in ks[:4]]
    firsts = {c['id']: rarest(c) for c in page}
    pics = pf_bridge.pictures([n for v in firsts.values() for n in v])
    items = [{'kind': 'collection', 'key': c['id'], 'name': c['name'], 'date': c['date'], 'group': labels.get(c['kind']),
              'count': len(c['keys']), 'rare': len(c['rare']), 'cases': c['cases'],
              'pics': [{'n': n, 'icon': pics.get(n)} for n in firsts[c['id']]]} for c in page]
    counts = {}
    for c in cs:
        counts[labels.get(c['kind'])] = counts.get(labels.get(c['kind']), 0) + 1
    return {'items': items, 'total': len(rows), 'offset': offset, 'limit': limit, 'more': offset + limit < len(rows),
            'sort': sort, 'subs': [{'id': lb, 'count': counts.get(lb, 0)} for _, lb in COLL_KINDS if counts.get(lb)]}


def browse_collection(key, currency=None):
    """One collection by id or name: its items as Browse tiles, rarest first, in sections by rarity, then
    its cases' knives and gloves. -> {id, name, date, group, cases, sections: [{rarity, color, items}], rare}
    or None."""
    il = _itemlist()
    c = il.collection(key)
    if not c:
        return None
    groups = il.groups()
    idx = ms_index()
    rate, disp_cur = _hist_fx(currency)
    ks = sorted((k for k in c['keys'] if k in groups), key=lambda k: (-il.RARITY_RANK.get(groups[k]['rarity'], 0), groups[k]['name']))
    tiles = _browse_tiles([(groups[k], _browse_from(groups[k], idx)) for k in ks], rate, il)
    sections = []
    for t in tiles:
        if not sections or sections[-1]['rarity'] != t['rarity']:
            sections.append({'rarity': t['rarity'], 'color': t['color'], 'items': []})
        sections[-1]['items'].append(t)
    rare = _browse_tiles([(groups[k], _browse_from(groups[k], idx)) for k in c['rare'] if k in groups], rate, il)
    return {'id': c['id'], 'name': c['name'], 'date': c['date'], 'group': dict(COLL_KINDS).get(c['kind']),
            'cases': c['cases'], 'sections': sections, 'rare': rare, 'currency': disp_cur}


def browse_item(key, currency=None):
    """One item of Browse with every variant priced exactly as Market
    Search's cards are (all_prices), and those read again in the background.
    -> {key, name, ..., wears, cols, cells: {market name: price}} or None"""
    il = _itemlist()
    g = il.groups().get(key)
    if not g:
        return None
    names = [v['n'] for v in g['variants']]
    priced = all_prices(names, 'buy', currency, confirmed=True)
    ms_read_on_screen(names)
    pics = pf_bridge.pictures(names[:1])
    ticked = _ticked_markets()
    search_urls = {m['id']: m.get('search_url') or '' for m in ticked}
    cells = {}
    for v in g['variants']:
        d = priced.get(v['n']) or {}
        b = d.get('best')
        rows = d.get('rows') or []
        listed = sum(r.get('listed') or 0 for r in rows if r.get('price') is not None)
        url = (b.get('url') or search_urls.get(b['id'], '').replace('{q}', urllib.parse.quote(v['n'])) or None) if b else None
        cells[v['n']] = {'wear': v['wear'], 'st': v['st'], 'sv': v['sv'], 'cls': market_classify(v['n']),
                         'price': b.get('price') if b else None, 'id': b.get('id') if b else None,
                         'label': b.get('label') if b else None, 'url': url, 'listed': listed,
                         'stale': bool(b.get('stale')) if b else False}
    wears = [w for w in il.WEAR_ORDER if any(v['wear'] == w for v in g['variants'])]
    cols = [c for c, on in (('normal', any(not v['st'] and not v['sv'] for v in g['variants'])),
                            ('stattrak', any(v['st'] for v in g['variants'])),
                            ('souvenir', any(v['sv'] for v in g['variants']))) if on]
    return {k: g[k] for k in ('key', 'cat', 'sub', 'name', 'weapon', 'skin', 'star', 'rarity', 'color', 'mn', 'mx',
                              'phases', 'collections', 'cases', 'tournament')} | {
        'icon': pics.get(names[0]), 'wears': wears, 'cols': cols, 'cells': cells,
        'currency': _hist_fx(currency)[1], 'markets': [{'id': m['id'], 'label': m['label']} for m in ticked]}


# ═══════════════════════════════════════════════════════
#  Combos (1 Nov 2026, owner: "a feature to test out Skin combos, coming from
#  charms, guns, knifes, gloves, agents etc ... knife and gloves combos with
#  agents"; and in the 3D window "an option to change the character model and
#  the gloves"). A gun, a knife, gloves and an agent shown together by
#  3d.chainskins.net's embed: in your hand (loadout_agent's arms, loadout_gloves)
#  or on the agent (character holding loadout_weapon). He chose: every item, the
#  ones you hold first; the combo's price; saved in the app (the Portfolio's
#  combos.py). The pickers are Browse's tiles with the viewer's names; nothing
#  is fetched here.
# ═══════════════════════════════════════════════════════
COMBO_SLOTS = {'gun': ('rifles', 'pistols', 'smgs', 'heavy', 'zeus'), 'knife': ('knives',), 'gloves': ('gloves',),
               'agent': ('agents',), 'patch': ('patches',), 'sticker': ('stickers',), 'charm': ('charms',)}
COMBO_WEAR = (('FN', 0.07), ('MW', 0.15), ('FT', 0.38), ('WW', 0.45), ('BS', 1.01))   # an exterior's float ends


def _combo_v3d(il, g):
    """What the viewer is told a Browse group by: a skin's item and finishes (each Doppler phase its own),
    an agent's, a patch's, a sticker's or a charm's id. None: the viewer can't show it in a combo (a vanilla knife, the list
    not yet read again with the item|kit names)."""
    x = next((v for v in (il.viewer(v['n']) for v in g['variants']) if v), None)
    if not x:
        return None
    if x['kind'] in ('weapon', 'knife', 'gloves'):
        paints = [p for p in x.get('paints') or [] if p.get('kit')]
        if not x.get('item') or not paints:
            return None
        return {'kind': x['kind'], 'def': x['def'], 'item': x['item'], 'mn': x.get('mn'), 'mx': x.get('mx'), 'paints': paints}
    if x['kind'] in ('agent', 'patch', 'sticker', 'charm'):
        return {'kind': x['kind'], 'id': x['id']}
    return None


def _combo_wait(il):
    """The pickers wait while the item list is being read again (an update adds the item|kit names)."""
    if not il.groups() or {'skins_not_grouped', 'agents'} & set(il.missing()):
        from steam import icons
        icons.list_job()
        return {'status': 'wait', 'reason': 'The CS2 item list is being read for Combos. Try again in a few minutes.'}
    return None


def _combo_tiles(rows, own, rate, il):
    tiles = _browse_tiles([(g, b) for g, b, _ in rows], rate, il)
    for t, (g, _, v) in zip(tiles, rows):
        t['own'] = g['key'] in own
        t['v3d'] = v
    return tiles


def _combo_own(il):
    return {il.base(n)[0] for n in pf_bridge.held_names()}


def combo_parts(slot, q='', offset=0, limit=24, currency=None):
    """One picker: the slot's items the viewer shows, the ones you hold first, then cheapest first.
    -> {status: 'ok', items (Browse tiles + own + v3d), total, offset, more, currency} or {status: 'wait', reason}"""
    il = _itemlist()
    cats = COMBO_SLOTS[slot]
    wait = _combo_wait(il)
    if wait:
        return wait
    own, idx = _combo_own(il), ms_index()
    rate, disp_cur = _hist_fx(currency)
    q = (q or '').strip()
    rows = []
    for g in il.groups().values():
        if g['cat'] in cats and (not q or name_matches(q, g['name'])):
            v = _combo_v3d(il, g)
            if v:
                rows.append((g, _browse_from(g, idx), v))
    inf = float('inf')
    rows.sort(key=lambda r: (r[0]['key'] not in own, r[1][0] is None, r[1][0] if r[1][0] is not None else inf, r[0]['name']))
    offset, limit = max(0, int(offset or 0)), max(1, min(60, int(limit or 24)))
    return {'status': 'ok', 'items': _combo_tiles(rows[offset:offset + limit], own, rate, il), 'total': len(rows),
            'offset': offset, 'more': offset + limit < len(rows), 'currency': disp_cur}


def combo_random(currency=None):
    """A gun, a knife, gloves and an agent picked at random among those the viewer shows.
    -> {status: 'ok', gun, knife, gloves, agent (tiles)} or {status: 'wait', reason}"""
    il = _itemlist()
    wait = _combo_wait(il)
    if wait:
        return wait
    own, idx = _combo_own(il), ms_index()
    rate, disp_cur = _hist_fx(currency)
    groups = list(il.groups().values())
    out = {'status': 'ok', 'currency': disp_cur}
    for slot in ('gun', 'knife', 'gloves', 'agent'):
        cats = COMBO_SLOTS[slot]
        pool = [g for g in groups if g['cat'] in cats]
        random.shuffle(pool)
        g = next((g for g in pool if _combo_v3d(il, g)), None)
        out[slot] = _combo_tiles([(g, _browse_from(g, idx), _combo_v3d(il, g))], own, rate, il)[0] if g else None
    return out


def _combo_name(g, f):
    """The market name a piece at float f is sold as: its exterior's, not StatTrak or Souvenir (the
    nearest exterior there is when that one isn't sold)."""
    vs = [v for v in g['variants'] if not v['st'] and not v['sv']] or g['variants']
    worn = [v for v in vs if v['wear']]
    if not worn or f is None:
        return vs[0]['n']
    want = next(i for i, (_, hi) in enumerate(COMBO_WEAR) if f < hi or i == len(COMBO_WEAR) - 1)
    return min(worn, key=lambda v: abs([w for w, _ in COMBO_WEAR].index(v['wear']) - want))['n']


def combo_price(pieces, names, currency=None):
    """A combo's price: each piece (a Browse group key and its float) as the exterior that float is, and
    the stickers, charm and patches by name, each at its cheapest listing (Market Search's prices),
    and read again in the background. -> {items: [{key?, name, price, label, url, stale}], total,
    priced, count, currency}"""
    il = _itemlist()
    groups = il.groups()
    want = []
    for p in pieces[:8]:
        g = groups.get(p.get('key'))
        if g:
            want.append({'key': g['key'], 'name': _combo_name(g, p.get('float'))})
    want += [{'name': n} for n in names[:12] if isinstance(n, str) and n]
    ns = list(dict.fromkeys(w['name'] for w in want))
    priced = all_prices(ns, 'buy', currency, confirmed=True)
    ms_read_on_screen(ns)
    for w in want:
        d = priced.get(w['name']) or {}
        # the cheapest cash listing (Steam's prices are wallet money, about a quarter over: like the item
        # window's advice, never the cheapest beside cash ones); Steam's only when nothing else lists it
        cash = [r for r in d.get('rows') or [] if r.get('cash') and r.get('price') is not None and not r.get('stale')
                and not r.get('none_listed') and not r.get('check')]
        b = min(cash, key=lambda r: r['price']) if cash else d.get('best')
        w.update({'price': b.get('price') if b else None, 'label': b.get('label') if b else None,
                  'url': b.get('url') if b else None, 'stale': bool(b.get('stale')) if b else False,
                  'wallet': bool(b) and not b.get('cash')})
    got = [w['price'] for w in want if w['price'] is not None]
    return {'items': want, 'total': round(sum(got), 2) if got else None, 'priced': len(got), 'count': len(want),
            'currency': _hist_fx(currency)[1]}


def _combo_float(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if 0 <= f <= 1 else None


# 24 Oct 2026 (owner: "real time"): the cards on screen are read again in the
# background whenever Market Search shows them -- DMarket a batch at a time
# (pf_bridge.read_on_screen, at most every 5 minutes an item), Steam one item at
# a time at its own pace, for those whose Steam price is over a day old
# (marketplaces/asking.py counts it out of date then). Never on the request's
# thread; a test switches it off.
MS_READ_ON_SCREEN = True
MS_STEAM_GAP_S = 8        # between two Steam reads: under Steam's 10 a minute
MS_STEAM_WAIT_S = 60      # Steam held a read back (its pace): wait this long
MS_STEAM_QUEUE = 48       # the newest page's cards win
MS_STEAM_OLD_S = 24 * 3600
MS_STEAM_PER_HOUR = 20   # a third of Steam's hourly budget: the item window and Movers keep the rest
_ms_steam_sent = []       # when each of this hour's reads went out
_ms_steam_want = []
_ms_steam_lock = threading.Lock()
_ms_steam_busy = [False]


def ms_read_on_screen(names):
    """Read the cards on screen again in the background (see above)."""
    if not MS_READ_ON_SCREEN or not names:
        return
    threading.Thread(target=pf_bridge.read_on_screen, args=(list(names),), daemon=True,
                     name='ms-on-screen').start()
    now = time.time()
    have = ask_steam(names) if 'steam' in {m['id'] for m in _ticked_markets()} else None
    if have is None:
        return
    old = [n for n in names if now - ((have.get(n) or {}).get('ts') or 0) > MS_STEAM_OLD_S]
    with _ms_steam_lock:
        _ms_steam_want[:] = (old + [n for n in _ms_steam_want if n not in old])[:MS_STEAM_QUEUE]
        if not old or _ms_steam_busy[0]:
            return
        _ms_steam_busy[0] = True
    threading.Thread(target=_ms_steam_drain, daemon=True, name='ms-steam').start()


def _ms_steam_drain():
    """One Steam read at a time from the wanted list, at Steam's pace."""
    try:
        while True:
            with _ms_steam_lock:
                if not _ms_steam_want:
                    _ms_steam_busy[0] = False
                    return
                n = _ms_steam_want.pop(0)
            now = time.time()
            _ms_steam_sent[:] = [t for t in _ms_steam_sent if now - t < 3600]
            if len(_ms_steam_sent) >= MS_STEAM_PER_HOUR:     # this hour's share used: the oldest read frees one
                time.sleep(max(1, 3600 - (now - _ms_steam_sent[0])))
            _ms_steam_sent.append(time.time())
            try:
                steam_price_overview(n, HISTORY_CURRENCY, fresh=True)
                answered = _PO_LAST.answered
            except Exception:
                answered = False
            if not answered:                      # held back by Steam's pace: try it again later
                with _ms_steam_lock:
                    if n not in _ms_steam_want and len(_ms_steam_want) < MS_STEAM_QUEUE:
                        _ms_steam_want.append(n)
                time.sleep(MS_STEAM_WAIT_S)
            else:
                time.sleep(MS_STEAM_GAP_S)
    except Exception:
        with _ms_steam_lock:
            _ms_steam_busy[0] = False


MS_CHECK_S = 300          # Check prices now: Skinport checked this recently is not asked again (item_reads.CHECK_S too)
MS_CHECK_NAMES = 200      # cards checked at most: DMarket answers 100 names a request


def market_check(names):
    """Market Search's "Check prices now": Skinport's whole market (one
    request, ETag: an unchanged market costs nothing) unless it was checked
    in the last MS_CHECK_S, then the Portfolio's marketplaces that answer for
    many items a request (pf_bridge.check_prices: Waxpeer's whole market,
    DMarket for these cards). CSFloat and Steam answer one item a request,
    so they are left to read themselves. Through the usual waits and budget.
    -> {asked: [{id, label, requests, ok, message}], message}"""
    names = [n for n in dict.fromkeys(names or []) if n][:MS_CHECK_NAMES]
    asked = []
    if _SKINPORT_OK and SKINPORT_ENABLED and _skinport_shown():
        conn = get_db()
        try:
            _skinport.ensure_tables(conn)
            # the exact time: _skinport.state() rounds its ages to 6 minutes
            row = conn.execute("SELECT value FROM skinport_meta WHERE key='items_checked'").fetchone()
            if row and row[0] and time.time() - int(row[0]) < MS_CHECK_S:
                asked.append({'id': 'skinport', 'label': 'Skinport', 'requests': 0, 'ok': True,
                              'message': 'Skinport: checked under 5 minutes ago.'})
            else:
                with _SKINPORT_SYNC_LOCK:
                    r = _skinport.sync_items(conn, SKINPORT_CURRENCY)
                ok = r.get('status') in ('updated', 'unchanged')
                if ok:
                    why = 'Skinport: asked.'
                elif r.get('status') == 'backoff':
                    why = 'Skinport: waiting before asking again.'
                else:
                    why = "Skinport didn't answer; its last prices are shown."
                asked.append({'id': 'skinport', 'label': 'Skinport', 'requests': 1 if r.get('http') else 0,
                              'ok': ok, 'message': why})
        finally:
            conn.close()
    got = pf_bridge.check_prices(names)
    asked += [a for a in got if not a.get('reads_itself')]
    shared_drop('ms_index')
    by_itself = [a['label'] for a in got if a.get('reads_itself')] + ['Steam']
    told = [a['label'] for a in asked if a['requests']]
    msg = f'Asked {_and_list(told)}.' if told else 'Every marketplace here was checked in the last 5 minutes.'
    if len(by_itself) > 1:
        msg += f' {_and_list(by_itself)} answer one item a request, so they keep reading by themselves.'
    else:
        msg += ' Steam answers one item a request, so it keeps reading by itself.'
    bad = [a['message'] for a in asked if not a['ok']]
    return {'asked': asked, 'message': ' '.join([msg] + bad)}


def _and_list(words):
    """'A', 'A and B', 'A, B and C'."""
    words = list(words)
    if len(words) < 2:
        return ''.join(words)
    return ', '.join(words[:-1]) + ' and ' + words[-1]


def fuzzy_skin_search(query, limit=8):
    """Fuzzy-match query against our SKIN_LIST — handles ak47 slate → AK-47 | Slate."""
    import re
    # Normalise: strip spaces, lowercase, remove special chars
    def normalise(s):
        s = s.lower()
        s = re.sub(r'[^a-z0-9 ]', ' ', s)  # remove | - etc
        s = re.sub(r'\s+', ' ', s).strip()
        return s

    q_norm = normalise(query)
    q_tokens = set(q_norm.split())

    scored = []
    for name, wears in SKIN_LIST:
        n_norm  = normalise(name)
        n_tokens = set(n_norm.split())
        # Score: how many query tokens appear in the name
        hits    = len(q_tokens & n_tokens)
        # Bonus for substring match
        substr  = 1 if q_norm in n_norm or all(t in n_norm for t in q_tokens) else 0
        score   = hits * 2 + substr
        if score > 0:
            scored.append((score, name, wears))

    scored.sort(key=lambda x: -x[0])
    return [{'name': n, 'wears': w} for _, n, w in scored[:limit]]

# ═══════════════════════════════════════════════════════
#  ITEM CATALOG (CSFloat schema → local catalog.json)
#
#  CSFloat publishes its full item schema at /api/v1/schema — the exact
#  mapping the site itself uses. It gives every weapon's def_index, each
#  skin's paint_index and REAL float caps (min/max), plus sticker
#  (C-prefixed), keychain (charm) and container (case) indexes. We distil it
#  into a compact catalog.json that powers the app's search and builds
#  correct CSFloat "Go to" links (skins, stickers, charms AND cases).
#
#  The file ships with the app so search works offline on first run; a
#  background thread rebuilds it from CSFloat whenever it's missing or older
#  than CATALOG_MAX_AGE, so it keeps up with new item drops on its own. Every
#  failure here is non-fatal — the existing catalog.json is simply kept.
# ═══════════════════════════════════════════════════════
CATALOG_PATH    = rooted('data', 'catalog.json')
CSF_SCHEMA_URL  = 'https://csfloat.com/api/v1/schema'
CATALOG_MAX_AGE = 14 * 86400  # rebuild if the shipped catalog is >14 days old

def _classify_weapon(name):
    if any(k in name for k in ('Gloves', 'Wraps')):
        return 'gloves'
    if any(k in name for k in ('Knife', 'Karambit', 'Bayonet', 'Daggers')):
        return 'knife'
    return 'gun'

def build_catalog_from_schema(schema):
    """Turn CSFloat's raw schema into the compact catalog the app consumes."""
    skins, stickers, charms, cases = [], [], [], []
    for didx, w in (schema.get('weapons') or {}).items():
        try:
            d = int(didx)
        except (TypeError, ValueError):
            continue
        wname = w.get('name', '')
        cat = _classify_weapon(wname)
        for pidx, p in (w.get('paints') or {}).items():
            try:
                pi = int(pidx)
            except (TypeError, ValueError):
                continue
            sname = p.get('name', '')
            if not sname:
                continue
            skins.append({'n': f'{wname} | {sname}', 'd': d, 'p': pi,
                          'mn': round(float(p.get('min', 0)), 4),
                          'mx': round(float(p.get('max', 1)), 4), 'c': cat})
    for ckey, s in (schema.get('custom_stickers') or {}).items():
        nm = s.get('name') or s.get('market_hash_name')
        if nm:
            stickers.append({'n': nm, 's': ckey})
    for k, v in (schema.get('keychains') or {}).items():
        nm = v.get('market_hash_name')
        if nm:
            try:
                charms.append({'n': nm, 'k': int(k)})
            except (TypeError, ValueError):
                pass
    for k, v in (schema.get('containers') or {}).items():
        nm = v.get('market_hash_name')
        if nm:
            try:
                cases.append({'n': nm, 'd': int(k)})
            except (TypeError, ValueError):
                pass
    for lst in (skins, stickers, charms, cases):
        lst.sort(key=lambda x: x['n'])
    return {'generated': int(time.time()), 'source': CSF_SCHEMA_URL,
            'skins': skins, 'stickers': stickers, 'charms': charms, 'cases': cases}

def refresh_catalog(force=False):
    """Rebuild catalog.json from CSFloat's schema if missing/stale. Non-fatal."""
    try:
        if not force and os.path.exists(CATALOG_PATH):
            age = time.time() - os.path.getmtime(CATALOG_PATH)
            if age < CATALOG_MAX_AGE:
                return False
        print("[CATALOG] Fetching CSFloat schema to refresh item catalog…")
        schema = fetch_json(CSF_SCHEMA_URL, timeout=60)
        if not schema or 'weapons' not in schema:
            print("[CATALOG] Schema fetch failed; keeping existing catalog.json.")
            return False
        cat = build_catalog_from_schema(schema)
        tmp = CATALOG_PATH + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(cat, f, ensure_ascii=False, separators=(',', ':'))
        os.replace(tmp, CATALOG_PATH)
        print(f"[CATALOG] Rebuilt: skins={len(cat['skins'])} stickers={len(cat['stickers'])} "
              f"charms={len(cat['charms'])} cases={len(cat['cases'])}")
        return True
    except Exception as e:
        print(f"[CATALOG] Refresh error (non-fatal): {e}")
        return False

# ═══════════════════════════════════════════════════════
#  HTTP REQUEST HANDLER
# ═══════════════════════════════════════════════════════
class BadParam(ValueError):
    """A request parameter that isn't usable: answered 400 with this message."""


def _int_param(params, name, default, lo, hi):
    """A whole-number query parameter, kept inside lo..hi. A value that is not
    a whole number is refused (BadParam -> 400) rather than crashing (500)."""
    raw = params.get(name)
    if raw in (None, ''):
        return default
    try:
        return max(lo, min(hi, int(raw)))
    except (TypeError, ValueError):
        raise BadParam(f'{name} must be a whole number.')


class Handler(http.server.BaseHTTPRequestHandler):

    def log_message(self, fmt, *args):
        # Only log API calls, not static file serves
        # args[0] is the request line normally, but send_error() passes an
        # HTTPStatus there — `'/api/' in <HTTPStatus>` raised a TypeError.
        if args and '/api/' in str(args[0]):
            print(f"[{datetime.now().strftime('%H:%M:%S')}] {fmt % args}")

    def send_json(self, data, status=200):
        body = json.dumps(data).encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store, no-cache, must-revalidate')
            # No Access-Control-Allow-Origin: the page is served from this same
            # origin, and '*' let ANY website open in the browser read this
            # app's data (inventory, portfolio, keys status). Security review.
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            # The browser closed/aborted the request before we finished writing
            # (its fetch timeout fired, it navigated, or it re-issued the call).
            # There's no socket left to answer — ignore quietly instead of
            # crashing the handler thread with a traceback.
            pass

    def send_file(self, path, mime):
        try:
            with open(path, 'rb') as f:
                body = f.read()
            self.send_response(200)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except FileNotFoundError:
            try:
                self.send_response(404)
                self.end_headers()
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                pass
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass

    def do_OPTIONS(self):
        # No CORS: nothing outside this app may call it (security review).
        try:
            self.send_response(204)
            self.send_header('Allow', 'GET, POST')
            self.end_headers()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass

    # + CS2T_ALLOWED_HOSTS (comma-separated names, no ports): the Pi's own
    # names when it serves the LAN. Empty by default.
    LOCAL_HOSTS = ('localhost', '127.0.0.1', '[::1]', '::1') + tuple(
        h.strip().lower() for h in os.environ.get('CS2T_ALLOWED_HOSTS', '').split(',') if h.strip())

    def _host_ok(self):
        """Only requests addressed to this machine by name: a web page whose
        domain is rebound to 127.0.0.1 (DNS rebinding) sends its own Host and
        is refused, for the tracker and the Portfolio app alike."""
        host = (self.headers.get('Host') or '').strip().lower()
        if host.startswith('['):
            name = host.split(']')[0] + ']'
        else:
            name = host.rsplit(':', 1)[0] if ':' in host else host
        return name in self.LOCAL_HOSTS

    def _refuse_host(self):
        self.send_json({'ok': False, 'error': 'Refused: this app only answers requests addressed to localhost.'}, 403)

    def _pf(self, method):
        """The Portfolio app (portfolio/, app/pf_bridge.py) answers everything
        under /pf/: its own routes, its own JSON, its own same-origin check."""
        n = int(self.headers.get('Content-Length') or 0)
        if n > 1_000_000:
            status, hdrs, body = 413, {'Content-Type': 'application/json'}, b'{"ok":false,"error":"Request too large."}'
        else:
            raw = self.rfile.read(n) if n else b''
            status, hdrs, body = pf_bridge.dispatch(method, self.path, raw, self.headers)
        try:
            self.send_response(status)
            for k, v in hdrs.items():
                self.send_header(k, v)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            if hasattr(body, 'write_to'):        # a backup to download, sent from its file (1 Nov 2026)
                body.write_to(self.wfile)
            else:
                self.wfile.write(body)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass

    def _same_origin_json(self):
        """A POST must be JSON and, when the browser names its origin, come
        from this app: a page elsewhere cannot change these settings."""
        ctype = (self.headers.get('Content-Type') or '').split(';')[0].strip().lower()
        if ctype != 'application/json':
            return False
        origin = self.headers.get('Origin')
        return not origin or urllib.parse.urlsplit(origin).netloc == (self.headers.get('Host') or '')

    def do_POST(self):
        if not self._host_ok():
            return self._refuse_host()
        path = urllib.parse.urlparse(self.path).path
        # The Portfolio app takes its own POSTs (with its own same-origin check).
        if pf_bridge.handles(path):
            return self._pf('POST')
        if path == '/api/speed':
            if not self._same_origin_json():
                return self.send_json({'ok': False, 'error': 'Refused: not a same-origin JSON request.'}, 403)
            n = int(self.headers.get('Content-Length') or 0)
            try:
                body = json.loads(self.rfile.read(min(n, 10_000)).decode('utf-8') or '{}') if n else {}
            except (ValueError, UnicodeDecodeError):
                return self.send_json({'ok': False, 'error': 'The request body is not valid JSON.'}, 400)
            ok, settings = request_speed.validate(body)
            if not ok:
                return self.send_json({'ok': False, 'error': settings}, 400)
            request_speed.save(_speed_dir(), settings)
            applied = apply_request_speed(settings)
            return self.send_json({'ok': True, 'data': {**request_speed_status(), 'applied': applied}})
        # Market Search's "Check prices now": sends requests, so a same-origin POST
        if path == '/api/search/markets/check':
            if not self._same_origin_json():
                return self.send_json({'ok': False, 'error': 'Refused: not a same-origin JSON request.'}, 403)
            n = int(self.headers.get('Content-Length') or 0)
            try:
                body = json.loads(self.rfile.read(min(n, 50_000)).decode('utf-8') or '{}') if n else {}
            except (ValueError, UnicodeDecodeError):
                return self.send_json({'ok': False, 'error': 'The request body is not valid JSON.'}, 400)
            names = body.get('names') if isinstance(body, dict) else None
            if not isinstance(names, list) or not all(isinstance(x, str) and len(x) <= 300 for x in names):
                return self.send_json({'ok': False, 'error': 'names must be a list of item names.'}, 400)
            return self.send_json({'ok': True, 'data': market_check(names)})
        self.send_json({'ok': False, 'error': 'Method not allowed.'}, 405)

    def do_GET(self):
        if not self._host_ok():
            return self._refuse_host()
        parsed = urllib.parse.urlparse(self.path)
        path   = parsed.path
        params = dict(urllib.parse.parse_qsl(parsed.query))

        if pf_bridge.handles(path):
            return self._pf('GET')

        # ── Static files ──
        if path == '/' or path == '/index.html':
            self.send_file(rooted('web', 'index.html'), 'text/html; charset=utf-8')
            return
        # Vendored assets (the icon webfont). Local copies so the app draws
        # its own buttons without the internet — it previously pointed at a CDN
        # URL that 404'd, which left every icon as an empty box.
        if path.startswith('/vendor/'):
            name = os.path.basename(path)          # no traversal past this dir
            fp = rooted('web', 'vendor', name)
            if os.path.isfile(fp):
                ctype = ('text/css; charset=utf-8' if name.endswith('.css')
                         else 'font/woff2' if name.endswith('.woff2')
                         else 'application/octet-stream')
                self.send_file(fp, ctype)
            else:
                self.send_error(404)
            return
        if path == '/catalog.json':
            # Compact item catalog (skins/stickers/charms/cases) distilled from
            # CSFloat's schema — powers search and correct CSFloat link building.
            self.send_file(CATALOG_PATH, 'application/json; charset=utf-8')
            return
        if path == '/archive.json':
            # Pattern Archive dataset (data/archive/archive.json). Static, read-only
            # reference data — separate from live prices, so it can't affect them.
            self.send_file(rooted('data', 'archive', 'archive.json'),
                           'application/json; charset=utf-8')
            return

        # ── API Routes ──
        try:
            # GET /api/steam/top?count=50&currency=GBP
            if path == '/api/steam/top':
                count    = _int_param(params, 'count', 50, 1, 100)
                cat      = params.get('category', 'all')
                currency = params.get('currency', 'GBP').upper()
                fresh    = params.get('fresh', '0') == '1'
                data     = steam_top_items(count, cat, currency, fresh=fresh)
                # Percentile is attached HERE, not inside steam_top_items(),
                # because that function's result is cached for 15 minutes.
                # Liquidity and spread belong in the cache — their inputs are
                # cached too. Percentile reads price_history, which keeps
                # updating independently, so computing it inside would serve a
                # stale position against fresh history. Local DB reads only.
                for it in (data or []):
                    it['percentile'] = price_percentile(it.get('hashName'),
                                                        currency=currency)
                self.send_json({'ok': bool(data), 'data': data or []})

            # GET /api/wearbands?name=<market_hash_name>&fetch=0|1
            # Local-only by default (catalog + recorded history, zero Steam
            # requests). fetch=1 looks up ONLY the bands with no local price,
            # hard-capped, and is never triggered by a page load.
            elif path == '/api/wearbands':
                _nm = params.get('name', '')
                if not _nm:
                    self.send_json({'ok': False, 'error': 'name required'}, 400)
                else:
                    _fetch = params.get('fetch') == '1'
                    try:
                        _mx = int(params.get('max', 5) or 5)
                    except (TypeError, ValueError):
                        _mx = 5
                    try:
                        _fl = float(params['float']) if params.get('float') else None
                    except (TypeError, ValueError):
                        _fl = None
                    self.send_json({'ok': True, 'data': wear_ladder(
                        _nm, currency=params.get('currency'),
                        fetch=_fetch, max_fetch=max(0, min(5, _mx)),
                        own_float=_fl,
                        refresh=(params.get('refresh') == '1'))})

            # GET /api/inspect?name=<mhn> — Market Search's Inspect: the
            # cheapest Steam listings of one item, each inspectable in CS2
            elif path == '/api/inspect':
                _nm = params.get('name', '').strip()
                if not _nm:
                    self.send_json({'ok': False, 'error': 'name required'}, 400)
                else:
                    self.send_json({'ok': True, 'data': inspect_listings(_nm)})

            # GET /api/3d?name=<mhn> -- what the 3D viewer shows for one item;
            # /api/3d/parts?kind=sticker|charm&q= -- for a Preview; /api/3d/preview?def=&paint=
            # &float=&seed=&stickers=&charm= -- a Preview's inspect link (1 Nov 2026). Local only.
            elif path == '/api/3d':
                _nm = params.get('name', '').strip()
                if not _nm:
                    self.send_json({'ok': False, 'error': 'name required'}, 400)
                else:
                    self.send_json({'ok': True, 'data': viewer3d(_nm)})
            elif path == '/api/3d/parts':
                self.send_json({'ok': True, 'data': viewer3d_parts(params.get('kind', ''), params.get('q', ''))})
            elif path == '/api/3d/preview':
                self.send_json({'ok': True, 'data': viewer3d_preview(params)})

            # GET /api/floats?name=<mhn>&lo=<0-1>&hi=<0-1> — Market Search's
            # Floats: listings in that float range on CSFloat, DMarket, Waxpeer
            # GET /api/item/advice?name=<mhn> -- Buy, Sell or Wait for one item (the item window, 1 Nov 2026)
            elif path == '/api/item/advice':
                _nm = params.get('name', '').strip()[:200]
                if not _nm:
                    raise BadParam('name: required.')
                self.send_json({'ok': True, 'data': item_advice(_nm)})
            elif path == '/api/floats':
                _nm = params.get('name', '').strip()
                try:
                    _lo, _hi = float(params.get('lo', '0')), float(params.get('hi', '1'))
                except (TypeError, ValueError):
                    _lo = _hi = None
                if not _nm or _lo is None or not (0 <= _lo <= 1 and 0 <= _hi <= 1):
                    self.send_json({'ok': False, 'error': 'name, and lo and hi between 0 and 1, required'}, 400)
                else:
                    self.send_json({'ok': True, 'data': float_search(_nm, min(_lo, _hi), max(_lo, _hi))})

            # GET /api/pictures?names=<mhn>\x1f<mhn>... — every section's item
            # pictures (25 Oct 2026, owner: "all photos should appear where the
            # skin is search, shown, displayed, all sections"): {name: what the
            # page shows} -- 'icons/<key>' (a copy kept here, under /pf/) or
            # Steam's address (the page adds its size). At most 400 names.
            elif path == '/api/pictures':
                _names = [n for n in params.get('names', '').split('\x1f') if n.strip()][:400]
                self.send_json({'ok': True, 'data': pf_bridge.pictures(_names)})

            # GET /api/floatcomps?name=<mhn>&float=<v> — real listings near
            # this float. CSFloat only: Steam never attaches a float to a
            # market listing. Needs the user's own key in .env.
            elif path == '/api/floatcomps':
                _nm = params.get('name', '')
                try:
                    _fl = float(params.get('float'))
                except (TypeError, ValueError):
                    _fl = None
                if not _nm or _fl is None:
                    self.send_json({'ok': False, 'error': 'name and float required'}, 400)
                else:
                    self.send_json({'ok': True,
                                    'data': float_comparables(_nm, _fl)})

            # GET /api/percentile?name=<market_hash_name>&days=30
            # Single-item lookup for the item modal. Local history only.
            elif path == '/api/percentile':
                nm = params.get('name', '')
                try:
                    win = max(1, min(365, int(params.get('days', 30))))
                except (TypeError, ValueError):
                    win = 30
                self.send_json({'ok': True, 'data': price_percentile(
                    nm, days=win, currency=params.get('currency'))})

            # GET /api/steam/price?name=AK-47+%7C+Slate+(Factory+New)&currency=GBP
            elif path == '/api/steam/price':
                name     = params.get('name','')
                currency = params.get('currency', 'GBP').upper()
                data     = steam_price_overview(name, currency)
                self.send_json({'ok': bool(data), 'data': data})

            # GET /api/steam/history?name=...&days=30&currency=GBP
            elif path == '/api/steam/history':
                name     = params.get('name','')
                days     = _int_param(params, 'days', 30, 1, 365)
                currency = params.get('currency', 'GBP').upper()
                data     = steam_price_history(name, currency)
                self.send_json({'ok': bool(data), 'data': data or []})

            # GET /api/search/fuzzy?q=ak47+slate&limit=8
            elif path == '/api/search/fuzzy':
                q     = params.get('q', '')
                limit = _int_param(params, 'limit', 8, 1, 50)
                data  = fuzzy_skin_search(q, limit)
                self.send_json({'ok': True, 'data': data})

            # GET /api/fx?base=USD   (currency conversion rates via public ECB/forex API)
            elif path == '/api/fx':
                base = params.get('base', 'USD').upper()
                data = fetch_fx_rates(base)
                self.send_json({'ok': bool(data), 'data': data})

            # GET /api/arb?minProfit=1&minPct=3&cat=all
            # Arbitrage needs two markets to compare. CSFloat was removed, so the
            # Steam-only build has nothing to compare — the endpoint stays mounted
            # (the UI tab still loads) but always reports as disabled/empty.
            elif path == '/api/arb':
                self.send_json({'ok': True, 'data': [], 'disabled': True,
                                'reason': 'Arbitrage requires multiple markets; only Steam is available.'})

            # GET /api/inventory?id=<steamid64 | profile url | vanity>
            elif path == '/api/inventory':
                id_param = params.get('id', '') or STEAM_ID
                fresh    = params.get('fresh', '0') == '1'
                steamid  = resolve_steamid(id_param)
                if not steamid:
                    if (id_param or '').strip():
                        self.send_json({'ok': False, 'reason': 'resolve_failed', 'error':
                            'Could not resolve that profile to a SteamID. Double-check the URL/ID — '
                            'or Steam may be rate-limiting the lookup right now; wait a moment and retry.'})
                    else:
                        self.send_json({'ok': False, 'reason': 'no_id', 'error':
                            'Enter your SteamID64 or profile URL (e.g. steamcommunity.com/id/yourname).'})
                else:
                    data = steam_inventory(steamid, fresh=fresh,
                                           ttl=params.get('ttl'))
                    if data.get('error'):
                        self.send_json({'ok': False, 'error': data.get('message'),
                                        'reason': data.get('reason'),
                                        'pausedFor': data.get('pausedFor'),
                                        'steamid': steamid})
                    else:
                        # A stale copy still comes back ok:True — the items are
                        # real, just dated, and the client labels the age.
                        self.send_json({'ok': True, 'data': data, 'steamid': steamid})

            # GET /api/history/db?name=...&source=steam&days=30
            elif path == '/api/history/db':
                name   = params.get('name','')
                source = params.get('source','steam')
                days   = _int_param(params, 'days', 30, 1, 365)
                data   = get_price_history_db(name, source, days,
                                              currency=params.get('currency'))
                self.send_json({'ok': True, 'data': data})

            # GET /api/steam/enrich?names=a|b|c — exact prices for a small batch.
            # Used for progressive enrichment: the trending table renders instantly
            # with FX-converted estimates, then these confirm the real regional
            # price a few at a time so no burst of requests hits Steam at once.
            elif path == '/api/steam/enrich':
                currency = params.get('currency', 'GBP').upper()
                # ⚠ The separator is \x1f (unit separator), NOT '|'.
                # Every weapon skin name CONTAINS a pipe ("AK-47 | Redline"),
                # and encodeURIComponent encodes that pipe to %7C — exactly what
                # a %7C joiner decodes to. So splitting on '|' shredded every
                # skin into fragments ("AK-47 ", " Redline (Field-Tested)"),
                # none of which resolve. Enrichment therefore only ever worked
                # for pipe-free names like "Kilowatt Case". \x1f cannot appear
                # in a market_hash_name, so it is unambiguous.
                _SEP = '\x1f'
                raw_names = params.get('names', '') or ''
                names = [n for n in raw_names.split(_SEP) if n][:8]
                # Listing counts come along (same order as names) purely so the
                # liquidity score can be computed HERE. They were fetched free
                # with the original search; sending them back costs nothing and
                # keeps the scoring formula in one place instead of duplicating
                # it in JavaScript.
                listed_raw = (params.get('listed', '') or '').split(_SEP)
                listed_by_name = {}
                for idx, nm in enumerate(names):
                    if idx < len(listed_raw):
                        try:
                            listed_by_name[nm] = int(listed_raw[idx])
                        except (TypeError, ValueError):
                            pass
                out = {}
                # fresh=1: the history popup's "Update from Steam" — read now
                # even if the hour's cache holds a price, so it records a point.
                _fresh = params.get('fresh') == '1'
                _sp = {}
                if _skinport_shown():
                    _c = get_db()
                    try:
                        _sp = _skinport.lookup(_c, names)
                    except sqlite3.OperationalError:
                        _sp = {}
                    finally:
                        _c.close()
                for n in names:
                    po = steam_price_overview(n, currency, fresh=_fresh)
                    if po and po.get('lowest'):
                        out[n] = {'sellPrice': po['lowest'], 'volume24h': po.get('volume'),
                                  'estimated': False, 'volumeKnown': True,
                                  'medianPrice': po.get('median'),
                                  'pricedAt': po.get('fetchedAt'),
                                  'liquidity': liquidity_all((po.get('volume'), listed_by_name.get(n)),
                                                             _sp.get(n)),
                                  'spread': spread_signal(po['lowest'], po.get('median'),
                                                          po.get('volume'))}
                self.send_json({'ok': True, 'data': out})

            # POST-free bulk lookup: GET /api/cashout?names=<US-separated>
            # Exit economics for owned items. Local tables only, no requests.
            elif path == '/api/cashout':
                _SEP = '\x1f'
                _names = [n for n in (params.get('names', '') or '').split(_SEP) if n]
                def _fee2(key):
                    try:
                        v = float(params.get(key))
                        return v if 0 <= v <= 50 else None
                    except (TypeError, ValueError):
                        return None
                _rows = cashout_for(_names[:800], params.get('currency'),
                                    _fee2('steamFee'), _fee2('spFee'))
                # platform step 2: copies held of each name (qty, the same order), else one each
                _qty = {}
                for _n, _v in zip(_names[:800], (params.get('qty', '') or '').split(_SEP)):
                    try:
                        _qty[_n] = max(1, min(100000, int(_v)))
                    except (TypeError, ValueError):
                        pass
                self.send_json({'ok': True, 'data': {
                    'items': _rows,
                    'summary': cashout_summary([{**_r, '_q': _qty.get(_n, 1)} for _n, _r in _rows.items()]),
                    'markets': cashout_markets(_names[:800], params.get('currency'), _qty),   # Phase 4
                }})

            # GET /api/craftvalue?item=<mhn>&parts=<kind RS name, US-separated>
            #   &souvenir=1&currency=GBP[&fetch=1&max=5]
            # Item + applied stickers/charms/patches. Local tables only unless
            # fetch=1, which prices at most `max` unpriced names from Steam.
            elif path == '/api/craftvalue':
                _parts = []
                for _rec in (params.get('parts', '') or '').split('\x1f'):
                    if '\x1e' in _rec:
                        _k, _n = _rec.split('\x1e', 1)
                        _parts.append({'kind': _k, 'name': _n})
                try:
                    _max = max(1, min(10, int(params.get('max', 5))))
                except (TypeError, ValueError):
                    _max = 5
                self.send_json({'ok': True, 'data': craft_value(
                    params.get('item', ''), _parts[:20],
                    souvenir=params.get('souvenir') == '1',
                    currency=params.get('currency'),
                    fetch=params.get('fetch') == '1', max_fetch=_max)})

            # GET /api/underpriced — Skinport asks below recent sales. Local only.
            elif path == '/api/underpriced':
                try:
                    _dsc = float(params.get('min', 15))
                except (TypeError, ValueError):
                    _dsc = 15.0
                _dsc = max(1.0, min(90.0, _dsc))
                try:
                    _ulim = int(params.get('limit', 40) or 40)
                except (TypeError, ValueError):
                    _ulim = 40
                self.send_json({'ok': True, 'data': underpriced(
                    limit=max(1, min(200, _ulim)), min_discount=_dsc,
                    currency=params.get('currency'))})

            # GET /api/prices/all?names=<US-separated>&side=sell|buy&currency=
            # Phase 4: every ticked marketplace's price and the best. Local only.
            elif path == '/api/prices/all':
                _nm = [n for n in (params.get('names', '') or '').split('\x1f') if n]
                _sd = params.get('side')               # 'both': an item window, where to buy AND where to sell
                _out = all_prices(_nm, _sd if _sd in ('both', 'buy') else 'sell', params.get('currency'))
                self.send_json({'ok': True, 'data': _out})

            # GET /api/moves?names=<US-separated>&steam=<US-separated pct>
            # Phase 4: each item's move on every other ticked marketplace.
            elif path == '/api/moves':
                _nm = [n for n in (params.get('names', '') or '').split('\x1f') if n]
                _sc = {}
                for n, v in zip(_nm, (params.get('steam', '') or '').split('\x1f')):
                    try:
                        _sc[n] = float(v)
                    except ValueError:
                        pass
                self.send_json({'ok': True, 'data': cross_market_moves(_nm, _sc)})

            # GET /api/history/item?name=... — both series + facts. Local only.
            elif path == '/api/history/item':
                _nm = params.get('name', '')
                try:
                    _dy = int(params.get('days', 365))
                except (TypeError, ValueError):
                    _dy = 365
                _d = item_history(_nm, max(1, min(3650, _dy)), params.get('currency'))
                if _d and params.get('remember') == '1' and _d.get('hasData'):
                    history_recent(add=_nm)
                self.send_json({'ok': True, 'data': _d})

            # GET /api/history/search?q=... — everything we hold a price for
            elif path == '/api/history/search':
                _q = params.get('q', '')
                self.send_json({'ok': True, 'data': {
                    'items': history_search(_q, _int_param(params, 'limit', 25, 1, 200)),
                    'recent': history_recent(),
                    # the page's number cards: once, with the empty search it opens on
                    'counts': None if _q.strip() else history_counts(),
                }})

            # GET /api/search/markets?q=&type=knife,rifle&cat=&wear=FN&min=&max=&on=&sort=&offset=&limit=
            # Market Search on Home: every item on every ticked marketplace. Local only.
            elif path == '/api/search/markets':
                def _ms_list(name, allowed):
                    got = [x for x in (params.get(name) or '').split(',') if x]
                    if any(x not in allowed for x in got):
                        raise BadParam(f'{name}: unknown value.')
                    return got

                def _ms_money(name):
                    raw = params.get(name)
                    if raw in (None, ''):
                        return None
                    try:
                        v = float(raw)
                    except ValueError:
                        raise BadParam(f'{name} must be a number.')
                    if not 0 <= v < 1e9:
                        raise BadParam(f'{name} must be 0 or more.')
                    return v
                _cat = params.get('cat') or ''
                if _cat not in ('', 'normal', 'stattrak', 'souvenir', 'star'):
                    raise BadParam('cat: unknown value.')
                self.send_json({'ok': True, 'data': market_search(
                    q=params.get('q', '')[:200], types=_ms_list('type', MS_TYPES), cat=_cat,
                    wears=_ms_list('wear', MS_WEARS.values()), lo=_ms_money('min'), hi=_ms_money('max'),
                    on=[x for x in (params.get('on') or '').split(',') if x][:10], sort=params.get('sort', ''),
                    offset=_int_param(params, 'offset', 0, 0, 100_000), limit=_int_param(params, 'limit', 12, 1, 60),
                    currency=params.get('currency'))})

            # GET /api/smart?shelf=buy&trending=1&q=&type=&cat=&wear=&min=&max=&on=&offset=&limit=&currency=
            # Smart (21 Nov 2026): one shelf of the market by its call. Local only.
            elif path == '/api/smart':
                _shelf = params.get('shelf') or 'buy'
                if _shelf not in SMART_SHELVES:
                    raise BadParam('shelf: unknown value.')
                _cat = params.get('cat') or ''
                if _cat not in ('', 'normal', 'stattrak', 'souvenir', 'star'):
                    raise BadParam('cat: unknown value.')

                def _sm_list(name, allowed):
                    got = [x for x in (params.get(name) or '').split(',') if x]
                    if any(x not in allowed for x in got):
                        raise BadParam(f'{name}: unknown value.')
                    return got

                def _sm_money(name):
                    raw = params.get(name)
                    if raw in (None, ''):
                        return None
                    try:
                        v = float(raw)
                    except ValueError:
                        raise BadParam(f'{name} must be a number.')
                    if not 0 <= v < 1e9:
                        raise BadParam(f'{name} must be 0 or more.')
                    return v
                self.send_json({'ok': True, 'data': smart_page(
                    shelf=_shelf, trending=params.get('trending') in ('1', 'true'), q=params.get('q', '')[:200],
                    types=_sm_list('type', MS_TYPES), cat=_cat, wears=_sm_list('wear', MS_WEARS.values()),
                    lo=_sm_money('min'), hi=_sm_money('max'), on=[x for x in (params.get('on') or '').split(',') if x][:10],
                    offset=_int_param(params, 'offset', 0, 0, 100_000), limit=_int_param(params, 'limit', 12, 1, 60),
                    currency=params.get('currency'))})

            # GET /api/browse?cat=rifles&sub=AK-47&q=&sort=&offset=&limit=&currency= -- every CS2 item by
            # category, one tile per item (Browse in Market Search, .scratch/item-browser/spec.md). Local only.
            elif path == '/api/browse':
                _sort = params.get('sort') or ''
                if _sort and _sort not in BROWSE_SORTS + COLL_SORTS:
                    raise BadParam('sort: unknown value.')
                self.send_json({'ok': True, 'data': browse_list(
                    cat=params.get('cat', '')[:40], sub=params.get('sub', '')[:120], q=params.get('q', '')[:200],
                    sort=_sort, offset=_int_param(params, 'offset', 0, 0, 100_000),
                    limit=_int_param(params, 'limit', 24, 1, 60), currency=params.get('currency'))})

            # GET /api/item/collection?name=<mhn> -- the collections an item is in (the item window, 1 Nov 2026)
            elif path == '/api/item/collection':
                self.send_json({'ok': True, 'data': {'names': _itemlist().collection_of(params.get('name', '')[:200])}})
            # GET /api/browse/collection?key=<id or name>&currency= -- one collection's items (1 Nov 2026)
            elif path == '/api/browse/collection':
                _d = browse_collection(params.get('key', '')[:200], params.get('currency'))
                if _d is None:
                    self.send_json({'ok': False, 'error': 'No such collection in the list of every CS2 item.'}, 404)
                else:
                    self.send_json({'ok': True, 'data': _d})
            # GET /api/browse/item?key=AK-47 | Redline&currency= -- one item's every version, priced
            elif path == '/api/browse/item':
                _d = browse_item(params.get('key', '')[:200], params.get('currency'))
                if _d is None:
                    self.send_json({'ok': False, 'error': 'No such item in the list of every CS2 item.'}, 404)
                else:
                    self.send_json({'ok': True, 'data': _d})

            # GET /api/combos/parts?slot=gun|knife|gloves|agent|patch&q=&offset=&limit=&currency= -- Combos'
            # pickers, and the 3D window's agent and gloves (1 Nov 2026). Local only.
            elif path == '/api/combos/parts':
                _slot = params.get('slot', '')
                if _slot not in COMBO_SLOTS:
                    raise BadParam('slot: unknown value.')
                self.send_json({'ok': True, 'data': combo_parts(
                    _slot, q=params.get('q', '')[:200], offset=_int_param(params, 'offset', 0, 0, 100_000),
                    limit=_int_param(params, 'limit', 24, 1, 60), currency=params.get('currency'))})
            # GET /api/combos/random?currency= -- a gun, a knife, gloves and an agent at random
            elif path == '/api/combos/random':
                self.send_json({'ok': True, 'data': combo_random(params.get('currency'))})
            # GET /api/combos/price?c={"pieces": [{"key", "float"}], "names": [...]}&currency= -- a combo's price
            elif path == '/api/combos/price':
                try:
                    _c = json.loads(params.get('c', '')[:6000] or '{}')
                except ValueError:
                    raise BadParam('c: not JSON.')
                if not isinstance(_c, dict) or not isinstance(_c.get('pieces', []), list) or not isinstance(_c.get('names', []), list):
                    raise BadParam('c: pieces and names must be lists.')
                _ps = [{'key': str(p.get('key') or '')[:200], 'float': _combo_float(p.get('float'))}
                       for p in _c.get('pieces', []) if isinstance(p, dict)]
                self.send_json({'ok': True, 'data': combo_price(_ps, [str(n)[:200] for n in _c.get('names', [])],
                                                                 params.get('currency'))})

            # GET /api/csroi?source=Steam&horizon=1Y&kind=Case — container ROI.
            # Local table read; the daily refresh happens in the background.
            elif path == '/api/csroi':
                try:
                    _lim = int(params.get('limit', 60) or 60)
                except (TypeError, ValueError):
                    _lim = 60
                self.send_json({'ok': True, 'data': {
                    'items': csroi_containers(
                        source=params.get('source', 'Steam'),
                        horizon=params.get('horizon', '1Y'),
                        kind=params.get('kind') or None,
                        drop=params.get('drop') or None,
                        sort=params.get('sort', 'roi'),
                        search=params.get('q') or None,
                        # 409 containers today; headroom so the tab is never
                        # silently truncated as the source grows.
                        limit=max(1, min(1000, _lim))),
                    'kinds': csroi_kinds(),
                    'state': csroi_state(),
                }})

            # GET /api/csroi/detail?name=... — drop odds + per-rarity values
            elif path == '/api/csroi/detail':
                self.send_json({'ok': True,
                                'data': csroi_detail(params.get('name', ''))})

            # GET /api/market/value — the market in pounds, then and now. Local only.
            elif path == '/api/market/value':
                # Built from Skinport's sales: shown only while Skinport is
                # ticked (it keeps being recorded either way).
                self.send_json({'ok': True, 'data': market_value() if _skinport_shown() else {
                    'series': [], 'note': 'built from Skinport sales, and Skinport is unticked in Settings'}})

            # GET /api/digest — what changed since last seen. Local tables only.
            elif path == '/api/digest':
                _sn = params.get('seen')
                # ?days=N re-scans a fixed window without touching any marker.
                try:
                    _wd = int(params.get('days') or 0)
                except (TypeError, ValueError):
                    _wd = 0
                _wd = max(0, min(DIGEST_MAX_WINDOW_DAYS, _wd)) or None
                self.send_json({'ok': True, 'data': daily_digest(
                    mark_seen=(_sn == '1' or _sn == 'all'),
                    mark_section=(_sn if _sn in DIGEST_TRACKED else None),
                    window_days=_wd)})

            # GET /api/arbitrage/all — Phase 4: every pair of ticked marketplaces.
            elif path == '/api/arbitrage/all':
                try:
                    _mp = max(0.0, min(100.0, float(params.get('min', 3))))
                except (TypeError, ValueError):
                    _mp = 3.0
                self.send_json({'ok': True, 'data': arbitrage_all(params.get('currency'), _mp)})

            # GET /api/arbitrage — cross-market edges. Local tables only.
            elif path == '/api/arbitrage':
                try:
                    _mn = float(params.get('min', 1.25))
                except (TypeError, ValueError):
                    _mn = 1.25
                _mn = max(1.01, min(10.0, _mn))
                try:
                    _lim = int(params.get('limit', 40) or 40)
                except (TypeError, ValueError):
                    _lim = 40
                _lim = max(1, min(200, _lim))
                def _fee(key):
                    try:
                        v = float(params.get(key))
                        return v if 0 <= v <= 50 else None
                    except (TypeError, ValueError):
                        return None
                self.send_json({'ok': True, 'data': arbitrage_list(
                    limit=_lim, min_deviation=_mn,
                    currency=params.get('currency'),
                    steam_fee=_fee('steamFee'), sp_fee=_fee('spFee'))})

            # GET /api/skinport/state — coverage + freshness for diagnostics
            elif path == '/api/skinport/state':
                self.send_json({'ok': True, 'data': skinport_state()})

            # GET /api/volume/period?days=1&category=all — units SOLD over a
            # window, from local history. No Steam requests.
            elif path == '/api/volume/period':
                try:
                    _d = float(params.get('days', 1))
                except (TypeError, ValueError):
                    _d = 1.0
                _d = max(0.25, min(90.0, _d))
                try:
                    _lim = int(params.get('limit', 40))
                except (TypeError, ValueError):
                    _lim = 40
                _lim = max(1, min(200, _lim))
                self.send_json({'ok': True, 'data': period_volume(
                    _d, params.get('category', 'all'), _lim,
                    params.get('currency'))})

            # GET /api/pulse — unusual activity from LOCAL history (no Steam calls)
            elif path == '/api/pulse':
                items = market_pulse(currency=params.get('currency'))
                conn = get_db()
                tracked = conn.execute('SELECT COUNT(DISTINCT market_hash) c FROM price_history').fetchone()['c']
                oldest  = conn.execute('SELECT MIN(recorded) m FROM price_history').fetchone()['m']
                conn.close()
                self.send_json({'ok': True, 'data': {
                    'items': items,
                    'tracked_items': tracked,
                    'history_days': HISTORY_DAYS,
                    'span_days': round((time.time() - oldest) / 86400.0, 1) if oldest else 0,
                }})

            # GET /api/status
            elif path == '/api/status':
                conn = get_db()
                price_rows = conn.execute('SELECT COUNT(*) as c FROM price_history').fetchone()['c']
                cache_rows = conn.execute('SELECT COUNT(*) as c FROM cache WHERE expires>?',(int(time.time()),)).fetchone()['c']
                conn.close()
                self.send_json({
                    'ok': True,
                    'data': {
                        'steam_key':   bool(_steam_web_key()),
                        'db_price_rows': price_rows,
                        'db_cache_rows': cache_rows,
                        'history_days':  HISTORY_DAYS,
                        'server_time':   datetime.now().isoformat(),
                    }
                })



            # GET /api/speed — Settings -> Request speed: the saved choice, the
            # presets and their warnings, and live usage. Local reads only.
            elif path == '/api/speed':
                self.send_json({'ok': True, 'data': request_speed_status()})

            # GET /api/diag — Settings -> Diagnostics (local reads, no keys)
            elif path == '/api/diag':
                if not _cfg.SETTINGS.diagnostics_enabled:
                    self.send_json({'ok': False, 'error': 'Diagnostics disabled'}, 403)
                else:
                    self.send_json({'ok': True, 'data': diagnostics()})


            else:
                self.send_json({'ok': False, 'error': 'Unknown endpoint'}, 404)

        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            # Client went away mid-response — not an error worth logging.
            pass
        except BadParam as e:
            self.send_json({'ok': False, 'error': str(e)}, 400)
        except Exception as e:
            print(f"[ERROR] {path}: {type(e).__name__}: {e}")
            self.send_json({'ok': False, 'error': str(e)}, 500)

# ═══════════════════════════════════════════════════════
#  STARTUP
# ═══════════════════════════════════════════════════════
def invalidate_steam_cache():
    """
    Keep ALL cached Steam data across restarts now (rankings AND per-item
    prices). Every cache row already carries its own expiry (CACHE_TOP_ITEMS /
    CACHE_PRICE_OVERVIEW), so stale data is served only if it's still within
    that window. Re-fetching everything on each restart was pure extra load on
    Steam and a fast way to earn a 429 — so a quick restart now reuses whatever
    is still fresh and the background prewarm only fetches what has expired.
    Expired rows are cleaned up by prune_old_data(); nothing to delete here.
    """
    return


if __name__ == '__main__':
    init_db()
    invalidate_steam_cache()

    # The ONE encrypted key store (spec Q22/Q31): owner-only folder, and keys
    # still in .env moved in once (blanked there; the old .env kept inside the
    # store's folder). Only names are printed, never a value.
    try:
        keystore.ensure()
        _moved = keystore.migrate_env()
        if _moved:
            print(f"[KEYS] moved {', '.join(_moved)} from .env into the encrypted key store")
        if not keystore.private():
            print("[KEYS] WARNING: the key store folder can be read by other users of this PC")
    except Exception as _e:
        print(f"[KEYS] key store check failed ({type(_e).__name__}); keys in .env still work")


    # Roll the digest window forward one session, so opening the app answers
    # "what changed since I last ran this" instead of freezing on whenever the
    # tick was last pressed. Local write, no requests.
    try:
        digest_roll_session()
    except Exception as _e:
        print(f"[DIGEST] could not roll the session window: {type(_e).__name__}: {_e}")

    # Start background pruner
    threading.Thread(target=prune_old_data, daemon=True).start()

    # Audit yesterday's recorded data, then once a day. Local reads only —
    # makes no Steam requests, and never modifies price_history.
    threading.Thread(target=_integrity_daemon, daemon=True).start()

    # Container ROI reference data. Daily, ETag-conditional, its own tables.
    threading.Thread(target=_csroi_sync_daemon, daemon=True).start()

    # Pull Skinport's bulk market data in the background. ETag-cached, so this
    # is free when nothing changed, and it never touches Steam or price_history.
    threading.Thread(target=_skinport_sync_daemon, daemon=True).start()

    # Refresh the item catalog in the background if it's missing or stale.
    # Ships with the app, so this never blocks startup — search works offline
    # immediately and just picks up newer items when CSFloat is reachable.
    threading.Thread(target=lambda: refresh_catalog(force=False), daemon=True).start()

    # The Portfolio app (portfolio/, under /pf/). Booted now; its own
    # background jobs wait CS2T_PF_SCHED_DELAY (10 min) so the page's startup
    # reads go first.
    if pf_bridge.start_background():
        try:
            wire_portfolio()
        except Exception as _e:
            print(f"[PF] wiring the shared data failed: {type(_e).__name__}: {_e}")
        threading.Thread(target=arbitrage_warm, daemon=True, name='arb.warm').start()
        threading.Thread(target=smart_daemon, daemon=True, name='smart.build').start()   # Smart, every 6 h

    # NO startup prewarm: the app used to fire a burst of ~25-30 Steam price
    # lookups the instant it launched, which could rate-limit the IP before you
    # even opened a page. Trending now loads on demand (when you open the
    # Overview) and is cached for 15 min after — so launching the app makes
    # zero Steam requests.
    # Bind address and port: this PC only by default. The Pi service sets
    # CS2T_HOST=0.0.0.0 for LAN use, and then CS2T_ALLOWED_HOSTS must name the
    # Pi (e.g. raspberrypi.local,192.168.1.50) or the DNS-rebinding guard
    # refuses every request that is not addressed to localhost.
    _host = os.environ.get('CS2T_HOST', '').strip() or '127.0.0.1'
    PORT = int(os.environ.get('CS2T_PORT', '').strip() or PORT)
    server = http.server.ThreadingHTTPServer((_host, PORT), Handler)
    if _host not in ('127.0.0.1', 'localhost', '::1'):
        print(f"[SERVER] WARNING: listening on {_host}: every device that can reach it can use this app "
              f"(it has no login). Trusted networks only.")
    print(f"\n{'='*50}")
    print(f"  CS2 Tracker running at http://localhost:{PORT}")
    print(f"  Press Ctrl+C to stop")
    print(f"{'='*50}\n")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[SERVER] Stopped.")
