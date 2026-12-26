"""csroi.com — container ROI as a third, read-only reference source.

WHAT IT GIVES US
    409 containers (cases, capsules, collections, operations, souvenir packs)
    with, per marketplace: the container price, the key cost, unbox ROI, profit
    margin, and investing ROI over 1M / 3M / 6M / 1Y / 2Y. Plus the drop odds
    per rarity tier and the value of the contents.

    That is roadmap #7 (case & collection ROI) handed to us whole, and it also
    unblocks unboxing EV, which needs drop odds our own catalog does not carry.

PERMISSION AND ETIQUETTE
    Their robots.txt allows general agents (`User-agent: *` -> `Allow: /`) and
    signals `use=reference`. So: we consume this as reference data for one
    person's local tool, we identify ourselves honestly, we poll at most once a
    day, and we honour 304. We do NOT redistribute it — their data is never
    written into the shareable zip, the same rule Steam history follows.

COST
    Both files support If-None-Match. An unchanged day is HTTP 304, zero bytes.
    A changed day is ~242 KB on the wire for the ROI file. Every record also
    carries `UpdatedAt`, so we have a second, independent check for whether
    anything actually moved.

BOUNDARY
    Its own tables. Nothing here writes price_history, skinport_*, or anything
    the Steam or Skinport paths own. It is a reference panel, not a price feed.
"""
from __future__ import annotations

import gzip
import json
import sqlite3
import time
import urllib.error
import urllib.request

BASE = 'https://csroi.com'
ROI_PATH = '/pastData/allTrackedCases.json'

try:
    import brotli
except ImportError:
    brotli = None
try:
    import certifi
    import ssl
    _SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except Exception:
    _SSL_CTX = None

# Honest identification, with what we are and why. A site owner reading their
# logs should be able to tell exactly what this is.
UA = ('cs2tracker/1.0 (personal, non-commercial CS2 portfolio tracker; '
      'reference use; polls at most once daily; honours ETag)')

# Which marketplaces the records carry. Steam first — it is what the rest of
# this app is priced in.
SOURCES = ('Steam', 'Skinport', 'CSFloat')     # CSROI's other two sources removed 2026-10-08: no feed of ours
HORIZONS = {'1M': '1MiROI', '3M': '3MiROI', '6M': '6MiROI',
            '1Y': 'iROI', '2Y': '2YiROI'}


def ensure_tables(conn):
    c = conn.cursor()
    # The full record is kept as JSON rather than exploded into ~70 columns:
    # csroi adds marketplaces and horizons over time, and a schema migration
    # per change would be pointless churn for reference data we only read.
    c.execute('''CREATE TABLE IF NOT EXISTS csroi_containers (
        name            TEXT PRIMARY KEY,
        url_name        TEXT,
        image           TEXT,
        drop_type       TEXT,
        collection_type TEXT,
        num_listings    INTEGER,
        updated_at      INTEGER,
        payload         TEXT NOT NULL,
        fetched_at      INTEGER
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS csroi_meta (
        key TEXT PRIMARY KEY, value TEXT
    )''')
    c.execute('CREATE INDEX IF NOT EXISTS idx_csroi_type '
              'ON csroi_containers(collection_type, drop_type)')
    conn.commit()


def _meta_get(conn, key, default=None):
    r = conn.execute('SELECT value FROM csroi_meta WHERE key=?', (key,)).fetchone()
    return r[0] if r else default


def _meta_set(conn, key, value):
    conn.execute('INSERT OR REPLACE INTO csroi_meta (key,value) VALUES (?,?)',
                 (key, str(value)))


def _fetch(path, etag=None, timeout=90):
    """GET with a conditional request. Never raises.

    Returns (status, data_or_None, new_etag). 304 means our copy is current and
    the caller should do nothing at all.
    """
    url = BASE + path
    headers = {'User-Agent': UA, 'Accept': 'application/json',
               'Accept-Encoding': 'br, gzip' if brotli else 'gzip'}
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
                    print('[CSROI] brotli response but brotli not installed')
                    return 0, None, etag
                raw = brotli.decompress(raw)
            elif enc == 'gzip':
                raw = gzip.decompress(raw)
            return 200, json.loads(raw.decode('utf-8')), r.headers.get('ETag') or etag
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return 304, None, etag
        print(f'[CSROI] HTTP {e.code} on {path}')
        return e.code, None, etag
    except Exception as e:
        print(f'[CSROI] {type(e).__name__} on {path}: {e}')
        return 0, None, etag


