"""portfolio/storage_apply.py -- what a Storage Units read does to the
Portfolio (full build, Steps 2-3, 19 Oct 2026).

steam/storage_read.py runs the helper and keeps its raw reply. Here:

  name_read(res)      every copy named (steam/item_schema.py), per unit;
  self_test(...)      every main-inventory copy: the same asset id in the GC
                      and in Steam's web inventory, and the same name. One
                      difference blocks the apply;
  apply(...)          one account, one complete read, in one transaction,
                      every write recorded for Undo (dry_run=True: the same
                      writes, rolled back, to say "before -> after");
  undo(conn, row)     through confirmations.undo (the read is one answered
                      change, change='storage_read'), newest read first.

The rules (owner, 19 Oct 2026; final after the Step 2 preview):
  * a copy the read finds is counted where it is: in its Storage Unit
    (in_storage=1, storage_unit_id, the GC's float and pattern where the row
    has none; a typed pattern is never overwritten). A row the Portfolio had
    for that asset id is moved there; a new one is inserted
    (origin='storage_read', review='kept');
  * every stored copy the Portfolio only recorded (the 5 Aug workbook's
    stand-ins, "These are in my Storage Units" answers, storage moves read off
    Steam's history) stops being counted on that account: per item, each one
    a real copy takes the place of (storage_retired_by = its asset id), the
    rest marked with the read ('read:<id>');
  * a copy an earlier read found that this one doesn't: retrieved when a new
    copy of the item arrived in the main inventory since (it is counted
    instead), else no longer counted;
  * a real copy that takes a recorded copy's place (or a copy taken out of a
    unit) takes its cost (copy_costs.carry; platform step 1, 20 Oct 2026);
    any other new copy, of an item held or not, gets today's price as an
    estimate (trade_costs.read_estimates sets it later when there is no
    price yet), which a recorded cost then replaces.
"""
import json

from core import clock, db
from portfolio import holdings
from steam.item_schema import CASKET                 # a Storage Unit's definition index

ORIGIN = 'storage_read'
CHANGE = 'storage_read'


def _now():
    return int(clock.now())


# ── naming and the self-test ─────────────────────────────────────────────

def name_read(res):
    """-> {table_error, units: [{unit_id, name, item_count, loaded, copies:
    [{asset_id, name, why, float, paint_seed, def_index, paint_index,
    tradable_after}]}], inventory: [same, main inventory], unknown: [why]}"""
    from steam import item_schema
    every = list(res.get('inventory') or [])
    for u in res.get('units') or []:
        every += u.get('items') or []
    table, err = item_schema.ensure_for(every)

    def one(it):
        n, why = item_schema.name(it, table) if table else (None, 'no name table')
        return {'asset_id': str(it.get('id')), 'name': n, 'why': why, 'float': it.get('paint_wear'),
                'paint_seed': it.get('paint_seed'), 'def_index': it.get('def_index'),
                'paint_index': it.get('paint_index'), 'tradable_after': it.get('tradable_after'),
                'casket_count': it.get('casket_contained_item_count'),
                'outside': item_schema.outside_steam(it), 'owner_only': item_schema.owner_only(it),
                'applied': item_schema.applied(it, table) if table else None}     # platform step 2
    units = [{'unit_id': u['unit_id'], 'name': u.get('name'), 'item_count': u.get('item_count'),
              'loaded': u.get('loaded'), 'error': u.get('error'),
              'copies': [one(it) for it in u.get('items') or []]} for u in res.get('units') or []]
    inv = [one(it) for it in res.get('inventory') or []]
    unknown = sorted({c['why'] for u in units for c in u['copies'] if c['name'] is None and c['why']})
    return {'table_error': err, 'units': units, 'inventory': inv, 'unknown': unknown}


