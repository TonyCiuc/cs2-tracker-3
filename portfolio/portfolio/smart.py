"""portfolio/smart.py -- Smart: the whole market on shelves by its call (21 Nov 2026).

owner: "a feature where I can select all items that are trending, but for good
to buy, good to sell, Wait. Sort of like a bookshelf, everything tidy". He
chose (grilling, 20 Nov):
  * the call is the item window's own (advice.judge), for every item a ticked
    marketplace prices, worked out in the background every 6 hours;
  * shelves Buy, Sell, Wait and Check first; "No call" is only counted;
  * Trending = Skinport sales this week TREND_UP% or more over the month's
    weekly rate (and at least TREND_MIN sales this week);
  * Sell: every Sell item, the ones you hold first ("You hold N");
  * strongest call first: Buy and Check first furthest under the usual price,
    Sell furthest over its usual, Wait the most sold.

This module is the part with no server in it: reading many items' days at
once, what you hold, and putting a call on its shelves. app/server.py feeds
it the prices (all_prices) and Skinport's sales, and serves /api/smart.
"""
import time

from core import clock, db, fx
from portfolio import advice

TREND_UP = 20.0
TREND_MIN = 5
SHELVES = ('buy', 'sell', 'wait', 'check')
CHUNK = 400                    # names a price_daily read (SQLite's variable limit is 999)
DAY = advice.DAY


def days_many(names, now=None, days=60):
    """{name: cash_days(name)} for many names, a few reads instead of one each."""
    now = int(clock.now() if now is None else now)
    since = advice._day(now - (days - 1) * DAY)
    names = list(dict.fromkeys(names))
    out, cache = {n: {} for n in names}, {}
    conn = db.connect()
    try:
        for i in range(0, len(names), CHUNK):
            part = names[i:i + CHUNK]
            rows = conn.execute(
                "SELECT market_hash_name AS n, source, day, median, currency FROM price_daily WHERE market_hash_name IN "
                f"({','.join('?' * len(part))}) AND kind='ask' AND source!='steam' AND day>=? ORDER BY day",
                (*part, since)).fetchall()
            by = {}
            for r in rows:
                by.setdefault(r['n'], []).append(r)
            for n, rs in by.items():
                out[n] = advice.days_from(rs, cache)
    finally:
        conn.close()
    return out


def held_all():
    """{name: advice.held(name)} for every item you hold, from one read."""
    conn = db.connect()
    try:
        rows = conn.execute('SELECT market_hash_name AS n, quantity, buy_price, buy_currency, cost_known FROM holdings '
                            'WHERE quantity>0').fetchall()
    finally:
        conn.close()
    acc, rates = {}, {}
    for r in rows:
        a = acc.setdefault(r['n'], {'qty': 0, 'spent': 0.0, 'known': 0})
        a['qty'] += r['quantity'] or 0
        if r['buy_price'] is None:
            continue
        n = r['quantity'] if r['cost_known'] is None else r['cost_known']
        cur = r['buy_currency'] or 'GBP'
        if cur not in rates:
            rates[cur] = 1.0 if cur == 'GBP' else ((fx.rate(cur, 'GBP') or {}).get('rate'))
        if rates[cur] and n:
            a['spent'] += r['buy_price'] * rates[cur] * n
            a['known'] += n
    return {n: {'qty': a['qty'], 'cost': round(a['spent'] / a['known'], 2) if a['known'] else None, 'costed': a['known']}
            for n, a in acc.items()}


NOT_HELD = {'qty': 0, 'cost': None, 'costed': 0}


def trend_pct(sales):
    """How far this week's Skinport sales are over the month's weekly rate (%), or None when too few."""
    n7, n30 = (sales or {}).get('v7_volume') or 0, (sales or {}).get('v30_volume') or 0
    rate = n30 * 7 / 30
    if n7 < TREND_MIN or rate <= 0:
        return None
    return round((n7 - rate) / rate * 100, 1)


def sales_turn(sales):
    """Skinport's sales this week against the month's: the price's own move (%), or None when too few."""
    v7, v30 = (sales or {}).get('v7_median'), (sales or {}).get('v30_median')
    n7 = (sales or {}).get('v7_volume') or 0
    if not v7 or not v30 or n7 < 3:
        return None
    return round((v7 - v30) / v30 * 100, 1)