def sync(conn, min_interval_hours=24, force=False):
    """Refresh the ROI table. Returns a stats dict.

    Two independent freshness checks: the HTTP ETag, and `UpdatedAt` inside the
    records. Either one saying "nothing changed" means we write nothing.
    """
    ensure_tables(conn)
    now = int(time.time())
    if not force and min_interval_hours:
        last = _meta_get(conn, 'checked')
        if last and (now - int(last)) < min_interval_hours * 3600:
            return {'status': 'skipped',
                    'reason': f'checked {(now - int(last)) / 3600:.1f}h ago'}

    etag = None if force else _meta_get(conn, 'etag')
    st, data, new_etag = _fetch(ROI_PATH, etag)
    if st == 304:
        _meta_set(conn, 'checked', now)
        conn.commit()
        return {'status': 'unchanged', 'http': 304, 'written': 0}
    if st != 200 or not isinstance(data, list):
        return {'status': 'failed', 'http': st, 'written': 0}

    # Second check: the data's own timestamp. If it has not moved, the bytes
    # may differ (ordering, formatting) but the content has not.
    newest = max((r.get('UpdatedAt') or 0) for r in data) if data else 0
    prev_newest = int(_meta_get(conn, 'data_updated_at') or 0)
    if not force and newest and newest == prev_newest:
        _meta_set(conn, 'etag', new_etag or '')
        _meta_set(conn, 'checked', now)
        conn.commit()
        return {'status': 'unchanged', 'http': 200, 'written': 0,
                'reason': 'UpdatedAt has not moved'}

    rows = []
    for rec in data:
        name = rec.get('Name')
        if not name:
            continue
        rows.append((name, rec.get('UrlName'), rec.get('Image'),
                     rec.get('DropType'), rec.get('CollectionType'),
                     rec.get('NumListings') or 0, rec.get('UpdatedAt') or 0,
                     json.dumps(rec, separators=(',', ':')), now))
    if rows:
        conn.executemany(
            'INSERT OR REPLACE INTO csroi_containers '
            '(name,url_name,image,drop_type,collection_type,num_listings,'
            ' updated_at,payload,fetched_at) VALUES (?,?,?,?,?,?,?,?,?)', rows)
    # Each fetch is a COMPLETE dump, so anything we hold that is no longer in it
    # has been retired upstream. INSERT OR REPLACE alone never removes those, and
    # a container that no longer exists would sit in the tab indefinitely.
    live = {rec['Name'] for rec in data if rec.get('Name')}
    stale = [r[0] for r in conn.execute('SELECT name FROM csroi_containers')
             if r[0] not in live]
    if stale:
        conn.executemany('DELETE FROM csroi_containers WHERE name = ?',
                         [(n,) for n in stale])
    _meta_set(conn, 'etag', new_etag or '')
    _meta_set(conn, 'checked', now)
    _meta_set(conn, 'synced', now)
    _meta_set(conn, 'data_updated_at', newest)
    conn.commit()
    return {'status': 'updated', 'http': 200, 'written': len(rows),
            'removed': len(stale), 'total': len(data), 'dataUpdatedAt': newest}


def _pct(v):
    """ROI and Profit arrive as FRACTIONS (0.7222 = 72.22%), but the investing
    figures arrive already as percentages (20.27 = 20.27%). Verified against
    the site's own cards. Mixing them up shows 0.72% where 72% belongs."""
    return None if v is None else round(v * 100.0, 2)


def _num(v):
    return None if v is None else round(float(v), 2)


