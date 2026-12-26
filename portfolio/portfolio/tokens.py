"""portfolio/tokens.py -- the Tokens area: CS2 Major token purchases and
redemptions (steam/tokens.py) against the book.

Adapted from Track2 portfolio/tokens.py (see VENDORED.md), keyed on this
app's holdings instead of the workbook's (sheet, wb_row):
  * comparison()   per tournament and currency: real money spent on tokens
                   vs. the holdings whose name mentions that tournament. An
                   aggregate sanity check, NOT a claim that any holding came
                   from those tokens (Track2's stated limitation, kept).
  * items_view()   every redemption with its exact cost (100 tokens = £0.75,
                   less any refund), whether that copy is still held here,
                   how many of that item the book holds, and its value.
  * propose()      token-based price corrections: all-or-nothing per
                   holding (portfolio/corrections.py, source 'token').
Everything here reads local data; the reads from Steam are steam/tokens.py.
"""
import re
from decimal import ROUND_HALF_UP, Decimal

from core import db, scheduler
from portfolio import corrections, holdings, pricing
from steam import accounts, tokens

BOOK_CURRENCY = 'GBP'


def name_key(name):
    """A spelling-tolerant key ('Sticker | INS |Cologne 2026' == 'Sticker | INS | Cologne 2026'),
    as Track2's token_fates.name_key does for lookups only."""
    return re.sub(r'\s*\|\s*', '|', re.sub(r'\s+', ' ', str(name or '').strip().lower()))


def _spent(r):
    return abs(r['tokens']) - (r.get('refunded_tokens') or 0)


def _held():
    conn = db.connect()
    try:
        rows = conn.execute('SELECT market_hash_name, quantity, icon, buy_price, cost_known FROM holdings h '
                            'WHERE quantity>0 AND ' + holdings.ACTIVE).fetchall()
        present = {(r['steamid'], r['asset_id']) for r in conn.execute(
            'SELECT steamid, asset_id FROM holding_assets WHERE present=1 OR in_storage=1')}
    finally:
        conn.close()
    by_key = {}
    for r in rows:
        e = by_key.setdefault(name_key(r['market_hash_name']), {'held': 0, 'icon': None, 'name': r['market_hash_name']})
        e['held'] += r['quantity']
        e['icon'] = e['icon'] or r['icon']
    return by_key, present, rows


def propose():
    """The Tokens phase: the exact Token cost of every held item redeemed on
    its account, by name (corrections.from_token_names), replacing the old
    flat 100 = £0.75 proposals by asset id. Local data only."""
    return corrections.from_token_names()


def job():
    return propose()


scheduler.register('tokens.propose', 6 * 3600, job)


def comparison():
    purchases = tokens.get_purchases()['purchases']
    groups = {}
    for p in purchases:
        if not p.get('tournament'):
            continue
        g = groups.setdefault((p['tournament'], p['currency']), {'spent': 0.0, 'purchase_count': 0, 'tokens': 0})
        g['spent'] = round(g['spent'] + p['amount'], 2)
        g['purchase_count'] += 1
        g['tokens'] += p.get('quantity') or 0
    if not groups:
        return []
    _, _, rows = _held()
    values = pricing.value_of([r['market_hash_name'] for r in rows])
    out = []
    for (tour, cur), g in groups.items():
        matched = [r for r in rows if tour.lower() in r['market_hash_name'].lower()]
        if cur == BOOK_CURRENCY:
            priced = [r for r in matched if values.get(r['market_hash_name'])]
            value = round(sum(values[r['market_hash_name']]['price'] * r['quantity'] for r in priced), 2)
            from portfolio import copy_costs
            invested = round(sum((r['buy_price'] or 0) * copy_costs.costed_count(dict(r)) for r in matched), 2)
            priced_count = len(priced)
        else:
            value = invested = priced_count = None
        out.append({'tournament': tour, 'currency': cur, 'spent': g['spent'], 'purchase_count': g['purchase_count'],
                    'tokens_bought': g['tokens'], 'holdings_count': len(matched),
                    'holdings_priced_count': priced_count, 'holdings_value': value, 'holdings_invested': invested})
    out.sort(key=lambda t: -t['spent'])
    return out


