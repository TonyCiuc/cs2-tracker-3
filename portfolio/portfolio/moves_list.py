"""portfolio/moves_list.py -- the Moves tab: every item you hold, one card each, searched and filtered like
Market Search (22 Nov 2026).

owner (19 Nov, "Yes to all"): Moves searches only your portfolio's items, every filter Market Search has and
more, one searchable list of cards; spans First seen (the default) / 24 h / 7 days / 30 days; Rising /
Falling / All; Show more, 24 at a time. Home's "Biggest moves" card stays as it was (portfolio/price_moves.py,
/api/price_moves, unchanged).

One card per item (all your copies of it, across accounts): its price now on the marketplace that values
it in the Portfolio (your primary, or the one that filled a gap: "Not on CSFloat · <M> price"), what your
copies are worth after fees, and its move over the span:

  24h / 7d / 30d  price_moves' own move (each read on that marketplace in the span; price change x copies)
  first           from the day the app first found the item (holdings.created_at, its earliest copy):
                  that day's price on the same marketplace and series as its value now (price_daily's
                  close), or the nearest day after it with one, to its price now; x the copies held.
                  Both converted at today's stored rate, as price_moves does.

Every item is listed: one with no price, or no move in the span, too (it says so). A hidden item is not
(as everywhere in the Portfolio). Worked out once and kept KEEP_S (core/warm); a page is a filtered,
sorted slice. Reads stored rows only: nothing is sent from here (the route asks for the cards on
screen, as Market Search does: portfolio/item_reads.on_screen).
"""
import calendar
import math

from core import clock, db, warm
from portfolio import dashboard, price_moves, saved

SPANS = {'first': None, '24h': 86400, '7d': 7 * 86400, '30d': 30 * 86400}
SPAN_WORDS = {'first': 'since the app first found it', '24h': 'the last 24 hours', '7d': 'the last 7 days',
              '30d': 'the last 30 days'}
SORTS = ('money', 'pct', 'price', 'worth', 'name', 'first')
DIRS = ('all', 'up', 'down')
PER_PAGE = 24
KEEP_S = 300
MAX_S = 900
CHUNK = 400
# Market Search's type for an item the item list doesn't know, from Steam's own type on the holding
_STEAM_TYPE = {'Rifle': 'rifles', 'Sniper Rifle': 'rifles', 'Pistol': 'pistols', 'SMG': 'smgs', 'Shotgun': 'heavy',
               'Machinegun': 'heavy', 'Knife': 'knives', 'Gloves': 'gloves', 'Agent': 'agents',
               'Container': 'containers', 'Sticker': 'stickers', 'Charm': 'charms', 'Patch': 'patches',
               'Graffiti': 'graffiti', 'Music Kit': 'music', 'Collectible': 'collectibles', 'Equipment': 'zeus'}
WEAR_ORDER = ('FN', 'MW', 'FT', 'WW', 'BS')
NO_COST = 'No cost recorded'


def _r2(v):
    return None if v is None else round(v + 0.0, 2)


def stale():
    """A change you made: worked out again on the next read."""
    warm.drop('moves_list')


def cards(span='first', steamid=None, now=None, saved_ok=False):
    """Every held item's card over `span`. -> {span, cards: [...], currency, market, source, basis, at}"""
    if span not in SPANS:
        raise ValueError('span must be first, 24h, 7d or 30d.')
    if now is not None:
        return _work_out(span, steamid, int(now))
    key = ('moves_list', span, steamid)
    name = f'moves-list-{span}'
    if saved_ok and not steamid and warm.peek(key) is None:
        last = saved.load(name)
        if last:
            import threading
            threading.Thread(target=lambda: warm.answer(key, lambda: _work_out(span, None, None), KEEP_S, MAX_S),
                             daemon=True, name='moves_list.warm').start()
            return last
    out = warm.answer(key, lambda: _work_out(span, steamid, None), KEEP_S, MAX_S)
    if not steamid:
        saved.save(name, out)
    return out


def _accounts():
    conn = db.connect()
    try:
        return {r['steamid']: r['account_name'] or r['steamid'] for r in conn.execute('SELECT steamid, account_name FROM accounts')}
    finally:
        conn.close()


_GUN_TYPES = ('rifles', 'pistols', 'smgs', 'heavy', 'knives', 'gloves', 'zeus')
_CONTAINER_ENDS = (' Case', ' Capsule', ' Package', ' Terminal')


