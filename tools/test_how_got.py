#!/usr/bin/env python3
"""Platform redesign, step 3 (20 Oct 2026): "How you got them" and "No
cost yet" (portfolio/how_got.py, /api/how_got, /api/no_cost, /api/copy_cost),
on a throwaway Portfolio, local data only.

Checks:
  * every counted Copy is in exactly one group, by the strongest record of
    its Origin: the one you confirmed, its asset id (Token, Steam Market,
    marketplace), its cost (an opening's sum), Steam's history (a trade),
    else Not recorded (5 Aug workbook, Storage Units read, already there);
  * the groups add up to the Portfolio on the primary marketplace: copies,
    value after fees, spent; each group's six ribbons; Unboxed split by what
    was opened;
  * No cost yet: only the copies with no cost (an item left blank is not
    listed); setting it costs only those copies; today's price sets an
    estimate; it is counted nowhere else: not in Needs you, not a Changes
    group;
  * the primary marketplace is Skinport until you choose another priced one.

    python -X utf8 tools/test_how_got.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='howgot-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import clock, db  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


NOW = 1792483200
clock.now = lambda: NOW
A = '76561190000000001'
db.init()
import app as pfapp  # noqa: E402
from portfolio import copy_costs, dashboard, holdings, how_got  # noqa: E402
from marketplaces import markets  # noqa: E402

c = db.connect()
with c:
    c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
              "VALUES (?, 'a', 'active', 1, 1, 1)", (A,))
    # (asset, item, origin column, came_from, cost, cost source, price)
    COPIES = [('t1', 'Token Sticker', None, None, 0.0075, 'token', 0.10),
              ('m1', 'Market Case', None, None, 0.50, 'market', 0.80),
              ('v1', 'Venue Knife', None, None, 100.0, 'trade', 120.0),
              ('u1', 'Unboxed Rifle', None, None, 2.49, 'unbox', 3.00),
              ('u2', 'Terminal Charm', None, None, None, None, 1.00),
              ('r1', 'Traded Pistol', None, None, 1.00, 'typed', 1.50),
              ('w1', 'Workbook Gloves', 'workbook', None, 60.0, 'workbook', 50.0),
              ('s1', 'Stored Capsule', 'storage_read', None, None, None, 0.30),
              ('s2', 'Stored Capsule', 'storage_read', None, 0.25, 'estimate', 0.30),
              ('e1', 'Old Sticker', None, None, 0.03, 'workbook', 0.05),
              ('d1', 'Confirmed Drop', None, 'drop', None, None, 0.20),
              ('b1', 'Blank Case', None, None, None, None, 0.40)]
    hid = {}
    for aid, name, origin, came, cost, src, price in COPIES:
        if name not in hid:
            hid[name] = holdings.holding_for(c, A, name, NOW)
            c.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                      "VALUES (?, 'skinport', 'ask', NULL, ?, ?, 'GBP', 5)", (name, NOW - 600, price))
        c.execute('INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, last_seen_at, '
                  'origin, came_from, cost, cost_currency, cost_source) VALUES (?,?,?,1,?,?,?,?,?,?,?)',
                  (A, aid, hid[name], NOW - 86400, NOW, origin, came, cost, 'GBP' if cost is not None else None, src))
    c.execute("INSERT INTO token_redemptions (steamid, asset_id, transaction_date, item_description, tokens, tournament, "
              "recorded_at) VALUES (?, 't1', ?, 'Token Sticker', -1, 'Cologne 2026', 1)", (A, NOW - 9 * 86400))
    c.execute("INSERT INTO market_purchases (steamid, purchaseid, asset_id, bought_ts, market_hash_name, paid_amount, "
              "paid_currency, fetched_ts) VALUES (?, 'p1', 'm1', ?, 'Market Case', 50, 'GBP', 1)", (A, NOW - 86400))
    c.execute("INSERT INTO venue_trades (source, kind, asset_id, name, price, currency, at, status, raw_id, steamid, "
              "matched, fetched_at) VALUES ('skinport', 'buy', 'v1', 'Venue Knife', 100, 'GBP', ?, 'done', 'x', ?, 'v1', 1)",
              (NOW - 86400, A))
    ev = {'source': 'inventory_history', 'kind': 'trade', 'steam_says': 'You traded with a friend', 'at': NOW - 3600}
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, cls, evidence, status) "
              "VALUES (?, 'r1', ?, 'Traded Pistol', 'arrived', ?, 'no_cost', ?, 'info')",
              (A, hid['Traded Pistol'], NOW - 3000, json.dumps(ev)))
    ev = {'source': 'inventory_history', 'kind': 'container_opened', 'steam_says': 'Unlocked a container', 'at': NOW - 7200}
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, cls, evidence, status) "
              "VALUES (?, 'u2', ?, 'Terminal Charm', 'arrived', ?, 'no_cost', ?, 'info')",
              (A, hid['Terminal Charm'], NOW - 7000, json.dumps(ev)))
    c.execute("INSERT INTO inv_events (steamid, event_ts, kind, description, items_out, items_in, dedup_key, fetched_ts) "
              "VALUES (?, ?, 'container_opened', 'Unlocked a container', ?, ?, 'k1', 1)",
              (A, NOW - 7200, json.dumps(['Genesis Terminal']), json.dumps(['Terminal Charm'])))
    c.execute("UPDATE holdings SET cost_state='blank' WHERE id=?", (hid['Blank Case'],))
    holdings.recount(c, A, NOW)
c.close()

print('the primary marketplace')
chk('Skinport until you choose', markets.primary() == 'skinport')
chk('Steam credit cannot be it', not markets.set_primary('steam')['ok'])

print('one group per copy, by its strongest record')
v = how_got.view()
groups = {g['key']: g for g in v['groups']}
names = {g['key']: sorted(i['name'] for i in g['items']) for g in v['groups']}
chk('Token, by its Redemption', names.get('token') == ['Token Sticker'], names)
chk('Steam Market, by its purchase', names.get('steam_market') == ['Market Case'])
chk('Marketplace, by its matched purchase', names.get('marketplace') == ['Venue Knife'])
chk("Unboxed: an opening's cost, and Steam's history naming the terminal",
    names.get('unboxed') == ['Terminal Charm', 'Unboxed Rifle'])
chk('... split by what was opened', {s['key'] for s in groups['unboxed']['subs']} >= {'terminals'},
    groups['unboxed']['subs'])
chk("Trade: Steam's history", names.get('trade') == ['Traded Pistol'])
chk('Drop: the Origin you confirmed', names.get('drop') == ['Confirmed Drop'])
chk('Not recorded: workbook, Storage Units read, already there',
    sorted((s['key'], s['copies']) for s in groups['not_recorded']['subs'])
    == [('earlier', 2), ('storage_read', 2), ('workbook', 1)], groups['not_recorded']['subs'])

print('the groups add up to the Portfolio')
d = dashboard.view(None, markets.primary())
chk('every copy once', v['totals']['copies'] == sum(g['copies'] for g in v['groups'])
    == sum(h['quantity'] for h in d['holdings']), (v['totals']['copies'], sum(h['quantity'] for h in d['holdings'])))
chk("the value after the primary marketplace's fees", abs(v['totals']['ribbons']['value']['net_total']
                                                         - d['hero']['net_total']) < 0.011,
    (v['totals']['ribbons']['value']['net_total'], d['hero']['net_total']))
spent = round(sum(x[4] for x in COPIES if x[4] is not None), 2)
chk('what the costed copies cost, every unknown counted', abs(v['totals']['ribbons']['spent']['amount'] - spent) < 0.011
    and v['totals']['ribbons']['spent']['unknown'] == 4, v['totals']['ribbons']['spent'])
r = groups['marketplace']['ribbons']
chk("a group's six ribbons: spent, copies, average, value, P/L, ROI", r['spent']['amount'] == 100.0
    and r['opened']['count'] == 1 and r['average']['amount'] == 100.0 and r['pl']['amount'] is not None
    and r['roi']['pct'] is not None, r)

print('No cost yet')
c = db.connect()
nc = {i['name']: i for i in copy_costs.no_cost(c)}
c.close()
chk('the copies with no cost, by item', set(nc) == {'Terminal Charm', 'Stored Capsule', 'Confirmed Drop'}, sorted(nc))
chk('... only those copies (1 of the 2 stored capsules)', nc['Stored Capsule']['missing'] == 1
    and nc['Stored Capsule']['copies'] == 2)
chk('an item you left blank is not listed', 'Blank Case' not in nc)


def call(method, path, body=None):
    st, _, raw = pfapp.dispatch(method, path, json.dumps(body).encode() if body is not None else b'',
                                {'Content-Type': 'application/json'})
    return st, json.loads(raw)


st, j = call('GET', '/api/no_cost')
chk('GET /api/no_cost, with today\'s price', st == 200 and any(i['price_today'] == 0.3 for i in j['data']['items']), j)
st, j = call('POST', '/api/copy_cost', {'action': 'missing', 'holding_id': hid['Stored Capsule'], 'price': '0.20'})
c = db.connect()
cap = {r['asset_id']: (r['cost'], r['cost_source']) for r in c.execute(
    "SELECT asset_id, cost, cost_source FROM holding_assets WHERE asset_id IN ('s1','s2')")}
c.close()
chk('a typed cost goes on the copy with none, the other keeps its own', st == 200
    and cap == {'s1': (0.2, 'typed'), 's2': (0.25, 'estimate')}, cap)
st, j = call('POST', '/api/copy_cost', {'action': 'estimate', 'holding_id': hid['Terminal Charm']})
c = db.connect()
tc = c.execute("SELECT cost, cost_source FROM holding_assets WHERE asset_id='u2'").fetchone()
c.close()
chk("today's price, an estimate", st == 200 and tuple(tc) == (1.0, 'estimate'), (j, tuple(tc)))
st, j = call('POST', '/api/copy_cost', {'action': 'missing', 'holding_id': hid['Confirmed Drop'], 'price': 'abc'})
chk('a bad price is refused', st == 400)

print('counted nowhere else')
from portfolio import confirmations  # noqa: E402
n = confirmations.needs()
chk('not in Needs you', not any(k['key'] == 'no_cost' for k in n['kinds']), n['kinds'])
chk('not a Changes group', not any(g['key'] == 'no_cost' for g in confirmations.view()['groups']))
st, j = call('GET', '/api/how_got')
chk('GET /api/how_got', st == 200 and j['data']['source'] == 'skinport' and j['data']['groups'])
for path in ('/api/unboxings?tab=cases', '/api/unboxings?tab=terminals', '/api/tradeups', '/api/tokens/tab'):
    st, j = call('GET', path)                  # "Every opening, trade-up and token" reads each of these
    chk(f'GET {path}', st == 200 and 'rows' in j.get('data', {}), (st, str(j)[:200]))

print()
print('FAILED: ' + ', '.join(fails) if fails else 'all ok')
sys.exit(1 if fails else 0)
