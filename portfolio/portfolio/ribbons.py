"""portfolio/ribbons.py -- the six ribbons every Unboxings tab shows (v1.1,
owner 2026-10-01): total spent, number opened, average cost per unboxing,
value now, P/L after the marketplace's fees and ROI %. Plus the shared
"value this row with the Portfolio's own numbers" step.

Rows carry: cost (recorded, or None = unknown), value_each, net_each, pl,
held. Unknown costs are counted in words, never dropped:
  spent     sum of recorded costs (`spent` overrides it, e.g. an opening's
            known parts when another part is unknown); unknown = rows
            whose cost is unknown
  average   spent on the rows with a known cost / how many
  value     value now and after fees of the rows with a price
  pl        sum of P/L where cost and value after fees are both known
  roi       that P/L / the cost of those same rows, in %
"""
BOOK = 'GBP'


def r2(v):
    """Round half away from zero to 2 places (1.675 -> 1.68), None stays."""
    if v is None:
        return None
    return round(v + (1e-9 if v >= 0 else -1e-9), 2)


def priced(source, steamid=None):
    """(dashboard view, {holding_id: holding}) with the Portfolio's values."""
    from portfolio import dashboard
    d = dashboard.view(steamid, source)
    return d, {h['id']: h for h in d['holdings']}


def value_row(row, h, cost, d):
    """Add value_each, net_each, pl, pct, held, icon to `row` for holding `h`."""
    value_each = h['value']['price'] if (h and h['value']) else None
    net_each = h['net_each'] if h else None
    same = d['hero']['currency'] == BOOK
    pl = r2(net_each - cost) if (net_each is not None and cost is not None and same) else None
    basis = (h['value'] or {}).get('basis') if h else None
    title = d['hero']['source_label']
    row['priced_by'] = (f"{title} · {basis[len(title):].strip()}" if basis and basis.startswith(title)
                        else (f'{title} · {basis}' if basis else None))
    row.update({'held': bool(h), 'icon': h.get('icon') if h else None, 'cost': cost, 'value_each': value_each,
                'net_each': net_each, 'pl': pl, 'pct': r2(pl / cost * 100) if (pl is not None and cost) else None})
    return row


def ribbons(rows, spent=None):
    known = [r['cost'] for r in rows if r['cost'] is not None]
    with_pl = [r for r in rows if r['pl'] is not None]
    valued = [r for r in rows if r['value_each'] is not None]
    nets = [r['net_each'] for r in valued if r['net_each'] is not None]
    pl = r2(sum(r['pl'] for r in with_pl)) if with_pl else None
    pl_cost = r2(sum(r['cost'] for r in with_pl))
    return {
        'spent': {'amount': r2(sum(known) if spent is None else spent),
                  'unknown': sum(1 for r in rows if r['cost'] is None)},
        'opened': {'count': len(rows)},
        'average': {'amount': r2(sum(known) / len(known)) if known else None, 'of': len(known)},
        'value': {'value_total': r2(sum(r['value_each'] for r in valued)), 'net_total': r2(sum(nets)) if nets else None,
                  'items': len(valued), 'not_held': sum(1 for r in rows if not r['held']),
                  'no_price': sum(1 for r in rows if r['held'] and r['value_each'] is None)},
        'pl': {'amount': pl, 'items': len(with_pl), 'cost_unknown': sum(1 for r in rows if r['cost'] is None),
               'no_value': sum(1 for r in rows if r['cost'] is not None and r['pl'] is None)},
        'roi': {'pct': r2(pl / pl_cost * 100) if (pl is not None and pl_cost) else None, 'cost': pl_cost or 0.0},
    }


def market(d):
    """What priced these values, for every label: {id, title, basis}."""
    return {'id': d['hero'].get('source'), 'title': d['hero']['source_label'],
            'basis': f"{d['hero']['source_label']} · 7-day sale median, else 30-day, else 90-day, else lowest ask"}
