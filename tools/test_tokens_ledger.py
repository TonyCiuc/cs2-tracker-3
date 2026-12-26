#!/usr/bin/env python3
"""One ledger of Token purchases and Redemptions (portfolio/portfolio/tokens.ledger).

The Tokens page priced every Redemption at a flat 100 tokens = £0.75 rounded
to the penny, by its Credits Audit name (which is often not the market
name), and three views disagreed. This builds a throwaway Portfolio DB and
checks the ledger, with every expected figure worked out by hand:

  Token purchases (one account): 1,000 Cologne 2026 Tokens for £7.50 and
  1,000 for £7.56, so the paid rate is £15.06 / 2,000 = £0.00753 a Token;
  and one store line the app cannot read as Tokens ("Souvenir", 3, £13.89).

  Redemptions (Token cost = tokens less refund x £0.00753, to 4 dp):
    INS sticker          3        -> £0.0226   in the inventory
    mezii charm          8        -> £0.0602   never seen by a read;
                                               "Souvenir Charm | Cologne 2026 Highlight | mezii Molotov Kill"
    Souvenir AK Slate    2077-81  -> £15.0299  its Copy is "... (Factory New)", in a Storage Unit
    kyxsan Holo          628      -> £4.7288   gone: sold
    susp Foil, Ranked    6        -> £0.0452   left, not answered yet; Finish Foil, tag Ranked
    an Agent             100      -> £0.7530   a kind the app has not met: "Agent"
  Redeemed 2,741 Tokens, bought 2,000: 741 Unpaid tokens, worth £5.5797
  at the paid rate. Tokens left: 59 (the latest Credits Audit balance).

    python -X utf8 tools/test_tokens_ledger.py
"""
import atexit
import calendar
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='tokens-ledger-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import db  # noqa: E402

fails = []
SID = '76561190000000001'
T = lambda m, d: calendar.timegm((2026, m, d, 12, 0, 0))  # noqa: E731


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
conn = db.connect()
with conn:
    for i, (qty, amount, desc, tour, day) in enumerate((
            (1000, 7.50, 'Counter-Strike 2 1,000 Cologne 2026 Tokens', 'Cologne 2026', T(6, 1)),
            (1000, 7.56, 'Counter-Strike 2 1,000 Cologne 2026 Tokens', 'Cologne 2026', T(6, 2)),
            (3, 13.89, 'Counter-Strike 2 3 Souvenir Tokens', 'Souvenir', T(6, 3)))):
        conn.execute('INSERT INTO token_purchases (steamid, purchased_at, description, amount, currency, quantity, '
                     "tournament, dedup_key, recorded_at) VALUES (?,?,?,?,'GBP',?,?,?,1)",
                     (SID, day, desc, amount, qty, tour, f'p{i}'))

    def holding(name, typ=None):
        conn.execute('INSERT INTO holdings (steamid, market_hash_name, name, type, quantity, status, created_at, '
                     "updated_at) VALUES (?,?,?,?,1,'draft',1,1)", (SID, name, name, typ))
        return conn.execute('SELECT id FROM holdings WHERE steamid=? AND market_hash_name=?', (SID, name)).fetchone()[0]

    def copy(aid, hid, present, in_storage):
        conn.execute('INSERT INTO holding_assets (steamid, asset_id, holding_id, present, in_storage, first_seen_at, '
                     'last_seen_at) VALUES (?,?,?,?,?,?,?)', (SID, aid, hid, present, in_storage, T(6, 20), T(9, 1)))

    copy('a1', holding('Sticker | INS | Cologne 2026', 'High Grade Sticker'), 1, 0)
    copy('a3', holding('Souvenir AK-47 | Slate (Factory New)', 'Souvenir Mil-Spec Grade Rifle'), 0, 1)
    h4 = holding('Sticker | kyxsan (Holo) | Cologne 2026')
    copy('a4', h4, 0, 0)
    h5 = holding('Sticker | susp (Foil, Ranked) | Cologne 2026')
    copy('a5', h5, 0, 0)
    conn.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, status, "
                 "decision, decided_at) VALUES (?, 'a4', ?, 'Sticker | kyxsan (Holo) | Cologne 2026', 'gone', ?, "
                 "'done', 'sold', ?)", (SID, h4, T(8, 10), T(8, 11)))
    conn.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, status) "
                 "VALUES (?, 'a5', ?, 'Sticker | susp (Foil, Ranked) | Cologne 2026', 'gone', ?, 'open')",
                 (SID, h5, T(8, 20)))
    for aid, desc, tokens, refund, tour, day, balance in (
            ('a1', 'Sticker | INS | Cologne 2026', -3, None, 'Cologne 2026', T(6, 5), 1997),
            ('a2', 'Charm | mezii Molotov Kill', -8, None, None, T(6, 6), 1989),
            ('a3', 'Souvenir AK-47 | Slate', -2077, 81, None, T(6, 7), 0),
            ('a4', 'Sticker | kyxsan (Holo) | Cologne 2026', -628, None, 'Cologne 2026', T(6, 8), 700),
            ('a5', 'Sticker | susp (Foil, Ranked) | Cologne 2026', -6, None, 'Cologne 2026', T(6, 9), 159),
            ('a6', 'Agent | Cologne Hero', -100, None, None, T(6, 10), 59)):
        conn.execute('INSERT INTO token_redemptions (steamid, asset_id, transaction_date, item_description, tokens, '
                     'action, balance_after, tournament, refunded_tokens, recorded_at) VALUES (?,?,?,?,?,?,?,?,?,1)',
                     (SID, aid, day, desc, tokens, 'Purchased', balance, tour, refund))
