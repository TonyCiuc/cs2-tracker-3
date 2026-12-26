#!/usr/bin/env python3
"""An item your primary marketplace has no price for is valued at the best
other cash marketplace, and says so (owner, 19 Nov 2026).

Since 21 Oct the Portfolio is valued on your primary marketplace only, and an
item it has no price for was left out of the total. On the Pi the primary is
CSFloat, which lists none of 57 held items (sealed graffiti, sticker slabs):
£9.03 after fees was missing although the item window priced them. Now:

  * the primary still decides every price it has;
  * an item it has no price for takes the best price to sell among the other
    ticked CASH marketplaces (marketplaces/best.py's rules: fresh, a known
    fee, not an odd one out), after that marketplace's fee, labelled
    "Not on <primary> · <marketplace> price", and counts in the total, the
    profit and Home's worth;
  * Steam credit never fills a gap, and an item no marketplace prices stays
    unpriced;
  * a marketplace you pick on purpose (not the primary) shows only its own
    prices, as before;
  * Home's line keeps a filled item flat (no daily price on the primary), so
    filling a gap is never a jump or a mover; Moves leaves it out (Home's
    Biggest moves card is unchanged).

Here the primary is Skinport and Waxpeer (quoting dollars) fills the gaps,
both without keys; the Pi's CSFloat and DMarket work the same way. A filled
row is exactly that marketplace's own figures (its price ladder, its fee in
its own currency, then converted), so the row, the item window and the
marketplace logos agree.

    python -X utf8 tools/test_price_gap.py
"""
import atexit
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='pgap-')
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
from marketplaces import markets  # noqa: E402
from portfolio import dashboard, price_moves, summary  # noqa: E402

SID = '76561190000000001'
NOW = int(time.time())
H = 3600
AK, GRAF, SLAB, MEDAL, OLD, ODD, INS = ('AK-47 | Redline (Field-Tested)', 'Sealed Graffiti | GGWP (Dust Brown)',
                                        'Sticker Slab | ropz (Holo, Champion) | Budapest 2025', '2024 Service Medal',
                                        'Sticker | Old Read', 'Sticker | Odd One', 'Sticker | INS | Cologne 2026')
USD_GBP = 0.7594
# name -> quantity, cost each, {source: [(hours ago, ask price, currency)]}; Waxpeer quotes dollars, as on the Pi
ITEMS = {
    AK: (1, 18.0, {'skinport': [(240, 22.0, 'GBP'), (2, 25.0, 'GBP')], 'waxpeer': [(2, 40.0, 'USD')]}),
    GRAF: (2, 0.01, {'waxpeer': [(240, 0.05, 'USD'), (2, 0.07, 'USD')], 'steam': [(2, 0.09, 'GBP')]}),
    INS: (200, 0.0225, {'waxpeer': [(2, 0.31, 'USD')]}),     # 200 copies: the fee taken in dollars, then converted
    SLAB: (1, 0.67, {'steam': [(2, 0.66, 'GBP')]}),          # Steam credit only: no cash price
    MEDAL: (1, None, {}),                                     # nobody prices it
    OLD: (1, 0.10, {'waxpeer': [(100, 0.50, 'USD')]}),       # only a read older than 48 h
    # an odd one out on Waxpeer, and White.market, whose fee the app can't work out (not in fees.py)
    ODD: (1, 0.10, {'waxpeer': [(2, 12.0, 'USD')], 'whitemarket': [(2, 0.20, 'GBP')], 'steam': [(2, 0.30, 'GBP')]}),
}
conn = db.connect()
with conn:
    for name, (qty, cost, prices) in ITEMS.items():
        conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, buy_price, buy_currency, "
                     "created_at, updated_at) VALUES (?,?,?,?,'draft',?,'GBP',1,1)", (SID, name, name, qty, cost))
        for src, pts in prices.items():
            for hours, p, cur in pts:
                conn.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                             "VALUES (?, ?, 'ask', NULL, ?, ?, ?, 5)", (name, src, NOW - hours * H, p, cur))
    conn.execute("INSERT INTO fx_rates (base, quote, rate, source, rate_date, fetched_at) VALUES ('USD','GBP',?,'test',?,?)",
                 (USD_GBP, time.strftime('%Y-%m-%d', time.gmtime(NOW)), NOW))
conn.close()
for src in ('skinport', 'waxpeer', 'whitemarket', 'steam'):
    db.set_setting(f'prices.{src}.prices.last', NOW)
markets.set_selected(['skinport', 'waxpeer', 'whitemarket'])
markets.set_fee('skinport', 8)
markets.set_fee('waxpeer', 6)
markets.set_fee('whitemarket', 5)
chk('the primary is Skinport', markets.set_primary('skinport').get('ok') and markets.primary() == 'skinport', markets.primary())
markets.set_best_includes_credit(False)

prim = dashboard.view_default()
v = dashboard.view(None, prim)
hero, rows = v['hero'], {r['market_hash_name']: r for r in v['holdings']}
print(f"valued on {hero['source_label']}: {hero['valued']} of {hero['holdings']}, worth {hero['net_total']} after fees")
wx = {r['market_hash_name']: r for r in dashboard.view(None, 'waxpeer')['holdings']}     # Waxpeer's own view

