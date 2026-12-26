"""portfolio/copy_costs.py -- a cost on each Copy (the platform redesign,
step 1, 20 Oct 2026; the owner's Q4, Q18 and Q21-Q27).

Every Copy (a holding_assets row) carries its own cost, its currency and
where it came from (cost_source):

  recorded   token      its Redemption's exact Token cost
             trade      its purchase on a marketplace you trade on
             market     its Steam Market purchase (by asset id only, Q26)
             unbox      an opening's parts, every one with a recorded cost
             trade_up   a trade-up's inputs, every one with a cost
  yours      typed      a cost you typed (the item, one copy, a flag, an Add)
             workbook   your 5 Aug workbook's
             csv        a cost CSV you imported and applied
  estimate   estimate   today's price, labelled as an estimate

The rules (record()):
  * a recorded cost fills a Copy that has no cost, or only an estimate, by
    itself;
  * nor one you chose to leave blank, nor one of a source you undid on that
    copy once: there it is shown beside, as below;
  * it never replaces yours, except when yours is that exact cost rounded to
    the penny (Q22b: workbook £0.01, Token £0.0075): then the exact one is
    used. Otherwise it is kept beside yours (found_*), and the item window
    shows the difference with "Use exact costs";
  * between recorded costs, a source updates its own; a Token or a
    marketplace purchase beats a Steam Market purchase, which beats an
    opening's or a trade-up's sum;
  * a cost follows its Copy to the Copy that takes its place: a Storage Unit
    read's real copy for a stand-in, a copy taken out of a unit, a copy sent
    to your other account (carry());
  * typing a holding's cost sets every Copy, but asks first when any of them
    has a recorded cost (Q27c); one you override is kept beside it, so it can
    be brought back with one button.

The holding's buy_price is the average of its counted Copies' costs and
cost_known how many have one (rollup(), run by holdings.recount), so every
screen that reads buy_price keeps working: invested = buy_price x cost_known.
A Copy that left keeps the cost it left with (Q24). cost_known NULL is a
holding costed the old way (every counted Copy at buy_price): the first
rollup gives each of its Copies that cost.

Every change is a copy_cost_log row in a batch, and undo(batch) puts each
Copy back unless it changed since. Writers pass their own connection and
transaction; nothing here commits.
"""
import json
import uuid
from decimal import ROUND_HALF_UP, Decimal

from core import clock

RECORDED = ('token', 'trade', 'market', 'unbox', 'trade_up')
YOURS = ('typed', 'workbook', 'csv')
ESTIMATE = 'estimate'
SOURCES = RECORDED + YOURS + (ESTIMATE,)
RANK = {'token': 3, 'trade': 3, 'market': 2, 'unbox': 1, 'trade_up': 1}
LABELS = {'token': 'Token', 'trade': 'Marketplace', 'market': 'Steam Market', 'unbox': 'Unboxed',
          'trade_up': 'Trade-up', 'typed': 'Typed', 'workbook': '5 Aug workbook', 'csv': 'CSV import',
          'estimate': 'Estimate'}
BOOK = 'GBP'
COST = ('cost', 'cost_currency', 'cost_source', 'cost_ref', 'cost_at')
FOUND = ('found_cost', 'found_currency', 'found_source', 'found_ref')
NO_FOUND = dict.fromkeys(FOUND)
MAX_COST = 1_000_000


def _now():
    return int(clock.now())


def new_batch(why):
    """A batch id for one action's changes (its Undo)."""
    return f'{why}:{_now()}:{uuid.uuid4().hex[:8]}'


def _pennies(v):
    return Decimal(str(v)).quantize(Decimal('0.01'), ROUND_HALF_UP)


def penny_equal(a, b):
    """Q22b: the same cost once both are rounded to the penny."""
    return a is not None and b is not None and _pennies(a) == _pennies(b)


def _same(a, b):
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) < 1e-9


def _cur(c):
    return (c or BOOK).upper()


def label(source):
    return LABELS.get(source, source or 'No cost yet')


def _held_sql():
    from portfolio.holdings import HELD
    return HELD


