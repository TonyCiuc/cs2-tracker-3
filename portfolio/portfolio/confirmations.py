"""portfolio/confirmations.py -- the grouped one-tap confirmations.

portfolio/history.py records and explains each inventory change; this module
keeps those explanations up to date (refresh), groups what needs an answer,
and applies the answers:

  group        what is in it                         one tap ("Apply all")
  sold         gone, a Market sale explains it       Confirm all (Steam's payout)
  traded       gone, Steam says traded               Confirm all (price optional)
  trade_up     gone, Steam says crafted              Confirm all (leaves at its own cost)
  used         gone, Steam says opened / applied /   Approve all (leaves at its own cost),
               used up (its own tab, slice 9b)       or Deny all (asked again as unexplained)
  unexplained  gone, nothing explains it             one by one (or read your Storage Units)
  no_cost      holdings with no cost and no proposal Use today's price as cost (an estimate)

Full build, Step 8 (19 Oct 2026): the storage guesses are gone. A Market
purchase no read has seen is no longer asked about as "in a Storage Unit"
(never_seen: answered ones keep their Undo), and no group is answered "All in
Storage Units" in one tap: Storage Units are read now (steam/storage_read.py),
and a read settles every copy found in one.

Storage moves that Steam's own history names are not counted by inference
either (owner, 19 Oct): they are information ("Steam's history says 3 copies
went into a Storage Unit since your last read"), and the read settles each
copy where it is. The automatic acknowledgements made before keep their Undo. Everything that touches money waits
for a tap, and a sale is never recorded without a price: Steam's payout, or
the one typed in. Every answer can be undone.

Track2's reference: portfolio/disposals.py (cards, the "never guesses a
price" rule, storage acknowledgements, forget = undo). There, answers write
the workbook; here they are stored on the change row (decision, amount).
"""
import json
import threading
import time

from core import clock, db
from portfolio import history as ph, holdings
from steam import inv_history, market_account

GROUPS = {
    'venue_sold': {'title': 'Sold on a marketplace', 'action': 'sold', 'apply': 'Confirm all',
                   'hint': 'Read from the marketplaces you trade on, matched by asset id: the price, its fee and '
                           'what reached you. Confirm, or answer each one differently.'},
    'sold': {'title': 'Sold on the Steam Market', 'action': 'sold', 'apply': 'Confirm all',
             'hint': "Steam's payout, already net of its fee."},
    'csfloat': {'title': 'Sold on CSFloat?', 'action': 'sold', 'apply': None,
                'hint': "Traded away from an account you marked as trading on CSFloat. CSFloat doesn't publish your "
                        "sales history, so type what it sold for (CSFloat's fee is taken off), or upload a sales CSV. "
                        "Not a CSFloat sale? Answer it as traded.",
                'fee_pct': None},
    'traded': {'title': 'Traded away', 'action': 'traded', 'apply': 'Confirm all',
               'hint': "Steam's history records the trade but never a price: add one if you like."},
    'trade_up': {'title': 'Used in a trade-up', 'action': 'trade_up', 'apply': 'Confirm all',
                 'hint': 'Each input leaves at its own cost (no profit, no loss).'},
    'used': {'title': 'Used items', 'action': 'used', 'apply': 'Approve all', 'deny': 'Deny all',
             'hint': "Steam's history says these were used: a case or capsule opened (and its key), a sticker "
                     'applied, or an item used up. Approve: it leaves at its own cost. Deny: it was not, '
                     'so it is asked again under "Left with no explanation".'},
    'unexplained': {'title': 'Left with no explanation', 'action': 'storage', 'apply': None,
                    'hint': 'Nothing in your Market or inventory history explains these. Read your Storage Units '
                            '(Settings -> Steam accounts): a copy found in one is settled by the read. '
                            'Answer the rest one by one.'},
    'no_cost': {'title': 'No cost yet', 'action': 'estimate', 'apply': "Use today's price as cost",
                'hint': "An estimate, labelled as one. Or set a price, or leave it blank."},
    # Phase 7c: holdings.reconcile() asks about a Steam copy the 5 Aug workbook does not cover
    'unregistered': {'title': 'Not in your 5 Aug workbook', 'action': 'keep', 'apply': 'Keep all',
                     'hint': 'New in your Steam inventory, and not in your 5 Aug workbook (or more copies than it '
                             'lists). Not counted until you keep it. Not mine: it stays out of your Portfolio.'},
}
ORDER = ('unregistered', 'venue_sold', 'sold', 'csfloat', 'traded', 'trade_up', 'used',
         'unexplained', 'no_cost')
ACTIONS = ('sold', 'traded', 'trade_up', 'used', 'not_used', 'storage', 'ignore', 'keep', 'not_mine')
REVIEW_ANSWERS = {'keep': 'kept', 'not_mine': 'dismissed'}     # Phase 7c: holding_assets.review


def _now():
    return int(clock.now())


def _price(v):
    if v in (None, ''):
        return None, None
    try:
        p = round(float(v), 2)
    except (TypeError, ValueError):
        return None, 'The price must be a number.'
    if p < 0:
        return None, 'The price cannot be negative.'
    return p, None


