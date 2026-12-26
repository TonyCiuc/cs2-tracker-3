#!/usr/bin/env python3
"""Token items in the Portfolio (the Tokens phase, T2).

Every holding that came from Tokens says so, with what is proven and what is
only known by name; its exact Token cost goes on each copy (platform step 1:
by asset id, else held by name; to the penny over the Workbook's); and a redeemed Copy
the Workbook does not list is kept by itself. Throwaway DB, fake values,
every figure worked out by hand:

  Account A bought 1,000 Cologne 2026 Tokens for £7.53 (rate £0.00753) and
  redeemed 3 INS stickers, 3 Tokens each (£0.0226 each): asset r1 is the
  one Copy Steam shows (in the inventory); r2 and r3 were never seen. A's
  INS holding also has 2 Workbook copies, cost £0.02 each (rounded).
  Account B holds INS too, but redeemed none.

    python -X utf8 tools/test_token_portfolio.py
"""
import atexit
import calendar
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='token-portfolio-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import db  # noqa: E402

fails = []
A, B = '76561190000000001', '76561190000000002'
INS = 'Sticker | INS | Cologne 2026'
T = lambda m, d: calendar.timegm((2026, m, d, 12, 0, 0))  # noqa: E731


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
conn = db.connect()
with conn:
    conn.execute('INSERT INTO token_purchases (steamid, purchased_at, description, amount, currency, quantity, '
                 "tournament, dedup_key, recorded_at) VALUES (?, ?, 'Counter-Strike 2 1,000 Cologne 2026 Tokens', "
                 "7.53, 'GBP', 1000, 'Cologne 2026', 'p1', 1)", (A, T(6, 1)))
    for sid, qty, cost in ((A, 3, 0.02), (B, 1, 0.02)):
        conn.execute('INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, buy_price, buy_currency, '
                     "created_at, updated_at) VALUES (?,?,?,?,'draft',?,'GBP',1,1)", (sid, INS, INS, qty, cost))
    ha = conn.execute('SELECT id FROM holdings WHERE steamid=?', (A,)).fetchone()[0]
    hb = conn.execute('SELECT id FROM holdings WHERE steamid=?', (B,)).fetchone()[0]
    copies = [(A, 'r1', ha, 1, 0, None), (A, 'wb0805:1:1', ha, 0, 1, 'workbook'), (A, 'wb0805:1:2', ha, 0, 1, 'workbook'),
              (B, 'b1', hb, 1, 0, None)]
    conn.executemany('INSERT INTO holding_assets (steamid, asset_id, holding_id, present, in_storage, first_seen_at, '
                     'last_seen_at, origin) VALUES (?,?,?,?,?,1,1,?)', copies)
    for aid, day, bal in (('r1', T(6, 5), 997), ('r2', T(6, 6), 994), ('r3', T(6, 7), 991)):
        conn.execute('INSERT INTO token_redemptions (steamid, asset_id, transaction_date, item_description, tokens, '
                     "action, balance_after, tournament, recorded_at) VALUES (?,?,?,?,-3,'Purchased',?,'Cologne 2026',1)",
                     (A, aid, day, INS, bal))
with conn:                                 # platform step 1: each counted copy carries its holding's cost, as
    from portfolio import copy_costs      # migration 28 leaves a real book
    copy_costs.rollup(conn)
conn.close()

from portfolio import holdings  # noqa: E402

print('labels')
rows = {h['steamid']: h for h in holdings.list_holdings()}
chk("A's INS holding: 1 of 3 copies proven by asset ID, 3 redeemed on this account, £0.0226 each",
    rows[A].get('tokens') == {'proven': 1, 'redeemed_here': 3, 'cost_each': 0.0226, 'tournament': 'Cologne 2026'},
    rows[A].get('tokens'))
chk("B's INS holding has no token label: nothing was redeemed on B", rows[B].get('tokens') is None, rows[B].get('tokens'))

print('the exact Token cost, on each copy (platform step 1)')
from portfolio import corrections  # noqa: E402


def cost_of(sid):
    c = db.connect()
    try:
        return c.execute('SELECT buy_price FROM holdings WHERE steamid=?', (sid,)).fetchone()[0]
    finally:
        c.close()


def copy_cost(aid, sid=A):
    c = db.connect()
    try:
        r = c.execute('SELECT cost, cost_source FROM holding_assets WHERE steamid=? AND asset_id=?', (sid, aid)).fetchone()
        return tuple(r) if r else None
    finally:
        c.close()


r = corrections.from_token_names()
chk("A's INS: the copy matched by asset id, £0.02 (the Workbook's, rounded) -> £0.0226 exact (to the penny)",
    copy_cost('r1') == (0.0226, 'token'), copy_cost('r1'))
chk('... and the two held by name (r2, r3: their copies are the Workbook\'s stored ones) too',
    copy_cost('wb0805:1:1') == (0.0226, 'token') and copy_cost('wb0805:1:2') == (0.0226, 'token'),
    (copy_cost('wb0805:1:1'), copy_cost('wb0805:1:2')))
chk("the holding's cost is their average, £0.0226", cost_of(A) == 0.0226, cost_of(A))
chk('nothing changes for B (nothing redeemed there)', cost_of(B) == 0.02 and copy_cost('b1', B) == (0.02, 'typed'))
c = db.connect()
n = c.execute('SELECT COUNT(*) FROM copy_cost_log').fetchone()[0]
c.close()
corrections.from_token_names()
c = db.connect()
chk('once exact, a second run changes nothing', c.execute('SELECT COUNT(*) FROM copy_cost_log').fetchone()[0] == n)
with c:
    u = copy_costs.undo(c, r['batch'])