def _row(conn, steamid, asset_id):
    r = conn.execute('SELECT * FROM holding_assets WHERE steamid=? AND asset_id=?', (steamid, asset_id)).fetchone()
    return dict(r) if r else None


def _write(conn, batch, row, new, why, now):
    """Change one Copy's cost columns and log it. -> holding id, or None
    when nothing changed."""
    was = {k: row.get(k) for k in new}
    if all(_same(was[k], v) if isinstance(v, (int, float)) and not isinstance(v, bool) else was[k] == v
           for k, v in new.items()):
        return None
    conn.execute('UPDATE holding_assets SET %s WHERE steamid=? AND asset_id=?' % ', '.join(f'{k}=?' for k in new),
                 (*new.values(), row['steamid'], row['asset_id']))
    conn.execute('INSERT INTO copy_cost_log (batch, steamid, asset_id, holding_id, was, now, why, at) '
                 'VALUES (?,?,?,?,?,?,?,?)', (batch, row['steamid'], row['asset_id'], row['holding_id'],
                                              json.dumps(was), json.dumps(new), why, now))
    row.update(new)
    return row['holding_id']


def _cost(amount, currency, source, ref, at):
    return {'cost': amount, 'cost_currency': _cur(currency), 'cost_source': source, 'cost_ref': ref, 'cost_at': at}


# ── recorded costs ───────────────────────────────────────────────────────

def record(conn, source, found, batch=None, why=None, dismissed=frozenset(), now=None):
    """Recorded costs for Copies, by (steamid, asset_id): {key: (amount,
    currency, ref, at)}, the amount in major units. Applies the rules above,
    then rolls the touched holdings up. -> {set, beside, same, kept, missing,
    batch}. `dismissed`: Copies whose recorded cost you turned down once:
    never applied by the penny rule, still shown beside yours."""
    if source not in RECORDED:
        raise ValueError(f'not a recorded source: {source!r}')
    now = int(now or _now())
    batch = batch or new_batch(source)
    out = {'set': 0, 'beside': 0, 'same': 0, 'kept': 0, 'missing': 0, 'batch': batch}
    touched = set()
    for (sid, aid), (amount, currency, ref, at) in found.items():
        if amount is None:
            continue
        row = _row(conn, sid, aid)
        if row is None:
            out['missing'] += 1
            continue
        cur, have, src = _cur(currency), row['cost'], row['cost_source']
        new = _cost(round(float(amount), 6), cur, source, ref, at or now)
        if src != source and _declined(conn, sid, aid, source):
            # you undid this source's cost on this copy once: shown beside, never set again by itself
            hid = (_write(conn, batch, row, {'found_cost': new['cost'], 'found_currency': cur, 'found_source': source,
                                             'found_ref': ref}, (why or source) + ' (undone before)', now)
                   if not _same(row['found_cost'], new['cost']) else None)
            out['beside' if hid else 'same'] += 1
        elif have is None and _left_blank(conn, row['holding_id']):
            # you chose "leave it blank" for this item: shown beside, never filled in by itself
            hid = _write(conn, batch, row, {'found_cost': new['cost'], 'found_currency': cur, 'found_source': source,
                                            'found_ref': ref}, (why or source) + ' (left blank)', now)
            out['beside' if hid else 'same'] += 1
        elif have is None or src in (None, ESTIMATE):
            hid = _write(conn, batch, row, {**new, **NO_FOUND}, why or source, now)
            out['set' if hid else 'same'] += 1
        elif src in RECORDED:
            if src == source or RANK[source] > RANK.get(src, 0):
                hid = _write(conn, batch, row, {**new, **NO_FOUND}, why or source, now)
                out['set' if hid else 'same'] += 1
            else:
                hid = None
                out['kept'] += 1
        elif _same(have, new['cost']) and _cur(row['cost_currency']) == cur:
            hid = _write(conn, batch, row, NO_FOUND, why or source, now) if row['found_cost'] is not None else None
            out['same'] += 1
        elif ((sid, aid) not in dismissed and _cur(row['cost_currency']) == cur
              and penny_equal(have, new['cost'])):
            hid = _write(conn, batch, row, {**new, **NO_FOUND}, (why or source) + ' (to the penny)', now)
            out['set'] += 1
        else:
            hid = _write(conn, batch, row, {'found_cost': new['cost'], 'found_currency': cur, 'found_source': source,
                                            'found_ref': ref}, (why or source) + ' (beside yours)', now)
            out['beside' if hid else 'same'] += 1
        if hid:
            touched.add(hid)
    if touched:
        rollup(conn, holding_ids=touched, now=now)
    return out


