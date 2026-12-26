#!/usr/bin/env python3
"""Full build, Step 4 (19 Oct 2026): costs from your trades
(portfolio/trade_costs.py), on a throwaway Portfolio, local data only.

Checks:
  * per copy: a matched marketplace purchase first, a Steam Market purchase
    for the holding's other copies, each on its own copy (platform step 1:
    portfolio/copy_costs.py), the holding's cost their average;
  * a blank or estimated cost is filled by itself, and its Undo puts it back
    and keeps it from coming back (shown beside instead); a recorded cost
    (the 5 Aug workbook's, or typed) stays, the purchase shown beside it;
  * Steam Market purchases alone cost their copies too;
  * name + same day: a purchase is linked by itself only when exactly one
    copy of the item showed up that UTC day and no other purchase wants it;
    several copies, a later day or two purchases for one copy stay a
    suggestion; Undo unlinks it for good;
  * a new account's first complete inventory read starts every holding at
    today's GBP price as an estimate; an account that had holdings doesn't;
  * today's price is Skinport's, else the item's best place to sell; an item
    only a Storage Units read backs gets it once a price arrives (hourly),
    one the workbook or the web read backs doesn't.

    python -X utf8 tools/test_trade_costs.py
"""
import atexit
import os
import shutil
import sys
import time
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='tradecosts-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import clock, db  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


NOW = 1792396800                          # 19 Oct 2026 00:00 UTC
DAY = 86400
clock.now = lambda: NOW
db.init()
from portfolio import copy_costs, corrections, holdings, trade_costs as tc, venues  # noqa: E402

A, B = '76561190000000001', '76561190000000002'
c = db.connect()
with c:
    for sid in (A, B):
        c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                  "VALUES (?, ?, 'active', ?, 1, 1)", (sid, sid[-1], int(sid == A)))
HID = {}


def holding(name, price=None, state=None, copies=(), sid=A, seen=NOW - 30 * DAY):
    c = db.connect()
    with c:
        hid = c.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, buy_price, buy_currency, "
                        "cost_state, created_at, updated_at) VALUES (?,?,?,0,'draft',?,?,?,1,1)",
                        (sid, name, name, price, 'GBP' if price is not None else None, state)).lastrowid
        for a in copies:
            c.execute('INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, last_seen_at) '
                      'VALUES (?,?,?,1,?,?)', (sid, a, hid, seen, seen))
        holdings.recount(c, sid, NOW)
    c.close()
    HID[name] = hid
    return hid


def venue_buy(src, asset, name, price, at, cur='GBP'):
    c = db.connect()
    with c:
        tid = c.execute("INSERT INTO venue_trades (source, kind, asset_id, name, price, currency, at, status, raw_id, "
                        "fetched_at) VALUES (?, 'buy', ?, ?, ?, ?, ?, 'done', ?, 1)",
                        (src, asset, name, price, cur, at, f'{src}-{asset}-{at}')).lastrowid
    c.close()
    return tid


def market_buy(asset, name, pence, sid=A):
    c = db.connect()
    with c:
        c.execute("INSERT INTO market_purchases (steamid, purchaseid, asset_id, bought_ts, market_hash_name, paid_amount, "
                  "paid_currency, fetched_ts) VALUES (?,?,?,?,?,?,'GBP',1)", (sid, f'p-{asset}', asset, NOW - 9 * DAY,
                                                                              name, pence))
    c.close()


def cost(name):
    c = db.connect()
    r = c.execute('SELECT buy_price, cost_state FROM holdings WHERE id=?', (HID[name],)).fetchone()
    c.close()
    return (r['buy_price'], r['cost_state'])


def copy(aid, sid=A):
    """-> (cost, source, note, cost kept beside yours)"""
    c = db.connect()
    r = c.execute('SELECT cost, cost_source, cost_ref, found_cost FROM holding_assets WHERE steamid=? AND asset_id=?',
                  (sid, aid)).fetchone()
    c.close()
    return tuple(r) if r else None


def prop(name, source=tc.SOURCE):
    c = db.connect()
    r = c.execute('SELECT * FROM price_corrections WHERE holding_id=? AND source=? ORDER BY id DESC', (HID[name], source)
                  ).fetchone()
    c.close()
    return dict(r) if r else None


