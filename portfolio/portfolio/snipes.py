"""portfolio/snipes.py -- Snipes: the listings you are waiting for (full build,
Step 7, 19 Oct 2026).

A Snipe target is one item with what you want of it: a float range, pattern
seeds (or Pattern Archive tiers, or Doppler phases), a price range and a
"good buy" price. A background job reads the marketplaces that list floats
and patterns per listing, keeps what matches (snipe_hits, 30 days), and a new
listing at or below your good-buy price becomes an alert (portfolio/alerts.py)
with "Open listing".

Documented per-listing data, and only that (the manifests' `listings`
capability): CSFloat /api/v1/listings by market_hash_name, buy now, lowest
price first, with its float window (min_float / max_float). Seeds, phases and
prices are matched here, from each listing's own fields: CSFloat's docs as
recorded on 2 Oct give no seed or price filter, so nothing is guessed.
DMarket's published API has no per-listing endpoint and Waxpeer's docs
couldn't be read (19 Oct): not searched. Skinport and Steam show only the
lowest price for the name, from prices already stored (no request).

Speed: pages read the DB only. Every minute the job starts one batch in its
own thread (the scheduler never waits): the most overdue targets, one request
per CSFloat window (1 per 10 s), at most BATCH, and only while Snipes have
used less than SHARE of what that window allows in an hour (CSFloat: 180 of
360), so held-item price reads keep the rest. About 3 checks a minute in all:
every 10 minutes holds for about 30 targets, and the tab says when it can't.
"""
import json
import math
import threading
import time

from core import clock, db, fx, ratelimit, redact, scheduler

MARKETS = ('csfloat',)                 # per-listing float and pattern, documented
NAME_ONLY = ('skinport', 'steam')      # lowest for the name, from stored prices
EVERY_MIN_DEFAULT, EVERY_MIN_RANGE = 10, (5, 60)
SETTING_EVERY = 'snipes.every_min'
KEEP_HITS_S = 30 * 86400
MAX_TARGETS = 100
BATCH = 5                              # checks a minute at most: one batch, one per CSFloat window
GAP_S = 10.5                           # CSFloat's own window is 1 request per 10 s
SHARE = 0.5                            # of what a marketplace's window allows in an hour
_BATCH_LOCK = threading.Lock()
LISTING_URL = {'csfloat': 'https://csfloat.com/item/{id}'}


def _now():
    return int(clock.now())


# ── targets ──────────────────────────────────────────────────────────────

def _f(v, lo=None, hi=None):
    if v in (None, ''):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f'{v!r} is not a number')
    if x != x or (lo is not None and x < lo) or (hi is not None and x > hi):
        raise ValueError(f'{v} is out of range')
    return x


def _ints(v, lo, hi, most=1001):
    if v in (None, ''):
        return []
    if not isinstance(v, list):
        raise ValueError('a list is needed')
    out = sorted({int(x) for x in v})
    if out and (out[0] < lo or out[-1] > hi):
        raise ValueError(f'patterns go from {lo} to {hi}')
    return out[:most]


def _clean(j, old=None):
    """A target from the page, checked. -> the columns to store."""
    old = old or {}
    name = str(j.get('name', old.get('name')) or '').strip()
    if not name or len(name) > 200:
        raise ValueError('Pick an item.')
    fmin = _f(j.get('float_min', old.get('float_min')), 0, 1)
    fmax = _f(j.get('float_max', old.get('float_max')), 0, 1)
    if fmin is not None and fmax is not None and fmin > fmax:
        raise ValueError('The float range is upside down.')
    pmin = _f(j.get('price_min', old.get('price_min')), 0, 10_000_000)
    pmax = _f(j.get('price_max', old.get('price_max')), 0, 10_000_000)
    if pmin is not None and pmax is not None and pmin > pmax:
        raise ValueError('The price range is upside down.')
    good = _f(j.get('good_price', old.get('good_price')), 0, 10_000_000)
    seeds = _ints(j.get('seeds', json.loads(old.get('seeds') or '[]')), 0, 1000)
    tiers = [str(t)[:120] for t in (j.get('tiers', json.loads(old.get('tiers') or '[]')) or [])][:40]
    phases = [str(p)[:40] for p in (j.get('phases', json.loads(old.get('phases') or '[]')) or [])][:12]
    markets = [m for m in (j.get('markets', json.loads(old.get('markets') or '["csfloat"]')) or []) if m in MARKETS]
    every = int(_f(j.get('every_min', old.get('every_min') or every_min()), *EVERY_MIN_RANGE))
    di = j.get('def_index', old.get('def_index'))
    pi = j.get('paint_index', old.get('paint_index'))
    return {'name': name, 'def_index': int(di) if str(di or '').isdigit() else None,
            'paint_index': int(pi) if str(pi or '').isdigit() else None,
            'float_min': fmin, 'float_max': fmax, 'seeds': json.dumps(seeds), 'tiers': json.dumps(tiers),
            'phases': json.dumps(phases), 'price_min': pmin, 'price_max': pmax, 'good_price': good,
            'currency': str(j.get('currency', old.get('currency')) or _home()).upper()[:3],
            'markets': json.dumps(markets or list(MARKETS)), 'every_min': every}