def _declined(conn, steamid, asset_id, source):
    """A cost from this source was set on this copy and you undid it."""
    return conn.execute("SELECT 1 FROM copy_cost_log WHERE steamid=? AND asset_id=? AND undone_at IS NOT NULL "
                        "AND json_extract(now, '$.cost_source')=? LIMIT 1", (steamid, asset_id, source)).fetchone() is not None


def _left_blank(conn, holding_id):
    r = conn.execute('SELECT cost_state FROM holdings WHERE id=?', (holding_id,)).fetchone()
    return bool(r and r['cost_state'] == 'blank')


def carry(conn, frm, to, batch, why='followed its copy', now=None):
    """The cost of Copy `frm` (steamid, asset_id) goes to Copy `to`, which
    takes its place, when `to` has no cost or only an estimate. -> bool"""
    now = int(now or _now())
    a, b = _row(conn, *frm), _row(conn, *to)
    if not a or not b or a['cost'] is None or (b['cost'] is not None and b['cost_source'] != ESTIMATE):
        return False
    new = {k: a[k] for k in COST}
    new['cost_ref'] = a['cost_ref'] or f'copy:{frm[0]}:{frm[1]}'
    hid = _write(conn, batch, b, {**new, **{k: a[k] for k in FOUND}}, why, now)
    if hid:
        rollup(conn, holding_ids={hid}, now=now)
    return bool(hid)


# ── your costs ───────────────────────────────────────────────────────────