# ── refresh: classify, auto-acknowledge storage, find never-seen ─────────

def _sales(conn, exclude):
    return [{'steamid': r['steamid'], 'name': r['market_hash_name'], 'sold_ts': r['sold_ts'],
             'received_amount': r['received_amount'],
             'received_currency': market_account.iso_currency(r['received_currency']),
             'purchaseid': r['purchaseid']}
            for r in conn.execute('SELECT * FROM market_sales') if r['purchaseid'] not in exclude]


REFRESH_EVERY_S = 30
_refresh_lock = threading.RLock()
_refreshed_at = [0.0]
_ever = [False]


def stale():
    """Something changed: the next page read refreshes again."""
    _refreshed_at[0] = 0.0


def refreshed(max_age=REFRESH_EVERY_S):
    """For page reads: refresh() at most every max_age seconds, one thread at
    a time, instead of every page writing the same rows and locking the
    others out ('database is locked'). While another thread is refreshing, a
    page reads what is stored (at most max_age old) rather than queueing;
    only the first read after a start waits for it."""
    if time.time() - _refreshed_at[0] < max_age:
        return
    if not _refresh_lock.acquire(blocking=not _ever[0]):
        return
    try:
        if time.time() - _refreshed_at[0] < max_age:
            return
        refresh()
        _refreshed_at[0] = time.time()
        _ever[0] = True
    finally:
        _refresh_lock.release()


def refresh():
    """_refresh_now(), one thread at a time (the inventory job and pages)."""
    with _refresh_lock:
        _refresh_now()


def _refresh_now():
    """Re-explain every undecided change from the evidence stored so far.
    Local data only; nothing is sent."""
    from portfolio import venues
    now = _now()
    venues.match()                    # v1.2 step 6: marketplace trades, by asset id
    vsales = venues.sales()
    events = inv_history.events()
    conn = db.connect()
    try:
        with conn:
            used = set()
            for r in conn.execute("SELECT evidence FROM inventory_changes WHERE status='done' AND decision='sold'"):
                ev = json.loads(r['evidence'] or '{}')
                if ev.get('purchaseid'):
                    used.add(ev['purchaseid'])
            sales = _sales(conn, used)
            gone = [dict(r) for r in conn.execute(
                "SELECT * FROM inventory_changes WHERE change='gone' AND status='open'")]
            for row in [g for g in gone if (g['steamid'], g['asset_id']) in vsales]:
                conn.execute("UPDATE inventory_changes SET cls='venue_sold', evidence=? WHERE id=?",
                             (json.dumps(_venue_evidence(vsales[(row['steamid'], row['asset_id'])])), row['id']))
                gone.remove(row)
            for cid, res in ph.classify_departures(gone, sales, _unused(conn, events)).items():
                row = next(g for g in gone if g['id'] == cid)
                if row['user_denied'] and res['cls'] == row['user_denied']:
                    res = {'cls': 'unexplained', 'evidence': {**res['evidence'], 'denied': row['user_denied']}}
                # Full build (owner, 19 Oct): a move into a Storage Unit that Steam's history names is
                # information only, never counted by inference: the copy counts again when a Storage
                # Unit read finds it in its unit (portfolio/storage_apply.py)
                conn.execute('UPDATE inventory_changes SET cls=?, evidence=?, status=? WHERE id=?',
                             (res['cls'], json.dumps(res['evidence']), 'info' if res['cls'] == 'storage' else 'open',
                              cid))
            arrived = [dict(r) for r in conn.execute(
                "SELECT * FROM inventory_changes WHERE change='arrived' AND status IN ('open','info')")]
            bought = {(r['steamid'], r['asset_id']) for r in conn.execute(
                'SELECT steamid, asset_id FROM market_purchases WHERE asset_id IS NOT NULL')}
            tokens = {(r['steamid'], r['asset_id']) for r in conn.execute(
                'SELECT steamid, asset_id FROM token_redemptions')}
            for cid, res in ph.classify_arrivals(arrived, bought, tokens, events).items():
                conn.execute("UPDATE inventory_changes SET cls=?, evidence=?, status='info' WHERE id=?",
                             (res['cls'], json.dumps(res['evidence']), cid))
            # owner, 20 Oct: a Copy taken out of a Storage Unit replaces its stored Copy (never counted twice)
            from portfolio import copy_guard
            copy_guard.settle_retrievals(conn, now)
            # 2 Nov 2026: an item moved to your other account, or given a new asset id, is followed
            # (its cost with it) on proof: Steam's trade history or the same float + Pattern
            from portfolio import moves
            _trade_evidence(conn)
            moves.settle(conn, now)
            # Full build, Step 8: a Market purchase no read has seen is no longer guessed to be
            # in a Storage Unit (Storage Units are read now): the questions still open go.
            # Answered ones stay, with their Undo.
            conn.execute("DELETE FROM inventory_changes WHERE change='never_seen' AND status='open'")
            for sid in {r['steamid'] for r in conn.execute('SELECT DISTINCT steamid FROM holdings')}:
                holdings.recount(conn, sid, now)
    finally:
        conn.close()
    from portfolio import corrections, tradeups, unboxings
    tradeups.propose()
    unboxings.propose()
    corrections.withdraw_stale()      # v1.1.1: gone / changed holdings, kept with a reason
    from portfolio import auto_answers
    auto_answers.apply_open()          # the Changes rework: while on, a new question is answered by its rule