print('costs per copy: a marketplace purchase, then the Steam Market')
holding('Mixed Case', copies=('m1', 'm2'))                                # blank cost
venue_buy('skinport', 'm1', 'Mixed Case', 1.00, NOW - 10 * DAY)
market_buy('m2', 'Mixed Case', 200)
holding('Workbook Knife', 120.0, copies=('k1',))                          # a recorded cost
venue_buy('dmarket', 'k1', 'Workbook Knife', 100.0, NOW - 10 * DAY)
holding('Estimated Gloves', 50.0, 'estimate', copies=('g1',))
venue_buy('waxpeer', 'g1', 'Estimated Gloves', 44.5, NOW - 10 * DAY)
holding('Half Known', copies=('h1', 'h2'))                                # one copy has no purchase
venue_buy('skinport', 'h1', 'Half Known', 3.0, NOW - 10 * DAY)
holding('Market Only', copies=('s1',))
market_buy('s1', 'Market Only', 75)
venues.match()
found = tc.costs()
chk('a marketplace purchase covers its copy, the Steam Market the same holding\'s other copy',
    found.get((A, 'm1'))[:3] == (100, 'GBP', 'skinport') and found.get((A, 'm2'))[:3] == (200, 'GBP', 'steam_market'),
    found)
chk("a holding only the Steam Market covers is left to 'purchase'", (A, 's1') not in found)
out = tc.propose()
chk('per copy (platform step 1): each copy its own purchase, the holding their average',
    cost('Mixed Case') == (1.5, None) and copy('m1')[:2] == (1.0, 'trade') and copy('m2')[:2] == (2.0, 'market'),
    (cost('Mixed Case'), copy('m1'), copy('m2')))
chk('an estimate is replaced by itself', cost('Estimated Gloves') == (44.5, None) and copy('g1')[:2] == (44.5, 'trade'))
chk('... marked with what it came from', 'Skinport' in (copy('m1')[2] or ''), copy('m1'))
chk('a recorded cost of yours stays, the purchase shown beside it', cost('Workbook Knife') == (120.0, None)
    and copy('k1')[3] == 100.0, copy('k1'))
chk('a holding only partly covered: the covered copy is costed, the other has none',
    copy('h1')[:2] == (3.0, 'trade') and copy('h2')[0] is None and cost('Half Known') == (3.0, None))
c = db.connect()
with c:
    u = {'undone': 0}
    for b in out.get('batches') or [out['batch']]:
        u['undone'] += copy_costs.undo(c, b)['undone']
c.close()
chk('Undo puts each blank or estimated cost back', cost('Mixed Case') == (None, None) and u['undone'] >= 4, u)
tc.propose()
chk('... and it does not come back by itself (shown beside instead)', cost('Mixed Case') == (None, None)
    and copy('m1')[3] == 1.0, copy('m1'))
corrections.from_purchases()
chk("the Steam Market alone costs its copy too", cost('Market Only') == (0.75, None) and copy('s1')[:2] == (0.75, 'market'),
    (cost('Market Only'), copy('s1')))

print('name + same day')
holding('Lonely Case', copies=('L1',), seen=NOW - 5 * DAY + 3600)
t1 = venue_buy('skinport', 'x-lonely', 'Lonely Case', 0.40, NOW - 5 * DAY + 600)
holding('Twin Case', copies=('T1', 'T2'), seen=NOW - 5 * DAY + 3600)
venue_buy('skinport', 'x-twin', 'Twin Case', 0.40, NOW - 5 * DAY + 600)
holding('Late Case', copies=('D1',), seen=NOW - 3 * DAY)
venue_buy('skinport', 'x-late', 'Late Case', 0.40, NOW - 5 * DAY + 600)
holding('Wanted Case', copies=('W1',), seen=NOW - 5 * DAY + 3600)
venue_buy('skinport', 'x-want1', 'Wanted Case', 0.40, NOW - 5 * DAY + 600)
venue_buy('dmarket', 'x-want2', 'Wanted Case', 0.50, NOW - 5 * DAY + 900)
venues.match()
n = tc.match_same_day()
c = db.connect()
linked = {r['name']: dict(r) for r in c.execute("SELECT v.name, s.asset_id, s.auto FROM venue_suggestions s "
                                               'JOIN venue_trades v ON v.id=s.trade_id')}
tag = c.execute("SELECT bought_source, bought_at FROM holding_assets WHERE asset_id='L1'").fetchone()
c.close()
chk('the only copy that showed up that day is linked by itself', n == 1 and linked.get('Lonely Case', {}).get('asset_id') == 'L1'
    and linked['Lonely Case']['auto'] == 1, linked)