def check_price(v):
    """A typed cost -> (float or None, error or None)."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None, None
    try:
        x = float(str(v).replace(',', '').replace('£', '').strip())
    except ValueError:
        return None, 'Type a number, like 1.25.'
    if x != x or x < 0:
        return None, 'A cost cannot be negative.'
    if x > MAX_COST:
        return None, 'That cost is too large.'
    return round(x, 6), None


def held_copies(conn, holding_id):
    return [dict(r) for r in conn.execute(
        'SELECT * FROM holding_assets a WHERE a.holding_id=? AND ' + _held_sql() + ' ORDER BY a.first_seen_at, '
        'a.asset_id', (holding_id,))]


def recorded_on(copies):
    """{label: count} of the recorded costs among these Copies."""
    out = {}
    for c in copies:
        if c['cost_source'] in RECORDED:
            out[label(c['cost_source'])] = out.get(label(c['cost_source']), 0) + 1
    return out


def set_holding(conn, holding_id, price, currency=BOOK, source='typed', batch=None, confirm=False,
                only_unrecorded=False, why=None, now=None, only_missing=False):
    """Your cost for every counted Copy of a holding. With any Copy holding a
    recorded cost: asks first ({ok: False, ask}) unless confirm=True (Q27c);
    only_unrecorded=True leaves those Copies as they are (a CSV import).
    A recorded cost you override is kept beside yours. -> {ok, set, skipped, batch}"""
    now = int(now or _now())
    batch = batch or new_batch(source)
    copies = held_copies(conn, holding_id)
    if only_missing:                            # "No cost yet": only the copies that have none
        copies = [c for c in copies if c['cost'] is None]
    rec = [c for c in copies if c['cost_source'] in RECORDED]
    if rec and not confirm and not only_unrecorded:
        return {'ok': False, 'ask': {'recorded': len(rec), 'copies': len(copies), 'sources': recorded_on(rec)},
                'error': f"{len(rec)} of {len(copies)} copies have a recorded cost. Set yours on every copy anyway?"}
    out = {'ok': True, 'set': 0, 'skipped': 0, 'batch': batch}
    for c in copies:
        if only_unrecorded and c['cost_source'] in RECORDED:
            out['skipped'] += 1
            continue
        new = _cost(price, currency, source, f'holding:{holding_id}', now)
        keep = ({'found_cost': c['cost'], 'found_currency': c['cost_currency'], 'found_source': c['cost_source'],
                 'found_ref': c['cost_ref']} if c['cost_source'] in RECORDED and not _same(c['cost'], price)
                else ({} if c['found_cost'] is not None and not _same(c['found_cost'], price) else NO_FOUND))
        if _write(conn, batch, c, {**new, **keep}, why or source, now):
            out['set'] += 1
    if not copies:                              # nothing counted: the holding keeps it for when copies return
        conn.execute('UPDATE holdings SET buy_price=?, buy_currency=?, cost_state=NULL, updated_at=? WHERE id=?',
                     (price, _cur(currency), now, holding_id))
    rollup(conn, holding_ids={holding_id}, now=now)
    return out


def set_copy(conn, steamid, asset_id, price, currency=BOOK, batch=None, now=None):
    """Your cost for one Copy; price None clears it ("No cost yet"; a
    recorded cost is kept beside, to bring back). -> {ok, batch} or error"""
    r = set_copies(conn, [(steamid, asset_id)], price, currency, batch, now, confirm=True)
    return {'ok': True, 'batch': r['batch']} if r['ok'] else {'ok': False, 'error': 'That copy was not found.'}


def set_copies(conn, keys, price, currency=BOOK, batch=None, now=None, confirm=False):
    """set_copy for several Copies at once, one batch (one Undo): the item
    window's group of identical copies. Any copy not found: nothing changes.
    Over a recorded cost it asks first ({ok: False, ask}) unless confirm=True,
    as set_holding does (Q27c). keys: [(steamid, asset_id)].
    -> {ok, set, batch} or {ok: False, error[, ask]}"""
    now = int(now or _now())
    batch = batch or new_batch('typed')
    rows = [_row(conn, sid, aid) for sid, aid in keys]
    if not rows or not all(rows):
        return {'ok': False, 'error': 'A copy was not found; nothing was changed.'}
    rec = [r for r in rows if r['cost_source'] in RECORDED and not _same(r['cost'], price)]
    if rec and not confirm:
        return {'ok': False, 'ask': {'recorded': len(rec), 'copies': len(rows), 'sources': recorded_on(rec)},
                'error': f"{len(rec)} of {len(rows)} copies have a recorded cost. Set yours on them anyway?"}
    n = 0
    for row in rows:
        if row['cost_source'] in RECORDED and not _same(row['cost'], price):
            keep = {'found_cost': row['cost'], 'found_currency': row['cost_currency'],
                    'found_source': row['cost_source'], 'found_ref': row['cost_ref']}
        else:
            keep = {}
        new = (_cost(price, currency, 'typed', f'copy:{row["asset_id"]}', now) if price is not None
               else dict.fromkeys(COST))
        if _write(conn, batch, row, {**new, **keep}, 'typed on the copy' if price is not None else 'cleared', now):
            n += 1
    rollup(conn, holding_ids={r['holding_id'] for r in rows}, now=now)
    return {'ok': True, 'set': n, 'batch': batch}


def clear_holding(conn, holding_id, batch=None, why='cleared', now=None):
    """No cost on any counted Copy of a holding (a recorded one is kept
    beside, to bring back). -> {ok, set, batch}"""
    now = int(now or _now())
    batch = batch or new_batch('clear')
    n = 0
    for c in held_copies(conn, holding_id):
        keep = ({'found_cost': c['cost'], 'found_currency': c['cost_currency'], 'found_source': c['cost_source'],
                 'found_ref': c['cost_ref']} if c['cost_source'] in RECORDED else {})
        if _write(conn, batch, c, {**dict.fromkeys(COST), **keep}, why, now):
            n += 1
    rollup(conn, holding_ids={holding_id}, now=now)
    return {'ok': True, 'set': n, 'batch': batch}


def use_found(conn, keys, batch=None, now=None):
    """'Use exact costs': each Copy's recorded cost kept beside yours becomes
    its cost. keys: [(steamid, asset_id)]. -> {ok, set, batch}"""
    now = int(now or _now())
    batch = batch or new_batch('use_found')
    n, touched = 0, set()
    for sid, aid in keys:
        row = _row(conn, sid, aid)
        if not row or row['found_cost'] is None:
            continue
        new = _cost(row['found_cost'], row['found_currency'], row['found_source'], row['found_ref'], now)
        hid = _write(conn, batch, row, {**new, **NO_FOUND}, 'use exact costs', now)
        if hid:
            n += 1
            touched.add(hid)
    if touched:
        rollup(conn, holding_ids=touched, now=now)
    return {'ok': True, 'set': n, 'batch': batch}


def set_estimates(conn, prices, batch=None, why='today\'s price', now=None):
    """Today's price as an estimate for Copies with no cost at all.
    prices: {(steamid, asset_id): (price, currency)}. -> count set"""
    now = int(now or _now())
    batch = batch or new_batch(ESTIMATE)
    n, touched = 0, set()
    for (sid, aid), (p, cur) in prices.items():
        if p is None:
            continue
        row = _row(conn, sid, aid)
        if not row or row['cost'] is not None:
            continue
        hid = _write(conn, batch, row, _cost(round(float(p), 6), cur, ESTIMATE, 'price_today', now), why, now)
        if hid:
            n += 1
            touched.add(hid)
    if touched:
        rollup(conn, holding_ids=touched, now=now)
    return n


def clear_estimates(conn, holding_id, batch=None, now=None):
    """Take the estimates off a holding's Copies (Undo of "use today's price")."""
    now = int(now or _now())
    batch = batch or new_batch('clear_estimates')
    n = 0
    for c in held_copies(conn, holding_id):
        if c['cost_source'] == ESTIMATE and _write(conn, batch, c, dict.fromkeys(COST), 'estimate taken off', now):
            n += 1
    rollup(conn, holding_ids={holding_id}, now=now)
    return n


