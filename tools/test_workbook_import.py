#!/usr/bin/env python3
"""Phase 7: the 5 Aug workbook brought into the Portfolio.

Builds a throwaway Portfolio DB with two accounts and checks:
  * import_workbook --apply adds only the missing copies, as stored copies
    on the plan's account, with the charm patterns; Steam's higher counts
    and items the workbook does not have are left alone;
  * every workbook cost replaces the cost (recorded ones too), the
    "estimated" mark goes, and a cost already right only loses its mark;
  * a second --apply is refused;
  * a complete Steam read keeps the stored copies (same quantities, no
    "gone" changes);
  * patterns come back from list_holdings();
  * a copy Steam's history says was taken out of a Storage Unit stands for
    one stored copy (no double count), shows in the Changes view, and Undo
    counts the stored copy again, never redone by itself;
  * revert() of an applied proposal brings the "estimated" mark back;
  * --undo returns costs, marks and quantities to before the import.

    python -X utf8 tools/test_workbook_import.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='workbook-import-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ['TRACK2P_DATA'] = TMP
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import clock, db  # noqa: E402
from portfolio import confirmations as cf, corrections, holdings  # noqa: E402
from tools import import_workbook as iw  # noqa: E402

fails = []
T = [1_790_000_000]
clock.now = lambda: T[0]


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


A = '76561198000000001'     # the default account in the plan
B = '76561198000000002'


def item(aid, name, seed=None, fl=None):
    return {'asset_id': aid, 'market_hash_name': name, 'name': name, 'type': None, 'float': fl, 'paint_seed': seed,
            'marketable': True, 'tradable': True}


READ_A = [item('a1', 'Fever Case'), item('a2', 'Fever Case'), item('a3', 'Fever Case'),
          item('a10', 'Charm | Disco MAC', seed=56997),
          item('a20', 'AK-47 | Slate (Field-Tested)', fl=0.2), item('a21', 'AK-47 | Slate (Field-Tested)', fl=0.3)] + \
         [item(f's{n}', 'Snakebite Case') for n in range(5)] + [item('k1', 'Kept Only Live')]
READ_B = [item('b1', 'Fever Case'), item('b2', 'Sticker | Y')]


def q(name, sid=None):
    conn = db.connect()
    try:
        sql, args = 'SELECT COALESCE(SUM(quantity),0) AS n FROM holdings WHERE market_hash_name=?', [name]
        if sid:
            sql += ' AND steamid=?'
            args.append(sid)
        return conn.execute(sql, args).fetchone()['n']
    finally:
        conn.close()


def h(name, sid):
    conn = db.connect()
    try:
        return dict(conn.execute('SELECT * FROM holdings WHERE market_hash_name=? AND steamid=?', (name, sid)).fetchone())
    finally:
        conn.close()


def set_cost(name, sid, price, state):
    """A cost on every counted copy (platform step 1: costs are per copy)."""
    from portfolio import copy_costs
    conn = db.connect()
    try:
        with conn:
            hid = conn.execute('SELECT id FROM holdings WHERE market_hash_name=? AND steamid=?', (name, sid)).fetchone()[0]
            if state == 'estimate':
                copy_costs.set_estimates(conn, {(c['steamid'], c['asset_id']): (price, 'GBP')
                                                for c in copy_costs.held_copies(conn, hid)})
            else:
                copy_costs.set_holding(conn, hid, price, 'GBP', 'typed', confirm=True)
    finally:
        conn.close()


db.init()
db.set_setting('changes.auto', '0')    # platform step 1: answers are automatic; off here to see the questions
conn = db.connect()
with conn:
    conn.executemany('INSERT INTO accounts (steamid, account_name, added_at, updated_at) VALUES (?,?,?,?)',
                     [(A, 'main', T[0], T[0]), (B, 'second', T[0], T[0])])
conn.close()
holdings.apply_inventory(A, READ_A, complete=True)     # baselines
holdings.apply_inventory(B, READ_B, complete=True)
set_cost('AK-47 | Slate (Field-Tested)', A, 5.00, None)     # a recorded cost
set_cost('Fever Case', A, 0.70, 'estimate')
set_cost('Fever Case', B, 0.65, 'estimate')
set_cost('Sticker | Y', B, 0.10, 'estimate')                # already the workbook cost
set_cost('Kept Only Live', A, 1.00, None)

PLAN = {'workbook_sha256': 'test', 'items': [
    {'name': 'Fever Case', 'workbook_qty': 10, 'account': A, 'cost_each': 0.5},
    {'name': 'Charm | Disco MAC', 'workbook_qty': 3, 'account': A, 'cost_each': 0.52,
     'patterns_added': [70415, 649], 'patterns_not_placed': [2677]},
    {'name': 'AK-47 | Slate (Field-Tested)', 'workbook_qty': 2, 'account': A, 'cost_each': 3.0},
    {'name': 'Snakebite Case', 'workbook_qty': 2, 'account': A, 'cost_each': 0.4},
    {'name': 'Sticker | New | Cologne 2026', 'workbook_qty': 5, 'account': A, 'cost_each': 0.02},
    {'name': 'Sticker | Y', 'workbook_qty': 1, 'account': B, 'cost_each': 0.1},
    {'name': 'USP-S | 27 (Factory New)', 'workbook_qty': 2, 'account': A, 'cost_each': None},
]}

print('apply')
T[0] += 100
res = iw.apply(PLAN)
chk('apply ok', res['ok'], res)
chk('copies added: 6 Fever + 2 Disco + 5 sticker + 2 USP', res['copies_added'] == 15, res['copies_added'])
chk('Fever Case: 10 in all, the 6 added on the plan account', q('Fever Case') == 10 and q('Fever Case', A) == 9
    and q('Fever Case', B) == 1, (q('Fever Case', A), q('Fever Case', B)))
chk('Steam counts more: Snakebite stays 5', q('Snakebite Case') == 5)
chk('AK already 2: nothing added', q('AK-47 | Slate (Field-Tested)') == 2)
chk('new holding made with 5 copies', q('Sticker | New | Cologne 2026', A) == 5)
chk('new holding has the wear from its name', h('USP-S | 27 (Factory New)', A)['exterior'] == 'Factory New')
chk('live-only holding untouched', q('Kept Only Live') == 1 and h('Kept Only Live', A)['buy_price'] == 1.00)
chk('Fever both accounts at £0.50, not estimated',
    all(h('Fever Case', s)['buy_price'] == 0.5 and h('Fever Case', s)['cost_state'] is None for s in (A, B)))
chk('recorded cost replaced (AK £5.00 -> £3.00)', h('AK-47 | Slate (Field-Tested)', A)['buy_price'] == 3.0)
chk('Snakebite gets the workbook cost too', h('Snakebite Case', A)['buy_price'] == 0.4)
chk('cost already right: only the estimate mark goes',
    h('Sticker | Y', B)['buy_price'] == 0.1 and h('Sticker | Y', B)['cost_state'] is None, res['marks_cleared'])
chk('no cost in the workbook: copies added, cost left blank', h('USP-S | 27 (Factory New)', A)['buy_price'] is None)
chk('no problems in the import', not res['problems'], res['problems'])

again = iw.apply(PLAN)
chk('second apply refused', not again['ok'] and 'already' in again['error'], again)

disco = next(x for x in holdings.list_holdings(A) if x['market_hash_name'] == 'Charm | Disco MAC')
chk('patterns: the Steam copy and the two workbook copies', disco['patterns'] == [649, 56997, 70415], disco['patterns'])
chk('patterns on a holding without any are empty',
    next(x for x in holdings.list_holdings(A) if x['market_hash_name'] == 'Fever Case')['patterns'] == [])

print('a complete Steam read keeps the stored copies')
T[0] += 100
holdings.apply_inventory(A, READ_A, complete=True)
holdings.apply_inventory(B, READ_B, complete=True)
chk('quantities unchanged after the read', q('Fever Case') == 10 and q('Charm | Disco MAC') == 3
    and q('Sticker | New | Cologne 2026') == 5)
conn = db.connect()
gone = conn.execute("SELECT COUNT(*) AS n FROM inventory_changes WHERE change='gone'").fetchone()['n']
conn.close()
chk('no "gone" changes for workbook copies', gone == 0, gone)

print('a copy taken out of a Storage Unit (full build, 19 Oct: information only; a Storage Unit read settles it)')
T[0] += 3600
conn = db.connect()
with conn:
    conn.execute("INSERT INTO inv_events (steamid, event_ts, kind, description, items_out, items_in, dedup_key, "
                 "fetched_ts) VALUES (?,?,'storage_return','Retrieved from storage unit','[]',?,'t1',?)",
                 (A, T[0] - 60, json.dumps(['Fever Case']), T[0]))
conn.close()
holdings.apply_inventory(A, READ_A + [item('new1', 'Fever Case')], complete=True)
chk('the new copy counts beside the stored ones', q('Fever Case', A) == 10)
cf.refresh()
conn = db.connect()
row = dict(conn.execute("SELECT * FROM inventory_changes WHERE asset_id='new1'").fetchone())
retired = conn.execute('SELECT asset_id, origin FROM holding_assets WHERE storage_retired_by=?', ('new1',)).fetchall()
conn.close()
chk("nothing is inferred from Steam's history: no stored copy stops counting", q('Fever Case', A) == 10 and not retired,
    (q('Fever Case', A), [dict(r) for r in retired]))
chk('the arrival is information, not an answer', row['status'] == 'info' and row['decision'] is None, row['status'])
v = cf.view()
chk('Changes says one came out of a Storage Unit since the last read', v['storage']['out_of'] == 1
    and v['storage']['into'] == 0 and v['storage']['items'] == [], v['storage'])

print('revert brings the estimate mark back')
c = next(x for x in corrections.listing('import', 'applied') if x['holding_id'] == h('Fever Case', B)['id'])
chk('revert ok', corrections.revert(c['id'])['ok'])
fb = h('Fever Case', B)
chk('Fever (B) back to £0.65 estimated', fb['buy_price'] == 0.65 and fb['cost_state'] == 'estimate', fb)

print('undo the import')
u = iw.undo()
chk('undo ok', u['ok'], u)
chk('workbook copies removed: Fever back to 3 + 1 + the arrival', q('Fever Case', A) == 4 and q('Fever Case', B) == 1,
    (q('Fever Case', A), q('Fever Case', B)))
chk('Disco back to the Steam copy', q('Charm | Disco MAC') == 1)
chk('new holdings empty (hidden)', q('Sticker | New | Cologne 2026') == 0)
chk('recorded cost back (AK £5.00)', h('AK-47 | Slate (Field-Tested)', A)['buy_price'] == 5.0
    and h('AK-47 | Slate (Field-Tested)', A)['cost_state'] is None)
chk('estimate back (Fever A £0.70 estimated)',
    h('Fever Case', A)['buy_price'] == 0.7 and h('Fever Case', A)['cost_state'] == 'estimate', h('Fever Case', A))
chk('mark back (Sticker Y estimated)', h('Sticker | Y', B)['cost_state'] == 'estimate')
chk('log kept as undone', any(n.startswith('workbook-import.undone-') for n in os.listdir(TMP)))
chk('apply works again after undo', iw.apply(PLAN)['ok'])

print('replace: the Portfolio becomes exactly the workbook, for now')
from core import fetch_mode  # noqa: E402


def book():
    conn = db.connect()
    try:
        return {(r['steamid'], r['market_hash_name']): (r['quantity'], r['buy_price'], r['cost_state'])
                for r in conn.execute('SELECT steamid, market_hash_name, quantity, buy_price, cost_state FROM holdings')}
    finally:
        conn.close()


def count(table, where=''):
    conn = db.connect()
    try:
        return conn.execute(f'SELECT COUNT(*) AS n FROM {table} {where}').fetchone()['n']
    finally:
        conn.close()


before_replace = book()
mode_before = fetch_mode.mode()
chk('there is history to delete', count('inventory_changes') > 0 and count('inv_events') > 0)
T[0] += 100
r = iw.replace(PLAN)
chk('replace ok', r['ok'], {k: r[k] for k in ('copies_added', 'problems', 'deleted') if k in r})
chk('snapshot written', os.path.isfile(r['snapshot']) and os.path.basename(r['snapshot']).startswith(
    'portfolio-before-workbook-'))
after = {k: v for k, v in book().items() if v[0] > 0}
chk('only workbook items are held', {n for _, n in after} == {i['name'] for i in PLAN['items']}, sorted(after))
chk('each at its workbook count, on the plan account',
    all(after.get((i['account'], i['name']), (None,))[0] == i['workbook_qty'] for i in PLAN['items']),
    {n: v[0] for (_, n), v in after.items()})
chk('Steam counted 5 Snakebite: now the workbook 2', after[(A, 'Snakebite Case')][0] == 2)
chk('workbook costs, nothing marked',
    all(after[(i['account'], i['name'])][1] == i['cost_each'] and after[(i['account'], i['name'])][2] is None
        for i in PLAN['items']))
disco = next(x for x in holdings.list_holdings(A) if x['market_hash_name'] == 'Charm | Disco MAC')
chk('all three charm patterns placed', disco['patterns'] == [649, 2677, 70415], disco['patterns'])
chk('history deleted', count('inventory_changes') == 0 and count('inv_events') == 0)
chk('read markers deleted (next read is a new baseline)',
    count('app_settings', "WHERE key LIKE 'inventory.complete.%' OR key LIKE 'inventory.daily.%'") == 0)
chk('accounts kept', count('accounts') == 2)
chk('Steam-off set', fetch_mode.mode() == fetch_mode.STEAM_OFF, fetch_mode.mode())
un = iw.undo()
chk('--undo points to --restore after a replace', not un['ok'] and '--restore' in un['error'], un)
rs = iw.restore(r['snapshot'])
chk('restore ok', rs['ok'], rs)
chk('restore: every holding back as before the replace', book() == before_replace)
chk('restore: history back', count('inventory_changes') > 0 and count('inv_events') > 0)
chk('restore: fetch mode as before', fetch_mode.mode() == mode_before, (fetch_mode.mode(), mode_before))

print('set aside: the old items wait in Changes, the Portfolio shows the workbook')
conn = db.connect()
with conn:                                   # start from the Steam-only book
    conn.execute("DELETE FROM holding_assets WHERE origin='workbook'")
    for sid in (A, B):
        holdings.recount(conn, sid)
conn.close()
before_aside = book()
held_before = sum(v[0] for v in before_aside.values())
open_before = count('inventory_changes', "WHERE change='gone' AND status='open'")
T[0] += 100
sa = iw.set_aside(PLAN)
chk('set aside ok', sa['ok'], {k: sa.get(k) for k in ('set_aside', 'problems', 'error')})
chk('every held copy set aside', sa['set_aside'] == held_before, (sa['set_aside'], held_before))
now_book = {k: v for k, v in book().items() if v[0] > 0}
chk('the Portfolio is exactly the workbook',
    {(i['account'], i['name']): i['workbook_qty'] for i in PLAN['items']} == {k: v[0] for k, v in now_book.items()},
    {k[1]: v[0] for k, v in now_book.items()})
chk('Steam counted 5 Snakebite: the Portfolio shows the workbook 2', now_book[(A, 'Snakebite Case')][0] == 2)
chk('an old item not in the workbook: hidden, its cost kept',
    book()[(A, 'Kept Only Live')][0] == 0 and book()[(A, 'Kept Only Live')][1] == 1.00)
cf.refresh()
v = cf.view()
unexpl = next(g for g in v['groups'] if g['key'] == 'unexplained')
chk('the old copies wait in "Left with no explanation"', unexpl['count'] == open_before + held_before,
    (unexpl['count'], open_before, held_before))
chk('a refresh puts none back by itself', sum(x[0] for x in book().values()) == sum(i['workbook_qty']
                                                                                  for i in PLAN['items']))
keep = next(it for it in unexpl['items'] if it['name'] == 'Kept Only Live')
chk('In storage keeps an old copy', cf.act(keep['id'], 'storage')['ok'] and book()[(A, 'Kept Only Live')][0] == 1)
gone = next(it for it in unexpl['items'] if it['name'] == 'Snakebite Case')
chk('Ignore lets one go', cf.act(gone['id'], 'ignore')['ok'] and book()[(A, 'Snakebite Case')][0] == 2)
un = iw.undo()
chk('--undo points to --restore after a set aside', not un['ok'] and '--restore' in un['error'], un)
rs = iw.restore(sa['snapshot'])
chk('restore: back to before the set aside', rs['ok'] and book() == before_aside)

print('link Steam: the Portfolio is the workbook, Steam copies take the place of workbook copies')


def qty(name, sid=None):
    return sum(v[0] for (s, n), v in book().items() if n == name and (sid is None or s == sid))


def review(aid):
    conn = db.connect()
    try:
        return conn.execute('SELECT review FROM holding_assets WHERE asset_id=?', (aid,)).fetchone()['review']
    finally:
        conn.close()


def group(key):
    cf.refresh()
    return next(g for g in cf.view()['groups'] if g['key'] == key)


T[0] += 100
sa2 = iw.set_aside(PLAN)
aside_n = count('inventory_changes', "WHERE change='gone' AND status='open'")
T[0] += 100
ln = iw.link_steam(PLAN)
chk('link ok', ln['ok'], {k: ln.get(k) for k in ('error', 'aside_entries_removed', 'matched', 'problems')})
chk('the set-aside entries are gone from Changes',
    count('inventory_changes', "WHERE change='gone' AND status='open'") == aside_n - ln['aside_entries_removed']
    and ln['aside_entries_removed'] == sa2['set_aside'], (aside_n, ln['aside_entries_removed']))
chk('every workbook item at its workbook count', all(qty(i['name']) == i['workbook_qty'] for i in PLAN['items']),
    {i['name']: qty(i['name']) for i in PLAN['items']})
chk("a Steam copy on the other account takes a workbook copy's place there", qty('Fever Case', B) == 1
    and qty('Fever Case', A) == 9)
chk("that account's holding gets the workbook price", h('Fever Case', B)['buy_price'] == 0.5
    and h('Fever Case', B)['cost_state'] is None, h('Fever Case', B))
# owner, 20 Oct (portfolio/copy_guard.py): nothing is hidden any more; what the workbook does not cover is asked
# (and, with the questions answered by themselves on, counted at once)
chk('Steam had 5 Snakebite, the workbook 2: 2 counted, 3 asked (no longer hidden)',
    qty('Snakebite Case') == 2 and sorted(review(f's{n}') or '-' for n in range(5)).count('pending') == 3)
chk('an item not in the workbook is asked, not hidden', qty('Kept Only Live') == 0 and review('k1') == 'pending'
    and group('unregistered')['count'] == 4)
disco = next(x for x in holdings.list_holdings(A) if x['market_hash_name'] == 'Charm | Disco MAC')
chk("the charm's Steam copy keeps its pattern", 56997 in disco['patterns'] and len(disco['patterns']) == 3,
    disco['patterns'])
chk('--link-steam only once', not iw.link_steam(PLAN)['ok'])

print('tomorrow: a new item and an extra copy are flagged, nothing else moves')
T[0] += 86400
READ_A2 = READ_A + [item('new1', 'Fever Case'), item('n1', 'Brand New Item'), item('s5', 'Snakebite Case')]
holdings.apply_inventory(A, READ_A2, complete=True)
g = group('unregistered')
chk('two more copies asked in "Not in your 5 Aug workbook"', g['count'] == 6
    and {it['name'] for it in g['items']} == {'Brand New Item', 'Snakebite Case', 'Kept Only Live'},
    [it['name'] for it in g['items']])
chk('not counted while asked', qty('Brand New Item') == 0 and qty('Snakebite Case') == 2)
chk('every workbook item still at its count', all(qty(i['name']) == i['workbook_qty'] for i in PLAN['items']))
n1 = next(it for it in g['items'] if it['name'] == 'Brand New Item')
s5 = next(it for it in g['items'] if it['name'] == 'Snakebite Case' and it['asset_id'] == 's5')
chk('Keep counts it', cf.act(n1['id'], 'keep')['ok'] and qty('Brand New Item') == 1 and review('n1') == 'kept')
chk('Not mine hides it', cf.act(s5['id'], 'not_mine')['ok'] and qty('Snakebite Case') == 2
    and review('s5') == 'dismissed')
chk('Keep is refused on other changes', not cf.act(next(
    r['id'] for r in cf.view()['answered'] if r['name'] == 'Brand New Item'), 'keep')['ok'])
chk('undo asks again', cf.undo(s5['id'])['ok'] and review('s5') == 'pending' and group('unregistered')['count'] == 5)
chk('a second read asks nothing new', (holdings.apply_inventory(A, READ_A2, complete=True), group('unregistered'))[1][
    'count'] == 5)

print('copies leaving, a Storage Unit move and taking it out again')
T[0] += 3600
READ_A3 = [x for x in READ_A2 if x['asset_id'] not in ('a1', 's4')]
holdings.apply_inventory(A, READ_A3, complete=True)
conn = db.connect()
asked = {r['asset_id'] for r in conn.execute("SELECT asset_id FROM inventory_changes WHERE change='gone' "
                                             "AND status='open' AND noticed_at=?", (T[0],))}
conn.close()
chk('a matched copy leaving is asked and stops counting', 'a1' in asked and qty('Fever Case') == 9)
chk('a hidden copy leaving asks nothing', 's4' not in asked)
T[0] += 3600
conn = db.connect()
with conn:
    conn.execute("INSERT INTO inv_events (steamid, event_ts, kind, description, items_out, items_in, dedup_key, "
                 "fetched_ts) VALUES (?,?,'storage_unit','Moved to storage unit',?,'[]','t2',?)",
                 (A, T[0] - 60, json.dumps(['Fever Case']), T[0]))
conn.close()
READ_A4 = [x for x in READ_A3 if x['asset_id'] != 'a2']
holdings.apply_inventory(A, READ_A4, complete=True)
cf.refresh()
conn = db.connect()
moves = [dict(r) for r in conn.execute("SELECT * FROM inventory_changes WHERE change='gone' AND cls='storage'")]
conn.close()
chk("a move Steam's history names (matched to the oldest Fever Case that left): information, not counted until a "
    "read finds it", moves and all(m['status'] == 'info' and m['decision'] is None for m in moves)
    and qty('Fever Case') == 8, ([(m['asset_id'], m['status']) for m in moves], qty('Fever Case')))
chk('... and nothing is asked about it', not {m['id'] for m in moves}
    & {it.get('id') for g in cf.view()['groups'] for it in g['items']})
T[0] += 3600
conn = db.connect()
with conn:
    conn.execute("INSERT INTO inv_events (steamid, event_ts, kind, description, items_out, items_in, dedup_key, "
                 "fetched_ts) VALUES (?,?,'storage_return','Retrieved from storage unit','[]',?,'t3',?)",
                 (A, T[0] - 60, json.dumps(['Fever Case']), T[0]))
conn.close()
holdings.apply_inventory(A, READ_A4 + [item('r1', 'Fever Case')], complete=True)
cf.refresh()
conn = db.connect()
rrow = dict(conn.execute("SELECT * FROM inventory_changes WHERE asset_id='r1' AND change='arrived'").fetchone())
handed = [r[0] for r in conn.execute("SELECT asset_id FROM holding_assets WHERE storage_retired_by='r1' "
                                     "AND origin IS NULL AND in_storage=0")]
conn.close()
chk("taken out again: information; no stored copy hands its place over by inference",
    rrow['status'] == 'info' and rrow['decision'] is None and not handed, (rrow['status'], handed))
chk('... the copies count as Steam shows them until a Storage Unit read (a2 in a unit is not counted yet)',
    qty('Fever Case') == 8, qty('Fever Case'))
v = cf.view()
chk("Changes says what Steam's history named since the last read", v['storage']['into'] >= 1
    and v['storage']['out_of'] >= 1, v['storage'])

print('restore after the link')
rs = iw.restore(ln['snapshot'])
chk('restore: back to the set-aside state', rs['ok'] and count('inventory_changes', "WHERE change='gone' AND "
                                                                                   "status='open'") == aside_n)

print()
print('FAILED: ' + ', '.join(fails) if fails else 'all passed')
sys.exit(1 if fails else 0)
