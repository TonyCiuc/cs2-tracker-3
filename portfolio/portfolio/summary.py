"""portfolio/summary.py -- the Portfolio's first screen (Phase U, 2026-10-12).

The one place the figures a person wants first are worked out. The Portfolio
hero, its chart, each row's change and Home's portfolio card all read
first_screen(), so they cannot disagree:

  worth       what you'd get if you sold everything today, after fees
              (dashboard.view's net_total; by default every holding on your
              primary marketplace, and an item it has no price for is
              unpriced: owner, 21 Oct 2026. It was each holding's own best
              place to sell before then)
  paid,       on holdings with both a price and a cost, as the hero always
  profit      worked them out (after fees - paid)
  line        the value on each day: every holding at its after-fee value
              today, times its price on the chart's marketplace that day
              divided by its latest price there (the factor). Before an
              item's first price there it counts at that first price; the
              factor is kept within [1/3, 3], so one odd price moves one item
              a little, never the whole line; a holding with no daily price
              there stays flat. So the last day is exactly `worth`.
  change      since your last look, read off that line. A look is a day,
              because prices are daily (compare_day()).
  movers      the biggest rises and falls in money since then, same factor
  day         30 Oct 2026 (Home's moves ticker, owner: "my skins which have
              the highest highs, and the most lowest lows in the last 24
              hours"): the change and the DAY_MOVERS biggest rises and falls
              since yesterday, read off the same line (prices are daily: it
              compares with the last price on or before yesterday)

Why not price_history.portfolio_series()? It counts an item only from its
first price, and follows raw prices: its 10 Oct 2026 jump was 91 stickers
Skinport priced at £1.61 each instead of about £0.02 (+£145 in a day).
Following each item on its own best marketplace was tried on live data and
dropped: DMarket's daily prices swing £35-70 a day on 100 cases.

A marketplace quoting in another currency moves the line by its own prices'
ratio; the day's exchange rate is not applied (the ratio doesn't need it).
"""
import datetime
import json

from core import clock, db
from portfolio import dashboard, price_history

LOOK_KEY = 'summary.look'
FACTOR_MIN, FACTOR_MAX = 1 / 3, 3.0
MOVERS = 3
DAY_MOVERS = 10
BASIS = "Each item at its value today, moved by {market}'s daily prices."


def _r2(v):
    return None if v is None else round(v + 0.0, 2)


def _day_before(day):
    return (datetime.date.fromisoformat(day) - datetime.timedelta(days=1)).isoformat()


def compare_day(now=None, mark=False):
    """The day "since your last look" compares with. The first look on a new
    day compares with the day of the look before it; later looks that day
    keep that day. With nothing stored, yesterday. mark=True records this
    look (the Portfolio page and Home's card do; other reads only peek)."""
    today = price_history.day_of(clock.now() if now is None else now)
    try:
        st = json.loads(db.get_setting(LOOK_KEY) or 'null')
    except ValueError:
        st = None
    last = st.get('last_open_day') if isinstance(st, dict) else None
    if not isinstance(last, str) or len(last) != 10:
        new = {'last_open_day': today, 'compare_day': _day_before(today)}
    elif last < today:
        new = {'last_open_day': today, 'compare_day': last}
    else:                                     # the same day (or the clock went back): keep it
        was = st.get('compare_day')
        new = {'last_open_day': last,
               'compare_day': was if isinstance(was, str) and was < today else _day_before(today)}
    if mark and new != st:
        db.set_setting(LOOK_KEY, json.dumps(new))
    return new['compare_day']


def _closes(source, names):
    """{name: [(day, close)]} oldest first: one price a day on `source`, by
    the valuation ladder (as the charts and sparklines pick it).
    20 Nov 2026 (stage 6): kept as the Portfolio's view is (dashboard.VIEW_KEEP_S,
    dropped with it): 12 s of Home's 13 when the price history is not in memory."""
    from core import warm
    names = sorted({n for n in names if n})
    if not names:
        return {}
    price_history.rolled()
    return warm.answer(('view', 'closes', source, tuple(names)), lambda: _closes_now(source, names),
                       dashboard.VIEW_KEEP_S, dashboard.VIEW_MAX_S)


