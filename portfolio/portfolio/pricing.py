"""portfolio/pricing.py -- valuation from marketplace price reads, and
`price_points`, the price history built up from them.

refresh('skinport') asks Skinport's two keyless bulk endpoints (items, then
sales/history: one request each, inside its 8-per-5-minutes window) and
appends a price point for every item this book holds. Skinport caches both
for 5 minutes [doc], so a refresh inside that window sends nothing.

refresh('dmarket') (slice 11) sends DMarket's signed aggregated-prices
POST with the held names, 100 titles a request (DMarket's own sample limit),
and needs the saved DMarket key. DMarket quotes in US dollars only.

The valuation ladder (per unit, from ONE source), first that exists:
  1. the source's 7-day sale median (with sales in the window), then 30-day,
     then 90-day (Skinport);
  2. the source's lowest ask (Skinport's min price, DMarket's best offer).
Asks are never mixed with sales: the basis says which it is.

Slice 12: a marketplace with a documented fee endpoint (DMarket's
customized-fees) has it read with the prices (fees_for()), and a source that
quotes in another currency has its exchange rate made sure of (core/fx.py,
at most one Frankfurter request a base per 6 h) on every refresh.
"""
import json
import time

from core import clock, db, fx
from marketplaces import client, keys, registry

CURRENCY_KEY = 'prices.currency'
DEFAULT_CURRENCY = 'GBP'
LADDER = [('sale_agg', '7d', '{title} 7-day sale median'), ('sale_agg', '30d', '{title} 30-day sale median'),
          ('sale_agg', '90d', '{title} 90-day sale median'), ('sale_agg', '24h', '{title} 24-hour sale median'),
          ('sale_daily', None, "{title} daily sale median (its price history)"),
          ('ask', None, '{title} lowest ask')]
CAPS = ('prices', 'sales_history')

# Merged app (cs2tracker): a bulk source the tracker already reads for itself
# (Skinport's whole market, ETag-cached) is shared instead of fetched twice.
# SHARED[source](capability, held names, currency) -> None (not available: fetch
# as usual) or {'points': [...], 'ts': when the tracker read it, 'requests': n}.
# Registered by app/pf_bridge.py; tests leave it empty.
SHARED = {}


def price_sources():
    """[{id, title, needs_key, state, has_prices, ...}] of every manifest that
    can price holdings, Skinport first. v1.2 (Q3): each with its state
    (source_state()); the Portfolio's switch offers only those with prices,
    the status strip lists them all."""
    out = [{'id': m['id'], 'title': m['title'], 'needs_key': bool(m['capabilities']['prices'].get('auth'))}
           for m in registry.load_all().values() if (m.get('capabilities') or {}).get('prices')]
    out = sorted(out, key=lambda s: (s['id'] != 'skinport', s['title']))
    if not out:
        return out
    from core import fetch_status
    from steam import prices as steam_prices
    panel = fetch_status.panel()['sources']
    return [{**s, **source_state(s, panel)} for s in out] + [steam_prices.source_row()]


def _has_prices(source):
    # 1 Nov 2026: asked of price_latest (one row per item and kind, kept by
    # price_points' triggers, plus a `history: "tracked"` marketplace's latest
    # prices). price_points has no index on source, so a marketplace with no
    # prices read all 3.8 million rows (0.4 s); five new ones made Home 0.9 s -> 5.6 s.
    conn = db.connect()
    try:
        return conn.execute('SELECT 1 FROM price_latest WHERE source=? LIMIT 1', (source,)).fetchone() is not None
    finally:
        conn.close()


def source_state(s, panel):
    """One marketplace's state from what is already stored: its key
    (marketplaces/keys.status), its waits and last error (the Fetch status
    panel, core/fetch_status.panel) and when its prices were last read (the
    `prices.<src>.prices.last` setting). Sends nothing.
    -> {state, has_prices, last_at, waiting, problem, fix}"""
    mid, title = s['id'], s['title']
    rows = [r for r in panel if r['source'] == mid]
    waits = [r['waiting'] for r in rows if r.get('waiting')]
    wait = max(waits, key=lambda w: w['until']) if waits else None
    errs = [r['last_error'] for r in rows if r.get('last_error') and not r['last_error'].get('resolved')]
    err = max(errs, key=lambda e: e.get('at') or 0) if errs else None
    last = int(db.get_setting(_last_key(mid, 'prices')) or 0) or None
    has = _has_prices(mid)
    if s['needs_key'] and not keys.status(mid)['saved']:
        state, fix = 'no_key', f'Add a {title} key in Settings.'
    elif wait:
        state, fix = 'waiting', f"{title} asked us to wait until {wait['clock']}; it carries on by itself."
    elif last and has:
        state, fix = 'ok', None
    elif _per_item(registry.get(mid) or {}):
        state, fix = 'never_fetched', (f'Read by itself: a few held items every 10 minutes, each at most twice a '
                                       f'day, with your {title} key.')
    else:
        state, fix = 'never_fetched', f'Pick {title} and tap Update prices.'
    problem = ({'title': err.get('title'), 'fix': err.get('fix'), 'at': err.get('at')}
               if err and state != 'waiting' else None)
    return {'state': state, 'has_prices': has, 'last_at': last,
            'waiting': {'until': wait['until'], 'clock': wait['clock'], 'why': wait['why']} if wait else None,
            'problem': problem, 'fix': fix}


