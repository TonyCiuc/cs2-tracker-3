#!/usr/bin/env python3
"""The Portfolio's first screen (Phase U, 2026-10-12): portfolio/summary.py.

  * "since your last look": a look is a day. Nothing stored compares with
    yesterday; the first look on a new day compares with the day of the look
    before; later looks that day keep it; only a page opening records one.
  * the line: each item at its value after fees today, moved by the chart
    marketplace's daily prices. It ends exactly on the big number; an item
    first priced later counts at that first price before it (no jump when it
    is first priced); one odd price moves its item at most 3x; an item with
    no daily price there stays flat.
  * the change, the movers and each row's change come from that same line;
    so does the last 24 hours (`day`, Home's moves ticker).
  * /api/portfolio carries `summary` (?look=1 records a look); /api/summary
    serves Home without the daily points.

    python -X utf8 tools/test_summary.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='summary-')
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
import app as pfapp  # noqa: E402   (the Portfolio's router)
from marketplaces import markets  # noqa: E402
from portfolio import dashboard, price_history, summary  # noqa: E402

DAY = 86400
NOW = int(time.time())
D = lambda k: price_history.day_of(NOW - k * DAY)   # noqa: E731
A, B = '76561190000000001', '76561190000000002'
AK, FEVER, GLITTER, NOPRICE = ('AK-47 | Redline (Field-Tested)', 'Fever Case',
                               'Sticker | Boom Epicenter (Glitter) | Austin 2025', 'Music Kit | Darude, Moments CS:GO')
# (account, name, copies, cost each, {days ago: Waxpeer price})
HELD = [(A, AK, 1, 18.50, {6: 20.0, 3: 22.0, 0: 25.0}),
        (B, FEVER, 10, 0.50, {3: 0.50, 0: 0.60}),             # first priced 3 days ago
        (A, GLITTER, 91, 0.02, {6: 0.02, 3: 1.61, 0: 0.03}),  # one bad price, 3 days ago
        (A, NOPRICE, 1, 3.10, {})]
markets.set_fee('waxpeer', 6)
conn = db.connect()
with conn:
    for sid in (A, B):
        conn.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                     "VALUES (?,?,'active',?,1,1)", (sid, sid[-1], 1 if sid == A else 0))
    for sid, name, qty, cost, prices in HELD:
        conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, buy_price, buy_currency, "
                     "created_at, updated_at) VALUES (?,?,?,?,'draft',?,'GBP',1,1)", (sid, name, name, qty, cost))
        for days, p in prices.items():
            conn.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                         "VALUES (?, 'waxpeer', 'ask', NULL, ?, ?, 'GBP', 5)", (name, NOW - days * DAY - 60, p))
conn.close()
db.set_setting('prices.waxpeer.prices.last', NOW)

print('1. SINCE YOUR LAST LOOK (a look is a day)')
chk('nothing stored: compares with yesterday', summary.compare_day(NOW) == D(1), summary.compare_day(NOW))
chk('a peek records nothing', db.get_setting(summary.LOOK_KEY) is None)
summary.compare_day(NOW, mark=True)
chk('a look records today and the day it compares with',
    json.loads(db.get_setting(summary.LOOK_KEY)) == {'last_open_day': D(0), 'compare_day': D(1)})
chk('later the same day: still yesterday', summary.compare_day(NOW + 60, mark=True) == D(1))
chk('the first look the next day compares with the day of the look before',
    summary.compare_day(NOW + DAY, mark=True) == D(0))
chk('and later that day keeps it', summary.compare_day(NOW + DAY + 60, mark=True) == D(0))
chk('after two days away: the day you last looked', summary.compare_day(NOW + 3 * DAY, mark=True) == D(-1))
db.set_setting(summary.LOOK_KEY, 'not json')
chk('a damaged setting starts again from yesterday', summary.compare_day(NOW) == D(1))
db.set_setting(summary.LOOK_KEY, None)

print('\n2. THE LINE')
view = dashboard.view(None, dashboard.BEST)
s = summary.first_screen(view=view, now=NOW)
net = {h['market_hash_name']: h['net_total'] for h in view['holdings']}
pts = {p['day']: p['value'] for p in s['line']['points']}
print(f"   worth {s['worth']} · nets {net} · line {pts}")
chk('the big number is the worth after fees (Best price)', s['worth'] == view['hero']['net_total'] and s['worth'] > 0)
chk('the line is on the chart marketplace, said in words',
    s['line']['source'] == 'waxpeer' and s['line']['basis'] == "Each item at its value today, moved by Waxpeer's daily prices.")
chk('one point a priced day', list(pts) == [D(6), D(3), D(0)], list(pts))
chk('it ends exactly on the big number', s['line']['points'][-1]['value'] == s['worth'])
r2 = lambda v: round(v + 0.0, 2)   # noqa: E731
want6 = r2(net[AK] * 20 / 25 + net[FEVER] * 0.5 / 0.6 + net[GLITTER] * (0.02 / 0.03))
chk('before the Fever Case was first priced it counts at that first price (no jump when priced)',
    pts[D(6)] == want6, (pts[D(6)], want6))
want3 = r2(net[AK] * 22 / 25 + net[FEVER] * 0.5 / 0.6 + net[GLITTER] * 3)
chk('the bad sticker price moves its 91 stickers at most 3x (not 54x)', pts[D(3)] == want3, (pts[D(3)], want3))
chk('an item with no price is not on the line', NOPRICE not in net or net[NOPRICE] is None)
chk('coverage: 3 of 4 valued, 3 followed', s['coverage'] == {'valued': 3, 'of': 4, 'followed': 3, 'flat': 0},
    s['coverage'])

print('\n3. THE CHANGE, THE MOVERS, EACH ROW')
c = s['change']
chk('since yesterday: compared with the last priced day before (3 days ago)',
    c and c['compare_day'] == D(1) and c['since_day'] == D(1) and c['amount'] == r2(s['worth'] - want3), c)
chk('its % is on the value then', c and c['pct'] == r2(c['amount'] / want3 * 100), c)
up, down = s['movers']['up'], s['movers']['down']
chk('rises: the AK then the Fever Case, in money', [m['market_hash_name'] for m in up] == [AK, FEVER], up)
chk('the AK rose by its value today x (1 - 22/25)', up and up[0]['amount'] == r2(net[AK] * (1 - 22 / 25)), up[:1])
chk('its % is the price move (25 / 22 - 1)', up and up[0]['pct'] == round((25 / 22 - 1) * 100, 1), up[:1])
chk('falls: the stickers, capped like the line', [m['market_hash_name'] for m in down] == [GLITTER]
    and down[0]['amount'] == r2(net[GLITTER] * (1 - 3)), down)
chk('a mover names its copies and a holding to open', up and up[1]['quantity'] == 10 and up[1]['id'], up[1:2])
rows = {h['market_hash_name']: h for h in view['holdings']}
chk('each row carries its change since then', rows[AK]['change'] == up[0]['amount'] and rows[AK]['change_pct'] == up[0]['pct'])
chk('a row with no price has none', rows[NOPRICE]['change'] is None and rows[NOPRICE]['change_pct'] is None)
chk('the rows add up to the change', abs(sum(h['change'] or 0 for h in view['holdings']) - c['amount']) < 0.02)
chk('attention: nothing flagged, every item costed', s['attention'] == {'flags': 0, 'no_cost': 0}, s['attention'])
chk('freshness: the newest price, no warning', s['freshness']['warn'] is None and s['freshness']['newest'], s['freshness'])
s2 = summary.first_screen(view=dashboard.view(None, dashboard.BEST), now=NOW, since_day=D(6))
chk('a fixed window compares with its own day', s2['change']['amount'] == r2(s['worth'] - want6), s2['change'])

print('\n3b. THE LAST 24 HOURS (Home\'s moves ticker, 30 Oct 2026)')
dy = s['day']
chk('since yesterday: the last priced day on or before it (3 days ago here), named',
    dy and dy['from_day'] == D(3) and dy['change']['compare_day'] == D(1) and dy['change']['amount'] == c['amount'], dy and dy['change'])
chk('its rises and falls: the same items, in money, up to 10 each',
    [m['market_hash_name'] for m in dy['up']] == [AK, FEVER] and [m['market_hash_name'] for m in dy['down']] == [GLITTER]
    and dy['up'][0]['pct'] == round((25 / 22 - 1) * 100, 1) and summary.DAY_MOVERS == 10, dy)
s6 = summary.first_screen(view=dashboard.view(None, dashboard.BEST), now=NOW, since_day=D(6))
chk('a look from long ago leaves it on yesterday', s6['day'] == dy and s6['change']['amount'] != dy['change']['amount'],
    (s6['day'] and s6['day']['change'], s6['change']))
s1 = summary.first_screen(view=dashboard.view(None, dashboard.BEST), now=NOW + DAY)
chk('a day on, nothing newer: it reads today\'s price, no move',
    s1['day'] and s1['day']['from_day'] == D(0) and s1['day']['change']['amount'] == 0 and s1['day']['up'] == [], s1['day'])

print('\n4. ONE ACCOUNT, AND AN ITEM WITH NO DAILY PRICE')
sb = summary.first_screen(B, now=NOW)
chk('account B: only its Fever Cases', sb['worth'] == net[FEVER] and sb['line']['points'][-1]['value'] == net[FEVER])
fake = {'hero': {**view['hero'], 'source': 'waxpeer', 'net_total': 10.0},
        'holdings': [{'id': 1, 'market_hash_name': 'Nothing daily', 'name': 'Nothing daily', 'quantity': 1,
                      'net_total': 10.0, 'buy_price': None}], 'source_strip': []}
sf = summary.first_screen(view=fake, now=NOW)
chk('no daily price on the line marketplace: no line, so no change', sf['line']['points'] == [] and sf['change'] is None, sf)
chk('and its missing cost is counted', sf['attention']['no_cost'] == 1)
fake['holdings'].append({'id': 2, 'market_hash_name': AK, 'name': AK, 'quantity': 1, 'net_total': 5.0,
                         'buy_price': 1.0})
fake['hero']['net_total'] = 15.0
sf = summary.first_screen(view=fake, now=NOW)
chk('beside a followed item it stays flat at its value today',
    [p['value'] for p in sf['line']['points']] == [r2(10 + 5 * 20 / 25), r2(10 + 5 * 22 / 25), 15.0]
    and sf['coverage']['flat'] == 1, sf['line']['points'])

print('\n4b. BY ACCOUNT (Home, 2026-10-14)')
conn = db.connect()
with conn:
    hid = conn.execute('SELECT id FROM holdings WHERE market_hash_name=?', (FEVER,)).fetchone()[0]
    for k in range(4):                          # 4 of the 10 Fever Cases are in a Storage Unit
        conn.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, in_storage, first_seen_at, "
                     "last_seen_at) VALUES (?,?,?,0,1,1,1)", (B, f'st{k}', hid))
conn.close()
view = dashboard.view(None, dashboard.BEST)
sa = summary.first_screen(view=view, now=NOW)
acc = {a['steamid']: a for a in sa['accounts']}
rows = {h['market_hash_name']: h for h in view['holdings']}
chk('one entry per account, largest first, named', [a['name'] for a in sa['accounts']] == ['1', '2']
    and acc[A]['current'] and not acc[B]['current'], [(a['name'], a['worth']) for a in sa['accounts']])
chk('the accounts add up to the worth', abs(sum(a['worth'] for a in sa['accounts']) - sa['worth']) <= 0.01 * 2,
    (sa['worth'], [a['worth'] for a in sa['accounts']]))
chk('and to paid and profit', abs(sum(a['paid'] for a in sa['accounts']) - sa['paid']) <= 0.02
    and abs(sum(a['profit'] for a in sa['accounts']) - sa['profit']) <= 0.02, (sa['paid'], sa['profit']))
chk('a holding with no price is left out of paid, as in the total', acc[A]['paid'] == r2(18.50 + 91 * 0.02), acc[A]['paid'])
chk('copies per account', acc[A]['copies'] == 93 and acc[B]['copies'] == 10, (acc[A]['copies'], acc[B]['copies']))
chk('the part in Storage Units (as recorded)', acc[B]['in_storage'] == 4
    and acc[B]['storage_worth'] == r2(rows[FEVER]['net_total'] * 4 / 10)
    and r2(acc[B]['inventory_worth'] + acc[B]['storage_worth']) == acc[B]['worth'], acc[B])
chk('the accounts add up to the change', sa['change'] and abs(sum(a['change'] for a in sa['accounts'])
    - sa['change']['amount']) <= 0.01 * 2, (sa['change'], [a['change'] for a in sa['accounts']]))
chk('the shares make 100', abs(sum(a['share_pct'] for a in sa['accounts']) - 100) <= 0.1)
fake_sa = summary.first_screen(view=fake, now=NOW)
chk('rows without an account still count (as "No account")', [a['worth'] for a in fake_sa['accounts']
                                                              if a['steamid'] is None] == [15.0], fake_sa['accounts'])

print('\n5. THE ROUTES')
HDR = {'Content-Type': 'application/json'}


def get(path):
    st, _, raw = pfapp.dispatch('GET', path, b'', HDR)
    return st, json.loads(raw)


db.set_setting(summary.LOOK_KEY, None)
# 21 Oct 2026: the pages are on your primary marketplace (here Waxpeer, the only one with prices)
sd = summary.first_screen(view=dashboard.view(None, dashboard.view_default()), now=NOW)
st, j = get('/api/portfolio')
chk('/api/portfolio carries the summary (on the primary marketplace)', st == 200 and j['data']['summary']['worth'] == sd['worth']
    and j['data']['hero']['source'] == 'waxpeer', st)
chk('reading it is not a look', db.get_setting(summary.LOOK_KEY) is None)
chk('its rows carry their change', any(h.get('change') for h in j['data']['holdings']))
st, j = get('/api/portfolio?look=1')
chk('?look=1 (the page opening) records one', st == 200 and json.loads(db.get_setting(summary.LOOK_KEY) or '{}')
    .get('last_open_day') == price_history.day_of(time.time()))
st, j = get('/api/summary?look=1')
chk("/api/summary: Home's figures, without the daily points",
    st == 200 and j['data']['worth'] == sd['worth'] and 'points' not in j['data']['line'] and j['data']['change'], j)
chk('/api/summary: and by account', [a['worth'] for a in j['data']['accounts']] == [a['worth'] for a in sd['accounts']])

print()
if fails:
    print(f'FAILED: {len(fails)}')
    for f in fails:
        print('  -', f)
    sys.exit(1)
print('first screen: all checks passed')
