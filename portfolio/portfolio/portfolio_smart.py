"""portfolio/portfolio_smart.py -- Portfolio Smart: the items you hold, on three shelves by urgency (23 Nov 2026).

Agreed spec (HANDOFF.md, 23 Nov):
  * Sell NOW! (red): a Sell call AND 20%+ over its usual AND its sales starting to turn down.
  * Good Sell (orange): every other Sell call.
  * Hold (grey, faded): everything else, with its reason.
  * Calls are Market Smart's (smart.json, every 6 hours); profit never changes a shelf.
  * Only paid-for copies show: Steam Market, Marketplaces, Trades, Trade-ups, Tokens. Unboxed, Drops, Other and
    Not recorded copies are worked out but hidden, and counted in a note; a chip shows them.
  * Cards: profit after fees against the recorded cost ("No cost recorded" otherwise); a fully locked item is
    marked Locked and placed after the sellable ones (no date: the Portfolio does not keep one).
  * Sort: strongest call first, or profit £, profit %, worth, name.

Built on moves_list.cards (what is held, where each copy came from, worth after fees) and smart.py's entries.
"""
from portfolio import moves_list, smart

PAID = ('steam_market', 'marketplace', 'trade', 'trade_up', 'token')
SHELVES = ('now', 'good', 'hold')
SHELF_NAMES = {'now': 'Sell window', 'good': 'Watch', 'hold': 'Hold'}
SORTS = ('strength', 'money', 'pct', 'worth', 'name')
NOW_PCT = 20.0
PER_SHELF = 24
MAX_SHELF = 96


def window(e):
    """25 Nov 2026 (the Sell window rule, fee-aware): this week's Skinport sale median 20%+ over the 3-month one,
    the best cash marketplace still pays 10%+ over that usual after its fee, this week's median at least 3%
    under the month's (turning), 6+ sales this week and 20+ in 3 months, and the cheapest ask not under usual.
    Needs the fields Market Smart now keeps for held items; an older smart.json gives False (Good Sell)."""
    b = e.get('best_sell') or {}
    v90, net = e.get('v90'), b.get('net')
    if not v90 or net is None or (e.get('n7') or 0) < 6 or (e.get('n90') or 0) < 20:
        return False
    if (e.get('level_pct') or 0) < NOW_PCT or (e.get('sales_trend_pct') or 0) > -3:
        return False
    if (net / v90 - 1) * 100 < 10:
        return False
    return e.get('gap_pct') is None or e['gap_pct'] <= 0


def tier(e):
    """Which shelf a call goes on. e is smart.entry()'s dict (or None: no call yet)."""
    if e and e['sell']['action'] == 'sell':
        return 'now' if window(e) else 'good'
    return 'hold'


def reason(e):
    if e is None:
        return 'No call yet'
    if window(e) and e['sell']['action'] == 'sell':
        few = ' · few sales' if (e.get('n7') or 0) < 12 else ''
        return f"Selling {e['level_pct']:.0f}% over usual and starting to slip · {e['n7']} sales this week{few}"
    return e['sell'].get('headline') or e['buy'].get('headline') or 'No clear call'


def _money(v):
    return None if v is None else round(v, 2)


