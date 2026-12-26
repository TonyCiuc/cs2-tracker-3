"""portfolio/how_got.py -- "How you got them" (the platform redesign, step 3,
20 Oct 2026; the owner's Q2/Q15): every Copy you hold now, in one group by its
Origin, each group with the six ribbons the Unboxings tab had (spent, how
many, average cost, value now, P/L after your primary marketplace's fees,
ROI). Every counted Copy is in exactly one group, so the groups add up to
the Portfolio; an unknown cost is counted, never dropped.

A Copy's Origin, strongest record first (stored rows only, nothing sent):
  1. the Origin you confirmed (holding_assets.came_from);
  2. its asset id: a Token Redemption, a Steam Market purchase, a purchase on
     a marketplace you trade on (matched, or picked by you);
  3. its recorded cost (portfolio/copy_costs.py): a Token, Steam Market or
     marketplace purchase, an opening's or a trade-up's sum;
  4. Steam's inventory history of its arrival (opened, crafted, traded,
     dropped), and Steam's own trade record;
  5. otherwise Not recorded: your 5 Aug workbook's, found by a Storage Units
     read, or already there at the account's first read.

The openings, trade-ups and tokens themselves (every one, also what you no
longer hold) stay where they were worked out (portfolio/unboxings.py,
tradeups.py, tokens.py); the page shows them under this view.
"""
import json
import time

from core import db
from portfolio import containers, copy_costs, holdings, ribbons

BOOK = 'GBP'
GROUPS = (('steam_market', 'Steam Market'), ('marketplace', 'Marketplaces'), ('unboxed', 'Unboxed'),
          ('trade_up', 'Trade-ups'), ('token', 'Tokens'), ('trade', 'Trades'), ('drop', 'Drops'),
          ('other', 'Other'), ('not_recorded', 'Not recorded'))
SUBS = {'unboxed': (('cases', 'Cases & Capsules'), ('terminals', 'Terminals'), ('souvenirs', 'Souvenir packages'),
                    ('other', 'Other unboxables')),
        'not_recorded': (('workbook', 'From your 5 Aug workbook'), ('storage_read', 'Found by a Storage Units read'),
                         ('earlier', 'Already there at the first read'))}
_EVENT = {'container_opened': 'unboxed', 'trade_up': 'trade_up', 'trade': 'trade', 'game_drop': 'drop',
          'market_purchase': 'steam_market'}
_COST = {'token': 'token', 'market': 'steam_market', 'trade': 'marketplace', 'unbox': 'unboxed',
         'trade_up': 'trade_up'}
ITEMS_MAX = 60
KEEP_S = 60                    # a view is kept a minute, and dropped by any change you make (stale())
_KEPT = {}


def stale():
    """Something changed (any write the app answers): work the view out again."""
    _KEPT.clear()


def _context(conn):
    from steam import inv_history
    q = lambda sql: {(r[0], r[1]) for r in conn.execute(sql)}       # noqa: E731
    events = {}
    for e in inv_history.events():
        events[(e['steamid'], e['event_ts'], e['kind'])] = e
    arrivals = {}
    for r in conn.execute("SELECT steamid, asset_id, evidence FROM inventory_changes WHERE change='arrived' "
                          "AND status != 'returned' ORDER BY noticed_at"):
        ev = json.loads(r['evidence'] or '{}')
        if ev.get('source') == 'inventory_history':
            arrivals[(r['steamid'], r['asset_id'])] = ev
    return {'tokens': q('SELECT steamid, asset_id FROM token_redemptions'),
            'market': q('SELECT steamid, asset_id FROM market_purchases WHERE asset_id IS NOT NULL'),
            'venue': q("SELECT steamid, matched FROM venue_trades WHERE kind='buy' AND matched IS NOT NULL"),
            'traded': {r[0] for r in conn.execute("SELECT new_asset_id FROM steam_trades WHERE direction='received' "
                                                  'AND new_asset_id IS NOT NULL')},
            'arrivals': arrivals, 'events': events}


def _unbox_sub(name):
    return containers.tab_of(containers.classify(name)) if name else 'other'


def origin_of(c, ctx):
    """One counted Copy -> (group, sub or None)."""
    key = (c['steamid'], c['asset_id'])
    if c['came_from']:
        g = c['came_from'] if c['came_from'] in dict(GROUPS) else 'other'
        if g == 'unboxed':
            d = json.loads(c['came_from_detail'] or '{}').get('detail')
            return g, containers.tab_of(d) if d in containers.KINDS else 'other'
        return g, None
    if key in ctx['tokens']:
        return 'token', None
    if key in ctx['market']:
        return 'steam_market', None
    if key in ctx['venue'] or c['bought_source']:
        return 'marketplace', None
    ev = ctx['arrivals'].get(key) or {}
    g = _COST.get(c['cost_source'])           # its recorded cost names where it came from
    if g is None:
        g = _EVENT.get(ev.get('kind'))
    if g == 'unboxed':
        e = ctx['events'].get((c['steamid'], ev.get('at'), 'container_opened')) or {}
        parts = [n for n in e.get('items_out') or [] if not n.rstrip().lower().endswith('key')]
        return g, _unbox_sub(parts[0] if parts else None)
    if g:
        return g, None
    if c['asset_id'] in ctx['traded']:
        return 'trade', None
    if ev.get('source') == 'inventory_history':
        return 'other', None
    if c['origin'] == 'workbook':
        return 'not_recorded', 'workbook'
    if c['origin'] == 'storage_read':
        return 'not_recorded', 'storage_read'
    return 'not_recorded', 'earlier'


