"""marketplaces/asking.py -- an item's Asking price on each ticked marketplace
(24 Oct 2026, owner: "I wish to have true price on each market place").

Asking price (CONTEXT.md): the cheapest tradable listing of an item on one
marketplace, as of that marketplace's last confirmed read; "none listed" when
it has none. Never a sold price. One module decides it, so Market Search, the
item window, Price Gaps, Snipes and the strip show the same figure:

  * each marketplace's latest stored listing price, in GBP (core/fx);
  * dated by the read that last CONFIRMED it (pricing.seen), changed or not;
  * none listed: nothing listed (0, or no price), or a whole-market answer
    that left the item out (its last confirmation is older than that read);
  * out of date after FRESH_S: 1 h for a marketplace read whole every 10
    minutes (Skinport, Waxpeer, and from 1 Nov 2026 Market.CSGO, White.market,
    LIS-SKINS, CS.DEALS, ShadowPay), 24 h for one read an item or a batch at a time.

marketplaces/best.rank then picks the cheapest (side 'buy'), skipping an out of
date price, a none listed one and an odd one (40% below every other).

Adapters: the Portfolio's price_points for every marketplace it reads, and the
tracker's own Steam and Skinport tables, registered at start (app/pf_bridge.
share -> register). A test registers a fake. Sends nothing.
"""
from core import clock

FRESH_S = {'skinport': 3600, 'waxpeer': 3600,
           # 1 Nov 2026: read whole every 10 minutes too (prices.whole)
           'marketcsgo': 3600, 'whitemarket': 3600, 'lisskins': 3600, 'csdeals': 3600, 'shadowpay': 3600}
FRESH_DEFAULT_S = 24 * 3600
GRACE_S = 120                     # a whole-market read's own seconds: confirmed "at" the read

OWN = {}   # id -> fn(names or None) -> {name: {price, currency, listed, ts, url?}}
CAPS_S = 60                       # caps(): one page asks per marketplace; kept a minute
_CAPS = {}


def register(mid, fn):
    """The tracker's own table for a marketplace (Steam, Skinport): fn(names
    or None for every item) -> {name: {price, currency, listed, ts, url?}};
    price None or listed 0: none listed. None unregisters it."""
    _CAPS.clear()
    if fn is None:
        OWN.pop(mid, None)
    else:
        OWN[mid] = fn


def fresh_s(mid):
    return FRESH_S.get(mid, FRESH_DEFAULT_S)


def rows(names=None, skip=(), now=None):
    """{name: [row]} -- every ticked marketplace's Asking price for each item
    (names None: every item any of them prices). row: {id, label, cash,
    fee_pct, ask (GBP or None), listed, ts (confirmed), fresh_s, none_listed,
    url}. An item a marketplace has never priced has no row from it."""
    from marketplaces import markets
    now = clock.now() if now is None else now
    names = None if names is None else sorted({n for n in names if n})
    out = {} if names is None else {n: [] for n in names}
    if names == []:
        return out
    shown = [m for m in markets.view()['markets'] if m['selected'] and m['id'] not in skip]
    rates = {'GBP': 1.0}                  # one exchange rate a currency per call (fx.rate reads the store)
    for m in shown:
        mid = m['id']
        if mid in OWN:
            got = OWN[mid](names)
        elif m.get('prices'):
            got = _from_store(mid, names)
        else:
            continue
        for n, a in (got or {}).items():
            if names is not None and n not in out:
                continue
            row = _row(m, n, a, rates)
            if row:
                out.setdefault(n, []).append(row)
    return out


def _row(m, name, a, rates):
    """One marketplace's row for one item, in GBP; None when its currency
    can't be converted (left out, as before)."""
    from core import fx
    price, listed = a.get('price'), a.get('listed')
    if price is not None:
        cur = (a.get('currency') or 'GBP').upper()
        if cur not in rates:
            rates[cur] = (fx.rate(cur, 'GBP') or {}).get('rate')
        if not rates[cur]:
            return None
        price = price * rates[cur]
        price = round(price, 2) if price > 0 else None
    none = bool(a.get('gone')) or price is None or listed == 0
    return {'id': m['id'], 'label': m['label'], 'cash': m['cash'], 'fee_pct': (m.get('fee') or {}).get('pct'),
            'ask': None if none else price, 'listed': 0 if none else listed, 'ts': a.get('ts'),
            **fields(m['id'], None if none else price, a.get('ts'), none),
            'url': a.get('url') or (m.get('search_url') or '').replace('{q}', _q(name))}