def items_view(steamid=None):
    reds = tokens.get_redemptions(steamid)
    held, present, _ = _held()
    values = pricing.value_of([r['item_description'] for r in reds])
    items = []
    for r in reds:
        h = held.get(name_key(r['item_description'])) or {}
        v = values.get(r['item_description'])
        items.append({'steamid': r['steamid'], 'asset_id': r['asset_id'], 'transaction_date': r['transaction_date'],
                      'item_description': r['item_description'], 'tokens': r['tokens'],
                      'refunded_tokens': r.get('refunded_tokens') or 0,
                      'cost_gbp': tokens.redemption_cost_gbp(_spent(r)), 'tournament': r.get('tournament'),
                      'owned': (r['steamid'], r['asset_id']) in present,
                      'portfolio_held': h.get('held', 0), 'icon': h.get('icon'),
                      'value': v})
    spent = sum(_spent(r) for r in reds)
    bought = sum(p.get('quantity') or 0 for p in tokens.get_purchases(steamid)['purchases'])
    return {'items': items, 'summary': {'items': len(items), 'tokens_spent': spent,
                                        'cost_gbp': tokens.redemption_cost_gbp(spent), 'tokens_bought': bought,
                                        'owned': sum(1 for i in items if i['owned'])}}


# ── The Tokens phase (2026-10-09): one ledger of Token purchases and Redemptions ──
# The single source of every Tokens figure (the Tokens page and the Portfolio's
# labels). Words as in CONTEXT.md: Token, Token purchase, Redemption, Token
# cost, Unpaid tokens, Tokens left, Item kind, Finish, Souvenir weapon, Copy.

_TOURNAMENT = re.compile(r'^[A-Z][A-Za-z]+ \d{4}$')          # "Cologne 2026", "Austin 2025"
_PLACES = Decimal('0.0001')                                   # Token cost is kept to 4 dp
FINISHES = ('Glitter', 'Holo', 'Foil', 'Gold', 'Embroidered', 'Lenticular')
WEAPONS = {
    'AK-47', 'AUG', 'AWP', 'CZ75-Auto', 'Desert Eagle', 'Dual Berettas', 'FAMAS', 'Five-SeveN', 'G3SG1',
    'Galil AR', 'Glock-18', 'M249', 'M4A1-S', 'M4A4', 'MAC-10', 'MAG-7', 'MP5-SD', 'MP7', 'MP9', 'Negev',
    'Nova', 'P2000', 'P250', 'P90', 'PP-Bizon', 'R8 Revolver', 'SCAR-20', 'SG 553', 'SSG 08', 'Sawed-Off',
    'Tec-9', 'UMP-45', 'USP-S', 'XM1014', 'Zeus x27'}
_HEADS = {'Sticker': 'Sticker', 'Sticker Slab': 'Sticker slab', 'Charm': 'Charm', 'Souvenir Charm': 'Charm',
          'Patch': 'Patch', 'Sealed Graffiti': 'Graffiti', 'Graffiti': 'Graffiti', 'Music Kit': 'Music kit'}


def _money(x):
    return float(Decimal(x).quantize(_PLACES, rounding=ROUND_HALF_UP))


def item_kind(name):
    """Sticker, Charm, Souvenir weapon, Weapon skin, Knife, Gloves, a container
    kind, or a kind the app has not met under its own name (never "other")."""
    from portfolio import containers
    n = str(name or '').strip()
    head = n.split(' | ', 1)[0] if ' | ' in n else None
    if head in _HEADS:
        return _HEADS[head]
    if n.lower().endswith('souvenir package'):
        return 'Souvenir package'
    if containers.classify(n) in ('case', 'capsule', 'terminal'):
        return containers.classify(n).capitalize()
    if n.startswith('★'):
        return 'Gloves' if re.search(r'Gloves|Wraps', n) else 'Knife'
    weapon = re.sub(r'^(Souvenir |StatTrak™ )', '', head or '')
    if weapon in WEAPONS:
        return 'Souvenir weapon' if n.startswith('Souvenir ') else 'Weapon skin'
    return head or n.split(' ', 1)[0]


def finish_of(name):
    """A Sticker's Finish and its tags: 'Sticker | susp (Foil, Ranked) | X' ->
    ('Foil', ['Ranked']); no brackets -> ('Paper', [])."""
    parts = str(name or '').split(' | ')
    m = re.search(r'\(([^)]*)\)\s*$', parts[1]) if len(parts) > 1 else None
    words = [w.strip() for w in m.group(1).split(',')] if m else []
    finish = next((w for w in words if w in FINISHES), 'Paper')
    return finish, [w for w in words if w not in FINISHES]


PROVEN = ('inventory', 'storage')            # its Copy, by asset ID
HELD = PROVEN + ('by_name',)                 # ... or by name: the Portfolio holds it on that account


