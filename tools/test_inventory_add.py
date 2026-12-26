#!/usr/bin/env python3
"""Phase I (16 Oct 2026): "Add to Portfolio" from the Inventory tab
(portfolio/inventory_add.py, GET /api/inventory/status, POST /api/inventory/add).

Builds a throwaway Portfolio DB with one account holding copies in every
state and checks:
  * status() names each copy's state by asset id; an unknown account says so;
  * a dry run says "was -> will be" and writes nothing;
  * adding averages the holding's price by counted copies; with no old price
    the typed price applies to all; an estimate stays an estimate;
  * a copy waiting in Changes is kept and its question goes; a Not mine copy
    can be added anyway (its answer goes too); a hidden baseline copy and a
    copy no read has seen are counted;
  * adding twice, a copy the last read did not see, two items at once, no
    price, a negative price and an account not in the Portfolio are refused;
  * the add is one answered change, never a question (Needs you unchanged);
  * Undo gives back the exact tables; Undo after a later price change is
    refused and touches nothing;
  * the routes answer the same.

    python -X utf8 tools/test_inventory_add.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='invadd-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import db  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
db.set_setting('changes.auto', '0')       # platform step 1: answers are automatic; off here to count the questions
import app as pfapp  # noqa: E402
from portfolio import confirmations as cf, inventory_add as ia  # noqa: E402

ia.price_now = lambda name: {'price': 1.23, 'where': 'Skinport'}          # no marketplace reads in a test

A, OTHER = '76561198000000001', '76561198000000009'
TS = 1_700_000_000
conn = db.connect()
with conn:
    conn.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                 "VALUES (?, 'main', 'active', 1, 1, 1)", (A,))
    # Sticker X: 3 counted copies at £1.00; one waiting, one Not mine, one baseline, one gone
    hx = conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, buy_price, "
                      "buy_currency, created_at, updated_at) VALUES (?, 'Sticker X', 'Sticker X', 3, 'draft', "
                      "1.0, 'GBP', 1, 1)", (A,)).lastrowid
    for aid, review, present in (('c1', None, 1), ('c2', 'kept', 1), ('c3', None, 1), ('p1', 'pending', 1),
                                 ('d1', 'dismissed', 1), ('b1', 'baseline', 1), ('g1', None, 0)):
        conn.execute('INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, '
                     'last_seen_at, review) VALUES (?,?,?,?,?,?,?)', (A, aid, hx, present, TS, TS, review))
    conn.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, cls, status) "
                 "VALUES (?, 'p1', ?, 'Sticker X', 'unregistered', ?, 'unregistered', 'open')", (A, hx, TS))
    conn.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, cls, status, "
                 "decision, decided_at) VALUES (?, 'd1', ?, 'Sticker X', 'unregistered', ?, 'unregistered', 'done', "
                 "'not_mine', ?)", (A, hx, TS, TS))
    # Case Y: 2 counted copies, no cost; Case Z: an estimate
    hy = conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, created_at, updated_at) "
                      "VALUES (?, 'Case Y', 'Case Y', 2, 'draft', 1, 1)", (A,)).lastrowid
    hz = conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, buy_price, buy_currency, "
                      "cost_state, created_at, updated_at) VALUES (?, 'Case Z', 'Case Z', 1, 'draft', 0.5, 'GBP', "
                      "'estimate', 1, 1)", (A,)).lastrowid
    for aid, hid in (('y1', hy), ('y2', hy), ('z1', hz), ('zb', hz)):
        conn.execute('INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, last_seen_at, '
                     'review) VALUES (?,?,?,1,?,?,?)', (A, aid, hid, TS, TS, 'baseline' if aid == 'zb' else None))
with conn:                                 # platform step 1: each counted copy carries its holding's cost, as
    from portfolio import copy_costs      # migration 28 leaves a real book
    copy_costs.rollup(conn, A)
conn.close()


def snapshot():
    c = db.connect()
    try:
        return {t: [tuple(r) for r in c.execute(f'SELECT * FROM {t} ORDER BY 1, 2')]
                for t in ('holdings', 'holding_assets', 'inventory_changes')}
    finally:
        c.close()


def holding(name):
    c = db.connect()
    try:
        return dict(c.execute('SELECT * FROM holdings WHERE steamid=? AND market_hash_name=?', (A, name)).fetchone())
    finally:
        c.close()


def cp(aid, mhn='Sticker X', **k):
    return {'asset_id': aid, 'market_hash_name': mhn, **k}


# ── status ──
st = ia.status(A)
chk('status names each copy by asset id', st['account'] and {k: st['assets'][k] for k in
    ('c1', 'c2', 'p1', 'd1', 'b1', 'g1')} == {'c1': 'counted', 'c2': 'counted', 'p1': 'pending',
                                               'd1': 'dismissed', 'b1': 'baseline', 'g1': 'gone'}, st['assets'])
chk("status gives each holding's counted copies and price", st['holdings']['Sticker X']['counted'] == 3
    and st['holdings']['Sticker X']['buy_price'] == 1.0, st['holdings'].get('Sticker X'))
chk('an account not in the Portfolio says so', ia.status(OTHER) == {'account': False, 'assets': {}, 'holdings': {},
                                                                    'currency': 'GBP'})
needs_before = cf.needs()['total']
base = snapshot()

# ── dry run ──
d = ia.add(A, [cp('p1'), cp('b1')], 2.0, dry_run=True)
chk('a dry run says was -> will be (weighted average)', d['ok'] and d['was']['buy_price'] == 1.0
    and d['will_be']['buy_price'] == 1.4 and d['adding'] == 2 and d['counted_before'] == 3, d)
chk('a dry run gives the price hint', d.get('price_now') == {'price': 1.23, 'where': 'Skinport'}, d.get('price_now'))
chk('a dry run with no price gives the hint and no will_be', ia.add(A, [cp('p1')], None, dry_run=True).get('will_be')
    is None)
chk('a dry run writes nothing', snapshot() == base)

# ── refusals ──
for label, args in (('already counted', ([cp('c1')], 2.0)), ('the last read did not see it', ([cp('g1')], 2.0)),
                    ('two items at once', ([cp('p1'), cp('y9', 'Case Y')], 2.0)), ('no price', ([cp('p1')], None)),
                    ('a negative price', ([cp('p1')], -1)), ('not a number', ([cp('p1')], 'abc')),
                    ('no copies', ([], 2.0)), ('a copy with no asset id', ([{'market_hash_name': 'Sticker X'}], 2.0))):
    r = ia.add(A, *args)
    chk(f'refused: {label}', not r['ok'] and r.get('error'), r)
r = ia.add(OTHER, [cp('p1')], 2.0)
chk('refused: an account not in the Portfolio', not r['ok'] and 'not in your Portfolio' in r['error'], r)
chk('a refusal writes nothing', snapshot() == base)

# ── add: waiting + baseline + a copy no read has seen ──
r = ia.add(A, [cp('p1'), cp('b1'), cp('n1', float=0.0123, paint_seed=661), cp('c1')], 2.0)
h = holding('Sticker X')
chk('adding counts the copies (an already-counted one is skipped)', r['ok'] and r['adding'] == 3 and r['already'] == 1
    and h['quantity'] == 6, (r, h['quantity']))
chk("the holding's price is the weighted average", h['buy_price'] == 1.5 and h['cost_state'] is None
    and h['buy_currency'] == 'GBP', h['buy_price'])
st = ia.status(A)
chk('they now show as counted', all(st['assets'][a] == 'counted' for a in ('p1', 'b1', 'n1')), st['assets'])
c = db.connect()
n1 = dict(c.execute("SELECT * FROM holding_assets WHERE asset_id='n1'").fetchone())
open_q = c.execute("SELECT COUNT(*) FROM inventory_changes WHERE asset_id='p1' AND change='unregistered'").fetchone()[0]
c.close()
chk('a copy no read has seen is recorded with its float, pattern and origin', n1['review'] == 'kept'
    and n1['present'] == 1 and n1['float'] == 0.0123 and n1['paint_seed'] == 661 and n1['origin'] == 'inventory_add', n1)
chk("the waiting copy's question is gone", open_q == 0)
chk('adding asks nothing (Needs you is one less: the waiting copy)', cf.needs()['total'] == needs_before - 1,
    (cf.needs()['total'], needs_before))
v = cf.view()
mine = [x for x in v['answered'] if x['change'] == 'inventory_add']
chk('the add is one answered change in Changes', len(mine) == 1 and mine[0]['amount'] == 2.0
    and mine[0]['evidence']['will_be']['buy_price'] == 1.5, mine)
chk('it is in no Changes group', all(x.get('change') != 'inventory_add' for g in v['groups'] for x in g['items']))
r2 = ia.add(A, [cp('p1')], 2.0)
chk('adding the same copy again is refused', not r2['ok'] and 'Already' in r2['error'], r2)

# ── Undo: exact snapshot ──
u = cf.undo(mine[0]['id'])
c = db.connect()
cols = [r[1] for r in c.execute('PRAGMA table_info(holdings)')]
c.close()
ui = cols.index('updated_at')


def no_upd(rows):
    return [tuple(v for i, v in enumerate(row) if i != ui) for row in rows]


snap, b0 = snapshot(), base
undone = [row for row in snap['inventory_changes'] if 'inventory_add' in row]
chk('Undo answers ok', u == {'ok': True}, u)
chk('Undo gives back the exact copies and questions', snap['holding_assets'] == b0['holding_assets']
    and [r for r in snap['inventory_changes'] if 'inventory_add' not in r] == b0['inventory_changes'])
chk('Undo gives back the exact holdings (price, state, count)', no_upd(snap['holdings']) == no_upd(b0['holdings']))
chk('the undone add stays as history, not answered', len(undone) == 1 and 'undone' in undone[0]
    and all(x['change'] != 'inventory_add' for x in cf.view()['answered']))
chk('Needs you is back as it was', cf.needs()['total'] == needs_before)

# ── Not mine: Add anyway, then a later price change blocks Undo ──
r = ia.add(A, [cp('d1')], 4.0)
c = db.connect()
nm = c.execute("SELECT COUNT(*) FROM inventory_changes WHERE asset_id='d1' AND change='unregistered'").fetchone()[0]
c.close()
chk('a Not mine copy can be added anyway; its answer goes with it', r['ok'] and nm == 0
    and holding('Sticker X')['quantity'] == 4 and holding('Sticker X')['buy_price'] == 1.75, holding('Sticker X'))
cf.cost(holding('Sticker X')['id'], 'set', 9.99)
mid = snapshot()
u = cf.undo(r['change_id'])
chk('Undo after a later price change is refused', not u['ok'] and 'changed after' in u['error'], u)
chk('the refused Undo touches nothing', snapshot() == mid)
cf.cost(holding('Sticker X')['id'], 'set', 1.0)      # platform step 1: costs are per copy, so "set back"
from portfolio import copy_costs                     # is each copy as the add left it: the others at 1.00,
c = db.connect()                                     # the added one at its 4.00
with c:
    copy_costs.set_copy(c, A, 'd1', 4.0)
c.close()
u = cf.undo(r['change_id'])
c = db.connect()
d1 = c.execute("SELECT review FROM holding_assets WHERE asset_id='d1'").fetchone()[0]
back = c.execute("SELECT status, decision FROM inventory_changes WHERE asset_id='d1' AND change='unregistered'").fetchone()
c.close()
chk('with the price set back, Undo restores Not mine and its answer', u['ok'] and d1 == 'dismissed'
    and tuple(back) == ('done', 'not_mine') and holding('Sticker X')['buy_price'] == 1.0, (u, d1, back and tuple(back)))

# ── no old price, and an estimate ──
r = ia.add(A, [cp('y3', 'Case Y')], 0.3)
chk('with no old price the typed price applies to every copy', r['ok'] and holding('Case Y')['buy_price'] == 0.3
    and holding('Case Y')['quantity'] == 3)
r = ia.add(A, [cp('zb', 'Case Z')], 1.5)
chk('an estimate averaged with a typed price stays an estimate', r['ok'] and holding('Case Z')['buy_price'] == 1.0
    and holding('Case Z')['cost_state'] == 'estimate', holding('Case Z'))
r = ia.add(A, [cp('w1', 'Brand New Item', name='Brand New Item', type='Sticker', icon='ic', marketable=True)], 0)
h = holding('Brand New Item')
chk('a new item makes its holding (free copies cost 0)', r['ok'] and h['quantity'] == 1 and h['buy_price'] == 0
    and h['type'] == 'Sticker' and h['icon'] == 'ic' and h['marketable'] == 1, h)
u = cf.undo(r['change_id'])
chk('Undo of a new item leaves its holding empty, with no price', u['ok'] and holding('Brand New Item')['quantity'] == 0
    and holding('Brand New Item')['buy_price'] is None)

# ── routes ──
st_code, _, raw = pfapp.dispatch('GET', '/api/inventory/status?steamid=' + A, b'', {})
j = json.loads(raw)
chk('GET /api/inventory/status answers', st_code == 200 and j['data']['assets'].get('y3') == 'counted', st_code)
st_code, _, raw = pfapp.dispatch('GET', '/api/inventory/status?steamid=abc', b'', {})
chk('GET /api/inventory/status refuses a bad steamid', st_code == 400, st_code)
body = json.dumps({'steamid': A, 'copies': [cp('b1')], 'price': 2, 'dry_run': True}).encode()
st_code, _, raw = pfapp.dispatch('POST', '/api/inventory/add', body, {'Content-Type': 'application/json'})
chk('POST /api/inventory/add dry run answers', st_code == 200 and json.loads(raw)['data']['will_be']['buy_price'] == 1.25,
    raw[:200])
body = json.dumps({'steamid': A, 'copies': [cp('c1')], 'price': 2}).encode()
st_code, _, raw = pfapp.dispatch('POST', '/api/inventory/add', body, {'Content-Type': 'application/json'})
chk('POST /api/inventory/add refuses an already-counted copy (409)', st_code == 409, (st_code, raw[:200]))

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
