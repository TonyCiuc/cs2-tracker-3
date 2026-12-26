"""portfolio/item_reads.py -- the per-item marketplace reads (v1.2 steps 5 and 5b).

Some documented endpoints answer for ONE item a request, so they can't be
part of "Update prices" (a bulk read): a manifest capability marked
`per_item: true` with "{name}" in its params is read here instead, a few
held items at a time, by the scheduler ('prices.items', every 10 minutes):

  csfloat.prices          GET /api/v1/listings  -> the lowest buy-now ask
  dmarket.sales_history   GET /trade-aggregator/v1/last-sales -> one row a day
  steamapis.sales_history GET /v2/price-history (Buff163) -> its own chart line

Each held item at most every `every_s` (the manifest), the least recently
read first, per_tick() an item source a tick (PER_TICK to MAX_PER_TICK), with the source's own
window between two reads (registry.window: a pause, never a burst). Only
with that marketplace's own saved key: no key, nothing is sent (SteamApis is
off unless a key is pasted). A refusal or a wait stops that source's tick;
core/http.py's waits and windows still apply.

NOTHING DROPPED (the owner's rule): a row the app can't read (no date, a price
that isn't a number) is kept in the source's `unreadable` list, with why,
and shown as its problem; it is never silently skipped.
"""
import json
import math
import threading
import time

from core import clock, db, flight, http, ratelimit, scheduler
from marketplaces import client, keys, registry
from portfolio import price_history

PER_TICK = 3                # at least this many an item source a tick
MAX_PER_TICK = 15           # 3 Nov 2026: and at most this many (CSFloat: 15 x 10 s = 90 an hour of our own 360)
TICK_S = 600
STATE_KEY = 'prices.items.{src}.{cap}'       # {read: {name: ts}, unreadable: [...]}


def _sleep(seconds):
    time.sleep(seconds)


def caps():
    """[(source, cap_name, cap)] of every per-item capability that stores
    something (a mapping or a daily). 30 Oct 2026: listings capabilities
    (CSFloat's for Snipes, DMarket's and Waxpeer's for Floats) are read only
    when asked; read here they cost requests and kept nothing."""
    out = []
    for m in registry.load_all().values():
        for name, cap in (m.get('capabilities') or {}).items():
            if isinstance(cap, dict) and cap.get('per_item') and (cap.get('mapping') or cap.get('daily')):
                out.append((m['id'], name, cap))
    return out


def _held():
    conn = db.connect()
    try:
        return sorted({r[0] for r in conn.execute('SELECT DISTINCT market_hash_name FROM holdings WHERE quantity>0')
                       if r[0]})
    finally:
        conn.close()


def state(src, cap):
    raw = db.get_setting(STATE_KEY.format(src=src, cap=cap))
    try:
        s = json.loads(raw) if raw else {}
    except ValueError:
        s = {}
    return {'read': s.get('read') or {}, 'unreadable': s.get('unreadable') or []}


def _save(src, cap, s):
    db.set_setting(STATE_KEY.format(src=src, cap=cap), json.dumps(s))


def parse_daily(spec, data):
    """A `daily` mapping over one reply -> ([{ts, price}], unreadable)."""
    rows = client.dig(data, spec['rows'])
    good, bad = [], []
    for row in rows if isinstance(rows, list) else []:
        raw_p, raw_t = client.dig(row, spec['price']), client.dig(row, spec['ts'])
        try:
            ts = int(float(raw_t))
        except (TypeError, ValueError):
            bad.append({'row': row, 'why': 'a date the app cannot read'})
            continue
        try:
            p = None if raw_p is None or isinstance(raw_p, bool) else float(raw_p)
        except (TypeError, ValueError):
            p = None
        if p is None or not math.isfinite(p):
            bad.append({'row': row, 'why': 'price is missing or not a number'})
            continue
        good.append({'ts': ts, 'price': p})
    return good, bad


def _store_points(src, name, pts, now, cur):
    conn = db.connect()
    try:
        with conn:
            conn.executemany(
                'INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity, volume) '
                'VALUES (?,?,?,?,?,?,?,?,?)',
                [(name, src, p['kind'], p['window'], now, p['price'], (p['currency'] or cur).upper(), p['quantity'],
                  p['volume']) for p in pts if p['market_hash_name'] == name])
    finally:
        conn.close()