def source_strip(sources=None):
    """Every price source for the Portfolio's status strip, Steam included
    (v1.2 step 3: steam/prices.py's row, with `off` when Steam-off or turned
    off after refusals)."""
    return list(price_sources() if sources is None else sources)


def currency():
    return (db.get_setting(CURRENCY_KEY) or DEFAULT_CURRENCY).upper()


def _held_names():
    conn = db.connect()
    try:
        return {r[0] for r in conn.execute('SELECT DISTINCT market_hash_name FROM holdings WHERE quantity>0')}
    finally:
        conn.close()


# ── 2026-10-08 (Phase 3): items recorded beyond what you hold ────────────
WATCHED_KEY = 'prices.watched'
WATCHED_MAX = 300


def watched():
    """Items opened in Price History, most recent first: recorded like held
    ones, so their chart grows a line per marketplace."""
    try:
        got = json.loads(db.get_setting(WATCHED_KEY) or '[]')
    except ValueError:
        return []
    return [str(n) for n in got if n] if isinstance(got, list) else []


def watch(name):
    name = str(name or '').strip()
    if not name or len(name) > 200:
        return
    have = watched()
    if have[:1] == [name]:
        return
    db.set_setting(WATCHED_KEY, json.dumps(([name] + [n for n in have if n != name])[:WATCHED_MAX]))


def tracked_names():
    return _held_names() | set(watched())


def _latest(source, names=None):
    """{(name, kind, win): price} of the newest stored point per series; only
    for the names given, when given."""
    conn = db.connect()
    try:
        if names is None:                        # each series' latest: price_latest (db.py, 32)
            return {(r[0], r[1], r[2]): r[3] for r in conn.execute(
                'SELECT market_hash_name, kind, win, price FROM price_latest WHERE source=?', (source,))}
        names = sorted({n for n in names if n})
        out = {}
        for i in range(0, len(names), 400):
            chunk = names[i:i + 400]
            q = ','.join('?' * len(chunk))
            out.update({(r[0], r[1], r[2]): r[3] for r in conn.execute(
                'SELECT market_hash_name, kind, win, price FROM price_latest WHERE source=? AND market_hash_name IN (%s)'
                % q, [source] + chunk)})
        return out
    finally:
        conn.close()


def _last_key(source, cap):
    return f'prices.{source}.{cap}.last'


