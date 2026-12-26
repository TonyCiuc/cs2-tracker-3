"""portfolio/market_strip.py -- the marketplace badges on every item, and the
one-marketplace item chart (owner, 21 Oct 2026).

Every figure is on your primary marketplace (dashboard.view_default()). A row
of small marketplace logos sits on each item: tapping one shows that one
marketplace's price, after-fees figure and P/L on that row only, and the item
chart shows one marketplace at a time. Never several at once.

  sources()           the badges: every ticked marketplace that prices items,
                      the primary first (id, title, logo_url, letter, colour,
                      primary, has_prices, why: the reason when it has none)
  holdings(steamid)   {source: {holding_id: [price, net_each, net_total, pl,
                      pct]}} for every badge but the primary (the page has its
                      figures already), each from dashboard.view(): the same
                      sums as the Portfolio would show on that marketplace.
                      Kept a minute; any change you make drops it (stale()).
  names(names)        the same per name, for the Inventory (items that may
                      not be in the Portfolio): {name: {source: [price, net]}}
  chart(name, source, rng, holding_id)
                      one marketplace's daily price for one item, with the
                      after-fees figure each day, the change over the range,
                      its high and low, what you paid (each) and your buys and
                      sales on it (from the Timeline). A day with no price is
                      not a point: it is never drawn as data.

Stored reads only: nothing here sends a request.
"""
import hashlib
import threading

from core import clock, fx, scheduler, warm
from marketplaces import registry
from portfolio import copy_costs, dashboard, holdings, price_history, pricing

KEEP_S = 300           # 60 s rebuilt 4 marketplaces' figures (5 s on the live data) about every minute while you browse
WARM_EVERY_S = 300
MARK_KINDS = ('buy', 'sell', 'trade', 'unbox', 'trade_up', 'drop', 'token')


def stale():
    """Something changed (any write the app answers): work it out again."""
    warm.drop('strip')


def _r2(v):
    return None if v is None else round(v + 0.0, 2)


def _prices(source):
    return bool(((registry.manifest(source) or {}).get('capabilities') or {}).get('prices'))


def sources():
    shown = dashboard._shown_sources()
    primary = dashboard.view_default(shown)
    out = []
    for s in shown:
        if not _prices(s['id']):
            continue
        logo = (registry.manifest(s['id']) or {}).get('logo') or {}
        has = bool(s.get('has_prices'))
        out.append({'id': s['id'], 'title': s.get('title') or registry.title(s['id']),
                    'logo_url': f"marketplaces/logos/{logo['bundled']}" if logo.get('bundled') else None,
                    'letter': logo.get('fallback_letter') or s['id'][:1].upper(), 'color': logo.get('color'),
                    'primary': s['id'] == primary, 'has_prices': has, 'wallet_only': s['id'] == 'steam',
                    'why': None if has else (s.get('problem') or s.get('fix') or 'No prices read yet.')})
    out.sort(key=lambda x: not x['primary'])
    return out


def holdings_view(steamid=None):
    """Kept KEEP_S, then worked out again in the background (core/warm):
    4 marketplaces' figures, 7.6 s on the Pi, never waited for twice."""
    return warm.answer(('strip', steamid), lambda: _holdings_view(steamid), KEEP_S)


def _holdings_view(steamid):
    srcs = sources()
    rows, cur = {}, {}
    for s in srcs:
        if s['primary'] or not s['has_prices']:
            continue
        try:
            v = dashboard.view_kept(steamid, s['id'])       # 20 Nov 2026: kept, shared with the Portfolio (stage 6)
        except dashboard.UnknownSource:
            continue
        if v['hero']['source'] != s['id']:
            continue
        cur[s['id']] = v['hero']['currency']
        rows[s['id']] = {h['id']: [(h['value'] or {}).get('price'), h['net_each'], h['net_total'], h['pl'], h['pct']]
                         for h in v['holdings'] if h['value']}
    return {'sources': srcs, 'currency': cur, 'rows': rows}


def _one(names, source):
    """{name: [price, net]} on one marketplace, in your currency where there is
    a rate (else its own, and `currency` says which), as dashboard.view works
    them out."""
    m = registry.manifest(source) or {}
    vals = pricing.value_of(names, source)
    home = pricing.currency()
    src_cur = next((v['currency'] for v in vals.values() if v), None) or home
    rate = fx.rate(src_cur, home) if src_cur != home else None
    k = rate['rate'] if rate else 1
    out = {}
    for n, v in vals.items():
        if not v:
            continue
        p, _ = dashboard._fee(source, m, v['price'], v['currency'])
        out[n] = [_r2(v['price'] * k), _r2(p['net'] * k) if p else None]
    return out, (home if (src_cur == home or rate) else src_cur)