def _home():
    from portfolio import pricing
    return pricing.currency()


def every_min():
    try:
        v = int(db.get_setting(SETTING_EVERY) or EVERY_MIN_DEFAULT)
    except ValueError:
        v = EVERY_MIN_DEFAULT
    return max(EVERY_MIN_RANGE[0], min(EVERY_MIN_RANGE[1], v))


def set_every_min(v):
    v = int(_f(v, *EVERY_MIN_RANGE))
    db.set_setting(SETTING_EVERY, v)
    return v


def _row(r):
    d = dict(r)
    for k in ('seeds', 'tiers', 'phases', 'markets'):
        d[k] = json.loads(d[k] or '[]')
    d['paused'] = bool(d['paused'])
    return d


def create(j):
    cols = _clean(j)
    now = _now()
    conn = db.connect()
    try:
        n = conn.execute('SELECT COUNT(*) FROM snipe_targets WHERE deleted_at IS NULL').fetchone()[0]
        if n >= MAX_TARGETS:
            raise ValueError(f'At most {MAX_TARGETS} Snipes.')
        pos = conn.execute('SELECT COALESCE(MAX(position), 0) + 1 FROM snipe_targets').fetchone()[0]
        with conn:
            tid = conn.execute('INSERT INTO snipe_targets (%s, position, created_at, updated_at) VALUES (%s,?,?,?)'
                               % (', '.join(cols), ','.join('?' * len(cols))), (*cols.values(), pos, now, now)).lastrowid
    finally:
        conn.close()
    return get(tid)


def get(tid):
    conn = db.connect()
    try:
        r = conn.execute('SELECT * FROM snipe_targets WHERE id=?', (int(tid),)).fetchone()
        return _row(r) if r else None
    finally:
        conn.close()


def update(tid, j):
    old = get(tid)
    if not old or old['deleted_at']:
        raise ValueError('That Snipe is gone.')
    raw = {**old, **{k: json.dumps(old[k]) for k in ('seeds', 'tiers', 'phases', 'markets')}}
    cols = _clean(j, raw)
    conn = db.connect()
    try:
        with conn:
            conn.execute('UPDATE snipe_targets SET %s, updated_at=?, checked_at=NULL WHERE id=?'
                         % ', '.join(f'{k}=?' for k in cols), (*cols.values(), _now(), int(tid)))
            # the hits were for the old wishes: they are worked out again at the next check
            conn.execute('DELETE FROM snipe_hits WHERE target_id=?', (int(tid),))
    finally:
        conn.close()
    return get(tid)


def act(tid, action):
    """pause / resume / delete / undelete / up / down. -> the target."""
    t = get(tid)
    if not t:
        raise ValueError('That Snipe was not found.')
    now = _now()
    conn = db.connect()
    try:
        with conn:
            if action in ('pause', 'resume'):
                conn.execute('UPDATE snipe_targets SET paused=?, updated_at=? WHERE id=?',
                             (1 if action == 'pause' else 0, now, t['id']))
            elif action == 'delete':
                conn.execute('UPDATE snipe_targets SET deleted_at=?, updated_at=? WHERE id=?', (now, now, t['id']))
            elif action == 'undelete':
                conn.execute('UPDATE snipe_targets SET deleted_at=NULL, updated_at=? WHERE id=?', (now, t['id']))
            elif action in ('up', 'down'):
                rows = [r['id'] for r in conn.execute(
                    'SELECT id FROM snipe_targets WHERE deleted_at IS NULL ORDER BY position, id')]
                i = rows.index(t['id']) if t['id'] in rows else -1
                j = i - 1 if action == 'up' else i + 1
                if i >= 0 and 0 <= j < len(rows):
                    rows[i], rows[j] = rows[j], rows[i]
                    for pos, rid in enumerate(rows, 1):
                        conn.execute('UPDATE snipe_targets SET position=? WHERE id=?', (pos, rid))
            else:
                raise ValueError(f'Unknown action {action!r}.')
    finally:
        conn.close()
    return get(tid)