def refresh(source='skinport'):
    """-> {ok, requests, stored, message, valued, holdings, errors}"""
    if source == 'steam':
        # v1.2: Steam is never asked by a button: steam/prices.py reads a few
        # held items an hour from spare Steam budget only.
        from steam import prices as steam_prices
        why = steam_prices.held()
        msg = ("Steam prices are read by themselves: a few held items an hour, from spare Steam budget only, "
               "so Update prices doesn't ask Steam." + (f' Right now: {why}' if why else ''))
        return {'ok': True, 'requests': 0, 'stored': 0, 'message': msg, 'errors': [], **summary(source='steam')}
    m = registry.get(source)
    now = int(clock.now())
    cur = currency()
    held = _held_names()
    names = held | set(watched())          # Phase 3: what you opened in Price History is recorded too
    sent = stored = 0
    errors = []
    for cap_name in CAPS:
        cap = (m.get('capabilities') or {}).get(cap_name)
        if not cap or cap.get('per_item'):
            continue                       # v1.2: per-item reads pace themselves (portfolio/item_reads.py)
        last = int(db.get_setting(_last_key(source, cap_name)) or 0)
        shared = SHARED.get(source)
        got = None
        if shared:
            try:
                got = shared(cap_name, names, cur)
            except Exception:              # the shared copy is a bonus: never the reason a refresh fails
                got = None
        if got is not None:
            sent += int(got.get('requests') or 0)
            ts = int(got.get('ts') or now)
            if last and ts <= last:
                continue                   # nothing newer than what is stored already
            points = got.get('points') or []
        else:
            if last and now - last < int(cap.get('cache_s') or 0):
                continue
            ts = now
            key = keys.get(source) if cap.get('auth') else None
            batch = (cap.get('batch') or {}).get('max')
            chunks = [sorted(names)[i:i + batch] for i in range(0, len(names), batch)] if batch else [None]
            points = []
            for chunk in chunks:
                r = client.fetch(source, cap_name, currency=cur, key=key, items=chunk)
                if r['ok'] or r.get('status') is not None:         # it went out
                    sent += 1
                if not r['ok']:
                    errors.append({'capability': cap_name, 'code': r['code'], 'message': r['message']})
                    break
                points += r['points']
            if errors:
                continue
        if cap.get('units_check') and points:
            why = units_problem(source, points, cur)
            if why:                        # never stored: a wrong currency would price every card wrong
                from core import fetch_status
                fetch_status.note_error(source, cap_name, 'units')
                errors.append({'capability': cap_name, 'code': 'units', 'message': why})
                continue
        db.set_setting(_last_key(source, cap_name), ts)
        _remember_pictures(points)
        mark_seen(source, [p['market_hash_name'] for p in points if p['kind'] == 'ask'], ts)
        if got is None and not (cap.get('batch') or {}).get('max'):
            # One answer holds the whole market (Waxpeer): keep every item, so
            # any item's chart has this marketplace's line. Beyond what you
            # hold or watch, a price equal to the last stored one is skipped
            # (charts draw that stretch flat): the history stays small.
            last_seen = _latest(source)
            rows = [p for p in points if p['market_hash_name'] in names
                    or last_seen.get((p['market_hash_name'], p['kind'], p['window'])) != p['price']]
            if cap.get('history') == 'tracked':
                # 1 Nov 2026: a marketplace added for its prices (Market.CSGO, White.market,
                # LIS-SKINS, CS.Deals, ShadowPay) keeps a history only for what you hold
                # or watch; every other item keeps just its latest price (Market Search,
                # Browse), so four more whole markets don't add Waxpeer's ~330,000 rows a day.
                store_latest(source, [p for p in rows if p['market_hash_name'] not in names], ts, cur)
                rows = [p for p in rows if p['market_hash_name'] in names]
        else:
            rows = [p for p in points if p['market_hash_name'] in names]
        store_points(source, rows, ts, cur)
        stored += len(rows)
    if not errors:
        errors += _refresh_fees(m, source)
    curs = _currencies(source) - {cur}
    got = fx.ensure(curs, cur) if curs else {}
    s = summary(source=source)
    if errors:
        msg = errors[0]['message']
    elif sent == 0 and not stored and _per_item(m):
        msg = (f"{m['title']} prices are read by themselves, a few held items at a time (one request per item), "
               "so Update prices doesn't ask it.")
    elif sent == 0 and not stored:
        msg = f"{m['title']} prices are cached for a few minutes; nothing new to ask yet."
    else:
        msg = f"Valued {s['valued']} of {s['holdings']} holdings from {m['title']}."
    bad = [b for b, st in got.items() if st in ('failed', 'held', 'unsupported')]
    if bad and not errors:
        msg += (f" No new {'/'.join(bad)} exchange rate from Frankfurter right now: "
                + ('the last one is used, with its date.' if all(fx.rate(b, cur) for b in bad)
                   else 'those values stay in their own currency.'))
    return {'ok': not errors, 'requests': sent, 'stored': stored, 'message': msg, 'errors': errors, **s}


def refresh_best():
    """Update prices on Best price (final audit, 2026-10-11): the Portfolio's
    default view sent 'best', which no marketplace is, so the button failed.
    Best price values each holding at its own best ticked marketplace, so
    this asks each ticked marketplace that has prices, as if each were picked:
    (a keyed one is ticked only with its key saved); never Steam, nor one read
    an item at a time (both read by themselves).
    -> {ok, requests, stored, message, errors, asked: [{id, title, ok, message}]}"""
    from marketplaces import markets
    asked, sent, stored, errors = [], 0, 0, []
    for s in markets.shown(price_sources()):
        if s['id'] == 'steam' or _per_item(registry.get(s['id']) or {}):
            continue
        r = refresh(s['id'])
        sent += int(r.get('requests') or 0)
        stored += int(r.get('stored') or 0)
        errors += r.get('errors') or []
        asked.append({'id': s['id'], 'title': s['title'], 'ok': bool(r.get('ok')), 'message': r.get('message') or ''})
    if not asked:
        msg = 'No ticked marketplace can be asked: tick one in Settings, or add its key.'
    else:
        titles = [a['title'] for a in asked]
        names = titles[0] if len(titles) == 1 else ', '.join(titles[:-1]) + ' and ' + titles[-1]
        msg = f'Best price: asked {names}. ' + ' '.join(
            a['message'] if a['ok'] else f"{a['title']}: {a['message']}" for a in asked)
    return {'ok': bool(asked) and all(a['ok'] for a in asked), 'requests': sent, 'stored': stored,
            'message': msg, 'errors': errors, 'asked': asked}


STORE_CHUNK = 100


def store_points(source, points, ts, cur):
    """Save one answer's prices, in name order, STORE_CHUNK rows a write.
    Waxpeer's whole market (27k rows) as one write held the database for
    9-18 s on the SD card (measured 25 Oct 2026), longer than any other
    write waited then (busy_timeout 5 s), so pages failed with "database is
    locked". Measured on a copy: 500 a write still kept another write
    waiting 3 s, 100 a write 0.05 s, for about the same total time."""
    rows = sorted(((p['market_hash_name'], source, p['kind'], p['window'], ts, p['price'],
                    (p['currency'] or cur).upper(), p['quantity'], p['volume']) for p in points),
                  key=lambda r: r[0])
    conn = db.connect()
    try:
        for k in range(0, len(rows), STORE_CHUNK):
            with conn:
                conn.executemany(
                    'INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity, volume) '
                    'VALUES (?,?,?,?,?,?,?,?,?)', rows[k:k + STORE_CHUNK])
    finally:
        conn.close()