def _what(name, row, groups):
    """What the item list says about one market name (Market Search's filters); while the list isn't read
    (or doesn't know it), what the name and Steam's own details on the holding say."""
    from steam import itemlist
    key, star, st, sv, wear = itemlist.base(name)
    g = groups.get(key) or {}
    cat = g.get('cat') or _STEAM_TYPE.get(row.get('type') or '')
    if not cat:
        cat = 'containers' if key.endswith(_CONTAINER_ENDS) or key.startswith('Sealed ') else 'other'
    weapon = g.get('weapon') or (key.partition(' | ')[0] if ' | ' in key else None)
    return {'type': cat, 'weapon': weapon if cat in _GUN_TYPES else None, 'skin': g.get('skin') or key.partition(' | ')[2] or None,
            'star': star, 'stattrak': st, 'souvenir': sv, 'wear': wear,
            'rarity': g.get('rarity') or row.get('rarity'), 'rarity_color': g.get('color') or row.get('rarity_color'),
            'collections': list(g.get('collections') or []), 'cases': list(g.get('cases') or []),
            'phases': list(g.get('phases') or [])}


def _work_out(span, steamid, now):
    from portfolio import how_got
    from portfolio import view as pview
    from steam import itemlist
    asked = now
    now = int(clock.now() if now is None else now)
    view = dashboard.view_kept(steamid) if asked is None else dashboard.view(steamid, dashboard.view_default())
    hero, rows = view['hero'], view['holdings']
    primary = dashboard.chart_source() if hero['source'] == dashboard.BEST else hero['source']
    hidden = pview.hidden()
    how = how_got.by_holding(steamid)
    names_of = _accounts()
    try:
        groups = itemlist.groups()
    except Exception:                       # the list not read yet: Steam's own types
        groups = {}

    items = {}
    for h in rows:
        n = h['market_hash_name']
        if n in hidden:
            continue
        q = h.get('quantity') or 0
        c = items.get(n)
        if c is None:
            c = items[n] = {'row': h, 'quantity': 0, 'worth': None, 'accounts': {}, 'storage': 0, 'tradable': 0,
                            'floats': [], 'patterns': [], 'how': {}, 'costs': {}, 'first_seen': None, 'value': None}
        c['quantity'] += q
        if h.get('net_total') is not None:
            c['worth'] = (c['worth'] or 0.0) + h['net_total']
        a = h.get('steamid')
        c['accounts'][a] = c['accounts'].get(a, 0) + q
        c['storage'] += h.get('in_storage') or 0
        if h.get('tradable'):
            c['tradable'] += q
        c['floats'] += h.get('floats') or []
        c['patterns'] += h.get('patterns') or []
        for g, k in (how.get(h['id']) or {}).items():
            c['how'][g] = c['how'].get(g, 0) + k
        known = 0
        for b in h.get('cost_breakdown') or []:
            c['costs'][b['label']] = c['costs'].get(b['label'], 0) + b['n']
            known += b['n']
        if q > known:
            c['costs'][NO_COST] = c['costs'].get(NO_COST, 0) + q - known
        if h.get('created_at') and (c['first_seen'] is None or h['created_at'] < c['first_seen']):
            c['first_seen'] = h['created_at']
        v = h.get('value')
        if v and v.get('price') is not None and (c['value'] is None or (h.get('net_total') or 0) > (c['row'].get('net_total') or 0)):
            c['value'] = v
        if (h.get('net_total') or 0) > (c['row'].get('net_total') or 0):
            c['row'] = h

    moves = _moves(span, items, primary, now)
    out = []
    for n, c in items.items():
        h, v = c['row'], c['value']
        out.append({
            'id': h['id'], 'market_hash_name': n, 'name': h.get('name') or n, 'icon': h.get('icon'),
            **_what(n, h, groups),
            'quantity': c['quantity'], 'worth': _r2(c['worth']),
            'price': _r2(v['price']) if v else None, 'source': (v or {}).get('source'),
            'market': _title(v['source']) if v and v.get('source') else None,
            'fallback': (v or {}).get('basis') if v and v.get('fallback') else None,
            'odd': bool(v and (v.get('held') or v.get('corrected'))),
            'first_seen': c['first_seen'],
            'accounts': [{'steamid': a, 'name': names_of.get(a, a), 'n': k} for a, k in sorted(c['accounts'].items(), key=lambda x: -x[1])],
            'storage': c['storage'], 'inventory': c['quantity'] - c['storage'],
            'tradable': c['tradable'], 'locked': c['quantity'] - c['tradable'],
            'floats': sorted(c['floats']), 'patterns': sorted(set(c['patterns'])),
            'how': [{'key': g, 'label': dict(how_got.GROUPS).get(g, g), 'n': k} for g, k in sorted(c['how'].items(), key=lambda x: -x[1])],
            'costs': [{'label': k, 'n': m} for k, m in sorted(c['costs'].items(), key=lambda x: -x[1])],
            'move': moves.get(n)})
    return {'span': span, 'cards': out, 'currency': hero['currency'], 'source': primary,
            'market': _title(primary), 'at': now,
            'since_ts': None if SPANS[span] is None else now - SPANS[span], 'until_ts': now,
            'basis': (f"Each item's price on the marketplace that values it in your Portfolio, {SPAN_WORDS[span]}, "
                      f"times the copies you hold" + ("; the first price is that day's, or the nearest day after it with one"
                                                      if span == 'first' else '') + '.')}