def by_holding(steamid=None):
    """{holding_id: {group: copies}}: each held Copy's Origin group, as this view groups it
    (22 Nov 2026: Moves' "How you got it" filter). Stored rows only."""
    conn = db.connect()
    try:
        q = ('SELECT a.steamid, a.asset_id, a.holding_id, a.cost_source, a.came_from, a.came_from_detail, '
             'a.bought_source, a.origin FROM holding_assets a JOIN holdings h ON h.id=a.holding_id WHERE ' + holdings.HELD)
        args = []
        if steamid:
            q += ' AND a.steamid=?'
            args.append(steamid)
        copies = [dict(r) for r in conn.execute(q, args)]
        ctx = _context(conn)
    finally:
        conn.close()
    out = {}
    for c in copies:
        g = origin_of(c, ctx)[0]
        d = out.setdefault(c['holding_id'], {})
        d[g] = d.get(g, 0) + 1
    return out


def _rate(cur, rates):
    if cur not in rates:
        from core import fx
        rates[cur] = (fx.rate(cur, BOOK) or {}).get('rate')
    return rates[cur]


def view(steamid=None, source=None):
    """-> {groups: [{key, title, copies, ribbons, items, subs}], totals,
    currency, market, source, source_label}; kept KEEP_S seconds."""
    from marketplaces import markets
    source = source or markets.primary()
    key = (steamid, source)
    hit = _KEPT.get(key)
    if hit and time.time() - hit[0] < KEEP_S:
        return hit[1]
    out = _view(steamid, source)
    _KEPT[key] = (time.time(), out)
    return out


def _view(steamid, source):
    from portfolio import dashboard
    d = dashboard.view_kept(steamid, source)          # 20 Nov 2026: the Portfolio's kept view (stage 6)
    by_id = {h['id']: h for h in d['holdings']}
    conn = db.connect()
    try:
        q = ('SELECT a.steamid, a.asset_id, a.holding_id, a.cost, a.cost_currency, a.cost_source, a.came_from, '
             'a.came_from_detail, a.bought_source, a.origin FROM holding_assets a JOIN holdings h ON h.id=a.holding_id '
             'WHERE ' + holdings.HELD)
        args = []
        if steamid:
            q += ' AND a.steamid=?'
            args.append(steamid)
        copies = [dict(r) for r in conn.execute(q, args)]
        ctx = _context(conn)
    finally:
        conn.close()
    rates, rows = {}, {}
    for c in copies:
        h = by_id.get(c['holding_id'])
        if h is None:                     # a holding the dashboard doesn't list (nothing counted): not here either
            continue
        cost = c['cost']
        if cost is not None and (c['cost_currency'] or BOOK).upper() != BOOK:
            r = _rate((c['cost_currency'] or BOOK).upper(), rates)
            cost = cost * r if r else None
        g, sub = origin_of(c, ctx)
        row = ribbons.value_row({'holding_id': h['id'], 'name': h['market_hash_name'], 'source': c['cost_source']},
                                h, None if cost is None else ribbons.r2(cost) if cost >= 0.01 else round(cost, 4), d)
        rows.setdefault((g, sub), []).append(row)
    out = []
    for g, title in GROUPS:
        subs = []
        for s, stitle in SUBS.get(g, ((None, None),)):
            got = rows.get((g, s)) or []
            if got and s is not None:
                subs.append({'key': s, 'title': stitle, **_figures(got)})
        every = [r for (gg, _), rs in rows.items() if gg == g for r in rs]
        if every:
            out.append({'key': g, 'title': title, **_figures(every), 'subs': subs})
    every = [r for rs in rows.values() for r in rs]
    return {'groups': out, 'totals': _figures(every, items=False), 'currency': d['hero']['currency'],
            'source': source, 'source_label': d['hero']['source_label'], 'market': ribbons.market(d),
            'fx': d['hero']['fx'], 'notes': d['hero']['notes']}


def _figures(rows, items=True):
    """The six ribbons over these copies, and the items they are (largest value first)."""
    out = {'copies': len(rows), 'ribbons': ribbons.ribbons(rows)}
    if items:
        per = {}
        for r in rows:
            p = per.setdefault(r['holding_id'], {'holding_id': r['holding_id'], 'name': r['name'], 'icon': r['icon'],
                                                 'copies': 0, 'costed': 0, 'spent': 0.0, 'net_total': None,
                                                 'sources': {}})
            p['copies'] += 1
            if r['cost'] is not None:
                p['costed'] += 1
                p['spent'] += r['cost']
                lb = copy_costs.label(r['source'])
                p['sources'][lb] = p['sources'].get(lb, 0) + 1
            if r['net_each'] is not None:
                p['net_total'] = (p['net_total'] or 0.0) + r['net_each']
        lst = sorted(per.values(), key=lambda p: (-(p['net_total'] or 0), p['name']))
        for p in lst:
            p['spent'] = ribbons.r2(p['spent']) if p['costed'] else None
            p['net_total'] = ribbons.r2(p['net_total']) if p['net_total'] is not None else None
        out['items'] = lst[:ITEMS_MAX]
        out['items_more'] = max(0, len(lst) - ITEMS_MAX)
    return out