# ── matching a listing ───────────────────────────────────────────────────

def phase_of(def_index, paint_index, archive):
    """A Doppler / Gamma Doppler phase is its own paint index: the Pattern
    Archive's doppler entries name it ("Phase 2", "Ruby"...). -> name or None."""
    for e in archive.get((def_index, paint_index), []):
        if e.get('phase'):
            return e['phase']
    return None


def _tier_of(target, seed, archive, key=None):
    """The Pattern Archive tier a seed is in for this skin (the listing's own
    def/paint index when known: a Doppler phase has its own) -> (rank, label) or None."""
    for e in archive.get(key or (target.get('def_index'), target.get('paint_index')), []):
        for t in e.get('tiers') or []:
            if seed in (t.get('seeds') or []):
                return t.get('rank'), t.get('label')
    return None


def _wanted_seeds(target, archive):
    """The seeds a target asks for: typed ones plus every seed of its chosen tiers."""
    seeds = set(target['seeds'])
    if target['tiers']:
        for e in archive.get((target.get('def_index'), target.get('paint_index')), []):
            for t in e.get('tiers') or []:
                if t.get('label') in target['tiers'] or str(t.get('rank')) in target['tiers']:
                    seeds.update(t.get('seeds') or [])
    return seeds


def matches(target, listing, archive, rate=1.0):
    """Does one listing (normalised: price in its currency, float, paint_seed,
    phase) fit the target? -> (ok, price in the target's currency, tier)"""
    price = None if listing.get('price') is None else round(listing['price'] * rate, 2)
    fl, seed = listing.get('float'), listing.get('paint_seed')
    phase = listing.get('phase') or phase_of(listing.get('def_index'), listing.get('paint_index'), archive)
    if target['float_min'] is not None and (fl is None or fl < target['float_min']):
        return False, price, None
    if target['float_max'] is not None and (fl is None or fl > target['float_max']):
        return False, price, None
    want = _wanted_seeds(target, archive)
    if want and seed not in want:
        return False, price, None
    if target['phases'] and phase not in target['phases']:
        return False, price, None
    if price is None:
        return False, price, None
    if target['price_min'] is not None and price < target['price_min']:
        return False, price, None
    if target['price_max'] is not None and price > target['price_max']:
        return False, price, None
    key = (listing.get('def_index'), listing.get('paint_index')) if listing.get('paint_index') is not None else None
    tier = _tier_of(target, seed, archive, key) if seed is not None else None
    return True, price, tier


_ARCHIVE = {'by': None}


def archive_index():
    """{(def_index, paint_index): [entries]} from data/archive/archive.json (read once)."""
    if _ARCHIVE['by'] is None:
        import os
        from core import config
        by = {}
        path = os.path.join(os.path.dirname(config.ROOT), 'data', 'archive', 'archive.json')
        try:
            with open(path, encoding='utf-8') as f:
                a = json.load(f)
            for fam in a.get('families') or []:
                for e in fam.get('entries') or []:
                    by.setdefault((e.get('def_index'), e.get('paint_index')), []).append(e)
        except (OSError, ValueError):
            pass
        _ARCHIVE['by'] = by
    return _ARCHIVE['by']


# ── the marketplaces ─────────────────────────────────────────────────────

def _price_window(target):
    """CSFloat's documented min_price / max_price (US cents), from the target's
    price range at the stored rate, 2% wider each way for the rate's drift; the
    exact range is still matched here. No stored rate: no price filter."""
    lo, hi, cur = target['price_min'], target['price_max'], (target['currency'] or 'USD').upper()
    if lo is None and hi is None:
        return {}
    r = 1.0 if cur == 'USD' else (fx.rate('USD', cur) or {}).get('rate')
    if not r:
        return {}
    out = {}
    if lo:
        out['min_price'] = int(math.floor(lo / r * 100 * 0.98))
    if hi is not None:
        out['max_price'] = int(math.ceil(hi / r * 100 * 1.02))
    return out