def _venue_evidence(t):
    from marketplaces import registry
    fee = t['fee'] or 0.0
    return {'source': 'venue', 'venue': t['source'], 'venue_title': registry.title(t['source']),
            'price': t['price'], 'fee': t['fee'], 'net': round(t['price'] - fee, 2), 'currency': t['currency'],
            'at': t['at'], 'trade_id': t['raw_id'], 'inferred': t['inferred'], 'matched_by': 'asset id'}


def _unused(conn, events):
    """The history events with the departing items that answered (or
    automatically acknowledged) copies already account for taken out, so one
    listed item never explains two copies across refreshes."""
    used = {}
    for r in conn.execute("SELECT steamid, name, evidence FROM inventory_changes WHERE change='gone' "
                          "AND status IN ('auto','done','info')"):
        ev = json.loads(r['evidence'] or '{}')
        if ev.get('source') == 'inventory_history':
            k = (r['steamid'], ev.get('at'), ev.get('kind'), r['name'])
            used[k] = used.get(k, 0) + 1
    out = []
    for e in events:
        names = list(e['items_out'])
        for n in set(names):
            for _ in range(used.get((e['steamid'], e['event_ts'], e['kind'], n), 0)):
                if n in names:
                    names.remove(n)
        out.append({**e, 'items_out': names})
    return out


def _unretrieve(conn, row, ev):
    """Undo of an automatic retrieval (Phase 7: a copy Steam's history said was
    taken out of a Storage Unit stood for a stored one; no longer made since
    the full build, but the ones made before keep their Undo): everything it
    moved goes back."""
    sid, aid = row['steamid'], row['asset_id']
    if ev.get('stands_for'):
        conn.execute('UPDATE holding_assets SET in_storage=1, storage_retired_by=NULL WHERE steamid=? AND asset_id=? '
                     'AND storage_retired_by=?', (sid, ev['stands_for'], aid))
    if ev.get('relinked'):
        conn.execute('UPDATE holding_assets SET storage_retired_by=? WHERE steamid=? AND asset_id=?',
                     (ev['stands_for'], *ev['relinked']))
    if ev.get('freed'):
        conn.execute('UPDATE holding_assets SET in_storage=0, storage_retired_by=? WHERE steamid=? AND asset_id=?',
                     (aid, *ev['freed']))
    if 'review_was' in ev:
        conn.execute('UPDATE holding_assets SET review=? WHERE steamid=? AND asset_id=?', (ev['review_was'], sid, aid))
        if ev['review_was'] == 'pending':
            conn.execute("INSERT OR IGNORE INTO inventory_changes (steamid, asset_id, holding_id, name, change, "
                         "noticed_at, cls, status) VALUES (?,?,?,?,'unregistered',?,'unregistered','open')",
                         (sid, aid, row['holding_id'], row['name'], _now()))
    for k in ('stands_for', 'relinked', 'freed', 'review_was'):
        ev.pop(k, None)


def _store(conn, row, on):
    """Put a copy in (or take it out of) a Storage Unit: it stays held."""
    if row['change'] == 'never_seen':
        if on:
            hid = _holding_for(conn, row['steamid'], row['name'])
            conn.execute("INSERT OR IGNORE INTO holding_assets (steamid, asset_id, holding_id, present, in_storage, "
                         "origin, first_seen_at, last_seen_at) VALUES (?,?,?,0,1,'never_seen',?,?)",
                         (row['steamid'], row['asset_id'], hid, _now(), _now()))
        else:
            conn.execute("DELETE FROM holding_assets WHERE steamid=? AND asset_id=? AND origin='never_seen' "
                         'AND present=0', (row['steamid'], row['asset_id']))
    else:
        conn.execute('UPDATE holding_assets SET in_storage=? WHERE steamid=? AND asset_id=?',
                     (1 if on else 0, row['steamid'], row['asset_id']))


def _holding_for(conn, steamid, name):
    return holdings.holding_for(conn, steamid, name, _now())


# ── answers ──────────────────────────────────────────────────────────────

def act(cid, action, price=None, venue=None):
    """Answer one change. -> {ok} or {ok: False, error}. venue='csfloat'
    (step 7): a sale on CSFloat at the typed (or CSV-proposed) price; CSFloat's
    fee (marketplaces/fees.py) is taken off and kept with the answer."""
    if venue not in (None, '', 'csfloat'):
        return {'ok': False, 'error': f'Unknown marketplace: {venue!r}'}
    if action not in ACTIONS:
        return {'ok': False, 'error': f'Unknown action: {action!r}'}
    p, err = _price(price)
    if err:
        return {'ok': False, 'error': err}
    conn = db.connect()
    try:
        row = conn.execute(_OPEN_ROW + ' AND id=?', (cid,)).fetchone()
        if not row:
            return {'ok': False, 'error': 'That change was not found or is already answered.'}
        row = dict(row)
        with conn:
            err = _answer(conn, row, action, p, venue)
            if not err and action != 'not_used':
                holdings.recount(conn, row['steamid'])
    finally:
        conn.close()
    return {'ok': False, 'error': err} if err else {'ok': True}


