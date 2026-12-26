"""portfolio/corrections.py -- proposed price corrections: a cost for a
holding, proposed from evidence, applied only when the user taps.

Adapted from Track2 portfolio/tokens.py (_price_correct_from_purchases,
_price_correct_from_tokens, inv_apply/dismiss_price_correction; see
VENDORED.md), with the holding key rewritten: Track2's (sheet, wb_row) is
`holding_id` here, and a holding's copies are its held holding_assets (present, or in a Storage Unit).

THE RULE (unchanged, CONTEXT.md "Price correction"): all-or-nothing. A
holding gets a proposal only when EVERY copy it holds now has a known cost
from that source; then the proposal is the average per copy. Partial
coverage proposes nothing -- never a number that can't be fully backed.
Applied or dismissed proposals are never brought back automatically.

CURRENCY: the book is in GBP. A purchase paid in another currency is
converted at the stored Frankfurter rate (core/fx.py, ECB's where ECB
publishes it), and the proposal's note says what was paid and the rate and
its date ("Paid $64.00 at $1 = £0.7460 (ECB, 2026-09-18)"; "stale" when the
rate is old). With no stored rate the holding is skipped and counted in
`waiting_fx`, never guessed. from_purchases() asks Frankfurter (once a base
per 6 h) for the currencies it needs before proposing.

Undo: apply() keeps the previous price on the row; revert() puts it back.

PER COPY (the platform redesign, step 1, 20 Oct 2026): costs are kept on
each Copy now (portfolio/copy_costs.py). Every source here but your CSV
imports records its costs on the Copies themselves, by asset id, under
copy_costs' rules (a recorded cost fills a blank or an estimate by itself and
is kept beside yours), so they no longer wait as proposals; a proposal you
dismissed stays dismissed (its Copies are never changed by the penny rule).
A CSV import is still proposed and applied by your tap, to the Copies with no
recorded cost (a row that would overwrite one says so).

WITHDRAWN (v1.1.1, owner): on every refresh, a pending proposal whose holding
has gone (no copies left) or changed (other copies than it was proposed for)
is set to 'withdrawn' with a plain reason, kept for history, never deleted.
It comes back (pending again) when the holding returns to the copies it was
proposed for, or when its source proposes for the holding again.

AVERAGES (v1.1.1, owner): the average sources (unboxing, trade-up) propose
again for every NEW unboxed / trade-up copy of a holding; earlier applied
proposals stay applied, dismissed ones stay dismissed.
"""
import json
import time

from core import clock, db
from steam import market_account

BOOK_CURRENCY = 'GBP'
PURCHASE, TOKEN = 'purchase', 'token'
TOKEN_NAME = 'token_name'      # the Tokens phase: the exact Token cost, by item name on one account
AVERAGE_SOURCES = ('unboxing', 'trade_up')
IMPORT = 'import'               # portfolio/csvio.py: your CSV, still proposed
BY_NAME = ' (held by name)'     # a Token cost on a Copy its Redemption matched by name only
COPY_SOURCE = {PURCHASE: 'market', TOKEN: 'token', TOKEN_NAME: 'token', 'venue': 'trade', 'unboxing': 'unbox',
               'trade_up': 'trade_up', IMPORT: 'csv'}
_CURRENCY_SIGNS = {'GBP': '£', 'USD': '$', 'EUR': '€'}


def rate(currency):
    """The stored exchange rate to GBP ({rate, source, date, stale, ...}), or None."""
    from core import fx
    return fx.rate(currency, BOOK_CURRENCY)


def _money(minor, cur):
    sign = _CURRENCY_SIGNS.get(cur)
    return f'{sign}{minor / 100.0:,.2f}' if sign else f'{minor / 100.0:,.2f} {cur}'


