"""portfolio/copy_guard.py -- one Copy, counted once (owner, 20 Oct 2026:
"make sure my Portfolio has no duplicates, and never will; and an item
Steam shows is picked up by the Portfolio by itself").

What it found on 20 Oct: no Copy counted twice (one asset id is one Copy,
per account; no asset id on two accounts; no float + Pattern twice; every
Storage Unit's count at most what Steam says). One way in remained:

  * Taking an item out of a Storage Unit gives it a new asset id in the
    inventory, where it counts at once, while the stored Copy the last
    Storage Units read saw stays counted until the next read: one item,
    counted twice in between. settle_retrievals() (each refresh) retires the
    stored Copy when it is certainly the same one: the same float and
    Pattern, or Steam's own history saying "Retrieved from Storage Unit"
    for that item when it arrived. Its cost follows it; each one is a
    'retrieved' change with its Undo (in the event's window). A likely one
    without that proof is flagged, never guessed (check()), and the next
    Storage Units read settles it as before.

And one thing Steam showed that the Portfolio did not count: the copies
hidden on 9 Oct as 'baseline' (Phase 7c: in Steam then, not in the 5 Aug
workbook). owner, 20 Oct (Q4 and again here): every copy Steam shows counts.
count_hidden() counts them once (the marketable ones: a medal or a default
weapon has no price), each as an answered "Keep" with Undo; reconcile()
hides nothing any more.

check() feeds the flags (portfolio/flags.py, kind 'copy_twice'), shown in
Settings -> Data checks after every scan. Local data only.
"""
import json

from core import clock, db

HIDDEN_KEY = 'copies.hidden_counted'      # {at, n, ids}: count_hidden() ran (its Undo)
FLOAT_EQ = 1e-12


def _now():
    return int(clock.now())


def _held_sql(alias='a'):
    from portfolio import holdings
    return holdings.HELD.replace('a.', alias + '.')


def _last_reads(conn):
    """{steamid: when its last applied Storage Units read was}"""
    return {r[0]: r[1] for r in conn.execute(
        "SELECT steamid, MAX(at) FROM storage_reads WHERE status='applied' GROUP BY steamid")}


def _same_float(a, b):
    return a is not None and b is not None and abs(a - b) < FLOAT_EQ


def _candidates(conn):
    """New inventory Copies that arrived after their account's last Storage
    Units read while a stored Copy of the same item still counts.
    -> [(new row, [stored rows], arrival evidence)]"""
    last = _last_reads(conn)
    if not last:
        return []
    undone = {(r[0], r[1]) for r in conn.execute(
        "SELECT steamid, asset_id FROM inventory_changes WHERE change='retrieved' AND status='undone'")}
    settled = {(r[0], r[1]) for r in conn.execute(
        'SELECT steamid, storage_retired_by FROM holding_assets WHERE storage_retired_by IS NOT NULL')}
    arrivals = {}
    for r in conn.execute("SELECT steamid, asset_id, evidence FROM inventory_changes WHERE change='arrived' "
                          "AND json_valid(evidence)"):
        arrivals[(r['steamid'], r['asset_id'])] = json.loads(r['evidence'] or '{}')
    out = []
    for n in conn.execute("SELECT a.*, h.market_hash_name AS name FROM holding_assets a JOIN holdings h "
                          "ON h.id=a.holding_id WHERE a.present=1 AND a.in_storage=0 "
                          "AND COALESCE(a.origin, '') != 'workbook' "
                          "AND COALESCE(a.review, '') NOT IN ('baseline', 'dismissed')"):
        key = (n['steamid'], n['asset_id'])
        if n['steamid'] not in last or n['first_seen_at'] <= last[n['steamid']] or key in settled or key in undone:
            continue
        stored = [dict(s) for s in conn.execute(
            'SELECT a.* FROM holding_assets a WHERE a.steamid=? AND a.holding_id=? AND a.in_storage=1 '
            'AND a.storage_retired_by IS NULL AND ' + _held_sql('a') + ' ORDER BY a.asset_id',
            (n['steamid'], n['holding_id']))]
        if stored:
            out.append((dict(n), stored, arrivals.get(key) or {}))
    return out


def _pick(n, stored, ev):
    """The stored Copy the new one certainly is, and why. -> (row, 'float' | 'history') or (None, None)"""
    if n['float'] is not None and n['paint_seed'] is not None:
        for s in stored:
            if _same_float(s['float'], n['float']) and s['paint_seed'] == n['paint_seed']:
                return s, 'float'
    if ev.get('kind') == 'storage_return':
        for s in stored:              # never one whose float or Pattern says it is another Copy
            if (s['float'] is None or n['float'] is None or _same_float(s['float'], n['float'])) and \
                    (s['paint_seed'] is None or n['paint_seed'] is None or s['paint_seed'] == n['paint_seed']):
                return s, 'history'
    return None, None


