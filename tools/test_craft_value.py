#!/usr/bin/env python3
"""Roadmap 8b — craft value.

Offline: urllib.request.urlopen is blocked before the app is imported, and the
model runs against a COPY of cs2tracker.db taken with the SQLite backup API,
so the live database is never written. Lives in tools/ (not a temp folder) so
it survives between sessions.

    python -X utf8 tools/test_craft_value.py
"""
import atexit
import os
import shutil
import sqlite3
import sys
import tempfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _no_net(*a, **k):
    raise AssertionError('network call attempted')


urllib.request.urlopen = _no_net

TMP = tempfile.mkdtemp(prefix='craftvalue-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
COPY = os.path.join(TMP, 'copy.db')
_src = sqlite3.connect(f'file:{os.path.join(ROOT, "cs2tracker.db")}?mode=ro', uri=True)
_dst = sqlite3.connect(COPY)
_src.backup(_dst)
_src.close()
_dst.close()

os.chdir(ROOT)
sys.path.insert(0, os.path.join(ROOT, 'app'))
import server  # noqa: E402

server.DB_PATH = COPY
fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


def near(a, b, tol=0.011):
    return a is not None and b is not None and abs(a - b) <= tol


print('1. RETENTION TIERS')
R = server.sticker_retention
chk('no price -> None', R(None) is None and R(0) is None)
chk('£0.50 -> 0-2%', R(0.5) == (0.0, 0.02))
chk('£1.00 starts the next tier', R(1.0) == (0.03, 0.07))
chk('£50 -> the 5-10% rule', R(50) == (0.05, 0.10))
chk('£5,000 -> 8-15%', R(5000) == (0.08, 0.15))
lo, hi = R(50, matched=True)
chk('matched craft lifts the band 1.5x / 2x', near(lo, 0.075, 1e-9) and near(hi, 0.20, 1e-9), (lo, hi))

print('\n2. A REAL ITEM, PRICED FROM LOCAL TABLES ONLY')
AK = 'AK-47 | Phantom Disruptor (Field-Tested)'
PARTS = [{'kind': 'sticker', 'name': 'Sticker | FURIA (Holo) | Stockholm 2021'},
         {'kind': 'sticker', 'name': 'Sticker | Crown (Foil)'},
         {'kind': 'charm', 'name': 'Charm | Die-cast AK'},
         {'kind': 'sticker', 'name': 'Sticker | Titan (Holo) | Katowice 2014'}]
v = server.craft_value(AK, PARTS)
for ln in v['lines']:
    print(f"     {ln['name'][:44]:<45} x{ln['count']} unit {ln['unit']}  {str(ln['basis']):<19} "
          f"{ln['rule']:<10} keep {ln['keepLow']}-{ln['keepHigh']}  -> {ln['valueLow']}-{ln['valueHigh']}")
print(f"     skin {v['skin']}\n     full-price {v['stickerPriceTotal']}  realistic {v['realistic']}  "
      f"loss {v['lossPct']}  unpriced {v['unpriced']}")
chk('skin priced from recorded Steam history', v['skin']['basis'] == 'steam' and v['skin']['price'])
L = {ln['name']: ln for ln in v['lines']}
chk('sticker WITH Steam history uses it',
    L['Sticker | FURIA (Holo) | Stockholm 2021']['basis'] == 'steam')
chk('sticker with only a Skinport ask is bridged, and labelled',
    L['Sticker | Crown (Foil)']['basis'] == 'skinport_ask')
titan = L['Sticker | Titan (Holo) | Katowice 2014']
chk('unlisted Katowice 2014 holo falls back to Skinport suggested, and labelled',
    titan['basis'] == 'skinport_suggested')
# Above Steam's $2,000 wallet cap nothing trades on Steam, so the Steam premium
# must not be applied — this once turned £68k into £99.9k.
_c = sqlite3.connect(COPY)
_sug = _c.execute("SELECT suggested_price FROM skinport_items WHERE market_hash=?",
                  ('Sticker | Titan (Holo) | Katowice 2014',)).fetchone()[0]
_c.close()
chk('above the Steam wallet cap the Skinport figure is NOT scaled up',
    titan['aboveSteamCap'] and near(titan['unit'], _sug, 0.02), (titan['unit'], _sug))
chk('below the cap the Steam premium still applies',
    not crown_line['aboveSteamCap'] if (crown_line := L['Sticker | Crown (Foil)']) else False)
ch = L['Charm | Die-cast AK']
chk('charm is detachable and keeps 100%',
    ch['rule'] == 'detachable' and ch['valueLow'] == ch['full'] == ch['valueHigh'])
crown = L['Sticker | Crown (Foil)']
chk('Crown Foil (over £100) sits in the 8-15% tier', (crown['keepLow'], crown['keepHigh']) == (0.08, 0.15))
priced = [ln for ln in v['lines'] if ln['valueLow'] is not None]
chk('full-price total = skin + every priced part',
    near(v['stickerPriceTotal'], v['skin']['price'] + sum(ln['full'] for ln in priced), 0.05))
chk('realistic low = skin + sum of line lows',
    near(v['realistic']['low'], v['skin']['price'] + sum(ln['valueLow'] for ln in priced), 0.05))
chk('realistic high = skin + sum of line highs',
    near(v['realistic']['high'], v['skin']['price'] + sum(ln['valueHigh'] for ln in priced), 0.05))
chk('low <= high <= full price', v['realistic']['low'] <= v['realistic']['high'] <= v['stickerPriceTotal'])
chk('declares its currency', v['currency'] == 'GBP')

print('\n3. MATCHED, SOUVENIR, SLAB, UNPRICED')
CROWN = {'kind': 'sticker', 'name': 'Sticker | Crown (Foil)'}
m = server.craft_value(AK, [CROWN] * 4)
chk('4 identical stickers collapse into one line x4', len(m['lines']) == 1 and m['lines'][0]['count'] == 4)
chk('...priced as a matched craft', m['lines'][0]['rule'] == 'matched' and m['lines'][0]['keepHigh'] == 0.30)
chk('3 identical is not a matched craft', server.craft_value(AK, [CROWN] * 3)['lines'][0]['rule'] == 'applied')
sv = server.craft_value(AK, [CROWN], souvenir=True)
chk('souvenir stickers are shown but kept out of every total',
    sv['lines'][0]['rule'] == 'souvenir' and sv['lines'][0]['full'] and sv['extras']['full'] == 0
    and sv['realistic']['low'] == sv['skin']['price'] and sv['lossPct'] is None)
sl = server.craft_value(AK, [{'kind': 'sticker slab', 'name': 'Sticker | Fireball'}])
chk('slab priced under its own market name',
    sl['lines'][0]['name'] == 'Sticker Slab | Fireball' and sl['lines'][0]['unit'])
chk('slab is detachable', sl['lines'][0]['rule'] == 'detachable')
u = server.craft_value(AK, [{'kind': 'sticker', 'name': 'Sticker | Definitely Not Real 1999'}])
chk('unknown sticker listed as unpriced, never counted as zero',
    u['unpriced'] == ['Sticker | Definitely Not Real 1999'] and not u['complete'] and u['extras']['full'] == 0)
ns = server.craft_value('Nope | Not A Skin (Field-Tested)', PARTS[:1])
chk('unpriced skin -> no totals, parts still valued',
    ns['realistic'] is None and ns['stickerPriceTotal'] is None and ns['lines'][0]['full'])

print('\n4. CURRENCY')
rate, cur = server._hist_fx('USD')
vu = server.craft_value(AK, PARTS, currency='USD')
if cur == 'USD':
    chk('USD converts every figure by one rate',
        near(vu['realistic']['high'], v['realistic']['high'] * rate, 0.1) and vu['currency'] == 'USD')
else:
    chk('no live rates -> stays GBP and says so', vu['currency'] == 'GBP')
chk('tiers decided in GBP, not re-bucketed by display currency',
    [ln['keepHigh'] for ln in vu['lines']] == [ln['keepHigh'] for ln in v['lines']])

print('\n5. STEAM FETCH IS OPT-IN AND CAPPED')
calls = []
_orig = server.steam_price_overview
server.steam_price_overview = lambda n, c='GBP', fresh=False: calls.append(n)
FAKES = PARTS + [{'kind': 'sticker', 'name': f'Sticker | Fake {i}'} for i in range(8)]
server.craft_value(AK, FAKES)
chk('without fetch=1: zero Steam requests', calls == [])
r = server.craft_value(AK, FAKES, fetch=True, max_fetch=5)
chk('fetch=1 requests only UNPRICED names, capped', len(calls) == 5 and all('Fake' in c for c in calls), calls)
chk('reports how many it fetched', r['fetched'] == 5)
calls.clear()
server.craft_value(AK, PARTS, fetch=True)
chk('everything priced already -> fetch sends nothing', calls == [])
server.steam_price_overview = _orig

print('\n6. THE ROUTE')
src = open(os.path.join(ROOT, 'app', 'server.py'), encoding='utf-8').read()
chk('route registered once', src.count("elif path == '/api/craftvalue':") == 1)
chk('fetch cap is clamped server-side', 'max(1, min(10, int(params.get(\'max\', 5))))' in src)

print('\nCRAFT VALUE MODEL VERIFIED' if not fails else f'\n*** {len(fails)} FAILURES ***')
for f in fails:
    print('  -', f)
sys.exit(1 if fails else 0)