def _present_assets(conn):
    """{holding_id: [(steamid, asset_id)]} for every holding with copies."""
    from portfolio.holdings import HELD      # the copies that count (Phase 7c)
    out = {}
    for r in conn.execute('SELECT a.holding_id, a.steamid, a.asset_id FROM holding_assets a '
                          'JOIN holdings h ON h.id=a.holding_id WHERE ' + HELD + ' AND h.quantity>0'):
        out.setdefault(r['holding_id'], []).append((r['steamid'], r['asset_id']))
    return out


def _copies(n):
    return f"{n} cop{'y' if n == 1 else 'ies'}"


def _stale_reason(h, keys, row):
    """Why a proposal can no longer apply to its holding, or None."""
    name = (h['market_hash_name'] if h else None) or 'this item'
    if row['source'] == TOKEN_NAME:            # by name: no asset ids to match, only the count
        if not h or not h['quantity']:
            return (f"You no longer hold {name} (0 copies now), so this cost can't be applied. "
                    'It comes back if the item returns.')
        if h['quantity'] != row['total_count']:
            return (f"{name} changed since this was proposed: you hold {_copies(h['quantity'])} now, it was "
                    f"proposed for {_copies(row['total_count'])}.")
        return None
    if not h or not h['quantity'] or not keys:
        return (f"You no longer hold {name} (0 copies now), so this cost can't be applied. "
                'It comes back if the item returns.')
    if h['quantity'] != row['total_count'] or set(keys) != set(json.loads(row['asset_ids'] or '[]')):
        return (f"{name} changed since this was proposed: you hold {_copies(h['quantity'])} now, it was "
                f"proposed for {_copies(row['total_count'])}. A new proposal is made when the costs cover "
                'every copy.')
    return None


def _withdraw_stale(conn):
    """Withdraw pending proposals that can no longer apply; bring back those
    withdrawn because the holding changed, once it matches again."""
    now = int(clock.now())
    assets = {hid: [k[1] for k in keys] for hid, keys in _present_assets(conn).items()}
    hs = {r['id']: r for r in conn.execute('SELECT id, market_hash_name, quantity FROM holdings')}
    out = {'withdrawn': 0, 'restored': 0}
    for r in conn.execute("SELECT * FROM price_corrections WHERE status='pending' OR "
                          "(status='withdrawn' AND withdrawn_kind='holding')").fetchall():
        why = _stale_reason(hs.get(r['holding_id']), assets.get(r['holding_id'], []), r)
        if r['status'] == 'pending' and why:
            conn.execute("UPDATE price_corrections SET status='withdrawn', withdrawn_reason=?, "
                         "withdrawn_kind='holding', withdrawn_at=? WHERE id=?", (why, now, r['id']))
            out['withdrawn'] += 1
        elif r['status'] == 'withdrawn' and not why:
            conn.execute("UPDATE price_corrections SET status='pending', withdrawn_reason=NULL, "
                         'withdrawn_kind=NULL, withdrawn_at=NULL WHERE id=?', (r['id'],))
            out['restored'] += 1
    return out


def withdraw_stale():
    conn = db.connect()
    try:
        with conn:
            return _withdraw_stale(conn)
    finally:
        conn.close()


def withdraw(cid, reason, kind='basis'):
    """Withdraw one pending proposal whose basis went away (kept, with why)."""
    conn = db.connect()
    try:
        with conn:
            conn.execute("UPDATE price_corrections SET status='withdrawn', withdrawn_reason=?, withdrawn_kind=?, "
                         "withdrawn_at=? WHERE id=? AND status='pending'", (reason, kind, int(clock.now()), cid))
    finally:
        conn.close()


def _dismissed_keys(conn, sources):
    """Copies whose proposal (of these sources) you dismissed or undid:
    {(steamid, asset_id)}; a proposal by name covers its holding's Copies."""
    out = set()
    for r in conn.execute("SELECT steamid, holding_id, asset_ids FROM price_corrections WHERE status='dismissed' "
                          f"AND source IN ({','.join('?' * len(sources))})", tuple(sources)).fetchall():
        ids = json.loads(r['asset_ids'] or '[]')
        if ids:
            out.update((r['steamid'], a) for a in ids)
        else:
            out.update((x['steamid'], x['asset_id']) for x in conn.execute(
                'SELECT steamid, asset_id FROM holding_assets WHERE holding_id=?', (r['holding_id'],)))
    return out