def read_one(src, cap_name, name, now=None, timeout=30):
    """One item's read. -> {ok, code?, message?, stored, unreadable}"""
    from portfolio import pricing
    now = int(clock.now() if now is None else now)
    m = registry.get(src)
    cap = m['capabilities'][cap_name]
    key = keys.get(src) if cap.get('auth') else None
    r = client.fetch(src, cap_name, currency=pricing.currency(), key=key, name=name, timeout=timeout)
    if not r['ok']:
        return {'ok': False, 'code': r['code'], 'message': r['message'], 'stored': 0, 'unreadable': []}
    bad = []
    if cap.get('daily'):
        spec = cap['daily']
        good, bad = parse_daily(spec, r['data'])
        stored = price_history.store_days(name, spec.get('store_source') or src, spec.get('kind') or 'sale_daily',
                                          price_history.group_days(good), spec.get('currency_fixed'))
    else:
        pts = r.get('points') or []
        _store_points(src, name, pts, now, pricing.currency())
        stored = len([p for p in pts if p['market_hash_name'] == name])
        db.set_setting(f'prices.{src}.{cap_name}.last', now)
    for b in bad:
        b['name'] = name
    return {'ok': True, 'stored': stored, 'unreadable': bad}


def tick(now=None):
    """One look at every per-item source. -> {src.cap: {read, held, unreadable}}"""
    from marketplaces import markets
    now = int(clock.now() if now is None else now)
    out = {}
    held = _held()
    ticked = set(markets.selected_ids())
    for src, cap_name, cap in caps():
        k = f'{src}.{cap_name}'
        res = out[k] = {'read': 0, 'held': None, 'unreadable': 0}
        if cap.get('auth') and not keys.get(src):
            res['held'] = 'no key'
            continue
        if src not in ticked:             # 1 Nov 2026: unticked in Settings is not tracked: nothing is sent
            res['held'] = 'unticked in Settings'
            continue
        s = state(src, cap_name)
        every = int(cap.get('every_s') or 86400)
        due = sorted((n for n in held if now - int(s['read'].get(n) or 0) >= every),
                     key=lambda n: (int(s['read'].get(n) or 0), n))
        w = registry.window(registry.get(src))
        pause = math.ceil(w[1] / w[0]) if w else 0
        for i, name in enumerate(due[:per_tick(len(held), every)]):
            if i and pause:
                _sleep(pause)
            r = read_one(src, cap_name, name, now if not i else int(clock.now()))
            if not r['ok']:
                res['held'] = r['message']
                break
            s['read'][name] = now
            if r['unreadable']:
                s['unreadable'] = (r['unreadable'] + [u for u in s['unreadable'] if u.get('name') != name])[:50]
            else:
                s['unreadable'] = [u for u in s['unreadable'] if u.get('name') != name]
            res['read'] += 1
            res['unreadable'] += len(r['unreadable'])
        _save(src, cap_name, s)
    return out


def per_tick(n_held, every_s):
    """How many items an item source reads a tick so every held item is read
    within its every_s (15% spare), between PER_TICK and MAX_PER_TICK. 3 Nov
    2026: a fixed 3 read CSFloat's 665 held items every ~1.5 days though the
    manifest asks every 12 h: 374 of 665 Home prices were over a day old."""
    need = math.ceil(n_held * TICK_S / max(1, int(every_s)) * 1.15)
    return max(PER_TICK, min(MAX_PER_TICK, need))


_tick_lock = threading.Lock()


def job():
    """The scheduler's tick, on its own thread: with each marketplace's pause
    between two reads a tick can take a couple of minutes, and the scheduler
    has one thread for every job (trade reads, health) (3 Nov 2026). One
    tick at a time; a tick still running when the next is due is not doubled."""
    if not _tick_lock.acquire(blocking=False):
        return {'running': True}

    def run():
        try:
            tick()
        except Exception as e:           # the next tick tries again
            print(f'[PRICES] item reads failed: {type(e).__name__}: {e}', flush=True)
        finally:
            _tick_lock.release()
    threading.Thread(target=run, daemon=True, name='prices.items').start()
    return {'started': True}


# ── 2026-10-14: "Get CSFloat price now" in the price-history window ──────
NOW_CAP_S = 20             # the window never waits longer than this for an answer
WINDOW_WAIT_S = 8          # wait for the marketplace's own window when it opens this soon


