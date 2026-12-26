"""portfolio/holding_prices.py -- one holding's price on every marketplace
(v1.2 step 4, Q4), for the per-marketplace table in the item window.

For each price source (pricing.price_sources(), Steam included), from stored
reads only (nothing is sent):
  price      the unit price by the same ladder as the Portfolio
             (pricing.value_of: 7-day sale median, 30, 90, Steam's 24-hour
             median, else the lowest ask), converted into the book's currency
             at the stored rate (core/fx.py) when the source quotes in another;
  basis      which price it is, read_at when it was read, fx the rate used;
  net_each   after that marketplace's fees (dashboard._fee: its fee rule, its
             API's fee or your account's), worked in the source's own currency
             first, as the Portfolio does;
  net_total, pl, pct  for the copies held, against what you paid;
  flags      the open flags on this item for that source;
  listing    its Asking price (cheapest listing, listed count, or why it
             has none: none listed, out of date), 24 Oct 2026;
  missing    for a source with no price: why, in words (no key, not read yet,
             waiting, off, or no price for this item);
  note       for a price with no after-fees figure or no exchange rate: why.
`best` marks the highest after-fees figure in the book's currency, among
marketplaces that pay out cash: Steam's price is Steam wallet credit only
(it can't be withdrawn), so it carries `wallet_only` and a note and is never
"best after fees" (owner, v1.2).
v1.4.1 (owner): the reply also carries `holding` (this holding's lead fields:
quantity, cost, float(s), wear, date of purchase, read now) and `spark` (its
daily series per source, worked as the list's sparklines), so the item
window's top figures come from the same read as its table.
"""
from core import fx
from marketplaces import registry
from portfolio import dashboard, flags, holdings, price_history, pricing


LEAD_FIELDS = ('quantity', 'buy_price', 'buy_currency', 'cost_state', 'cost_known', 'float', 'floats', 'exterior',
               'purchased')

WALLET_NOTE = "Steam wallet credit only (can't be withdrawn)."


def _r2(v):
    return None if v is None else round(v + 0.0, 2)


def _missing(src):
    title = src['title']
    st = src['state']
    if st == 'no_key':
        return f"No {title} key. {src['fix']}"
    if st == 'never_fetched':
        return f"{title} prices have not been read yet. {src['fix']}"
    if st == 'off':
        return f"{title} is off. {src['fix']}"
    if st == 'waiting' and not src.get('has_prices'):
        return f"{title} is waiting. {src['fix']}"
    return f'{title} has no price for this item yet.'


def for_holding(h):
    """-> {holding_id, name, quantity, currency, invested, best, sources: [...]}"""
    home = pricing.currency()
    name, q = h['market_hash_name'], h['quantity']
    from portfolio import copy_costs
    n = copy_costs.costed_count(h)                    # platform step 1: the copies that have a cost
    invested = _r2(h['buy_price'] * n) if h.get('buy_price') is not None else None
    same_cost_cur = (h.get('buy_currency') or home).upper() == home
    flags.scanned()
    from marketplaces import markets
    out = []
    for src in markets.shown(pricing.price_sources()):     # only marketplaces ticked in Settings
        sid = src['id']
        m = registry.manifest(sid) or {}
        row = {'source': sid, 'title': src['title'] if sid == 'steam' else registry.title(sid),
               'documented': m.get('documented', True), 'state': src['state'], 'price': None, 'currency': home,
               'original_price': None, 'original_currency': None, 'basis': None, 'kind': None, 'window': None,
               'read_at': None, 'fx': None, 'fee': None, 'net_each': None, 'net_total': None, 'pl': None,
               'pct': None, 'flags': [], 'missing': None, 'note': None, 'best': False,
               'wallet_only': sid == 'steam'}
        v = pricing.value_of([name], sid).get(name)
        row['listing'] = _listing(name, sid, home)
        if not v:
            row['missing'] = _missing(src)
            out.append(row)
            continue
        p, fee = dashboard._fee(sid, m, v['price'], v['currency'])
        rate = fx.rate(v['currency'], home) if v['currency'] != home else None
        conv = (lambda x: x) if v['currency'] == home else (
            (lambda x: None if x is None else _r2(x * rate['rate'])) if rate else (lambda x: None))
        row.update(basis=v['basis'], kind=v['kind'], window=v['window'], read_at=v['ts'], fee=fee,
                   corrected=bool(v.get('corrected')), capped=bool(v.get('capped')))
        if v['currency'] == home:
            row['price'] = v['price']
        elif rate:
            row.update(price=conv(v['price']), original_price=v['price'], original_currency=v['currency'],
                       fx={'rate': rate['rate'], 'date': rate['date'], 'stale': rate['stale'],
                           'label': fx.label(rate, v['currency'], home)})
        else:
            row.update(price=v['price'], currency=v['currency'],
                       note=(f"{row['title']} quotes in {v['currency']} and there is no {v['currency']} to {home} "
                             'exchange rate yet, so there is no after-fees figure in your currency and no P/L.'))
        if p and row['currency'] == home:
            row['net_each'] = conv(p['net'])
            row['net_total'] = _r2(row['net_each'] * q) if row['net_each'] is not None else None
            if row['net_total'] is not None and invested is not None and same_cost_cur:
                row['pl'] = _r2(_r2(row['net_each'] * n) - invested)
                row['pct'] = _r2(row['pl'] / invested * 100) if invested else None
        elif not p and not row['note']:
            row['note'] = (m.get('fees_note') or f"{row['title']}'s fee isn't known yet, so there is no "
                           'after-fees figure or P/L.')
        fl = flags.open_for(sid)
        row['flags'] = fl['holding'].get(h['id'], []) + fl['name'].get(name, [])
        out.append(row)
    for r in out:
        if r['wallet_only'] and r['price'] is not None:
            r['note'] = ((r['note'] + ' ') if r['note'] else '') + WALLET_NOTE
    nets = [r for r in out if r['net_each'] is not None and not r['wallet_only']]
    best = max(nets, key=lambda r: r['net_each'], default=None)
    if best:
        best['best'] = True
    # v1.4.1 (owner): the item window's top figures come from this same read.
    lead = {k: h.get(k) for k in LEAD_FIELDS}
    return {'holding_id': h['id'], 'name': name, 'quantity': q, 'currency': home, 'invested': invested,
            'best': best['source'] if best else None, 'sources': out, 'holding': lead,
            'spark': price_history.item_sparks(name, [r['source'] for r in out])}


def _listing(name, sid, home):
    """24 Oct 2026 (asking price step 4): this marketplace's Asking price
    (marketplaces/asking.caps) beside its worth: {price (your currency),
    listed, why ('none listed', 'out of date', ... or None)}, or None when it
    has never priced the item."""
    from marketplaces import asking
    a = asking.caps([name], sid).get(name)
    if not a:
        return None
    price = a['price']
    if price is not None and home != 'GBP':
        rate = fx.rate('GBP', home)
        price = _r2(price * rate['rate']) if rate else None
    return {'price': price, 'listed': a['listed'], 'why': a['why']}


def find(hid):
    return next(iter(holdings.list_holdings(None, include_empty=True, ids=[hid])), None)
