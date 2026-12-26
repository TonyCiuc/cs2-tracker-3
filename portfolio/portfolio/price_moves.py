"""portfolio/price_moves.py -- your items' price moves, read by read (5 Nov 2026).

owner: "I need to know a lot more details about certain items going up in
price, knowing the time and date when they went up, showing small graphs if
I hover with my mouse on top of the item that's going up or down, having 10
items each page". Chosen with him: Home's card and the Portfolio's Moves tab,
24 h / 7 days / 30 days, the time of each item's biggest jump, held items by
money with a switch to %.

Home's moves ticker (summary.py `day`) reads one price a day. Here each held
item's own price reads on the figures' marketplace (your primary, as Home's
worth) are used, so a move has a time:

  from      the last read at or before the span began, if it is at most one
            more span older (else the first read in the span: a "24 h" move
            never quietly starts weeks back)
  to        the latest read
  pct       to / from - 1
  amount    in money: (to - from) x the copies held (owner chose "price
            change x how many you hold"), so it is what the row reads:
            £4.00 -> £5.00 x2 is +£2.00. Before fees: `worth` (after fees,
            today) is beside it. Not kept within [1/3, 3] as summary.py's
            line: this list adds up to no total, so an item shows what its
            reads say (an odd latest read is held back, below)
  jump      the biggest step between two reads in the move's direction: its
            read's time and the read before it (prices are read every few
            hours, so the rise happened between those two times)
  points    [[ts, price], ...] the start price at the span's start, every
            read in it (thinned to SPARK_MAX), and the latest price again at
            the span's end (now), so every graph spans the same time

An item whose latest read is held back as odd (pricing._hold_odd) and a
hidden item are never listed (as the ticker). Prices are in the figures'
currency: the marketplace's converted at today's stored rate (the holdings'
`fx` rate; never worked out from a rounded price: $0.03 -> £0.02 is 0.667,
the rate 0.78). last_read_ts: the newest read listed, for the header.
Worked out once and kept KEEP_S (core/warm), then a page is a slice.
"""
import math
import threading

from core import clock, db, scheduler, warm
from portfolio import dashboard, saved

SPANS = {'24h': 86400, '7d': 7 * 86400, '30d': 30 * 86400}
SORTS = ('money', 'pct')
PER_PAGE = 10
SPARK_MAX = 60
KEEP_S = 300
WARM_EVERY_S = 300
SPAN_WORDS = {'24h': 'the last 24 hours', '7d': 'the last 7 days', '30d': 'the last 30 days'}


def _r2(v):
    return None if v is None else round(v + 0.0, 2)


def stale():
    """Something changed (any write the app answers: an item hidden ...): work it out again."""
    warm.drop('moves')


def moves(span='24h', steamid=None, sort='money', up_page=1, down_page=1, now=None, saved_ok=False):
    """One page of rising and one of falling held items over `span`.
    -> {span, since_ts, until_ts, source, market, currency, sort, per_page, basis,
        up: {items, page, pages, total}, down: {...}}"""
    if span not in SPANS:
        raise ValueError('span must be 24h, 7d or 30d.')
    if sort not in SORTS:
        raise ValueError('sort must be money or pct.')
    if now is None:
        key = ('moves', span, steamid)
        last = saved.load(f'moves-{span}') if saved_ok and not steamid and warm.peek(key) is None else None
        if last:
            # 20 Nov 2026 (stage 6): just after a restart, the last saved list at once ("updating")
            threading.Thread(target=lambda: warm.answer(key, lambda: _work_out(span, None, None), KEEP_S),
                             daemon=True, name='moves.warm').start()
            full = last
        else:
            full = warm.answer(key, lambda: _work_out(span, steamid, None), KEEP_S)
            if not steamid:
                saved.save(f'moves-{span}', full)
    else:
        full = _work_out(span, steamid, now)
    key = (lambda i: -abs(i['amount'])) if sort == 'money' else (lambda i: -abs(i['pct']))
    out = {k: v for k, v in full.items() if k not in ('up', 'down')}
    out['sort'] = sort
    out['per_page'] = PER_PAGE
    out['up'] = _page(sorted(full['up'], key=key), up_page)
    out['down'] = _page(sorted(full['down'], key=key), down_page)
    return out


def _page(items, page):
    pages = max(1, math.ceil(len(items) / PER_PAGE))
    try:
        page = min(pages, max(1, int(page)))
    except (TypeError, ValueError):
        page = 1
    return {'items': items[(page - 1) * PER_PAGE:page * PER_PAGE], 'page': page, 'pages': pages, 'total': len(items)}


