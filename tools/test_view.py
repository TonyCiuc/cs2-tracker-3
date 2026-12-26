#!/usr/bin/env python3
"""Phase V (16 Oct 2026): what you choose to see (portfolio/view.py,
GET/POST /api/view) and how the first screen counts hidden items
(portfolio/summary.py).

  * settings: hide / unhide one item, the totals switch, Home's layout
    (unknown cards dropped, missing ones back in their default place, Reset);
    anything malformed is refused and changes nothing;
  * nothing hidden, or "totals include hidden": every figure is exactly what
    it was;
  * hidden items are never movers, whatever the switch says;
  * "totals exclude hidden": worth, paid, profit, %, the change and By
    account leave the hidden item out (both accounts), and add up exactly to
    the figures over the other holdings; the chart line stays complete and
    says so; `hidden` gives the count and worth;
  * /api/portfolio carries the settings.

    python -X utf8 tools/test_view.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='view-')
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
import app as pfapp  # noqa: E402
from marketplaces import markets  # noqa: E402
from portfolio import dashboard, price_history, summary, view  # noqa: E402

DAY = 86400
NOW = int(time.time())
A, B = '76561190000000001', '76561190000000002'
AK, FEVER, CASE = 'AK-47 | Redline (Field-Tested)', 'Fever Case', 'Revolution Case'
HELD = [(A, AK, 1, 18.50, {3: 22.0, 0: 25.0}), (B, FEVER, 10, 0.50, {3: 0.50, 0: 0.60}),
        (A, CASE, 4, 0.40, {3: 1.00, 0: 0.80}), (B, CASE, 6, 0.30, {3: 1.00, 0: 0.80})]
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
            conn.execute("INSERT OR IGNORE INTO price_points (market_hash_name, source, kind, win, ts, price, currency, "
                         "quantity) VALUES (?, 'waxpeer', 'ask', NULL, ?, ?, 'GBP', 5)", (name, NOW - days * DAY - 60, p))
conn.close()
db.set_setting('prices.waxpeer.prices.last', NOW)
DAY1 = price_history.day_of(NOW - DAY)


def post(body):
    st, _, raw = pfapp.dispatch('POST', '/api/view', json.dumps(body).encode(), {'Content-Type': 'application/json'})
    return st, json.loads(raw)


def first():
    return summary.first_screen(view=dashboard.view(None, dashboard.BEST), now=NOW, since_day=DAY1)


print('1. SETTINGS')
g = view.get()
chk('nothing hidden, totals include hidden, Home in its default order',
    g['hidden_items'] == [] and g['totals_include_hidden'] is True and g['home'] == g['home_default']
    and g['home']['top'][0] == 'pfHome' and g['home']['off'] == [], g)
base = first()
st, j = post({'hide': CASE})
chk('hide one item', st == 200 and j['data']['hidden_items'] == [CASE], j)
st, j = post({'hide': FEVER})
st, j = post({'unhide': FEVER})
chk('unhide one item', j['data']['hidden_items'] == [CASE], j)
for label, body in (('no change named', {}), ('a blank name', {'hide': '  '}), ('a name that is not text', {'hide': 3}),
                    ('a switch that is not true/false', {'totals_include_hidden': 'no'}),
                    ('a layout that is not an object', {'home': []}), ('not an object', [1])):
    before = view.get()
    st, j = post(body)
    chk(f'refused: {label}', st == 400 and view.get() == before, (st, j))
st, j = post({'home': {'top': ['hmMovers', 'nope', 'pfHome', 'hmMovers', 'hmNeeds'], 'rows': ['charts'],
                       'off': ['marketValue', 'x']}})
h = j['data']['home']
chk('a layout: unknown cards dropped (Needs you is gone since platform step 4), missing ones back in place',
    h['top'] == ['hmMovers', 'pfHome', 'hmAccounts', 'hmSnipes'] and h['rows'] == ['charts', 'hmSearch', 'digestCard',
                                                                                  'overviewStats', 'trend']
    and h['off'] == ['marketValue'], h)
st, j = post({'home': {**h, 'off': ['hmTicker', 'pfHome']}})
chk("the Portfolio card's moves ticker switches off on its own (30 Oct), kept after the cards",
    st == 200 and j['data']['home']['off'] == ['pfHome', 'hmTicker'] and 'hmTicker' not in j['data']['home']['top'],
    j['data']['home'])
st, j = post({'home_reset': True})
chk('Reset puts Home back', j['data']['home'] == j['data']['home_default'])
st, _, raw = pfapp.dispatch('GET', '/api/portfolio', b'', {})
chk('/api/portfolio carries the settings', st == 200 and json.loads(raw)['data']['view']['hidden_items'] == [CASE])

print('\n2. TOTALS INCLUDE HIDDEN (the default)')
s = first()
chk('every figure is what it was', all(s[k] == base[k] for k in ('worth', 'paid', 'profit', 'profit_pct', 'change',
                                                                 'market_value', 'accounts')), (s['worth'], base['worth']))
movers = [m['market_hash_name'] for m in s['movers']['up'] + s['movers']['down']]
chk('the hidden item is never a mover', CASE not in movers and CASE in
    [m['market_hash_name'] for m in base['movers']['up'] + base['movers']['down']], movers)
chk('nor in the moves ticker (30 Oct)', s['day'] and CASE not in [m['market_hash_name'] for m in s['day']['up'] + s['day']['down']]
    and CASE in [m['market_hash_name'] for m in base['day']['up'] + base['day']['down']], s['day'])
v = dashboard.view(None, dashboard.BEST)
case_net = round(sum(r['net_total'] for r in v['holdings'] if r['market_hash_name'] == CASE), 2)
chk('hidden: 1 item and its worth (both accounts)', s['hidden']['count'] == 1 and s['hidden']['worth'] == case_net
    and s['hidden']['counted'] is True, s['hidden'])

print('\n3. TOTALS EXCLUDE HIDDEN')
post({'totals_include_hidden': False})
s = first()
rows = [r for r in v['holdings'] if r['market_hash_name'] != CASE]
r2 = lambda x: round(x + 0.0, 2)   # noqa: E731
chk('worth leaves the hidden item out', s['worth'] == r2(sum(r['net_total'] for r in rows))
    and s['worth'] == r2(base['worth'] - case_net), (s['worth'], base['worth'], case_net))
paid = r2(sum(r['invested'] for r in rows))
profit = r2(sum(r['pl'] for r in rows))
chk('paid, profit and % too', s['paid'] == paid and s['profit'] == profit and s['profit_pct'] == r2(profit / paid * 100),
    (s['paid'], s['profit'], s['profit_pct']))
chk('before fees too', s['market_value'] == r2(sum(r['value_total'] for r in rows)))
chk('the change counts only the items shown', s['change']['amount'] == r2(base['change']['amount'] - sum(
    r['net_total'] * (1 - 1.0 / 0.8) for r in v['holdings'] if r['market_hash_name'] == CASE))
    and s['change']['since_day'] == base['change']['since_day'], (s['change'], base['change']))
chk('so does the moves ticker\'s 24 hours (here the same day)', s['day']['change']['amount'] == s['change']['amount'],
    (s['day']['change'], s['change']))
acc = s['accounts']
chk('By account leaves it out on both accounts and adds up', round(sum(a['worth'] for a in acc), 2) == s['worth']
    and round(sum(a['paid'] or 0 for a in acc), 2) == s['paid']
    and {a['steamid']: a['copies'] for a in acc} == {A: 1, B: 10}, acc)
chk('the chart line stays complete and says so', s['line']['points'] == base['line']['points']
    and s['line']['includes_hidden'] is True)
chk('hidden says the totals leave it out', s['hidden']['counted'] is False and s['hidden']['totals_include_hidden'] is False)
post({'unhide': CASE})
s = first()
chk('with nothing hidden the switch changes nothing', s['worth'] == base['worth'] and s['hidden']['counted'] is True
    and s['line']['includes_hidden'] is False)

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