chk('... and tagged: bought on, when', tuple(tag) == ('skinport', NOW - 5 * DAY + 600))
chk('two copies that day, a later day, two purchases for one copy: not linked', set(linked) == {'Lonely Case'})
sug = {s['name']: s for s in venues.suggestions()}
chk('... they stay suggestions to pick', {'Twin Case', 'Late Case', 'Wanted Case'} <= set(sug)
    and sug['Lonely Case']['status'] == 'applied', sorted(sug))
tc.propose()
chk("its cost follows, filled by itself (the holding's cost was blank)", cost('Lonely Case') == (0.4, None))
venues.undo_suggestion(t1)
tc.match_same_day()
c = db.connect()
again = c.execute('SELECT status FROM venue_suggestions WHERE trade_id=?', (t1,)).fetchone()
tag = c.execute("SELECT bought_source FROM holding_assets WHERE asset_id='L1'").fetchone()
c.close()
chk('Undo unlinks it, and it is not linked by itself again', again and again['status'] == 'dismissed'
    and tag['bought_source'] is None, dict(again) if again else None)

print("a new account's first read")
c = db.connect()
with c:
    for name, price in (('New Case', 0.9), ('New Sticker', 2.5)):
        c.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, volume) "
                  "VALUES (?, 'skinport', 'sale_agg', '7d', ?, ?, 'GBP', 10)", (name, NOW - 3600, price))
c.close()
holdings.apply_inventory(B, [{'asset_id': 'n1', 'market_hash_name': 'New Case'},
                             {'asset_id': 'n2', 'market_hash_name': 'New Sticker'},
                             {'asset_id': 'n3', 'market_hash_name': 'Unpriced Thing'}], complete=True)
c = db.connect()
got = {r['market_hash_name']: (r['buy_price'], r['buy_currency'], r['cost_state']) for r in c.execute(
    'SELECT * FROM holdings WHERE steamid=?', (B,))}
c.close()
chk("every holding starts at today's GBP price, as an estimate", got['New Case'] == (0.9, 'GBP', 'estimate')
    and got['New Sticker'] == (2.5, 'GBP', 'estimate'), got)
chk('... one with no price yet stays blank', got['Unpriced Thing'] == (None, None, None))
holdings.apply_inventory(A, [{'asset_id': 'z1', 'market_hash_name': 'New Case'}], complete=True)
c = db.connect()
a_new = c.execute("SELECT buy_price, cost_state FROM holdings WHERE steamid=? AND market_hash_name='New Case'", (A,)).fetchone()
c.close()
chk('an account that had holdings gets no estimates', tuple(a_new) == (None, None), tuple(a_new))

print("a Storage Units read's items, once a price arrives")
from marketplaces import markets  # noqa: E402
markets.set_fee('waxpeer', 6)
c = db.connect()
with c:
    for name, src, in_storage, present in (('Read Charm', 'storage_read', 1, 0), ('Read Graffiti', 'storage_read', 1, 0),
                                           ('Web Sticker', None, 0, 1)):
        hid = c.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, created_at, updated_at) "
                        "VALUES (?,?,?,0,'draft',1,1)", (A, name, name)).lastrowid
        HID[name] = hid
        c.execute('INSERT INTO holding_assets (steamid, asset_id, holding_id, present, in_storage, origin, first_seen_at, '
                  'last_seen_at) VALUES (?,?,?,?,?,?,?,?)', (A, 'r-' + name, hid, present, in_storage, src, NOW, NOW))
        # the best price is judged fresh against the real clock (48 h), not this test's fixed NOW
        c.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                  "VALUES (?, 'waxpeer', 'ask', NULL, ?, 0.4, 'GBP', 3)", (name, int(time.time()) - 600))
    holdings.recount(c, A, NOW)
c.close()
chk('no Skinport price: the best place to sell gives it', tc.price_today(['Read Charm']) == {'Read Charm': 0.4},
    tc.price_today(['Read Charm']))
n = tc.read_estimates()
chk("an item only a read backs gets today's price, an estimate", n == 2 and cost('Read Charm') == (0.4, 'estimate')
    and cost('Read Graffiti') == (0.4, 'estimate'), (n, cost('Read Charm')))
chk('... one the web read backs is left to the questions', cost('Web Sticker') == (None, None))
chk('... and once set, it is not set again', tc.read_estimates() == 0)

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all ok')