def _series_of(c):
    """price_moves' series description for one card: {worth, quantity, row, series, currency, rate}."""
    v = c['value']
    return {'worth': c['worth'], 'quantity': c['quantity'], 'row': c['row'], 'series': (v.get('kind'), v.get('window')),
            'currency': v.get('original_currency', v['currency']), 'rate': (v.get('fx') or {}).get('rate') or 1.0}


def _moves(span, items, primary, now):
    """{name: move} for the cards that have a price (an odd or corrected latest price has none: the
    Portfolio holds it back)."""
    by_source = {}
    for n, c in items.items():
        v = c['value']
        if not v or v.get('held') or v.get('corrected'):
            continue
        by_source.setdefault(v.get('source') or primary, {})[n] = _series_of(c)
    out = {}
    if span == 'first':
        for source, held in by_source.items():
            out.update(_first_moves(source, held, {n: items[n]['first_seen'] for n in held},
                                    {n: items[n]['value'] for n in held}, now))
        return out
    since = now - SPANS[span]
    for source, held in by_source.items():
        reads = price_moves._reads(source, held, since, since - SPANS[span])
        for n, g in held.items():
            m = price_moves._move(n, g, reads.get(n), since, now)
            if m:
                out[n] = _slim(m)
    return out


def _slim(m):
    return {k: m.get(k) for k in ('amount', 'pct', 'from_price', 'to_price', 'jump', 'points', 'last_ts', 'reads')} | {
        'from_ts': (m.get('points') or [[None]])[0][0]}


def _title(source):
    from portfolio import price_history
    return price_history._title(source)


def _day_ts(day):
    import time
    return calendar.timegm(time.strptime(day, '%Y-%m-%d'))


def _first_moves(source, held, first_seen, values, now):
    """The First seen move of each name on `source`: that day's close in the same series (or the nearest
    day after it with one) -> the price now."""
    from portfolio.price_history import day_of
    want = {n: day_of(first_seen[n]) for n in held if first_seen.get(n)}
    by_series = {}
    for n in want:
        by_series.setdefault(held[n]['series'], []).append(n)
    days = {n: [] for n in want}
    conn = db.connect()
    try:
        for (kind, win), names in by_series.items():
            for i in range(0, len(names), CHUNK):
                chunk = names[i:i + CHUNK]
                lo = min(want[n] for n in chunk)
                for r in conn.execute('SELECT market_hash_name, day, close, currency FROM price_daily WHERE source=? AND kind=? '
                                      'AND win=? AND day>=? AND market_hash_name IN (%s) ORDER BY day'
                                      % ','.join('?' * len(chunk)), [source, kind, win or '', lo] + chunk):
                    n = r['market_hash_name']
                    if r['day'] >= want[n] and r['close'] and r['close'] > 0 and r['currency'] == held[n]['currency']:
                        days[n].append((r['day'], r['close']))
    finally:
        conn.close()
    out = {}
    for n, ds in days.items():
        if not ds:
            continue
        g, v = held[n], values[n]
        k = g['rate']
        last = v.get('original_price', v['price'])
        pts = [(_day_ts(d), p) for d, p in ds]
        if pts[-1][0] < now:
            pts.append((now, last))
        first = pts[0][1]
        amount = _r2((last - first) * k * g['quantity'])
        best = None
        rising = (amount or 0) > 0
        for i in range(1, len(pts)):
            step = pts[i][1] - pts[i - 1][1]
            if amount and (step > 0 if rising else step < 0) and (best is None or abs(step) > abs(best[0])):
                best = (step, i)
        jump = None
        if best:
            a, b = pts[best[1] - 1], pts[best[1]]
            jump = {'ts': b[0], 'prev_ts': a[0], 'from': _r2(a[1] * k), 'to': _r2(b[1] * k),
                    'pct': round((b[1] / a[1] - 1) * 100, 1)}
        out[n] = {'amount': amount if amount and abs(amount) >= 0.01 else 0.0,
                  'pct': round((last / first - 1) * 100, 1), 'from_price': _r2(first * k), 'to_price': _r2(last * k),
                  'from_ts': pts[0][0], 'from_day': ds[0][0], 'jump': jump, 'last_ts': now, 'reads': len(ds),
                  'points': [[t, _r2(p * k)] for t, p, _ in price_moves._thin([(t, p, t) for t, p in pts],
                                                                             (best[1] - 1, best[1]) if best else ())]}
    return out