_OPEN_ROW = ("SELECT * FROM inventory_changes WHERE change IN ('gone','never_seen','unregistered') "
             "AND status IN ('open','auto')")


def _answer(conn, row, action, p, venue):
    """The writes for one answer, inside the caller's transaction (the caller
    recounts the holdings). Every refusal comes before any write.
    -> None, or the error."""
    if (row['change'] == 'unregistered') != (action in REVIEW_ANSWERS):
        return ('Answer Keep or Not mine.' if row['change'] == 'unregistered'
                else 'Keep / Not mine is only for a copy that is not in your workbook.')
    if action in REVIEW_ANSWERS:                      # Phase 7c
        conn.execute('UPDATE holding_assets SET review=? WHERE steamid=? AND asset_id=?',
                     (REVIEW_ANSWERS[action], row['steamid'], row['asset_id']))
        conn.execute("UPDATE inventory_changes SET status='done', decision=?, decided_at=? WHERE id=?",
                     (action, _now(), row['id']))
        return None
    ev = json.loads(row['evidence'] or '{}')
    currency = 'GBP'
    amount = None
    if action == 'sold':
        if p is None and ev.get('source') == 'market_sale':
            p, currency = ev.get('payout'), ev.get('currency') or 'GBP'
        if p is None and ev.get('source') == 'venue':
            p, currency = ev.get('net'), ev.get('currency') or 'GBP'
        elif venue == 'csfloat':
            if p is None and ev.get('proposal'):
                p, currency = ev['proposal']['price'], ev['proposal'].get('currency') or 'GBP'
            if p is None:
                return 'Type what it sold for on CSFloat: a sale is never recorded without a price.'
            from marketplaces import fees
            pr = fees.proceeds('csfloat', p, currency)
            if not pr:
                return 'The price must be more than zero.'
            ev = {**ev, 'sold_on': 'csfloat', 'price': pr['gross'], 'fee': pr['fees'][0]['amount'],
                  'fee_pct': pr['pct']}
            row['evidence'] = json.dumps(ev)
            p = pr['net']
        if p is None:
            return 'Enter what you sold it for: a sale is never recorded without a price.'
        amount = p
    elif action == 'traded':
        amount = p
    elif action == 'not_used':
        if row['change'] != 'gone' or row['cls'] != 'used':
            return 'Only a used item can be denied.'
        conn.execute("UPDATE inventory_changes SET cls='unexplained', user_denied=? WHERE id=?",
                     (row['cls'], row['id']))
        return None
    elif action in ('trade_up', 'used'):
        # it leaves at its own cost: the Copy's (platform step 1), else the holding's average
        c = conn.execute('SELECT cost, cost_currency FROM holding_assets WHERE steamid=? AND asset_id=?',
                         (row['steamid'], row['asset_id'])).fetchone()
        h = conn.execute('SELECT buy_price, buy_currency FROM holdings WHERE id=?', (row['holding_id'],)).fetchone()
        if c and c['cost'] is not None:
            amount, currency = c['cost'], c['cost_currency'] or 'GBP'
        else:
            amount = h['buy_price'] if h else None
            currency = (h['buy_currency'] if h else None) or 'GBP'
    if row['status'] == 'auto' and action != 'storage':
        _store(conn, row, False)
    if action == 'storage' and row['status'] != 'auto':
        _store(conn, row, True)
    conn.execute("UPDATE inventory_changes SET status='done', decision=?, amount=?, currency=?, decided_at=?, "
                 'evidence=? WHERE id=?', (action, amount, currency if amount is not None else None, _now(),
                                           row['evidence'], row['id']))
    return None


# Phase 6a: many copies answered with one tap ("In storage (all 14)"), in one
# transaction with one recount per account, instead of one connection and
# one recount per copy. Only answers that need no typed price: a sale only
# when the copy carries Steam's or a marketplace's payout.
MANY_ACTIONS = ('storage', 'ignore', 'used', 'not_used', 'trade_up', 'sold', 'keep', 'not_mine', 'traded')   # traded: no price
MANY_MAX = 1000


def act_many(ids, action):
    """Answer up to MANY_MAX changes the same way. -> {ok, applied, skipped,
    errors: {id: error}} or {ok: False, error}. An id that is unknown or
    already answered is skipped, not an error for the others."""
    if action not in MANY_ACTIONS:
        return {'ok': False, 'error': f'Not an answer for many at once: {action!r}'}
    try:
        ids = list(dict.fromkeys(int(i) for i in ids))
    except (TypeError, ValueError):
        return {'ok': False, 'error': 'The change ids must be numbers.'}
    if not ids:
        return {'ok': False, 'error': 'No change ids.'}
    if len(ids) > MANY_MAX:
        return {'ok': False, 'error': f'At most {MANY_MAX} at once.'}
    return _act_many(ids, action)


