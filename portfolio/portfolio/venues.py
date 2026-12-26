"""portfolio/venues.py -- your own trades, read from the marketplaces you trade on (v1.2 steps 6 and 7).

Settings -> Marketplaces has an "I trade here" switch per marketplace. It
turns on only after that marketplace's key check passed (the check is what
shows the account is yours). CSFloat is a MANUAL venue: its docs publish no
history endpoint ("CSFloat doesn't publish your sales history"), so nothing
is read; its switch only adds the "Sold on CSFloat?" group to Changes.

Reads (the manifests' documented `trades` / `purchases` capabilities, all
through marketplaces/client.py -> core/http.py, the fakes in tests):

  skinport  GET  /v1/account/transactions   newest first, page by page, stops
                                            at the first transaction already stored
  dmarket   GET  user-offers/closed (sales), user-targets/closed (purchases),
                 signed, from the last stored close time on
  waxpeer   POST /v1/my-history             from the last stored date on

Each request waits for the capability's own labelled limit (`own_limit`,
none of these are documented) and core/http.py's waits still apply. Stored
history is never asked for again: the next read starts where the last ended.

Matching is by Steam asset id only, never by name:
  a purchase -> the held copy with that asset id (or, with Steam's trade
                history, the asset id it got when delivered to you): the copy
                is tagged (bought_source, bought_at) and its cost becomes a
                PROPOSAL with source 'venue' (applied only when you tap)
  a sale     -> the inventory change of the copy that left: proposed in
                Changes as "Sold on <marketplace>" with its price and fee
                (portfolio/confirmations.py), confirmed only when you tap

NOTHING DROPPED (the owner's rule): every row is stored. One that matches no copy,
can't be read, or rests on an inference (a Skinport `credit` read as a sale)
is listed here and flagged (portfolio/flags.py); dismiss and Undo there.
"""
import datetime
import json
import math
import time

from core import clock, db, scheduler
from marketplaces import client, keys, registry

STATE = 'venues.trading'
TICK_S = 3600
MAX_REQUESTS = 3                  # per capability per tick
CAPS = ('trades', 'purchases')
SOURCE = 'venue'
CREDIT_INFERRED = ("Skinport's docs list a 'credit' transaction but don't say it is a sale: it is read as "
                   'one. Check it, and dismiss this flag if it is right.')
MANUAL_NOTE = "CSFloat doesn't publish your sales history"


def _sleep(seconds):
    time.sleep(seconds)


def _now():
    return int(clock.now())


# ── which marketplaces you trade on ──────────────────────────────────────

def venue_ids():
    out = []
    for mid, m in registry.load_all().items():
        caps = m.get('capabilities') or {}
        if any(caps.get(c) for c in CAPS) or m.get('manual_trades'):
            out.append(mid)
    return sorted(out)


def _manual(mid):
    return bool((registry.get(mid) or {}).get('manual_trades'))


def _saved():
    try:
        s = json.loads(db.get_setting(STATE) or '{}')
    except ValueError:
        s = {}
    return s if isinstance(s, dict) else {}


def trading():
    """{mid: {on, steamids (None = every account), manual}}"""
    s = _saved()
    return {mid: {'on': bool((s.get(mid) or {}).get('on')), 'steamids': (s.get(mid) or {}).get('steamids'),
                  'manual': _manual(mid)} for mid in venue_ids()}


def _key_ok(mid):
    st = keys.status(mid)
    return st['saved'] and st['last_check_result'] == 'ok'


def set_trading(mid, on, steamids=None):
    if mid not in venue_ids():
        return {'ok': False, 'error': 'Pick a marketplace from the list.'}
    if on and not _manual(mid) and not _key_ok(mid):
        title = registry.get(mid)['title']
        return {'ok': False, 'error': f'Check your {title} key first: "I trade here" turns on after the key '
                                      'check passes (it shows the account is yours).'}
    s = _saved()
    s[mid] = {'on': bool(on), 'steamids': [str(x) for x in steamids] if steamids else None}
    db.set_setting(STATE, json.dumps(s))
    return {'ok': True}


def trades_on(mid, steamid):
    t = trading().get(mid) or {}
    return bool(t.get('on')) and (not t.get('steamids') or str(steamid) in t['steamids'])


# ── reading the replies ──────────────────────────────────────────────────