def _csfloat_listings(target):
    """One documented request: CSFloat's buy-now listings for the name, lowest
    price first, inside the target's float window. -> (listings, error)"""
    from marketplaces import client, keys
    key = keys.get('csfloat')
    if not key:
        return None, 'Add your CSFloat key in Settings to search CSFloat.'
    extra = {'min_float': None if target['float_min'] is None else round(target['float_min'], 6),
             'max_float': None if target['float_max'] is None else round(target['float_max'], 6),
             **_price_window(target)}
    r = client.fetch('csfloat', 'listings', key=key, name=target['name'], extra=extra)
    if not r['ok']:
        return None, r.get('message') or r.get('code')
    out = []
    rows = r['data'].get('data') if isinstance(r['data'], dict) else r['data']
    for x in rows if isinstance(rows, list) else []:
        it = x.get('item') if isinstance(x, dict) else None
        if not isinstance(it, dict) or x.get('id') is None:
            continue
        try:
            price = int(x.get('price')) / 100.0          # US cents (CSFloat's docs)
        except (TypeError, ValueError):
            continue
        fl = it.get('float_value')
        out.append({'id': str(x['id']), 'price': price, 'currency': 'USD',
                    'float': float(fl) if isinstance(fl, (int, float)) else None,
                    'paint_seed': it.get('paint_seed') if isinstance(it.get('paint_seed'), int) else None,
                    'phase': it.get('phase') if isinstance(it.get('phase'), str) else None,
                    'def_index': it.get('def_index') if isinstance(it.get('def_index'), int) else None,
                    'paint_index': it.get('paint_index') if isinstance(it.get('paint_index'), int) else None,
                    'name': it.get('market_hash_name')})
    return out, None


FETCH = {'csfloat': _csfloat_listings}


def _room(market, now=None):
    """May a Snipe request go to this marketplace now? Only while its window
    is free, and Snipes take at most SHARE of what the window allows in an
    hour (one check = one request), so held-item price reads keep the rest."""
    from core import http
    if http.admit(market, 'listings', budgeted=False):
        return False
    st = ratelimit.status(market)
    if not st:
        return True
    now = int(now or _now())
    conn = db.connect()
    try:                           # this clock hour's listings requests (core/request_log.py): Snipes' alone
        used = conn.execute("SELECT COALESCE(SUM(sent), 0) FROM request_log WHERE source=? AND family='listings' "
                            'AND hour_ts=?', (market, now - now % 3600)).fetchone()[0]
    finally:
        conn.close()
    return used < st['requests'] * 3600.0 / st['per_s'] * SHARE


def check(target, now=None):
    """Read one target on each of its marketplaces and store the matches.
    -> {market: {listings, hits, good_new, error?}}"""
    now = int(now or _now())
    archive = archive_index()
    out = {}
    for m in target['markets']:
        if m not in FETCH:
            continue
        if not _room(m):
            out[m] = {'held': True}
            continue
        listings, err = FETCH[m](target)
        if err:
            out[m] = {'error': err}
            continue
        for lst in listings:            # a Doppler's phase is its own paint index
            lst['phase'] = lst.get('phase') or phase_of(lst.get('def_index'), lst.get('paint_index'), archive)
        r = None
        if listings and listings[0]['currency'] != target['currency']:
            r = fx.rate(listings[0]['currency'], target['currency'])
            if r is None:
                fx.ensure({listings[0]['currency']}, target['currency'])
                r = fx.rate(listings[0]['currency'], target['currency'])
        rate = r['rate'] if r else 1.0
        if listings and listings[0]['currency'] != target['currency'] and not r:
            out[m] = {'error': f"No {listings[0]['currency']}→{target['currency']} rate stored yet."}
            continue
        hits, fresh = [], []
        conn = db.connect()
        try:
            with conn:
                for lst in listings:
                    ok, price, tier = matches(target, lst, archive, rate)
                    if not ok:
                        continue
                    good = target['good_price'] is not None and price <= target['good_price']
                    url = LISTING_URL[m].format(id=lst['id'])
                    cur = conn.execute('INSERT INTO snipe_hits (target_id, market, listing_id, name, price, currency, '
                                       'float, paint_seed, phase, tier, url, good, first_seen_at, last_seen_at) '
                                       'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(target_id, market, listing_id) '
                                       'DO UPDATE SET price=excluded.price, good=excluded.good, last_seen_at=excluded.last_seen_at',
                                       (target['id'], m, lst['id'], lst['name'] or target['name'], price, target['currency'],
                                        lst['float'], lst['paint_seed'], lst['phase'],
                                        json.dumps(tier) if tier else None, url, int(good), now, now))
                    hits.append(lst['id'])
                    if good:
                        fresh.append((lst, price, tier, url))
                conn.execute('UPDATE snipe_targets SET checked_at=? WHERE id=?', (now, target['id']))
                conn.execute('DELETE FROM snipe_hits WHERE last_seen_at < ?', (now - KEEP_HITS_S,))
                # a listing gone from this read (sold or withdrawn) is no longer live
                conn.execute('UPDATE snipe_hits SET good=0 WHERE target_id=? AND market=? AND last_seen_at < ?',
                             (target['id'], m, now))
        finally:
            conn.close()
        new_alerts = 0
        from marketplaces import registry
        from portfolio import alerts, pricing
        title = registry.title(m)
        for lst, price, tier, url in fresh:
            fl = f"float {lst['float']:.6f}" if lst['float'] is not None else None
            body = ' · '.join(x for x in (f"{title} {pricing.money(price, target['currency'])}", fl,
                                          f"pattern {lst['paint_seed']}" if lst['paint_seed'] is not None else None,
                                          tier[1] if tier else None, lst['phase']) if x)
            if alerts.add('snipe', f"{target['id']}:{m}:{lst['id']}", f"Good buy: {target['name']}", body, url,
                          f'Open listing on {title}'):
                new_alerts += 1
        out[m] = {'listings': len(listings), 'hits': len(hits), 'good_new': new_alerts}
    return out