def read_now(src, name, cap_s=NOW_CAP_S):
    """One held-or-not item's read on request, through the same seams as
    tick() (key, wait, window, request log). Two taps on one item send one
    request; the caller waits at most cap_s (the read still finishes and is
    stored). On success the item's day is rolled up at once, so the chart
    shows the new point, and the scheduler counts it as read.
    -> {ok, stored, code?, message}"""
    name = str(name or '').strip()
    m = registry.get(src) or {}
    title = m.get('title') or src
    cap = (m.get('capabilities') or {}).get('prices')
    if not name or len(name) > 200:
        return {'ok': False, 'code': 'bad_name', 'stored': 0, 'message': 'No item name was given.'}
    if not isinstance(cap, dict) or not cap.get('per_item'):
        return {'ok': False, 'code': 'unsupported', 'stored': 0,
                'message': f"{title} can't be asked for one item's price."}
    if cap.get('auth') and not keys.get(src):
        return {'ok': False, 'code': 'no_key', 'stored': 0,
                'message': f'Add your {title} key in Settings first.'}
    deadline = clock.now() + cap_s

    def go():
        st = ratelimit.status(src)
        if st and not st['left'] and st['next_at']:
            wait = st['next_at'] - clock.now()
            if 0 < wait <= WINDOW_WAIT_S:
                _sleep(wait + 0.05)          # its window opens in a moment: no lock is held
        timeout = max(3, min(12, deadline - clock.now()))
        r = read_one(src, 'prices', name, now=int(clock.now()), timeout=timeout)
        if not r['ok']:
            return {'ok': False, 'code': r.get('code'), 'stored': 0, 'message': r.get('message')}
        s = state(src, 'prices')
        s['read'][name] = int(clock.now())
        _save(src, 'prices', s)
        if not r['stored']:
            return {'ok': True, 'stored': 0,
                    'message': f'{title} has no buy-now listing for this exact item right now.'}
        try:
            price_history.roll_item(name, src, clock.now())
        except Exception as e:               # the regular rollup picks it up within minutes
            print(f'[PRICES] roll_item skipped: {type(e).__name__}: {e}', flush=True)
        return {'ok': True, 'stored': r['stored'], 'message': f"{title}'s lowest buy-now price is in."}

    done, res = flight.once(f'read_now:{src}:{name}', go, cap_s)
    if not done:
        return {'ok': False, 'code': 'running', 'stored': 0,
                'message': f'Still waiting for {title}; the price is added when it answers.'}
    return res


scheduler.register('prices.items', TICK_S, job)


# ── every source's current price, saved daily (v1.2 step 5b) ─────────────
def daily(now=None):
    """Once a day: Update prices for every bulk source that can be read (a
    key saved when it needs one), then roll the reads into price_daily, so
    each site's line on the charts grows by a day. Steam and the per-item
    sources read themselves. Ticked marketplaces only (1 Nov 2026: unticked
    in Settings means not tracked). -> {source: message}"""
    from marketplaces import markets
    from portfolio import pricing
    out = {}
    for s in markets.shown(pricing.price_sources()):
        if s['id'] == 'steam' or s['state'] == 'no_key':
            continue
        cap = ((registry.get(s['id']) or {}).get('capabilities') or {}).get('prices') or {}
        if cap.get('per_item'):
            continue
        out[s['id']] = pricing.refresh(s['id'])['message']
    price_history.rollup()
    return out


scheduler.register('prices.daily', 86400, daily)


# ── 24 Oct 2026: a whole-market list every 10 minutes (owner: "real time") ──
WHOLE_S = 600


def whole(now=None):
    """Every 10 minutes: Update prices for each ticked marketplace that answers
    for the whole market in one request (Waxpeer; Skinport through the
    tracker's own read), so an Asking price is never more than minutes old
    (marketplaces/asking.py counts them out of date after an hour). One
    request each, through the usual waits and budget; a key saved when one is
    needed. -> {source: message}"""
    from marketplaces import markets
    from portfolio import pricing
    out = {}
    for s in markets.shown(pricing.price_sources()):     # ticked in Settings only
        if s['id'] == 'steam' or s.get('state') == 'no_key':
            continue
        cap = ((registry.get(s['id']) or {}).get('capabilities') or {}).get('prices') or {}
        if cap.get('per_item') or (cap.get('batch') or {}).get('max'):
            continue
        out[s['id']] = pricing.refresh(s['id'])['message']
    return out