def store_latest(source, points, ts, cur):
    """An item's latest price only, with no history row (a manifest's
    `history: "tracked"`): price_latest, as the price_points trigger would
    write it, with id 0 (no row of price_points backs it, so compacting or
    deleting points never touches it). An item you hold or watch is stored
    with store_points as before, so its chart grows. STORE_CHUNK rows a write."""
    rows = sorted(((p['market_hash_name'], source, p['kind'], '-' if p['window'] is None else 'w:' + str(p['window']),
                    p['window'], int(ts), p['price'], (p['currency'] or cur).upper(), p['quantity'], p['volume'])
                   for p in points), key=lambda r: r[0])
    conn = db.connect()
    try:
        for k in range(0, len(rows), STORE_CHUNK):
            with conn:
                conn.executemany(
                    'INSERT INTO price_latest (market_hash_name, source, kind, wkey, id, win, ts, price, currency, quantity, volume) '
                    'VALUES (?,?,?,?,0,?,?,?,?,?,?) ON CONFLICT (market_hash_name, source, kind, wkey) DO UPDATE SET '
                    'id=0, win=excluded.win, ts=excluded.ts, price=excluded.price, currency=excluded.currency, '
                    'quantity=excluded.quantity, volume=excluded.volume WHERE excluded.ts >= price_latest.ts',
                    rows[k:k + STORE_CHUNK])
    finally:
        conn.close()


# 1 Nov 2026: a list whose docs don't state its currency (LIS-SKINS, ShadowPay),
# or any new one, is checked against the other marketplaces before it is stored.
UNITS_SAMPLE = 600            # items compared
UNITS_MIN_ITEMS = 30          # fewer in common: too few to judge
UNITS_MIN_GBP = 0.5           # cheaper references are skipped: rounding dominates them
UNITS_RANGE = (0.5, 2.0)      # median ratio to the others: a wrong currency is 0.01x, 80x, 7x...


def units_problem(source, points, cur):
    """None when the list's prices, in GBP, sit with the other marketplaces'
    latest asks for the same items (median ratio within UNITS_RANGE), else
    why not, said plainly. Reads the store only."""
    import statistics
    import zlib
    from marketplaces import registry
    title = (registry.get(source) or {}).get('title') or source
    asks = {}
    for p in points:
        if p['kind'] == 'ask' and p['price'] and p['price'] > 0:
            n = p['market_hash_name']
            if n not in asks or p['price'] < asks[n][0]:
                asks[n] = (p['price'], (p['currency'] or cur).upper())
    # a fixed spread of the list (not its first names, all one letter's): the same sample every read
    names = sorted(asks, key=lambda n: zlib.crc32(n.encode('utf-8')))[:UNITS_SAMPLE * 4]
    rates = {}

    def gbp(price, c):
        if c not in rates:
            rates[c] = 1.0 if c == 'GBP' else (fx.rate(c, 'GBP') or {}).get('rate')
        return price * rates[c] if rates[c] else None

    ref = {}
    conn = db.connect()
    try:
        for i in range(0, len(names), 400):
            chunk = names[i:i + 400]
            for n, price, c in conn.execute(
                    "SELECT market_hash_name, price, currency FROM price_latest WHERE kind='ask' AND source<>? AND "
                    'ts>=? AND price>0 AND market_hash_name IN (%s)' % ','.join('?' * len(chunk)),
                    [source, int(clock.now()) - 3 * 86400] + chunk):
                v = gbp(price, (c or 'GBP').upper())
                if v is not None and v >= UNITS_MIN_GBP:
                    ref.setdefault(n, []).append(v)
    finally:
        conn.close()
    ratios = []
    for n, vs in ref.items():
        mine = gbp(*asks[n])
        if mine:
            ratios.append(mine / statistics.median(vs))
        if len(ratios) >= UNITS_SAMPLE:
            break
    if len(ratios) < UNITS_MIN_ITEMS:
        cap = (((registry.get(source) or {}).get('capabilities') or {}).get('prices') or {})
        if cap.get('currency_documented') is not False:
            return None                   # its docs state the currency: only a clear mismatch holds it back
        return (f"{title}'s prices can't be checked against the other marketplaces yet (only {len(ratios)} items "
                'in common), so they are not used until they can be.')
    r = statistics.median(ratios)
    if not UNITS_RANGE[0] <= r <= UNITS_RANGE[1]:
        return (f"{title}'s prices are {r:.2f} times the other marketplaces' for the same {len(ratios)} items, so they "
                "don't look like the currency its list was taken to be in; they are not used. It is checked again "
                'on the next read.')
    return None


