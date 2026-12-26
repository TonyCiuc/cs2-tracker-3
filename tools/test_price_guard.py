#!/usr/bin/env python3
"""21 Oct 2026 (owner): one odd price can't throw off a day's figure
(portfolio/pricing.py value_of), on a throwaway Portfolio.

A marketplace's latest price more than ODD_X times above or below its own
median of the last week (same series), that no other marketplace's fresh
price backs (within 40%), is held back: the item is valued at that week's
median, and the value says so ('held', its basis). Seen live on 21 Oct: four
Waxpeer listings of a £0.02 sticker, the cheapest £24.29.

  * a thin-listing spike is held back, at the week's median;
  * a big move that another marketplace agrees with is a real move: kept;
  * an ordinary move is kept; no week behind it: kept (nothing to judge by);
  * a drop is judged the same way;
  * corrected=False (the flag scan, best.py) still gives the raw read.

    python -X utf8 tools/test_price_guard.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='pguard-')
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
from portfolio import pricing  # noqa: E402

DAY = 86400
NOW = int(time.time())
SPIKE, REAL, CALM, NEW, DROP = ('Sticker | Spike', 'Sticker | Real Move', 'Calm Case', 'New Case', 'Dropped Case')
SPLIT, FIXED = 'Sticker | Split Move', 'Sticker | You Fixed It'
# (name, {source: {days ago: price}})
PRICES = [(SPIKE, {'waxpeer': {6: 0.02, 4: 0.03, 2: 0.02, 1: 0.03, 0: 24.29}, 'csfloat': {0: 0.02}}),
          (REAL, {'waxpeer': {6: 1.00, 3: 1.10, 1: 1.00, 0: 6.00}, 'csfloat': {0: 5.50}}),
          (CALM, {'waxpeer': {5: 0.20, 1: 0.20, 0: 0.13}}),
          (NEW, {'waxpeer': {0: 9.00}}),
          (DROP, {'waxpeer': {5: 2.00, 3: 2.10, 1: 2.00, 0: 0.10}, 'csfloat': {0: 2.05}}),
          # every marketplace fell, but they disagree among themselves by more than 40%: a real move
          (SPLIT, {'waxpeer': {5: 7.50, 3: 7.40, 1: 7.47, 0: 1.60}, 'dmarket': {0: 1.02}, 'csfloat': {0: 0.21}}),
          (FIXED, {'waxpeer': {6: 0.02, 3: 0.02, 1: 0.03, 0: 11.40}})]
conn = db.connect()
with conn:
    for name, by in PRICES:
        for src, days in by.items():
            for d, p in days.items():
                conn.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                             "VALUES (?, ?, 'ask', NULL, ?, ?, 'GBP', 4)", (name, src, NOW - d * DAY - 60, p))
    # you corrected FIXED's odd read to 0.05 (a flag, portfolio/flags.py)
    ts = conn.execute("SELECT ts FROM price_points WHERE market_hash_name=? AND source='waxpeer' ORDER BY ts DESC",
                      (FIXED,)).fetchone()[0]
    conn.execute("INSERT INTO flags (kind, subject, name, reason, detail, status, user_value, created_at, updated_at) "
                 "VALUES ('price', 'fixed', ?, 'odd', ?, 'corrected', 0.05, 1, 1)",
                 (FIXED, json.dumps({'source': 'waxpeer', 'price': 11.40, 'ts': ts})))
conn.close()

v = pricing.value_of([SPIKE, REAL, CALM, NEW, DROP, SPLIT, FIXED], 'waxpeer')
chk('a thin-listing spike is held back at the week\'s median', v[SPIKE]['price'] == 0.025 and v[SPIKE].get('held'), v[SPIKE])
chk('... and it says so, naming the odd read', '24.29' in v[SPIKE]['basis'] and v[SPIKE]['held']['read'] == 24.29, v[SPIKE]['basis'])
chk('a big move another marketplace agrees with is kept', v[REAL]['price'] == 6.00 and not v[REAL].get('held'), v[REAL])
chk('an ordinary move is kept', v[CALM]['price'] == 0.13 and not v[CALM].get('held'), v[CALM])
chk('no week behind it: kept', v[NEW]['price'] == 9.00 and not v[NEW].get('held'), v[NEW])
chk('a drop nothing else backs is held back too', v[DROP]['price'] == 2.0 and v[DROP].get('held'), v[DROP])
chk('every marketplace moved, though they disagree among themselves: kept', v[SPLIT]['price'] == 1.60
    and not v[SPLIT].get('held'), v[SPLIT])
chk('your correction wins over holding back', v[FIXED]['price'] == 0.05 and v[FIXED].get('corrected')
    and not v[FIXED].get('held'), v[FIXED])
raw = pricing.value_of([SPIKE], 'waxpeer', corrected=False)
chk('corrected=False gives the raw read', raw[SPIKE]['price'] == 24.29 and not raw[SPIKE].get('held'), raw[SPIKE])

print('Home, the line and the movers: a held item does not move')
from marketplaces import markets  # noqa: E402
from portfolio import dashboard, price_history, summary  # noqa: E402
A = '76561190000000001'
markets.set_selected(['waxpeer', 'csfloat'])
markets.set_fee('waxpeer', 6)
conn = db.connect()
with conn:
    conn.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                 "VALUES (?,'user','active',1,1,1)", (A,))
    for name in (SPIKE, CALM):
        conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, created_at, updated_at) "
                     "VALUES (?,?,?,10,'draft',1,1)", (A, name, name))
conn.close()
price_history.rollup(full=True)
s = summary.first_screen(None, view=dashboard.view(None, 'waxpeer'), since_day=price_history.day_of(NOW - 3 * DAY))
names = [m['market_hash_name'] for m in s['movers']['up'] + s['movers']['down']]
chk('the held item is no mover; the real one is', SPIKE not in names and CALM in names, s['movers'])
spike_net = next(h['net_total'] for h in dashboard.view(None, 'waxpeer')['holdings'] if h['market_hash_name'] == SPIKE)
chk("the change is the real item's only", abs(s['change']['amount'] - next(
    m['amount'] for m in s['movers']['down'] if m['market_hash_name'] == CALM)) < 0.011, (s['change'], s['movers']))
chk('the line carries the held item flat, at its held worth', s['coverage']['flat'] >= 1
    and all(p['value'] >= spike_net for p in s['line']['points']), (spike_net, s['line']['points']))

print(f'\n{len(fails)} FAILED' if fails else '\nall ok')
sys.exit(1 if fails else 0)
