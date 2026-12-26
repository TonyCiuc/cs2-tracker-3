"""portfolio/dashboard.py -- the Portfolio dashboard's numbers.

Every holding valued by ONE price source (today Skinport, the only
marketplace with a manifest), then what you would receive after that
marketplace's fees (marketplaces/fees.py, Track2's one fee model), and the
P/L after fees against what you paid:

  value_total  = unit price x held copies (what the marketplace quotes)
  net_total    = proceeds(source, unit price).net x held copies
  invested     = buy_price x the held copies that have a cost (cost_known;
                 platform step 1: costs are per copy, buy_price their
                 average; None while there is no cost)
  pl, pct      = what those same copies bring after fees - invested, and as
                 a % of invested; None unless the holding has BOTH a price
                 and a cost (a copy with no cost is in the value, never in
                 the P/L, so it never shows as pure profit)

The hero totals what was priced, and its P/L is on holdings that are both
priced and costed, so an uncosted item never shows as pure profit.

Slice 11: the source is chosen (Skinport, DMarket, Waxpeer). Slice 12: a
source quoting in another currency (DMarket and Waxpeer: US dollars) is
converted into the book's currency at the stored Frankfurter rate
(core/fx.py), per copy, the fee worked out first in the source's own
currency; every converted row and the hero carry the rate and its date. A
stale rate is used and flagged (portfolio/flags.py, `fx_stale`); with no rate
nothing is converted and there is no P/L. DMarket's fee is the default fee
its own API lists (pricing.fees_for); a source whose fee the app can't work
out has no after-fees figure and no P/L. `hero.notes` says why in words. The page's
top panel and its Best returns list are worked out from these SAME rows
(web/js/model.js pfPanelModel), so they can never be priced by different
marketplaces (the issue Track2's slice A has).
"""
import sqlite3
import time

from core import db, fx  # noqa: F401
from marketplaces import fees, registry
from portfolio import copy_costs, holdings, pricing

SOURCE = 'skinport'      # the default for views that value by ONE marketplace
BEST = 'best'            # Phase 4: the Portfolio total, each holding at its own best place to sell
VIEW_DEFAULT = BEST       # kept for callers that ask for 'best' by name; the page default is view_default()


def _r2(v):
    return None if v is None else round(v + 0.0, 2)


class UnknownSource(ValueError):
    pass


def _fee(source, m, price, cur):
    """(proceeds, {pct, basis}) for one unit, or (None, None)."""
    from marketplaces import markets
    over = markets.fee_override(source)
    if over is not None:                  # Settings' shared fee table wins (2026-10-08)
        p = fees.proceeds(source, price, cur, fee_percent=over)
        return p, ({'pct': over, 'basis': f'{registry.title(source)} {over:g}% (your setting)'} if p else None)
    caps = m.get('capabilities') or {}
    if caps.get('fees') or (caps.get('whoami') or {}).get('account_fee'):
        f = pricing.fees_for(source)
        if not f or f.get('default_pct') is None:
            return None, None
        p = fees.proceeds(source, price, cur, fee_percent=f['default_pct'])
        when = time.strftime('%d %b %Y', time.localtime(f['ts'])) if f.get('ts') else '?'
        title = m.get('title', source)
        if f.get('account'):
            basis = (f"your {title} account's fee, {f['default_pct']:g}% ({f['field']} {f['raw']:g} from {title}'s "
                     f"account check, {when})")
        else:
            basis = f"{title}'s default fee, {f['default_pct']:g}% (its API, read {when})"
        return p, {'pct': f['default_pct'], 'basis': basis, 'account': bool(f.get('account'))}
    p = fees.proceeds(source, price, cur)
    return p, ({'pct': p['pct'], 'basis': f"{registry.title(source)} {p['pct']:g}%"} if p else None)


def _shown_sources():
    """The price sources whose marketplace is ticked in Settings."""
    from marketplaces import markets
    return markets.shown(pricing.price_sources())


def chart_source(shown=None):
    """The marketplace charts and sparklines use while the total is 'best'
    (a line needs one marketplace): your primary marketplace (platform step 5),
    else the first ticked one with prices. `shown`: _shown_sources() when the
    caller has it already."""
    from marketplaces import markets
    shown = _shown_sources() if shown is None else shown
    primary = markets.primary()
    if any(s['id'] == primary and s.get('has_prices') for s in shown):
        return primary
    return next((s['id'] for s in shown if s.get('has_prices') and s['id'] != 'steam'),
                next((s['id'] for s in shown if s['id'] != 'steam'), SOURCE))


