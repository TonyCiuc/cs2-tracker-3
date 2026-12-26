"""portfolio/inventory_add.py -- "Add to Portfolio" from the Inventory tab
(Phase I, owner, 16 Oct 2026).

The Inventory tab shows one tile per Steam copy. For a Portfolio account it
asks status() what the Portfolio says about each copy, by asset id:

  counted    held and counted (no review, or Keep)            ✓ In Portfolio
  pending    waiting in Changes ("Not in your 5 Aug workbook")  Add (= Keep, with a price)
  dismissed  you answered Not mine                              Add anyway
  baseline   hidden: there on the cut-off day, not in the workbook   Add
  gone       counted, but the last complete read didn't see it    (read again)
  (absent)   no Portfolio read has seen it yet                    Add

add() counts copies of ONE item, at a price you type. Since platform step 1
the price goes on each added Copy (portfolio/copy_costs.py), and the
holding's price is the average of its Copies' costs; dry_run=True says
"was -> will be" without writing. Each add is one answered change
(inventory_changes, change='inventory_add') in Changes -> Answered, and undo()
puts every copy's earlier state and the old price back.
"""
import json

from core import clock, db
from portfolio import holdings, pricing

CHANGE = 'inventory_add'
ORIGIN = 'inventory_add'
ADDABLE = ('pending', 'dismissed', 'baseline', None)      # None: no row yet
MAX_COPIES = 1000


def _now():
    return int(clock.now())


def _active(conn, steamid):
    return conn.execute("SELECT 1 FROM accounts WHERE steamid=? AND status='active'", (steamid,)).fetchone() is not None


def _state(r):
    if r['review'] in holdings.UNCOUNTED:
        return r['review']
    return 'counted' if (r['present'] or r['in_storage']) else 'gone'


def status(steamid):
    """-> {account: bool, assets: {asset_id: state}, holdings: {name: {holding_id,
    counted, buy_price, buy_currency, cost_state}}, currency}. Reads only:
    nothing is priced."""
    conn = db.connect()
    try:
        if not _active(conn, steamid):
            return {'account': False, 'assets': {}, 'holdings': {}, 'currency': pricing.currency()}
        assets = {r['asset_id']: _state(r) for r in conn.execute(
            'SELECT asset_id, review, present, in_storage FROM holding_assets WHERE steamid=?', (steamid,))}
        hs = {r['market_hash_name']: {'holding_id': r['id'], 'counted': r['quantity'], 'buy_price': r['buy_price'],
                                      'buy_currency': r['buy_currency'], 'cost_state': r['cost_state']}
              for r in conn.execute('SELECT id, market_hash_name, quantity, buy_price, buy_currency, cost_state '
                                    'FROM holdings WHERE steamid=?', (steamid,))}
    finally:
        conn.close()
    return {'account': True, 'assets': assets, 'holdings': hs, 'currency': pricing.currency()}


def price_now(name):
    """The item's market price where the Portfolio values it (your primary
    marketplace since 21 Oct 2026, before its fee, in the book's currency)
    -> {price, where} or None. A hint for the price box only."""
    from marketplaces import registry
    from portfolio import dashboard, market_strip
    try:
        src = dashboard.view_default()
        p = market_strip._one([name], src)[0].get(name)
    except Exception:                           # a hint only: never stop an add over it
        return None
    if not p or p[0] is None:
        return None
    return {'price': round(p[0], 2), 'where': registry.title(src)}


def _price(v):
    if v in (None, ''):
        return None, None
    try:
        p = round(float(v), 4)
    except (TypeError, ValueError):
        return None, 'The price must be a number.'
    if p != p or p < 0 or p > 1_000_000:
        return None, 'The price must be 0 or more.'
    return p, None


def _held(conn, hid):
    return conn.execute('SELECT COUNT(*) FROM holding_assets a WHERE a.holding_id=? AND ' + holdings.HELD,
                        (hid,)).fetchone()[0]


def _holding(conn, steamid, it, now):
    """The account's holding of the copy's name, made from the Inventory's
    fields if missing (as an inventory read would) -> (id, made)."""
    name = it['market_hash_name']
    r = conn.execute('SELECT id FROM holdings WHERE steamid=? AND market_hash_name=?', (steamid, name)).fetchone()
    if r:
        return r['id'], False
    return conn.execute(
        'INSERT INTO holdings (steamid, market_hash_name, name, type, exterior, rarity, rarity_color, icon, '
        "marketable, tradable, quantity, status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,0,'draft',?,?)",
        (steamid, name, it.get('name') or name, it.get('type'), it.get('exterior'), it.get('rarity'),
         it.get('rarity_color'), it.get('icon'), int(bool(it.get('marketable'))), int(bool(it.get('tradable'))),
         now, now)).lastrowid, True


