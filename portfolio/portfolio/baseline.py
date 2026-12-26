"""portfolio/baseline.py -- what each holding is measured against on the Portfolio rows (12 Dec 2026).

owner (12 Dec): costs are not on every item yet, so each row is measured against one baseline:

  cost   a cost you recorded wins: what the counted copies cost, dated by the purchase
         (holdings' `purchased`: marketplace or Steam Market purchase, or a confirmed arrival)
  seen   no cost recorded: what the copies were worth on the day the app first found the item
         (the Moves list's First seen figures: that day's close on the marketplace that values it now,
         or the nearest day after it with one), after the same fee as today's figure, so it compares
         like with like against "Now" (net_total)

-> h['baseline'] = {kind, amount, at, how, change, pct} or None (no cost and no price that day).
Reads kept figures only: the Moves list's First seen cards (kept and saved, portfolio/moves_list.py).
"""


def _r2(v):
    return None if v is None else round(v + 0.0, 2)


def _first_seen():
    """{market_hash_name: card} from the Moves list's First seen cards, ONLY if they are already kept or saved
    (12 Dec 2026: the trial showed the summary 2.6x slower when this worked them out in the request). Otherwise
    {}: the rows show "no cost" until the Moves tab (or the warm-up) has worked them out."""
    from core import warm
    from portfolio import moves_list, saved
    try:
        key = ('moves_list', 'first', None)
        if warm.peek(key) is None and not saved.load('moves-list-first'):
            return {}
        got = moves_list.cards('first', None, saved_ok=True)
    except Exception:                      # never stops the Portfolio
        return {}
    return {c['market_hash_name']: c for c in (got or {}).get('cards') or []}


def of(h, card):
    """The baseline of one holding row `h` (a dashboard view row), given its First seen `card` (or None)."""
    inv = h.get('invested')
    if inv is not None:
        p = h.get('purchased') or {}
        change = h.get('pl')
        return {'kind': 'cost', 'amount': _r2(inv), 'at': p.get('at') or h.get('created_at'),
                'how': p.get('how') or 'first found', 'change': change, 'pct': h.get('pct')}
    move = (card or {}).get('move')
    q = h.get('quantity') or 0
    if not move or not move.get('from_price') or not q or h.get('net_total') is None:
        return None
    v = h.get('value') or {}
    ratio = (h['net_each'] / v['price']) if (h.get('net_each') and v.get('price')) else 1.0
    then = _r2(move['from_price'] * q * ratio)
    change = _r2(h['net_total'] - then)
    return {'kind': 'seen', 'amount': then, 'at': move.get('from_ts') or (card or {}).get('first_seen'),
            'how': 'first seen', 'change': change, 'pct': _r2(change / then * 100) if then else None}


def attach(holdings):
    """Adds h['baseline'] to every row in place. -> holdings"""
    cards = None
    for h in holdings:
        card = None
        if h.get('invested') is None:
            if cards is None:
                cards = _first_seen()
            card = cards.get(h.get('market_hash_name'))
        h['baseline'] = of(h, card)
    return holdings