conn.close()

from portfolio import tokens  # noqa: E402
L = tokens.ledger()
rows = {r['asset_id']: r for r in L['redemptions']}

print('Token cost: the rate actually paid, to 4 dp')
COST = {'a1': 0.0226, 'a2': 0.0602, 'a3': 15.0299, 'a4': 4.7288, 'a5': 0.0452, 'a6': 0.7530}
chk('each Redemption costs its Tokens (less refund) at £15.06 / 2,000',
    {a: r['cost'] for a, r in rows.items()} == COST, {a: r['cost'] for a, r in rows.items()})
chk('a refund is taken off the Tokens', rows['a3']['tokens'] == 1996, rows['a3']['tokens'])

print('totals')
t = L['totals']
chk('741 Unpaid tokens, worth £5.5797 at the paid rate', (t['unpaid_tokens'], t['unpaid_value']) == (741, 5.5797), t)
chk('Tokens left from the latest Credits Audit balance', L['tokens_left'] == {SID: 59}, L['tokens_left'])
SID3 = '76561190000000077'
conn = db.connect()
with conn:
    # Steam's page lists the newest first and the rows are stored in that order:
    # three redeemed in one second, the newest (balance 10) stored first
    for aid, balance in (('s1', 10), ('s2', 13), ('s3', 16)):
        conn.execute('INSERT INTO token_redemptions (steamid, asset_id, transaction_date, item_description, tokens, '
                     "action, balance_after, tournament, recorded_at) VALUES (?,?,?,'Sticker | x | Cologne 2026',-3,"
                     "'Purchased',?,'Cologne 2026',1)", (SID3, aid, T(7, 1), balance))
conn.close()
chk('several in one second: Tokens left is the newest one\'s (3 Nov: it showed 560 where Steam says 0)',
    tokens.ledger(SID3)['tokens_left'] == {SID3: 10}, tokens.ledger(SID3)['tokens_left'])
conn = db.connect()
with conn:
    conn.execute('DELETE FROM token_redemptions WHERE steamid=?', (SID3,))