def _closes_now(source, names):
    from portfolio import pricing
    rank = {(k, w or ''): i for i, (k, w, _) in enumerate(pricing.LADDER)}
    best = {}
    conn = db.connect()
    try:
        for i in range(0, len(names), 500):
            chunk = names[i:i + 500]
            for r in conn.execute('SELECT market_hash_name, kind, win, day, close, volume FROM price_daily '
                                  'WHERE source=? AND market_hash_name IN (%s)' % ','.join('?' * len(chunk)),
                                  [source] + chunk):
                k = rank.get((r['kind'], r['win'] or ''))
                if k is None or (r['kind'] == 'sale_agg' and not r['volume']):
                    continue
                key = (r['market_hash_name'], r['day'])
                if key not in best or k < best[key][0]:
                    best[key] = (k, r['close'])
    finally:
        conn.close()
    out = {}
    for (name, day), (_, close) in sorted(best.items(), key=lambda kv: kv[0][1]):
        out.setdefault(name, []).append((day, close))
    return out


def _factors(closes, days):
    """{name: {day: factor}} for every day in `days`: that day's price (the
    last one on or before it; before the first, the first) over the latest,
    kept within [FACTOR_MIN, FACTOR_MAX]. A name whose latest price is 0 is
    left out (it stays flat)."""
    out = {}
    for name, s in closes.items():
        last = s[-1][1]
        if not last or last <= 0:
            continue
        f, j, cur = {}, 0, s[0][1]
        for d in days:
            while j < len(s) and s[j][0] <= d:
                cur = s[j][1]
                j += 1
            f[d] = min(FACTOR_MAX, max(FACTOR_MIN, cur / last))
        out[name] = f
    return out