def mark_seen(source, names, ts):
    """A read answered for these items at ts: their latest stored price is
    confirmed then, even where it wasn't saved again (unchanged). Market
    Search counts a price fresh from that time (best.rows_from_store)."""
    rows = [(source, n, int(ts)) for n in set(names) if n]
    if not rows:
        return
    conn = db.connect()
    try:
        with conn:
            conn.executemany('INSERT INTO price_seen (source, market_hash_name, ts) VALUES (?,?,?) '
                             'ON CONFLICT(source, market_hash_name) DO UPDATE SET ts=MAX(ts, excluded.ts)', rows)
    finally:
        conn.close()


def mark_unlisted(source, asked, answered, ts):
    """A name-batched read (DMarket) was asked for `asked` at ts and answered
    for `answered`: the rest have nothing listed now (marketplaces/asking.py:
    none listed), the answered ones lose that mark."""
    answered = set(answered)
    gone = [(source, n, int(ts)) for n in set(asked) - answered if n]
    conn = db.connect()
    try:
        with conn:
            if gone:
                conn.executemany('INSERT INTO price_unlisted (source, market_hash_name, ts) VALUES (?,?,?) '
                                 'ON CONFLICT(source, market_hash_name) DO UPDATE SET ts=MAX(ts, excluded.ts)', gone)
            back_all = sorted(answered)
            for k in range(0, len(back_all), 400):
                back = back_all[k:k + 400]
                conn.execute('DELETE FROM price_unlisted WHERE source=? AND market_hash_name IN (%s)'
                             % ','.join('?' * len(back)), [source] + back)
    finally:
        conn.close()


def unlisted(source, names=None):
    """{name: when a read was asked for it and left it out} for one source."""
    conn = db.connect()
    try:
        if names is None:
            return dict(conn.execute('SELECT market_hash_name, ts FROM price_unlisted WHERE source=?', (source,)))
        names, out = sorted({n for n in names if n}), {}
        for i in range(0, len(names), 400):
            chunk = names[i:i + 400]
            out.update(conn.execute('SELECT market_hash_name, ts FROM price_unlisted WHERE source=? AND market_hash_name '
                                    'IN (%s)' % ','.join('?' * len(chunk)), [source] + chunk))
        return out
    finally:
        conn.close()


def seen(source, names=None):
    """{name: when a read last confirmed its price} for one source; every
    name it has when names is None."""
    conn = db.connect()
    try:
        if names is None:
            return dict(conn.execute('SELECT market_hash_name, ts FROM price_seen WHERE source=?', (source,)))
        names = sorted({n for n in names if n})
        out = {}
        for i in range(0, len(names), 400):
            chunk = names[i:i + 400]
            out.update(conn.execute('SELECT market_hash_name, ts FROM price_seen WHERE source=? AND market_hash_name '
                                    'IN (%s)' % ','.join('?' * len(chunk)), [source] + chunk))
        return out
    finally:
        conn.close()


def _remember_pictures(points):
    """The pictures phase: a reply that carries item pictures (Waxpeer's
    whole-market list, `img`) fills the picture memory for names it has no
    picture for yet: Steam's image servers, or Waxpeer's own (shown only as a
    copy kept on the Pi). Never raises."""
    try:
        from steam import icons
        icons.remember(((p['market_hash_name'], icons.picture_source(p.get('icon')))
                        for p in points if p.get('icon')), replace=False)
    except Exception as e:                 # a picture must never break a price refresh
        print(f'[PRICES] pictures not remembered: {type(e).__name__}: {e}', flush=True)


def _per_item(m):
    return bool(((m.get('capabilities') or {}).get('prices') or {}).get('per_item'))


def _currencies(source):
    conn = db.connect()
    try:
        # 1 Nov 2026: with the latest prices store_latest keeps outside price_points
        return {r[0] for r in conn.execute('SELECT DISTINCT currency FROM price_points WHERE source=? UNION '
                                           'SELECT DISTINCT currency FROM price_latest WHERE source=?', (source, source))
                if r[0]}
    finally:
        conn.close()


def _fees_key(source):
    return f'fees.{source}'


def _refresh_fees(m, source):
    """Read the marketplace's documented fee endpoint (DMarket's
    customized-fees) and keep it. -> [] or [error]"""
    cap = (m.get('capabilities') or {}).get('fees')
    if not cap:
        return []
    r = client.fetch(source, 'fees', key=keys.get(source) if cap.get('auth') else None)
    if not r['ok']:
        return [{'capability': 'fees', 'code': r['code'], 'message': r['message']}]
    d = r['data'] if isinstance(r['data'], dict) else {}

    def pct(v):
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        return round(f * 100, 4) if 0 <= f < 1 else None

    default = d.get('defaultFee') or {}
    reduced = [{'title': x.get('title'), 'pct': pct(x.get('fraction')), 'min_price': x.get('minPrice'),
                'max_price': x.get('maxPrice'), 'expires_at': x.get('expiresAt')}
               for x in d.get('reducedFees') or [] if isinstance(x, dict) and x.get('title')]
    keep = {'default_pct': pct(default.get('fraction')), 'min_amount': default.get('minAmount'),
            'reduced': reduced, 'ts': int(clock.now())}
    if keep['default_pct'] is None:
        return [{'capability': 'fees', 'code': 'http_error',
                 'message': f"{m['title']} sent a fee list without a default fee; no after-fees figure."}]
    _save_fees(source, json.dumps(keep))
    return []