def shelves_of(call):
    """The shelves a call goes on: Buy, Check first and Sell by their own verdicts; Wait when it is on none
    of those and either side says wait. [] = No call."""
    b, s = call['buy']['action'], call['sell']['action']
    out = [x for x, ok in (('buy', b == 'buy'), ('check', b == 'check'), ('sell', s == 'sell')) if ok]
    if not out and 'wait' in (b, s):
        out = ['wait']
    return out


def entry(call, sales, own):
    """What the shelves keep of one item's call (small: about 30,000 of them)."""
    f = call['facts']
    t = trend_pct(sales)
    return {'shelves': shelves_of(call),
            'buy': {'action': call['buy']['action'], 'headline': call['buy']['headline']},
            'sell': {'action': call['sell']['action'], 'headline': call['sell']['headline']},
            'gap_pct': f.get('gap_pct'), 'level_pct': f.get('sales_level_pct'),
            'usual': f.get('usual_listing'), 'n7': f['sales']['n7'], 'n30': f['sales']['n30'],
            'held': (own or NOT_HELD)['qty'], 'trend_pct': t, 'trending': t is not None and t >= TREND_UP,
            'sales_trend_pct': sales_turn(sales), **_sell_facts(f, own)}


def _sell_facts(f, own):
    """25 Nov 2026: for an item you hold only (a few hundred of ~30,000): where it nets most in cash, and its
    three-month sale median, so Portfolio Smart can say where to sell and why. No new network reads."""
    if not (own or NOT_HELD)['qty']:
        return {}
    b = f.get('best_sell')
    s = f.get('sales') or {}
    return {'best_sell': {k: b.get(k) for k in ('id', 'label', 'price', 'net', 'fee_pct', 'url')} if b else None,
            'v7': s.get('v7'), 'v90': s.get('v90'), 'n90': s.get('n90')}


def order_key(shelf, name, e):
    """Strongest call first, then the name."""
    if shelf in ('buy', 'check'):
        return (-(e['gap_pct'] or 0), name)
    if shelf == 'sell':
        return (not e['held'], -(e['level_pct'] or 0), name)
    return (-(e['n30'] or 0), name)


def build(names, prices_of, sales_of, now=None, chunk=250, pause_s=0.0, log=None):
    """{name: entry} for every name. prices_of(names) -> {name: all_prices row dict}; sales_of: {name: sales}.
    Worked out a chunk at a time (pause_s between: other work gets the database)."""
    now = int(clock.now() if now is None else now)
    own = held_all()
    out, t0 = {}, time.time()
    for i in range(0, len(names), chunk):
        part = names[i:i + chunk]
        priced = prices_of(part) or {}
        days = days_many(part, now)
        for n in part:
            rows = (priced.get(n) or {}).get('rows') or []
            sales = sales_of.get(n)
            o = own.get(n) or dict(NOT_HELD)
            out[n] = entry(advice.judge(rows, days.get(n) or {}, sales, o, now, n), sales, o)
        if log and (i // chunk) % 20 == 0:
            log(f'{i + len(part)} of {len(names)} in {time.time() - t0:.0f} s')
        if pause_s:
            time.sleep(pause_s)
    return out


# ── Market Smart's saved calls, read by Portfolio Smart (23 Nov 2026) ──────
# app/server.py's smart_build saves them to smart.json beside cs2tracker.db (the app's root, two folders above
# the Portfolio's data folder). Read at most once a minute.
_SAVED = {'read': 0.0, 'mtime': None, 'at': None, 'entries': {}}


def saved_path():
    import os
    from core import config
    return os.environ.get('CS2T_SMART_JSON') or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(config.data_dir()))), 'smart.json')


def _read_saved():
    import json
    import os
    if time.time() - _SAVED['read'] < 60:
        return
    _SAVED['read'] = time.time()
    p = saved_path()
    try:
        m = os.path.getmtime(p)
        if m == _SAVED['mtime']:
            return
        with open(p, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        return
    if isinstance(d.get('entries'), dict):
        _SAVED.update(mtime=m, at=d.get('at'), entries=d['entries'])


def load_entries():
    """{name: entry} from Market Smart's last saved build ({} before the first one)."""
    _read_saved()
    return _SAVED['entries']


def entries_at():
    _read_saved()
    return _SAVED['at']