def self_test(gc_inventory, web):
    """gc_inventory: name_read()'s `inventory`; web: steam/inventory.
    steam_inventory()'s reply. -> {ok, matched, mismatched, unnamed, only_gc,
    only_web, skipped, reason}

    Left out of the comparison (counted in `skipped`): the Storage Units
    themselves, GC items that aren't Steam items at all (item_schema.
    outside_steam), and, when the web read wasn't signed in, what a public
    read hides from everyone but the owner: items on a trade hold and active
    terminals (item_schema.owner_only). One that IS on the list is compared."""
    out = {'ok': False, 'matched': 0, 'mismatched': [], 'unnamed': [], 'only_gc': [], 'only_web': [],
           'skipped': {'units': 0, 'outside_steam': 0, 'held_hidden': 0}, 'reason': None}
    if not web or web.get('error'):
        out['reason'] = 'Steam\'s web inventory could not be read: ' + str((web or {}).get('message') or 'no reply')
        return out
    if web.get('incomplete'):
        out['reason'] = "Steam's web inventory came back incomplete, so the names can't all be checked."
        return out
    steam = {str(it.get('asset_id')): it.get('market_hash_name') for it in web.get('items') or []}
    gc = {c['asset_id']: c for c in gc_inventory}
    now = clock.now()
    for aid, c in gc.items():
        w = steam.get(aid)
        if w is None and c.get('def_index') == CASKET:
            out['skipped']['units'] += 1
        elif w is None and c.get('outside'):
            out['skipped']['outside_steam'] += 1
        elif w is None and not web.get('signed_in') and ((c.get('tradable_after') or 0) > now or c.get('owner_only')):
            out['skipped']['held_hidden'] += 1
        elif w is None:
            out['only_gc'].append({'asset_id': aid, 'name': c['name'], 'why': c['why']})
        elif c['name'] is None:
            out['unnamed'].append({'asset_id': aid, 'steam': w, 'why': c['why']})
        elif c['name'] != w:
            out['mismatched'].append({'asset_id': aid, 'ours': c['name'], 'steam': w})
        else:
            out['matched'] += 1
    out['only_web'] = [{'asset_id': a, 'steam': n} for a, n in steam.items() if a not in gc]
    bad = len(out['mismatched']) + len(out['unnamed']) + len(out['only_gc']) + len(out['only_web'])
    out['ok'] = bad == 0 and out['matched'] > 0
    if not out['ok']:
        compared = len(gc) - sum(out['skipped'].values())
        first = ([f"{x['ours']} here, {x['steam']} on Steam" for x in out['mismatched']]
                 + [f"{x['steam']} on Steam, not named here ({x['why']})" for x in out['unnamed']]
                 + [f"{x['name'] or x['why']} not on Steam's list" for x in out['only_gc']]
                 + [f"{x['steam']} only on Steam's list" for x in out['only_web']])[:1]
        out['reason'] = (f"{bad} main-inventory {'copy doesn' if bad == 1 else 'copies don'}'t match Steam's own list "
                         f"({compared} read from the Game Coordinator, {len(steam)} on Steam)"
                         + (f"; first: {first[0]}" if first else '')
                         if bad else 'there is nothing in the main inventory to check the names against')
    return out


# ── the apply ────────────────────────────────────────────────────────────

def _stored_real(named):
    """Every copy in a unit with a name: {asset_id: copy (+ unit_id)}."""
    out = {}
    for u in named['units']:
        for c in u['copies']:
            if c['name'] and not c.get('outside'):
                out[c['asset_id']] = {**c, 'unit_id': u['unit_id']}
    return out


def _applied(c):
    return json.dumps(c['applied'], sort_keys=True) if c.get('applied') else None


def _cols(conn, steamid, aid):
    r = conn.execute('SELECT * FROM holding_assets WHERE steamid=? AND asset_id=?', (steamid, aid)).fetchone()
    return dict(r) if r else None