def _will_be(old, old_cur, old_state, held, n, price, home):
    """The holding's price after adding n copies at `price` -> (price, state)
    or error. held: its counted Copies that have a cost (cost_known)."""
    if old is None or held == 0:
        return (price, None), None
    if (old_cur or home).upper() != home:
        return None, (f"This item's cost is in {old_cur}, not {home}. Set it in {home} in the Portfolio first.")
    avg = round((old * held + price * n) / (held + n), 4)
    # an estimate mixed with a typed price is still partly an estimate
    return (avg, 'estimate' if old_state == 'estimate' else None), None


def add(steamid, copies, price=None, dry_run=False):
    """Count these copies (one item) in the Portfolio at `price` each.
    copies: [{asset_id, market_hash_name, name?, type?, exterior?, rarity?,
    rarity_color?, icon?, marketable?, tradable?, float?, paint_seed?}].
    -> {ok, holding_id, adding, already, counted_before, was, will_be,
        price_now, currency, change_id?} or {ok: False, error}"""
    steamid = str(steamid or '').strip()
    if not (steamid.isdigit() and len(steamid) == 17):
        return {'ok': False, 'error': 'A 17-digit steamid is required.'}
    if not isinstance(copies, list) or not copies:
        return {'ok': False, 'error': 'Pick at least one copy.'}
    if len(copies) > MAX_COPIES:
        return {'ok': False, 'error': f'At most {MAX_COPIES} copies at a time.'}
    p, err = _price(price)
    if err:
        return {'ok': False, 'error': err}
    if p is None and not dry_run:
        return {'ok': False, 'error': 'Type the price you paid for each copy.'}
    want, names = [], set()
    for c in copies:
        if not isinstance(c, dict) or not str(c.get('asset_id') or '').strip() or not c.get('market_hash_name'):
            return {'ok': False, 'error': 'Each copy needs its asset id and name.'}
        aid = str(c['asset_id']).strip()
        if aid.startswith('wb0805:') or aid in {w['asset_id'] for w in want}:
            continue
        want.append({**c, 'asset_id': aid})
        names.add(c['market_hash_name'])
    if len(names) != 1:
        return {'ok': False, 'error': 'Add one item at a time.'}
    name = names.pop()
    home = pricing.currency()
    now = _now()
    conn = db.connect()
    try:
        if not _active(conn, steamid):
            return {'ok': False, 'error': 'That account is not in your Portfolio.'}
        rows = {r['asset_id']: dict(r) for r in conn.execute(
            'SELECT a.*, h.market_hash_name AS hname FROM holding_assets a JOIN holdings h ON h.id=a.holding_id '
            'WHERE a.steamid=? AND a.asset_id IN (%s)' % ','.join('?' * len(want)),
            (steamid, *[w['asset_id'] for w in want]))}
        todo, already, gone = [], 0, 0
        for w in want:
            r = rows.get(w['asset_id'])
            st = _state(r) if r else None
            if st == 'counted':
                already += 1
            elif st == 'gone':
                gone += 1
            else:
                todo.append((w, r))
        if not todo:
            return {'ok': False, 'error': 'Already in your Portfolio.' if already else
                    "The Portfolio's last read didn't see that copy. Read the inventory again, then add it."}
        held_names = {r['hname'] for _, r in todo if r}
        if held_names - {name}:
            return {'ok': False, 'error': 'That copy is recorded under another name in the Portfolio.'}
        h = conn.execute('SELECT * FROM holdings WHERE steamid=? AND market_hash_name=?', (steamid, name)).fetchone()
        held = _held(conn, h['id']) if h else 0
        from portfolio import copy_costs
        costed = copy_costs.costed_count({**dict(h), 'quantity': held}) if h else 0
        old, old_cur, old_state = (h['buy_price'], h['buy_currency'], h['cost_state']) if h else (None, None, None)
        out = {'ok': True, 'holding_id': h['id'] if h else None, 'adding': len(todo), 'already': already,
               'gone': gone, 'counted_before': held, 'currency': home,
               'was': {'buy_price': old, 'buy_currency': old_cur, 'cost_state': old_state}}
        if dry_run:
            if p is not None:
                nb, err = _will_be(old, old_cur, old_state, costed, len(todo), p, home)
                if err:
                    return {'ok': False, 'error': err}
                out['will_be'] = {'buy_price': nb[0], 'buy_currency': home, 'cost_state': nb[1]}
            out['price_now'] = price_now(name)
            return out
        nb, err = _will_be(old, old_cur, old_state, costed, len(todo), p, home)
        if err:
            return {'ok': False, 'error': err}
        batch = copy_costs.new_batch(CHANGE)
        with conn:
            hid, made = _holding(conn, steamid, todo[0][0], now)
            done = []
            for w, r in todo:
                rec = {'asset_id': w['asset_id']}
                if r is None:
                    conn.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, float, paint_seed, present, "
                                 "first_seen_at, last_seen_at, origin, review) VALUES (?,?,?,?,?,1,?,?,?,'kept')",
                                 (steamid, w['asset_id'], hid, w.get('float'), w.get('paint_seed'), now, now, ORIGIN))
                    rec['new_row'] = True
                else:
                    conn.execute("UPDATE holding_assets SET review='kept' WHERE steamid=? AND asset_id=?",
                                 (steamid, w['asset_id']))
                    rec['review_was'] = r['review']
                    # its "Not in your 5 Aug workbook" question (open, or answered Not mine) goes
                    # with it, kept here so Undo can put it back exactly
                    asked = [dict(x) for x in conn.execute(
                        "SELECT * FROM inventory_changes WHERE steamid=? AND asset_id=? AND change='unregistered'",
                        (steamid, w['asset_id']))]
                    if asked:
                        conn.execute("DELETE FROM inventory_changes WHERE steamid=? AND asset_id=? "
                                     "AND change='unregistered'", (steamid, w['asset_id']))
                        rec['asked'] = asked
                done.append(rec)
            holdings.recount(conn, steamid, now)
            for rec in done:                           # the price on each added Copy (platform step 1)
                copy_costs.set_copy(conn, steamid, rec['asset_id'], p, home, batch, now)
            will = {'buy_price': nb[0], 'buy_currency': home, 'cost_state': nb[1]}
            ev = {'source': CHANGE, 'copies': done, 'price': p, 'counted_before': held, 'was': out['was'],
                  'will_be': will, 'holding_made': made, 'cost_batch': batch}
            cid = conn.execute(
                'INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, cls, evidence, '
                "status, decision, amount, currency, decided_at) VALUES (?,?,?,?,?,?,?,?,'done',?,?,?,?)",
                (steamid, done[0]['asset_id'], hid, name, CHANGE, now, CHANGE, json.dumps(ev), CHANGE, p, home,
                 now)).lastrowid
            holdings.recount(conn, steamid, now)
    finally:
        conn.close()
    from portfolio import confirmations
    confirmations.stale()
    return {**out, 'holding_id': hid, 'will_be': will, 'change_id': cid}