# ── undo ─────────────────────────────────────────────────────────────────

def undo(conn, batch, now=None):
    """Every Copy a batch changed, back as it was, newest change first; a
    Copy changed again since is left alone (counted in `changed`).
    -> {undone, changed}"""
    now = int(now or _now())
    out = {'undone': 0, 'changed': 0}
    touched = set()
    for r in conn.execute('SELECT * FROM copy_cost_log WHERE batch=? AND undone_at IS NULL ORDER BY id DESC',
                          (batch,)).fetchall():
        row = _row(conn, r['steamid'], r['asset_id'])
        was, new = json.loads(r['was']), json.loads(r['now'])
        if not row or any(not (_same(row[k], v) if isinstance(v, (int, float)) else row[k] == v)
                          for k, v in new.items()):
            out['changed'] += 1
        else:
            conn.execute('UPDATE holding_assets SET %s WHERE steamid=? AND asset_id=?'
                         % ', '.join(f'{k}=?' for k in was), (*was.values(), r['steamid'], r['asset_id']))
            touched.add(row['holding_id'])
            out['undone'] += 1
        conn.execute('UPDATE copy_cost_log SET undone_at=? WHERE id=?', (now, r['id']))
    if touched:
        rollup(conn, holding_ids=touched, now=now)
    return out


# ── the holding's cost: the average of its Copies' ──────────────────────

def _rate(cur, rates):
    if cur not in rates:
        from core import fx
        rates[cur] = (fx.rate(cur, BOOK) or {}).get('rate')
    return rates[cur]