def first_screen(steamid=None, mark=False, view=None, now=None, since_day=None):
    """The first screen's figures for one account (steamid) or all (None).
    `view`: a dashboard.view() already worked out for the same account, so a
    page read values everything once. mark=True records a look. since_day:
    compare with that day instead of your last look (the digest's fixed
    windows; never records a look). Each holding row in `view` gains
    `change` and `change_pct` since the compare day (None: no daily price on
    the chart's marketplace).

    -> {worth, market_value, paid, profit, profit_pct, currency,
        change: {amount, pct, since_day, compare_day} | None,
        movers: {up: [...], down: [...]}, line: {source, market, basis, points},
        day: {change, from_day (the line's day it reads), up, down} | None,
        coverage, attention, freshness}"""
    now = clock.now() if now is None else now
    view = view if view is not None else dashboard.view(steamid, dashboard.view_default())
    hero, rows = view['hero'], view['holdings']
    worth = hero['net_total']
    cmp_day = since_day if since_day else compare_day(now, mark)
    today = price_history.day_of(now)
    source = dashboard.chart_source() if hero['source'] == dashboard.BEST else hero['source']
    market = price_history._title(source)

    net, first_id = {}, {}
    for h in rows:
        if h.get('net_total') is None:
            continue
        n = h['market_hash_name']
        net[n] = net.get(n, 0.0) + h['net_total']
        if n not in first_id or h['net_total'] > first_id[n][1]:
            first_id[n] = (h['id'], h['net_total'], h)
    # 21 Oct 2026: an item whose odd latest read is held back (pricing._hold_odd) is valued at its week's
    # price; its daily closes still carry the odd read, so it stays flat here: no move, no mover
    # 19 Nov 2026: so is an item filled from another marketplace (dashboard._fill): the chart's marketplace has
    # no price for it today, so its old closes there say nothing about the price it is valued at
    held = {h['market_hash_name'] for h in rows if (h.get('value') or {}).get('held') or (h.get('value') or {}).get('fallback')}
    closes = {n: c for n, c in _closes(source, net).items() if n not in held}
    days = sorted({d for s in closes.values() for d, _ in s if d <= today})
    if days and days[-1] < today:
        days.append(today)               # nothing newer on that marketplace yet: today is `worth`
    fac = _factors(closes, days)
    flat = sum(v for n, v in net.items() if n not in fac)
    points = []
    for d in days:
        points.append({'day': d, 'value': _r2(flat + sum(net[n] * f[d] for n, f in fac.items()))})
    if points and worth is not None:
        points[-1]['value'] = worth      # every factor is 1 on the last day: exactly the big number

    def change_since(day):
        """(the change since `day`, the line's day it reads) or (None, None) without a line."""
        if not points or worth is None:
            return None, None
        prior = next((p for p in reversed(points) if p['day'] <= day), points[0])
        amount = _r2(worth - prior['value'])
        return ({'amount': amount, 'pct': _r2(amount / prior['value'] * 100) if prior['value'] else None,
                 'since_day': max(day, points[0]['day']), 'compare_day': day}, prior['day'])

    change, prior_day = change_since(cmp_day)

    def moved(n, value_now, pday):
        f = fac.get(n, {}).get(pday) if pday else None
        if f is None:
            return None, None
        return _r2(value_now * (1 - f)), round((1 / f - 1) * 100, 1)

    for h in rows:
        h['change'], h['change_pct'] = (moved(h['market_hash_name'], h['net_total'], prior_day)
                                        if h.get('net_total') is not None else (None, None))
    from portfolio import view as pview                # Phase V
    hidden = pview.hidden()
    include = pview.totals_include_hidden()
    qty = {}
    for r in rows:
        qty[r['market_hash_name']] = qty.get(r['market_hash_name'], 0) + (r.get('quantity') or 0)

    def movers(pday, k):
        """The k biggest rises and the k biggest falls in money since the line's day pday."""
        out = []
        for n, value_now in net.items():
            if n in hidden:
                continue                 # a hidden item is never listed as a mover
            amount, pct = moved(n, value_now, pday)
            if amount is None or abs(amount) < 0.01:
                continue
            h = first_id[n][2]
            out.append({'id': h['id'], 'market_hash_name': n, 'name': h.get('name') or n, 'icon': h.get('icon'),
                        'quantity': qty[n], 'amount': amount, 'pct': pct, 'worth': _r2(value_now)})
        return (sorted((m for m in out if m['amount'] > 0), key=lambda m: -m['amount'])[:k],
                sorted((m for m in out if m['amount'] < 0), key=lambda m: m['amount'])[:k])

    up, down = movers(prior_day, MOVERS)

    no_cost = sum(1 for h in rows if h.get('buy_price') is None and h.get('cost_state') != 'blank')
    factor = (lambda n: fac.get(n, {}).get(prior_day)) if prior_day else None
    held_hidden = [h for h in rows if h['market_hash_name'] in hidden and (h.get('quantity') or 0) > 0]
    hid = {'count': len({h['market_hash_name'] for h in held_hidden}),
           'worth': _r2(sum(h['net_total'] for h in held_hidden if h.get('net_total') is not None))}
    figures = {'worth': worth, 'market_value': hero['value_total'], 'paid': hero['invested'], 'profit': hero['pl'],
               'profit_pct': hero['pct'], 'change': change}
    shown = rows
    if not include and held_hidden:
        shown = [h for h in rows if h['market_hash_name'] not in hidden]
        figures = _figures(shown, factor, change)
    accounts = _accounts(shown, factor)
    day_change, day_prior = change_since(_day_before(today))
    day = None
    if day_change is not None:
        if not include and held_hidden:
            day_change = _figures(shown, lambda n: fac.get(n, {}).get(day_prior), day_change)['change']
        d_up, d_down = movers(day_prior, DAY_MOVERS)
        day = {'change': day_change, 'from_day': day_prior, 'up': d_up, 'down': d_down}
    return {
        **figures, 'currency': hero['currency'], 'source': hero['source'],
        'source_label': hero['source_label'],
        'movers': {'up': up, 'down': down},
        'day': day,
        'line': {'source': source, 'market': market, 'basis': BASIS.format(market=market), 'points': points,
                 'includes_hidden': bool(held_hidden)},
        'hidden': {**hid, 'totals_include_hidden': include, 'counted': include or not held_hidden},
        'coverage': {'valued': hero['valued'], 'of': hero['holdings'], 'followed': len(fac),
                     'flat': sum(1 for n in net if n not in fac)},
        'attention': {'flags': hero.get('flags_open') or 0, 'no_cost': no_cost},
        'freshness': _freshness(view, now),
        'basis': _basis(shown, hero['currency'], now),
        'accounts': accounts,
        'connected': bool(_connected()),          # platform step 5: none -> Home shows the Connect card
    }


def _connected():
    from steam import accounts as steam_accounts
    return steam_accounts.active_steamids()