ak = rows[AK]
chk("an item the primary prices keeps the primary's price, even with a higher one elsewhere",
    ak['value'] and ak['value']['source'] == 'skinport' and ak['value']['price'] == 25.0 and not ak['value'].get('fallback'),
    ak['value'])
chk("...and the primary's fee", ak['net_each'] == 23.0, ak['net_each'])

g = rows[GRAF]
gv = g['value'] or {}
chk("an item the primary has no price for takes the other marketplace's price", gv.get('source') == 'waxpeer'
    and gv.get('fallback') is True and gv.get('price') == round(0.07 * USD_GBP, 2), gv)
chk('...and names the primary that had none (the item window says so)', gv.get('primary') == 'skinport'
    and gv.get('primary_label') == 'Skinport', gv)
chk('...labelled "Not on Skinport · Waxpeer price"', gv.get('basis') == 'Not on Skinport · Waxpeer price', gv.get('basis'))
chk('...converted from dollars, saying so', gv.get('original_price') == 0.07 and gv.get('original_currency') == 'USD'
    and (gv.get('fx') or {}).get('rate') == USD_GBP, gv)
chk("...after Waxpeer's fee", (g['fee'] or {}).get('pct') == 6 and 'not on Skinport' in (g['fee'] or {}).get('basis', ''),
    g['fee'])
chk('...and its profit counts', g['pl'] is not None and g['pct'] is not None, (g['pl'], g['pct']))

i = rows[INS]
chk("200 copies on a dollar marketplace: the fee taken in dollars, as Waxpeer's own view does (not a penny a copy off)",
    i['net_each'] == wx[INS]['net_each'] and i['net_total'] == wx[INS]['net_total'] and i['net_total'] == 44.0,
    (i['net_each'], i['net_total'], wx[INS]['net_each'], wx[INS]['net_total']))
same = []
for r in v['holdings']:
    if (r['value'] or {}).get('fallback'):
        own = {x['market_hash_name']: x for x in dashboard.view(None, r['value']['source'])['holdings']}[r['market_hash_name']]
        if (r['value']['price'], r['net_each'], r['net_total'], r['pl']) != ((own['value'] or {}).get('price'), own['net_each'],
                                                                            own['net_total'], own['pl']):
            same.append((r['market_hash_name'], r['net_total'], own['net_total']))
chk("every filled row is exactly that marketplace's own figures (the item window and the logos show those)", not same, same)

chk('Steam credit never fills a gap', rows[SLAB]['value'] is None and rows[SLAB]['net_total'] is None, rows[SLAB]['value'])
chk('an item nobody prices stays unpriced', rows[MEDAL]['value'] is None, rows[MEDAL]['value'])
chk('a read older than 48 h does not fill a gap', rows[OLD]['value'] is None, rows[OLD]['value'])
chk('an odd one out (over 40% above every other) does not fill a gap at its odd price',
    (rows[ODD]['value'] or {}).get('source') != 'waxpeer', rows[ODD]['value'])
chk("...nor a marketplace whose fee the app can't work out (so it stays unpriced)", rows[ODD]['value'] is None,
    rows[ODD]['value'])

filled = hero.get('filled') or {}
fill_net = round(g['net_total'] + i['net_total'], 2)
chk('the hero counts the filled items in the worth', hero['net_total'] == round(23.0 + fill_net, 2), hero['net_total'])
chk('...and says how many, and for how much', filled.get('items') == 2 and filled.get('net_total') == fill_net
    and filled.get('by') == {'Waxpeer': fill_net}, filled)
chk('...in a note', any('Not on Skinport' in n and '2 items' in n for n in hero['notes']), hero['notes'])
chk('valued counts them too (3 of 7: the medal, the slab, the old read and the odd one have none)', hero['valued'] == 3,
    hero['valued'])

wv = dashboard.view(None, 'waxpeer')
chk('a marketplace picked on purpose shows only its own prices', not wv['hero'].get('filled')
    and all(not (r['value'] or {}).get('fallback') for r in wv['holdings']) and wx[AK]['value']['source'] == 'waxpeer',
    wv['hero'].get('filled'))
chk('...so an item it has no price for stays unpriced there', all(wx[n]['value'] is None for n in (SLAB, MEDAL)))

s = summary.first_screen(None, view=v, now=NOW)
chk("Home's worth is the Portfolio's, filled items included", s['worth'] == hero['net_total'], (s['worth'], hero['net_total']))
pts = s['line']['points']
chk('the line keeps the filled items flat: they are in every day, so filling is never a jump',
    len(pts) >= 2 and round(pts[0]['value'] - 22.0 / 25.0 * 23.0, 2) == fill_net, [(p['day'], p['value']) for p in pts])
movers = [m['market_hash_name'] for side in ('up', 'down') for m in (s['movers'] or {}).get(side, [])]
chk('...and never a mover', not {GRAF, INS} & set(movers), movers)

m = price_moves.moves('30d', None, 'money', 1, 1, now=NOW)
names = [x['market_hash_name'] for side in ('up', 'down') for x in m[side]['items']]
chk("Moves (Home's Biggest moves) still shows the primary's moves", AK in names, names)
chk('...and leaves filled items out, as before', not {GRAF, INS} & set(names), names)

print()
print('price gap: ' + ('all ok' if not fails else f'{len(fails)} FAILED: ' + '; '.join(fails)))
sys.exit(1 if fails else 0)