def view_default(shown=None):
    """The marketplace the Portfolio and Home are valued by when none is asked
    for (owner, 21 Oct 2026): your primary marketplace. If the primary can't be
    used (unticked, or no prices at all yet), the chart's marketplace instead.
    19 Nov 2026 (owner): an item the primary has no price for is filled from
    the best other cash marketplace, labelled (_fill); before then it stayed
    unpriced."""
    return chart_source(shown)


def _fill(names, source):
    """{name: (value, net_each, fee)} for the items `source` (your primary)
    has no price for, valued on the best other place to sell. owner, 19 Nov
    2026: CSFloat, the Pi's primary, lists none of 57 held items (sealed
    graffiti, sticker slabs) that other marketplaces price: £9.03 was missing.

    WHICH marketplace: best.rank's rules over the OTHER ticked marketplaces,
    cash only (Steam credit never fills a gap, whatever Settings counts for
    Best price): fresh, a known fee, not an odd one out; the most after fees
    first. HOW MUCH: exactly what that marketplace's own view shows (its price
    ladder, its fee in its own currency, then converted per copy), so the row,
    the item window and the marketplace logos agree to the penny: a fee taken
    after converting ($0.31 -> £0.24 -> £0.23) is a penny a copy off one taken
    before ($0.31 -> $0.29 -> £0.22), £2 on 200 stickers."""
    from marketplaces import best
    names = sorted({n for n in names if n})
    if not names:
        return {}
    title, home = registry.title(source), pricing.currency()
    store = best.rows_for(names)
    ranked = {}                       # name -> the eligible marketplaces, most after fees first
    for n in names:
        rows = best.rank([r for r in store.get(n, []) if r['id'] != source], 'sell', False)['rows']
        ranked[n] = [r['id'] for r in sorted((r for r in rows if r['eligible'] and r['net'] is not None),
                                             key=lambda r: -r['net'])]
    out, priced = {}, {}
    while True:
        want = {}
        for n, ids in ranked.items():
            if n not in out and ids:
                want.setdefault(ids.pop(0), []).append(n)
        if not want:
            return out
        for mid, ns in want.items():
            if mid not in priced:
                priced[mid] = {}
            priced[mid].update(_on_market(mid, ns, home))
            for n in ns:
                got = priced[mid].get(n)
                if got:
                    v, price, net_each, fee = got
                    label = registry.title(mid)
                    value = {'price': price, 'currency': home, 'basis': f"Not on {title} · {label} price",
                             'kind': v.get('kind'), 'window': v.get('window'), 'ts': v.get('ts'), 'source': mid,
                             'source_label': label, 'fallback': True, 'primary': source, 'primary_label': title}
                    if v.get('currency') and v['currency'] != home:
                        value.update({'original_price': v['price'], 'original_currency': v['currency'], 'fx': v.get('fx')})
                    out[n] = (value, net_each, {**fee, 'basis': f"{fee['basis']} (not on {title})"})


def _on_market(mid, names, home):
    """{name: (raw value, price, net_each, fee)} on marketplace `mid`, worked
    out as view(mid) does: pricing.value_of, the fee in the marketplace's own
    currency, then each converted into `home` at the stored rate. A name it
    can't value (no price, no fee, no rate) is left out."""
    m = registry.manifest(mid) or {}
    if not (m.get('capabilities') or {}).get('prices'):
        return {}
    vals = pricing.value_of(names, mid)
    rates, out = {}, {}
    for n in names:
        v = vals.get(n)
        if not v or v.get('price') is None:
            continue
        cur = (v.get('currency') or home).upper()
        if cur not in rates:
            rates[cur] = None if cur == home else fx.rate(cur, home)
        rate = rates[cur]
        if cur != home and not rate:
            continue
        p, fee = _fee(mid, m, v['price'], v['currency'])
        if not p or fee is None:
            continue
        k = (lambda x: _r2(x * rate['rate'])) if rate else (lambda x: x)
        if rate:
            v = {**v, 'fx': {'rate': rate['rate'], 'date': rate['date'], 'source': rate['source'], 'stale': rate['stale'],
                             'stale_reason': rate['stale_reason'], 'base': cur, 'to': home, 'label': fx.label(rate, cur, home)}}
        out[n] = (v, k(v['price']), k(p['net']), fee)
    return out


def _best_row():
    return {'id': BEST, 'title': 'Best price', 'has_prices': True, 'state': 'ok', 'needs_key': False}