def _ts(v):
    """Unix seconds (or ms) as a number or text, or an ISO date -> int, else None."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)) or (isinstance(v, str) and v.strip().replace('.', '', 1).isdigit()):
        x = float(v)
        if not math.isfinite(x) or x <= 0:
            return None
        return int(x / 1000) if x > 1e12 else int(x)
    try:
        d = datetime.datetime.fromisoformat(str(v).strip().replace('Z', '+00:00'))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=datetime.timezone.utc)
    return int(d.timestamp())


def _iso(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')


def _money(v, scale=1.0):
    """A price as a number, text, or {Amount, Currency} -> (amount, currency)."""
    cur = None
    if isinstance(v, dict):
        cur = v.get('Currency') or v.get('currency')
        v = v.get('Amount', v.get('amount'))
    if v is None or isinstance(v, bool):
        return None, cur
    try:
        x = float(v) / scale
    except (TypeError, ValueError):
        return None, cur
    return (round(x, 2) if math.isfinite(x) else None), cur


def _rows_of(data, *names):
    for n in names:
        rows = client.dig(data, n)
        if isinstance(rows, list):
            return rows
    return []


def _row(kind, asset_id, name, price, fee, cur, at, status, raw_id, raw, inferred=None):
    problem = None
    if price is None and kind in ('buy', 'sell'):
        problem = 'no price the app can read'
    elif at is None:
        problem = 'no date the app can read'
    elif kind in ('buy', 'sell') and not asset_id:
        problem = 'no Steam asset id, so it cannot be matched to a copy'
    return {'kind': kind, 'asset_id': str(asset_id or ''), 'name': name, 'price': price, 'fee': fee,
            'currency': (cur or 'USD').upper(), 'at': at, 'status': None if status is None else str(status),
            'raw_id': str(raw_id), 'inferred': inferred, 'problem': problem, 'raw': json.dumps(raw)[:2000]}


def parse(mid, cap, data):
    """One reply -> [rows]. Every row is kept, readable or not."""
    out = []
    if mid == 'skinport':
        for t in _rows_of(data, 'data'):
            typ = t.get('type')
            at = _ts(t.get('created_at'))
            kind = {'purchase': 'buy', 'credit': 'sell'}.get(typ, 'other')
            items = t.get('items') or []
            if kind == 'other' or not items:
                r = _row(kind, '', None, _money(t.get('amount'))[0], _money(t.get('fee'))[0], t.get('currency'),
                         at, t.get('status'), t.get('id'), t)
                r['problem'] = r['problem'] if kind != 'other' else f"not a trade (Skinport type '{typ}')"
                if kind != 'other' and not items:
                    r['problem'] = 'no items listed in this transaction'
                out.append(r)
                continue
            for it in items:
                price, cur = _money(it.get('amount'))
                fee = _money(t.get('fee'))[0] if kind == 'sell' and len(items) == 1 else None
                out.append(_row(kind, it.get('asset_id'), it.get('market_hash_name'), price, fee,
                                it.get('currency') or t.get('currency'), at, t.get('status'), t.get('id'),
                                {**t, 'items': [it]}, CREDIT_INFERRED if kind == 'sell' else None))
    elif mid == 'dmarket':
        for t in _rows_of(data, 'Trades', 'objects', 'items'):
            price, cur = _money(t.get('Price'))
            fee = _money(t.get('Fee'))[0] if cap == 'trades' else None
            at = _ts(t.get('OfferClosedAt') if cap == 'trades' else t.get('ClosedAt'))
            r = _row('sell' if cap == 'trades' else 'buy', t.get('AssetID'), t.get('Title'), price, fee, cur or 'USD',
                     at, t.get('Status'), t.get('OfferID') or t.get('TargetID'), t)
            if r['status'] and r['status'] != 'successful' and not r['problem']:
                r['problem'] = f"DMarket says '{r['status']}': not counted as a done trade"
            out.append(r)
    elif mid == 'waxpeer':
        for t in _rows_of(data, 'trades', 'data.trades', 'data'):
            action = t.get('action')
            price = _money(t.get('price'), 1000.0)[0]
            give = _money(t.get('give_amount'), 1000.0)[0]
            fee = round(price - give, 2) if action == 'sell' and price is not None and give is not None else None
            r = _row({'buy': 'buy', 'sell': 'sell'}.get(action, 'other'), t.get('item_id'), t.get('name'), price, fee,
                     'USD', _ts(t.get('date') or t.get('created')), t.get('status'), t.get('id'), t,
                     ("Waxpeer's docs list price and give_amount but not what give_amount is: the fee is read "
                      'as their difference.') if fee else None)
            if r['kind'] == 'other' and not r['problem']:
                r['problem'] = f"not a buy or a sell (action '{action}')"
            out.append(r)
    return out


# ── storing and reading, incrementally ───────────────────────────────────

def _store(conn, mid, rows, now):
    new = 0
    for r in rows:
        new += conn.execute(
            'INSERT OR IGNORE INTO venue_trades (source, kind, asset_id, name, price, fee, currency, at, status, '
            'raw_id, inferred, problem, raw, fetched_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (mid, r['kind'], r['asset_id'], r['name'], r['price'], r['fee'], r['currency'], r['at'], r['status'],
             r['raw_id'], r['inferred'], r['problem'], r['raw'], now)).rowcount
    return new


def _last_at(conn, mid, kind):
    r = conn.execute('SELECT MAX(at) FROM venue_trades WHERE source=? AND kind=?', (mid, kind)).fetchone()
    return r[0]


def _known(conn, mid):
    return {r[0] for r in conn.execute('SELECT DISTINCT raw_id FROM venue_trades WHERE source=?', (mid,))}


def read(mid, cap_name, now=None):
    """Read one capability, from where the stored history ends. -> {ok, requests, new, message?}"""
    now = _now() if now is None else now
    m = registry.get(mid)
    cap = (m.get('capabilities') or {}).get(cap_name)
    key = keys.get(mid)
    own = cap.get('own_limit') or {}
    pause = math.ceil(own.get('per_s', 0) / max(1, own.get('requests', 1))) if own else 0
    sent = new = 0
    page, skip = 1, 0
    conn = db.connect()
    try:
        while sent < MAX_REQUESTS:
            if mid == 'waxpeer':
                r0 = conn.execute("SELECT MAX(at) FROM venue_trades WHERE source='waxpeer'").fetchone()[0]
                fill = {'skip': skip, 'since_iso': _iso(r0) if r0 else ''}
            elif mid == 'dmarket':
                fill = {'since': _last_at(conn, mid, 'sell' if cap_name == 'trades' else 'buy') or ''}
            else:
                fill = {'page': page}
            if sent and pause:
                _sleep(pause)
            res = client.fetch(mid, cap_name, key=key, fill=fill)
            sent += 1
            if not res['ok']:
                return {'ok': False, 'requests': sent, 'new': new, 'message': res['message']}
            rows = parse(mid, cap_name, res['data'])
            known = _known(conn, mid)
            with conn:
                new += _store(conn, mid, rows, now)
            if mid == 'skinport':
                pages = client.dig(res['data'], 'pagination.pages') or 1
                if not rows or any(r['raw_id'] in known for r in rows) or page >= int(pages):
                    break
                page += 1
            elif mid == 'waxpeer':
                if len(rows) < 50:
                    break
                skip += len(rows)
            elif len(rows) < 100:
                break
    finally:
        conn.close()
    db.set_setting(f'venues.{mid}.{cap_name}.last', now)
    return {'ok': True, 'requests': sent, 'new': new}


def tick(now=None):
    """Every marketplace you trade on with a passing key check: read its new
    trades, match them, propose. -> {mid: {requests, new, message?}}"""
    out = {}
    for mid, t in trading().items():
        if not t['on'] or t['manual']:
            continue
        if not _key_ok(mid):
            out[mid] = {'requests': 0, 'new': 0, 'message': 'key check not passed'}
            continue
        res = out[mid] = {'requests': 0, 'new': 0}
        for cap_name in CAPS:
            if not (registry.get(mid)['capabilities'] or {}).get(cap_name):
                continue
            r = read(mid, cap_name, now)
            res['requests'] += r['requests']
            res['new'] += r['new']
            if not r['ok']:
                res['message'] = r['message']
                break
    match()
    propose()
    return out


def job():
    return tick()


scheduler.register('venues.trades', TICK_S, job)


# ── matching by asset id ─────────────────────────────────────────────────

def _delivered(conn):
    """Steam's trade history (optional, step 7): {asset id on the other side: the asset id you got}."""
    return {r['asset_id']: r['new_asset_id'] for r in conn.execute(
        "SELECT asset_id, new_asset_id FROM steam_trades WHERE direction='received' AND new_asset_id IS NOT NULL")}