def _where(copy, change):
    """Where a redeemed Copy is now (the CONTEXT.md states)."""
    if copy is None:
        return {'state': 'unseen'}
    if copy['present']:
        return {'state': 'inventory'}
    if copy['in_storage']:
        return {'state': 'storage'}
    if change is not None and change['status'] in ('done', 'auto') and change['decision']:
        return {'state': 'gone', 'how': change['decision'], 'at': change['decided_at']}
    if change is not None and change['status'] == 'open':
        return {'state': 'left', 'at': change['noticed_at']}
    return {'state': 'gone', 'how': None, 'at': copy['last_seen_at']}


def _by_name(rows, held):
    """A Redemption no read matched while the Portfolio holds that item on
    that account is 'by_name': a Copy moved into a Storage Unit gets a new
    asset ID, so Workbook copies never match one by ID. Earliest first (the
    Workbook lists only what was redeemed before it), and never more than the
    copies held beyond those proven. `held`: {(steamid, name): quantity}."""
    slots = dict(held)
    for r in rows:
        if r['where']['state'] in PROVEN:
            k = (r['steamid'], r['name'])
            slots[k] = slots.get(k, 0) - 1
    for r in sorted((r for r in rows if r['where']['state'] == 'unseen'), key=lambda r: (r['at'] or 0, r['asset_id'])):
        k = (r['steamid'], r['name'])
        if slots.get(k, 0) > 0:
            slots[k] -= 1
            r['where'] = {'state': 'by_name'}


