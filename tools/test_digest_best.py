#!/usr/bin/env python3
"""Home's Portfolio figure is the Portfolio page's figure (final audit, 2026-10-11).

Home (and "Your stuff") showed the Portfolio valued at Skinport, with no
label, while the Portfolio page opens on Best price: two different totals
called "Portfolio" (live: £1,781.82 on Home, £1,761.30 on the Portfolio).
pf_bridge.digest_portfolio now values at the Portfolio's own default (Best
price) and says so; the change since you last looked is worked out on one
marketplace's daily line (the one the Portfolio's own chart draws), named.

The made-up Portfolio here is priced only on Waxpeer, so the old Skinport
figure was "no price yet" while the Portfolio page showed a total.

Phase U (2026-10-12): Home's figure is the Portfolio's first screen
(portfolio/summary.py): the worth AFTER fees, and the change since your last
look on the Portfolio's own line (each item at its value today, moved by
the chart marketplace's daily prices).

21 Oct 2026 (owner): the Portfolio's default is your primary marketplace
(dashboard.view_default()); with no Skinport price here it is Waxpeer, the
first ticked marketplace with prices, and Home names it.

    python -X utf8 tools/test_digest_best.py
"""
import atexit
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='digest-best-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'pf'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'app'))
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

import pf_bridge  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


if pf_bridge.load() is None:
    sys.exit(f'FAIL: the Portfolio did not load: {pf_bridge.error()}')
from core import db  # noqa: E402
from marketplaces import markets  # noqa: E402
from portfolio import dashboard  # noqa: E402

SID = '76561190000000001'
now = int(time.time())
markets.set_fee('waxpeer', 6)
conn = db.connect()
with conn:
    for name, qty, cost, prices in (('AK-47 | Redline (Field-Tested)', 1, 18.5, (25.0, 22.0)),
                                    ('Fever Case', 10, 0.5, (0.6, 0.5))):
        conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, buy_price, buy_currency, "
                     "created_at, updated_at) VALUES (?,?,?,?,'draft',?,'GBP',1,1)", (SID, name, name, qty, cost))
        for days, p in zip((0, 10), prices):
            conn.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                         "VALUES (?, 'waxpeer', 'ask', NULL, ?, ?, 'GBP', 5)", (name, now - days * 86400, p))
conn.close()
db.set_setting('prices.waxpeer.prices.last', now)

from portfolio import summary  # noqa: E402

best = dashboard.view(source=dashboard.view_default())['hero']
print(f"the Portfolio page ({best['source_label']}): {best['net_total']} {best['currency']} after fees")
d = pf_bridge.digest_portfolio(now - 7 * 86400)
print(f'Home: {d}')
chk("Home's figure is the Portfolio page's worth after fees: 23.50 + 10 x 0.56",
    d and d.get('value') == best['net_total'] == 29.1 and d.get('afterFees'), d)
chk("it names the Portfolio's marketplace (the primary, else the first with prices: Waxpeer)",
    d and d.get('source') == 'Waxpeer' == best['source_label'], d and d.get('source'))
# 10 days ago Waxpeer had 22.00 and 0.50 (x0.88 and x0.833 of today): 20.68 + 4.67 = 25.35 -> 29.10
chk('the change is on one named marketplace: +3.75 (+14.79%) on Waxpeer',
    d and (d.get('change'), d.get('changePct'), d.get('changeSource')) == (3.75, 14.79, 'Waxpeer'),
    d and (d.get('change'), d.get('changePct'), d.get('changeSource')))
s = summary.first_screen()
chk('and it is the Portfolio page\'s own change', d and s['change'] and d.get('change') == s['change']['amount'], s['change'])
chk('the digest only peeks: no look recorded', db.get_setting(summary.LOOK_KEY) is None)

print()
if fails:
    print(f'FAILED: {len(fails)}')
    sys.exit(1)
print("Home's Portfolio figure: all checks passed")