def settle_retrievals(conn, now=None):
    """Inside the caller's transaction (confirmations.refresh, before the
    recount): each Copy taken out of a Storage Unit replaces its stored Copy.
    -> how many"""
    from portfolio import copy_costs
    now = int(now or _now())
    n_done = 0
    for n, stored, ev in _candidates(conn):
        s, why = _pick(n, stored, ev)
        if s is None:
            continue
        batch = copy_costs.new_batch('retrieved')
        conn.execute('UPDATE holding_assets SET in_storage=0, storage_retired_by=? WHERE steamid=? AND asset_id=?',
                     (n['asset_id'], s['steamid'], s['asset_id']))
        carried = copy_costs.carry(conn, (s['steamid'], s['asset_id']), (n['steamid'], n['asset_id']), batch,
                                   'its stored copy\'s cost (taken out of a Storage Unit)', now)
        kept = None
        if (n['review'] or '') == 'pending':     # it was counted in its unit: it is yours, not "new"
            conn.execute("UPDATE holding_assets SET review='kept' WHERE steamid=? AND asset_id=?",
                         (n['steamid'], n['asset_id']))
            kept = [r[0] for r in conn.execute(
                "SELECT id FROM inventory_changes WHERE steamid=? AND asset_id=? AND change='unregistered' "
                "AND status='open'", (n['steamid'], n['asset_id']))]
            for cid in kept:
                conn.execute("UPDATE inventory_changes SET status='done', decision='keep', decided_at=?, "
                             "evidence=json_set(CASE WHEN json_valid(evidence) THEN evidence ELSE '{}' END, "
                             "'$.source', 'storage_return', '$.auto', 1) WHERE id=?", (now, cid))
        conn.execute("INSERT OR IGNORE INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, "
                     "cls, status, decision, decided_at, evidence) VALUES (?,?,?,?,'retrieved',?,'retrieved','done',"
                     "'retrieved',?,?)",
                     (n['steamid'], n['asset_id'], n['holding_id'], n['name'], now, now,
                      json.dumps({'source': 'storage_return', 'auto': 1, 'by': why, 'stored_asset': s['asset_id'],
                                  'unit': s['storage_unit_id'], 'at': ev.get('at'), 'cost_batch': batch if carried else None,
                                  'kept': kept, 'was_review': n['review']})))
        n_done += 1
    return n_done


def undo(conn, row):
    """A 'retrieved' change taken back (confirmations.undo): the stored Copy
    counts again, the cost goes back, the new one is as it was; it is never
    settled again by itself. -> None or the error"""
    ev = json.loads(row['evidence'] or '{}')
    from portfolio import copy_costs
    if ev.get('cost_batch'):
        copy_costs.undo(conn, ev['cost_batch'])
    conn.execute('UPDATE holding_assets SET in_storage=1, storage_retired_by=NULL WHERE steamid=? AND asset_id=? '
                 'AND storage_retired_by=?', (row['steamid'], ev.get('stored_asset'), row['asset_id']))
    if ev.get('was_review') == 'pending':
        conn.execute("UPDATE holding_assets SET review='pending' WHERE steamid=? AND asset_id=?",
                     (row['steamid'], row['asset_id']))
        for cid in ev.get('kept') or []:
            conn.execute("UPDATE inventory_changes SET status='open', decision=NULL, decided_at=NULL, user_undone=1 "
                         "WHERE id=?", (cid,))
    conn.execute("UPDATE inventory_changes SET status='undone', decided_at=? WHERE id=?", (_now(), row['id']))
    return None


# ── the standing check ───────────────────────────────────────────────────

