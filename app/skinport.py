"""Skinport bulk market data — a second, independent price/volume source.

WHY THIS EXISTS
    Steam is the only live source the app has, and it is heavily rate-limited,
    so the app only ever knows about the few hundred items it has personally
    sampled. Skinport publishes its whole market in two unauthenticated bulk
    endpoints, which gives us ~22k priced items and ~36k items of sales history
    for two requests — and lets us cross-check Steam against a genuinely
    separate venue.

HARD BOUNDARY
    Nothing in this module ever writes to `price_history`. Skinport numbers are
    Skinport's market, not Steam's, and mixing the two would corrupt every
    Steam-based calculation in the app (percentile, gainers/losers, pulse).
    Skinport data lives in its own tables and is always labelled as Skinport at
    the point of display.

COST AND INCREMENTAL BEHAVIOUR
    Skinport has no "changed since" endpoint — both endpoints are full dumps.
    What they DO support is ETag, so the incremental story is:

      * unchanged since our last sync  -> HTTP 304, zero bytes, no parse
      * changed                        -> full dump (730 KB + 1.8 MB on the
                                          wire, brotli-compressed), but only
                                          the rows whose `updated_at` actually
                                          moved get written
      * synced recently                -> we do not even ask (min interval)

    So repeated app restarts in one evening cost nothing at all, and a restart
    the next day typically costs one 304 plus, at most, one changed dump.
"""
from __future__ import annotations

import gzip
import json
import os
import sqlite3
import time
import urllib.error
import urllib.request

API = 'https://api.skinport.com/v1'
APP_ID = 730

# Optional accelerators. Skinport serves brotli by preference and will answer
# 406 to a client that advertises nothing it can encode, so we degrade in
# steps rather than assuming these are installed.
try:
    import brotli
except ImportError:
    brotli = None
try:
    import certifi
    import ssl
    _SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except Exception:
    # Older OpenSSL builds cannot always build Let's Encrypt's chain without
    # certifi; if it is missing we still try, we just may fail on TLS.
    _SSL_CTX = None

UA = 'cs2tracker/1.0 (personal local tool)'
WRITE_CHUNK = 1000   # rows a commit in the whole-market writes (20 Nov 2026: one commit held the lock 11-45 s)
CHUNK_PAUSE_S = 0.1  # between commits: a waiting write polls about every 100 ms and gets its turn here


