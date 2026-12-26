"""steam/prices.py -- Steam as a price source, carefully (v1.2, plan step 3).

Steam documents no price API. Two of the JSON endpoints its Market pages
load are used, each recorded in marketplaces/manifests/steam.json with
`documented: false` and why:

  priceoverview  lowest listing + median sale price of one item, signed
                 out, through core/http.py as (steam, price);
  pricehistory   the daily series, which Steam answers only signed in, so
                 through steam/authfetch.py as (steam, price_history). v1.2
                 step 5: stored once per held item as its lifetime series in
                 price_daily (steam, sale_daily), then only new days
                 (history_tick / store_lifetime), from the same 6 an hour.

THE PACE. tick() (core/scheduler.py, every 10 min) reads only items the
book holds, the least recently read first, each at most every REFRESH_S,
at most ITEMS_PER_HOUR an hour, and only from the hour's SPARE Steam budget:
what is left after Conserve's line (fetch_mode.LOW_BUDGET_SHARE) and one
Market history pass (market_account.PAGE_LIMIT) are kept back, the same
rule as the older-history read (steam/market_backfill.allowance). A pause of
PAUSE_S separates two reads.

HELD in Conserve and Steam-off (nothing is sent; `held` says why).

OFF BY ITSELF. OFF_AFTER refusals in a row (a 429, any other HTTP error, or
`success: false`) turn Steam prices off: the Price sources strip shows
`off` with why, and nothing is read until the user turns it back on
(resume(), POST /api/steam/prices/resume) or, by itself, OFF_RESUME_S (24 h)
later (owner, v1.2). A success starts the count again.
A network failure is not a refusal (this PC was offline).

NOTHING DROPPED (the owner's rule). A price Steam writes that the app cannot read
is kept in `unreadable` and shown as the source's problem; a pricehistory row
that can't be read is returned in `unreadable`, never silently skipped.

`_parse_price` and `_parse_int` are Track2's (steam/client.py at 977c688,
VENDORED.md), verbatim.
"""
import json
import math
import threading
import time
import urllib.parse

from core import backoff, budget, clock, db, fetch_mode, fetch_status, http, request_log as rlog

ITEMS_PER_HOUR = 6
REFRESH_S = 12 * 3600
PAUSE_S = 15
OFF_AFTER = 3
OFF_RESUME_S = 24 * 3600           # v1.2 (owner): turned off by itself -> back on by itself a day later
HISTORY_REFRESH_S = 24 * 3600      # pricehistory: the lifetime once, then new days at most daily
HISTORY_KEY = 'steam.prices.history'   # {name: ts last pricehistory read}
# 1 Nov 2026 (owner chose Steam's whole sales history read for any item he opens in the item window, not only
# what he holds): the items asked for, newest first, read before the held ones (want_history)
WANT_KEY = 'steam.prices.history_want'
WANT_MAX = 30
_want_lock = threading.Lock()      # one read for the item window at a time
_hist_lock = threading.Lock()      # the tick's reads and the item window's never at once
BASE = 'https://steamcommunity.com'
FAMILY, HISTORY_FAMILY = 'price', 'price_history'
# Steam's own currency codes (Track2 steam/client.py STEAM_CURRENCY_CODES).
STEAM_CURRENCY_CODES = {'USD': 1, 'GBP': 2, 'EUR': 3}
PREFIXES = {'£': 'GBP', '$': 'USD', '€': 'EUR'}

STATE_KEY = 'steam.prices.state'          # {refusals, off: {at, why} | None, unreadable: [...], hour, in_hour}
READ_KEY = 'steam.prices.read'            # {name: ts last read}
LAST_KEY = 'prices.steam.prices.last'

fetch_status.register_source('steam', FAMILY, 'Steam Market prices')
fetch_status.register_source('steam', HISTORY_FAMILY, 'Steam Market price history')


def _sleep(seconds):
    time.sleep(seconds)


# ── Track2's parsers, verbatim (steam/client.py) ─────────────────────────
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


# ── stored state ─────────────────────────────────────────────────────────
def _load(key, default):
    try:
        raw = db.get_setting(key)
        return json.loads(raw) if raw else default
    except ValueError:
        return default


def state():
    s = _load(STATE_KEY, {})
    return {'refusals': int(s.get('refusals') or 0), 'off': s.get('off'), 'unreadable': s.get('unreadable') or [],
            'history_unreadable': s.get('history_unreadable') or [], 'resumed': s.get('resumed'),
            'hour': s.get('hour'), 'in_hour': int(s.get('in_hour') or 0)}