def keep_account_fee(source, data):
    """A per-account fee the key check returned (Waxpeer's GET /v1/user
    `sell_fees`, the fraction paid out: 0.95 = a 5% fee), kept as the
    source's fee with where it came from. A check that returns none, or a
    value outside (0, 1], removes the kept one: never a guessed fee."""
    m = registry.get(source) or {}
    spec = ((m.get('capabilities') or {}).get('whoami') or {}).get('account_fee')
    if not spec:
        return None
    v = data
    for part in spec['field'].split('.'):
        v = v.get(part) if isinstance(v, dict) else None
    try:
        frac = float(v) if not isinstance(v, bool) else None
    except (TypeError, ValueError):
        frac = None
    if frac is None or not (0 < frac <= 1):
        _save_fees(source, '')
        return None
    field = spec['field'].split('.')[-1]
    keep = {'default_pct': round((1 - frac) * 100, 4), 'reduced': [], 'ts': int(clock.now()),
            'account': True, 'field': field, 'raw': frac}
    _save_fees(source, json.dumps(keep))
    return keep


FEES_KEEP_S = 5
_fees_raw = {}           # source -> (monotonic time read, the stored setting)


def _save_fees(source, value):
    db.set_setting(_fees_key(source), value)
    _fees_raw.pop(source, None)


def fees_for(source):
    """The fee list last read from the marketplace's own API, or None. Kept
    FEES_KEEP_S: a page values every item on every marketplace, and each asked
    for it from the database again (462 reads, 0.5 s of the Inventory's
    prices on a copy, 26 Oct 2026); saving a new list drops it."""
    now = time.monotonic()
    kept = _fees_raw.get(source)
    if kept and now - kept[0] < FEES_KEEP_S:
        raw = kept[1]
    else:
        raw = db.get_setting(_fees_key(source))
        _fees_raw[source] = (now, raw)
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def points(name, source=None):
    conn = db.connect()
    try:
        # the latest of each series: price_latest (db.py, 32); reading every
        # price ever recorded for the item was most of the flags check's 9 s
        q = 'SELECT * FROM price_latest WHERE market_hash_name=?'
        args = [name]
        if source:
            q += ' AND source=?'
            args.append(source)
        rows = conn.execute(q + ' ORDER BY ts DESC, id DESC', args).fetchall()
    finally:
        conn.close()
    seen, out = set(), []
    for r in rows:                                   # the latest of each (source, kind, window)
        k = (r['source'], r['kind'], r['win'])
        if k in seen:
            continue
        seen.add(k)
        out.append({'source': r['source'], 'kind': r['kind'], 'window': r['win'], 'ts': r['ts'],
                    'price': r['price'], 'currency': r['currency'], 'volume': r['volume'],
                    'quantity': r['quantity']})
    return out


def value_of(names, source='skinport', corrected=True):
    """{name: {price, currency, basis, kind, window, ts, source} or None} per
    unit, from ONE source's reads only: values are never mixed across
    marketplaces. A price the user corrected (a flag, portfolio/flags.py) is
    used instead of the read it corrects, while that read is the latest;
    corrected=False gives the raw reads (the flag scan)."""
    names = list({n for n in names if n})
    if not names:
        return {}
    conn = db.connect()
    try:
        rows = conn.execute(                     # each series' latest: price_latest (db.py, 32)
            'SELECT * FROM price_latest WHERE source=? AND market_hash_name IN (%s)' % ','.join('?' * len(names)),
            [source] + names).fetchall()
    finally:
        conn.close()
    latest = {}
    for r in rows:
        latest[(r['market_hash_name'], r['kind'], r['win'])] = r
    title = registry.title(source)
    out = {}
    for n in names:
        out[n] = None
        for kind, win, basis in LADDER:
            basis = basis.format(title=title)
            r = latest.get((n, kind, win))
            if r is None or (kind == 'sale_agg' and not r['volume']):
                continue
            out[n] = {'price': r['price'], 'currency': r['currency'], 'basis': basis, 'kind': kind,
                      'window': win, 'ts': r['ts'], 'source': source}
            break
    if corrected:
        from portfolio import flags
        for n, fix in flags.price_fixes(source).items():
            v = out.get(n)
            if v and v['ts'] == fix['ts'] and abs(v['price'] - fix['price']) < 1e-9:
                out[n] = {**v, 'price': fix['value'], 'corrected': True, 'flag_id': fix['id'],
                          'basis': f"your correction ({v['basis']} said {money(v['price'], v['currency'])})"}
        _hold_odd(out, source, title)        # after your corrections: a corrected price is never held back
        _hold_far(out, source, title)
        _cap(out, source, title)
    return out