def _view_best(steamid, sources):
    """Phase 4: every holding valued at its own best place to sell, after that
    marketplace's fee (marketplaces/best.py: cash only unless Settings counts
    Steam credit; fresh, live, not an odd one out). The hero says how much of
    the total sits on each marketplace."""
    from portfolio import flags
    from marketplaces import best, markets
    flags.scanned()
    rows = holdings.list_holdings(steamid, values=False)        # valued here, at each one's best place
    names = [r['market_hash_name'] for r in rows]
    store = best.rows_for(names)
    credit = markets.best_includes_credit()
    home = pricing.currency()
    out, by_market = [], {}
    tot = {'value_total': 0.0, 'net_total': 0.0, 'invested': 0.0, 'pl_net': 0.0, 'valued': 0, 'costed': 0,
           'items': 0, 'in_storage': 0, 'estimated': 0, 'pls': 0}
    last = None
    for r in rows:
        q = r['quantity']
        b = best.rank(store.get(r['market_hash_name'], []), 'sell', credit)['best']
        v = fee = None
        if b:
            v = {'price': b['price'], 'currency': home, 'basis': f"{b['label']}: best place to sell", 'ts': b['ts'],
                 'source': b['id']}
            fee = {'pct': b['fee_pct'], 'basis': f"{b['label']} {b['fee_pct']:g}% (best price)", 'account': False}
            last = max(last or 0, b['ts'] or 0)
        n = copy_costs.costed_count(r)
        invested = _r2(r['buy_price'] * n) if r['buy_price'] is not None else None
        value_total = _r2(b['price'] * q) if b else None
        net_total = _r2(b['net'] * q) if b else None
        same_cur = (r.get('buy_currency') or home).upper() == home
        pl = (_r2(_r2(b['net'] * n) - invested) if (net_total is not None and invested is not None and same_cur)
              else None)
        pct = _r2(pl / invested * 100) if (pl is not None and invested) else None
        out.append({**r, 'value': v, 'net_each': b['net'] if b else None, 'value_total': value_total,
                    'net_total': net_total, 'invested': invested, 'pl': pl, 'pct': pct, 'fee': fee, 'flags': []})
        tot['items'] += q
        tot['in_storage'] += r.get('in_storage') or 0
        tot['estimated'] += r.get('cost_state') == 'estimate'
        if b:
            tot['valued'] += 1
            tot['value_total'] += value_total
            tot['net_total'] += net_total
            by_market[b['label']] = _r2(by_market.get(b['label'], 0) + net_total)
        if invested is not None:
            tot['costed'] += 1
        if pl is not None:
            tot['pls'] += 1
            tot['invested'] += invested
            tot['pl_net'] += pl
    invested = _r2(tot['invested']) if tot['pls'] else None
    pl = _r2(tot['pl_net']) if tot['pls'] else None
    split = ' + '.join(f'{k} {v:,.2f}' for k, v in sorted(by_market.items(), key=lambda kv: -kv[1]))
    notes = [f'Each item at its best place to sell, after fees ({home}): {split}.'] if split else []
    if not credit:
        notes.append('Steam wallet credit is not counted as a best price (Settings can count it).')
    hero = {'value_total': _r2(tot['value_total']), 'net_total': _r2(tot['net_total']) if tot['valued'] else None,
            'invested': invested, 'pl': pl, 'pct': _r2(pl / invested * 100) if invested else None,
            'holdings': len(rows), 'valued': tot['valued'], 'costed': tot['costed'], 'items': tot['items'],
            'in_storage': tot['in_storage'], 'estimated': tot['estimated'], 'source': BEST,
            'source_label': 'each best marketplace', 'currency': home, 'priced_at': last, 'notes': notes,
            'fx': None, 'flags_open': flags.counts()['open'], 'fee_basis': None, 'breakdown': by_market}
    return {'hero': hero, 'holdings': out, 'sources': [_best_row()] + sources,
            'source_strip': pricing.source_strip(sources)}


# 20 Nov 2026 (stage 6, owner: "yes"): the Portfolio and Home were worked out again on every read, and each
# on its own: 1.6 s when the price history is in memory, 54 s when it has to come off the SD card (the
# database is 3 GB; a 62 s load mid-morning on 19 Nov). Now the worked-out view is kept (core/warm): a read
# gets it at once, it is worked out again in the background once older than VIEW_KEEP_S (and every
# VIEW_KEEP_S by the 'view.warm' job), straight away after any change you make (stale(), on every POST),
# and a kept view older than VIEW_MAX_S is never shown: that read waits for a new one.
VIEW_KEEP_S = 300
VIEW_MAX_S = 900