def undo(conn, row):
    """Inside the caller's transaction: every copy back as it was, the
    question it had back, and the old price, unless the price was changed
    since (then nothing is touched). -> None, or the error."""
    ev = json.loads(row['evidence'] or '{}')
    if ev.get('cost_batch'):                           # platform step 1: each added Copy's price
        from portfolio import copy_costs
        changed = [c for c in ev.get('copies') or [] if not _cost_is(conn, row['steamid'], c['asset_id'], ev['price'])]
        if changed:
            return ("This item's price was changed after the add, so Undo would lose that change. "
                    'Set the price back by hand, or undo the later change first.')
        copy_costs.undo(conn, ev['cost_batch'])
        return _undo_copies(conn, row, ev)
    h = conn.execute('SELECT buy_price, buy_currency, cost_state FROM holdings WHERE id=?',
                     (row['holding_id'],)).fetchone()
    will = ev.get('will_be') or {}
    if not h or h['buy_price'] is None or will.get('buy_price') is None \
            or abs(h['buy_price'] - will['buy_price']) > 1e-9 or h['cost_state'] != will.get('cost_state'):
        return ("This item's price was changed after the add, so Undo would lose that change. "
                'Set the price back by hand, or undo the later change first.')
    was = ev.get('was') or {}
    from portfolio import copy_costs                   # an add from before step 1: the holding's price
    if was.get('buy_price') is None:
        copy_costs.clear_holding(conn, row['holding_id'], why='add undone')
    else:
        copy_costs.set_holding(conn, row['holding_id'], was['buy_price'], was.get('buy_currency'),
                               'estimate' if was.get('cost_state') == 'estimate' else 'typed', confirm=True,
                               why='add undone')
    return _undo_copies(conn, row, ev)


def _cost_is(conn, steamid, asset_id, price):
    r = conn.execute('SELECT cost FROM holding_assets WHERE steamid=? AND asset_id=?', (steamid, asset_id)).fetchone()
    return r is not None and r['cost'] is not None and abs(r['cost'] - price) < 1e-9


def _undo_copies(conn, row, ev):
    for c in ev.get('copies') or []:
        if c.get('new_row'):
            conn.execute("DELETE FROM holding_assets WHERE steamid=? AND asset_id=? AND origin=?",
                         (row['steamid'], c['asset_id'], ORIGIN))
            continue
        conn.execute('UPDATE holding_assets SET review=? WHERE steamid=? AND asset_id=?',
                     (c.get('review_was'), row['steamid'], c['asset_id']))
        for q in c.get('asked') or []:
            cols = list(q)
            conn.execute('INSERT OR IGNORE INTO inventory_changes (%s) VALUES (%s)'
                         % (','.join(cols), ','.join('?' * len(cols))), [q[k] for k in cols])
    conn.execute("UPDATE inventory_changes SET status='undone', user_undone=1 WHERE id=?", (row['id'],))
    holdings.recount(conn, row['steamid'])
    return None