def ledger(steamid=None, source=None, details=True):
    """Token purchases and Redemptions with exact Token costs (the rate paid
    for each tournament's Tokens, to 4 dp), Unpaid tokens on their own line,
    Tokens left per account, and every Redemption's market name, Item kind,
    Finish, tournament and where its Copy is now. With a marketplace
    (`source`, as the Portfolio's switch), a still-held item also gets the
    Portfolio's value, after fees and P/L (to 4 dp, like its cost).
    details=False leaves out pictures and values (labels(): fast)."""
    purchases = tokens.get_purchases(steamid)['purchases']
    reds = sorted(tokens.get_redemptions(steamid), key=lambda r: (r['transaction_date'] or 0, r['id']))
    paid, bought, unrecognised, bought_at = {}, {}, [], []
    for p in purchases:
        tour = p.get('tournament') or ''
        if not _TOURNAMENT.match(tour) or not p.get('quantity'):
            unrecognised.append({k: p.get(k) for k in ('steamid', 'purchased_at', 'description', 'amount',
                                                        'currency', 'quantity')})
            continue
        paid[tour] = paid.get(tour, Decimal(0)) + _gbp(p)
        bought[tour] = bought.get(tour, 0) + int(p['quantity'])
        bought_at.append((p['steamid'], p['purchased_at'] or 0, tour))
    rate = {t: paid[t] / bought[t] for t in paid}
    overall = (sum(paid.values()) / sum(bought.values())) if bought else None
    conn = db.connect()
    try:
        copies = {(r['steamid'], r['asset_id']): r for r in conn.execute(     # only the redeemed Copies
            'SELECT a.steamid, a.asset_id, a.present, a.in_storage, a.last_seen_at, a.paint_seed, h.market_hash_name, '
            'h.type FROM token_redemptions t JOIN holding_assets a ON a.steamid=t.steamid AND a.asset_id=t.asset_id '
            'JOIN holdings h ON h.id=a.holding_id')}
        held = {(h['steamid'], h['market_hash_name']): h['quantity'] for h in conn.execute(
            'SELECT steamid, market_hash_name, quantity FROM holdings h WHERE quantity>0 AND ' + holdings.ACTIVE)}
        changes = {}
        for c in conn.execute("SELECT * FROM inventory_changes WHERE change IN ('gone','never_seen') ORDER BY noticed_at"):
            changes[(c['steamid'], c['asset_id'])] = c
    finally:
        conn.close()
    rows, redeemed, left, left_at = [], {}, {}, {}
    for r in reds:
        tour = r.get('tournament') or next((t for sid, at, t in sorted(bought_at, key=lambda b: -b[1])
                                            if sid == r['steamid'] and at <= (r['transaction_date'] or 0)), None)
        key = (r['steamid'], r['asset_id'])
        copy = copies.get(key)
        name = copy['market_hash_name'] if copy else _market_name(r['item_description'], tour)
        spent = _spent(r)
        rt = rate.get(tour, overall)
        kind = item_kind(name)
        finish, tags = finish_of(name) if kind == 'Sticker' else (None, [])
        rows.append({'steamid': r['steamid'], 'asset_id': r['asset_id'], 'at': r['transaction_date'],
                     'redeemed_as': r['item_description'], 'name': name, 'kind': kind, 'finish': finish,
                     'tags': tags, 'tournament': tour, 'tokens': spent,
                     'refunded_tokens': r.get('refunded_tokens') or 0,
                     'cost': _money(rt * spent) if rt is not None else None,
                     'rate_from': 'paid' if tour in rate else ('average' if rt is not None else None),
                     'wear_unknown': kind in ('Souvenir weapon', 'Weapon skin') and not name.endswith(')'),
                     'where': _where(copy, changes.get(key)),
                     'pattern': copy['paint_seed'] if copy else None})
        if tour:
            redeemed[tour] = redeemed.get(tour, 0) + spent
        if r.get('balance_after') is not None:
            # 3 Nov 2026: Steam lists the newest first and the rows are stored
            # in that order, so within one second the LOWER id is the later
            # redemption (live: 100 redeemed in one second; the balance chain
            # holds only in that order). Sorting by (time, id) put the oldest of
            # that second last, so Tokens left said 560 where Steam says 0.
            at = (r['transaction_date'] or 0, -(r.get('id') or 0))
            if r['steamid'] not in left_at or at > left_at[r['steamid']]:
                left_at[r['steamid']] = at
                left[r['steamid']] = r['balance_after']
    _by_name(rows, held)
    priced = _value(rows, source, steamid) if details else None
    unpaid = {t: max(0, n - bought.get(t, 0)) for t, n in redeemed.items()}
    unpaid_value = sum((Decimal(n) * rate.get(t, overall or Decimal(0)) for t, n in unpaid.items()), Decimal(0))
    totals = {'paid': _money(sum(paid.values(), Decimal(0))), 'tokens_bought': sum(bought.values()),
              'tokens_redeemed': sum(r['tokens'] for r in rows),
              'tokens_refunded': sum(r['refunded_tokens'] for r in rows),
              'unpaid_tokens': sum(unpaid.values()), 'unpaid_value': _money(unpaid_value),
              'cost': _money(sum((Decimal(str(r['cost'])) for r in rows if r['cost'] is not None), Decimal(0))),
              'tournaments': [{'tournament': t, 'paid': _money(paid[t]), 'bought': bought[t],
                               'rate': float(rate[t]), 'redeemed': redeemed.get(t, 0), 'unpaid': unpaid.get(t, 0)}
                              for t in sorted(paid)]}
    out = {'redemptions': rows, 'totals': totals, 'tokens_left': left, 'unrecognised_purchases': unrecognised,
           'purchases': [{k: p.get(k) for k in ('steamid', 'purchased_at', 'description', 'amount', 'currency',
                                                'quantity', 'tournament')} for p in purchases]}
    if priced is not None:
        from portfolio import ribbons
        out.update(market=ribbons.market(priced), currency=priced['hero']['currency'], sources=priced['sources'],
                   fx=priced['hero']['fx'], source=source, source_label=priced['hero']['source_label'])
    return out


def labels():
    """The Portfolio's token labels: {(steamid, market name): {proven_ids,
    redeemed_here, cost_each, tournament}}; cost_each is the mean exact
    Token cost of that item's Redemptions on that account."""
    out = {}
    for r in ledger(details=False)['redemptions']:
        e = out.setdefault((r['steamid'], r['name']), {'proven_ids': set(), 'costs': [], 'tournament': r['tournament']})
        e['costs'].append(r['cost'])
        if r['where']['state'] in PROVEN:
            e['proven_ids'].add(r['asset_id'])
    for e in out.values():
        known = [Decimal(str(c)) for c in e.pop('costs') if c is not None]
        e['redeemed_here'] = len(known)
        e['cost_each'] = _money(sum(known, Decimal(0)) / len(known)) if known else None
    return out


def _value(rows, source, steamid):
    """Each row's picture, and for a still-held one (inventory or Storage Unit)
    the Portfolio's own value, after fees and P/L for that marketplace.
    -> the Portfolio view it priced with, or None."""
    from steam import icons
    held, d = {}, None
    if source:
        from portfolio import ribbons
        d, _ = ribbons.priced(source, steamid)
        for h in d['holdings']:
            held.setdefault((h['steamid'], h['market_hash_name']), h)
            held.setdefault((None, h['market_hash_name']), h)
    for r in rows:
        h = held.get((r['steamid'], r['name'])) or held.get((None, r['name']))
        r['icon'] = (h or {}).get('icon') or icons.shown(icons.get(r['name']))
        still = r['where']['state'] in HELD
        value = (h or {}).get('value') if still else None
        r['value_each'] = value['price'] if value else None
        r['net_each'] = h.get('net_each') if value else None
        r['pl'] = (_money(Decimal(str(r['net_each'])) - Decimal(str(r['cost'])))
                   if r['net_each'] is not None and r['cost'] is not None else None)
        r['priced_by'] = value.get('basis') if value else None
        r['holding_id'] = h['id'] if h and still else None       # platform step 5: the item links to its holding
    return d


