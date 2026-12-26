#!/usr/bin/env python3
"""Phase 4: the best price across marketplaces (portfolio/marketplaces/best.py).

    python -X utf8 tools/test_best_price.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))
from marketplaces import best  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


NOW = 1_800_000_000
H = 3600


def row(mid, ask=None, sale=None, age_h=1, cash=True, fee=5.0, **kw):
    return {'id': mid, 'label': mid, 'ask': ask, 'sale': sale, 'ts': NOW - age_h * H, 'cash': cash,
            'fee_pct': fee, **kw}


def pick(rows, side='sell', credit=False):
    r = best.rank(rows, side, credit, NOW)
    return (r['best'] or {}).get('id'), {x['id']: x for x in r['rows']}


print('owned items: the most you receive, cash only')
b, rs = pick([row('steam', 16.2, 15.9, cash=False, fee=15), row('skinport', 14.09, 13.5, fee=8),
              row('waxpeer', 13.8, fee=6), row('csfloat', 13.1, fee=2)])
chk('Waxpeer wins on what you receive (13.80 after 6% beats Skinport 13.50 after 8%)', b == 'waxpeer', {k: v['net'] for k, v in rs.items()})
chk('Steam is listed but not eligible: wallet credit', rs['steam']['why'] == 'Steam wallet credit')
chk('Steam net is price / 1.15', rs['steam']['net'] == round(15.9 / 1.15, 2), rs['steam']['net'])
b, _ = pick([row('steam', 16.2, 15.9, cash=False, fee=15), row('skinport', 14.09, 13.5, fee=8)], credit=True)
chk('with the credit switch on, Steam can win', b == 'steam')

_, rs = pick([row('waxpeer', 1.39, 2.03), row('skinport', 2.0)])
chk("selling: capped at the marketplace's cheapest listing", rs['waxpeer']['price'] == 1.39, rs['waxpeer']['price'])
print('browsing: the least you pay')
b, _ = pick([row('steam', 16.2), row('skinport', 14.09), row('waxpeer', 13.8)], side='buy')
chk('Waxpeer has the lowest ask', b == 'waxpeer')

print('freshness, dead markets, odd ones out')
b, rs = pick([row('skinport', 20, age_h=60), row('waxpeer', 10)])
chk('a 60 h old price is not eligible', b == 'waxpeer' and rs['skinport']['why'] == 'older than 48 h')
b, rs = pick([row('dmarket', 30, listed=0, volume=0), row('waxpeer', 10)])
chk('nothing listed and nothing sold: not eligible', b == 'waxpeer' and rs['dmarket']['why'] == 'nothing listed or sold')
b, rs = pick([row('dmarket', 30), row('waxpeer', 10), row('skinport', 11)])
chk('over 40% above every other: marked check, skipped', b == 'skinport' and rs['dmarket']['check'], rs['dmarket']['why'])
b, rs = pick([row('dmarket', 3), row('waxpeer', 10), row('skinport', 11)], side='buy')
chk('buying: over 40% below every other is suspicious too', b == 'waxpeer' and rs['dmarket']['check'])
b, rs = pick([row('skinport', 13), row('waxpeer', 21)])
chk('two prices far apart: no odd one out, the higher net wins', b == 'waxpeer' and not rs['waxpeer']['check'])
b, rs = pick([row('waxpeer', 10, fee=None)])
chk('no fee known: no after-fee figure, not best', b is None and rs['waxpeer']['why'] == 'fee not known')
b, _ = pick([])
chk('no rows: no best', b is None)
b, rs = pick([row('steam', 10.5, 10.5, cash=False, fee=15), row('skinport', 10, 10, fee=8), row('waxpeer', 30, fee=6)])
chk("one other cash marketplace: Steam's fresh price still exposes the odd one", b == 'skinport' and rs['waxpeer']['check'],
    rs['waxpeer']['why'])
b, rs = pick([row('skinport', 10, 10, listed=0, volume=0, recent=3), row('waxpeer', 9)])
chk('nothing sold today but sold this week: still a market', b == 'skinport', rs['skinport']['why'])
chk('stale rows say so', pick([row('skinport', 20, age_h=60)])[1]['skinport']['stale'])

print('\nBEST PRICE VERIFIED' if not fails else f'\n*** {len(fails)} FAILED ***')
sys.exit(1 if fails else 0)