def fields(mid, price, ts, none_listed):
    """The asking fields best.rank's buy side reads off a row (a row without
    them is ranked the old way)."""
    return {'asking': price, 'asking_ts': ts, 'fresh_s': fresh_s(mid), 'none_listed': none_listed}


def attach(rows_by_name, skip=()):
    """Add every row's asking fields in place, from the same adapters as
    rows(): {name: [row with id]}. A row whose marketplace has no Asking
    price for the item gets none listed."""
    got = rows(list(rows_by_name), skip=skip)
    for n, rs in rows_by_name.items():
        mine = {a['id']: a for a in got.get(n, [])}
        for r in rs:
            a = mine.get(r['id'])
            r.update(fields(r['id'], a['asking'], a['asking_ts'], a['none_listed']) if a
                     else fields(r['id'], None, r.get('ts'), True))
            if r['none_listed']:
                r['listed'] = 0                   # none listed: no count from an older read beside it
    return rows_by_name


def caps(names, mid, now=None):
    """{name: {price, listed, why}} -- marketplace mid's Asking price for
    each item it has a row for, judged by best.rank's buy side (the same rules
    as the cheapest price everywhere else). why None: listed, up to date and
    not over 40% below every other marketplace, so it can cap worth
    (pricing.value_of: you can't sell above the cheapest listing already
    there); else 'none listed', 'out of date', ... Kept CAPS_S."""
    from marketplaces import best
    names = tuple(sorted({n for n in names or () if n}))
    if not names:
        return {}
    now = clock.now() if now is None else now
    key = (names, mid)
    kept = _CAPS.get(key)
    if kept and now - kept[0] < CAPS_S:
        return kept[1]
    out = {}
    for n, rs in rows(list(names), now=now).items():
        if any(r['id'] == mid for r in rs):
            r = next(r for r in best.rank(rs, 'buy', now=now)['rows'] if r['id'] == mid)
            out[n] = {'price': r['price'], 'listed': r.get('listed'), 'ts': r.get('ts'), 'why': r['why']}
    if len(_CAPS) > 16:
        _CAPS.clear()
    _CAPS[key] = (now, out)
    return out


def _from_store(mid, names):
    """{name: {price, currency, listed, ts, gone}} from the Portfolio's reads:
    the latest stored listing price, dated by its last confirmation; gone when
    a whole-market answer since then left the item out, or a read asked for it
    by name left it out (pricing.unlisted)."""
    from core import db
    from marketplaces import registry
    from portfolio import pricing
    cap = ((registry.get(mid) or {}).get('capabilities') or {}).get('prices') or {}
    whole = not cap.get('per_item') and not (cap.get('batch') or {}).get('max')
    last_read = int(db.get_setting(pricing._last_key(mid, 'prices')) or 0) if whole else 0
    seen = pricing.seen(mid, names)
    unl = pricing.unlisted(mid, names)
    conn = db.connect()
    try:
        if names is None:
            q = ("SELECT market_hash_name, price, currency, ts, quantity FROM price_latest "   # an ask has no window
                 "WHERE source=? AND kind='ask'")
            found = conn.execute(q, (mid,)).fetchall()
        else:
            found = []
            for i in range(0, len(names), 400):
                chunk = names[i:i + 400]
                found += conn.execute(
                    "SELECT market_hash_name, price, currency, ts, quantity FROM price_latest "
                    "WHERE source=? AND kind='ask' AND market_hash_name IN (%s)"
                    % ','.join('?' * len(chunk)), [mid] + chunk).fetchall()
    finally:
        conn.close()
    out = {}
    for n, price, cur, ts, qty in found:
        conf = max(ts or 0, seen.get(n) or 0)
        left_whole = bool(last_read and conf < last_read - GRACE_S)
        left_named = unl.get(n, 0) >= conf
        out[n] = {'price': price, 'currency': cur, 'listed': qty, 'gone': left_whole or left_named,
                  # dated by the read that said so, for a none listed one
                  'ts': max(conf, last_read if left_whole else 0, unl.get(n, 0) if left_named else 0)}
    return out


def _q(name):
    import urllib.parse
    return urllib.parse.quote(name)
