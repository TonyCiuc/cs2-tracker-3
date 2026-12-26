"""marketplaces/best.py -- the best price for an item across your marketplaces
(Phase 4, 2026-10-08).

One function decides, so every page agrees (rules from the plan, Q31-Q34):

  * side 'sell' (items you own): the most you would RECEIVE -- the recent
    sale price, capped at the cheapest current listing -- after that
    marketplace's fee (Settings' shared table). Cash marketplaces only,
    unless Settings' "count Steam credit" switch is on: Steam pays wallet
    credit that cannot be withdrawn, and lists 15-30% higher, so counting it
    would make "best" simply mean Steam.
  * side 'buy' (items you browse): the least you would PAY, the lowest
    Asking price (marketplaces/asking.py: tradable listings, dated by the
    read that last confirmed them, none listed when there are none, out of
    date after 1 h for a marketplace read whole every 10 minutes, else 24 h).
    A row without asking fields (an old caller) is ranked as before.
  * a price older than 48 h can't be best (it is still listed, with its age);
  * a marketplace with nothing listed and nothing sold in the window can't be
    best (a dead market's last number is not a price);
  * a price more than 40% beyond every other marketplace's fresh price
    (at least two others to judge by, Steam's included even when its credit
    can't be best) is marked 'check' and skipped: one odd listing is not
    the market.

Rows come from both stores: the tracker's own Steam and Skinport tables
(shared by app/server.py, OWN_ROWS) and every other ticked marketplace's
latest reads in the Portfolio's price_points (rows_from_store); rows_for()
joins them, so every page ranks the same rows. All in GBP here;
the caller converts for display. Sends nothing.
"""
import time

FRESH_S = 48 * 3600
OUTLIER = 1.40          # sell: over 40% above every other
BUY_OUTLIER = 0.60      # buy: over 40% below every other (30 Oct 2026: was 1/1.40, about 29% below)


def _net(mid, price, pct):
    if price is None or pct is None:
        return None
    if mid == 'steam':                       # Steam adds its cut on top of what the seller gets
        return round(price / (1 + pct / 100.0), 2)
    return round(price * (1 - pct / 100.0), 2)


def rank(rows, side='sell', credit_ok=False, now=None):
    """rows: [{id, label, ask, sale, ts, volume?, recent?, listed?, cash, fee_pct, url?}]
    -> {best: row or None, side, rows: [row + {price, net, age_h, eligible, why}]}"""
    now = time.time() if now is None else now
    out = []
    for r in rows:
        r = dict(r)
        asking = side == 'buy' and 'asking' in r
        if asking:
            r['price'], r['ts'] = r['asking'], r.get('asking_ts')
        elif side == 'buy':
            r['price'] = r.get('ask')
        else:                                 # you can't sell above the cheapest listing already there
            vals = [v for v in (r.get('sale'), r.get('ask')) if v is not None]
            r['price'] = min(vals) if vals else None
        r['net'] = _net(r['id'], r['price'], r.get('fee_pct'))
        r['age_h'] = round((now - r['ts']) / 3600.0, 1) if r.get('ts') else None
        why = None
        if asking and r.get('none_listed'):
            why = 'none listed'
        elif asking and (r['age_h'] is None or r['age_h'] * 3600 > (r.get('fresh_s') or FRESH_S)):
            why = 'out of date'
        elif r['price'] is None:
            why = 'no price'
        elif r['age_h'] is None or r['age_h'] * 3600 > FRESH_S:
            why = 'older than 48 h'
        elif r.get('listed') == 0 and not r.get('volume') and not r.get('recent'):
            why = 'nothing listed or sold'
        elif side == 'sell' and not r.get('cash') and not credit_ok:
            why = 'Steam wallet credit'
        elif side == 'sell' and r['net'] is None:
            why = 'fee not known'
        r['why'], r['eligible'], r['check'] = why, why is None, False
        r['stale'] = why in ('no price', 'older than 48 h', 'nothing listed or sold', 'none listed', 'out of date')   # not a price you can act on
        out.append(r)
    key = (lambda r: r['net']) if side == 'sell' else (lambda r: r['price'])
    ok = [r for r in out if r['eligible']]
    # judged against every marketplace with a fresh price, eligible or not:
    # Steam's credit price still says what the item is worth
    ref = [r for r in out if not r['stale'] and key(r) is not None]
    for r in ok:                              # an odd one out is a prompt to look, not a price
        others = [key(o) for o in ref if o is not r]
        if len(others) < 2:                   # two prices apart: neither is "the odd one"
            continue
        if side == 'sell' and key(r) > OUTLIER * max(others):
            r['check'], r['eligible'], r['why'] = True, False, 'over 40% above every other marketplace'
        if side == 'buy' and key(r) < BUY_OUTLIER * min(others):
            r['check'], r['eligible'], r['why'] = True, False, 'over 40% below every other marketplace'
    ok = [r for r in out if r['eligible']]
    best = (max(ok, key=key) if side == 'sell' else min(ok, key=key)) if ok else None
    for r in out:
        r['best'] = r is best
    return {'best': best, 'side': side, 'rows': out}