def _record(conn, source, costs, notes=None, refs=None):
    """Per copy (platform step 1): costs {(steamid, asset_id): (minor_units,
    currency)} recorded on the Copies, converted to GBP at the stored rate
    (a cost waiting for a rate is counted in waiting_fx, never guessed).
    refs: {key: (ref, at)}. -> counts"""
    from portfolio import copy_costs
    found, waiting = {}, 0
    for k, (amount, cur) in costs.items():
        cur = (cur or BOOK_CURRENCY).upper()
        if cur == BOOK_CURRENCY:
            gbp = amount / 100.0
        else:
            r = rate(cur)
            if r is None:
                waiting += 1
                continue
            gbp = amount / 100.0 * r['rate']
        ref, at = (refs or {}).get(k) or ((notes([k]) if notes else None), None)
        found[k] = (round(gbp, 6), BOOK_CURRENCY, (ref or source)[:300], at)
    dismissed = _dismissed_keys(conn, [s for s, c in COPY_SOURCE.items() if c == COPY_SOURCE[source]])
    r = copy_costs.record(conn, COPY_SOURCE[source], found, dismissed=dismissed)
    return {'proposed': 0, 'updated': 0, 'waiting_fx': waiting, 'partial': 0, 'set': r['set'],
            'beside': r['beside'], 'batch': r['batch']}


def _propose(conn, source, costs, notes=None, tournaments=None, new_keys=None, refs=None):
    """costs: {(steamid, asset_id): (minor_units, currency)}. new_keys: for
    the average sources, the copies that trigger a proposal. -> counts.
    Every source but a CSV import is recorded per copy (_record)."""
    if source != IMPORT:
        return _record(conn, source, costs, notes, refs)
    now = int(clock.now())
    made = updated = waiting_fx = partial = 0
    holdings = {r['id']: r for r in conn.execute('SELECT id, steamid, buy_price, quantity FROM holdings')}
    for hid, keys in _present_assets(conn).items():
        covered = [k for k in keys if k in costs]
        if not covered:
            continue
        h = holdings[hid]
        if len(covered) != len(keys) or h['quantity'] != len(keys):
            partial += 1
            continue                      # partial coverage: no proposal
        total, paid, fx_ok, used = 0.0, {}, True, {}
        for k in keys:
            amount, cur = costs[k]
            paid[cur] = paid.get(cur, 0) + amount
            if cur == BOOK_CURRENCY:
                total += amount
            else:
                r = rate(cur)
                if r is None:
                    fx_ok = False
                    break
                used[cur] = r
                total += amount * r['rate']
        if not fx_ok:
            waiting_fx += 1
            continue
        suggested = round(total / 100.0 / len(keys), 2)
        current = h['buy_price']
        if current is not None and abs(current - suggested) < 0.005:
            continue
        note = notes(keys) if notes else None
        if used:
            from core import fx
            fx_note = '; '.join(f"Paid {_money(paid[c], c)} at {fx.label(r, c, BOOK_CURRENCY)}"
                                + (' (stale rate)' if r['stale'] else '') for c, r in sorted(used.items()))
            note = f'{note} · {fx_note}' if note else fx_note
        rows = conn.execute('SELECT id, status, asset_ids FROM price_corrections WHERE holding_id=? AND source=? '
                            'ORDER BY id DESC', (hid, source)).fetchall()
        existing = next((r for r in rows if r['status'] in ('pending', 'withdrawn')), None)
        decided = [r for r in rows if r['status'] in ('applied', 'dismissed')]
        if not existing and decided:
            if source not in AVERAGE_SOURCES:
                continue                  # applied or dismissed: never brought back by itself
            seen = {a for r in decided for a in json.loads(r['asset_ids'] or '[]')}
            if {k[1] for k in keys if k in (new_keys or ())} <= seen:
                continue                  # no new unboxed / trade-up copy since
        asset_ids = json.dumps([k[1] for k in keys])
        tour = (tournaments or {}).get(keys[0])
        if existing:
            conn.execute('UPDATE price_corrections SET current_buy_price=?, suggested_buy_price=?, matched_count=?, '
                         "total_count=?, asset_ids=?, source_note=?, tournament=?, detected_at=?, status='pending', "
                         'withdrawn_reason=NULL, withdrawn_kind=NULL, withdrawn_at=NULL WHERE id=?',
                         (current, suggested, len(covered), len(keys), asset_ids, note, tour, now, existing['id']))
            updated += 1
        else:
            conn.execute('INSERT INTO price_corrections (holding_id, steamid, source, asset_ids, matched_count, '
                         'total_count, current_buy_price, suggested_buy_price, currency, source_note, tournament, '
                         "status, detected_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'pending',?)",
                         (hid, h['steamid'], source, asset_ids, len(covered), len(keys), current, suggested,
                          BOOK_CURRENCY, note, tour, now))
            made += 1
    return {'proposed': made, 'updated': updated, 'waiting_fx': waiting_fx, 'partial': partial}