def _save(**changes):
    s = state()
    s.update(changes)
    db.set_setting(STATE_KEY, json.dumps(s))
    return s


def resume():
    """Turn Steam prices back on after they turned themselves off."""
    _save(off=None, refusals=0)
    return state()


def _auto_resume(now=None):
    """Prices that turned themselves off come back on by themselves
    OFF_RESUME_S later (the user can still turn them back on sooner)."""
    s = state()
    now = clock.now() if now is None else now
    if s['off'] and now - int(s['off'].get('at') or 0) >= OFF_RESUME_S:
        _save(off=None, refusals=0, resumed={'at': int(now), 'why': s['off']['why']})


def _refused(why):
    s = state()
    n = s['refusals'] + 1
    off = s['off']
    if n >= OFF_AFTER and not off:
        off = {'at': int(clock.now()), 'why': f'Steam refused {n} price reads in a row (last: {why}).'}
    _save(refusals=n, off=off)


def _succeeded():
    _save(refusals=0)


def held():
    """Why Steam price reads are held now, or None."""
    _auto_resume()
    s = state()
    if s['off']:
        return (f"Steam prices are turned off: {s['off']['why']} They come back on by themselves at "
                f"{backoff.clock_time(int(s['off']['at']) + OFF_RESUME_S)}, or turn them back on now.")
    current = fetch_mode.mode()
    if current == fetch_mode.STEAM_OFF:
        return fetch_mode.off_message() or 'Steam-off: nothing is sent to Steam.'
    if current == fetch_mode.CONSERVE:
        own = fetch_mode.override()
        why = ('Conserve, set by you' if own else
               'Conserve: ' + ' '.join(r['text'] for r in fetch_mode.automatic()['reasons']))
        return f'{why.rstrip(".")}. Steam price reads wait for Normal.'
    return None


def _currency():
    from portfolio import pricing
    cur = pricing.currency()
    return cur if cur in STEAM_CURRENCY_CODES else 'USD'


def _priced(names):
    """The names any source has a stored price for."""
    if not names:
        return set()
    conn = db.connect()
    try:
        got = set()
        for i in range(0, len(names), 500):
            chunk = names[i:i + 500]
            got.update(r[0] for r in conn.execute('SELECT DISTINCT market_hash_name FROM price_points WHERE '
                                                  'market_hash_name IN (%s)' % ','.join('?' * len(chunk)), chunk))
        return got
    finally:
        conn.close()


def _held_names():
    conn = db.connect()
    try:
        return sorted({r[0] for r in conn.execute('SELECT DISTINCT market_hash_name FROM holdings WHERE quantity>0')
                       if r[0]})
    finally:
        conn.close()


def allowance(now):
    """(reads it may make now, why none): the hour's spare budget only."""
    from steam import market_account
    s = state()
    hour = rlog.hour_of(now)
    used_here = s['in_hour'] if s['hour'] == hour else 0
    cap = ITEMS_PER_HOUR - used_here
    if cap <= 0:
        return 0, f"this hour's {ITEMS_PER_HOUR} Steam price reads are done"
    b = budget.status('steam', now)
    line = int(math.ceil(b['budget'] * fetch_mode.LOW_BUDGET_SHARE))
    reserve = int(market_account.PAGE_LIMIT)
    spare = b['left'] - line - reserve
    if spare <= 0:
        return 0, (f"no spare Steam budget this hour: {b['used']} of {b['budget']} used, and it leaves "
                   f"{line} (Conserve's line) plus {reserve} (a Market history pass) for the jobs")
    return min(cap, spare), None


def _overview_url(name, cur):
    q = urllib.parse.urlencode({'appid': '730', 'currency': STEAM_CURRENCY_CODES[cur], 'market_hash_name': name},
                               quote_via=urllib.parse.quote)
    return f'{BASE}/market/priceoverview/?{q}'


def parse_overview(name, data, cur):
    """-> (points, unreadable) from one priceoverview reply."""
    pts, bad = [], []
    for field, kind, win in (('lowest_price', 'ask', None), ('median_price', 'sale_agg', '24h')):
        raw = data.get(field)
        if raw in (None, ''):
            continue                                  # no listing / no sale: no price, nothing to keep
        p = _parse_price(raw)
        if p is None:
            bad.append({'name': name, 'field': field, 'raw': str(raw)})
            continue
        pts.append({'kind': kind, 'window': win, 'price': p, 'currency': cur,
                    'volume': _parse_int(data.get('volume')) if kind == 'sale_agg' else None})
    return pts, bad


