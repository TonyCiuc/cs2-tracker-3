#!/usr/bin/env python3
"""Worth takes its listing from the Asking price (asking price step 4,
.scratch/asking-price/spec.md, decision 2; 24 Oct 2026).

On a throwaway Portfolio, no network (pricing.value_of, asking.caps,
holding_prices._listing):
  * a sale median above that marketplace's cheapest listing is valued at the
    listing (you can't sell above it), in the marketplace's own currency,
    and says so;
  * a sale median below it stays;
  * an out-of-date listing, or one over 40% below every other marketplace,
    caps nothing;
  * a value from a listing the marketplace no longer lists keeps its figure
    and says "none listed now";
  * the raw reads (corrected=False: flags, best.rank) are never capped;
  * the item window's table carries the listing and its count.

    python -X utf8 tools/test_worth_cap.py
"""
import atexit
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='worthcap-')
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'app'))
import pf_bridge  # noqa: E402

if pf_bridge.load() is None:
    sys.exit(f'FAIL: the Portfolio did not load: {pf_bridge.error()}')
from core import db, fx  # noqa: E402
from marketplaces import asking, keys, markets  # noqa: E402
from portfolio import holding_prices, pricing  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


NOW = int(time.time())
H = 3600
A, B, C, D, E = ('AK-47 | Redline (Field-Tested)', 'AWP | Asiimov (Field-Tested)', 'Glock-18 | Fade (Factory New)',
                 'Fever Case', 'Revolution Case')
keys.status = lambda mid: {'saved': mid == 'dmarket'}
markets.invalidate()
markets.set_selected(['waxpeer', 'dmarket', 'steam'])
fx.rate = lambda cur, home='GBP': {'rate': 0.75, 'date': '2026-10-24', 'stale': False} if (cur, home) == ('USD', 'GBP') \
    else {'rate': 1 / 0.75, 'date': '2026-10-24', 'stale': False} if (cur, home) == ('GBP', 'USD') else None
pts = []
for n, ask, ask_age, listed in ((A, 16.0, 2, 9), (B, 30.0, 2, 4), (C, 10.0, 30, 3), (D, 2.0, 2, 5)):
    pts += [(n, 'dmarket', 'sale_agg', '7d', NOW - H, 20.0, 'USD', None, 12),
            (n, 'dmarket', 'ask', None, NOW - ask_age * H, ask, 'USD', listed, None)]
pts += [(D, 'waxpeer', 'ask', None, NOW - 300, 20.0, 'USD', 50, None),      # £15
        (D, 'steam', 'ask', None, NOW - H, 16.0, 'GBP', 80, None),
        (E, 'waxpeer', 'ask', None, NOW - 5 * H, 0.4, 'USD', 7, None)]      # left out of the last whole read
conn = db.connect()
with conn:
    conn.executemany("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity, "
                     "volume) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", pts)
conn.close()
pricing.mark_seen('waxpeer', [D], NOW - 300)
db.set_setting(pricing._last_key('waxpeer', 'prices'), NOW - 300)

print('worth on DMarket (7-day sale median $20.00)')
v = pricing.value_of([A, B, C, D], 'dmarket')
chk('A: cheapest listing $16.00 is below the sale median: valued at the listing, in dollars',
    v[A]['price'] == 16.0 and v[A]['currency'] == 'USD' and v[A]['capped'] == {'sale': 20.0, 'ask': 16.0}, v[A])
chk('... and it says so', v[A]['basis'] == 'DMarket cheapest listing (7-day sale median $20.00)',
    v[A]['basis'])
chk('B: listing $30.00 above the sale median: the sale median stays', v[B]['price'] == 20.0 and 'capped' not in v[B], v[B])
chk('C: a listing read 30 h ago is out of date: caps nothing', v[C]['price'] == 20.0 and 'capped' not in v[C], v[C])
chk('D: a listing over 40% below every other marketplace is odd: caps nothing', v[D]['price'] == 20.0
    and 'capped' not in v[D], (v[D], asking.caps([D], 'dmarket')))
raw = pricing.value_of([A], 'dmarket', corrected=False)
chk('the raw reads (flags, best.rank) are never capped', raw[A]['price'] == 20.0 and 'capped' not in raw[A], raw[A])

print('worth from a listing (Waxpeer)')
w = pricing.value_of([D, E], 'waxpeer')
chk('E: Waxpeer\'s last read left it out: the figure stays, and says none listed now',
    w[E]['price'] == 0.4 and w[E].get('none_listed') and 'none listed now' in w[E]['basis'], w[E])
chk('D: still listed: unchanged', w[D]['price'] == 20.0 and not w[D].get('none_listed'), w[D])

print('the item window\'s table')
asking._CAPS.clear()
chk('A on DMarket: cheapest listing £12.00, 9 listed', holding_prices._listing(A, 'dmarket', 'GBP')
    == {'price': 12.0, 'listed': 9, 'why': None}, holding_prices._listing(A, 'dmarket', 'GBP'))
chk('... in dollars when that is your currency', holding_prices._listing(A, 'dmarket', 'USD')['price'] == 16.0)
chk('E on Waxpeer: none listed', holding_prices._listing(E, 'waxpeer', 'GBP')['why'] == 'none listed')
chk('never priced there: nothing', holding_prices._listing(A, 'steam', 'GBP') is None)
js = open(os.path.join(ROOT, 'portfolio', 'web', 'js', 'model.js'), encoding='utf-8').read()
chk('the table shows the listing beside the worth', "pfListingText(r.listing, r.currency, r.kind === 'ask' || r.capped)" in js
    and "'none listed now'" in js and 'r.capped' in js)

print('\nWORTH CAP VERIFIED' if not fails else f'\n*** {len(fails)} FAILED ***')
sys.exit(1 if fails else 0)