def containers(conn, source='Steam', horizon='1Y', kind=None, drop=None,
               sort='roi', limit=60, search=None):
    """Rows shaped for the card grid.

    `source` picks the marketplace the figures are read from; `horizon` picks
    which investing-ROI window to show. Both mirror the controls on the site.
    """
    ensure_tables(conn)
    if source not in SOURCES:
        source = 'Steam'
    hkey = HORIZONS.get(horizon, 'iROI')

    q = 'SELECT payload FROM csroi_containers'
    where, args = [], []
    if kind:
        where.append('collection_type = ?')
        args.append(kind)
    if drop:
        where.append('drop_type = ?')
        args.append(drop)
    # NOTE: no LIKE here. A substring test cannot find "riptide sticker" in
    # "Operation Riptide Sticker Collection" once the user's word order differs,
    # and it fails outright on names carrying punctuation. Filtered in Python
    # below with the same matcher every other search box uses.
    if where:
        q += ' WHERE ' + ' AND '.join(where)
    rows = [json.loads(r[0]) for r in conn.execute(q, args)]
    if search:
        try:
            import server as _srv
            rows = [r for r in rows if _srv.name_matches(search, r.get('Name', ''))]
        except Exception:
            sl = search.lower()
            rows = [r for r in rows if sl in (r.get('Name', '') or '').lower()]

    out = []
    for rec in rows:
        price = _num(rec.get(f'CollectionPrice{source}'))
        if price is None:
            continue
        # 82 of the 409 rows cannot be bought at all: collections (a grouping,
        # not a box — $0.01 placeholder price, which turned unbox ROI into
        # 509,219% on The Assault Collection), past-operation rewards, and
        # armory items. With no listing there is no purchase to make, so their
        # ROI is arithmetic, not an opportunity.
        #
        # The rows are KEPT — the figures and content values are real reference
        # data — but flagged and ranked last so they cannot pose as the best
        # return on the board. The top buyable container sits near 122%, which
        # is the number that means something.
        no_container = not (rec.get('NumListings') or 0)
        out.append({
            'noContainer': no_container,
            'name': rec.get('Name'),
            'urlName': rec.get('UrlName'),
            'image': rec.get('Image'),
            'dropType': rec.get('DropType'),
            'kind': rec.get('CollectionType'),
            'listings': rec.get('NumListings') or 0,
            'price': price,
            'keyCost': _num(rec.get(f'KeyCost{source}')) or 0,
            # fractions -> percent
            'unboxRoi': _pct(rec.get(f'{source}ROI')),
            'profit': _pct(rec.get(f'Profit{source}')),
            # already percent
            'investRoi': _num(rec.get(f'{source}{hkey}')),
            'horizon': horizon,
            'source': source,
            'updatedAt': rec.get('UpdatedAt'),
        })

    # Rows with no purchasable container sort last on the money measures —
    # their percentages are artefacts of a placeholder price, not returns.
    keyf = {'roi': lambda x: (x['noContainer'], -(x['unboxRoi'] if x['unboxRoi'] is not None else -1e9)),
            'invest': lambda x: (False, -(x['investRoi'] if x['investRoi'] is not None else -1e9)),
            'profit': lambda x: (x['noContainer'], -(x['profit'] if x['profit'] is not None else -1e9)),
            'price': lambda x: (False, -(x['price'] or 0)),
            'listings': lambda x: (False, -(x['listings'] or 0)),
            'name': lambda x: (False, (x['name'] or '').lower())}.get(sort, None)
    if keyf:
        out.sort(key=keyf)
    for i, r in enumerate(out, 1):
        r['rank'] = i
    return out[:limit]


def kinds(conn):
    """The filter chips: which container types exist, and how many of each."""
    ensure_tables(conn)
    return [{'kind': r[0], 'count': r[1]} for r in conn.execute(
        'SELECT collection_type, COUNT(*) FROM csroi_containers '
        "WHERE collection_type <> '' GROUP BY collection_type ORDER BY 2 DESC")]


def detail(conn, name):
    """One container in full, including drop odds and per-rarity values —
    everything needed to compute unboxing expected value."""
    ensure_tables(conn)
    r = conn.execute('SELECT payload FROM csroi_containers WHERE name=?',
                     (name,)).fetchone()
    return json.loads(r[0]) if r else None


def state(conn):
    """Diagnostics: what we hold and how old it is."""
    try:
        ensure_tables(conn)
        n = conn.execute('SELECT COUNT(*) FROM csroi_containers').fetchone()[0]
        now = int(time.time())

        def age(key):
            v = _meta_get(conn, key)
            return round((now - int(v)) / 3600.0, 1) if v else None
        du = _meta_get(conn, 'data_updated_at')
        return {
            'containers': n,
            'syncedAgeHours': age('synced'),
            'checkedAgeHours': age('checked'),
            'sourceUpdatedAgeHours': (round((now - int(du)) / 3600.0, 1)
                                      if du and int(du) else None),
            'brotli': bool(brotli),
        }
    except Exception as e:
        return {'error': f'{type(e).__name__}: {e}'}
