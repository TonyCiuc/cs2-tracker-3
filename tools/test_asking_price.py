#!/usr/bin/env python3
"""The Asking price (portfolio/marketplaces/asking.py; .scratch/asking-price/spec.md).

On a throwaway Portfolio, no network:
  * each ticked marketplace's latest listing price, in GBP, dated by the read
    that last confirmed it;
  * none listed: a whole-market answer (Waxpeer) that left the item out, a
    name-batched one (DMarket) asked for it that left it out (until a later
    read prices it again), 0 listed, no price;
  * out of date after 1 h for Waxpeer and Skinport (read whole every 10
    minutes), 24 h for DMarket, CSFloat and Steam;
  * best.rank's buy side: the cheapest up-to-date Asking price, never a none
    listed or out of date one, never a sold price; its sell side unchanged;
  * the tracker's own tables plug in as adapters (register);
  * the 10-minute job reads only ticked whole-market marketplaces.

    python -X utf8 tools/test_asking_price.py
"""
import atexit
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='asking-')
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'app'))
import pf_bridge  # noqa: E402

if pf_bridge.load() is None:
    sys.exit(f'FAIL: the Portfolio did not load: {pf_bridge.error()}')
from core import db, fx  # noqa: E402
from marketplaces import asking, best, client, keys, markets  # noqa: E402
from portfolio import item_reads, pricing  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


NOW = int(time.time())
H = 3600
A, B, C, D = ('AK-47 | Redline (Field-Tested)', 'AWP | Asiimov (Field-Tested)',
              'Glock-18 | Fade (Factory New)', 'Fever Case')
keys.status = lambda mid: {'saved': mid == 'dmarket'}
markets.invalidate()
markets.set_selected(['waxpeer', 'dmarket'])
fx.rate = lambda cur, home='GBP': {'rate': 0.75} if cur == 'USD' else None
conn = db.connect()
with conn:
    conn.executemany("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                     "VALUES (?, ?, ?, NULL, ?, ?, ?, ?)",
                     [(A, 'waxpeer', 'ask', NOW - 3 * 24 * H, 20.0, 'USD', 500),     # unchanged 3 days
                      (B, 'waxpeer', 'ask', NOW - 5 * H, 40.0, 'USD', 3),            # left out since
                      (A, 'dmarket', 'ask', NOW - 2 * H, 16.0, 'USD', 9),
                      (C, 'dmarket', 'ask', NOW - 30 * H, 100.0, 'USD', 2),          # read 30 h ago
                      (D, 'dmarket', 'ask', NOW - H, 0.5, 'USD', 0),                 # 0 listed
                      (B, 'dmarket', 'sale_agg', NOW - H, 30.0, 'USD', None)])       # a sale, no listing
conn.close()
pricing.mark_seen('waxpeer', [A], NOW - 5 * 60)                 # Waxpeer's read 5 min ago confirmed A ...
db.set_setting(pricing._last_key('waxpeer', 'prices'), NOW - 5 * 60)   # ... and left B out

print('rows')
got = asking.rows([A, B, C, D])
by = {n: {r['id']: r for r in rs} for n, rs in got.items()}
w = by[A]['waxpeer']
chk('Waxpeer: its listing in GBP ($20 at 0.75 = £15.00), with how many are listed', w['ask'] == 15.0 and w['listed'] == 500, w)
chk('... dated by the read that confirmed it 5 min ago, not its last change 3 days ago', w['asking_ts'] == NOW - 300, w)
chk('Waxpeer left B out of its last whole read: none listed', by[B]['waxpeer']['none_listed']
    and by[B]['waxpeer']['asking'] is None, by[B]['waxpeer'])
chk('B on DMarket: only a sold price, so none listed (a sale is never an asking price)',
    by[B].get('dmarket') is None or by[B]['dmarket']['none_listed'], by[B].get('dmarket'))
chk('0 listed on DMarket: none listed', by[D]['dmarket']['none_listed'], by[D]['dmarket'])
chk('freshness: 1 h for Waxpeer, 24 h for DMarket', w['fresh_s'] == 3600 and by[A]['dmarket']['fresh_s'] == 86400)

print('ranked to buy')