c.close()
chk('Undo puts the Workbook cost back on each copy', u['undone'] == 3 and cost_of(A) == 0.02, (u, cost_of(A)))
c = db.connect()
with c:     # the run again, for what follows
    c.execute('DELETE FROM copy_cost_log')
c.close()
corrections.from_token_names()

print('a redeemed Copy the Workbook does not list is kept by itself')
SUSP, OTHER = 'Sticker | susp (Foil, Ranked) | Cologne 2026', 'Sticker | Other | Cologne 2026'
db.set_setting('workbook.baseline_at', T(8, 5))       # the Workbook is the book (Phase 7c)
c = db.connect()
with c:
    c.execute('INSERT INTO token_redemptions (steamid, asset_id, transaction_date, item_description, tokens, action, '
              "balance_after, tournament, recorded_at) VALUES (?, 'r5', ?, ?, -6, 'Purchased', 985, 'Cologne 2026', 1)",
              (A, T(9, 1), SUSP))
c.close()
read = [{'asset_id': 'r1', 'market_hash_name': INS, 'name': INS},
        {'asset_id': 'r5', 'market_hash_name': SUSP, 'name': SUSP},      # redeemed, not in the Workbook
        {'asset_id': 'x9', 'market_hash_name': OTHER, 'name': OTHER}]    # not redeemed, not in the Workbook
holdings.apply_inventory(A, read, complete=True)


def review(aid):
    c = db.connect()
    try:
        return c.execute('SELECT review FROM holding_assets WHERE steamid=? AND asset_id=?', (A, aid)).fetchone()[0]
    finally:
        c.close()


def change(aid):
    c = db.connect()
    try:
        r = c.execute("SELECT * FROM inventory_changes WHERE steamid=? AND asset_id=? AND change='unregistered'",
                      (A, aid)).fetchone()
        return dict(r) if r else None
    finally:
        c.close()


held = {h['market_hash_name']: h['quantity'] for h in holdings.list_holdings(A)}
chk('the redeemed Copy is kept and counted', review('r5') == 'kept' and held.get(SUSP) == 1, (review('r5'), held))
ch = change('r5')
chk("and recorded as answered (Keep, because of its Redemption), so it shows in Changes history",
    ch is not None and (ch['status'], ch['decision']) == ('done', 'keep') and 'token' in (ch['evidence'] or ''),
    ch and (ch['status'], ch['decision'], ch['evidence']))
chk('a new Copy that is not from Tokens still waits for you', review('x9') == 'pending' and change('x9')['status'] == 'open',
    (review('x9'), change('x9') and change('x9')['status']))
from portfolio import confirmations  # noqa: E402
chk('Undo puts it back to waiting', confirmations.undo(ch['id'])['ok'] and review('r5') == 'pending'
    and change('r5')['status'] == 'open', (review('r5'), change('r5')['status']))
holdings.apply_inventory(A, read, complete=True)
chk('and the next inventory read does not keep it again', review('r5') == 'pending', review('r5'))

print('a redeemed Copy hidden as "already there" (9 Oct) is counted too (owner, 10 Oct)')
HEN = 'Sticker | HEN1 (Foil, Ranked) | Cologne 2026'
c = db.connect()
with c:     # in the inventory on the cut-off day, not in the Workbook: hidden as baseline by Phase 7c
    c.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, created_at, updated_at) "
              "VALUES (?, ?, ?, 0, 'draft', 1, 1)", (A, HEN, HEN))
    hh = c.execute('SELECT id FROM holdings WHERE steamid=? AND market_hash_name=?', (A, HEN)).fetchone()[0]
    c.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, in_storage, first_seen_at, last_seen_at, "
              "review) VALUES (?, 'h1', ?, 1, 0, 1, 1, 'baseline')", (A, hh))
    c.execute('INSERT INTO token_redemptions (steamid, asset_id, transaction_date, item_description, tokens, action, '
              "balance_after, tournament, recorded_at) VALUES (?, 'h1', ?, ?, -9, 'Purchased', 970, 'Cologne 2026', 1)",
              (A, T(8, 20), HEN))
c.close()
holdings.apply_inventory(A, read + [{'asset_id': 'h1', 'market_hash_name': HEN, 'name': HEN}], complete=True)
held = {h['market_hash_name']: h for h in holdings.list_holdings(A)}
chk('it is kept and counted, with a Changes history entry', review('h1') == 'kept' and held.get(HEN, {}).get('quantity') == 1
    and (change('h1') or {}).get('decision') == 'keep', (review('h1'), held.get(HEN, {}).get('quantity'), change('h1')))

print('a holding with no cost at all gets its exact Token cost straight away (Undo-able)')
r = corrections.from_token_names()
chk('9 Tokens at £0.00753 = £0.0678, on its copy (nothing was overwritten)',
    copy_cost('h1') == (0.0678, 'token') and
    next(h for h in holdings.list_holdings(A) if h['market_hash_name'] == HEN)['buy_price'] == 0.0678, copy_cost('h1'))
c = db.connect()
with c:
    copy_costs.undo(c, r['batch'])
c.close()
chk('and Undo takes it back to no cost', copy_cost('h1') == (None, None)
    and next(h for h in holdings.list_holdings(A) if h['market_hash_name'] == HEN)['buy_price'] is None)

c = db.connect()
with c:     # you chose "leave it blank" for this one in Changes: never filled in by itself
    c.execute("UPDATE holdings SET cost_state='blank' WHERE id=?", (hh,))
    c.execute('DELETE FROM copy_cost_log')
c.close()
corrections.from_token_names()
c = db.connect()
f = c.execute("SELECT cost, found_cost FROM holding_assets WHERE asset_id='h1'").fetchone()
c.close()
chk('a cost you chose to leave blank is shown beside it, never filled in by itself', tuple(f) == (None, 0.0678), tuple(f))

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