# ── a page: filters, sort, Show more ──────────────────────────────────────────

def _words(q):
    return [w for w in str(q or '').lower().replace('|', ' ').split() if w][:8]


def _num(v):
    try:
        return None if v in (None, '') else float(v)
    except (TypeError, ValueError):
        return None


def keep(f):
    """The filters as a test of one card. f: {q, types, guns, cat, wears, collections, cases, rarities, phases,
    accounts, place, trade, how, costs, flo, fhi, pattern, lo, hi, mlo, mhi} (lists, or a value)."""
    words = _words(f.get('q'))
    sets = {k: set(f.get(k) or ()) for k in ('types', 'guns', 'wears', 'collections', 'cases', 'rarities', 'phases',
                                             'accounts', 'how', 'costs')}
    cat, place, trade = f.get('cat') or '', f.get('place') or '', f.get('trade') or ''
    flo, fhi, lo, hi, mlo, mhi = (_num(f.get(k)) for k in ('flo', 'fhi', 'lo', 'hi', 'mlo', 'mhi'))
    pattern = _num(f.get('pattern'))

    def ok(c):
        if words:
            hay = (c['name'] + ' ' + c['market_hash_name']).lower()
            if not all(w in hay for w in words):
                return False
        if sets['types'] and c['type'] not in sets['types']:
            return False
        if sets['guns'] and c['weapon'] not in sets['guns']:
            return False
        if sets['wears'] and c['wear'] not in sets['wears']:
            return False
        if cat == 'normal' and (c['star'] or c['stattrak'] or c['souvenir']):
            return False
        if cat in ('star', 'stattrak', 'souvenir') and not c[cat]:
            return False
        if sets['collections'] and not sets['collections'] & set(c['collections']):
            return False
        if sets['cases'] and not sets['cases'] & set(c['cases']):
            return False
        if sets['rarities'] and c['rarity'] not in sets['rarities']:
            return False
        if sets['phases'] and not sets['phases'] & set(c['phases']):
            return False
        if sets['accounts'] and not sets['accounts'] & {a['steamid'] for a in c['accounts']}:
            return False
        if sets['how'] and not sets['how'] & {h['key'] for h in c['how']}:
            return False
        if sets['costs'] and not sets['costs'] & {x['label'] for x in c['costs']}:
            return False
        if place == 'inventory' and not c['inventory']:
            return False
        if place == 'storage' and not c['storage']:
            return False
        if trade == 'tradable' and not c['tradable']:
            return False
        if trade == 'locked' and not c['locked']:
            return False
        if flo is not None or fhi is not None:
            if not any((flo is None or x >= flo) and (fhi is None or x <= fhi) for x in c['floats']):
                return False
        if pattern is not None and int(pattern) not in c['patterns']:
            return False
        if lo is not None and (c['price'] is None or c['price'] < lo):
            return False
        if hi is not None and (c['price'] is None or c['price'] > hi):
            return False
        if mlo is not None or mhi is not None:
            m = c['move']
            if not m or (mlo is not None and m['pct'] < mlo) or (mhi is not None and m['pct'] > mhi):
                return False
        return True
    return ok


def _dir_of(c):
    m = c['move']
    return 'up' if m and m['amount'] > 0 else 'down' if m and m['amount'] < 0 else None