def _work_out(span, steamid, now):
    from portfolio import price_history
    from portfolio import view as pview
    now = int(clock.now() if now is None else now)
    since = now - SPANS[span]
    # 20 Nov 2026 (stage 6): the Portfolio's kept view; worked out afresh for a given time (a check, the trial)
    view = dashboard.view_kept(steamid) if now is None else dashboard.view(steamid, dashboard.view_default())
    hero, rows = view['hero'], view['holdings']
    source = dashboard.chart_source() if hero['source'] == dashboard.BEST else hero['source']
    hidden = pview.hidden()

    held = {}           # name -> {worth, quantity, first row, series (kind, win), raw currency, rate}
    for h in rows:
        n, v = h['market_hash_name'], h.get('value')
        if not v or n in hidden:
            continue
        if v.get('held') or v.get('corrected') or v.get('source', source) != source:
            continue
        g = held.get(n)
        if g is None:
            g = held[n] = {'worth': None, 'quantity': 0, 'row': h, 'series': (v.get('kind'), v.get('window')),
                           'currency': v.get('original_currency', v['currency']),
                           'rate': (v.get('fx') or {}).get('rate') or 1.0}
        if h.get('net_total') is not None:
            g['worth'] = (g['worth'] or 0.0) + h['net_total']
        g['quantity'] += h.get('quantity') or 0
        if (h.get('net_total') or 0) > (g['row'].get('net_total') or 0):
            g['row'] = h

    reads = _reads(source, held, since, since - SPANS[span])
    up, down = [], []
    for n, g in held.items():
        item = _move(n, g, reads.get(n), since, now)
        if item:
            (up if item['amount'] > 0 else down).append(item)
    return {'span': span, 'since_ts': since, 'until_ts': now, 'source': source,
            'market': price_history._title(source), 'currency': hero['currency'],
            'basis': (f"Each item's price reads on {price_history._title(source)} over {SPAN_WORDS[span]}; "
                      f"the money is its worth after fees today moved by that change."),
            'last_read_ts': max((i['last_ts'] for i in up + down), default=None),
            'up': up, 'down': down}


def _reads(source, held, since, oldest):
    """{name: (start (ts, price) | None, [(ts, price), ...] in the span)} in the raw
    currency; the start is the last read at or before `since`, if not before `oldest`."""
    by_series = {}
    for n, g in held.items():
        by_series.setdefault(g['series'], []).append(n)
    out = {n: [None, []] for n in held}
    conn = db.connect()
    try:
        for (kind, win), names in by_series.items():
            for i in range(0, len(names), 500):
                chunk = names[i:i + 500]
                for r in conn.execute('SELECT market_hash_name, ts, price, currency FROM price_points '
                                      'WHERE source=? AND kind=? AND win IS ? AND ts>? AND market_hash_name IN (%s) '
                                      'ORDER BY ts, id' % ','.join('?' * len(chunk)),
                                      [source, kind, win, since] + chunk):
                    if r['currency'] == held[r['market_hash_name']]['currency'] and r['price'] > 0:
                        out[r['market_hash_name']][1].append((r['ts'], r['price']))
            for n in names:
                r = conn.execute('SELECT ts, price, currency FROM price_points WHERE market_hash_name=? AND source=? '
                                 'AND kind=? AND win IS ? AND ts<=? AND ts>=? AND price>0 ORDER BY ts DESC, id DESC LIMIT 1',
                                 (n, source, kind, win, since, oldest)).fetchone()
                if r and r['currency'] == held[n]['currency']:
                    out[n][0] = (r['ts'], r['price'])
    finally:
        conn.close()
    return out


def _move(name, g, got, since, now):
    if not got:
        return None
    start, inside = got
    if not inside:
        return None                                   # no read in the span: it can't have moved in it
    # (time shown on the graph, price, the read's own time): the start price sits at the span's start
    pts = ([(since, start[1], start[0])] if start else []) + [(t, p, t) for t, p in inside]
    first, last = pts[0][1], pts[-1][1]
    if len(pts) < 2 or abs(last - first) < 1e-9:
        return None
    k = g['rate']
    amount = _r2((last - first) * k * g['quantity'])
    if amount is None or abs(amount) < 0.01:
        return None
    rising = amount > 0
    best = None
    for i in range(1, len(pts)):
        step = pts[i][1] - pts[i - 1][1]
        if (step > 0 if rising else step < 0) and (best is None or abs(step) > abs(best[0])):
            best = (step, i)
    jump = None
    if best:
        a, b = pts[best[1] - 1], pts[best[1]]
        jump = {'ts': b[2], 'prev_ts': a[2], 'from': _r2(a[1] * k), 'to': _r2(b[1] * k),
                'pct': round((b[1] / a[1] - 1) * 100, 1)}
    h = g['row']
    return {'id': h['id'], 'market_hash_name': name, 'name': h.get('name') or name, 'icon': h.get('icon'),
            'quantity': g['quantity'], 'worth': _r2(g['worth']), 'amount': amount,
            'pct': round((last / first - 1) * 100, 1), 'from_price': _r2(first * k), 'to_price': _r2(last * k),
            'last_ts': pts[-1][0], 'reads': len(inside), 'jump': jump,
            'points': [[t, _r2(p * k)] for t, p, _ in _thin(pts, (best[1] - 1, best[1]) if best else ())]
            + ([[now, _r2(last * k)]] if pts[-1][0] < now else [])}


def _thin(pts, keep=()):
    """At most SPARK_MAX points, oldest first: the first and last, the ones at
    indexes `keep` (the jump's two reads), and evenly picked between."""
    if len(pts) <= SPARK_MAX:
        return pts
    want = {0, len(pts) - 1} | {i for i in keep if 0 <= i < len(pts)}
    room = SPARK_MAX - len(want)
    step = (len(pts) - 1) / (room + 1)
    want |= {round(k * step) for k in range(1, room + 1)}
    return [pts[i] for i in sorted(want)]          # picks may coincide: never more than SPARK_MAX


def warm_job():
    """Home's card and the Moves tab open on 24 h: kept warm (every
    WARM_EVERY_S, on its own thread), so a first look never waits for it."""
    threading.Thread(target=moves, daemon=True, name='moves.warm').start()
    return {'started': True}


scheduler.register('moves.warm', WARM_EVERY_S, warm_job)