conn.close()
chk('money paid for Cologne 2026 Tokens: £15.06', t['paid'] == 15.06, t)
chk('the store line that is not Tokens is listed, not counted',
    [p['description'] for p in L['unrecognised_purchases']] == ['Counter-Strike 2 3 Souvenir Tokens'],
    L['unrecognised_purchases'])

print('names, kinds and finishes')
chk("a Copy's market name wins: the Slate's wear comes from its Copy",
    rows['a3']['name'] == 'Souvenir AK-47 | Slate (Factory New)', rows['a3']['name'])
chk('a shop charm gets its market name',
    rows['a2']['name'] == 'Souvenir Charm | Cologne 2026 Highlight | mezii Molotov Kill', rows['a2']['name'])
chk('a shop charm with no tournament takes the tournament of the Tokens bought before it',
    rows['a2']['tournament'] == 'Cologne 2026', rows['a2']['tournament'])
chk('kinds: Sticker, Charm, Souvenir weapon, and a new kind under its own name',
    [rows[a]['kind'] for a in ('a1', 'a2', 'a3', 'a6')] == ['Sticker', 'Charm', 'Souvenir weapon', 'Agent'],
    [rows[a]['kind'] for a in ('a1', 'a2', 'a3', 'a6')])
chk('Finish Foil, with Ranked as a tag', (rows['a5']['finish'], rows['a5']['tags']) == ('Foil', ['Ranked']),
    (rows['a5']['finish'], rows['a5']['tags']))

print('where each one is now')
W = {a: rows[a]['where']['state'] for a in rows}
chk('inventory, storage, gone (sold), left not answered, never seen',
    W == {'a1': 'inventory', 'a2': 'unseen', 'a3': 'storage', 'a4': 'gone', 'a5': 'left', 'a6': 'unseen'}, W)
chk('a gone one says how and when', (rows['a4']['where'].get('how'), rows['a4']['where'].get('at')) == ('sold', T(8, 11)),
    rows['a4']['where'])

print('value now, for what is still held')
conn = db.connect()
with conn:
    for name in ('Sticker | INS | Cologne 2026', 'Sticker | kyxsan (Holo) | Cologne 2026'):
        conn.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, volume) "
                     "VALUES (?, 'skinport', 'sale_agg', '7d', ?, ?, 'GBP', 12)",      # a sale median with sales behind it
                     (name, T(10, 9), 0.05 if 'INS' in name else 5.0))
conn.close()
V = {r['asset_id']: r for r in tokens.ledger(source='skinport')['redemptions']}
# Skinport's fee is 8%, rounded up to whole pennies and at least 1p (its FAQ):
# a 5p sale pays 4p, so P/L is £0.04 - £0.0226 = £0.0174.
chk("a held item takes the Portfolio's value: £0.05, £0.04 after Skinport's fee, P/L £0.0174 on £0.0226",
    (V['a1']['value_each'], V['a1']['net_each'], V['a1']['pl']) == (0.05, 0.04, 0.0174),
    (V['a1'].get('value_each'), V['a1'].get('net_each'), V['a1'].get('pl')))
chk('a gone item has no value now, even with a price', V['a4'].get('value_each') is None and V['a4'].get('pl') is None,
    (V['a4'].get('value_each'), V['a4'].get('pl')))

print('the Tokens page route')
import json  # noqa: E402
import app as pfapp  # noqa: E402   (the Portfolio's router)
st, _, body = pfapp.dispatch('GET', '/api/tokens?source=skinport', b'', {})
d = json.loads(body).get('data') or {}
chk('GET /api/tokens serves the ledger, valued by the chosen marketplace',
    st == 200 and d.get('ledger', {}).get('totals', {}).get('paid') == 15.06
    and {r['asset_id']: r.get('value_each') for r in d['ledger']['redemptions']}.get('a1') == 0.05,
    (st, list(d)[:8]))