def check(conn):
    """Copies that may be counted twice, as flags (kind 'copy_twice'). -> [flag]"""
    out = []
    held = _held_sql('a')
    for r in conn.execute(
            'SELECT h.market_hash_name AS name, a.float, a.paint_seed, COUNT(*) AS n, '
            "GROUP_CONCAT(a.steamid || ':' || a.asset_id) AS copies FROM holding_assets a JOIN holdings h "
            'ON h.id=a.holding_id WHERE a.float IS NOT NULL AND a.paint_seed IS NOT NULL AND ' + held +
            ' GROUP BY h.market_hash_name, a.float, a.paint_seed HAVING COUNT(*) > 1'):
        out.append({'kind': 'copy_twice', 'subject': f"twin:{r['name']}:{r['float']}:{r['paint_seed']}",
                    'name': r['name'], 'reason': f"{r['n']} counted copies have the same float ({r['float']:.10f}) and "
                    f"Pattern ({r['paint_seed']}): one item can only be one Copy. Read your Storage Units (Inventory) "
                    "to settle where each one is.", 'detail': {'copies': r['copies'].split(',')}})
    for r in conn.execute(
            'SELECT u.steamid, u.unit_id, u.name, u.item_count, COUNT(a.asset_id) AS n FROM storage_units u '
            'JOIN holding_assets a ON a.steamid=u.steamid AND a.storage_unit_id=u.unit_id AND a.in_storage=1 AND '
            + held + ' GROUP BY u.steamid, u.unit_id HAVING n > u.item_count'):
        out.append({'kind': 'copy_twice', 'subject': f"unit:{r['steamid']}:{r['unit_id']}", 'steamid': r['steamid'],
                    'name': f"Storage Unit {r['name'] or r['unit_id']}",
                    'reason': f"{r['n']} copies are counted in it, but Steam says it holds {r['item_count']}. "
                              'Read your Storage Units again (Inventory).', 'detail': {}})
    for n, stored, ev in _candidates(conn):
        if _pick(n, stored, ev)[0] is not None:
            continue                  # settled at the next refresh
        known = (ev.get('kind') not in (None, 'storage_return') or ev.get('source') in ('market_purchase', 'token_redemption')
                 or n['bought_source'] or n['came_from'])
        if known:
            continue                  # it came from somewhere else (bought, opened, traded...): a second Copy
        out.append({'kind': 'copy_twice', 'subject': f"maybe:{n['steamid']}:{n['asset_id']}", 'steamid': n['steamid'],
                    'holding_id': n['holding_id'], 'name': n['name'],
                    'reason': f"A new copy arrived in your inventory while {len(stored)} stored "
                              f"cop{'y' if len(stored) == 1 else 'ies'} of it still count{'s' if len(stored) == 1 else ''}"
                              ', and nothing says where it came from: if you took it out of a Storage Unit it is '
                              'counted twice until your next Storage Units read (Inventory, beside the account).',
                    'detail': {'asset_id': n['asset_id']}})
    return out


# ── the copies hidden on 9 Oct ───────────────────────────────────────────

def count_hidden(now=None):
    """Once: every marketable Copy hidden as 'baseline' counts, each an
    answered Keep (evidence.source 'hidden_9oct', marked automatic); then
    the recorded costs the per-copy rules can set from what is stored.
    -> {counted, accounts} or None once done"""
    if db.get_setting(HIDDEN_KEY):
        return None
    from portfolio import holdings
    now = int(now or _now())
    conn = db.connect()
    try:
        rows = conn.execute("SELECT a.steamid, a.asset_id, a.holding_id, h.market_hash_name AS name FROM holding_assets a "
                            "JOIN holdings h ON h.id=a.holding_id WHERE a.review='baseline' "
                            "AND (a.present=1 OR a.in_storage=1) AND COALESCE(h.marketable, 1) != 0").fetchall()
        ids = []
        with conn:
            for r in rows:
                conn.execute("UPDATE holding_assets SET review='kept' WHERE steamid=? AND asset_id=?",
                             (r['steamid'], r['asset_id']))
                cur = conn.execute(
                    "INSERT OR IGNORE INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, "
                    "cls, status, decision, decided_at, evidence) VALUES (?,?,?,?,'unregistered',?,'unregistered',"
                    "'done','keep',?,?)", (r['steamid'], r['asset_id'], r['holding_id'], r['name'], now, now,
                                           json.dumps({'source': 'hidden_9oct', 'auto': 1})))
                if cur.lastrowid:
                    ids.append(cur.lastrowid)
            for sid in {r['steamid'] for r in rows}:
                holdings.recount(conn, sid, now)
    finally:
        conn.close()
    db.set_setting(HIDDEN_KEY, json.dumps({'at': now, 'n': len(rows), 'ids': ids}))
    if rows:
        from portfolio import corrections, tokens, venues
        tokens.propose()
        corrections.from_purchases()
        venues.propose()
    return {'counted': len(rows), 'accounts': sorted({r['steamid'] for r in rows})}


def uncount_hidden():
    """count_hidden() taken back whole (each copy hidden again, unless its
    answer was changed since). -> how many"""
    from portfolio import holdings
    b = json.loads(db.get_setting(HIDDEN_KEY) or 'null') or {}
    conn = db.connect()
    n = 0
    try:
        with conn:
            for cid in b.get('ids') or []:
                r = conn.execute("SELECT steamid, asset_id FROM inventory_changes WHERE id=? AND status='done' "
                                 "AND decision='keep'", (cid,)).fetchone()
                if not r:
                    continue
                conn.execute("UPDATE holding_assets SET review='baseline' WHERE steamid=? AND asset_id=? "
                             "AND review='kept'", (r['steamid'], r['asset_id']))
                conn.execute('DELETE FROM inventory_changes WHERE id=?', (cid,))
                n += 1
            for (sid,) in conn.execute('SELECT DISTINCT steamid FROM holdings').fetchall():
                holdings.recount(conn, sid)
    finally:
        conn.close()
    db.set_setting(HIDDEN_KEY, json.dumps({**b, 'undone_at': _now(), 'ids': []}))
    return n


def job():
    return count_hidden()


from core import scheduler  # noqa: E402

scheduler.register('portfolio.count_hidden', 600, job)
