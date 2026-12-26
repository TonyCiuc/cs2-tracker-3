"""portfolio/tradeups.py -- a trade-up's output gets the summed cost of its
inputs PROPOSED (slice 9b, owner 2026-10-01; Track2 portfolio/disposals.py
`_suggestion` / `_confirm_trade_up`: "cost carries over").

Steam's inventory history lists a trade-up ("Crafted") with the items that
went in (by name) and the one that came out. portfolio/history.py has already
matched each departing input to a copy (by name and time) and the output's
arrival to the event. Here each input's cost is its holding's cost per copy;
the output's proposed cost is their sum.

Track2's rule kept: the sum is only right when EVERY input is accounted
for, so an input that no read saw leave, or whose holding has no cost, is
reported by name and nothing is proposed (never a partial sum). Track2 read
a missing cost as 0; here it is "missing", said in words (and flagged, see
portfolio/flags.py). A cost of £0 is a cost and is summed.

Platform step 1 (20 Oct 2026, the owner's Q4): the sum is set on the output's
Copy by itself (portfolio/copy_costs.py, with Undo), kept beside a cost you
have; never a partial sum.
"""
import json

from core import db
from portfolio import corrections, pricing
from steam import inv_history

SOURCE = 'trade_up'
BOOK = corrections.BOOK_CURRENCY


def outputs(steamid=None):
    """Every trade-up output seen arriving: [{steamid, asset_id, name,
    holding_id, at, inputs: [{name, cost, estimate}], missing: [{name, why}],
    total (None unless every input has a cost), reason}]."""
    conn = db.connect()
    try:
        q = "SELECT * FROM inventory_changes WHERE change IN ('arrived','gone') AND status!='returned'"
        args = []
        if steamid:
            q += ' AND steamid=?'
            args.append(steamid)
        rows = [dict(r) for r in conn.execute(q + ' ORDER BY noticed_at, id', args)]
        costs = {r['id']: r for r in conn.execute('SELECT id, buy_price, buy_currency, cost_state FROM holdings')}
        own = {(r['steamid'], r['asset_id']): r for r in conn.execute(      # platform step 1: each input's own
            'SELECT steamid, asset_id, cost, cost_currency, cost_source FROM holding_assets WHERE cost IS NOT NULL')}
    finally:
        conn.close()
    for r in rows:
        r['ev'] = json.loads(r['evidence'] or '{}')
    trade = [r for r in rows if r['ev'].get('source') == 'inventory_history' and r['ev'].get('kind') == 'trade_up']
    events = {(e['steamid'], e['event_ts']): e for e in inv_history.events(steamid) if e['kind'] == 'trade_up'}
    out = []
    for a in (r for r in trade if r['change'] == 'arrived'):
        e = events.get((a['steamid'], a['ev'].get('at')))
        if not e:
            continue
        gone = [g for g in trade if g['change'] == 'gone' and g['steamid'] == a['steamid']
                and g['ev'].get('at') == e['event_ts']]
        inputs, missing = [], []
        for name in e['items_out']:
            g = next((g for g in gone if g['name'] == name), None)
            if g is None:
                missing.append({'name': name, 'why': 'not in any inventory read'})
                continue
            gone.remove(g)
            c = own.get((g['steamid'], g['asset_id']))
            h = costs.get(g['holding_id'])
            cost, cur, est = ((c['cost'], c['cost_currency'], c['cost_source'] == 'estimate') if c else
                              (h['buy_price'], h['buy_currency'], h['cost_state'] == 'estimate') if h else
                              (None, None, False))
            if cost is None:
                missing.append({'name': name, 'why': 'no cost'})
            elif est:                         # platform step 1: only recorded costs add up to a Copy's cost
                missing.append({'name': name, 'why': "only an estimate from today's price"})
            elif (cur or BOOK).upper() != BOOK:
                missing.append({'name': name, 'why': f"cost in {cur}"})
            else:
                inputs.append({'name': name, 'cost': round(cost, 2), 'estimate': False})
        many = len(e['items_in']) > 1
        total = None if (missing or many) else round(sum(i['cost'] for i in inputs), 2)
        if missing:
            names = ', '.join(sorted({m['name'] for m in missing}))
            reason = (f"{len(missing)} of {len(e['items_out'])} inputs have no usable cost ({names}), so the output's "
                      'cost is not proposed: a partial sum would understate it. Cost those inputs, or type the cost.')
        elif many:
            reason = 'More than one item came out, so the summed cost cannot be split by itself. Type the cost.'
        else:
            parts = []
            for n in dict.fromkeys(i['name'] for i in inputs):
                these = [i for i in inputs if i['name'] == n]
                cost = pricing.money(these[0]['cost'], BOOK)
                parts.append(f'{len(these)}× {n} at {cost}' if len(these) > 1 else f'{n} {cost}')
            reason = (f"Summed cost of its {len(inputs)} inputs: {' + '.join(parts)}"
                      + (' (some of them estimated)' if any(i['estimate'] for i in inputs) else '') + '.')
        out.append({'steamid': a['steamid'], 'asset_id': a['asset_id'], 'name': a['name'],
                    'holding_id': a['holding_id'], 'at': e['event_ts'], 'inputs': inputs, 'missing': missing,
                    'total': total, 'reason': reason})
    return out


def _found():
    found = outputs()
    costs = {(t['steamid'], t['asset_id']): (round(t['total'] * 100), BOOK) for t in found if t['total'] is not None}
    notes = {(t['steamid'], t['asset_id']): t['reason'] for t in found}
    return found, costs, notes


def propose():
    """The output's cost on its Copy (platform step 1, per copy) when every
    input has a cost. -> counts"""
    _, costs, notes = _found()
    return corrections.from_costs(SOURCE, costs, note=lambda keys: notes.get(keys[0]))


def view(source='skinport', steamid=None):
    """The Trade-ups tab (v1.1): every trade-up output, newest first, with its
    cost (the summed inputs; else, when it is the only copy, the holding's
    recorded cost; else unknown, listed and counted), value now, after fees,
    P/L and the six ribbons."""
    from portfolio import ribbons
    d, by_id = ribbons.priced(source, steamid)
    rows = []
    for t in sorted(outputs(steamid), key=lambda t: -t['at']):
        h = by_id.get(t['holding_id'])
        own = (h and h['quantity'] == 1 and h['buy_price'] is not None and h.get('cost_state') != 'estimate'
               and (h.get('buy_currency') or BOOK).upper() == BOOK)
        if t['total'] is not None:
            cost, basis = t['total'], 'recorded'
        elif own:
            cost, basis = ribbons.r2(h['buy_price']), 'holding'
        else:
            cost, basis = None, 'unknown'
        rows.append(ribbons.value_row({**t, 'cost_basis': basis}, h, cost, d))
    return {'tab': 'tradeups', 'rows': rows, 'ribbons': ribbons.ribbons(rows), 'currency': d['hero']['currency'],
            'source': source, 'source_label': d['hero']['source_label'], 'market': ribbons.market(d),
            'fx': d['hero']['fx'], 'notes': d['hero']['notes'], 'sources': d['sources'],
            'proposals': {'pending': corrections.listing(SOURCE), 'applied': corrections.listing(SOURCE, 'applied'),
                          'withdrawn': corrections.listing(SOURCE, 'withdrawn')}}