OWN_ROWS = None   # set by the tracker (app/pf_bridge.share): its own Steam and Skinport rows


def rows_for(names):
    """{name: [row]} for every ticked marketplace: the tracker's own Steam
    and Skinport rows when it shared them (what the item panel ranks), the
    Portfolio's reads for the rest. Standalone, the Portfolio's reads only."""
    if OWN_ROWS is None:
        return rows_from_store(names, skip=())
    own, store = OWN_ROWS(names), rows_from_store(names)
    return {n: (own.get(n) or []) + store.get(n, []) for n in store}


def rows_from_store(names, skip=('steam', 'skinport'), confirmed=False):
    """{name: [row]} from the Portfolio's latest reads of every ticked
    marketplace (DMarket, Waxpeer, CSFloat...), in GBP at today's stored rate.
    A read that can't be converted is left out. confirmed (Market Search): a
    row is dated when a read last confirmed its price (pricing.seen), not
    when it last changed."""
    from core import fx
    from marketplaces import markets
    from portfolio import pricing
    names = sorted({n for n in names if n})
    out = {n: [] for n in names}
    if not names:
        return out
    shown = {m['id']: m for m in markets.view()['markets'] if m['selected']}
    for mid, m in shown.items():
        if mid in skip or not m.get('prices'):
            continue
        ask = _latest_kind(names, mid, 'ask')
        sale = pricing.value_of(names, mid, corrected=False)
        seen = pricing.seen(mid, names) if confirmed else {}
        for n in names:
            a, s = ask.get(n), sale.get(n)
            if not a and not s:
                continue
            k = 1.0
            cur = ((a or s)['currency'] or 'GBP').upper()
            if cur != 'GBP':
                rate = fx.rate(cur, 'GBP')
                if not rate:
                    continue
                k = rate['rate']
            sale_v = s['price'] if s and s.get('kind') != 'ask' else None
            out[n].append({'id': mid, 'label': m['label'], 'cash': m['cash'], 'fee_pct': (m['fee'] or {}).get('pct'),
                           'ask': round(a['price'] * k, 2) if a else None,
                           'sale': round(sale_v * k, 2) if sale_v is not None else None,
                           'ts': max([x['ts'] for x in (a, s) if x] + ([seen[n]] if a and n in seen else [])),
                           'listed': a.get('quantity') if a else None,
                           'volume': s.get('volume') if s else None,
                           'url': (m.get('search_url') or '').replace('{q}', _q(n))})
    return out


def whole_market():
    """Market Search's index: {name: [row]} -- every item any ticked
    marketplace (but Steam and Skinport, the tracker's own) has a stored ask for, its latest ask,
    dated by the read that last confirmed it (pricing.seen), in GBP. The same
    row shape as rows_from_store, without sale figures (Market Search ranks
    the 'buy' side, asks only). A few whole-table reads, no name lists."""
    from core import db, fx
    from marketplaces import markets
    from portfolio import pricing
    out = {}
    shown = {m['id']: m for m in markets.view()['markets']
             if m['selected'] and m.get('prices') and m['id'] not in ('steam', 'skinport')}
    if not shown:
        return out
    conn = db.connect()
    try:
        for mid, m in shown.items():
            seen = pricing.seen(mid)
            rates = {}
            for n, price, cur, ts, qty in conn.execute(
                    "SELECT market_hash_name, price, currency, ts, quantity FROM price_latest "   # an ask has no window
                    "WHERE source=? AND kind='ask'", (mid,)):
                cur = (cur or 'GBP').upper()
                if cur not in rates:
                    rates[cur] = 1.0 if cur == 'GBP' else (fx.rate(cur, 'GBP') or {}).get('rate')
                if not rates[cur] or price is None:
                    continue
                out.setdefault(n, []).append({
                    'id': mid, 'label': m['label'], 'cash': m['cash'], 'fee_pct': (m['fee'] or {}).get('pct'),
                    'ask': round(price * rates[cur], 2), 'sale': None, 'ts': max(ts, seen.get(n) or 0),
                    'listed': qty, 'volume': None, 'url': (m.get('search_url') or '').replace('{q}', _q(n))})
    finally:
        conn.close()
    return out


def _q(name):
    import urllib.parse
    return urllib.parse.quote(name)


def _latest_kind(names, source, kind):
    from core import db
    conn = db.connect()
    try:
        rows = conn.execute(
            'SELECT market_hash_name, price, currency, ts, quantity FROM price_latest WHERE source=? AND kind=? '
            'AND market_hash_name IN (%s)' % ','.join('?' * len(names)), [source, kind] + names)
        return {r[0]: {'price': r[1], 'currency': r[2], 'ts': r[3], 'quantity': r[4]} for r in rows}
    finally:
        conn.close()