chk('with the marketplace it was valued by, the accounts and the cost proposals',
    d.get('market', {}).get('title') == 'Skinport' and isinstance(d.get('accounts'), list)
    and set(d.get('proposals', {})) >= {'pending', 'applied'}, {k: d.get(k) for k in ('market',)})
# Opened straight at /pf/#tokens the page has no marketplace yet: it is valued
# at your primary marketplace (platform step 5; owner, 20 Oct: single-market views), not each best one.
st, _, body = pfapp.dispatch('GET', '/api/tokens', b'', {})
from marketplaces import markets  # noqa: E402
got, want = (json.loads(body)['data'].get('market') or {}).get('id'), markets.primary()
chk("with no marketplace chosen, it is valued at your primary marketplace", st == 200 and got == want, (got, want))

print('a Redemption no read matched, while the Portfolio holds that item on that account (found in the preview)')
# A Copy moved into a Storage Unit gets a new asset ID, so Workbook copies never
# match a Redemption by ID: the page said "none held" for 10 Workbook copies.
# Here the account holds 2 9z Team by name (Workbook, in storage) and redeemed 3
# never matched: the 2 earliest are "in your Portfolio by name", valued as held;
# the third stays "never seen". A copy held only on another account does not count.
NINE, OTHER, SID2 = 'Sticker | 9z Team (Foil) | Cologne 2026', 'Sticker | Other (Foil) | Cologne 2026', '76561190000000002'
conn = db.connect()
with conn:
    conn.execute('INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, created_at, updated_at) '
                 "VALUES (?,?,?,2,'draft',1,1)", (SID, NINE, NINE))
    h9 = conn.execute('SELECT id FROM holdings WHERE steamid=? AND market_hash_name=?', (SID, NINE)).fetchone()[0]
    for i in (1, 2):
        conn.execute('INSERT INTO holding_assets (steamid, asset_id, holding_id, present, in_storage, first_seen_at, '
                     "last_seen_at, origin) VALUES (?,?,?,0,1,1,1,'workbook')", (SID, f'wb0805:{h9}:{i}', h9))
    conn.execute('INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, created_at, updated_at) '
                 "VALUES (?,?,?,5,'draft',1,1)", (SID2, OTHER, OTHER))
    for aid, name, day in (('b3', NINE, T(6, 13)), ('b1', NINE, T(6, 11)), ('b2', NINE, T(6, 12)), ('c1', OTHER, T(6, 14))):
        conn.execute('INSERT INTO token_redemptions (steamid, asset_id, transaction_date, item_description, tokens, '
                     "action, balance_after, tournament, recorded_at) VALUES (?,?,?,?,-88,'Purchased',NULL,'Cologne 2026',1)",
                     (SID, aid, day, name))
    conn.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, volume) "
                 "VALUES (?, 'skinport', 'sale_agg', '7d', ?, 1.00, 'GBP', 12)", (NINE, T(10, 9)))
conn.close()
B = {r['asset_id']: r for r in tokens.ledger(source='skinport')['redemptions']}
chk('the 2 earliest are in your Portfolio by name; the third was never seen',
    [B[a]['where']['state'] for a in ('b1', 'b2', 'b3')] == ['by_name', 'by_name', 'unseen'],
    [B[a]['where']['state'] for a in ('b1', 'b2', 'b3')])
chk('one held by name is valued as held (£1.00, £0.92 after fees); the never-seen one is not',
    (B['b1'].get('value_each'), B['b1'].get('net_each'), B['b3'].get('value_each')) == (1.00, 0.92, None),
    (B['b1'].get('value_each'), B['b1'].get('net_each'), B['b3'].get('value_each')))
chk('an item held only on another account stays never seen', B['c1']['where']['state'] == 'unseen', B['c1']['where'])
chk("the Portfolio's proven label is unchanged: by name is not proven",
    tokens.labels()[(SID, NINE)]['proven_ids'] == set(), tokens.labels()[(SID, NINE)])

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