def from_costs(source, costs, note=None, new_keys=None):
    """Proposals from any per-copy costs: {(steamid, asset_id): (minor
    units, currency)}; note(keys) -> the row's source_note."""
    conn = db.connect()
    try:
        with conn:
            return _propose(conn, source, costs, notes=note, new_keys=new_keys)
    finally:
        conn.close()


def from_purchases():
    """Steam Market purchases (market_purchases.asset_id = the purchase's
    inventory-context id) -> proposals with source 'purchase'."""
    conn = db.connect()
    try:
        from portfolio import dupes
        skip = dupes.ids('market_purchase')        # v1.3.0: a possible duplicate is not counted
        costs, refs = {}, {}
        for r in conn.execute('SELECT id, steamid, asset_id, paid_amount, paid_currency, bought_ts FROM market_purchases '
                              'WHERE asset_id IS NOT NULL ORDER BY id'):
            if r['id'] in skip:
                continue
            k = (r['steamid'], r['asset_id'])
            costs[k] = (r['paid_amount'], market_account.iso_currency(r['paid_currency']))
            refs[k] = (f"Steam Market purchase {time.strftime('%Y-%m-%d', time.gmtime(r['bought_ts'] or 0))} "
                       f"(paid {_money(r['paid_amount'], market_account.iso_currency(r['paid_currency']))})",
                       r['bought_ts'])
        need = {c for _, c in costs.values() if c != BOOK_CURRENCY}
        if need:
            from core import fx
            fx.ensure(need, BOOK_CURRENCY)
        with conn:
            out = _propose(conn, PURCHASE, costs, refs=refs)
    finally:
        conn.close()
    from portfolio import trade_costs
    out['filled'] = trade_costs.autofill()      # Full build, Step 4: a blank or estimated cost, by itself
    return out


def from_tokens(redemptions, cost_pence):
    """Token redemptions -> proposals with source 'token'. `redemptions` is
    [(steamid, asset_id, tokens_spent, tournament)], `cost_pence(tokens)` the
    exact GBP cost in pence (100 tokens = £0.75)."""
    costs = {(sid, aid): (cost_pence(t), BOOK_CURRENCY) for sid, aid, t, _ in redemptions}
    tours = {(sid, aid): tour for sid, aid, _, tour in redemptions}
    conn = db.connect()
    try:
        with conn:
            return _propose(conn, TOKEN, costs, tournaments=tours)
    finally:
        conn.close()


