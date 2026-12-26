#!/usr/bin/env python3
"""Phase 6a: many Changes answered with one tap (confirmations.act_many).

The 820 "Never seen in your inventory" copies were answered one at a time,
each answer its own connection and holdings recount. act_many answers many
copies in one transaction with one recount per account. This builds a
throwaway Portfolio DB and checks:
  * act_many over 820 never-seen copies is fast, and every copy ends in a
    Storage Unit with the right holding quantities;
  * the end state is the same as answering each copy with act();
  * "Not mine any more" (ignore) for many copies leaves nothing held;
  * one copy can be undone after act_many;
  * unknown / already answered ids are skipped, the rest still applied;
  * too many ids, an empty list or an answer that needs a price are refused;
  * a sale is answered only for copies that carry Steam's payout;
  * a "deny" (not_used) of many used items sends them to "unexplained";
  * apply_all() still answers a whole group; a group with no one-tap
    answer ("Left with no explanation", Full build Step 8) says why.

    python -X utf8 tools/test_changes_fast.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='changes-fast-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ['TRACK2P_DATA'] = TMP
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import db  # noqa: E402
from portfolio import confirmations as cf  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


A = '76561198000000001'     # answered with act_many
B = '76561198000000002'     # the same copies, answered one by one with act()
C = '76561198000000003'     # ignore / undo / sold / used
TS = 1_700_000_000
NAMES = [f'Case number {n}' for n in range(41)]      # 41 names x 20 copies = 820


def add_never_seen(conn, sid, name, k):
    ev = {'source': 'market_purchase', 'at': TS + k, 'paid': 0.5, 'currency': 'GBP'}
    return conn.execute("INSERT INTO inventory_changes (steamid, asset_id, name, change, noticed_at, cls, evidence, "
                        "status) VALUES (?,?,?,'never_seen',?,'storage',?,'open')",
                        (sid, f'{sid[-1]}{k}', name, TS + k, json.dumps(ev))).lastrowid


def ids_of(sid):
    conn = db.connect()
    try:
        return [r['id'] for r in conn.execute('SELECT id FROM inventory_changes WHERE steamid=? ORDER BY id', (sid,))]
    finally:
        conn.close()


def state(sid):
    """What an answer leaves behind, without times or ids."""
    conn = db.connect()
    try:
        held = sorted((r['market_hash_name'], r['quantity']) for r in conn.execute(
            'SELECT market_hash_name, quantity FROM holdings WHERE steamid=?', (sid,)))
        assets = sorted((r['asset_id'][1:], r['present'], r['in_storage'], r['origin']) for r in conn.execute(
            'SELECT asset_id, present, in_storage, origin FROM holding_assets WHERE steamid=?', (sid,)))
        ch = sorted((r['asset_id'][1:], r['status'], r['decision']) for r in conn.execute(
            'SELECT asset_id, status, decision FROM inventory_changes WHERE steamid=?', (sid,)))
        return held, assets, ch
    finally:
        conn.close()


db.init()
conn = db.connect()
with conn:
    k = 0
    for name in NAMES:
        for _ in range(20):
            add_never_seen(conn, A, name, k)
            add_never_seen(conn, B, name, k)
            k += 1
conn.close()

print('act_many: 820 never-seen copies into Storage Units')
ids_a = ids_of(A)
chk('820 copies to answer', len(ids_a) == 820, len(ids_a))
t0 = time.time()
r = cf.act_many(ids_a, 'storage')
took = time.time() - t0
chk('all 820 applied, none skipped', r.get('ok') and r['applied'] == 820 and r['skipped'] == 0, r)
chk('fast: one transaction', took < 1.5, f'{took:.2f}s')
held, assets, ch = state(A)
chk('one holding per name, 20 held each', held == sorted((n, 20) for n in NAMES), held[:3])
chk('every copy stored, not present', len(assets) == 820 and all(a[1:] == (0, 1, 'never_seen') for a in assets))
chk('every change answered "storage"', all(c[1:] == ('done', 'storage') for c in ch))

print('the same end state as answering each copy with act()')
t0 = time.time()
oks = [cf.act(i, 'storage')['ok'] for i in ids_of(B)]
took_one = time.time() - t0
chk('act() answers each', all(oks) and len(oks) == 820)
chk('identical holdings, copies and answers', state(A) == state(B))
print(f'       (one by one: {took_one:.2f}s, all at once: {took:.2f}s)')

print('skipped, refused')
r = cf.act_many(ids_a[:5] + [999999], 'storage')
chk('answered and unknown ids skipped, nothing applied', r.get('ok') and r['applied'] == 0 and r['skipped'] == 6, r)
chk('too many ids refused', not cf.act_many(list(range(1, cf.MANY_MAX + 2)), 'storage')['ok'])
chk('no ids refused', not cf.act_many([], 'storage')['ok'])
chk('ids that are not numbers refused', not cf.act_many(['x'], 'storage')['ok'])
chk('an answer that needs a typed price refused (a price for many is not asked)', not cf.act_many(ids_a[:1], 'csfloat')['ok'])
chk('an unknown answer refused', not cf.act_many(ids_a[:1], 'delete')['ok'])

print('"Not mine any more" for many, and undo of one')
conn = db.connect()
with conn:
    c_ids = [add_never_seen(conn, C, 'Fracture Case', 5000 + n) for n in range(9)]
conn.close()
r = cf.act_many(c_ids, 'ignore')
chk('9 ignored', r.get('ok') and r['applied'] == 9, r)
held, assets, ch = state(C)
chk('nothing held for them', not assets and all(q == 0 for _, q in held), (held, assets))
chk('undo of one copy', cf.undo(c_ids[0])['ok'])
chk('it is asked again', state(C)[2].count(('5000', 'open', None)) == 1, state(C)[2][:3])
r = cf.act_many(c_ids[:1], 'storage')
chk('then put in storage on its own', r['applied'] == 1 and ('Fracture Case', 1) in state(C)[0], state(C)[0])

print('a sale only with Steam\'s payout; a deny of used items')
conn = db.connect()
with conn:
    hid = conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, buy_price, "
                       "buy_currency, created_at, updated_at) VALUES (?,?,?,0,'draft',1.5,'GBP',?,?)",
                       (C, 'Gamma Case', 'Gamma Case', TS, TS)).lastrowid

    def gone(asset, cls, ev):
        return conn.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, "
                            "cls, evidence, status) VALUES (?,?,?,'Gamma Case','gone',?,?,?,'open')",
                            (C, asset, hid, TS, cls, json.dumps(ev))).lastrowid
    paid = gone('s1', 'sold', {'source': 'market_sale', 'payout': 2.34, 'currency': 'GBP'})
    unpaid = gone('s2', 'sold', {'source': None})
    used = [gone(f'u{n}', 'used', {'source': 'inventory_history'}) for n in range(3)]
conn.close()
r = cf.act_many([paid, unpaid], 'sold')
chk('the paid one sold, the unpaid one skipped with its reason',
    r['applied'] == 1 and r['skipped'] == 1 and 'price' in r['errors'].get(unpaid, ''), r)
conn = db.connect()
row = dict(conn.execute('SELECT amount, decision FROM inventory_changes WHERE id=?', (paid,)).fetchone())
conn.close()
chk("sold at Steam's payout", row == {'amount': 2.34, 'decision': 'sold'}, row)
r = cf.act_many(used, 'not_used')
conn = db.connect()
cls = [x['cls'] for x in conn.execute(f"SELECT cls FROM inventory_changes WHERE id IN ({','.join(map(str, used))})")]
conn.close()
chk('3 used items denied: asked again as unexplained', r['applied'] == 3 and cls == ['unexplained'] * 3, (r, cls))

print('apply_all() still answers a whole group')
conn = db.connect()
with conn:
    hid2 = conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, buy_price, "
                        "buy_currency, created_at, updated_at) VALUES (?,?,?,0,'draft',0.5,'GBP',?,?)",
                        (C, 'Spectrum Case', 'Spectrum Case', TS, TS)).lastrowid
    for n in range(30):
        conn.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, last_seen_at) "
                     "VALUES (?,?,?,0,?,?)", (C, f'sp{n}', hid2, TS, TS))
        conn.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, cls, "
                     "evidence, status) VALUES (?,?,?,'Spectrum Case','gone',?,'used',?,'open')",
                     (C, f'sp{n}', hid2, TS + n, json.dumps({'source': 'inventory_history'})))
conn.close()
waiting = len(cf._in_group('used', cf.ph.changes(C)))
r = cf.apply_all('used', C)
chk('every waiting used copy of the account approved', r.get('ok') and r['applied'] == waiting == 30
    and not cf._in_group('used', cf.ph.changes(C)), (waiting, r))
r = cf.apply_all('unexplained', C)
chk('"Left with no explanation" has no one-tap answer: read the Storage Units', not r['ok']
    and 'Storage Units' in r['error'], r)

print('\nCHANGES FAST VERIFIED' if not fails else f'\n*** {len(fails)} FAILED ***')
sys.exit(1 if fails else 0)