def _figures(conn, steamid):
    """Copies counted per item and in Storage Units, for "before -> after"."""
    per = {}
    for r in conn.execute('SELECT h.market_hash_name AS name, COUNT(*) AS n, SUM(a.in_storage) AS s '
                          'FROM holding_assets a JOIN holdings h ON h.id=a.holding_id '
                          'WHERE a.steamid=? AND ' + holdings.HELD + ' GROUP BY h.market_hash_name', (steamid,)):
        per[r['name']] = {'copies': r['n'], 'stored': r['s'] or 0}
    return per


def _price_now(name):
    from portfolio import trade_costs
    p = trade_costs.price_today([name]).get(name)      # Skinport's, else its best place to sell
    return (p, 'GBP') if p is not None else (None, None)


def apply(steamid, read_id, named, dry_run=False, price_now=None):
    """Count one complete read for one account. -> the report:
    {before, after, items: [{name, recorded, real, added, retired}], added,
    moved, retired, retrieved, gone, new_holdings, not_counted_answers,
    unrecognised, change_id?}"""
    price_now = price_now or _price_now
    now = _now()
    real = _stored_real(named)
    from portfolio import copy_costs
    batch = copy_costs.new_batch(f'storage_read:{read_id}')
    undo = {'inserted': [], 'updated': [], 'holdings_made': [], 'costs': [], 'changes': [], 'questions': [],
            'cost_batch': batch}
    rep = {'added': 0, 'moved': 0, 'renamed': 0, 'retired': 0, 'retrieved': 0, 'gone': 0, 'new_holdings': [],
           'not_counted_answers': 0, 'unrecognised': sum(1 for u in named['units'] for c in u['copies']
                                                         if not c['name'])}
    conn = db.connect()
    try:
        conn.execute('BEGIN IMMEDIATE')
        before = _figures(conn, steamid)
        hids = {r['market_hash_name']: dict(r) for r in conn.execute(
            'SELECT id, market_hash_name, buy_price, buy_currency, cost_state, quantity FROM holdings WHERE steamid=?',
            (steamid,))}

        def upd(aid, **fields):
            old = _cols(conn, steamid, aid)
            undo['updated'].append({'asset_id': aid, 'was': {k: old[k] for k in fields}})
            conn.execute('UPDATE holding_assets SET %s WHERE steamid=? AND asset_id=?'
                         % ', '.join(f'{k}=?' for k in fields), (*fields.values(), steamid, aid))

        def holding(name):
            h = hids.get(name)
            if h:
                return h['id']
            hid = holdings.holding_for(conn, steamid, name, now)
            hids[name] = {'id': hid, 'market_hash_name': name, 'buy_price': None, 'buy_currency': None,
                          'cost_state': None, 'quantity': 0}
            undo['holdings_made'].append(hid)
            rep['new_holdings'].append(name)
            return hid

        # 1. every copy the read found, counted in its unit
        fresh = {}                                   # name -> [asset ids that were not counted as stored before]
        for aid, c in real.items():
            row = _cols(conn, steamid, aid)
            if row is None:
                hid = holding(c['name'])
                conn.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, float, paint_seed, present, "
                             "in_storage, storage_unit_id, first_seen_at, last_seen_at, origin, review, applied) "
                             "VALUES (?,?,?,?,?,0,1,?,?,?,?,'kept',?)",
                             (steamid, aid, hid, c['float'], c['paint_seed'], c['unit_id'], now, now, ORIGIN,
                              _applied(c)))
                undo['inserted'].append(aid)
                fresh.setdefault(c['name'], []).append(aid)
                rep['added'] += 1
                continue
            was_stored = row['in_storage'] == 1 and row['storage_retired_by'] is None
            fields = {'in_storage': 1, 'present': 0, 'storage_unit_id': c['unit_id'], 'storage_retired_by': None,
                      'last_seen_at': now}
            if row['float'] is None and c['float'] is not None:
                fields['float'] = c['float']
            if row['paint_seed'] is None and c['paint_seed'] is not None:
                fields['paint_seed'] = c['paint_seed']
            if _applied(c) != row.get('applied'):     # platform step 2: what the read saw on it
                fields['applied'] = _applied(c)
            if row['review'] is None and not conn.execute(
                    'SELECT 1 FROM holding_assets WHERE storage_retired_by=? LIMIT 1', (aid,)).fetchone():
                fields['review'] = 'kept'             # seen in a unit: yours, whatever the workbook reconcile says
            renamed = row['origin'] == ORIGIN and conn.execute(
                'SELECT market_hash_name FROM holdings WHERE id=?', (row['holding_id'],)).fetchone()[0] != c['name']
            if renamed:                               # an earlier read named it wrongly (19 Oct: highlight charms)
                fields['holding_id'] = holding(c['name'])
                rep['renamed'] += 1
                if was_stored:                        # (one not stored before is counted as moved below)
                    fresh.setdefault(c['name'], []).append(aid)
            upd(aid, **fields)
            if row['review'] in holdings.UNCOUNTED:
                rep['not_counted_answers'] += 1          # your earlier answer stands (waiting / Not mine / hidden)
                continue
            if not was_stored:
                rep['moved'] += 1
                fresh.setdefault(c['name'], []).append(aid)
            # an open "it left" question for it is answered: it went into this unit
            for ch in conn.execute("SELECT * FROM inventory_changes WHERE steamid=? AND asset_id=? AND change='gone' "
                                   "AND status IN ('open','info')", (steamid, aid)).fetchall():
                undo['changes'].append({'id': ch['id'], 'was': {k: ch[k] for k in ('status', 'decision', 'decided_at',
                                                                                     'evidence')}})
                ev = {**json.loads(ch['evidence'] or '{}'), 'storage_read': read_id}
                conn.execute("UPDATE inventory_changes SET status='auto', decision='storage', decided_at=?, evidence=? "
                             'WHERE id=?', (now, json.dumps(ev), ch['id']))

        # 2. the stored copies only recorded stop counting; each real copy takes one's place
        guesses = conn.execute(
            'SELECT a.asset_id, a.origin, a.float, a.paint_seed, h.market_hash_name AS name FROM holding_assets a '
            'JOIN holdings h ON h.id=a.holding_id WHERE a.steamid=? AND a.in_storage=1 AND a.storage_retired_by IS NULL '
            "AND COALESCE(a.origin, '') != ? AND " + holdings.COUNTED + ' ORDER BY a.asset_id',
            (steamid, ORIGIN)).fetchall()
        free = {n: list(v) for n, v in fresh.items()}
        for g in guesses:
            if g['asset_id'] in real:
                continue                              # found in a unit: it is real, not a guess
            pool = free.get(g['name']) or []
            by = None
            if pool:
                by = min(pool, key=lambda a: (not (g['float'] is not None and real[a]['float'] == g['float']),
                                              not (g['paint_seed'] is not None and real[a]['paint_seed'] == g['paint_seed'])))
                pool.remove(by)
            upd(g['asset_id'], in_storage=0, storage_retired_by=by or f'read:{read_id}')
            if by:
                copy_costs.carry(conn, (steamid, g['asset_id']), (steamid, by), batch, 'the copy it stood for', now)
            rep['retired'] += 1
            for ch in conn.execute("SELECT * FROM inventory_changes WHERE steamid=? AND asset_id=? "
                                   "AND change IN ('gone','never_seen') AND status IN ('auto','done') "
                                   "AND decision='storage'", (steamid, g['asset_id'])).fetchall():
                undo['changes'].append({'id': ch['id'], 'was': {k: ch[k] for k in ('status', 'decision', 'decided_at',
                                                                                     'evidence')}})
                ev = {**json.loads(ch['evidence'] or '{}'), 'storage_read': read_id}
                conn.execute("UPDATE inventory_changes SET status='done', decision='not_found', decided_at=?, "
                             'evidence=? WHERE id=?', (now, json.dumps(ev), ch['id']))

        # 3. copies an earlier read found and this one didn't: retrieved, or no longer counted
        prev = conn.execute("SELECT MAX(at) FROM storage_reads WHERE steamid=? AND status='applied' AND id<?",
                            (steamid, read_id)).fetchone()[0]
        # a copy already standing for another (on any account) can't also be a retrieval
        taken = {r[0] for r in conn.execute('SELECT storage_retired_by FROM holding_assets '
                                            'WHERE storage_retired_by IS NOT NULL')}
        for s in conn.execute('SELECT a.asset_id, a.float, a.paint_seed, a.holding_id FROM holding_assets a '
                              'WHERE a.steamid=? AND a.origin=? AND a.in_storage=1 AND a.storage_retired_by IS NULL',
                              (steamid, ORIGIN)).fetchall():
            if s['asset_id'] in real:
                continue
            cands = [dict(r) for r in conn.execute(
                'SELECT asset_id, float, paint_seed, review FROM holding_assets WHERE steamid=? AND holding_id=? '
                'AND present=1 AND first_seen_at>=? ORDER BY first_seen_at, asset_id',
                (steamid, s['holding_id'], prev or 0)) if r['asset_id'] not in taken]
            if cands:
                b = min(cands, key=lambda x: (not (s['float'] is not None and x['float'] == s['float']),
                                              not (s['paint_seed'] is not None and x['paint_seed'] == s['paint_seed'])))
                taken.add(b['asset_id'])
                upd(s['asset_id'], in_storage=0, storage_retired_by=b['asset_id'])
                copy_costs.carry(conn, (steamid, s['asset_id']), (steamid, b['asset_id']), batch,
                                 'taken out of a Storage Unit', now)
                if b['review'] in ('pending', 'baseline'):
                    upd(b['asset_id'], review='kept')
                    for q in conn.execute("SELECT * FROM inventory_changes WHERE steamid=? AND asset_id=? "
                                          "AND change='unregistered' AND status='open'",
                                          (steamid, b['asset_id'])).fetchall():
                        undo['questions'].append(dict(q))
                        conn.execute('DELETE FROM inventory_changes WHERE id=?', (q['id'],))
                rep['retrieved'] += 1
            else:
                upd(s['asset_id'], in_storage=0, storage_retired_by=f'read:{read_id}')
                rep['gone'] += 1

        # 4. every other new copy found: today's price, an estimate
        inserted = set(undo['inserted'])
        new_copies = [(aid, c['name']) for aid, c in real.items() if aid in inserted]
        prices = {n: price_now(n) for n in {n for _, n in new_copies}}
        copy_costs.set_estimates(conn, {(steamid, aid): prices[n] for aid, n in new_copies if prices[n][0] is not None},
                                 batch, "today's price (a Storage Units read)", now)

        holdings.recount(conn, steamid, now)
        after = _figures(conn, steamid)
        names = sorted(set(before) | set(after) | {c['name'] for c in real.values()})
        rep['items'] = [{'name': n, 'recorded': (before.get(n) or {}).get('stored', 0),
                         'real': sum(1 for c in real.values() if c['name'] == n),
                         'copies_before': (before.get(n) or {}).get('copies', 0),
                         'copies_after': (after.get(n) or {}).get('copies', 0)}
                        for n in names if (before.get(n) or {}).get('stored') or any(c['name'] == n for c in real.values())]
        rep['before'] = {'copies': sum(v['copies'] for v in before.values()),
                         'stored': sum(v['stored'] for v in before.values())}
        rep['after'] = {'copies': sum(v['copies'] for v in after.values()),
                        'stored': sum(v['stored'] for v in after.values())}
        if dry_run:
            conn.rollback()
            return rep
        cid = conn.execute(
            'INSERT INTO inventory_changes (steamid, asset_id, name, change, noticed_at, cls, evidence, status, decision, '
            "decided_at) VALUES (?,?,?,?,?,?,?,'done',?,?)",
            (steamid, f'read:{read_id}', 'Storage Unit read', CHANGE, now, CHANGE,
             json.dumps({'source': CHANGE, 'read_id': read_id, 'report': {k: v for k, v in rep.items() if k != 'items'}}),
             CHANGE, now)).lastrowid
        conn.execute("UPDATE storage_reads SET status='applied', detail_json=json_set(COALESCE(detail_json, '{}'), "
                     "'$.undo', json(?), '$.report', json(?), '$.change_id', ?) WHERE id=?",
                     (json.dumps(undo), json.dumps(rep), cid, read_id))
        conn.commit()
        rep['change_id'] = cid
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    from portfolio import confirmations
    confirmations.stale()
    return rep