def _sort_key(sort):
    big = float('inf')
    return {
        'money': lambda c: (c['move'] is None or not c['move']['amount'], -abs((c['move'] or {}).get('amount') or 0), c['name']),
        'pct': lambda c: (c['move'] is None or not c['move']['amount'], -abs((c['move'] or {}).get('pct') or 0), c['name']),
        'price': lambda c: (c['price'] is None, -(c['price'] or 0), c['name']),
        'worth': lambda c: (c['worth'] is None, -(c['worth'] or 0), c['name']),
        'name': lambda c: (c['name'].lower(), c['name']),
        'first': lambda c: (c['first_seen'] is None, -(c['first_seen'] or big), c['name']),
    }[sort]


def _facets(cs):
    """The values the filters offer: those among your items (before the filters), with how many."""
    def count(get):
        out = {}
        for c in cs:
            for v in get(c):
                if v:
                    out[v] = out.get(v, 0) + 1
        return out
    acc = {}
    for c in cs:
        for a in c['accounts']:
            acc.setdefault(a['steamid'], [a['name'], 0])[1] += 1
    how = {}
    for c in cs:
        for h in c['how']:
            how.setdefault(h['key'], [h['label'], 0])[1] += 1
    by = lambda d: sorted(({'id': k, 'n': n} for k, n in d.items()), key=lambda x: (-x['n'], x['id']))
    return {'types': by(count(lambda c: [c['type']])), 'guns': by(count(lambda c: [c['weapon']])),
            'wears': [{'id': w, 'n': n} for w in WEAR_ORDER if (n := sum(1 for c in cs if c['wear'] == w))],
            'collections': by(count(lambda c: c['collections'])), 'cases': by(count(lambda c: c['cases'])),
            'rarities': by(count(lambda c: [c['rarity']])), 'phases': by(count(lambda c: c['phases'])),
            'accounts': [{'id': k, 'label': v[0], 'n': v[1]} for k, v in sorted(acc.items(), key=lambda x: -x[1][1])],
            'how': [{'id': k, 'label': v[0], 'n': v[1]} for k, v in sorted(how.items(), key=lambda x: -x[1][1])],
            'costs': by(count(lambda c: [x['label'] for x in c['costs']])),
            'cats': {k: sum(1 for c in cs if (c[k] if k != 'normal' else not (c['star'] or c['stattrak'] or c['souvenir'])))
                     for k in ('normal', 'stattrak', 'souvenir', 'star')},
            'places': {'inventory': sum(1 for c in cs if c['inventory']), 'storage': sum(1 for c in cs if c['storage'])},
            'trades': {'tradable': sum(1 for c in cs if c['tradable']), 'locked': sum(1 for c in cs if c['locked'])},
            'floats': any(c['floats'] for c in cs), 'patterns': any(c['patterns'] for c in cs)}


def page(span='first', steamid=None, f=None, direction='all', sort='money', offset=0, limit=PER_PAGE, now=None,
         saved_ok=False):
    """One page of cards. -> {span, items, total, offset, more, counts {all, up, down}, facets, currency,
    market, basis, sort, dir, at, updating?}"""
    f = f or {}
    if sort not in SORTS:
        raise ValueError('sort must be one of ' + ', '.join(SORTS) + '.')
    if direction not in DIRS:
        raise ValueError('dir must be all, up or down.')
    full = cards(span, steamid, now, saved_ok)
    every = full['cards']
    test = keep(f)
    kept = [c for c in every if test(c)]
    counts = {'all': len(kept), 'up': sum(1 for c in kept if _dir_of(c) == 'up'),
              'down': sum(1 for c in kept if _dir_of(c) == 'down')}
    if direction != 'all':
        kept = [c for c in kept if _dir_of(c) == direction]
    kept.sort(key=_sort_key(sort))
    try:
        offset = max(0, int(offset or 0))
        limit = max(1, min(96, int(limit or PER_PAGE)))
    except (TypeError, ValueError):
        offset, limit = 0, PER_PAGE
    items = kept[offset:offset + limit]
    out = {k: v for k, v in full.items() if k != 'cards'}
    out.update({'items': items, 'total': len(kept), 'offset': offset, 'limit': limit,
                'more': offset + limit < len(kept), 'counts': counts, 'held': len(every),
                'facets': _facets(every), 'sort': sort, 'dir': direction,
                'pages': max(1, math.ceil(len(kept) / limit))})
    return out