def _cap(out, source, title):
    """24 Oct 2026 (asking price step 4): worth takes this marketplace's
    listing from the Asking price (marketplaces/asking.caps). You can't sell
    above the cheapest listing already there, so a sale median above it (when
    it is listed, up to date and not odd) is valued at that listing instead;
    a value from a listing the marketplace no longer has keeps its figure and
    says so (none_listed). Your corrections are never touched."""
    from marketplaces import asking
    names = [n for n, v in out.items() if v and not v.get('corrected')]
    if not names:
        return
    cap = asking.caps(names, source)
    rates = {}
    for n in names:
        a, v = cap.get(n), out[n]
        if not a:
            continue
        if v['kind'] == 'ask':
            if a['why'] == 'none listed':
                out[n] = {**v, 'none_listed': True, 'basis': f"{v['basis']} (none listed now)"}
            continue
        if a['why'] or not a['price']:
            continue
        cur = (v['currency'] or 'GBP').upper()
        if cur not in rates:
            rates[cur] = 1.0 if cur == 'GBP' else (fx.rate(cur, 'GBP') or {}).get('rate')
        if not rates[cur]:
            continue
        ask = round(a['price'] / rates[cur], 4)
        if ask < v['price'] - 1e-9:
            out[n] = {**v, 'price': ask, 'capped': {'sale': v['price'], 'ask': ask},
                      'basis': f"{title} cheapest listing ({v['basis'].replace(title + ' ', '', 1)} "
                               f"{money(v['price'], v['currency'])})"}


# 21 Oct 2026 (owner): one odd price can't throw off a day's figure. A fresh
# latest read ODD_X times above or below its own series' median of the week
# before is held back -- the item is valued at that median, and its value says
# so ('held') -- unless the other marketplaces back it: the read is nearer the
# median of their fresh prices than the week's median is (so a real move that
# every marketplace made stays, even where they disagree among themselves).
# Seen live: four Waxpeer listings of a 0.02 sticker, the cheapest 24.29.
ODD_X = 4.0
ODD_WEEK_S = 8 * 86400
ODD_GAP_S = 12 * 3600          # the week before: reads at least this much older than the latest
ODD_FRESH_S = 48 * 3600        # only a fresh read is judged, against other marketplaces' fresh reads


def _hold_odd(out, source, title):
    import math
    import statistics
    now = int(clock.now())
    names = [n for n, v in out.items() if v and not v.get('corrected') and v['ts'] >= now - ODD_FRESH_S]
    if not names:
        return
    conn = db.connect()
    try:
        # only the series each value came from (the rest were skipped below):
        # by kind and window, so the index (name, source, kind, ts) finds them
        # (every kind's week was read, 0.4 s of the Portfolio card, 26 Oct 2026)
        by_series = {}
        for n in names:
            by_series.setdefault((out[n]['kind'], out[n]['window']), []).append(n)
        past = []
        for (kind, win), ns in by_series.items():
            for i in range(0, len(ns), 500):
                chunk = ns[i:i + 500]
                past += conn.execute('SELECT market_hash_name, kind, win, ts, price, currency FROM price_points '
                                     'WHERE source=? AND kind=? AND win IS ? AND ts>=? AND ts<=? '
                                     'AND market_hash_name IN (%s)' % ','.join('?' * len(chunk)),
                                     [source, kind, win, now - ODD_FRESH_S - ODD_WEEK_S, now - ODD_GAP_S] + chunk).fetchall()
        week = {}
        for r in past:
            v = out[r['market_hash_name']]
            if (r['kind'], r['win']) == (v['kind'], v['window']) and r['currency'] == v['currency'] \
                    and v['ts'] - ODD_WEEK_S <= r['ts'] <= v['ts'] - ODD_GAP_S:
                week.setdefault(r['market_hash_name'], []).append(r['price'])
        odd = {}
        for n, ps in week.items():
            ref, now_p = statistics.median(ps), out[n]['price']
            if len(ps) >= 2 and ref > 0 and now_p > 0 and not (1 / ODD_X <= now_p / ref <= ODD_X):
                odd[n] = ref
        if not odd:
            return
        q = ','.join('?' * len(odd))
        # 20 Nov 2026 (stage 6): each other marketplace's latest read comes from price_latest (one row a
        # series), not 2 days of raw points: those were 20 of the Portfolio's 54 s when the database was not
        # in memory (each held item has 10-13k raw rows; the name-only index search read them all). The same
        # rows in the same order (ts, then id: the latest of a series that wins a tie), so the same answer.
        others = conn.execute('SELECT market_hash_name, source, ts, price, currency FROM price_latest '
                              'WHERE source<>? AND ts>=? AND market_hash_name IN (%s) ORDER BY ts, id' % q,
                              [source, now - ODD_FRESH_S] + list(odd)).fetchall()
    finally:
        conn.close()
    rates = {}

    def gbp(p, cur):
        cur = (cur or 'GBP').upper()
        if cur == 'GBP':
            return p
        if cur not in rates:
            r = fx.rate(cur, 'GBP')
            rates[cur] = r['rate'] if r else None
        return p * rates[cur] if rates[cur] else None
    latest = {}                                   # each other marketplace's latest fresh read of the item
    for r in others:
        latest[(r['market_hash_name'], r['source'])] = gbp(r['price'], r['currency'])
    for n, ref in odd.items():
        v = out[n]
        mine, ref_g = gbp(v['price'], v['currency']), gbp(ref, v['currency'])
        theirs = [o for (m, _), o in latest.items() if m == n and o]
        if mine and ref_g and theirs:
            them = statistics.median(theirs)
            if abs(math.log(mine / them)) < abs(math.log(ref_g / them)):
                continue                          # the others moved too: a real move
        out[n] = {**v, 'price': round(ref, 4), 'held': {'read': v['price'], 'ts': v['ts'], 'median': round(ref, 4)},
                  'basis': f"{title}'s price over the week before ({money(ref, v['currency'])}): its latest read, "
                           f"{money(v['price'], v['currency'])}, is far from it and the other marketplaces don't "
                           "agree, so it is held back"}