def match():
    """Match every stored, readable trade to its copy by asset id. Local data only."""
    conn = db.connect()
    try:
        delivered = _delivered(conn)
        chosen = {x[0] for x in conn.execute("SELECT trade_id FROM venue_suggestions WHERE status='applied'")}
        with conn:
            for r in conn.execute("SELECT * FROM venue_trades WHERE problem IS NULL AND kind IN ('buy','sell')"
                                  ).fetchall():
                if r['kind'] == 'buy' and r['id'] in chosen:
                    continue                                   # v1.2.1: you applied a same-day suggestion
                if r['kind'] == 'buy':
                    ids = {r['asset_id'], delivered.get(r['asset_id'])} - {None, ''}
                    hits = conn.execute('SELECT steamid, asset_id, bought_source FROM holding_assets WHERE asset_id IN '
                                        f"({','.join('?' * len(ids))})", tuple(ids)).fetchall()
                else:
                    hits = conn.execute("SELECT DISTINCT steamid, asset_id FROM inventory_changes WHERE change='gone' "
                                        'AND asset_id=?', (r['asset_id'],)).fetchall()
                if len(hits) != 1:
                    if r['matched']:
                        conn.execute('UPDATE venue_trades SET matched=NULL, steamid=NULL WHERE id=?', (r['id'],))
                    continue
                h = hits[0]
                conn.execute('UPDATE venue_trades SET matched=?, steamid=? WHERE id=?',
                             (h['asset_id'], h['steamid'], r['id']))
                if r['kind'] == 'buy' and not h['bought_source']:
                    conn.execute('UPDATE holding_assets SET bought_source=?, bought_at=? WHERE steamid=? AND asset_id=?',
                                 (r['source'], r['at'], h['steamid'], h['asset_id']))
    finally:
        conn.close()