def _act_many(ids, action):
    applied = skipped = 0
    errors = {}
    conn = db.connect()
    try:
        rows = {}
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            for r in conn.execute(_OPEN_ROW + f" AND id IN ({','.join('?' * len(part))})", part):
                rows[r['id']] = dict(r)
        sids = set()
        with conn:
            for cid in ids:
                row = rows.get(cid)
                err = _answer(conn, row, action, None, None) if row else 'not found or already answered'
                if err:
                    skipped += 1
                    if len(errors) < 20:
                        errors[cid] = err
                    continue
                applied += 1
                sids.add(row['steamid'])
            if action != 'not_used':
                for sid in sids:
                    holdings.recount(conn, sid)
    finally:
        conn.close()
    return {'ok': True, 'applied': applied, 'skipped': skipped, 'errors': errors}


def undo(cid):
    """Take an answer back (an automatic Storage acknowledgement too): the
    change is asked again, and never re-acknowledged by itself."""
    conn = db.connect()
    try:
        row = conn.execute("SELECT * FROM inventory_changes WHERE id=? AND (status IN ('done','auto') OR "
                           "(status='open' AND user_denied IS NOT NULL))", (cid,)).fetchone()
        if not row:
            return {'ok': False, 'error': 'Only an answered change can be undone.'}
        row = dict(row)
        if row['change'] == 'inventory_add':           # Phase I: added from the Inventory tab
            from portfolio import inventory_add
            with conn:
                err = inventory_add.undo(conn, row)
            return {'ok': False, 'error': err} if err else {'ok': True}
        if row['change'] == 'retrieved':               # owner, 20 Oct: the stored Copy counts again
            from portfolio import copy_guard
            with conn:
                err = copy_guard.undo(conn, row)
                for sid in {row['steamid']}:
                    holdings.recount(conn, sid)
            return {'ok': False, 'error': err} if err else {'ok': True}
        if row['change'] == 'storage_read':            # full build: a Storage Units read, all of it
            from portfolio import storage_apply
            with conn:
                err = storage_apply.undo(conn, row)
            return {'ok': False, 'error': err} if err else {'ok': True}
        if row['decision'] == 'not_found' or (row['decision'] == 'storage' and
                                              'storage_read' in json.loads(row['evidence'] or '{}')):
            return {'ok': False, 'error': 'A Storage Units read settled this. Undo that read instead '
                                          '(Historic Purchases → Timeline: its event).'}
        if row['status'] == 'open':                    # a "not used" answer: back to its class
            with conn:
                conn.execute('UPDATE inventory_changes SET cls=user_denied, user_denied=NULL WHERE id=?', (cid,))
            return {'ok': True}
        ev = json.loads(row['evidence'] or '{}')
        for k in ('sold_on', 'price', 'fee', 'fee_pct') if ev.get('sold_on') else ():
            ev.pop(k, None)                            # step 7: a CSFloat answer is taken back whole
        ev.pop('auto', None)                           # platform step 4: the next answer is yours
        with conn:
            conn.execute('UPDATE inventory_changes SET evidence=? WHERE id=?', (json.dumps(ev), cid))
            if row['decision'] == 'storage':
                _store(conn, row, False)
            if row['decision'] == 'from_storage':     # Phase 7: the stored copy counts again
                _unretrieve(conn, row, ev)
            if row['change'] == 'unregistered':       # Phase 7c: asked again
                conn.execute("UPDATE holding_assets SET review='pending' WHERE steamid=? AND asset_id=?",
                             (row['steamid'], row['asset_id']))
            conn.execute('UPDATE inventory_changes SET evidence=? WHERE id=?', (json.dumps(ev), cid))
            conn.execute("UPDATE inventory_changes SET status='open', decision=NULL, amount=NULL, currency=NULL, "
                         'decided_at=NULL, user_undone=1 WHERE id=?', (cid,))
            for sid in {r[0] for r in conn.execute('SELECT DISTINCT steamid FROM holdings')}:
                holdings.recount(conn, sid)        # Phase 7c: a match can move between accounts
    finally:
        conn.close()
    return {'ok': True}


def _in_group(key, rows):
    if key == 'unregistered':
        return [r for r in rows if r['change'] == 'unregistered' and r['status'] == 'open']
    if key in ('csfloat', 'traded'):
        # step 7: a copy traded away from an account that trades on CSFloat is
        # asked as "Sold on CSFloat?" instead of "Traded away"
        from portfolio import venues
        on = {sid for sid in {r['steamid'] for r in rows} if venues.trades_on('csfloat', sid)}
        return [r for r in rows if r['change'] == 'gone' and r['status'] == 'open' and r['cls'] == 'traded'
                and (r['steamid'] in on) == (key == 'csfloat')]
    return [r for r in rows if r['change'] == 'gone' and r['status'] == 'open' and r['cls'] == key]


