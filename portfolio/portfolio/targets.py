"""portfolio/targets.py -- your sell targets and each item's break-even (12 Dec 2026).

owner (12 Dec): "Targets + break-even". One target per ITEM (its market name, across all accounts), kept in
app_settings like hidden items (portfolio/view.py), so no migration.

  target     the net price per copy you want to get (after fees), the same basis as "Now"
  break-even the net price per copy that gets your cost back: recorded cost per copy, no profit
             (invested / copies). Only where a cost is recorded (a "first seen" row has none).
  to ask     the list price that nets the break-even after the marketplace's fee (net / (1 - fee%)).

Nothing is sent or sold from here: the app only tells you when Now reaches your target.
"""
import json

from core import db

KEY = 'portfolio.targets'
MAX_ITEMS = 5000
MAX_PRICE = 1_000_000


def _load():
    try:
        v = json.loads(db.get_setting(KEY) or 'null')
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def get():
    """{market_hash_name: net price per copy}"""
    return {n: float(p) for n, p in _load().items() if isinstance(p, (int, float)) and p > 0}


def set_target(name, price):
    """Set (price > 0) or clear (None) one item's target. -> the new target or None."""
    if not isinstance(name, str) or not name or len(name) > 300:
        raise ValueError('Pick an item.')
    v = _load()
    if price is None:
        v.pop(name, None)
        out = None
    else:
        try:
            p = round(float(price), 2)
        except (TypeError, ValueError):
            raise ValueError('The target must be a price.')
        if not (0 < p <= MAX_PRICE):
            raise ValueError('The target must be more than 0.')
        if name not in v and len(v) >= MAX_ITEMS:
            raise ValueError('Too many targets: clear some first.')
        v[name] = p
        out = p
    db.set_setting(KEY, json.dumps(v, sort_keys=True))
    return out


def attach(holdings):
    """Adds h['target'] and h['breakeven'] to every row in place. -> holdings"""
    tg = get()
    for h in holdings:
        q = h.get('quantity') or 0
        inv = h.get('invested')
        net_each = h.get('net_each')
        fee = ((h.get('fee') or {}).get('pct') or 0) / 100.0
        be = round(inv / q, 2) if (inv is not None and q) else None
        ask = round(be / (1 - fee), 2) if (be is not None and fee < 1) else be
        t = tg.get(h.get('market_hash_name'))
        h['breakeven'] = {'net_each': be, 'ask_each': ask} if be is not None else None
        if t is None:
            h['target'] = None
        else:
            reached = net_each is not None and net_each >= t
            h['target'] = {'net_each': t, 'reached': reached,
                           'gap': round(t - net_each, 2) if net_each is not None else None}
    return holdings