def from_token_names():
    """Every Copy redeemed with Tokens gets its Redemption's exact Token cost
    (the rate paid for that tournament's Tokens, to 4 dp; Q21), per copy
    (platform step 1): a Redemption matched by asset id costs that Copy; one
    "held by name" (its Copy got a new asset id in a Storage Unit) costs one
    of that item's Copies on that account with no recorded cost, earliest
    first, never more than the Redemptions. Every Redemption of one item at
    one rate costs the same, so which Copy takes which changes no figure.
    copy_costs.record's rules apply: never over yours, except to the penny
    (Q22b). -> counts"""
    from portfolio import copy_costs, tokens
    rows = tokens.ledger(details=False)['redemptions']
    found, by_name = {}, {}
    for r in rows:
        if r['cost'] is None:
            continue                              # the rate is unknown: no guess (scenario 40)
        when = time.strftime('%Y-%m-%d', time.gmtime(r['at'] or 0))
        ref = f"Redeemed {when} with {r['tokens']} {r['tournament'] or ''} Tokens".replace('  ', ' ')
        state = r['where']['state']
        if state == 'by_name':
            by_name.setdefault((r['steamid'], r['name']), []).append((r['cost'], ref, r['at']))
        elif state != 'unseen':
            found[(r['steamid'], r['asset_id'])] = (r['cost'], BOOK_CURRENCY, ref, r['at'])
    conn = db.connect()
    try:
        with conn:
            for (sid, name), costs in by_name.items():
                h = conn.execute('SELECT id FROM holdings WHERE steamid=? AND market_hash_name=?', (sid, name)).fetchone()
                if not h:
                    continue
                # the same Copies every run: those with no recorded cost, or this rule's own
                free = [c for c in copy_costs.held_copies(conn, h['id']) if (sid, c['asset_id']) not in found
                        and (c['cost_source'] not in copy_costs.RECORDED
                             or (c['cost_source'] == 'token' and (c['cost_ref'] or '').endswith(BY_NAME)))]
                for c, (cost, ref, at) in zip(free, sorted(costs, key=lambda x: x[2] or 0)):
                    found[(sid, c['asset_id'])] = (cost, BOOK_CURRENCY, ref + BY_NAME, at)
            r = copy_costs.record(conn, 'token', found, dismissed=_dismissed_keys(conn, (TOKEN, TOKEN_NAME)))
    finally:
        conn.close()
    return {'proposed': 0, 'updated': 0, 'set': r['set'], 'beside': r['beside'], 'batch': r['batch']}


def waiting_fx(source=PURCHASE):
    """How many holdings are fully covered but wait for an exchange rate."""
    conn = db.connect()
    try:
        costs = {(r['steamid'], r['asset_id']): market_account.iso_currency(r['paid_currency'])
                 for r in conn.execute('SELECT steamid, asset_id, paid_currency FROM market_purchases '
                                       'WHERE asset_id IS NOT NULL')}
        n = 0
        for keys in _present_assets(conn).values():
            if keys and all(k in costs for k in keys) and any(costs[k] != BOOK_CURRENCY for k in keys) \
                    and any(rate(costs[k]) is None for k in keys if costs[k] != BOOK_CURRENCY):
                n += 1
        return n
    finally:
        conn.close()


def listing(source=None, status='pending'):
    conn = db.connect()
    try:
        q = ('SELECT c.*, h.market_hash_name AS name, h.quantity, h.icon FROM price_corrections c '
             'JOIN holdings h ON h.id=c.holding_id WHERE 1=1')
        args = []
        if source:
            q += ' AND c.source=?'
            args.append(source)
        if status:
            q += ' AND c.status=?'
            args.append(status)
        rows = conn.execute(q + ' ORDER BY c.detected_at DESC, c.id', args).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        d = dict(r)
        d['asset_ids'] = json.loads(d['asset_ids'] or '[]')
        out.append(d)
    return out