scheduler.register('prices.whole', WHOLE_S, whole)


# ── 2026-10-08: the whole market, for a marketplace that prices by name ──
SNAP_TICK_S = 10 * 60
SNAP_PER_TICK = 3                 # requests a tick: 432 a day, ~43,000 items, against ~250 needed
SNAP_CURSOR = 'prices.%s.snapshot.after'


def market_names(days=3):
    """Every item any marketplace answered for in the last few days (Skinport's
    and Waxpeer's whole-market reads), sorted: the list a name-batched
    marketplace walks to record the whole market."""
    conn = db.connect()
    try:
        return sorted(r[0] for r in conn.execute(
            'SELECT DISTINCT market_hash_name FROM price_points WHERE ts>=?', (int(clock.now()) - days * 86400,)))
    finally:
        conn.close()


def snapshot_tick(per_tick=SNAP_PER_TICK):
    """Record the whole market of every marketplace that prices up to N named
    items a request (DMarket): a few batches a tick, walking every known item
    name, so each item is read about once a day. Only with a key saved, and
    through the same wait and budget as every other request. A price equal to
    the last one stored is skipped for items you neither hold nor watch.
    -> {source: {requests, stored, after}}"""
    from marketplaces import markets
    from portfolio import pricing
    out = {}
    universe = None
    for s in markets.shown(pricing.price_sources()):     # 1 Nov 2026: ticked in Settings only
        m = registry.get(s['id']) or {}
        cap = (m.get('capabilities') or {}).get('prices') or {}
        batch = (cap.get('batch') or {}).get('max')
        if s['id'] == 'steam' or s['state'] == 'no_key' or cap.get('per_item') or not batch:
            continue
        universe = market_names() if universe is None else universe
        if not universe:
            break
        after = db.get_setting(SNAP_CURSOR % s['id']) or ''
        todo = [n for n in universe if n > after][:batch * per_tick] or universe[:batch * per_tick]
        tracked = pricing.tracked_names()
        last_seen = pricing._latest(s['id'])
        cur = pricing.currency()
        key = keys.get(s['id']) if cap.get('auth') else None
        sent = stored = 0
        for i in range(0, len(todo), batch):
            chunk = todo[i:i + batch]
            r = client.fetch(s['id'], 'prices', currency=cur, key=key, items=chunk)
            if r['ok'] or r.get('status') is not None:
                sent += 1
            if not r['ok']:
                break                     # held or refused: the same names next tick
            stored += _store_batch(s['id'], r['points'], int(clock.now()), tracked, last_seen, cur, chunk)
            after = chunk[-1] if chunk[-1] != universe[-1] else ''   # the end: start again from the top
            db.set_setting(SNAP_CURSOR % s['id'], after)
        out[s['id']] = {'requests': sent, 'stored': stored, 'after': after}
    return out


def _store_batch(source, points, now, tracked, last_seen, cur, asked=()):
    """Save one name-batched answer: every price for items you hold or watch,
    else only a price that changed (the history stays small); every item in
    it is confirmed now (pricing.mark_seen); an item `asked` for that it left
    out has nothing listed (pricing.mark_unlisted). -> rows saved"""
    from portfolio import pricing
    answered = [p['market_hash_name'] for p in points if p['kind'] == 'ask']
    pricing.mark_seen(source, answered, now)
    if asked:
        pricing.mark_unlisted(source, asked, answered, now)
    rows = [p for p in points if p['market_hash_name'] in tracked
            or last_seen.get((p['market_hash_name'], p['kind'], p['window'])) != p['price']]
    pricing.store_points(source, rows, now, cur)
    return len(rows)


scheduler.register('prices.snapshot', SNAP_TICK_S, snapshot_tick)


# ── Market Search (23 Oct 2026): "Check prices now" ───────────────────────
CHECK_S = 300                     # a price confirmed this recently is not asked for again
_asked = {}                       # (source, name) -> when check_now last asked: one it has no price for isn't asked again
_check_lock = threading.Lock()    # one Check prices now at a time


def check_now(names):
    """Market Search's Check prices now, through the usual waits, windows and
    budget: each ticked marketplace that answers for many items a request is
    asked again -- a whole-market one (Waxpeer) at most every CHECK_S, a
    name-batched one (DMarket, with its key) for those of `names` it wasn't
    asked for, and no read confirmed, in the last CHECK_S. Never one that
    answers one item a request (CSFloat): it is listed as reading itself.
    -> [{id, label, requests, ok, message, reads_itself?}]"""
    with _check_lock:
        return _check_now(sorted({n for n in (names or ()) if n}))