def _store(name, pts, now):
    conn = db.connect()
    try:
        with conn:
            conn.executemany(
                'INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity, volume) '
                "VALUES (?, 'steam', ?, ?, ?, ?, ?, NULL, ?)",
                [(name, p['kind'], p['window'], now, p['price'], p['currency'], p['volume']) for p in pts])
    finally:
        conn.close()


def _use_shared(due, reads, now, out):
    """Merged app: priceoverview readings the tracker already made for its own
    lists (fresher than REFRESH_S) are stored here instead of asked again.
    -> the names still due."""
    if not SHARED_OVERVIEW or not due:
        return due
    cur = _currency()
    rest = []
    for name in due:
        try:
            got = SHARED_OVERVIEW(name, cur)
        except Exception:
            got = None
        if got and got.get('points') and now - int(got.get('ts') or 0) < REFRESH_S:
            _store(name, got['points'], int(got['ts']))
            reads[name] = now
            out['shared'] = out.get('shared', 0) + 1
        else:
            rest.append(name)
    if out.get('shared'):
        db.set_setting(READ_KEY, json.dumps(reads))
        db.set_setting(LAST_KEY, now)
    return rest


# fn(name, currency) -> {'points': [{kind, window, price, currency, volume}], 'ts'} | None.
# Registered by app/pf_bridge.py (the tracker's priceoverview cache); None in tests.
SHARED_OVERVIEW = None


def tick(now=None):
    """One look: read what the hour's spare budget allows. ->
    {read, held, unreadable, refused, shared}"""
    now = int(clock.now() if now is None else now)
    out = {'read': 0, 'held': None, 'unreadable': [], 'refused': 0}
    reads = _load(READ_KEY, {})
    due = [n for n in _held_names() if now - int(reads.get(n) or 0) >= REFRESH_S]
    due = _use_shared(due, reads, now, out)          # local data first: costs no request
    why = held()
    if why:
        out['held'] = why
        return out
    hist_due = _history_due(now)
    if not due and not hist_due:
        return out
    priced = _priced(due)                            # the Tokens phase: what no marketplace prices goes first
    due.sort(key=lambda n: (n in priced, int(reads.get(n) or 0), n))
    n_ok, why = allowance(now)
    if not n_ok:
        out['held'] = why
        return out
    cur = _currency()
    hour = rlog.hour_of(now)
    sent = 0
    for name in due[:n_ok]:
        if sent:
            _sleep(PAUSE_S)
        r = http.request('steam', FAMILY, 'GET', _overview_url(name, cur),
                         headers={'Accept': 'application/json'}, timeout=20)
        if r.status == http.SKIPPED:
            out['held'] = r.reason
            break
        if r.status == 0:
            out['held'] = r.error
            break
        sent += 1
        _count(hour)
        data = r.json() if r.ok else None
        if not r.ok or not isinstance(data, dict) or data.get('success') is not True:
            _refused(f'HTTP {r.status}' if not r.ok else 'success: false')
            out['refused'] += 1
            if state()['off'] or r.status == 429:
                break
            continue
        _succeeded()
        pts, bad = parse_overview(name, data, cur)
        _store(name, pts, now)
        reads[name] = now
        db.set_setting(READ_KEY, json.dumps(reads))
        db.set_setting(LAST_KEY, now)
        out['read'] += 1
        out['unreadable'] += bad
    if out['read']:
        _save(unreadable=out['unreadable'])
    # v1.2 step 5: what is left of the same 6 an hour goes to pricehistory.
    left = n_ok - sent
    if left > 0 and hist_due and not out['held'] and not state()['off']:
        h = history_tick(now, left, pause_first=bool(sent))
        out['history'] = h
        if h['held']:
            out['held'] = h['held']
    return out


def _count(hour):
    s = state()
    _save(hour=hour, in_hour=(s['in_hour'] if s['hour'] == hour else 0) + 1)


def _steamid():
    from steam import sessions
    ids = sorted(sessions.load_sessions())
    return ids[0] if ids else None


def _history_due(now):
    """Held items whose lifetime series was never read first, then the
    oldest read, each at most every HISTORY_REFRESH_S; none without a sign-in."""
    if not _steamid():
        return []
    done = _load(HISTORY_KEY, {})
    stale = lambda n: now - int(done.get(n) or 0) >= HISTORY_REFRESH_S      # noqa: E731
    want = [n for n in _load(WANT_KEY, []) if isinstance(n, str) and stale(n)]
    due = [n for n in _held_names() if stale(n) and n not in want]
    return want + sorted(due, key=lambda n: (int(done.get(n) or 0), n))