def items(now=None, show_hidden=False, sort='strength', entries=None, held=None, saved_ok=False):
    """Every shelf's cards, sorted, with what is hidden. -> {items: [...], hidden: {items, copies}}."""
    if sort not in SORTS:
        raise ValueError('sort must be one of ' + ', '.join(SORTS) + '.')
    full = moves_list.cards('first', now=now, saved_ok=saved_ok)
    ents = smart.load_entries() if entries is None else entries
    own = smart.held_all() if held is None else held
    shown, hid_items, hid_copies = [], 0, 0
    for c in full['cards']:
        how = {h['key']: h['n'] for h in c['how']}
        paid = sum(how.get(k, 0) for k in PAID)
        hidden_copies = c['quantity'] - paid
        if paid == 0 and not show_hidden:
            hid_items += 1
            hid_copies += c['quantity']
            continue
        if paid < c['quantity'] and not show_hidden:
            hid_copies += hidden_copies
        q = paid if not show_hidden else c['quantity']
        n = c['market_hash_name']
        e = ents.get(n)
        worth = c['worth'] * q / c['quantity'] if c['worth'] is not None and c['quantity'] else None
        o = own.get(n) or {}
        cost = o.get('cost')
        known = o.get('costed') or 0
        profit = pct = None
        if cost is not None and known and worth is not None and q:
            paid_cost = cost * q
            profit = round(worth - paid_cost, 2)
            pct = round(profit / paid_cost * 100, 1) if paid_cost else None
        sh = tier(e)
        # 13 Dec 2026 (owner): no cost recorded -> the value when the app first tracked it (Moves' First seen),
        # after the same fees as worth, so "then" and "now" compare like for like
        mv = c.get('move') or {}
        tracked = None
        if profit is None and mv.get('from_price') is not None and worth is not None and q and c['quantity']:
            ratio = (c['worth'] / c['quantity']) / c['price'] if c.get('price') else 1.0
            then = round(mv['from_price'] * q * ratio, 2)
            tracked = {'amount': then, 'each': mv['from_price'], 'at': mv.get('from_ts'),
                       'change': round(worth - then, 2),
                       'pct': round((worth - then) / then * 100, 1) if then else None}
        shown.append({
            'id': c['id'], 'market_hash_name': n, 'name': c['name'], 'icon': c.get('icon'), 'type': c.get('type'),
            'weapon': c.get('weapon'), 'skin': c.get('skin'), 'wear': c.get('wear'),
            'quantity': q, 'worth': _money(worth), 'price': c.get('price'), 'market': c.get('market'),
            'profit': profit, 'profit_pct': pct,
            'cost': None if cost is None else round(cost, 2),
            'paid': None if profit is None else round(cost * q, 2),
            'tracked': tracked,
            'no_cost': profit is None,
            'locked': c['tradable'] == 0, 'shelf': sh, 'reason': reason(e),
            'level_pct': (e or {}).get('level_pct'), 'gap_pct': (e or {}).get('gap_pct'),
            'sales_trend_pct': (e or {}).get('sales_trend_pct'),
            'n30': (e or {}).get('n30'), 'calls': e is not None,
            'points': ((c.get('move') or {}).get('points') or [])[-120:], 'usual90': (e or {}).get('v90'),
            'best': (e or {}).get('best_sell') if sh == 'now' else None,
            'hidden_copies': 0 if show_hidden else hidden_copies,
        })
    out = {'items': shown, 'hidden': {'items': hid_items, 'copies': hid_copies}, 'show_hidden': show_hidden,
           'sort': sort, 'currency': full['currency'], 'at': full['at'], 'calls_at': smart.entries_at()}
    return out


def _key(sort):
    def k(c):
        strength = (-(c['level_pct'] or 0) if c['shelf'] != 'hold' else -(c['n30'] or 0))
        if sort == 'money':
            return (c['locked'], c['profit'] is None, -(c['profit'] or 0), c['market_hash_name'])
        if sort == 'pct':
            return (c['locked'], c['profit_pct'] is None, -(c['profit_pct'] or 0), c['market_hash_name'])
        if sort == 'worth':
            return (c['locked'], -(c['worth'] or 0), c['market_hash_name'])
        if sort == 'name':
            return (c['locked'], c['market_hash_name'].lower())
        return (c['locked'], strength, c['market_hash_name'])
    return k


def page(now=None, show_hidden=False, sort='strength', limit=PER_SHELF, f=None, saved_ok=False):
    """The three shelves: each {title, total, items (first `limit`), more}. f: {'q': words} (name search)."""
    try:
        limit = max(1, min(MAX_SHELF, int(limit or PER_SHELF)))
    except (TypeError, ValueError):
        limit = PER_SHELF
    data = items(now=now, show_hidden=show_hidden, sort=sort, saved_ok=saved_ok)
    q = ((f or {}).get('q') or '').strip().lower()
    cards = [c for c in data['items'] if not q or q in c['market_hash_name'].lower()]
    shelves = {}
    for sh in SHELVES:
        mine = sorted((c for c in cards if c['shelf'] == sh), key=_key(sort))
        shelves[sh] = {'title': SHELF_NAMES[sh], 'total': len(mine), 'items': mine[:limit], 'more': len(mine) > limit}
    return {'shelves': shelves, 'hidden': data['hidden'], 'show_hidden': show_hidden, 'sort': sort,
            'sorts': SORTS, 'limit': limit, 'currency': data['currency'], 'at': data['at'], 'calls_at': data['calls_at'],
            'counts': {sh: shelves[sh]['total'] for sh in SHELVES},
            'basis': ('Calls: Market Smart\'s, worked out every 6 hours. Profit: worth after fees less the cost '
                      'recorded for the copies shown.')}
