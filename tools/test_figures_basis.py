#!/usr/bin/env python3
"""What Home's figures stand on (2 Nov 2026, the reliability overhaul; the
brief: "Do not mix actual purchase prices ... estimated market values ...
If a price feed is outdated, indicate its age").

Live on 2 Nov, Home's Paid £1,967.39 held £516.95 of ESTIMATED costs (1,465
copies costed at their price when first seen) and 160 of 629 prices on the
primary were over a day old (the oldest 29 days), and Home said neither.
summary._basis says both, without changing a figure:
  * Paid's estimated part and its copies; Paid and Profit on recorded costs
    alone (those copies' after-fees worth minus what they cost);
  * how many prices on the figures' marketplace are over a day / a week
    old, and the oldest one's age;
  * the figures themselves unchanged (recorded + estimated = Paid);
  * the Home card says it in words (hmBasisHtml), and nothing when there is
    nothing to say.

    python -X utf8 tools/test_figures_basis.py
"""
import atexit
import json
import os
import re
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='basis-')
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import db  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
import app as pfapp  # noqa: E402,F401
from marketplaces import markets  # noqa: E402
from portfolio import holdings, summary  # noqa: E402

NOW = int(time.time())
A = '76561190000000001'
X, Y = 'AK-47 | Redline (Field-Tested)', 'Fever Case'
markets.set_fee('waxpeer', 6)
db.set_setting('markets.primary', 'waxpeer')
conn = db.connect()
with conn:
    conn.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                 "VALUES (?, 'a', 'active', 1, 1, 1)", (A,))
    for name in (X, Y):
        conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, created_at, updated_at) "
                     "VALUES (?,?,?,0,'draft',1,1)", (A, name, name))
    hid = {r[1]: r[0] for r in conn.execute('SELECT id, market_hash_name FROM holdings')}
    for aid, name, cost, src in (('1', X, 1.0, 'workbook'), ('2', X, 1.0, 'workbook'), ('3', X, 3.0, 'estimate'),
                                 ('4', Y, 2.0, 'market')):
        conn.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, last_seen_at, "
                     "cost, cost_currency, cost_source) VALUES (?,?,?,1,1,1,?,'GBP',?)", (A, aid, hid[name], cost, src))
    for name, price, age in ((X, 5.0, 2 * 86400), (Y, 4.0, 3600)):
        conn.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                     "VALUES (?, 'waxpeer', 'ask', NULL, ?, ?, 'GBP', 5)", (name, NOW - age, price))
    holdings.recount(conn, A, NOW)
conn.close()
db.set_setting('prices.waxpeer.prices.last', NOW)

s = summary.first_screen(now=NOW)
b = s['basis']
chk('the figures as before: Paid £7.00 (2 workbook + 1 estimate + 1 market)', s['paid'] == 7.0, s['paid'])
chk('Paid\'s estimated part: £3.00, 1 copy', b['estimated'] == 3.0 and b['estimated_copies'] == 1, b)
chk('recorded + estimated = Paid', round(b['recorded_paid'] + b['estimated'], 2) == s['paid'], b)
# after Waxpeer's 6%: X 4.70 each, Y 3.76; recorded copies: X x2 at £1, Y x1 at £2
chk('Profit on recorded costs alone: (4.70 x 2 - 2) + (3.76 - 2) = £9.16', b['recorded_profit'] == 9.16 and
    b['recorded_copies'] == 3, b)
chk('the headline profit still counts the estimate (4.70 x 3 - 5 + 1.76 = £10.86)', s['profit'] == 10.86, s['profit'])
chk('prices: 2 priced, 1 over a day old, none over a week, the oldest 48 h',
    b['prices'] == {'priced': 2, 'over_day': 1, 'over_week': 0, 'oldest_h': 48, 'no_listing': 0}, b['prices'])
from portfolio import item_reads  # noqa: E402
db.set_setting(item_reads.STATE_KEY.format(src='waxpeer', cap='prices'),
               json.dumps({'read': {X: NOW - 3600, Y: NOW - 3600}}))
b2 = summary.first_screen(now=NOW)['basis']
chk('3 Nov: X read an hour ago with no listing (its price is 2 days old): counted as no listing; Y (fresh) not',
    b2['prices']['no_listing'] == 1, b2['prices'])
db.set_setting(item_reads.STATE_KEY.format(src='waxpeer', cap='prices'), '{}')
chk('Home says why such a price is old', 'so the last price is kept' in open(
    os.path.join(ROOT, 'web', 'vendor', 'ui-new.html'), encoding='utf-8').read())

page = open(os.path.join(ROOT, 'web', 'vendor', 'ui-new.html'), encoding='utf-8').read()
chk('the Home card says it (hmBasisHtml under Paid · Profit)', 'function hmBasisHtml' in page and
    '${hmBasisHtml(s, cur)}' in page)
chk('the Paid card says the estimated part', re.search(r"incl\. \$\{hmMoney\(s\.basis\.estimated, cur\)\} estimated", page))
chk('Home\'s Worth card says it is marketplace balance (Steam\'s is Wallet money), as short as before',
    'function hmWorthWhere' in page and '`${hmWorthWhere(s)}, after fees`' in page and ' balance`' in page
    and "'Steam Wallet money'" in page)
conn = db.connect()
with conn:
    conn.execute("UPDATE holding_assets SET cost_source='typed' WHERE cost_source='estimate'")
    conn.execute('UPDATE price_points SET ts=?', (NOW - 60,))
    conn.execute('DELETE FROM price_latest')
    conn.execute('INSERT INTO price_latest SELECT market_hash_name, source, kind, \'-\', id, win, ts, price, currency, '
                 'quantity, volume FROM price_points')
    holdings.recount(conn, A, NOW)
conn.close()
b = summary.first_screen(now=NOW)['basis']
chk('nothing estimated and every price fresh: nothing to say',
    b['estimated'] == 0 and b['prices']['over_day'] == 0, b)

print()
print('FAIL: ' + ', '.join(fails) if fails else 'all ok')
sys.exit(1 if fails else 0)