# 13 Dec 2026 (owner): a price far above every other marketplace is held back too. _hold_odd
# needs the item's own week of history, so it missed a first-ever read (a CSFloat ask of
# GBP 986 on a Souvenir Glock a token gave you, Waxpeer's last price GBP 149) and a bad
# read that had stood for weeks (a GBP 190 charm worth 0.50 everywhere). A read FAR_X or more
# above the median of the other marketplaces' latest reads (each at most FAR_AGE_S old,
# at least one of them), and at least FAR_MIN_GBP above it, is valued at that median
# instead, and its value says so ('held', why 'others'). Only the high side: a low read is
# never worth more than the truth.
FAR_X = 4.0
FAR_MIN_GBP = 5.0
FAR_AGE_S = 30 * 86400


def _hold_far(out, source, title):
    import statistics
    now = int(clock.now())
    names = [n for n, v in out.items() if v and not v.get('corrected') and not v.get('held')]
    if not names:
        return
    conn = db.connect()
    try:
        others = []
        for i in range(0, len(names), 500):
            chunk = names[i:i + 500]
            others += conn.execute('SELECT market_hash_name, source, ts, price, currency FROM price_latest '
                                   'WHERE source<>? AND ts>=? AND price>0 AND market_hash_name IN (%s) ORDER BY ts, id'
                                   % ','.join('?' * len(chunk)), [source, now - FAR_AGE_S] + chunk).fetchall()
    finally:
        conn.close()
    rates = {}

    def rate(cur):
        cur = (cur or 'GBP').upper()
        if cur not in rates:
            rates[cur] = 1.0 if cur == 'GBP' else (fx.rate(cur, 'GBP') or {}).get('rate')
        return rates[cur]
    latest = {}
    for r in others:
        k = rate(r['currency'])
        if k:
            latest[(r['market_hash_name'], r['source'])] = r['price'] * k
    by_name = {}
    for (n, _), g in latest.items():
        by_name.setdefault(n, []).append(g)
    for n, v in list(out.items()):
        theirs = by_name.get(n)
        k = rate(v['currency']) if v and theirs else None
        if not k or v.get('corrected') or v.get('held'):
            continue
        them = statistics.median(theirs)
        mine = v['price'] * k
        if them > 0 and mine >= FAR_X * them and mine - them >= FAR_MIN_GBP:
            ref = round(them / k, 4)
            out[n] = {**v, 'price': ref, 'held': {'read': v['price'], 'ts': v['ts'], 'median': ref, 'why': 'others'},
                      'basis': f"the other marketplaces' price ({money(ref, v['currency'])}): {title}'s latest read, "
                               f"{money(v['price'], v['currency'])}, is {mine / them:.0f} times theirs, so it is held back"}


def money(v, cur):
    sign = {'GBP': '£', 'USD': '$', 'EUR': '€'}.get((cur or 'GBP').upper())
    return f'{sign}{v:,.2f}' if sign else f'{v:,.2f} {cur}'


def summary(steamid=None, source='skinport'):
    conn = db.connect()
    try:
        q = 'SELECT market_hash_name, quantity FROM holdings WHERE quantity>0'
        args = []
        if steamid:
            q += ' AND steamid=?'
            args.append(steamid)
        rows = conn.execute(q, args).fetchall()
    finally:
        conn.close()
    vals = value_of([r['market_hash_name'] for r in rows], source)
    valued = [r for r in rows if vals.get(r['market_hash_name'])]
    total = round(sum(vals[r['market_hash_name']]['price'] * r['quantity'] for r in valued), 2)
    cur = next((v['currency'] for v in vals.values() if v), None) or currency()
    return {'valued': len(valued), 'holdings': len(rows), 'value_total': total, 'currency': cur}