def due(now=None):
    now = int(now or _now())
    conn = db.connect()
    try:
        rows = [_row(r) for r in conn.execute(
            'SELECT * FROM snipe_targets WHERE deleted_at IS NULL AND paused=0 ORDER BY COALESCE(checked_at, 0), position')]
    finally:
        conn.close()
    return [t for t in rows if (t['checked_at'] or 0) + t['every_min'] * 60 <= now]


def _sleep(seconds):
    time.sleep(seconds)


def run_batch(now=None, most=BATCH):
    """The most overdue targets, one per CSFloat window, at most `most`; stops
    as soon as a marketplace says wait (its window, or Snipes' hourly share).
    -> {target id: check()'s result}"""
    out = {}
    for i, t in enumerate(due(now)[:most]):
        if i:
            _sleep(GAP_S)
        try:
            out[t['id']] = check(t, now)
        except Exception as e:
            redact.log('SNIPES', f'check {t["id"]} failed: {type(e).__name__}')
            out[t['id']] = {'error': type(e).__name__}
            continue
        if any(v.get('held') for v in out[t['id']].values()):
            break
    return out


def job(now=None):
    """Every minute: one batch in its own thread, unless the last is still going."""
    if not _BATCH_LOCK.acquire(blocking=False):
        return {'busy': True}

    def run():
        try:
            run_batch(now)
        finally:
            _BATCH_LOCK.release()
    threading.Thread(target=run, name='snipes-batch', daemon=True).start()
    return {'started': True}


def per_minute():
    """How many checks a minute Snipes can make: the batch, or their share of
    CSFloat's window, whichever is less."""
    st = ratelimit.status('csfloat')
    share = st['requests'] * 3600.0 / st['per_s'] * SHARE / 60 if st else BATCH
    return max(1, min(BATCH, int(share)))


scheduler.register('snipes.check', 60, job)


# ── the dashboard (DB only) ──────────────────────────────────────────────

def view():
    """Every target with its best live listing per marketplace and the lowest
    stored price for the name elsewhere. Reads only."""
    conn = db.connect()
    try:
        targets = [_row(r) for r in conn.execute(
            'SELECT * FROM snipe_targets WHERE deleted_at IS NULL ORDER BY position, id')]
        deleted = [_row(r) for r in conn.execute(
            'SELECT * FROM snipe_targets WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC LIMIT 5')]
        best = {}
        for r in conn.execute('SELECT h.* FROM snipe_hits h JOIN (SELECT target_id, market, MIN(price) AS p FROM snipe_hits '
                              'WHERE last_seen_at >= (SELECT COALESCE(checked_at, 0) FROM snipe_targets t WHERE t.id=target_id) '
                              'GROUP BY target_id, market) b ON b.target_id=h.target_id AND b.market=h.market AND b.p=h.price'):
            d = dict(r)
            d['tier'] = json.loads(d['tier']) if d['tier'] else None
            best.setdefault(d['target_id'], {}).setdefault(d['market'], d)
        counts = {r[0]: r[1] for r in conn.execute(
            'SELECT target_id, COUNT(*) FROM snipe_hits WHERE good=1 GROUP BY target_id')}
    finally:
        conn.close()
    lowest = _lowest([t['name'] for t in targets])
    from marketplaces import keys
    from steam import icons
    for t in targets:
        t['best'] = best.get(t['id'], {})
        t['good_now'] = counts.get(t['id'], 0)
        t['lowest'] = lowest.get(t['name'], {})
        t['icon'] = icons.shown(icons.get(t['name']))
    live = sum(1 for t in targets if not t['paused'])
    return {'targets': targets, 'deleted': deleted, 'every_min': every_min(), 'markets': list(MARKETS),
            # CSFloat's own limit and Snipes' share of it: about per_minute() checks a minute in all
            'pace_min': max(every_min(), math.ceil(live / per_minute())),
            'name_only': list(NAME_ONLY), 'good_total': sum(t['good_now'] for t in targets),
            'has_key': {m: bool(keys.get(m)) for m in MARKETS}}