def apply(cid, applied_by=None):
    """Apply a waiting proposal (applied_by: 'auto' when a blank or estimated
    cost is filled by itself, portfolio/trade_costs.py; None for your tap)."""
    conn = db.connect()
    try:
        r = conn.execute('SELECT * FROM price_corrections WHERE id=?', (cid,)).fetchone()
        if r and r['status'] == 'withdrawn':
            return {'ok': False, 'withdrawn': True, 'error': f"This proposal was withdrawn: {r['withdrawn_reason']}"}
        if not r or r['status'] != 'pending':
            return {'ok': False, 'error': 'That proposal was not found or is already resolved.'}
        h = conn.execute('SELECT market_hash_name, buy_price, buy_currency, cost_state, quantity FROM holdings '
                         'WHERE id=?', (r['holding_id'],)).fetchone()
        keys = [k[1] for k in _present_assets(conn).get(r['holding_id'], [])]
        why = _stale_reason(h, keys, r)
        now = int(clock.now())
        if why:
            with conn:
                conn.execute("UPDATE price_corrections SET status='withdrawn', withdrawn_reason=?, "
                             "withdrawn_kind='holding', withdrawn_at=? WHERE id=?", (why, now, cid))
            return {'ok': False, 'withdrawn': True, 'error': f'This proposal was withdrawn: {why}'}
        from portfolio import copy_costs
        with conn:
            # per copy (platform step 1): a CSV cost goes on the Copies with no recorded cost
            res = copy_costs.set_holding(conn, r['holding_id'], r['suggested_buy_price'], r['currency'],
                                         source=COPY_SOURCE.get(r['source'], 'typed'), confirm=True,
                                         only_unrecorded=r['source'] == IMPORT, why=f"{r['source']} applied", now=now)
            conn.execute("UPDATE price_corrections SET status='applied', applied_at=?, previous_buy_price=?, "
                         'previous_currency=?, previous_cost_state=?, applied_by=?, copy_batch=? WHERE id=?',
                         (now, h['buy_price'], h['buy_currency'], h['cost_state'], applied_by, res['batch'], cid))
    finally:
        conn.close()
    return {'ok': True, 'skipped': res['skipped']}


def apply_all(source):
    done = failed = 0
    for c in listing(source):
        if apply(c['id'])['ok']:
            done += 1
        else:
            failed += 1
    return {'ok': True, 'applied': done, 'failed': failed}


def dismiss(cid):
    conn = db.connect()
    try:
        with conn:
            n = conn.execute("UPDATE price_corrections SET status='dismissed' WHERE id=? AND status='pending'",
                             (cid,)).rowcount
    finally:
        conn.close()
    return {'ok': n > 0}


def revert(cid):
    """Undo an applied proposal: the holding's previous price comes back, and
    the proposal is dismissed (never re-proposed by itself)."""
    conn = db.connect()
    try:
        r = conn.execute("SELECT * FROM price_corrections WHERE id=? AND status='applied'", (cid,)).fetchone()
        if not r:
            return {'ok': False, 'error': 'Only an applied proposal can be undone.'}
        from portfolio import copy_costs
        with conn:
            if r['copy_batch']:                       # applied per copy: each Copy back
                copy_costs.undo(conn, r['copy_batch'])
            elif r['previous_buy_price'] is None:     # applied to the holding before step 1
                copy_costs.clear_holding(conn, r['holding_id'], why='proposal undone')
            else:
                copy_costs.set_holding(conn, r['holding_id'], r['previous_buy_price'], r['previous_currency'],
                                       source='estimate' if r['previous_cost_state'] == 'estimate' else 'typed',
                                       confirm=True, why='proposal undone')
            if r['previous_cost_state'] == 'blank':
                conn.execute("UPDATE holdings SET cost_state='blank' WHERE id=? AND buy_price IS NULL",
                             (r['holding_id'],))
            conn.execute("UPDATE price_corrections SET status='dismissed' WHERE id=?", (cid,))
    finally:
        conn.close()
    return {'ok': True}