def want_history(name, now=None):
    """The item window wants one item's lifetime series: read at once when the hour's spare budget allows
    (its own thread, the same ITEMS_PER_HOUR), else by a later tick before the held items; at most once a
    day an item. -> {state: 'fresh' (at) | 'reading' | 'queued' (why) | 'held' (why)}"""
    now = int(clock.now() if now is None else now)
    done = _load(HISTORY_KEY, {})
    if now - int(done.get(name) or 0) < HISTORY_REFRESH_S:
        return {'state': 'fresh', 'at': int(done.get(name) or 0)}
    if not _steamid():
        return {'state': 'held', 'why': 'Sign in to Steam (Settings, Steam accounts) for its sales history.'}
    why = held() or (state()['off'] or {}).get('why')
    if why:
        return {'state': 'held', 'why': why}
    want = [name] + [n for n in _load(WANT_KEY, []) if isinstance(n, str) and n != name
                     and now - int(done.get(n) or 0) >= HISTORY_REFRESH_S]
    db.set_setting(WANT_KEY, json.dumps(want[:WANT_MAX]))
    n, why = allowance(now)
    if not n:
        return {'state': 'queued', 'why': why}
    if _want_lock.acquire(blocking=False):
        threading.Thread(target=_want_read, daemon=True, name='steam-history-want').start()
    return {'state': 'reading'}


def _want_read():
    try:
        history_tick(int(clock.now()), 1)
    except Exception as e:                # the item window's read must never break anything
        print(f'[STEAM] sales history read stopped: {type(e).__name__}', flush=True)
    finally:
        _want_lock.release()


def store_lifetime(name, parsed):
    """A pricehistory reply into price_daily (source steam, kind sale_daily):
    the whole lifetime the first time, then only the days from the last one
    stored on (that day again, as it may have been partial). Steam's recent
    month comes hourly: one row a day, its median. -> days written"""
    import calendar
    from portfolio import price_history
    last = price_history.last_day(name, 'steam', 'sale_daily')
    after = None
    if last:
        after = time.strftime('%Y-%m-%d', time.gmtime(calendar.timegm(time.strptime(last, '%Y-%m-%d')) - 86400))
    rows = [{'ts': calendar.timegm(time.strptime(d['day'], '%Y-%m-%d')), 'price': d['price'], 'volume': d['volume']}
            for d in parsed['days']]
    return price_history.store_days(name, 'steam', 'sale_daily', price_history.group_days(rows),
                                    parsed['currency'] or _currency(), after=after)


def history_tick(now, n, pause_first=False):
    """Up to n pricehistory reads (lifetime series: the items the item window
    asked for, then held items'), counted in the same ITEMS_PER_HOUR.
    -> {read, days, held, unreadable}"""
    with _hist_lock:
        return _history_tick(now, n, pause_first)


def _history_tick(now, n, pause_first):
    out = {'read': 0, 'days': 0, 'held': None, 'unreadable': []}
    sid = _steamid()
    done = _load(HISTORY_KEY, {})
    hour = rlog.hour_of(now)
    for i, name in enumerate(_history_due(now)[:n]):
        if i or pause_first:
            _sleep(PAUSE_S)
        r = read_history(sid, name)
        if not r['ok']:
            if r['reason'] not in ('held', 'no_session'):
                _count(hour)
            out['held'] = r['message']
            break
        _count(hour)
        out['days'] += store_lifetime(name, r)
        out['unreadable'] += [{**u, 'name': name} for u in r['unreadable']]
        done[name] = now
        db.set_setting(HISTORY_KEY, json.dumps(done))
        out['read'] += 1
    if out['read']:
        _save(history_unreadable=out['unreadable'])
    return out


# ── pricehistory (signed in) ─────────────────────────────────────────────
def _day(text):
    """'Sep 17 2026 01: +0' -> '2026-09-17', or None."""
    try:
        return time.strftime('%Y-%m-%d', time.strptime(' '.join(str(text).split()[:3]), '%b %d %Y'))
    except (ValueError, TypeError):
        return None