def on_screen(names):
    """Market Search's cards on screen (24 Oct 2026): each ticked marketplace
    that answers for named items a batch at a time (DMarket) is asked for those
    it hasn't confirmed in CHECK_S, as Check prices now asks them; one that
    answers one item a request (CSFloat) gets them queued (screen_queue). Never
    waits: the batch reads are skipped while a check is running.
    -> [{id, label, requests, ok, message}]"""
    names = sorted({n for n in (names or ()) if n})
    screen_queue(names)
    if not _check_lock.acquire(blocking=False):
        return []
    try:
        return _check_now(names, whole=False)
    finally:
        _check_lock.release()


# ── cards on screen, on a marketplace that answers one item a request (26 Oct 2026) ──
# CSFloat was read for held items only (3 every 10 minutes, each at most every
# 12 hours), so a card for an item you don't hold showed a CSFloat price weeks
# old. A card on screen whose price there is older than SCREEN_FRESH_S is queued
# and read in the background, one at a time through read_now (its window, key
# and request log), at most SCREEN_SHARE of what the window allows in an hour
# (CSFloat: 108 of 360; Snipes take at most half, held items the rest). The
# newest cards first; a card queued over SCREEN_KEEP_S ago is dropped (you've
# moved on).
SCREEN_FRESH_S = 3600
SCREEN_SHARE = 0.3
SCREEN_QUEUE = 60
SCREEN_KEEP_S = 600
SCREEN_WINDOW_TRIES = 40        # half a second each: CSFloat's window is 10 s
_screen = {'queue': [], 'asked': {}, 'sent': {}, 'running': False}
_screen_lock = threading.Lock()


def _screen_sources():
    from marketplaces import markets
    shown = {m['id'] for m in markets.view()['markets'] if m['selected'] and m.get('prices')}
    out = []
    for src, cap_name, cap in caps():
        if cap_name == 'prices' and src in shown and not (cap.get('auth') and not keys.get(src)):
            out.append(src)
    return out


def _fresh_at(src, names):
    """{name: when its price there was last read or stored}"""
    conn = db.connect()
    try:
        got = {}
        for i in range(0, len(names), 400):
            chunk = names[i:i + 400]
            got.update({r[0]: r[1] for r in conn.execute(
                "SELECT market_hash_name, ts FROM price_latest WHERE source=? AND kind='ask' AND market_hash_name IN (%s)"
                % ','.join('?' * len(chunk)), [src] + chunk)})
    finally:
        conn.close()
    read = state(src, 'prices')['read']
    return {n: max(int(got.get(n) or 0), int(read.get(n) or 0)) for n in names}


def screen_queue(names, now=None):
    """Queue the cards on screen for each one-item-a-request marketplace and
    start the reader. Never raises. -> {source: names queued}"""
    try:
        now = int(clock.now() if now is None else now)
        out = {}
        for src in _screen_sources():
            fresh = _fresh_at(src, list(names))
            with _screen_lock:
                asked = _screen['asked']
                due = [n for n in names if now - max(fresh.get(n, 0), asked.get((src, n), 0)) >= SCREEN_FRESH_S]
                queued = {(q[0], q[1]) for q in _screen['queue']}
                new = [(src, n, now) for n in due if (src, n) not in queued]
                _screen['queue'] = (new + _screen['queue'])[:SCREEN_QUEUE]
                out[src] = len(new)
        _screen_start()
        return out
    except Exception as e:                  # a background read must never break the search
        print(f'[PRICES] on-screen queue skipped: {type(e).__name__}: {e}', flush=True)
        return {}


def _screen_room(src, now):
    w = registry.window(registry.get(src))
    if not w:
        return True
    sent = [t for t in _screen['sent'].get(src, []) if now - t < 3600]
    _screen['sent'][src] = sent
    return len(sent) < w[0] * 3600.0 / w[1] * SCREEN_SHARE


def _screen_start():
    with _screen_lock:
        if _screen['running'] or not _screen['queue']:
            return
        _screen['running'] = True
    threading.Thread(target=_screen_run, daemon=True, name='prices.screen').start()


