#!/usr/bin/env python3
"""Steam's Market prices go first to held items no marketplace prices
(portfolio/steam/prices.tick; the Tokens phase).

Token-shop souvenirs and fresh stickers often have no marketplace price.
Steam prices a few held items an hour from spare allowance, least recently
read first, so they could wait behind items that already have a price.
Two held items, neither read by Steam yet: "A Priced Item" has a Skinport
price, "B Unpriced Item" has none. The unpriced one must be asked first.

    python -X utf8 tools/test_steam_price_priority.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='steam-price-priority-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import db, http  # noqa: E402
from steam import prices  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
conn = db.connect()
with conn:
    for name in ('A Priced Item', 'B Unpriced Item'):
        conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, created_at, updated_at) "
                     "VALUES ('76561190000000001', ?, ?, 1, 'draft', 1, 1)", (name, name))
    conn.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, volume) "
                 "VALUES ('A Priced Item', 'skinport', 'sale_agg', '7d', 1, 1.0, 'GBP', 5)")
conn.close()
prices._sleep = lambda s: None                   # no pause between reads in a test
ok = {'success': True, 'lowest_price': '£1.00', 'median_price': '£1.00', 'volume': '5'}
t = http.ScriptedTransport().add('GET', 'https://steamcommunity.com/market/priceoverview/', 200, json.dumps(ok))
http.set_transport(t)
try:
    r = prices.tick()
finally:
    http.set_transport(None)
asked = [c[1] for c in t.calls if 'priceoverview' in c[1]]
chk('Steam is asked first about the held item no marketplace prices',
    bool(asked) and 'B%20Unpriced%20Item' in asked[0], (r, [a.split('market_hash_name=')[-1] for a in asked]))

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