def undo(conn, row):
    """Inside the caller's transaction: everything one read did, back.
    Refused while a newer read of the account is applied. -> None or the error."""
    ev = json.loads(row['evidence'] or '{}')
    rid = ev.get('read_id')
    r = conn.execute('SELECT * FROM storage_reads WHERE id=?', (rid,)).fetchone()
    if not r or r['status'] != 'applied':
        return 'That read is not applied.'
    newer = conn.execute("SELECT 1 FROM storage_reads WHERE steamid=? AND status='applied' AND id>?",
                         (r['steamid'], rid)).fetchone()
    if newer:
        return 'Undo the newer Storage Units read of this account first.'
    u = json.loads(r['detail_json'] or '{}').get('undo') or {}
    sid = r['steamid']
    for q in u.get('questions') or []:
        cols = [k for k in q if k != 'id']             # its id may be the read's own change row by now
        conn.execute('INSERT OR IGNORE INTO inventory_changes (%s) VALUES (%s)' % (','.join(cols), ','.join('?' * len(cols))),
                     [q[k] for k in cols])
    for ch in reversed(u.get('changes') or []):
        w = ch['was']
        conn.execute('UPDATE inventory_changes SET status=?, decision=?, decided_at=?, evidence=? WHERE id=?',
                     (w['status'], w['decision'], w['decided_at'], w['evidence'], ch['id']))
    from portfolio import copy_costs
    if u.get('cost_batch'):                            # platform step 1: each copy's cost back
        copy_costs.undo(conn, u['cost_batch'])
    for c in reversed(u.get('costs') or []):           # a read applied before that: the holding's
        h = conn.execute('SELECT buy_price, buy_currency, cost_state FROM holdings WHERE id=?', (c['holding_id'],)).fetchone()
        if h and [h['buy_price'], h['buy_currency'], h['cost_state']] == c['set']:     # unchanged since: put back
            conn.execute('UPDATE holdings SET buy_price=?, buy_currency=?, cost_state=? WHERE id=?',
                         (*c['was'], c['holding_id']))
            conn.execute("UPDATE holding_assets SET cost=NULL, cost_currency=NULL, cost_source=NULL, cost_ref=NULL, "
                         "cost_at=NULL WHERE holding_id=? AND cost_source='estimate'", (c['holding_id'],))
    for x in reversed(u.get('updated') or []):
        w = x['was']
        conn.execute('UPDATE holding_assets SET %s WHERE steamid=? AND asset_id=?' % ', '.join(f'{k}=?' for k in w),
                     (*w.values(), sid, x['asset_id']))
    for aid in u.get('inserted') or []:
        conn.execute('DELETE FROM holding_assets WHERE steamid=? AND asset_id=? AND origin=?', (sid, aid, ORIGIN))
    for hid in u.get('holdings_made') or []:
        if not conn.execute('SELECT 1 FROM holding_assets WHERE holding_id=?', (hid,)).fetchone() and \
                not conn.execute('SELECT 1 FROM price_corrections WHERE holding_id=?', (hid,)).fetchone():
            conn.execute('DELETE FROM holdings WHERE id=?', (hid,))
    conn.execute("UPDATE storage_reads SET status='undone' WHERE id=?", (rid,))
    conn.execute("UPDATE inventory_changes SET status='undone', user_undone=1 WHERE id=?", (row['id'],))
    holdings.recount(conn, sid)
    return None