def parse_history(data):
    """-> {currency, days: [{day, price, volume}], unreadable: [{row, why}]}"""
    prefix, suffix = (data.get('price_prefix') or '').strip(), (data.get('price_suffix') or '').strip()
    cur = PREFIXES.get(prefix) or PREFIXES.get(suffix)
    days, bad = [], []
    for row in data.get('prices') or []:
        if not isinstance(row, list) or len(row) < 2:
            bad.append({'row': row, 'why': 'not a [date, price, volume] row'})
            continue
        day = _day(row[0])
        price = row[1]
        if day is None:
            bad.append({'row': row, 'why': 'date the app cannot read'})
        elif isinstance(price, bool) or not isinstance(price, (int, float)) or not math.isfinite(price):
            bad.append({'row': row, 'why': 'price is not a number'})
        else:
            days.append({'day': day, 'price': float(price), 'volume': _parse_int(row[2] if len(row) > 2 else 0)})
    return {'currency': cur, 'days': days, 'unreadable': bad}


def read_history(steamid, name):
    """One item's daily series with this account's sign-in. ->
    {ok, reason, message, currency, days, unreadable}"""
    from steam import authfetch, sessions
    if not sessions.load_sessions().get(steamid):
        return {'ok': False, 'reason': 'no_session', 'message': 'Sign in to Steam first.'}
    why = held()
    if why:
        return {'ok': False, 'reason': 'held', 'message': why}
    q = urllib.parse.urlencode({'appid': '730', 'market_hash_name': name}, quote_via=urllib.parse.quote)
    ok, body, reason = res = authfetch.get(steamid, f'{BASE}/market/pricehistory/?{q}', HISTORY_FAMILY)
    if not ok:
        if reason in ('rate_limited', 'http_error'):
            _refused(res.message or reason)
        return {'ok': False, 'reason': reason, 'message': res.message}
    try:
        data = json.loads(body.decode('utf-8') if isinstance(body, bytes) else body)
    except (ValueError, UnicodeDecodeError):
        data = None
    if not isinstance(data, dict) or data.get('success') is not True:
        _refused('success: false')
        return {'ok': False, 'reason': 'refused', 'message': 'Steam answered without a price history.'}
    _succeeded()
    return {'ok': True, 'reason': None, 'message': None, **parse_history(data)}


# ── the Price sources strip ──────────────────────────────────────────────
def source_row():
    """Steam's row for pricing.price_sources(): the same keys as a marketplace's."""
    from portfolio import pricing
    _auto_resume()
    s = state()
    has = pricing._has_prices('steam')
    last = int(db.get_setting(LAST_KEY) or 0) or None
    wait_end = backoff.until('steam', FAMILY)
    waiting = None
    current = fetch_mode.mode()
    if s['off']:
        st, fix = 'off', (f"{s['off']['why']} The app turned Steam prices off by itself; they come back on "
                          f"by themselves at {backoff.clock_time(int(s['off']['at']) + OFF_RESUME_S)}, or turn "
                          'them back on now.')
    elif current == fetch_mode.STEAM_OFF:
        st, fix = 'off', fetch_mode.off_message() or 'Steam-off: nothing is sent to Steam.'
    elif current == fetch_mode.CONSERVE or wait_end:
        why = held() if current == fetch_mode.CONSERVE else backoff.format_wait('steam', wait_end)
        waiting = {'until': wait_end, 'clock': backoff.clock_time(wait_end) if wait_end else None, 'why': why}
        st, fix = 'waiting', f'{why} It carries on by itself.'
    elif last and has:
        st, fix = 'ok', None
    else:
        st, fix = 'never_fetched', (f'Read by itself: a few held items an hour, from spare Steam budget only '
                                    f'({ITEMS_PER_HOUR} an hour at most).')
    problem = None
    if s['unreadable']:
        u = s['unreadable'][0]
        problem = {'title': f"Steam wrote a price the app can't read: '{u['raw']}' ({u['name']}, {u['field']}).",
                   'fix': 'That price is not used. It is kept here so you can check it on Steam.', 'at': last}
    if not problem and s['history_unreadable']:
        u = s['history_unreadable'][0]
        problem = {'title': (f"Steam's price history has {len(s['history_unreadable'])} row(s) the app can't read "
                             f"(first: {u['name']}, {u['why']})."),
                   'fix': 'Those days are not on the chart. They are kept here so you can check them on Steam.',
                   'at': last}
    return {'id': 'steam', 'title': 'Steam Market', 'needs_key': False, 'documented': False,
            'state': st, 'has_prices': has, 'last_at': last, 'waiting': waiting, 'problem': problem, 'fix': fix,
            'off': s['off']}