def _figure(h, costs, rates):
    """(buy_price, buy_currency, cost_known, cost_state) for one holding from
    its counted Copies' costs: [(cost, currency, source)]."""
    costed = [c for c in costs if c[0] is not None]
    if not costs:                               # nothing counted: keep the last cost (history reads it)
        return h['buy_price'], h['buy_currency'], 0, h['cost_state']
    if not costed:
        return None, None, 0, ('blank' if h['cost_state'] == 'blank' else None)
    curs = {_cur(c[1]) for c in costed}
    if len(curs) == 1:
        cur, values = curs.pop(), [float(c[0]) for c in costed]
    else:
        cur, values = BOOK, []
        for c in costed:
            r = 1.0 if _cur(c[1]) == BOOK else _rate(_cur(c[1]), rates)
            if r:
                values.append(float(c[0]) * r)
        if not values:
            return None, None, 0, None
    first = values[0]
    avg = first if all(abs(v - first) < 1e-12 for v in values) else round(sum(values) / len(values), 6)
    state = ESTIMATE if any(c[2] == ESTIMATE for c in costed) else None
    return avg, cur, len(values), state


def rollup(conn, steamid=None, holding_ids=None, now=None):
    """buy_price, buy_currency, cost_known and cost_state of the holdings
    (one account's, or these ids) from their counted Copies. -> count changed"""
    now = int(now or _now())
    if holding_ids is not None:
        ids = sorted({int(i) for i in holding_ids if i is not None})
        if not ids:
            return 0
        where, args = f"h.id IN ({','.join('?' * len(ids))})", ids
    elif steamid is not None:
        where, args = 'h.steamid=?', [steamid]
    else:
        where, args = '1=1', []
    hs = {r['id']: dict(r) for r in conn.execute(
        f'SELECT h.id, h.buy_price, h.buy_currency, h.cost_state, h.cost_known FROM holdings h WHERE {where}', args)}
    for h in hs.values():
        if h['cost_known'] is None and h['buy_price'] is not None:     # costed the old way: every Copy at it
            conn.execute('UPDATE holding_assets SET cost=?, cost_currency=?, cost_source=?, cost_ref=?, cost_at=? '
                         'WHERE holding_id=? AND cost IS NULL AND COALESCE(review, \'\') NOT IN '
                         "('pending', 'baseline', 'dismissed')",
                         (h['buy_price'], _cur(h['buy_currency']), ESTIMATE if h['cost_state'] == ESTIMATE else 'typed',
                          'holding', now, h['id']))
    costs = {}
    for r in conn.execute(f'SELECT a.holding_id, a.cost, a.cost_currency, a.cost_source FROM holding_assets a '
                          f'JOIN holdings h ON h.id=a.holding_id WHERE {where} AND ' + _held_sql(), args):
        costs.setdefault(r['holding_id'], []).append((r['cost'], r['cost_currency'], r['cost_source']))
    rates, n = {}, 0
    for hid, h in hs.items():
        bp, cur, known, state = _figure(h, costs.get(hid, []), rates)
        if (_same(bp, h['buy_price']) and (bp is None or cur == h['buy_currency'])
                and known == h['cost_known'] and state == h['cost_state']):
            continue
        conn.execute('UPDATE holdings SET buy_price=?, buy_currency=?, cost_known=?, cost_state=?, updated_at=? '
                     'WHERE id=?', (bp, cur, known, state, now, hid))
        n += 1
    return n


def costed_count(h):
    """How many of a holding's counted Copies carry its cost (readers:
    invested = buy_price x this)."""
    if h.get('buy_price') is None:
        return 0
    k = h.get('cost_known')
    return (h.get('quantity') or 0) if k is None else k


def check(conn):
    """Holdings whose stored figures differ from their Copies' (the trial
    expects none). -> [{id, name, stored, copies}]"""
    hs = {r['id']: dict(r) for r in conn.execute(
        'SELECT id, market_hash_name, buy_price, buy_currency, cost_state, cost_known FROM holdings')}
    costs = {}
    for r in conn.execute('SELECT a.holding_id, a.cost, a.cost_currency, a.cost_source FROM holding_assets a WHERE '
                          + _held_sql()):
        costs.setdefault(r['holding_id'], []).append((r['cost'], r['cost_currency'], r['cost_source']))
    out, rates = [], {}
    for hid, h in hs.items():
        if h['cost_known'] is None:
            continue
        bp, cur, known, state = _figure(h, costs.get(hid, []), rates)
        if not _same(bp, h['buy_price']) or known != h['cost_known']:
            out.append({'id': hid, 'name': h['market_hash_name'], 'stored': [h['buy_price'], h['cost_known']],
                        'copies': [bp, known]})
    return out