def apply_all(key, steamid=None, deny=False):
    """One tap for a whole group: its default answer, or (deny=True, the
    groups that offer it) the denial."""
    if key not in GROUPS:
        return {'ok': False, 'error': f'Unknown group: {key!r}'}
    if not GROUPS[key]['apply']:
        return {'ok': False, 'error': 'Each sale here needs its own price: answer them one by one, or upload a sales CSV.'
                if key == 'csfloat' else 'Answer these one by one, or read your Storage Units: a copy found in one '
                                         'is settled by the read.'}
    if deny and not GROUPS[key].get('deny'):
        return {'ok': False, 'error': 'This group has no "deny all".'}
    applied = skipped = 0
    if key == 'no_cost':
        for it in _no_cost(steamid):
            if cost(it['holding_id'], 'estimate')['ok']:
                applied += 1
            else:
                skipped += 1
        return {'ok': True, 'applied': applied, 'skipped': skipped}
    ids = [r['id'] for r in _in_group(key, ph.changes(steamid))]
    if not ids:
        return {'ok': True, 'applied': 0, 'skipped': 0}
    r = _act_many(ids, 'not_used' if deny else GROUPS[key]['action'])
    return {'ok': True, 'applied': r['applied'], 'skipped': r['skipped']}


# ── costs for holdings that have none ────────────────────────────────────

def cost(holding_id, action, price=None, confirm=False):
    """'estimate' (today's price, labelled an estimate, on every Copy with no
    cost), 'set' (a price you type, on every counted Copy: asked first when
    any has a recorded cost unless confirm, Q27c), or 'blank' (leave it
    without a cost, and stop asking). Per copy since platform step 1
    (portfolio/copy_costs.py)."""
    from portfolio import copy_costs, pricing
    conn = db.connect()
    try:
        h = conn.execute('SELECT * FROM holdings WHERE id=?', (holding_id,)).fetchone()
        if not h:
            return {'ok': False, 'error': 'That holding was not found.'}
        if action == 'estimate':
            if h['buy_price'] is not None:
                return {'ok': False, 'error': 'It already has a cost.'}
            v = pricing.value_of([h['market_hash_name']]).get(h['market_hash_name'])
            if not v:
                return {'ok': False, 'error': 'No price yet to estimate from.'}
            with conn:
                copy_costs.set_estimates(conn, {(c['steamid'], c['asset_id']): (v['price'], v['currency'])
                                                for c in copy_costs.held_copies(conn, holding_id)})
                conn.execute('UPDATE holdings SET buy_price=?, buy_currency=?, cost_state=?, updated_at=? '
                             'WHERE id=? AND quantity=0', (v['price'], v['currency'], 'estimate', _now(), holding_id))
        elif action == 'set':
            p, err = _price(price)
            if err or p is None:
                return {'ok': False, 'error': err or 'Enter a price.'}
            with conn:
                r = copy_costs.set_holding(conn, holding_id, p, pricing.currency(), 'typed', confirm=bool(confirm))
            if not r['ok']:
                return r
        elif action == 'blank':
            with conn:
                conn.execute("UPDATE holdings SET cost_state='blank', updated_at=? WHERE id=?", (_now(), holding_id))
        else:
            return {'ok': False, 'error': f'Unknown action: {action!r}'}
    finally:
        conn.close()
    return {'ok': True}


def undo_cost(holding_id):
    from portfolio import copy_costs
    conn = db.connect()
    try:
        h = conn.execute('SELECT cost_state FROM holdings WHERE id=?', (holding_id,)).fetchone()
        if not h or h['cost_state'] not in ('estimate', 'blank'):
            return {'ok': False, 'error': 'Only an estimate or a "leave blank" can be undone here.'}
        with conn:
            if h['cost_state'] == 'estimate':
                copy_costs.clear_estimates(conn, holding_id)
                conn.execute("UPDATE holdings SET buy_price=NULL, buy_currency=NULL, cost_state=NULL WHERE id=? "
                             "AND quantity=0", (holding_id,))
            else:
                conn.execute('UPDATE holdings SET cost_state=NULL WHERE id=?', (holding_id,))
    finally:
        conn.close()
    return {'ok': True}


def _no_cost(steamid=None):
    from portfolio import pricing
    conn = db.connect()
    try:
        q = ("SELECT h.* FROM holdings h WHERE h.quantity>0 AND h.buy_price IS NULL AND h.cost_state IS NULL "
             "AND NOT EXISTS (SELECT 1 FROM price_corrections c WHERE c.holding_id=h.id AND c.status='pending')")
        args = []
        if steamid:
            q += ' AND h.steamid=?'
            args.append(steamid)
        rows = [dict(r) for r in conn.execute(q + ' ORDER BY h.market_hash_name', args)]
        arrivals = {}
        for r in conn.execute("SELECT holding_id, evidence FROM inventory_changes WHERE change='arrived' "
                              "AND cls='no_cost' ORDER BY noticed_at"):
            a = arrivals.setdefault(r['holding_id'], {'n': 0, 'evidence': None})
            a['n'] += 1
            a['evidence'] = json.loads(r['evidence'] or 'null')
    finally:
        conn.close()
    vals = pricing.value_of([r['market_hash_name'] for r in rows])
    out = []
    for r in rows:
        a = arrivals.get(r['id']) or {'n': 0, 'evidence': None}
        out.append({'holding_id': r['id'], 'steamid': r['steamid'], 'name': r['market_hash_name'],
                    'icon': r['icon'], 'type': r['type'], 'quantity': r['quantity'],
                    'value': vals.get(r['market_hash_name']), 'arrived': a['n'], 'evidence': a['evidence']})
    return out