def propose():
    """Matched purchases -> cost proposals, source 'venue' (never applied by
    themselves, unless the cost was blank or an estimate). Full build, Step 4:
    portfolio/trade_costs.propose() -- also the Steam Market for a holding's
    other copies, purchases linked by name and day, and that autofill."""
    from portfolio import trade_costs
    return trade_costs.propose()


def sales():
    """{(steamid, asset_id): the matched sale} for portfolio/confirmations.py."""
    from portfolio import dupes
    skip = dupes.ids('venue_trade')                # v1.3.0: a sale read twice counts once
    conn = db.connect()
    try:
        return {(r['steamid'], r['matched']): dict(r) for r in conn.execute(
            "SELECT * FROM venue_trades WHERE kind='sell' AND matched IS NOT NULL ORDER BY at, id")
            if r['id'] not in skip}
    finally:
        conn.close()


# ── v1.2.1: "suggested match: same item, same day" ───────────────────────
#
# Without a Steam Web API key a bought copy can arrive under a new asset id,
# so its purchase matches nothing. Here such a purchase is SUGGESTED the held
# copies of the same item that first showed up the same UTC day. Worked out
# from stored rows only (venue_trades, holdings, holding_assets), when the
# venues view is read: no request, no job. At most SUGGEST_MAX purchases, one
# indexed lookup each, at most SUGGEST_CANDIDATES copies. Never applied
# without a tap; several copies that day = ambiguous: listed, not guessed.

SUGGEST_LABEL = 'suggested match: same item, same day'
SUGGEST_MAX = 200
SUGGEST_CANDIDATES = 5
DAY_S = 86400
WINDOW_DAYS = 8                     # v1.3.0 (owner): trade protection holds a delivery up to 8 days
SUGGEST_SQL = ('SELECT ha.steamid, ha.asset_id, ha.first_seen_at FROM holdings h '
               'JOIN holding_assets ha ON ha.holding_id = h.id '
               'WHERE h.market_hash_name = ? AND ha.present = 1 AND ha.bought_source IS NULL '
               'AND ha.came_from IS NULL '
               'AND ha.first_seen_at >= ? AND ha.first_seen_at <= ? '
               'ORDER BY ABS(ha.first_seen_at - ?), ha.asset_id LIMIT ?')


def suggest_label(days):
    if not days:
        return SUGGEST_LABEL
    return f"suggested match: same item, {days} day{'' if days == 1 else 's'} later"


def _taken(conn):
    return {(r[0], r[1]) for r in conn.execute(
        "SELECT steamid, asset_id FROM venue_suggestions WHERE status='applied'")}