# ═══════════════════════════════════════════════════════
#  SCHEMA
# ═══════════════════════════════════════════════════════
def ensure_tables(conn):
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS skinport_items (
        market_hash     TEXT PRIMARY KEY,
        currency        TEXT,
        suggested_price REAL,
        min_price       REAL,
        max_price       REAL,
        mean_price      REAL,
        median_price    REAL,
        quantity        INTEGER,
        item_page       TEXT,
        created_at      INTEGER,
        updated_at      INTEGER,
        variants        INTEGER DEFAULT 1,
        fetched_at      INTEGER
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS skinport_sales (
        market_hash TEXT PRIMARY KEY,
        currency    TEXT,
        v24_volume  INTEGER, v24_min REAL, v24_max REAL, v24_avg REAL, v24_median REAL,
        v7_volume   INTEGER, v7_min  REAL, v7_max  REAL, v7_avg  REAL, v7_median  REAL,
        v30_volume  INTEGER, v30_min REAL, v30_max REAL, v30_avg REAL, v30_median REAL,
        v90_volume  INTEGER, v90_min REAL, v90_max REAL, v90_avg REAL, v90_median REAL,
        variants    INTEGER DEFAULT 1,
        fetched_at  INTEGER
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS skinport_meta (
        key TEXT PRIMARY KEY, value TEXT
    )''')
    c.execute('CREATE INDEX IF NOT EXISTS idx_sp_qty ON skinport_items(quantity)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_sp_v24 ON skinport_sales(v24_volume)')
    # Upgrade path for databases created before `variants` existed.
    for table in ('skinport_items', 'skinport_sales'):
        cols = {r[1] for r in c.execute(f'PRAGMA table_info({table})')}
        if 'variants' not in cols:
            c.execute(f'ALTER TABLE {table} ADD COLUMN variants INTEGER DEFAULT 1')
    conn.commit()


def _meta_get(conn, key, default=None):
    r = conn.execute('SELECT value FROM skinport_meta WHERE key=?', (key,)).fetchone()
    return r[0] if r else default


def _meta_set(conn, key, value):
    conn.execute('INSERT OR REPLACE INTO skinport_meta (key,value) VALUES (?,?)',
                 (key, str(value)))


# ═══════════════════════════════════════════════════════
#  HTTP  (ETag-aware, brotli-aware, never raises)
# ═══════════════════════════════════════════════════════
# Merged app (spec Q7): the ONE shared limit. server.py sets these to
# pf_bridge.gate / pf_bridge.account, so this sync and the Portfolio app's
# Skinport reads share Skinport's documented window (8 requests per 5 min,
# persisted across restarts) and its waits. None = not loaded (tests).
GATE = None       # fn(family) -> None (go) or the reason nothing may be sent
ACCOUNT = None    # fn(family, status, started, latency_ms, retry_after)


def _family(path):
    """The Portfolio app's names for these two endpoints (its manifest's
    capabilities), so both halves count against the same window."""
    return 'sales_history' if path.startswith('sales') else 'prices'


def _fetch(path, params, etag=None, timeout=90):
    """GET a Skinport endpoint (through the shared limit when it is set)."""
    fam = _family(path)
    if GATE:
        held = GATE(fam)
        if held:
            print(f'[SKINPORT] /{path} held back by the shared limit: {held}')
            return 0, None, etag, 0          # like a network blip: nothing marked, retried next round
    t0 = time.time()
    st, data, new_etag, retry = _fetch_raw(path, params, etag, timeout)
    if ACCOUNT:
        try:
            ACCOUNT(fam, 200 if st == 304 else st, t0, int((time.time() - t0) * 1000),
                    str(retry) if st == 429 and retry else None)
        except Exception:
            pass
    return st, data, new_etag, retry


def _fetch_raw(path, params, etag=None, timeout=90):
    """GET a Skinport endpoint.

    Returns (status, data_or_None, new_etag, retry_after_seconds). status 304
    means our cached copy is still current and `data` is None — the caller
    should do nothing at all. Any failure returns data=None so the caller keeps
    what it already has: a network blip must never blank out good local data.
    """
    qs = '&'.join(f'{k}={v}' for k, v in params.items())
    url = f'{API}/{path}?{qs}'
    accept = 'br, gzip' if brotli else 'gzip'
    headers = {'User-Agent': UA, 'Accept-Encoding': accept, 'Accept': 'application/json'}
    if etag:
        headers['If-None-Match'] = etag
    req = urllib.request.Request(url, headers=headers)
    try:
        kw = {'timeout': timeout}
        if _SSL_CTX:
            kw['context'] = _SSL_CTX
        with urllib.request.urlopen(req, **kw) as r:
            raw = r.read()
            enc = (r.headers.get('Content-Encoding') or '').lower()
            if enc == 'br':
                if not brotli:
                    print('[SKINPORT] brotli response but brotli not installed')
                    return 0, None, etag, 0
                raw = brotli.decompress(raw)
            elif enc == 'gzip':
                raw = gzip.decompress(raw)
            return 200, json.loads(raw.decode('utf-8')), r.headers.get('ETag') or etag, 0
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return 304, None, etag, 0
        ra = 0
        if e.code == 429:
            # Honour Retry-After when offered. Skinport's limit is per-endpoint
            # and short; hammering it is what got us blocked on Steam, so we do
            # not repeat that here.
            try:
                ra = int(e.headers.get('Retry-After') or 0)
            except (TypeError, ValueError):
                ra = 0
            ra = ra or 900
            print(f'[SKINPORT] rate-limited on /{path} — backing off {ra}s')
        else:
            print(f'[SKINPORT] HTTP {e.code} on /{path}')
        return e.code, None, etag, ra
    except Exception as e:
        print(f'[SKINPORT] {type(e).__name__} on /{path}: {e}')
        return 0, None, etag, 0


def _num(v):
    """Skinport uses null for 'no data'. Keep null as null — 0 would read as a
    real price of zero and poison every comparison built on top of it."""
    return None if v is None else float(v)


def _collapse_variants(rows):
    """Collapse Skinport's per-variant rows into one row per market_hash_name.

    Skinport splits Doppler and Gamma Doppler into separate rows per phase
    (Phase 1-4, Ruby, Sapphire, Black Pearl, Emerald) — 113 names, all knives.
    Steam's market_hash_name does NOT encode the phase: one Steam name covers
    every phase, and Steam's lowest ask is the cheapest phase on offer.

    Taking whichever variant happened to be last would be catastrophic here.
    On `★ Bayonet | Doppler (Factory New)` the phases run £253 (Phase 1) to
    £1,182 (Ruby); storing Ruby against the Steam name would manufacture a
    ~366% arbitrage signal on exactly the items where a mistake costs most.

    So: price = the cheapest variant (what the Steam name really compares
    against), quantity = the sum, and `variants` records how many rows were
    merged. Anything with variants > 1 is NOT directly comparable across
    markets — the Steam name does not tell you which phase you would receive —
    so the arbitrage view treats it as unsafe rather than pretending.
    """
    merged = {}
    for it in rows:
        name = it.get('market_hash_name')
        if not name:
            continue
        cur = merged.get(name)
        if cur is None:
            merged[name] = dict(it, _variants=1)
            continue
        cur['_variants'] += 1
        for key, pick in (('min_price', min), ('max_price', max)):
            a, b = cur.get(key), it.get(key)
            cur[key] = pick(a, b) if (a is not None and b is not None) else (a if a is not None else b)
        cur['quantity'] = (cur.get('quantity') or 0) + (it.get('quantity') or 0)
        # Median/mean of a mixed bag of phases is not a real price. Keep the
        # value from the variant with the most listings — the one a buyer is
        # most likely to actually meet — and let `variants` warn the caller.
        if (it.get('quantity') or 0) > (cur.get('_top_qty') or 0):
            cur['median_price'] = it.get('median_price')
            cur['mean_price'] = it.get('mean_price')
            cur['_top_qty'] = it.get('quantity') or 0
        cur['updated_at'] = max(cur.get('updated_at') or 0, it.get('updated_at') or 0)
    return list(merged.values())


# ═══════════════════════════════════════════════════════
#  SYNC
# ═══════════════════════════════════════════════════════
# Tradable listings only (Skinport's own default). Until 24 Oct 2026 the app
# sent tradable=0, which answers with the trade-locked listings alone (about
# 76,000 against 3.7 million): Redline FT read £18.21 while the cheapest
# listing anyone could trade was £19.29.
TRADABLE = 1


def sync_items(conn, currency='GBP', force=False):
    """Refresh the priced-listings table. Returns a stats dict.

    The answer is the whole market: an item it leaves out has nothing listed
    now, so its row keeps no price (Asking price: none listed)."""
    now = int(time.time())
    if str(_meta_get(conn, 'items_tradable')) != str(TRADABLE):
        force = True                  # rows read under the old rule: replace them all
    blocked = _meta_get(conn, 'items_backoff_until')
    if blocked and now < int(blocked) and not force:
        return {'status': 'backoff', 'http': 429, 'written': 0, 'total': None,
                'retryInSeconds': int(blocked) - now}
    etag = None if force else _meta_get(conn, 'items_etag')
    st, data, new_etag, retry = _fetch('items', {
        'app_id': APP_ID, 'currency': currency, 'tradable': TRADABLE}, etag)
    now = int(time.time())
    if st == 304:
        _meta_set(conn, 'items_checked', now)
        conn.commit()
        return {'status': 'unchanged', 'http': 304, 'written': 0, 'total': None}
    if st != 200 or not isinstance(data, list):
        if retry:
            _meta_set(conn, 'items_backoff_until', now + retry)
            conn.commit()
        return {'status': 'failed', 'http': st, 'written': 0, 'total': None}

    fetched = len(data)
    data = _collapse_variants(data)
    # Only write rows that actually moved. On a normal day a few hundred of the
    # 22k change, so this keeps the write tiny and gives an honest "what
    # changed" number for diagnostics.
    have = {r[0]: (r[1], r[2], r[3]) for r in conn.execute(
        'SELECT market_hash, updated_at, min_price, quantity FROM skinport_items')}
    rows, seen = [], set()
    for it in data:
        name = it['market_hash_name']
        seen.add(name)
        upd = it.get('updated_at')
        if not force and have.get(name) == (upd, _num(it.get('min_price')), it.get('quantity') or 0):
            continue
        rows.append((name, it.get('currency'), _num(it.get('suggested_price')),
                     _num(it.get('min_price')), _num(it.get('max_price')),
                     _num(it.get('mean_price')), _num(it.get('median_price')),
                     it.get('quantity') or 0, it.get('item_page'),
                     it.get('created_at'), upd, it.get('_variants', 1), now))
    # 20 Nov 2026 (stage 6): committed WRITE_CHUNK rows at a time. One transaction of every changed item held
    # cs2tracker.db's write lock 11-45 s on the Pi ("database is locked" elsewhere). Each row stands alone and
    # the etag is only stored at the end, so a sync stopped half-way is simply redone.
    for i in range(0, len(rows), WRITE_CHUNK):
        if i:
            time.sleep(CHUNK_PAUSE_S)
        conn.executemany(
            'INSERT OR REPLACE INTO skinport_items (market_hash,currency,'
            'suggested_price,min_price,max_price,mean_price,median_price,'
            'quantity,item_page,created_at,updated_at,variants,fetched_at) '
            'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', rows[i:i + WRITE_CHUNK])
        conn.commit()
    gone = [(now, n) for n, h in have.items() if n not in seen and (h[1] is not None or h[2])]
    if gone:                          # left out of the whole market: none listed now
        conn.executemany('UPDATE skinport_items SET min_price=NULL, quantity=0, fetched_at=? '
                         'WHERE market_hash=?', gone)
    if str(_meta_get(conn, 'items_tradable')) != str(TRADABLE):
        _meta_set(conn, 'items_tradable', TRADABLE)
        _meta_set(conn, 'items_tradable_since', now)
    _meta_set(conn, 'items_etag', new_etag or '')
    _meta_set(conn, 'items_synced', now)
    _meta_set(conn, 'items_checked', now)
    _meta_set(conn, 'items_currency', currency)
    _meta_set(conn, 'items_backoff_until', 0)
    conn.commit()
    return {'status': 'updated', 'http': 200, 'written': len(rows),
            'total': len(data), 'fetchedRows': fetched,
            'variantsMerged': fetched - len(data)}


PERIODS = (('last_24_hours', 'v24'), ('last_7_days', 'v7'),
           ('last_30_days', 'v30'), ('last_90_days', 'v90'))


def _collapse_sales(rows):
    """Same phase-variant collapse as _collapse_variants, for sales aggregates.

    Volume sums cleanly — total units sold under one Steam name is exactly the
    sum across its phases. Prices do not: min/max take the extremes, and the
    median becomes volume-weighted, because an unweighted average of a Phase 1
    median and a Ruby median describes no trade that ever happened.
    """
    merged = {}
    for s in rows:
        name = s.get('market_hash_name')
        if not name:
            continue
        cur = merged.get(name)
        if cur is None:
            merged[name] = dict(s, _variants=1)
            continue
        cur['_variants'] += 1
        for api_key, _ in PERIODS:
            a = cur.get(api_key) or {}
            b = s.get(api_key) or {}
            av, bv = a.get('volume') or 0, b.get('volume') or 0
            out = dict(a)
            out['volume'] = av + bv
            for k, pick in (('min', min), ('max', max)):
                x, y = a.get(k), b.get(k)
                out[k] = pick(x, y) if (x is not None and y is not None) else (x if x is not None else y)
            for k in ('avg', 'median'):
                x, y = a.get(k), b.get(k)
                if x is not None and y is not None and (av + bv):
                    out[k] = (x * av + y * bv) / (av + bv)
                else:
                    out[k] = x if x is not None else y
            cur[api_key] = out
    return list(merged.values())


def sync_sales(conn, currency='GBP', force=False):
    """Refresh the 24h/7d/30d/90d sales aggregates."""
    now = int(time.time())
    blocked = _meta_get(conn, 'sales_backoff_until')
    if blocked and now < int(blocked) and not force:
        return {'status': 'backoff', 'http': 429, 'written': 0, 'total': None,
                'retryInSeconds': int(blocked) - now}
    etag = None if force else _meta_get(conn, 'sales_etag')
    st, data, new_etag, retry = _fetch('sales/history', {
        'app_id': APP_ID, 'currency': currency}, etag)
    now = int(time.time())
    if st == 304:
        _meta_set(conn, 'sales_checked', now)
        conn.commit()
        return {'status': 'unchanged', 'http': 304, 'written': 0, 'total': None}
    if st != 200 or not isinstance(data, list):
        if retry:
            _meta_set(conn, 'sales_backoff_until', now + retry)
            conn.commit()
        return {'status': 'failed', 'http': st, 'written': 0, 'total': None}

    fetched = len(data)
    data = _collapse_sales(data)

    def blk(d, key):
        b = d.get(key) or {}
        return (b.get('volume') or 0, _num(b.get('min')), _num(b.get('max')),
                _num(b.get('avg')), _num(b.get('median')))

    rows = []
    for s in data:
        name = s['market_hash_name']
        # Items that have never sold in 90 days carry no information; skipping
        # them keeps the table to what is actually tradeable.
        if not any((s.get(k) or {}).get('volume') for k, _ in PERIODS):
            continue
        rows.append((name, s.get('currency'),
                     *blk(s, 'last_24_hours'), *blk(s, 'last_7_days'),
                     *blk(s, 'last_30_days'), *blk(s, 'last_90_days'),
                     s.get('_variants', 1), now))
    for i in range(0, len(rows), WRITE_CHUNK):          # 20 Nov 2026: a commit a chunk (see skinport_items)
        if i:
            time.sleep(CHUNK_PAUSE_S)
        conn.executemany(
            'INSERT OR REPLACE INTO skinport_sales (market_hash,currency,'
            'v24_volume,v24_min,v24_max,v24_avg,v24_median,'
            'v7_volume,v7_min,v7_max,v7_avg,v7_median,'
            'v30_volume,v30_min,v30_max,v30_avg,v30_median,'
            'v90_volume,v90_min,v90_max,v90_avg,v90_median,variants,fetched_at) '
            'VALUES (' + ','.join('?' * 24) + ')', rows[i:i + WRITE_CHUNK])
        conn.commit()
    _meta_set(conn, 'sales_etag', new_etag or '')
    _meta_set(conn, 'sales_synced', now)
    _meta_set(conn, 'sales_checked', now)
    _meta_set(conn, 'sales_backoff_until', 0)
    conn.commit()
    return {'status': 'updated', 'http': 200, 'written': len(rows),
            'total': len(data), 'fetchedRows': fetched,
            'variantsMerged': fetched - len(data)}


def sync(conn, currency='GBP', min_interval_hours=12,
         sales_interval_hours=24, force=False, gap_seconds=3):
    """Sync both endpoints, respecting a minimum interval between attempts.

    Called on startup. Costs nothing when we synced recently, and only two
    cheap conditional requests when we did not but nothing changed.

    Sales history gets a longer interval than listings: 30- and 90-day
    aggregates barely move hour to hour, while live asks do. The two calls are
    also spaced apart — Skinport rate-limits per endpoint, and this app already
    has one hard lesson about bursting at a rate limit.
    """
    ensure_tables(conn)
    now = int(time.time())
    out = {'status': 'ok', 'items': None, 'sales': None}
    t0 = time.time()

    def due(key, hours):
        if force or not hours:
            return True
        last = _meta_get(conn, key)
        return not last or (now - int(last)) >= hours * 3600

    def age(key):
        last = _meta_get(conn, key)
        return f'checked {(now - int(last)) / 3600.0:.1f}h ago' if last else 'never checked'

    if due('items_checked', min_interval_hours) or str(_meta_get(conn, 'items_tradable')) != str(TRADABLE):
        out['items'] = sync_items(conn, currency, force)
    else:
        out['items'] = {'status': 'skipped', 'reason': age('items_checked'),
                        'written': 0}
    if due('sales_checked', sales_interval_hours):
        if out['items'] and out['items'].get('status') not in ('skipped',):
            time.sleep(gap_seconds)
        out['sales'] = sync_sales(conn, currency, force)
    else:
        out['sales'] = {'status': 'skipped', 'reason': age('sales_checked'),
                        'written': 0}
    if out['items']['status'] == 'skipped' and out['sales']['status'] == 'skipped':
        out['status'] = 'skipped'
    out['seconds'] = round(time.time() - t0, 1)
    return out


# ═══════════════════════════════════════════════════════
#  READ
# ═══════════════════════════════════════════════════════
def lookup(conn, names):
    """Batch lookup: {market_hash: {price/volume fields}} for the names given.

    Chunked because SQLite caps variables per statement at 999.
    """
    names = [n for n in (names or []) if n]
    if not names:
        return {}
    out = {}
    for i in range(0, len(names), 400):
        chunk = names[i:i + 400]
        q = ','.join('?' * len(chunk))
        for r in conn.execute(
                f'SELECT i.market_hash, i.currency, i.min_price, i.median_price, '
                f'i.mean_price, i.suggested_price, i.quantity, i.item_page, '
                f'i.updated_at, i.variants, s.v24_volume, s.v24_median, '
                f's.v7_volume, s.v7_median, s.v30_volume, s.v30_median, s.v90_volume '
                f'FROM skinport_items i LEFT JOIN skinport_sales s '
                f'ON s.market_hash = i.market_hash '
                f'WHERE i.market_hash IN ({q})', chunk):
            out[r['market_hash']] = {
                'currency':  r['currency'],
                'price':     r['min_price'],        # lowest live ask
                'median':    r['median_price'],
                'mean':      r['mean_price'],
                'suggested': r['suggested_price'],
                'listed':    r['quantity'] or 0,
                'url':       r['item_page'],
                'updatedAt': r['updated_at'],
                # >1 means Skinport splits this Steam name into phases whose
                # prices differ wildly. Not safely comparable across markets.
                'variants':  r['variants'] or 1,
                'vol24':     r['v24_volume'],
                'median24':  r['v24_median'],
                'vol7':      r['v7_volume'],
                'median7':   r['v7_median'],
                'vol30':     r['v30_volume'],
                'median30':  r['v30_median'],
                'vol90':     r['v90_volume'],
            }
        # sales-only rows: an item can have 90d history but no live listing
        for r in conn.execute(
                f'SELECT market_hash, currency, v24_volume, v24_median, v7_volume, '
                f'v7_median, v30_volume, v30_median, v90_volume, variants FROM skinport_sales '
                f'WHERE market_hash IN ({q})', chunk):
            if r['market_hash'] in out:
                continue
            out[r['market_hash']] = {
                'currency': r['currency'], 'price': None, 'median': None,
                'mean': None, 'suggested': None, 'listed': 0, 'url': None,
                'updatedAt': None, 'variants': r['variants'] or 1,
                'vol24': r['v24_volume'], 'median24': r['v24_median'],
                'vol7': r['v7_volume'], 'median7': r['v7_median'],
                'vol30': r['v30_volume'],
                'median30': r['v30_median'], 'vol90': r['v90_volume'],
            }
    return out


def state(conn):
    """Diagnostics: what we hold and how old it is."""
    try:
        ensure_tables(conn)
        items = conn.execute('SELECT COUNT(*) FROM skinport_items').fetchone()[0]
        listed = conn.execute(
            'SELECT COUNT(*) FROM skinport_items WHERE quantity>0').fetchone()[0]
        sales = conn.execute('SELECT COUNT(*) FROM skinport_sales').fetchone()[0]
        now = int(time.time())

        def age(key):
            v = _meta_get(conn, key)
            return round((now - int(v)) / 3600.0, 1) if v else None
        return {
            'items': items, 'listed': listed, 'sales': sales,
            'currency': _meta_get(conn, 'items_currency'),
            'itemsAgeHours': age('items_synced'),
            'salesAgeHours': age('sales_synced'),
            'checkedAgeHours': age('items_checked'),
            'brotli': bool(brotli),
        }
    except Exception as e:
        return {'error': f'{type(e).__name__}: {e}'}