# ── the view ─────────────────────────────────────────────────────────────

def _item(r, icons):
    ev = r['evidence'] or {}
    return {'id': r['id'], 'steamid': r['steamid'], 'name': r['name'], 'holding_id': r['holding_id'],
            'asset_id': r['asset_id'],
            'icon': icons.get((r['steamid'], r['name'])), 'change': r['change'], 'cls': r['cls'],
            'status': r['status'], 'decision': r['decision'], 'amount': r['amount'], 'currency': r['currency'],
            'noticed_at': r['noticed_at'], 'last_seen_at': r['last_seen_at'], 'evidence': ev,
            'payout': ev.get('payout'), 'user_undone': bool(r['user_undone']), 'denied': r.get('user_denied')}


def _read_since():
    """{steamid: when its latest applied Storage Unit read was}."""
    conn = db.connect()
    try:
        return {r[0]: r[1] for r in conn.execute(
            "SELECT steamid, MAX(at) FROM storage_reads WHERE status='applied' GROUP BY steamid")}
    finally:
        conn.close()


def _storage_reads(rows):
    """Full build: the Storage Units reads applied (and undone), newest first,
    with their report. Only the newest applied read of an account can be
    undone (storage_apply.undo refuses the others)."""
    out, newest = [], set()
    for r in sorted((r for r in rows if r['change'] == 'storage_read' and r['status'] in ('done', 'undone')),
                    key=lambda r: (r['noticed_at'] or 0, r['id']), reverse=True):
        ev = r['evidence'] or {}
        live = r['status'] == 'done' and r['steamid'] not in newest
        if r['status'] == 'done':
            newest.add(r['steamid'])
        rep = ev.get('report') or {}
        out.append({'id': r['id'], 'steamid': r['steamid'], 'at': r['noticed_at'], 'status': r['status'],
                    'read_id': ev.get('read_id'), 'can_undo': live,
                    'report': {**{k: v for k, v in rep.items() if k != 'new_holdings'},
                               'new_holdings': len(rep.get('new_holdings') or [])}})
    return out[:20]


def storage_reads(steamid):
    """Platform step 2 (the Inventory tab): one account's Storage Units reads,
    as _storage_reads lists them. Reads only."""
    conn = db.connect()
    try:
        rows = [dict(r) for r in conn.execute("SELECT * FROM inventory_changes WHERE change='storage_read' "
                                              'AND steamid=?', (steamid,))]
    finally:
        conn.close()
    for r in rows:
        r['evidence'] = json.loads(r['evidence'] or '{}')
    return _storage_reads(rows)


def view(steamid=None):
    """Everything the Changes screen shows. Reads only."""
    rows = ph.changes(steamid)
    conn = db.connect()
    try:
        icons = {(r['steamid'], r['market_hash_name']): r['icon'] for r in conn.execute(
            'SELECT steamid, market_hash_name, icon FROM holdings')}
    finally:
        conn.close()
    groups = []
    from marketplaces import fees
    from steam import trade_history
    times = trade_history.trade_times()
    for key in ORDER:
        if key == 'no_cost':
            continue                    # platform step 3: in the Portfolio now (/api/no_cost)
        g = GROUPS[key]
        items = [_item(r, icons) for r in _in_group(key, rows)]
        if key == 'csfloat':
            for it in items:
                if it['evidence'] is not None and times.get(_asset(rows, it['id'])):
                    it['evidence'] = {**it['evidence'], 'trade_time': times[_asset(rows, it['id'])]}
        groups.append({'key': key, 'title': g['title'], 'hint': g['hint'], 'apply_label': g['apply'],
                       'deny_label': g.get('deny'),
                       'fee_pct': fees.CSFLOAT_FEE_PCT if key == 'csfloat' else None,
                       'default_action': g['action'], 'count': len(items), 'items': items})
    # the storage moves acknowledged by themselves before the full build: shown with their Undo
    auto = [_item(r, icons) for r in rows if r['status'] == 'auto' and not (r['evidence'] or {}).get('storage_read')]
    hist = [_item(r, icons) for r in rows if r['change'] in ('gone', 'arrived')][:200]
    # what Steam's history says went into or came out of a Storage Unit since each account's last read
    since = _read_since()
    fresh = [r for r in rows if r['status'] == 'info' and (r['noticed_at'] or 0) > since.get(r['steamid'], 0)]
    into = sum(1 for r in fresh if r['change'] == 'gone' and r['cls'] == 'storage')
    out_of = sum(1 for r in fresh if r['change'] == 'arrived' and (r['evidence'] or {}).get('kind') == 'storage_return')
    return {'groups': groups, 'storage': {'into': into, 'out_of': out_of, 'items': auto},
            'history': hist, 'storage_reads': _storage_reads(rows),
            'answered': [_item(r, icons) for r in rows if r['status'] == 'done' and r['change'] != 'storage_read'][:200],
            'accounts': _account_names(), 'flags': _flag_counts(), 'tradeups': _tradeups(), 'origins': _origin_counts(),
            'auto': _auto_status()}