def names(names):
    """Kept KEEP_S per list of names, then worked out again in the
    background (core/warm): the Inventory's 500 items on every marketplace,
    2.2 s on the live data (26 Oct 2026), was worked out on every visit."""
    names = [n for n in dict.fromkeys(names or []) if n][:5000]
    key = ('strip', 'names', hashlib.sha1('\x1f'.join(sorted(names)).encode('utf-8')).hexdigest())
    return warm.answer(key, lambda: _names(names), KEEP_S)


def _names(names):
    srcs = sources()
    prices, cur = {}, {}
    for s in srcs:
        if not s['has_prices']:
            continue
        got, c = _one(names, s['id'])
        cur[s['id']] = c
        for n, pn in got.items():
            prices.setdefault(n, {})[s['id']] = pn
    return {'sources': srcs, 'currency': cur, 'prices': prices}


def _paid_each(name, holding_id=None):
    """What you paid each, over the copies that have a cost (all your accounts,
    or one holding), in your currency; None when none has one."""
    from core import db
    home = pricing.currency()
    q = ('SELECT h.id, h.quantity, h.buy_price, h.buy_currency, h.cost_known FROM holdings h '
         'WHERE h.market_hash_name=? AND h.quantity>0 AND h.buy_price IS NOT NULL AND ' + holdings.ACTIVE)
    args = [name]
    if holding_id is not None:
        q += ' AND h.id=?'
        args.append(holding_id)
    conn = db.connect()
    try:
        rows = [dict(r) for r in conn.execute(q, args)]
    finally:
        conn.close()
    tot = n = 0
    for h in rows:
        if (h.get('buy_currency') or home).upper() != home:
            continue
        k = copy_costs.costed_count(h)
        tot += h['buy_price'] * k
        n += k
    return _r2(tot / n) if n else None


def _marks(name, since_day):
    """Your buys, sales and other events on this item, one mark per day, kind
    and direction: {day, kind, label, side, count, each}. `each` is the
    average amount per event when every one of them is a single item in one
    currency (a bundle's amount isn't this item's)."""
    from portfolio import timeline
    groups = {}
    for e in timeline.marks(name):
        day = price_history.day_of(e['ts'])
        if (since_day and day < since_day) or e['kind'] not in MARK_KINDS:
            continue
        g = groups.setdefault((day, e['kind'], e['side']), {'day': day, 'kind': e['kind'], 'label': e['label'],
                                                           'side': e['side'], 'count': 0, 'amounts': [], 'cur': set()})
        g['count'] += 1
        if e['n'] == 1 and e['amount'] is not None:
            g['amounts'].append(abs(e['amount']))
            g['cur'].add(e['currency'])
    out = []
    for g in sorted(groups.values(), key=lambda g: g['day']):
        single = len(g['amounts']) == g['count'] and len(g['cur']) == 1
        out.append({'day': g['day'], 'kind': g['kind'], 'label': g['label'], 'side': g['side'], 'count': g['count'],
                    'each': _r2(sum(g['amounts']) / g['count']) if single else None,
                    'currency': next(iter(g['cur'])) if single else None})
    return out


def chart(name, source, rng='30d', holding_id=None):
    srcs = sources()
    if source == dashboard.BEST or not source:
        source = next((x['id'] for x in srcs if x['primary']), None) or dashboard.view_default()
    if not _prices(source):
        raise ValueError('Pick a marketplace that has prices.')
    s = price_history.series(name, source, rng)
    m = registry.manifest(source) or {}
    for p in s['points']:
        o = p.get('original') or {'price': p['price'], 'currency': s['currency']}
        f, _ = dashboard._fee(source, m, o['price'], o['currency']) if o['price'] is not None else (None, None)
        p['net'] = _r2(f['net'] * p['price'] / o['price']) if (f and o['price']) else None
    pts = s['points']
    stats = None
    if pts:
        first, last = pts[0], pts[-1]
        hi = max(pts, key=lambda p: p['price'])
        lo = min(pts, key=lambda p: p['price'])
        chg = _r2(last['price'] - first['price'])
        stats = {'last': last['price'], 'last_net': last.get('net'), 'last_day': last['day'], 'first': first['price'],
                 'first_day': first['day'], 'change': chg,
                 'pct': _r2(chg / first['price'] * 100) if first['price'] else None,
                 'high': hi['price'], 'high_day': hi['day'], 'low': lo['price'], 'low_day': lo['day'],
                 'days': len(pts)}
    since = price_history._since(rng, clock.now())
    return {**s, 'stats': stats, 'paid_each': _paid_each(name, holding_id), 'marks': _marks(name, since),
            'sources': [{**x, 'has_line': x['id'] in set(price_history.sources_for(name))} for x in srcs]}


def warm_job():
    """Kept warm (every WARM_EVERY_S, on its own thread): a first page after a
    while away shows figures at most 5 minutes old, never waits for them."""
    threading.Thread(target=holdings_view, daemon=True, name='strip.warm').start()
    return {'started': True}


scheduler.register('strip.warm', WARM_EVERY_S, warm_job)
