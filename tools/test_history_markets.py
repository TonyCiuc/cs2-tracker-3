#!/usr/bin/env python3
"""Phase 3: every marketplace's history (portfolio/portfolio/pricing.py,
price_history.lines_for).

  * an item opened in Price History is watched, newest first, capped;
  * a whole-market answer (Waxpeer) keeps every item, skips an unchanged
    price for items you neither hold nor watch, and always keeps held ones;
  * the per-marketplace lines carry short names, skip what the tracker draws
    itself, and leave out unticked marketplaces.

    python -X utf8 tools/test_history_markets.py
"""
import atexit
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='hist-markets-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ['TRACK2P_DATA'] = TMP
os.environ['CS2T_SECRETS_DIR'] = os.path.join(TMP, 'secrets')
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import clock, db  # noqa: E402
from marketplaces import client, markets, registry  # noqa: E402
from portfolio import price_history, pricing  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
print('watched items')
for n in ['A', 'B', 'A', 'C']:
    pricing.watch(n)
chk('newest first, no repeats', pricing.watched() == ['C', 'A', 'B'], pricing.watched())
for i in range(pricing.WATCHED_MAX + 20):
    pricing.watch(f'item {i}')
chk(f'capped at {pricing.WATCHED_MAX}', len(pricing.watched()) == pricing.WATCHED_MAX)

print('a whole-market answer (Waxpeer)')
cap = registry.get('waxpeer')['capabilities']['prices']
chk('Waxpeer answers with the whole market (no batch)', not (cap.get('batch') or {}).get('max'))
conn = db.connect()
with conn:
    conn.execute("INSERT INTO holdings (steamid, market_hash_name, quantity, created_at, updated_at) VALUES ('1', 'Held Skin', 1, 1, 1)")
conn.close()
answer = {'Held Skin': 5.0, 'Other Skin': 2.0, 'Same Skin': 3.0}
calls = []


def fake_fetch(source, cap_name, **kw):
    calls.append(kw.get('items'))
    return {'ok': True, 'status': 200, 'code': None, 'message': '',
            'points': [{'market_hash_name': n, 'kind': 'ask', 'window': None, 'price': p, 'currency': 'USD',
                        'quantity': 1, 'volume': None} for n, p in answer.items()]}


client.fetch = fake_fetch
pricing._refresh_fees = lambda m, s: []
pricing.fx.ensure = lambda *a, **k: {}
r1 = pricing.refresh('waxpeer')
chk('first read stores all three', r1['stored'] == 3, r1)
chk('one request for the whole market', len(calls) == 1 and calls[0] is None, calls)
answer = {'Held Skin': 5.0, 'Other Skin': 2.5, 'Same Skin': 3.0}
db.set_setting('prices.waxpeer.prices.last', 0)
clock.now = (lambda real: lambda: real() + 3600)(clock.now)
r2 = pricing.refresh('waxpeer')
chk('second read: held kept, changed kept, unchanged skipped', r2['stored'] == 2, r2)

print('the lines for one item')
day = price_history.day_of(clock.now())
conn = db.connect()
with conn:
    for src in ('waxpeer', 'dmarket', 'steam', 'buff163_steamapis'):
        conn.execute("INSERT INTO price_daily (market_hash_name, source, kind, win, day, open, close, min, max, "
                     "median, count, currency, volume, first_ts, last_ts) VALUES "
                     "('Line Skin', ?, 'ask', '', ?, 1, 1, 1, 1, 1, 1, 'GBP', 1, 1, 1)", (src, day))
conn.close()
got = {ln['source']: ln['market'] for ln in price_history.lines_for('Line Skin', skip=('steam',))}
chk('Waxpeer shown, with its short name', got.get('waxpeer') == 'Waxpeer', got)
chk("Steam skipped (the tracker draws its own)", 'steam' not in got)
chk('DMarket and Buff163 left out: no key', 'dmarket' not in got and 'buff163_steamapis' not in got, got)
markets.set_selected(['skinport'])
got = price_history.lines_for('Line Skin', skip=('steam',))
chk('unticked Waxpeer is left out', not got, got)

print('moves on other marketplaces')
markets.set_selected(['skinport', 'waxpeer'])
conn = db.connect()
with conn:
    for i, price in enumerate([10, 10, 10.2, 9.9, 12]):          # last day +20% against the median
        d = price_history.day_of(clock.now() - (4 - i) * price_history.DAY)
        conn.execute("INSERT OR REPLACE INTO price_daily (market_hash_name, source, kind, win, day, open, close, min, "
                     "max, median, count, currency, volume, first_ts, last_ts) VALUES "
                     "('Move Skin', 'waxpeer', 'ask', '', ?, ?, ?, ?, ?, ?, 1, 'GBP', 1, 1, 1)", (d, price, price, price, price, price))
conn.close()
mv = price_history.moves(['Move Skin']).get('Move Skin') or []
chk('Waxpeer moved +20% on the last day', len(mv) == 1 and mv[0]['market'] == 'Waxpeer' and mv[0]['change_pct'] == 20.0, mv)
markets.set_selected(['skinport'])
chk('unticked, it is not reported', not price_history.moves(['Move Skin']))

print('\nHISTORY MARKETS VERIFIED' if not fails else f'\n*** {len(fails)} FAILED ***')
sys.exit(1 if fails else 0)