def _gbp(p):
    """A Token purchase's money in GBP (converted at today's stored rate when
    it was made in another currency)."""
    amount = Decimal(str(p['amount']))
    cur = (p.get('currency') or BOOK_CURRENCY).upper()
    if cur == BOOK_CURRENCY:
        return amount
    from core import fx
    r = fx.rate(cur, BOOK_CURRENCY)
    return amount * Decimal(str(r['rate'])) if r else amount


def _market_name(described, tournament):
    """The market name of a Redemption no inventory read has seen: a shop
    charm "Charm | X" is "Souvenir Charm | <tournament> Highlight | X"."""
    n = str(described or '').strip()
    if n.startswith('Charm | ') and tournament:
        return f'Souvenir Charm | {tournament} Highlight | {n[len("Charm | "):]}'
    return n


def accounts_view():
    meta = tokens.meta()
    out = []
    for a in accounts.list_accounts():
        m = meta.get(a['steamid'], {})
        out.append({'steamid': a['steamid'], 'name': m.get('display_name') or a['account_name'] or a['steamid'],
                    'signed_in': a['signed_in'], 'purchases_success_at': m.get('purchases_success_at'),
                    'redemptions_success_at': m.get('redemptions_success_at'),
                    'checked_at': max(m.get('purchases_checked_at') or 0, m.get('redemptions_checked_at') or 0) or None,
                    'purchases_complete': bool(m.get('purchases_complete')),
                    'redemptions_complete': bool(m.get('redemptions_complete')),
                    'error': m.get('purchases_error') or m.get('redemptions_error')})
    return out


def tab_view(source='skinport', steamid=None):
    """The Tokens tab of Unboxings (v1.1): every token redemption with the
    item, its type, tokens spent (less refunds), cost in £ (100 tokens =
    £0.75), value now and after the chosen marketplace's fees (one copy, the
    Portfolio's own numbers for a held item of that name), P/L, and the six
    ribbons. An item not held, or with no price, is still listed."""
    from portfolio import containers, ribbons
    d, _ = ribbons.priced(source, steamid)
    by_name = {}
    for h in d['holdings']:
        by_name.setdefault(name_key(h['market_hash_name']), h)
    rows = []
    for r in sorted(tokens.get_redemptions(steamid), key=lambda r: -(r['transaction_date'] or 0)):
        h = by_name.get(name_key(r['item_description']))
        spent = _spent(r)
        row = {'steamid': r['steamid'], 'asset_id': r['asset_id'], 'at': r['transaction_date'],
               'name': r['item_description'], 'skin_type': containers.skin_type(r['item_description'],
                                                                                 (h or {}).get('type')),
               'tokens': spent, 'refunded_tokens': r.get('refunded_tokens') or 0, 'tournament': r.get('tournament')}
        ribbons.value_row(row, h, tokens.redemption_cost_gbp(spent), d)
        row['held'] = bool(h)
        rows.append(row)
    return {'tab': 'tokens', 'rows': rows, 'ribbons': ribbons.ribbons(rows),
            'tokens_spent': sum(r['tokens'] for r in rows), 'currency': d['hero']['currency'], 'source': source,
            'source_label': d['hero']['source_label'], 'market': ribbons.market(d), 'fx': d['hero']['fx'],
            'notes': d['hero']['notes'], 'sources': d['sources'], 'rate': {'tokens': 100, 'gbp': 0.75}}


def view(steamid=None, source=None):
    """The Tokens page: the ledger valued by your primary marketplace (platform
    step 5; owner, 20 Oct: single-market views), or ?source=, each account's
    read state, and the cost proposals made from Tokens."""
    from marketplaces import markets
    led = ledger(steamid, source or markets.primary())
    return {'ledger': led, 'market': led.get('market'), 'accounts': accounts_view(),
            'proposals': {st: corrections.listing(corrections.TOKEN_NAME, st) for st in ('pending', 'applied', 'withdrawn')}}