def context(name):
    """The editor: today's lowest stored price per marketplace for a name,
    and its picture when one is kept. Reads only."""
    from steam import icons
    return {'lowest': _lowest([name]).get(name, {}), 'icon': icons.shown(icons.get(name))}


def inspect(link):
    """An inspect link -> {name, def_index, paint_index, float, paint_seed},
    read through CS2's Game Coordinator by the Storage Units helper (one
    account signed in for Storage Units; CS2 closed on that account)."""
    import re
    from steam import auth, item_schema, storage_read
    link = str(link or '').strip()
    if not re.match(r'^steam://rungame/730/\d+/[+ ]csgo_econ_action_preview(%20| )([SM]\d+A\d+D\d+|[0-9A-Fa-f]{20,})$', link):
        raise ValueError("That isn't a CS2 inspect link (steam://rungame/730/…csgo_econ_action_preview…).")
    signed = [sid for sid, c in auth.client_signed_in().items() if not c.get('needs_signin')]
    if not signed:
        raise ValueError('Reading an inspect link needs one account signed in for Storage Units (Settings).')
    ok, code = storage_read.available()
    if not ok:
        raise ValueError(storage_read.MESSAGES[code])
    if not storage_read._LOCK.acquire(blocking=False):      # one sign-in to CS2 at a time
        raise ValueError(storage_read.MESSAGES['busy'])
    try:
        res = storage_read.run_helper(signed[0], mode='inspect', link=link, timeout=90)
    finally:
        storage_read._LOCK.release()
    it = res.get('inspect')
    if not res.get('ok') or not it:
        raise ValueError(res.get('message') or "CS2's Game Coordinator didn't answer for that link.")
    item = {'def_index': it.get('defindex'), 'paint_index': it.get('paintindex'), 'paint_wear': it.get('paintwear'),
            'paint_seed': it.get('paintseed'), 'quality': it.get('quality'), 'kill_eater_value': it.get('killeatervalue')}
    table, err = item_schema.ensure_for([item])
    name, why = item_schema.name(item, table) if table else (None, err)
    if not name:
        raise ValueError(f"The item couldn't be named ({why}).")
    return {'name': name, 'def_index': item['def_index'], 'paint_index': item['paint_index'],
            'float': item['paint_wear'], 'paint_seed': item['paint_seed']}


def _lowest(names):
    """{name: {market: {price, currency, label, age_h, listed, stale, url}}}:
    each ticked marketplace's Asking price (marketplaces/asking.py, in GBP),
    no request. None listed is left out; a sold price is never shown here
    (24 Oct 2026: it was, under the lowest-ask label, when nothing was listed)."""
    if not names:
        return {}
    try:
        from marketplaces import asking
        rows = asking.rows(names)
    except Exception:
        return {}
    now = _now()
    out = {}
    for n, rs in (rows or {}).items():
        for r in rs or []:
            if r.get('none_listed') or r.get('asking') is None:
                continue
            age = (now - r['asking_ts']) if r.get('asking_ts') else None
            out.setdefault(n, {})[r.get('id')] = {'price': r['asking'], 'currency': 'GBP', 'label': r.get('label'),
                                                  'kind': 'lowest ask', 'listed': r.get('listed'),
                                                  'age_h': round(age / 3600.0, 1) if age is not None else None,
                                                  'stale': age is None or age > r['fresh_s'],
                                                  'url': r.get('url') or None}
    return out
