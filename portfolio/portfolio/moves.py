"""portfolio/moves.py -- one item, followed when it changes place (2 Nov 2026,
the trade-detection round of the reliability overhaul).

A Copy is one asset id on one account. When an item moves from one of your
accounts to the other in a trade, or Steam gives it a new asset id, the
Portfolio saw a Copy that left and, later, a new Copy that arrived: the one
that left was answered "left, reason unknown" by itself, the new one counted
with no cost. Found live on 2 Nov: a swap between the owner's two accounts
(1 Nov, 14 items) did exactly that, so their costs were lost.

settle() (run by confirmations.refresh, before the questions are answered by
themselves) pairs a Copy that left with the Copy it became, only on proof:

  trade_history   Steam's own trade history (steam/trade_history.py): the
                  asset given in a trade and the new asset id it got, which
                  is a Copy on one of your accounts;
  float           the same item name with the same exact float (Wear Rating)
                  AND the same Pattern on a Copy that arrived after it left.
                  Two copies never share both, so this is the same item.

Never paired: a Copy that was sold (a sale or a marketplace sale explains it:
a copy bought back later is a new purchase, at its own price), one in a
Storage Unit, one already paired, a pair more than MAX_GAP_S apart, or an
item with no float and no trade record (a case, a sticker: nothing proves
which one it is; it stays a departure and an arrival, as before).

For each pair:
  * the cost follows the item (copy_costs.carry: only into a Copy with no
    cost or an estimate; never over one you gave), in an undoable batch;
  * the Copy that left is marked moved_to (it no longer counts anywhere: it
    is not present), its departure is answered 'moved' (an open one, or one
    answered by itself as 'ignore' / 'traded'; one you answered stays yours);
  * the new Copy counts (a 'pending' one is kept, as it was yours already);
  * one 'moved' change records both ends, why, and what was carried (Undo:
    undo()).
Local data only; nothing is sent.
"""
import json

from core import clock

MAX_GAP_S = 30 * 86400
FLOAT_EQ = 1e-12
SOLD = ('sold', 'venue_sold')


def _own(conn):
    return {r[0] for r in conn.execute("SELECT steamid FROM accounts WHERE status != 'removed'")}


def _copy(conn, sid, aid):
    r = conn.execute('SELECT a.*, h.market_hash_name AS name FROM holding_assets a JOIN holdings h ON '
                     'h.id=a.holding_id WHERE a.steamid=? AND a.asset_id=?', (sid, aid)).fetchone()
    return dict(r) if r else None


def _departure(conn, sid, aid):
    r = conn.execute("SELECT * FROM inventory_changes WHERE steamid=? AND asset_id=? AND change='gone' "
                     "ORDER BY noticed_at DESC, id DESC LIMIT 1", (sid, aid)).fetchone()
    return dict(r) if r else None


def _left(c):
    return c is not None and not c['present'] and not c['in_storage'] and not c['moved_to'] \
        and not c['storage_retired_by'] and (c['origin'] or '') != 'workbook'


def _sold(dep):
    return bool(dep) and (dep['cls'] in SOLD or dep['decision'] == 'sold')


def _taken(conn):
    """New Copies already the end of a move."""
    return {r[0] for r in conn.execute('SELECT moved_to FROM holding_assets WHERE moved_to IS NOT NULL')}


def _arrived_ok(n):
    return n is not None and (n['present'] or n['in_storage']) and (n['review'] or '') not in ('dismissed',)


def pairs(conn):
    """[(left copy, new copy, why, detail)] still to settle, proof first."""
    own, taken = _own(conn), _taken(conn)
    undone = {r[0] for r in conn.execute("SELECT json_extract(evidence, '$.from') FROM inventory_changes "
                                         "WHERE change='moved' AND status='undone' AND json_valid(evidence)")}
    out, used_new, used_old = [], set(), set()

    def take(old, new, why, detail):
        ko, kn = f"{old['steamid']}:{old['asset_id']}", f"{new['steamid']}:{new['asset_id']}"
        if ko in used_old or kn in used_new or kn in taken or ko in undone or ko == kn:
            return
        dep = _departure(conn, old['steamid'], old['asset_id'])
        if _sold(dep):
            return
        used_old.add(ko)
        used_new.add(kn)
        out.append((old, new, why, detail))

    # 1. Steam's trade history: given asset -> its new asset id, on one of your accounts
    rows = conn.execute("SELECT tradeid, asset_id, new_asset_id, time_init, steamid, partner FROM steam_trades "
                        "WHERE direction='given' AND new_asset_id IS NOT NULL ORDER BY time_init, tradeid").fetchall()
    for r in rows:
        olds = [_copy(conn, sid, r['asset_id']) for sid in ([r['steamid']] if r['steamid'] else sorted(own))]
        old = next((c for c in olds if _left(c)), None)
        if old is None:
            continue
        dests = [r['partner']] if r['partner'] in own else sorted(own)
        new = next((c for c in (_copy(conn, sid, r['new_asset_id']) for sid in dests) if _arrived_ok(c)), None)
        if new is None or new['name'] != old['name']:
            continue
        take(old, new, 'trade_history', {'trade_id': r['tradeid'], 'at': r['time_init']})
    # 2. the same exact float and Pattern, arrived after it left
    lefts = [dict(r) for r in conn.execute(
        "SELECT a.*, h.market_hash_name AS name FROM holding_assets a JOIN holdings h ON h.id=a.holding_id "
        "WHERE a.present=0 AND a.in_storage=0 AND a.moved_to IS NULL AND a.storage_retired_by IS NULL "
        "AND COALESCE(a.origin, '') != 'workbook' AND a.float IS NOT NULL AND a.paint_seed IS NOT NULL")]
    by_name = {}
    for c in lefts:
        by_name.setdefault(c['name'], []).append(c)
    if by_name:
        for n in conn.execute(
                "SELECT a.*, h.market_hash_name AS name FROM holding_assets a JOIN holdings h ON h.id=a.holding_id "
                "WHERE (a.present=1 OR a.in_storage=1) AND a.float IS NOT NULL AND a.paint_seed IS NOT NULL "
                "AND COALESCE(a.origin, '') != 'workbook' AND COALESCE(a.review, '') != 'dismissed' "
                "ORDER BY a.first_seen_at, a.asset_id"):
            n = dict(n)
            if n['steamid'] not in own:
                continue
            for old in by_name.get(n['name'], ()):
                if old['steamid'] not in own or abs(old['float'] - n['float']) >= FLOAT_EQ \
                        or old['paint_seed'] != n['paint_seed']:
                    continue
                if not (old['last_seen_at'] <= n['first_seen_at'] <= old['last_seen_at'] + MAX_GAP_S):
                    continue
                take(old, n, 'float', {'float': n['float'], 'pattern': n['paint_seed']})
                break
    return out