def _auto_status():
    from portfolio import auto_answers
    return auto_answers.status()


def needs(steamid=None):
    """2026-10-14: what waits for you, by kind: the ONE count the Changes
    badges and Home's "Needs you" card read. `total` is the badge as it has
    been since slice 9b (every group except No cost yet, plus trade-up costs
    and Where from? answers waiting); No cost yet is listed but not counted
    (it is ongoing); `checks` (open flags) is never in the total. Reads only:
    nothing is priced.
    -> {total, kinds: [{key, label, count, tab, counted}], checks}"""
    from portfolio import corrections, tradeups
    rows = ph.changes(steamid)
    kinds = []
    for key in ORDER:
        if key == 'no_cost':
            continue
        n = len(_in_group(key, rows))
        if n:
            kinds.append({'key': key, 'label': GROUPS[key]['title'], 'count': n,
                          'tab': 'used' if key == 'used' else 'needs', 'counted': True})
    tu = len(corrections.listing(tradeups.SOURCE))
    if tu:
        kinds.append({'key': 'tradeups', 'label': 'Trade-up costs to apply', 'count': tu, 'tab': 'needs',
                      'counted': True})
    org = _origin_counts().get('waiting') or 0
    if org:
        kinds.append({'key': 'origins', 'label': 'Where from?', 'count': org, 'tab': 'origins', 'counted': True})
    # full build: trade offers, tradable items, Snipes. Listed, not in `total`:
    # the total is the Changes badge, and alerts are answered by the pop-up.
    from portfolio import alerts
    na = alerts.count()
    if na:
        kinds.append({'key': 'alerts', 'label': 'Alerts', 'count': na, 'tab': 'alerts', 'counted': False})
    # platform step 3 (the owner's Q12/Q19): No cost yet lives at the bottom of the Portfolio and is counted
    # nowhere (no badge, no Home line) until you open it
    from portfolio import auto_answers
    if auto_answers.on():              # the Changes rework: nothing waits for an answer; listed, not counted
        kinds = [{**k, 'counted': False} for k in kinds]
    return {'total': sum(k['count'] for k in kinds if k['counted']), 'kinds': kinds,
            'checks': _flag_counts()['open']}


def _trade_evidence(conn):
    """2 Nov 2026: Steam's trade history names the exact asset given and the
    new asset id received, so an open departure or a recorded arrival whose
    asset id is there is explained by that trade, not by name and time
    (evidence source 'trade_history': trade id, when, with whom)."""
    given = {}
    got = {}
    for r in conn.execute('SELECT * FROM steam_trades'):
        rec = {'trade_id': r['tradeid'], 'at': r['time_init'], 'partner': r['partner']}
        if r['direction'] == 'given':
            given[(r['steamid'], r['asset_id'])] = rec
            given.setdefault((None, r['asset_id']), rec)
        elif r['new_asset_id']:
            got[(r['steamid'], r['new_asset_id'])] = rec
            got.setdefault((None, r['new_asset_id']), rec)
    if not given and not got:
        return
    own = {r[0] for r in conn.execute('SELECT steamid FROM accounts')}
    for row in conn.execute("SELECT id, steamid, asset_id, change, cls FROM inventory_changes WHERE "
                            "((change='gone' AND status='open' AND COALESCE(cls, '') NOT IN ('sold', 'venue_sold')) "
                            "OR (change='arrived' AND status IN ('open', 'info'))) AND COALESCE(json_extract("
                            "CASE WHEN json_valid(evidence) THEN evidence END, '$.source'), '') != 'trade_history'"
                            ).fetchall():
        src = given if row['change'] == 'gone' else got
        rec = src.get((row['steamid'], row['asset_id'])) or src.get((None, row['asset_id']))
        if not rec:
            continue
        ev = {'source': 'trade_history', **rec, 'own_account': rec['partner'] in own,
              'matched_by': 'asset id'}
        cls = 'traded' if row['change'] == 'gone' else row['cls']
        conn.execute('UPDATE inventory_changes SET cls=?, evidence=? WHERE id=?', (cls, json.dumps(ev), row['id']))


def _origin_counts():
    from portfolio import origins
    return origins.view()['counts']


def _asset(rows, cid):
    return next((r['asset_id'] for r in rows if r['id'] == cid), None)


def _tradeups():
    from portfolio import corrections, tradeups
    return {'pending': corrections.listing(tradeups.SOURCE),
            'applied': corrections.listing(tradeups.SOURCE, 'applied'),
            'withdrawn': corrections.listing(tradeups.SOURCE, 'withdrawn')}


def _flag_counts():
    from portfolio import flags
    flags.scanned()
    return flags.counts()


def _account_names():
    conn = db.connect()
    try:
        return {r['steamid']: r['account_name'] or r['steamid'] for r in conn.execute(
            'SELECT steamid, account_name FROM accounts')}
    finally:
        conn.close()


def after_inventory(steamid, counts):
    """After an inventory read that changed something: read Steam's own
    inventory history (a few pages, through the polite seam) for the reasons,
    then re-explain. Returns the history read's result, or None."""
    r = None
    if counts.get('changes'):
        r = inv_history.sync_history(steamid)
    refresh()
    return r
