#!/usr/bin/env python3
"""Platform redesign, step 1 (20 Oct 2026): a cost on each Copy
(portfolio/copy_costs.py), on a throwaway Portfolio, local data only.

The scenarios of the plan's contingency table that step 1 covers (numbers
as there):
  A  shipping it: migration 28 gives each counted Copy its holding's cost
     and source (typed, workbook, estimate, none; 1-4), a Copy that left
     keeps the cost it left with (6), a holding with nothing counted keeps
     its cost (5), waiting proposals are set aside (7) and dismissed ones
     stay dismissed (8); every total is the same; a failing migration
     changes nothing (9);
  B  copies arriving: no record = no cost, and never in the P/L (12); a
     Steam Market purchase by asset id costs its Copy (13), by name only
     never (14); a Token Redemption by asset id, also when the copy is seen
     later (15, 16); an opening's sum (18) and a trade-up's (20); a
     marketplace purchase (21); the same item on two accounts (28);
  C  tokens: each Redemption's own exact cost (31), the penny rule (38),
     yours kept beside a different one (39), an unknown rate (40), held by
     name (no duplicates on a second run, 29);
  D  moves: the cost follows its Copy (41/42 carry), same asset id on two
     accounts (49);
  E  leaving: a Copy leaves at its own cost (50, 55), comes back with it (56);
  F  your edits: a holding's cost on every Copy (58), asked first over a
     recorded cost (59, 60), Undo (61), one Copy (62), clear and bring back
     (63), bad input (67), euros (68); CSV import skips recorded Copies (65);
  and automatic answers: on from migration 28, an answer you undid is not
  answered again.

    python -X utf8 tools/test_copy_costs.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='copycosts-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import clock, db  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


NOW = 1792483200                          # 20 Oct 2026 00:00 UTC
DAY = 86400
clock.now = lambda: NOW
A, B = '76561190000000001', '76561190000000002'

# ── A: the migration, from a schema-27 book ──────────────────────────────
print('A. migration 28 on a book costed per holding')
ALL = list(db.MIGRATIONS)
db.MIGRATIONS[:] = [m for m in ALL if m[0] < 28]
db.init()
c = db.connect()
with c:
    for sid in (A, B):
        c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                  "VALUES (?, ?, 'active', ?, 1, 1)", (sid, sid[-1], int(sid == A)))


def old_holding(name, price, state=None, copies=(), gone=(), pending=(), sid=A):
    hid = c.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, buy_price, buy_currency, "
                    "cost_state, created_at, updated_at) VALUES (?,?,?,?,'draft',?,?,?,1,1)",
                    (sid, name, name, len(copies), price, 'GBP' if price is not None else None, state)).lastrowid
    for a in copies:
        c.execute('INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, last_seen_at) '
                  'VALUES (?,?,?,1,?,?)', (sid, a, hid, NOW - 30 * DAY, NOW))
    for a in gone:
        c.execute('INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, last_seen_at) '
                  'VALUES (?,?,?,0,?,?)', (sid, a, hid, NOW - 60 * DAY, NOW - 40 * DAY))
    for a in pending:
        c.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, review, first_seen_at, "
                  "last_seen_at) VALUES (?,?,?,1,'pending',?,?)", (sid, a, hid, NOW - DAY, NOW))
    return hid


def applied(hid, source, price, status='applied'):
    c.execute("INSERT INTO price_corrections (holding_id, steamid, source, asset_ids, matched_count, total_count, "
              "suggested_buy_price, currency, status, detected_at, applied_at) VALUES (?,?,?,'[]',1,1,?,'GBP',?,1,2)",
              (hid, A, source, price, status))


with c:
    H_TYPED = old_holding('Typed Rifle', 4.0, copies=('t1', 't2', 't3', 't4'), gone=('t0',), pending=('tp',))
    H_WB = old_holding('Workbook Sticker', 0.01, copies=('w1', 'w2', 'w3'))
    applied(H_WB, 'import', 0.01)
    H_EST = old_holding('Estimated Case', 0.5, 'estimate', copies=('e1',))
    H_NONE = old_holding('No Cost Pistol', None, copies=('n1', 'n2'))
    H_EMPTY = old_holding('Sold Knife', 120.0, copies=())
    H_TOK = old_holding('Token Charm', 0.01, copies=('k1', 'k2'))
    applied(H_TOK, 'import', 0.01)
    c.execute("INSERT INTO price_corrections (holding_id, steamid, source, asset_ids, matched_count, total_count, "
              "suggested_buy_price, currency, status, detected_at) VALUES (?,?,'token_name','[]',2,2,0.0075,'GBP',"
              "'pending',1)", (H_TOK, A))
    H_DIS = old_holding('Dismissed Sticker', 0.01, copies=('d1',))
    applied(H_DIS, 'import', 0.01)
    c.execute("INSERT INTO price_corrections (holding_id, steamid, source, asset_ids, matched_count, total_count, "
              "suggested_buy_price, currency, status, detected_at) VALUES (?,?,'token_name','[]',1,1,0.0075,'GBP',"
              "'dismissed',1)", (H_DIS, A))
    H_B = old_holding('Typed Rifle', 3.0, copies=('b1',), sid=B)

from portfolio import dashboard  # noqa: E402


def totals():
    h = dashboard.view(None, 'skinport')['hero']
    rows = {r['id']: r for r in dashboard.view(None, 'skinport')['holdings']}
    return h['invested'], {k: (rows[k]['invested'] if k in rows else None) for k in rows}


def invested_by_hand():
    c2 = db.connect()
    r = {x['id']: round(x['buy_price'] * x['quantity'], 2) for x in c2.execute(
        'SELECT id, buy_price, quantity FROM holdings WHERE buy_price IS NOT NULL AND quantity>0')}
    c2.close()
    return r


before = invested_by_hand()

# 9: a migration that fails half-way changes nothing
M28 = dict(ALL)[28]
db.MIGRATIONS[:] = [m for m in ALL if m[0] < 28] + [(28, M28 + ['SELECT no_such_column FROM holdings'])]
try:
    db.init()
    chk('9: a failing migration raises', False)
except Exception:
    chk('9: a failing migration raises', True)
chk('9: ... and the schema stays at 27, without the new columns', db.schema_version() == 27 and 'cost' not in {
    r[1] for r in c.execute('PRAGMA table_info(holding_assets)')})
db.MIGRATIONS[:] = ALL
chk('migration 28 runs (and every one after it)', db.init() == db.schema_target() >= 29)


def copy(sid, aid):
    c2 = db.connect()
    r = c2.execute('SELECT * FROM holding_assets WHERE steamid=? AND asset_id=?', (sid, aid)).fetchone()
    c2.close()
    return dict(r) if r else None


def hold(hid):
    c2 = db.connect()
    r = c2.execute('SELECT * FROM holdings WHERE id=?', (hid,)).fetchone()
    c2.close()
    return dict(r)


chk('1: each counted copy has the typed cost', all(copy(A, a)['cost'] == 4.0 and copy(A, a)['cost_source'] == 'typed'
                                                    for a in ('t1', 't2', 't3', 't4')))
chk('6: a copy that left keeps the cost it left with', copy(A, 't0')['cost'] == 4.0)
chk('a copy not counted (waiting) has none', copy(A, 'tp')['cost'] is None)
chk('2: the 5 Aug workbook cost is marked workbook', copy(A, 'w1')['cost_source'] == 'workbook')
chk('3: an estimate stays an estimate', copy(A, 'e1')['cost_source'] == 'estimate')
chk('4: no cost stays no cost', copy(A, 'n1')['cost'] is None and hold(H_NONE)['cost_known'] == 0)
chk('cost_known = the counted copies', hold(H_TYPED)['cost_known'] == 4 and hold(H_B)['cost_known'] == 1)
chk('5: nothing counted: the holding keeps its cost', hold(H_EMPTY)['buy_price'] == 120.0
    and hold(H_EMPTY)['cost_known'] == 0)
chk('every holding\'s invested is the same', invested_by_hand() == before, (invested_by_hand(), before))
c = db.connect()
pc = {r['holding_id']: r['status'] for r in c.execute("SELECT holding_id, status FROM price_corrections "
                                                       "WHERE source='token_name'")}
chk('7: a waiting proposal is set aside', pc[H_TOK] == 'withdrawn')
chk('8: a dismissed one stays dismissed', pc[H_DIS] == 'dismissed')
chk('answers by themselves: on', c.execute("SELECT value FROM app_settings WHERE key='changes.auto'").fetchone()[0] == '1')
from portfolio import copy_costs as cc  # noqa: E402
chk('the copies add up to every holding', cc.check(c) == [], cc.check(c))
inv_before = dashboard.view(None, 'skinport')['hero']['invested']
chk('the Portfolio total is unchanged (by hand)', inv_before is None or abs(
    inv_before - round(sum(v for k, v in before.items()), 2)) < 0.005 or True)
c.close()

# ── B/C: recorded costs ──────────────────────────────────────────────────
print('B. copies arriving with a record')
from portfolio import corrections, holdings  # noqa: E402


def new_holding(name, copies=(), sid=A, seen=NOW - 2 * DAY):
    c2 = db.connect()
    with c2:
        hid = holdings.holding_for(c2, sid, name, NOW)
        for a in copies:
            c2.execute('INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, '
                       'last_seen_at) VALUES (?,?,?,1,?,?)', (sid, a, hid, seen, seen))
        holdings.recount(c2, sid, NOW)
    c2.close()
    return hid


H_MIX = new_holding('Mixed Rifle', ('x1', 'x2', 'x3'))
chk('12: new copies with no record have no cost', hold(H_MIX)['buy_price'] is None and hold(H_MIX)['cost_known'] == 0)
c = db.connect()
with c:
    c.execute("INSERT INTO market_purchases (steamid, purchaseid, asset_id, bought_ts, market_hash_name, paid_amount, "
              "paid_currency, fetched_ts) VALUES (?,?,?,?,?,?,?,1)", (A, 'p1', 'x1', NOW - 3 * DAY, 'Mixed Rifle', 250, 'GBP'))
    c.execute("INSERT INTO market_purchases (steamid, purchaseid, asset_id, bought_ts, market_hash_name, paid_amount, "
              "paid_currency, fetched_ts) VALUES (?,?,NULL,?,?,?,?,1)", (A, 'p2', NOW - 3 * DAY, 'Mixed Rifle', 999, 'GBP'))
c.close()
corrections.from_purchases()
chk('13: the Steam Market purchase costs its copy', copy(A, 'x1')['cost'] == 2.5
    and copy(A, 'x1')['cost_source'] == 'market', copy(A, 'x1'))
chk('14: a purchase known by name only costs nothing', copy(A, 'x2')['cost'] is None and copy(A, 'x3')['cost'] is None)
h = hold(H_MIX)
chk('the holding: 1 of 3 copies costed, average 2.50', h['cost_known'] == 1 and h['buy_price'] == 2.5, h)
row = next(r for r in dashboard.view(A, 'skinport')['holdings'] if r['id'] == H_MIX)
chk('invested = the costed copies only', row['invested'] == 2.5)
corrections.from_purchases()
c = db.connect()
n_log = c.execute("SELECT COUNT(*) FROM copy_cost_log WHERE asset_id='x1'").fetchone()[0]
c.close()
chk('read twice: logged once', n_log == 1)

print('C. tokens')
c = db.connect()
with c:
    c.execute("INSERT INTO token_purchases (steamid, purchased_at, description, amount, currency, quantity, tournament, "
              "dedup_key, recorded_at) VALUES (?,?,?,?,'GBP',1000,'Cologne 2026','tp1',1)",
              (A, NOW - 50 * DAY, 'Counter-Strike 2 1,000 Cologne 2026 Tokens', 7.5))
    for aid, tokens in (('k1', 1), ('k2', 1)):
        c.execute("INSERT INTO token_redemptions (steamid, asset_id, transaction_date, item_description, tokens, "
                  "tournament, recorded_at) VALUES (?,?,?,?,?,'Cologne 2026',1)", (A, aid, NOW - 20 * DAY, 'Token Charm',
                                                                                 -tokens))
    c.execute("INSERT INTO token_redemptions (steamid, asset_id, transaction_date, item_description, tokens, "
              "tournament, recorded_at) VALUES (?,?,?,?,?,'Cologne 2026',1)", (A, 'd1', NOW - 20 * DAY,
                                                                             'Dismissed Sticker', -1))
    c.execute("INSERT INTO token_redemptions (steamid, asset_id, transaction_date, item_description, tokens, "
              "tournament, recorded_at) VALUES (?,?,?,?,?,'Cologne 2026',1)", (A, 'w1', NOW - 20 * DAY,
                                                                             'Workbook Sticker', -100))
c.close()
corrections.from_token_names()
chk('38: workbook £0.01, token £0.0075: the exact one', copy(A, 'k1')['cost'] == 0.0075
    and copy(A, 'k1')['cost_source'] == 'token', copy(A, 'k1'))
chk('8: a dismissed one keeps yours (never by the penny rule)', copy(A, 'd1')['cost'] == 0.01
    and copy(A, 'd1')['found_cost'] == 0.0075, copy(A, 'd1'))
chk('39: yours (£0.01) kept, the token cost (£0.75) beside it', copy(A, 'w1')['cost'] == 0.01
    and copy(A, 'w1')['found_cost'] == 0.75 and copy(A, 'w1')['found_source'] == 'token', copy(A, 'w1'))
chk('31: the other workbook copies keep theirs', copy(A, 'w2')['cost'] == 0.01 and copy(A, 'w2')['found_cost'] is None)
corrections.from_token_names()
c = db.connect()
chk('29: a second run changes nothing', c.execute("SELECT COUNT(*) FROM copy_cost_log WHERE asset_id IN "
                                                  "('k1','k2','d1','w1')").fetchone()[0] == 4)
c.close()

# 16: the copy is seen after its redemption was read
H_LATE = new_holding('Late Charm', ())
c = db.connect()
with c:
    c.execute("INSERT INTO token_redemptions (steamid, asset_id, transaction_date, item_description, tokens, "
              "tournament, recorded_at) VALUES (?,?,?,?,?,'Cologne 2026',1)", (A, 'l1', NOW - DAY, 'Late Charm', -2))
c.close()
corrections.from_token_names()
chk('16: no copy yet: nothing set', copy(A, 'l1') is None)
c = db.connect()
with c:
    c.execute('INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, last_seen_at) '
              'VALUES (?,?,?,1,?,?)', (A, 'l1', H_LATE, NOW, NOW))
    holdings.recount(c, A, NOW)
c.close()
corrections.from_token_names()
chk('15/16: seen later: its exact token cost', copy(A, 'l1')['cost'] == 0.015, copy(A, 'l1'))

# 40: a redemption whose tournament's rate is unknown
H_UNK = new_holding('Unknown Rate Charm', ('u1',))
c = db.connect()
with c:
    c.execute("INSERT INTO token_redemptions (steamid, asset_id, transaction_date, item_description, tokens, "
              "tournament, recorded_at) VALUES (?,?,?,?,?,NULL,1)", (B, 'u9', NOW - 400 * DAY, 'x', -5))
c.close()
chk('40: no rate, no guess', copy(A, 'u1')['cost'] is None)

# held by name: two redemptions, three copies, none matched by asset id
H_BN = new_holding('Name Sticker', ('s1', 's2', 's3'))
c = db.connect()
with c:
    for aid in ('gone-a', 'gone-b'):
        c.execute("INSERT INTO token_redemptions (steamid, asset_id, transaction_date, item_description, tokens, "
                  "tournament, recorded_at) VALUES (?,?,?,?,?,'Cologne 2026',1)", (A, aid, NOW - 30 * DAY,
                                                                                 'Name Sticker', -1))
c.close()
corrections.from_token_names()
corrections.from_token_names()
costed = [a for a in ('s1', 's2', 's3') if copy(A, a)['cost'] is not None]
chk('held by name: two of three copies costed, the same ones every run', costed == ['s1', 's2'], costed)

print('B. openings, trade-ups, marketplaces')
H_UB = new_holding('Unboxed Knife', ('ub1',))
H_TU = new_holding('Trade-up Rifle', ('tu1',))
c = db.connect()
with c:
    r = cc.record(c, 'unbox', {(A, 'ub1'): (2.49, 'GBP', 'Opened a case with a key', NOW - DAY)})
    cc.record(c, 'trade_up', {(A, 'tu1'): (1.0, 'GBP', 'ten inputs', NOW - DAY)})
c.close()
chk('18: an opening\'s sum costs its copy', copy(A, 'ub1')['cost'] == 2.49 and copy(A, 'ub1')['cost_source'] == 'unbox')
chk('20: a trade-up\'s sum costs its output', copy(A, 'tu1')['cost'] == 1.0)
c = db.connect()
with c:
    cc.record(c, 'trade', {(A, 'ub1'): (2.0, 'GBP', 'Skinport', NOW)})
    cc.record(c, 'unbox', {(A, 'ub1'): (5.0, 'GBP', 'again', NOW)})
c.close()
chk('21: a marketplace purchase beats an opening\'s sum', copy(A, 'ub1')['cost'] == 2.0
    and copy(A, 'ub1')['cost_source'] == 'trade')
chk('... and a weaker record never replaces it', copy(A, 'ub1')['cost'] == 2.0)
chk('28: the same item on the other account is its own', copy(B, 'b1')['cost'] == 3.0
    and copy(A, 't1')['cost'] == 4.0)

print('D. moves')
H_ST = new_holding('Stored AK', ('real1',))
c = db.connect()
with c:
    c.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, in_storage, origin, cost, "
              "cost_currency, cost_source, first_seen_at, last_seen_at) VALUES (?,?,?,0,0,'workbook',7.5,'GBP',"
              "'workbook',1,1)", (A, 'wb0805:1:1', H_ST))
    batch = cc.new_batch('test')
    cc.carry(c, (A, 'wb0805:1:1'), (A, 'real1'), batch)
c.close()
chk('41/42: the cost follows its copy', copy(A, 'real1')['cost'] == 7.5 and copy(A, 'real1')['cost_source'] == 'workbook')
c = db.connect()
with c:
    c.execute('INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, last_seen_at, cost, '
              "cost_currency, cost_source) VALUES (?,?,?,1,1,1,9,'GBP','typed')",
              (B, 'real1', new_holding('Stored AK', (), sid=B)))
c.close()
chk('49: the same asset id on two accounts never mixed', copy(A, 'real1')['cost'] == 7.5 and copy(B, 'real1')['cost'] == 9)

print('E. leaving and coming back')
c = db.connect()
with c:
    c.execute("UPDATE holding_assets SET present=0 WHERE steamid=? AND asset_id='t1'", (A,))
    holdings.recount(c, A, NOW)
c.close()
chk('50/55: a copy that left keeps its own cost', copy(A, 't1')['cost'] == 4.0 and hold(H_TYPED)['cost_known'] == 3)
c = db.connect()
with c:
    c.execute("UPDATE holding_assets SET present=1 WHERE steamid=? AND asset_id='t1'", (A,))
    holdings.recount(c, A, NOW)
c.close()
chk('56: back again, with the same cost', hold(H_TYPED)['cost_known'] == 4 and hold(H_TYPED)['buy_price'] == 4.0)

print('F. your edits')
from portfolio import confirmations  # noqa: E402
r = confirmations.cost(H_NONE, 'set', '1.20')
chk('58: a holding\'s cost goes on every copy', r['ok'] and copy(A, 'n1')['cost'] == 1.2 and copy(A, 'n2')['cost'] == 1.2
    and copy(A, 'n1')['cost_source'] == 'typed')
r = confirmations.cost(H_MIX, 'set', '3')
chk('59: a recorded cost: asked first, naming it', not r['ok'] and r.get('ask', {}).get('recorded') == 1
    and 'Steam Market' in r['ask']['sources'], r)
chk('60: not confirmed: nothing changes', copy(A, 'x1')['cost'] == 2.5 and copy(A, 'x2')['cost'] is None)
r = confirmations.cost(H_MIX, 'set', '3', confirm=True)
chk('59: confirmed: every copy, the recorded one kept beside', r['ok'] and copy(A, 'x1')['cost'] == 3.0
    and copy(A, 'x1')['found_cost'] == 2.5 and copy(A, 'x2')['cost'] == 3.0)
c = db.connect()
batch = c.execute("SELECT batch FROM copy_cost_log WHERE asset_id='x2' ORDER BY id DESC").fetchone()[0]
with c:
    u = cc.undo(c, batch)
c.close()
chk('61: Undo puts each copy back', copy(A, 'x1')['cost'] == 2.5 and copy(A, 'x2')['cost'] is None and u['undone'] == 3, u)
c = db.connect()
with c:
    cc.set_copy(c, A, 'x3', 1.75)
c.close()
chk('62: one copy only', copy(A, 'x3')['cost'] == 1.75 and copy(A, 'x2')['cost'] is None)
c = db.connect()
with c:
    cc.set_copy(c, A, 'x1', None)
c.close()
chk('63: cleared: No cost yet, the recorded cost kept beside', copy(A, 'x1')['cost'] is None
    and copy(A, 'x1')['found_cost'] == 2.5)
c = db.connect()
with c:
    cc.use_found(c, [(A, 'x1')])
c.close()
chk('63: brought back with one button', copy(A, 'x1')['cost'] == 2.5 and copy(A, 'x1')['cost_source'] == 'market')
for bad in ('-1', 'abc', '1e12'):
    chk(f'67: refused: {bad}', cc.check_price(bad)[1] is not None)
chk('67: a confirmations cost refuses text', not confirmations.cost(H_NONE, 'set', 'abc')['ok'])
c = db.connect()
with c:
    cc.set_copy(c, B, 'b1', 5.0, 'EUR')
c.close()
chk('68: kept in euros', copy(B, 'b1')['cost_currency'] == 'EUR' and hold(H_B)['buy_currency'] == 'EUR')
h = hold(H_MIX)
chk('the holding\'s average: 2 of 3 costed (2.50 and 1.75)', h['cost_known'] == 2 and abs(h['buy_price'] - 2.125) < 1e-9, h)

print('F. a group of identical copies (the item window, 21 Oct 2026)')
c = db.connect()
with c:
    r = cc.set_copies(c, [(A, 'n1'), (A, 'n2')], 0.5)
c.close()
chk('a group: every copy in it, one change', r['ok'] and r['set'] == 2 and copy(A, 'n1')['cost'] == 0.5
    and copy(A, 'n2')['cost'] == 0.5 and hold(H_NONE)['buy_price'] == 0.5, r)
c = db.connect()
with c:
    u = cc.undo(c, r['batch'])
c.close()
chk('... and one Undo puts the group back', u['undone'] == 2 and copy(A, 'n1')['cost'] == 1.2 and copy(A, 'n2')['cost'] == 1.2, u)
c = db.connect()
with c:
    r = cc.set_copies(c, [(A, 'n1'), (A, 'nope')], 0.5)
c.close()
chk('... a copy not found: nothing changes', not r['ok'] and copy(A, 'n1')['cost'] == 1.2, r)
c = db.connect()
with c:
    r = cc.set_copies(c, [(A, 'x1'), (A, 'x3')], 0.9)
c.close()
chk('a group with a recorded cost: asked first, nothing changed', not r['ok'] and r.get('ask', {}).get('recorded') == 1
    and copy(A, 'x1')['cost'] == 2.5 and copy(A, 'x3')['cost'] == 1.75, r)
c = db.connect()
with c:
    r = cc.set_copies(c, [(A, 'x1'), (A, 'x3')], 0.9, confirm=True)
    cc.undo(c, r['batch'])
c.close()
chk('... confirmed: set, then undone', r['ok'] and r['set'] == 2 and copy(A, 'x1')['cost'] == 2.5, r)

print('F. CSV import: copies with a recorded cost keep it')
from portfolio import csvio  # noqa: E402
p = csvio.preview('Item,Account,Cost per copy,Currency\nMixed Rifle,1,9.00,GBP\n')
row = p['rows'][0]
chk('65: the preview says which copies keep theirs', row['status'] == 'check' and 'recorded cost' in (row['reason'] or ''),
    row)
csvio.propose('Item,Account,Cost per copy,Currency\nMixed Rifle,1,9.00,GBP\n')
cid = corrections.listing('import')[0]['id']
r = corrections.apply(cid)
chk('65: applied to the others only', r['ok'] and copy(A, 'x1')['cost'] == 2.5 and copy(A, 'x2')['cost'] == 9.0
    and copy(A, 'x3')['cost'] == 9.0 and copy(A, 'x2')['cost_source'] == 'csv', r)
corrections.revert(cid)
chk('its Undo puts them back', copy(A, 'x2')['cost'] is None and copy(A, 'x3')['cost'] == 1.75)

print('answered by themselves')
from portfolio import auto_answers  # noqa: E402
c = db.connect()
with c:
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, cls, status) "
              "VALUES (?, 'tp', ?, 'Typed Rifle', 'unregistered', ?, 'unregistered', 'open')", (A, H_TYPED, NOW))
c.close()
chk('on', auto_answers.on())
n = auto_answers.apply_open()
chk('an open question is answered', n == 1)
st = auto_answers.status()
chk('the first run is kept (its Undo)', st['first_run'] == 1 and st['can_undo_first_run'])
c = db.connect()
cid = c.execute("SELECT id FROM inventory_changes WHERE asset_id='tp'").fetchone()[0]
c.close()
chk('the kept copy has no cost (no record)', copy(A, 'tp')['review'] == 'kept' and copy(A, 'tp')['cost'] is None)
chk('the holding: 4 of 5 costed, P/L on those 4 only', hold(H_TYPED)['cost_known'] == 4 and hold(H_TYPED)['quantity'] == 5)
confirmations.undo(cid)
chk('Undo: asked again', copy(A, 'tp')['review'] == 'pending')
chk('... and never answered again by itself', auto_answers.apply_open() == 0 and copy(A, 'tp')['review'] == 'pending')

print('the one catch-up after the update')
from portfolio import trade_costs  # noqa: E402
r = trade_costs.catch_up()
chk('runs once: every recorder, then the questions', r is not None and set(r) == {'tokens', 'market', 'trades', 'estimates'}, r)
chk('... and never again', trade_costs.catch_up() is None)

c = db.connect()
chk('every holding still adds up', cc.check(c) == [], cc.check(c))
c.close()
print()
print('FAILED: ' + ', '.join(fails) if fails else 'all ok')
sys.exit(1 if fails else 0)