def settle(conn, now=None):
    """Inside the caller's transaction (confirmations.refresh, before the
    recount). -> how many pairs were settled"""
    from portfolio import copy_costs
    now = int(now or clock.now())
    n_done = 0
    for old, new, why, detail in pairs(conn):
        batch = copy_costs.new_batch('moved')
        carried = copy_costs.carry(conn, (old['steamid'], old['asset_id']), (new['steamid'], new['asset_id']), batch,
                                   'the same item before it moved' + (' to your other account'
                                                                      if old['steamid'] != new['steamid'] else ''), now)
        conn.execute('UPDATE holding_assets SET moved_to=? WHERE steamid=? AND asset_id=?',
                     (f"{new['steamid']}:{new['asset_id']}", old['steamid'], old['asset_id']))
        dep = _departure(conn, old['steamid'], old['asset_id'])
        dep_before = None
        if dep and dep['status'] in ('open', 'auto') or (
                dep and dep['status'] == 'done' and not dep['user_undone'] and dep['decision'] in ('ignore', 'traded')
                and json.loads(dep['evidence'] or '{}').get('auto')):
            dep_before = {'status': dep['status'], 'decision': dep['decision'], 'decided_at': dep['decided_at']}
            conn.execute("UPDATE inventory_changes SET status='done', decision='moved', decided_at=?, "
                         "evidence=json_set(CASE WHEN json_valid(evidence) THEN evidence ELSE '{}' END, "
                         "'$.moved_to', ?, '$.moved_by', ?, '$.auto', 1) WHERE id=?",
                         (now, f"{new['steamid']}:{new['asset_id']}", why, dep['id']))
        kept = []
        if (new['review'] or '') == 'pending':           # it was yours already: not "new to your Portfolio"
            conn.execute("UPDATE holding_assets SET review='kept' WHERE steamid=? AND asset_id=?",
                         (new['steamid'], new['asset_id']))
            kept = [r[0] for r in conn.execute(
                "SELECT id FROM inventory_changes WHERE steamid=? AND asset_id=? AND change='unregistered' "
                "AND status='open'", (new['steamid'], new['asset_id']))]
            for cid in kept:
                conn.execute("UPDATE inventory_changes SET status='done', decision='keep', decided_at=?, "
                             "evidence=json_set(CASE WHEN json_valid(evidence) THEN evidence ELSE '{}' END, "
                             "'$.source', 'moved', '$.auto', 1) WHERE id=?", (now, cid))
        conn.execute("INSERT OR IGNORE INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, "
                     "cls, status, decision, decided_at, evidence) VALUES (?,?,?,?,'moved',?,'moved','done','moved',?,?)",
                     (new['steamid'], new['asset_id'], new['holding_id'], new['name'], now, now,
                      json.dumps({'source': why, 'auto': 1, 'from': f"{old['steamid']}:{old['asset_id']}",
                                  'to': f"{new['steamid']}:{new['asset_id']}", **detail,
                                  'cost_batch': batch if carried else None, 'departure': dep['id'] if dep else None,
                                  'departure_before': dep_before, 'kept': kept, 'was_review': new['review']})))
        n_done += 1
    return n_done


def undo(conn, change_id):
    """Take one move back: the cost it carried, the answers it gave, the
    link. Inside the caller's transaction. -> error text or None"""
    from portfolio import copy_costs
    r = conn.execute("SELECT * FROM inventory_changes WHERE id=? AND change='moved' AND status='done'",
                     (change_id,)).fetchone()
    if not r:
        return 'Nothing to take back.'
    ev = json.loads(r['evidence'] or '{}')
    if ev.get('cost_batch'):
        copy_costs.undo(conn, ev['cost_batch'])
    osid, _, oaid = (ev.get('from') or '').partition(':')
    conn.execute('UPDATE holding_assets SET moved_to=NULL WHERE steamid=? AND asset_id=?', (osid, oaid))
    b = ev.get('departure_before')
    if b and ev.get('departure'):
        conn.execute('UPDATE inventory_changes SET status=?, decision=?, decided_at=? WHERE id=?',
                     (b['status'], b['decision'], b['decided_at'], ev['departure']))
    if ev.get('was_review') == 'pending':
        conn.execute("UPDATE holding_assets SET review='pending' WHERE steamid=? AND asset_id=?",
                     (r['steamid'], r['asset_id']))
        for cid in ev.get('kept') or []:
            conn.execute("UPDATE inventory_changes SET status='open', decision=NULL, decided_at=NULL WHERE id=?",
                         (cid,))
    conn.execute("UPDATE inventory_changes SET status='undone', user_undone=1 WHERE id=?", (change_id,))
    return None