def _figures(rows, factor, change):
    """Phase V: the first screen's figures over these rows only (the hidden
    items left out), added up as the hero adds them: worth after fees over
    priced holdings, paid and profit over holdings with both a price and a
    cost, the change since the compare day over the items the chart follows."""
    worth = paid = profit = value = moved = 0.0
    priced = pls = followed = 0
    for h in rows:
        if h.get('net_total') is not None:
            worth += h['net_total']
            priced += 1
            f = factor(h['market_hash_name']) if factor else None
            if f is not None:
                moved += h['net_total'] * (1 - f)
                followed += 1
        if h.get('value_total') is not None:
            value += h['value_total']
        if h.get('pl') is not None and h.get('invested') is not None:
            paid += h['invested']
            profit += h['pl']
            pls += 1
    worth = _r2(worth) if priced else None
    paid, profit = (_r2(paid), _r2(profit)) if pls else (None, None)
    ch = None
    if change is not None and worth is not None:
        amount = _r2(moved) if followed else 0.0
        before = worth - amount
        ch = {**change, 'amount': amount, 'pct': _r2(amount / before * 100) if before else None}
    return {'worth': worth, 'market_value': _r2(value) if priced else None, 'paid': paid, 'profit': profit,
            'profit_pct': _r2(profit / paid * 100) if (profit is not None and paid) else None, 'change': ch}


def _account_names():
    conn = db.connect()
    try:
        return {r['steamid']: (r['account_name'], bool(r['is_current'])) for r in conn.execute(
            "SELECT steamid, account_name, is_current FROM accounts WHERE status='active'")}
    finally:
        conn.close()


def _storage_read_at():
    """{steamid: when its latest applied Storage Units read was} (Full build)."""
    from core import db
    conn = db.connect()
    try:
        return {r[0]: r[1] for r in conn.execute(
            "SELECT steamid, MAX(at) FROM storage_reads WHERE status='applied' GROUP BY steamid")}
    finally:
        conn.close()


def _accounts(rows, factor):
    """2026-10-14 (Home's "By account"): the same figures split by Steam
    account, adding up exactly to the totals: worth after fees, copies, the
    part in Storage Units (storage_read_at: the account's latest applied Storage Units read, or None
    while the 5 Aug workbook's stored copies still stand in), paid and profit over the holdings
    that have both (as the hero adds them), and the change since the compare
    day (`factor(name)` = that day's price / today's, None = not followed).
    -> [{steamid, name, current, worth, copies, holdings, in_storage,
         inventory_worth, storage_worth, paid, profit, change, change_pct,
         share_pct}], largest first."""
    names = _account_names()
    read_at = _storage_read_at()
    acc = {}
    for h in rows:
        sid = h.get('steamid')
        a = acc.setdefault(sid, {'worth': 0.0, 'storage': 0.0, 'copies': 0, 'holdings': 0, 'in_storage': 0,
                                 'paid': 0.0, 'profit': 0.0, 'pls': 0, 'change': 0.0, 'followed': 0})
        q = h.get('quantity') or 0
        stored = h.get('in_storage') or 0
        a['copies'] += q
        a['holdings'] += 1
        a['in_storage'] += stored
        net = h.get('net_total')
        if net is not None:
            a['worth'] += net
            a['storage'] += net * stored / q if q else 0.0
            f = factor(h['market_hash_name']) if factor else None
            if f is not None:
                a['change'] += net * (1 - f)
                a['followed'] += 1
        if h.get('pl') is not None and h.get('invested') is not None:
            a['paid'] += h['invested']
            a['profit'] += h['pl']
            a['pls'] += 1
    total = sum(a['worth'] for a in acc.values())
    for sid in names:
        acc.setdefault(sid, {'worth': 0.0, 'storage': 0.0, 'copies': 0, 'holdings': 0, 'in_storage': 0,
                             'paid': 0.0, 'profit': 0.0, 'pls': 0, 'change': 0.0, 'followed': 0})
    out = []
    for sid, a in acc.items():
        name, current = names.get(sid, (None, False))
        change = _r2(a['change']) if factor and a['followed'] else None
        before = a['worth'] - a['change']
        out.append({
            'steamid': sid, 'name': name or (f'…{str(sid)[-4:]}' if sid else 'No account'), 'current': current,
            'worth': _r2(a['worth']), 'copies': a['copies'], 'holdings': a['holdings'],
            'in_storage': a['in_storage'], 'inventory_worth': _r2(a['worth'] - a['storage']),
            'storage_worth': _r2(a['storage']), 'storage_read_at': read_at.get(sid),
            'paid': _r2(a['paid']) if a['pls'] else None, 'profit': _r2(a['profit']) if a['pls'] else None,
            'change': change,
            'change_pct': _r2(a['change'] / before * 100) if change is not None and before else None,
            'share_pct': round(a['worth'] / total * 100, 1) if total else None})
    out.sort(key=lambda a: (-(a['worth'] or 0), a['name']))
    return out