def view_kept(steamid=None, source=None):
    """view(), kept as above. -> a copy the caller may change (summary.first_screen writes each row's change)."""
    from core import warm
    source = source or view_default()
    v = warm.answer(('view', steamid, source), lambda: view(steamid, source), VIEW_KEEP_S, VIEW_MAX_S)
    return {**v, 'hero': dict(v['hero']), 'holdings': [dict(h) for h in v['holdings']]}


def stale():
    """A change you made: the kept views (and Home's kept daily closes) are worked out again on their next read,
    and a page never shows the figures saved before the restart (portfolio/saved.py)."""
    from core import warm
    from portfolio import saved
    warm.drop('view')
    saved.stale()


def view_ready(steamid=None):
    """Your primary's view is kept (worked out since the start): a page gets it at once."""
    from core import warm
    # any marketplace's kept view of that account: working out which is the primary reads the database
    # (6.5 s of a cold start), and the warm-up keeps the primary's first
    return any(len(k) == 3 and k[1] == steamid for k in warm.kept_keys('view'))


def warm_job():
    """Keeps your primary's view (the Portfolio's and Home's) worked out, on its own thread."""
    import threading
    threading.Thread(target=lambda: view_kept(None), daemon=True, name='view.warm').start()


def view(steamid=None, source=SOURCE):
    sources = _shown_sources()
    if source == BEST:
        return _view_best(steamid, sources)
    if sources and source not in {s['id'] for s in sources}:
        # A marketplace unticked in Settings is not shown here either: value by
        # the first ticked one that has prices instead.
        source = next((s['id'] for s in sources if s.get('has_prices') and s['id'] != 'steam'),
                      next((s['id'] for s in sources if s['id'] != 'steam'), source))
    m = registry.manifest(source) or {}
    if not (m.get('capabilities') or {}).get('prices'):
        raise UnknownSource('Pick a marketplace that has prices.')
    from portfolio import flags
    try:
        flags.scanned()
    except sqlite3.OperationalError as e:
        # 18 Nov 2026: the flag check, run by the page after a change, failed on "database is locked" and the
        # Portfolio answered HTTP 500. The flags stored before stay (the next read checks again).
        print(f'[FLAGS] check skipped for this page: {type(e).__name__}: {e}', flush=True)
    flagged = flags.open_for(source)
    rows = holdings.list_holdings(steamid, values=False)        # valued here, on this marketplace
    vals = pricing.value_of([r['market_hash_name'] for r in rows], source)
    home = pricing.currency()
    src_cur = next((v['currency'] for v in vals.values() if v), None) or home
    rate = fx.rate(src_cur, home) if src_cur != home else None
    fx_info = None
    if rate:
        fx_info = {'rate': rate['rate'], 'date': rate['date'], 'source': rate['source'], 'stale': rate['stale'],
                   'stale_reason': rate['stale_reason'], 'base': src_cur, 'to': home,
                   'label': fx.label(rate, src_cur, home)}
    view_cur = home if (src_cur == home or rate) else src_cur
    no_fx = view_cur != home

    def conv(x):
        return x if (x is None or not rate) else _r2(x * rate['rate'])

    from marketplaces import markets
    title = registry.title(source)
    # only your primary's view is filled (a marketplace picked on purpose shows its own prices), and only when it
    # is in the home currency the filled prices are converted into
    fill = (_fill([r['market_hash_name'] for r in rows if not vals.get(r['market_hash_name'])], source)
            if source == markets.primary() and view_cur == home else {})
    filled = {'items': 0, 'net_total': 0.0, 'by': {}}

    out = []
    tot = {'value_total': 0.0, 'net_total': 0.0, 'invested': 0.0, 'pl_net': 0.0, 'valued': 0, 'costed': 0,
           'items': 0, 'in_storage': 0, 'estimated': 0, 'nets': 0, 'pls': 0}
    for r in rows:
        q = r['quantity']
        v = vals.get(r['market_hash_name'])
        p, fee = _fee(source, m, v['price'], v['currency']) if v else (None, None)
        net_each = conv(p['net']) if p else None
        if v and rate:
            v = {**v, 'price': conv(v['price']), 'currency': home, 'original_price': v['price'],
                 'original_currency': v['currency'], 'fx': fx_info}
        b = None if v else fill.get(r['market_hash_name'])
        if b:
            v, net_each, fee = b
        n = copy_costs.costed_count(r)
        invested = _r2(r['buy_price'] * n) if r['buy_price'] is not None else None
        value_total = _r2(v['price'] * q) if v else None
        net_total = _r2(net_each * q) if net_each is not None else None
        same_cur = not no_fx and (r.get('buy_currency') or home).upper() == view_cur
        pl = (_r2(_r2(net_each * n) - invested) if (net_total is not None and invested is not None and same_cur)
              else None)
        pct = _r2(pl / invested * 100) if (pl is not None and invested) else None
        out.append({**r, 'value': v, 'net_each': net_each, 'value_total': value_total, 'net_total': net_total,
                    'invested': invested, 'pl': pl, 'pct': pct, 'fee': fee,
                    'flags': flagged['holding'].get(r['id'], []) + flagged['name'].get(r['market_hash_name'], [])})
        tot['items'] += q
        tot['in_storage'] += r.get('in_storage') or 0
        if r.get('cost_state') == 'estimate':
            tot['estimated'] += 1
        if v:
            tot['valued'] += 1
            tot['value_total'] += value_total
            if net_total is not None:
                tot['nets'] += 1
                tot['net_total'] += net_total
        if b and net_total is not None:
            filled['items'] += 1
            filled['net_total'] += net_total
            filled['by'][v['source_label']] = _r2(filled['by'].get(v['source_label'], 0) + net_total)
        if invested is not None:
            tot['costed'] += 1
        if pl is not None:
            tot['pls'] += 1
            tot['invested'] += invested
            tot['pl_net'] += pl
    invested = _r2(tot['invested']) if tot['pls'] else None
    pl = _r2(tot['pl_net']) if tot['pls'] else None
    notes = []
    if filled['items']:
        k = filled['items']
        sign = {'GBP': '£', 'USD': '$', 'EUR': '€'}.get(home)
        worth = f"{sign}{filled['net_total']:,.2f}" if sign else f"{filled['net_total']:,.2f} {home}"
        notes.append(f"{k} item{'' if k == 1 else 's'} {title} has no price for {'is' if k == 1 else 'are'} valued at the "
                     f"best other marketplace's price instead, {worth} after fees (each marked “Not on {title}”).")
    if tot['valued'] and not tot['nets']:
        if (m.get('capabilities') or {}).get('fees'):
            notes.append(f"{title}'s fee hasn't been read yet (Update prices reads it), so there is no "
                         "after-fees value or P/L.")
        else:
            notes.append(m.get('fees_note') or f"{title}'s fees aren't modelled, so there is no after-fees value.")
    if no_fx and tot['valued']:
        notes.append(f"{title} prices are in {view_cur} and your costs in {home}; there is no {view_cur} to {home} "
                     f"exchange rate from Frankfurter yet, so values stay in {view_cur} and there is no P/L. "
                     "Update prices asks for one.")
    held = sorted({r['market_hash_name'] for r in rows if (vals.get(r['market_hash_name']) or {}).get('held')})
    if held:                           # 21 Oct 2026: pricing._hold_odd
        notes.append(f"The latest {title} price of {len(held)} item{'' if len(held) == 1 else 's'} was far from "
                     f"the week before and no other marketplace agreed, so {'it is' if len(held) == 1 else 'they are'} valued "
                     f"at the week's price instead (e.g. {held[0]}); the item window shows the odd read.")
    if fx_info and fx_info['stale'] and tot['valued']:
        notes.append(fx_info['stale_reason'] + ' It is still used, and flagged.')
    last = max((v['ts'] for v in vals.values() if v), default=None)
    hero = {'value_total': _r2(tot['value_total']), 'net_total': _r2(tot['net_total']) if tot['nets'] else None,
            'invested': invested,
            'pl': pl, 'pct': _r2(pl / invested * 100) if invested else None, 'holdings': len(rows),
            'valued': tot['valued'], 'costed': tot['costed'], 'items': tot['items'],
            'in_storage': tot['in_storage'], 'estimated': tot['estimated'], 'source': source,
            'source_label': title, 'currency': view_cur, 'priced_at': last, 'notes': notes,
            'fx': fx_info if tot['valued'] else None, 'flags_open': flags.counts()['open'],
            'fee_basis': 'account' if any((r['fee'] or {}).get('account') for r in out) else None,
            'filled': {**filled, 'net_total': _r2(filled['net_total'])} if filled['items'] else None}
    return {'hero': hero, 'holdings': out, 'sources': [_best_row()] + sources,
            'source_strip': pricing.source_strip(sources)}


def _register():
    from core import scheduler
    scheduler.register('view.warm', VIEW_KEEP_S, warm_job)


_register()