# ── reads ────────────────────────────────────────────────────────────────

def copies(conn, holding_id):
    """Every Copy of a holding with its cost, for the item window: counted
    ones first. -> [{asset_id, steamid, state, cost, currency, source, label,
    ref, found: {cost, currency, source, label} | None, origin, float,
    pattern, applied}]"""
    from portfolio.holdings import UNCOUNTED
    out = []
    for r in conn.execute('SELECT * FROM holding_assets WHERE holding_id=? ORDER BY first_seen_at, asset_id',
                          (holding_id,)):
        counted = (r['present'] or r['in_storage']) and (r['review'] or '') not in UNCOUNTED
        out.append({'asset_id': r['asset_id'], 'steamid': r['steamid'],
                    'state': ('in a Storage Unit' if r['in_storage'] else 'in your inventory') if counted
                    else ('not counted' if (r['present'] or r['in_storage']) else 'gone'),
                    'counted': bool(counted), 'cost': r['cost'], 'currency': r['cost_currency'],
                    'source': r['cost_source'], 'label': label(r['cost_source']) if r['cost'] is not None else None,
                    'ref': r['cost_ref'],
                    'found': ({'cost': r['found_cost'], 'currency': r['found_currency'], 'source': r['found_source'],
                               'label': label(r['found_source'])} if r['found_cost'] is not None else None),
                    'origin': r['origin'], 'float': r['float'], 'pattern': r['paint_seed'],
                    'applied': json.loads(r['applied']) if r['applied'] else None})
    out.sort(key=lambda c: not c['counted'])
    return out


def no_cost(conn, steamid=None):
    """Platform step 3, "No cost yet": the counted Copies with no cost, by
    item (an item you chose to leave blank is not listed). -> [{holding_id,
    steamid, name, icon, missing, copies}]"""
    q = ('SELECT h.id, h.steamid, h.market_hash_name, h.icon, h.quantity, COUNT(*) AS missing '
         'FROM holding_assets a JOIN holdings h ON h.id=a.holding_id WHERE ' + _held_sql()
         + " AND a.cost IS NULL AND COALESCE(h.cost_state, '') != 'blank'")
    args = []
    if steamid:
        q += ' AND h.steamid=?'
        args.append(steamid)
    rows = conn.execute(q + ' GROUP BY h.id ORDER BY h.market_hash_name', args).fetchall()
    return [{'holding_id': r['id'], 'steamid': r['steamid'], 'name': r['market_hash_name'], 'icon': r['icon'],
             'missing': r['missing'], 'copies': r['quantity']} for r in rows]


def breakdown(conn, holding_ids=None):
    """{holding_id: [{source, label, n, each, currency}]}: the counted Copies'
    costs grouped by where they came from and what each cost (the Token
    badge's "2 Token @ £0.0075 · 3 Steam Market @ £1.00")."""
    q = ('SELECT a.holding_id, a.cost, a.cost_currency, a.cost_source FROM holding_assets a WHERE ' + _held_sql()
         + ' AND a.cost IS NOT NULL')
    args = []
    if holding_ids is not None:
        ids = sorted(set(holding_ids))
        if not ids:
            return {}
        q += f" AND a.holding_id IN ({','.join('?' * len(ids))})"
        args = ids
    groups = {}
    for r in conn.execute(q, args):
        k = (r['holding_id'], r['cost_source'], round(r['cost'], 6), _cur(r['cost_currency']))
        groups[k] = groups.get(k, 0) + 1
    out = {}
    for (hid, src, each, cur), n in sorted(groups.items(), key=lambda kv: (kv[0][0], -kv[1], kv[0][1] or '')):
        out.setdefault(hid, []).append({'source': src, 'label': label(src), 'n': n, 'each': each, 'currency': cur})
    return out