def _basis(rows, currency, now):
    """2 Nov 2026 (the reliability overhaul): what the figures stand on, so a
    recorded cost, an estimate and an old price stay told apart. Nothing here
    changes a figure.

      estimated / estimated_copies   the part of Paid that is an estimate
            (copy_costs 'estimate': the price when the copy was first seen),
            over the same holdings Paid adds up (priced and costed);
      recorded_paid / recorded_profit   Paid and Profit on recorded costs alone
            (those copies only: what they bring after fees - what they cost);
      prices: priced holdings, how many have a price over a day old on the
            marketplace the figures are on, and the oldest one's age (hours);
            no_listing: of those, read since with no listing there (last price kept).
    -> dict"""
    from portfolio import copy_costs
    est = est_n = rec_paid = rec_profit = 0.0
    rec_n = 0
    split_ok = True
    ages = []
    no_listing = 0
    reads = {}
    for h in rows:
        v = h.get('value') or {}
        if v.get('ts'):
            ages.append(now - v['ts'])
            src = v.get('source')
            if src and now - v['ts'] > 86400:
                # 3 Nov 2026: read since this price came, with no listing then (6 rare stickers on CSFloat):
                # the last price is kept, and Home says why it is old
                if src not in reads:
                    from portfolio import item_reads
                    reads[src] = item_reads.state(src, 'prices')['read']
                if int(reads[src].get(h.get('market_hash_name')) or 0) > v['ts'] + 3 * 3600:
                    no_listing += 1
        if h.get('pl') is None or h.get('invested') is None or h.get('net_each') is None:
            continue
        bd = h.get('cost_breakdown') or []
        if any((b.get('currency') or 'GBP').upper() != (currency or 'GBP').upper() for b in bd):
            split_ok = False
            continue
        e_cost = sum(b['n'] * b['each'] for b in bd if b['source'] == copy_costs.ESTIMATE)
        e_n = sum(b['n'] for b in bd if b['source'] == copy_costs.ESTIMATE)
        r_n = sum(b['n'] for b in bd if b['source'] != copy_costs.ESTIMATE)
        r_cost = sum(b['n'] * b['each'] for b in bd if b['source'] != copy_costs.ESTIMATE)
        est += e_cost
        est_n += e_n
        if r_n:
            rec_n += r_n
            rec_paid += r_cost
            rec_profit += h['net_each'] * r_n - r_cost
    day = 86400
    return {'estimated': _r2(est), 'estimated_copies': int(est_n), 'recorded_paid': _r2(rec_paid),
            'recorded_profit': _r2(rec_profit), 'recorded_copies': rec_n, 'split_complete': split_ok,
            'prices': {'priced': len(ages), 'over_day': sum(1 for a in ages if a > day),
                       'over_week': sum(1 for a in ages if a > 7 * day),
                       'oldest_h': int(max(ages) // 3600) if ages else None, 'no_listing': no_listing}}


def _freshness(view, now):
    """{newest, warn}: when the newest price was read, and one short reason
    to look at Settings -> Fetch status (a marketplace with prices that is
    waiting, off or failing, or no new price for a day), else None."""
    newest = view['hero'].get('priced_at')
    warn = None
    for s in view.get('source_strip') or []:
        if not s.get('has_prices'):
            continue
        if s.get('state') == 'waiting':
            w = s.get('waiting') or {}
            warn = f"{s['title']} asked us to wait{' until ' + w['clock'] if w.get('clock') else ''}"
        elif s.get('state') == 'off':
            warn = f"{s['title']} prices are turned off"
        elif s.get('problem'):
            warn = f"{s['title']}: {s['problem'].get('title') or 'its last read failed'}"
        if warn:
            break
    if not warn and newest and now - newest > 86400:
        warn = f'No new prices for {int((now - newest) // 86400)} day{"" if now - newest < 2 * 86400 else "s"}'
    return {'newest': newest, 'warn': warn}