def _screen_run():
    try:
        while True:
            now = int(clock.now())
            with _screen_lock:
                _screen['queue'] = [q for q in _screen['queue'] if now - q[2] < SCREEN_KEEP_S]
                pick = next((q for q in _screen['queue'] if _screen_room(q[0], now)), None)
                if pick is None:
                    return                  # nothing left, or no room this hour: the next screen starts it again
                _screen['queue'].remove(pick)
                _screen['sent'].setdefault(pick[0], []).append(now)
                for k in [k for k, t in _screen['asked'].items() if now - t >= SCREEN_FRESH_S]:
                    del _screen['asked'][k]
            for _ in range(SCREEN_WINDOW_TRIES):   # its window is taken for a moment (another read): wait for it
                if not ratelimit.admit(pick[0]):
                    break
                _sleep(0.5)
            r = read_now(pick[0], pick[1], cap_s=30)
            if r.get('ok'):
                with _screen_lock:
                    _screen['asked'][(pick[0], pick[1])] = int(clock.now())
                continue
            if r.get('code') == 'running':
                continue                    # the item window is reading it already
            # a refusal or a wait (26 Oct 2026: marked asked before the read, a card turned
            # away was never read again that hour): back at the front, tried on the next screen
            with _screen_lock:
                _screen['queue'].insert(0, pick)
                sent = _screen['sent'].get(pick[0]) or []
                if sent:
                    sent.pop()
            print(f"[PRICES] on-screen reads paused: {r.get('message') or r.get('code')}", flush=True)
            return
    except Exception as e:
        print(f'[PRICES] on-screen reads stopped: {type(e).__name__}: {e}', flush=True)
    finally:
        with _screen_lock:
            _screen['running'] = False


def _check_now(names, whole=True):
    from marketplaces import markets
    from portfolio import pricing
    out = []
    for m in markets.view()['markets']:
        if not m['selected'] or m['id'] in ('steam', 'skinport') or not m.get('prices'):
            continue
        cap = ((registry.get(m['id']) or {}).get('capabilities') or {}).get('prices') or {}
        batch = (cap.get('batch') or {}).get('max')
        if not whole and not batch:
            continue                      # on screen: name-batched marketplaces only
        if cap.get('per_item'):
            out.append({'id': m['id'], 'label': m['label'], 'requests': 0, 'ok': True, 'reads_itself': True,
                        'message': f"{m['label']} answers one item a request: it keeps reading by itself."})
            continue
        now = int(clock.now())
        if not batch:
            last = int(db.get_setting(pricing._last_key(m['id'], 'prices')) or 0)
            if now - last < CHECK_S:
                out.append({'id': m['id'], 'label': m['label'], 'requests': 0, 'ok': True,
                            'message': f"{m['label']}: checked under 5 minutes ago."})
                continue
            r = pricing.refresh(m['id'])
            out.append({'id': m['id'], 'label': m['label'], 'requests': int(r.get('requests') or 0),
                        'ok': bool(r.get('ok')), 'message': r['message'] if not r.get('ok') else f"{m['label']}: asked."})
            continue
        key = keys.get(m['id']) if cap.get('auth') else None
        confirmed_at = pricing.seen(m['id'], names)
        todo = [n for n in names if now - max(confirmed_at.get(n, 0), _asked.get((m['id'], n), 0)) >= CHECK_S]
        for k in [k for k, t in _asked.items() if now - t >= CHECK_S]:
            del _asked[k]
        tracked, last_seen, cur = pricing.tracked_names(), pricing._latest(m['id'], todo), pricing.currency()
        sent, err = 0, None
        for i in range(0, len(todo), batch):
            r = client.fetch(m['id'], 'prices', currency=cur, key=key, items=todo[i:i + batch])
            if r['ok'] or r.get('status') is not None:
                sent += 1
            if not r['ok']:
                err = r['message']
                break
            _store_batch(m['id'], r['points'], int(clock.now()), tracked, last_seen, cur, todo[i:i + batch])
            _asked.update({(m['id'], n): now for n in todo[i:i + batch]})
        if err:
            why = f"{m['label']}: {err}"
        elif todo:
            why = f"{m['label']}: asked."
        else:
            why = f"{m['label']}: checked under 5 minutes ago."
        out.append({'id': m['id'], 'label': m['label'], 'requests': sent, 'ok': err is None, 'message': why})
    return out