def buy(name):
    rs = asking.attach({name: [dict(r) for r in got[name]]})[name]
    return best.rank(rs, 'buy', False, NOW)


r = buy(A)
chk('A: the cheapest up-to-date asking price wins (DMarket £12.00 vs Waxpeer £15.00)',
    (r['best'] or {}).get('id') == 'dmarket' and r['best']['price'] == 12.0, [(x['id'], x['price'], x['why']) for x in r['rows']])
r = buy(C)
chk('C: DMarket read 30 h ago is out of date: no cheapest', r['best'] is None
    and r['rows'][0]['why'] == 'out of date' and r['rows'][0]['stale'], r['rows'])
r = buy(B)
chk('attach: a none listed line keeps no count from an older read',
    all(x['listed'] == 0 for x in asking.attach({B: [{'id': 'waxpeer', 'listed': 3}]})[B]))
chk('B: nothing listed anywhere: no cheapest, every line none listed', r['best'] is None
    and all(x['why'] == 'none listed' for x in r['rows']), [(x['id'], x['why']) for x in r['rows']])
sell = best.rank([{'id': 'waxpeer', 'label': 'Waxpeer', 'ask': 15.0, 'sale': 14.0, 'ts': NOW - 30 * H, 'cash': True,
                   'fee_pct': 6, **asking.fields('waxpeer', None, NOW - 30 * H, True)}], 'sell', False, NOW)
chk('the sell side (worth) is ranked as before: the asking fields are for buying only',
    (sell['best'] or {}).get('price') == 14.0, sell['rows'])

print('DMarket: asked by name, left out')
pricing.mark_unlisted('dmarket', [A, C], [C], NOW)
chk('asked for A and C, answered only C: A none listed', asking.rows([A])[A] and
    {r['id']: r for r in asking.rows([A])[A]}['dmarket']['none_listed'])
chk('C answered: not none listed', not {r['id']: r for r in asking.rows([C])[C]}['dmarket']['none_listed'])
time.sleep(1)
conn = db.connect()
with conn:
    conn.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                 "VALUES (?, 'dmarket', 'ask', NULL, ?, 17.0, 'USD', 4)", (A, NOW + 1))
conn.close()
pricing.mark_unlisted('dmarket', [A], [A], NOW + 1)
a = {r['id']: r for r in asking.rows([A])[A]}['dmarket']
chk('a later read prices A again: listed, £12.75', not a['none_listed'] and a['asking'] == 12.75, a)

print("the tracker's own tables (adapters)")
asking.register('skinport', lambda names: {n: {'price': 9.0, 'currency': 'GBP', 'listed': 7, 'ts': NOW - 600}
                                           for n in (names or [A]) if n == A})
markets.set_selected(['waxpeer', 'dmarket', 'skinport'])
sp = {r['id']: r for r in asking.rows([A])[A]}.get('skinport')
chk('a registered adapter answers for its marketplace', sp and sp['asking'] == 9.0 and sp['listed'] == 7, sp)
chk('names None: every item any of them prices', {A, B, C, D} <= set(asking.rows(None)), sorted(asking.rows(None)))
asking.register('skinport', None)

print('the 10-minute job')
asked = []


def fake_fetch(source, cap_name, **kw):
    asked.append(source)
    return {'ok': True, 'status': 200, 'code': None, 'message': '', 'points': []}


client.fetch = fake_fetch
pricing._refresh_fees = lambda m, s: []
pricing.fx.ensure = lambda *a, **k: {}
db.set_setting(pricing._last_key('waxpeer', 'prices'), 0)
markets.set_selected(['waxpeer', 'dmarket'])
out = item_reads.whole()
chk('reads Waxpeer (whole market, ticked), not DMarket (by name) or Steam', asked == ['waxpeer'], (asked, out))
markets.set_selected(['dmarket'])
asked.clear()
item_reads.whole()
chk('an unticked marketplace is not read', asked == [], asked)
from core import scheduler  # noqa: E402
chk('the job runs every 10 minutes', [e for n, e, f in scheduler.JOBS if n == 'prices.whole'] == [600],
    [(n, e) for n, e, f in scheduler.JOBS])

print('\nASKING PRICE VERIFIED' if not fails else f'\n*** {len(fails)} FAILED ***')
sys.exit(1 if fails else 0)
