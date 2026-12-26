#!/usr/bin/env python3
"""Full build, Step 3 (19 Oct 2026): applying a Storage Units read
(portfolio/storage_apply.py) and taking it back.

A throwaway Portfolio with two accounts: workbook stand-ins, a stored copy read
off Steam's history, a "These are in my Storage Units" answer, a copy that
left the inventory (and the question about it), and the other account's
stand-ins. One read of account A finds some of it in a unit, a copy it never
held, and one copy nothing can name. Checks:
  * a dry run says before -> after and writes nothing;
  * real copies are counted in their unit with float and pattern; each takes
    one stand-in's place, the stand-ins left stop counting, marked with the
    read; the history guess and the Storage answer are settled, the open
    "it left" question is answered by the unit;
  * an item never held gets a holding at today's price as an estimate;
  * the other account is untouched; one answered change carries the read;
  * the daily web read never marks a stored copy gone, and the workbook
    reconcile leaves them alone;
  * a later read: a copy missing from its unit that came back to the main
    inventory under a new id counts as retrieved (its "not in your workbook"
    question goes), one missing from both stops counting;
  * Undo is refused while a newer read is applied, and taking both back, newest
    first, gives back exactly the tables there were; a read-settled answer
    can't be undone on its own;
  * a copy an earlier read named wrongly takes the right name at the next read
    (19 Oct: highlight charms), and its Undo puts the old name back.

    python -X utf8 tools/test_storage_apply.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='storapply-')
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import clock, db  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
from portfolio import confirmations as cf, holdings, storage_apply as sa  # noqa: E402

A, B = '76561190000000001', '76561190000000002'
RC, AK, STK, GL, KW = ('Revolution Case', 'AK-47 | Redline (Field-Tested)', 'Sticker | X',
                       'Glock-18 | Fade (Factory New)', 'Kilowatt Case')
T0 = 1_790_000_000
conn = db.connect()
with conn:
    for sid in (A, B):
        conn.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                     "VALUES (?, ?, 'active', 0, 1, 1)", (sid, sid[-1]))

    def H(sid, name, price):
        return conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, buy_price, "
                            "buy_currency, created_at, updated_at) VALUES (?,?,?,0,'draft',?,?,1,1)",
                            (sid, name, name, price, 'GBP' if price is not None else None)).lastrowid

    def C(sid, aid, hid, present=0, stored=0, origin=None, fl=None, seed=None, seen=T0):
        conn.execute('INSERT INTO holding_assets (steamid, asset_id, holding_id, present, in_storage, origin, float, '
                     'paint_seed, first_seen_at, last_seen_at) VALUES (?,?,?,?,?,?,?,?,?,?)',
                     (sid, aid, hid, present, stored, origin, fl, seed, seen, seen))
    rc = H(A, RC, 0.5)
    for n in (1, 2, 3):
        C(A, f'wb0805:1:{n}', rc, stored=1, origin='workbook')
    C(A, 'r1', rc, present=1)
    conn.execute("UPDATE holding_assets SET review='kept' WHERE asset_id='r1'")   # long since reconciled
    ak = H(A, AK, 8.0)
    C(A, 'wb0805:2:1', ak, stored=1, origin='workbook')
    C(A, 'h1', ak, stored=1, fl=0.2, seed=7)                  # a storage move read off Steam's history
    conn.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, cls, status, "
                 "decision, decided_at, evidence) VALUES (?, 'h1', ?, ?, 'gone', ?, 'storage', 'auto', 'storage', ?, "
                 "'{\"source\": \"inventory_history\"}')", (A, ak, AK, T0, T0))
    st = H(A, STK, 0.1)
    C(A, 'ns1', st, stored=1, origin='never_seen')            # "These are in my Storage Units"
    conn.execute("INSERT INTO inventory_changes (steamid, asset_id, name, change, noticed_at, cls, status, decision, "
                 "decided_at) VALUES (?, 'ns1', ?, 'never_seen', ?, 'storage', 'done', 'storage', ?)", (A, STK, T0, T0))
    gl = H(A, GL, 300.0)
    C(A, 'p9', gl, present=0, fl=0.01, seed=412)              # left the inventory: asked about
    conn.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, cls, status) "
                 "VALUES (?, 'p9', ?, ?, 'gone', ?, 'unexplained', 'open')", (A, gl, GL, T0))
    rcb = H(B, RC, 0.4)
    for n in (1, 2):
        C(B, f'wb0805:9:{n}', rcb, stored=1, origin='workbook')
    for sid in (A, B):
        holdings.recount(conn, sid)
conn.close()


def dump():
    c = db.connect()
    try:
        out = {}
        for t in ('holdings', 'holding_assets', 'inventory_changes'):
            cols = [r[1] for r in c.execute(f'PRAGMA table_info({t})') if r[1] not in ('updated_at', 'last_seen_at', 'context', 'protected_until')]
            q = f"SELECT {', '.join(cols)} FROM {t}" + (" WHERE change != 'storage_read'" if t == 'inventory_changes' else '')
            out[t] = sorted(tuple(r) for r in c.execute(q))
        return out
    finally:
        c.close()


def held(sid, name):
    c = db.connect()
    try:
        r = c.execute('SELECT quantity, buy_price, cost_state FROM holdings WHERE steamid=? AND market_hash_name=?',
                      (sid, name)).fetchone()
        return tuple(r) if r else None
    finally:
        c.close()


def row(sid, aid):
    c = db.connect()
    try:
        r = c.execute('SELECT * FROM holding_assets WHERE steamid=? AND asset_id=?', (sid, aid)).fetchone()
        return dict(r) if r else None
    finally:
        c.close()


def new_read(sid):
    c = db.connect()
    with c:
        rid = c.execute("INSERT INTO storage_reads (steamid, at, status) VALUES (?, ?, 'read')",
                        (sid, int(clock.now()))).lastrowid
    c.close()
    return rid


def cp(aid, name, fl=None, seed=None):
    return {'asset_id': aid, 'name': name, 'why': None if name else 'paint 999', 'float': fl, 'paint_seed': seed,
            'def_index': 1, 'paint_index': 1, 'tradable_after': None}


READ1 = {'units': [{'unit_id': 'U1', 'name': 'Cases', 'item_count': 7, 'loaded': 7, 'error': None, 'copies': [
    cp('c1', RC), cp('c2', RC), cp('k1', AK, 0.2, 7), cp('p9', GL, 0.01, 412), cp('n1', KW), cp('x1', None)]}],
    'inventory': [], 'unknown': ['paint 999']}
PRICE = lambda name: (1.23, 'GBP')   # noqa: E731

snap0 = dump()
print('a dry run')
rid1 = new_read(A)
rep = sa.apply(A, rid1, READ1, dry_run=True, price_now=PRICE)
chk('it says before -> after', rep['before'] == {'copies': 7, 'stored': 6} and rep['after'] == {'copies': 6,
                                                                                                'stored': 5}, rep)
chk('... and writes nothing', dump() == snap0)

print('the read')
rep = sa.apply(A, rid1, READ1, price_now=PRICE)
chk('the report counts it', (rep['added'], rep['moved'], rep['retired'], rep['unrecognised'], rep['new_holdings'])
    == (4, 1, 6, 1, [KW]), {k: rep[k] for k in ('added', 'moved', 'retired', 'unrecognised', 'new_holdings')})
r = row(A, 'k1')
chk('a real copy is counted in its unit with float and pattern', r and r['in_storage'] == 1 and r['present'] == 0
    and r['storage_unit_id'] == 'U1' and r['float'] == 0.2 and r['paint_seed'] == 7 and r['origin'] == 'storage_read'
    and r['review'] == 'kept', r)
chk('Revolution Case: 2 real copies stand for 2 stand-ins, the 3rd stops counting',
    [row(A, f'wb0805:1:{n}')['storage_retired_by'] for n in (1, 2, 3)] == ['c1', 'c2', f'read:{rid1}']
    and held(A, RC)[0] == 3, ([row(A, f'wb0805:1:{n}')['storage_retired_by'] for n in (1, 2, 3)], held(A, RC)))
chk('AK: the real copy takes the history guess with its float, the stand-in stops counting',
    row(A, 'h1')['storage_retired_by'] == 'k1' and row(A, 'wb0805:2:1')['storage_retired_by'] == f'read:{rid1}'
    and held(A, AK)[0] == 1)
chk('the Storage answer for a copy never found stops counting', row(A, 'ns1')['in_storage'] == 0
    and held(A, STK)[0] == 0)
c = db.connect()
chs = {r['asset_id']: dict(r) for r in c.execute("SELECT * FROM inventory_changes WHERE steamid=?", (A,))}
c.close()
chk('their answers are settled by the read', chs['h1']['decision'] == 'not_found' and chs['ns1']['decision'] == 'not_found'
    and chs['h1']['status'] == 'done')
chk('the copy that left is found in the unit: its question is answered', row(A, 'p9')['in_storage'] == 1
    and chs['p9']['status'] == 'auto' and chs['p9']['decision'] == 'storage' and held(A, GL)[0] == 1)
chk('an item never held: a holding at today\'s price, an estimate', held(A, KW) == (1, 1.23, 'estimate'), held(A, KW))
chk('the other account is untouched', held(B, RC)[0] == 2 and row(B, 'wb0805:9:1')['storage_retired_by'] is None)
read_row = [x for x in chs.values() if x['change'] == 'storage_read']
chk('one answered change carries the read', len(read_row) == 1 and read_row[0]['status'] == 'done')
res = cf.undo(chs['h1']['id'])
chk("a read-settled answer can't be undone on its own", not res['ok'] and 'Storage Units read' in res['error'], res)

chk('a copy moved into a unit is marked yours (the workbook reconcile leaves it)', row(A, 'p9')['review'] == 'kept')
res = cf.undo(read_row[0]['id'])
chk('Undo takes the read back exactly', res['ok'] and dump() == snap0, res)
c = db.connect()
sts = [r[0] for r in c.execute('SELECT status FROM storage_reads ORDER BY id')]
c.close()
chk('the read says undone', sts == ['undone'])
rid1 = new_read(A)
rep = sa.apply(A, rid1, READ1, price_now=PRICE)
chk('the same read applies again', rep['added'] == 4 and held(A, RC)[0] == 3)

print('the daily web read and the workbook reconcile')
c = db.connect()
with c:     # account B read too: no stand-in is left anywhere to match
    c.execute("UPDATE holding_assets SET in_storage=0, storage_retired_by='read:b' WHERE steamid=?", (B,))
c.close()
db.set_setting(holdings.BASELINE_KEY, T0 + 100)
db.set_setting(holdings.COMPLETE_KEY % A, T0)
web = [{'asset_id': 'r1', 'market_hash_name': RC}]
holdings.apply_inventory(A, web, complete=True)
c = db.connect()
gone = c.execute("SELECT COUNT(*) FROM inventory_changes WHERE steamid=? AND change='gone' AND asset_id IN "
                 "('c1','c2','k1','n1','p9') AND status='open'", (A,)).fetchone()[0]
c.close()
chk('the daily web read never marks a stored copy gone', gone == 0 and row(A, 'c1')['in_storage'] == 1
    and row(A, 'c1')['review'] == 'kept' and held(A, RC)[0] == 3)
chk('the workbook reconcile leaves the stored copies counted', row(A, 'p9')['review'] == 'kept'
    and row(A, 'n1')['review'] == 'kept' and held(A, GL)[0] == 1 and held(A, KW)[0] == 1)

print('a later read')
snap1 = dump()
clock_now = clock.now
clock.now = lambda: clock_now() + 3600
holdings.apply_inventory(A, web + [{'asset_id': 'c2new', 'market_hash_name': RC}], complete=True)
chk('the copy back in the inventory is asked about first', row(A, 'c2new')['review'] == 'pending')
rid2 = new_read(A)
READ2 = {'units': [{'unit_id': 'U1', 'name': 'Cases', 'item_count': 3, 'loaded': 3, 'error': None, 'copies': [
    cp('c1', RC), cp('p9', GL, 0.01, 412), cp('n1', KW)]}], 'inventory': [], 'unknown': []}
rep2 = sa.apply(A, rid2, READ2, price_now=PRICE)
chk('a copy missing from its unit, back in the inventory, counts as retrieved',
    row(A, 'c2')['storage_retired_by'] == 'c2new' and row(A, 'c2new')['review'] == 'kept' and rep2['retrieved'] == 1)
c = db.connect()
q = c.execute("SELECT COUNT(*) FROM inventory_changes WHERE asset_id='c2new' AND change='unregistered' "
              "AND status='open'").fetchone()[0]
c.close()
chk('... and its "not in your workbook" question goes', q == 0)
chk('a copy missing from both stops counting', row(A, 'k1')['in_storage'] == 0
    and row(A, 'k1')['storage_retired_by'] == f'read:{rid2}' and rep2['gone'] == 1 and held(A, AK)[0] == 0)
chk('Revolution Case still 3 (c1 stored, c2new and r1 in the inventory)', held(A, RC)[0] == 3, held(A, RC))

print('Undo')
c = db.connect()
cid1 = c.execute("SELECT id FROM inventory_changes WHERE change='storage_read' AND asset_id=?", (f'read:{rid1}',)).fetchone()[0]
cid2 = c.execute("SELECT id FROM inventory_changes WHERE change='storage_read' AND asset_id=?", (f'read:{rid2}',)).fetchone()[0]
c.close()
res = cf.undo(cid1)
chk('Undo of the older read waits for the newer one', not res['ok'] and 'newer' in res['error'], res)
res = cf.undo(cid2)
chk('the newer read undoes', res['ok'], res)
snap_after2 = dump()
c = db.connect()
c2new_q = c.execute("SELECT COUNT(*) FROM inventory_changes WHERE asset_id='c2new' AND change='unregistered' "
                    "AND status='open'").fetchone()[0]
c.close()
chk('... its question comes back', c2new_q == 1 and row(A, 'c2new')['review'] == 'pending' and row(A, 'k1')['in_storage'] == 1,
    (c2new_q, row(A, 'c2new')['review'], row(A, 'k1')['in_storage']))
res = cf.undo(cid1)
chk('then the older one', res['ok'], res)
clock.now = clock_now
# what the web reads in between did stays (c2new arrived, B was read); the reads' own changes are all gone
c = db.connect()
with c:
    c.execute("DELETE FROM holding_assets WHERE asset_id='c2new'")
    c.execute("DELETE FROM inventory_changes WHERE asset_id='c2new'")
    c.execute("UPDATE holding_assets SET in_storage=1, storage_retired_by=NULL WHERE steamid=?", (B,))
    holdings.recount(c, A)
    holdings.recount(c, B)
c.close()
d = dump()
diff = {t: (set(d[t]) ^ set(snap0[t])) for t in d if d[t] != snap0[t]}
chk('both taken back: the tables are exactly as before the first read', not diff, json.dumps(
    {t: [list(x) for x in v][:6] for t, v in diff.items()}, default=str)[:1500])
chk('the new holding went with it', held(A, KW) is None)
c = db.connect()
sts = [r[0] for r in c.execute('SELECT status FROM storage_reads ORDER BY id')]
c.close()
chk('every read says undone', sts == ['undone', 'undone', 'undone'], sts)

print('a copy an earlier read named wrongly')
OLD, NEW = 'Charm | Budapest 2025 Highlight', 'Souvenir Charm | Budapest 2025 Highlight | ZywOo vs Spirit on Mirage'
snap2 = dump()


def unit(*copies):
    return {'units': [{'unit_id': 'U2', 'name': 'Charms', 'item_count': len(copies), 'loaded': len(copies),
                       'error': None, 'copies': list(copies)}], 'inventory': [], 'unknown': []}


rid3 = new_read(A)
sa.apply(A, rid3, unit(cp('hl1', OLD), cp('hl2', OLD)), price_now=PRICE)
chk('the old table named them generically', held(A, OLD)[0] == 2)
rid4 = new_read(A)
rep4 = sa.apply(A, rid4, unit(cp('hl1', NEW), cp('hl2', NEW)), price_now=PRICE)
chk('the next read gives them their right name', held(A, NEW)[0] == 2 and held(A, OLD)[0] == 0
    and (rep4['renamed'], rep4['added'], rep4['moved'], rep4['retired']) == (2, 0, 0, 0)
    and row(A, 'hl1')['in_storage'] == 1, {k: rep4[k] for k in ('renamed', 'added', 'moved', 'retired')})
chk('... at today\'s price, an estimate, like any item never held', held(A, NEW) == (2, 1.23, 'estimate'), held(A, NEW))
c = db.connect()
cid4 = c.execute("SELECT id FROM inventory_changes WHERE change='storage_read' AND asset_id=?", (f'read:{rid4}',)).fetchone()[0]
cid3 = c.execute("SELECT id FROM inventory_changes WHERE change='storage_read' AND asset_id=?", (f'read:{rid3}',)).fetchone()[0]
c.close()
res = cf.undo(cid4)
chk('its Undo puts the old name back', res['ok'] and held(A, OLD)[0] == 2 and held(A, NEW) is None, (res, held(A, OLD)))
res = cf.undo(cid3)
chk('... and both reads taken back leave the tables as they were', res['ok'] and dump() == snap2, res)

print()
print('FAILED: ' + ', '.join(fails) if fails else 'all ok')
sys.exit(1 if fails else 0)