def _candidates(conn, r, taken):
    """Held copies of the same item first seen from the purchase's UTC day up
    to WINDOW_DAYS after it, closest first."""
    day0 = r['at'] - r['at'] % DAY_S
    rows = conn.execute(SUGGEST_SQL, (r['name'], day0, r['at'] + WINDOW_DAYS * DAY_S, r['at'],
                                      SUGGEST_CANDIDATES + 1)).fetchall()
    out = [{'steamid': c['steamid'], 'asset_id': c['asset_id'], 'first_seen_at': c['first_seen_at'],
            'days_after': max(0, c['first_seen_at'] // DAY_S - day0 // DAY_S)}
           for c in rows if (c['steamid'], c['asset_id']) not in taken]
    return _trade_hints(conn, r, out)


# v1.3.1 (owner, option 3): a copy that Steam's trade history (stored, your
# key) says you RECEIVED in a trade soon after the purchase ranks first. A
# hint only: still listed for you to pick, never in Confirm all.
# v1.3.2: from 1 h before to 24 h after by default; learned per marketplace
# from your confirmed links (portfolio/link_trust.py).
# v1.4: the union of that window and 0 .. +1 h after the purchase.


def _ago(seconds):
    m = max(0, seconds) // 60
    return f'{m} min' if m < 120 else f'{m // 60} h'


def _trade_hints(conn, r, cands):
    """v1.3.2 (owner): the window is per marketplace, learned from your own
    confirmed links (portfolio/link_trust.py); it only ranks and labels."""
    from portfolio import link_trust
    if not cands:
        return cands
    w = link_trust.window(r['source'])
    ids = [c['asset_id'] for c in cands]
    got = {x[0]: x[1] for x in conn.execute(
        "SELECT new_asset_id, MIN(time_init) FROM steam_trades WHERE direction='received' AND (time_init "
        "BETWEEN ? AND ? OR time_init BETWEEN ? AND ?) "
        f"AND new_asset_id IN ({','.join('?' * len(ids))}) GROUP BY new_asset_id",
        (r['at'] + w['lo_s'], r['at'] + w['hi_s'], r['at'] + w['always']['lo_s'], r['at'] + w['always']['hi_s'], *ids))}
    for c in cands:
        t = got.get(c['asset_id'])
        if t is not None:
            c['steam_trade_at'] = t
            c['hint'] = f"Steam trade {_ago(t - r['at'])} after the purchase"
    return sorted(cands, key=lambda c: (c.get('steam_trade_at') is None, abs((c.get('steam_trade_at') or 0) - r['at'])))


def suggestions():
    """Purchases matched by no asset id -> same-day suggestions (open,
    applied, dismissed). Stored rows only."""
    conn = db.connect()
    try:
        taken = _taken(conn)
        answers = {r['trade_id']: dict(r) for r in conn.execute('SELECT * FROM venue_suggestions')}
        out = []
        for r in conn.execute("SELECT id, source, name, price, currency, at FROM venue_trades "
                              "WHERE kind='buy' AND problem IS NULL AND name IS NOT NULL AND at IS NOT NULL "
                              'AND (matched IS NULL OR id IN (SELECT trade_id FROM venue_suggestions)) '
                              'ORDER BY at DESC, id LIMIT ?', (SUGGEST_MAX,)).fetchall():
            a = answers.get(r['id'])
            if a and a['status'] == 'applied':
                cands = [{'steamid': a['steamid'], 'asset_id': a['asset_id']}]
            else:
                cands = _candidates(conn, r, taken)
            if not cands:
                continue
            many = len(cands) > 1
            out.append({'trade_id': r['id'], 'source': r['source'], 'title': registry.title(r['source']),
                        'name': r['name'], 'price': r['price'], 'currency': r['currency'], 'at': r['at'],
                        'label': (f"suggested match: same item, {cands[0]['hint']}" if cands[0].get('hint')
                                  else suggest_label(cands[0].get('days_after'))),'status': a['status'] if a else 'open',
                        'auto': bool(a and a['auto']),           # Full build: linked by itself (trade_costs)
                        'candidates': cands[:SUGGEST_CANDIDATES], 'ambiguous': many,
                        'more': len(cands) > SUGGEST_CANDIDATES,
                        'note': ('Several copies of this item first showed up within 8 days of it: pick the one you '
                                 'bought, or dismiss. Not guessed.') if many else None})
        return out
    finally:
        conn.close()


def _trade(conn, trade_id):
    return conn.execute("SELECT * FROM venue_trades WHERE id=? AND kind='buy'", (trade_id,)).fetchone()


def apply_suggestion(trade_id, steamid, asset_id):
    """Your tap: this purchase is that copy. Tags it (bought on, when); its
    cost proposal follows at the next read and still waits for your tap."""
    conn = db.connect()
    try:
        r = _trade(conn, trade_id)
        if not r or r['matched']:
            return {'ok': False, 'error': 'That purchase is already matched or gone.'}
        if not any(c['steamid'] == str(steamid) and c['asset_id'] == str(asset_id)
                   for c in _candidates(conn, r, _taken(conn))):
            return {'ok': False, 'error': 'That copy is not one of the suggested copies.'}
        with conn:
            conn.execute('INSERT OR REPLACE INTO venue_suggestions (trade_id, status, steamid, asset_id, at) '
                         "VALUES (?, 'applied', ?, ?, ?)", (trade_id, str(steamid), str(asset_id), _now()))
            conn.execute('UPDATE venue_trades SET matched=?, steamid=? WHERE id=?',
                         (str(asset_id), str(steamid), trade_id))
            conn.execute('UPDATE holding_assets SET bought_source=?, bought_at=? WHERE steamid=? AND asset_id=? '
                         'AND bought_source IS NULL', (r['source'], r['at'], str(steamid), str(asset_id)))
        return {'ok': True}
    finally:
        conn.close()


def dismiss_suggestion(trade_id):
    conn = db.connect()
    try:
        r = _trade(conn, trade_id)
        if not r or r['matched']:
            return {'ok': False, 'error': 'Nothing to dismiss.'}
        with conn:
            conn.execute("INSERT OR REPLACE INTO venue_suggestions (trade_id, status, at) VALUES (?, 'dismissed', ?)",
                         (trade_id, _now()))
        return {'ok': True}
    finally:
        conn.close()


def undo_suggestion(trade_id):
    """Takes back Apply (untags the copy, unmatches the purchase) or Dismiss."""
    conn = db.connect()
    try:
        a = conn.execute('SELECT * FROM venue_suggestions WHERE trade_id=?', (trade_id,)).fetchone()
        if not a:
            return {'ok': False, 'error': 'Nothing to undo.'}
        r = _trade(conn, trade_id)
        with conn:
            if a['status'] == 'applied' and r:
                conn.execute('UPDATE venue_trades SET matched=NULL, steamid=NULL WHERE id=?', (trade_id,))
                conn.execute('UPDATE holding_assets SET bought_source=NULL, bought_at=NULL WHERE steamid=? AND '
                             'asset_id=? AND bought_source=? AND bought_at=?',
                             (a['steamid'], a['asset_id'], r['source'], r['at']))
            if a['status'] == 'applied' and a['auto']:
                # Full build: linked by itself (trade_costs.match_same_day): kept as dismissed, so it
                # isn't linked again by itself; its suggestion stays for you to pick
                conn.execute("UPDATE venue_suggestions SET status='dismissed', steamid=NULL, asset_id=NULL, at=? "
                             'WHERE trade_id=?', (_now(), trade_id))
            else:
                conn.execute('DELETE FROM venue_suggestions WHERE trade_id=?', (trade_id,))
        return {'ok': True}
    finally:
        conn.close()


# ── the view ─────────────────────────────────────────────────────────────

def _public(r):
    d = dict(r)
    d.pop('raw', None)
    d['title'] = registry.title(d['source'])
    return d


def view():
    """Settings -> Marketplaces: the switch per marketplace, and every stored
    trade that is not matched (listed, never dropped). v1.3.2: each one's
    item ID verification and hint window, as stored (not recomputed here)."""
    from portfolio import link_trust
    conn = db.connect()
    try:
        rows = [_public(r) for r in conn.execute('SELECT * FROM venue_trades ORDER BY at DESC, id')]
    finally:
        conn.close()
    out = []
    for mid, t in trading().items():
        m = registry.get(mid)
        mine = [r for r in rows if r['source'] == mid]
        out.append({'id': mid, 'title': m['title'], 'on': t['on'], 'steamids': t['steamids'], 'manual': t['manual'],
                    'can_turn_on': t['manual'] or _key_ok(mid),
                    'note': MANUAL_NOTE if t['manual'] else None,
                    'path_note': ((m.get('capabilities') or {}).get('trades') or {}).get('path_note'),
                    'last_read': db.get_setting(f'venues.{mid}.trades.last'),
                    'stored': len(mine), 'matched': sum(1 for r in mine if r['matched']),
                    'unmatched': sum(1 for r in mine if not r['matched']),
                    'item_id': link_trust.item_id(mid),
                    'hint_window': None if t['manual'] else link_trust.window(mid)})
    return {'venues': out, 'unmatched': [r for r in rows if not r['matched']][:500], 'suggestions': suggestions()}
