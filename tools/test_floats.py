#!/usr/bin/env python3
"""Floats (.scratch/floats/spec.md, owner, 30 Oct 2026): one item's listings in a
float range on CSFloat, DMarket and Waxpeer (portfolio/marketplaces/floats.py),
put together by app/server.float_search, on a throwaway Portfolio with scripted
marketplaces (no network).

Checks:
  * CSFloat is asked with the range (min_float / max_float); DMarket and Waxpeer
    by name (documented endpoints, the key as each documents it), the range
    kept here; only the exact name; prices in USD from cents / cents / mills;
  * float, pattern, phase; an inspect link only when the marketplace sent a
    steam:// CS2 one; CSFloat's listing link, the others' search;
  * a second ask within 5 minutes sends nothing; another range on DMarket and
    Waxpeer sends nothing either (the range is applied here);
  * no key: a plain reason, nothing sent; a marketplace refusing: a reason;
  * float_search: GBP, one list cheapest first, one line a marketplace;
  * the background per-item reader leaves listings alone (it stores nothing);
  * the odd-price check on buy prices: over 40% below, as it says.

    python -X utf8 tools/test_floats.py
"""
import atexit
import os
import shutil
import sys
import tempfile
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _no_net(*a, **k):
    raise AssertionError('network call attempted')


urllib.request.urlopen = _no_net
TMP = tempfile.mkdtemp(prefix='floats-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import clock, db, http, vault  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


NOW = [1793318400]
clock.now = lambda: NOW[0]
db.init()
vault.ensure()
from marketplaces import best, client, ed25519, floats, keys  # noqa: E402
from portfolio import item_reads  # noqa: E402

client.register_all()
T = http.ScriptedTransport()
http.set_transport(T)
NAME = 'AK-47 | Redline (Field-Tested)'
ST = 'StatTrak™ AK-47 | Redline (Field-Tested)'
INSPECT = 'steam://rungame/730/76561202255233023/+csgo_econ_action_preview%20S1A2D3'
CSF = 'https://csfloat.com/api/v1/listings'
DM = 'https://api.dmarket.com/marketplace-api/v2/offers'
WX = 'https://api.waxpeer.com/v2/search-items-by-name'


def csf(lid, cents, fl, seed, name=NAME, link=INSPECT):
    return {'id': lid, 'price': cents, 'type': 'buy_now',
            'item': {'market_hash_name': name, 'float_value': fl, 'paint_seed': seed, 'inspect_link': link}}


def dm(oid, cents, fl, seed, title=NAME, locked=False, link=INSPECT):
    return {'offerId': oid, 'priceCents': str(cents), 'locked': locked,
            'attributes': {'title': title, 'cs2': {'float': str(fl), 'paintSeed': seed, 'phase': '',
                                                   'inspectInGameUri': link}}}


def wx(iid, mills, fl, name=NAME, phase=None):
    return {'item_id': iid, 'name': name, 'price': mills, 'float': fl, 'phase': phase, 'image': 'https://x/y.png'}


def script():
    for pfx in (CSF, DM, WX):
        T.reset('GET', pfx)
    T.add('GET', CSF, body={'data': [csf('c1', 2500, 0.2012, 661), csf('c2', 2400, 0.3011, 12, link='https://evil/x'),
                                     csf('c3', 2000, 0.25, 5, name=ST)]})
    T.add('GET', DM, body={'items': [dm('d1', 2300, 0.16, 7), dm('d2', 2200, 0.5, 8), dm('d3', 2100, 0.17, 9, title=ST),
                                     dm('d4', 2000, 0.18, 10, locked=True), dm('d5', 2600, 0.19, 0, link='')],
                           'total': '5', 'cursor': ''})
    T.add('GET', WX, body={'success': True, 'items': {NAME: [wx('w1', 22500, 0.155), wx('w2', 19000, 0.9),
                                                             wx('w3', 24000, 0.2, phase='phase-2')]}})


print('no key')
script()
r = floats.find(NAME, 0.15, 0.38, cap_s=5)
chk('each says to add its key, nothing sent', all(r[m]['status'] == 'no_key' and 'key in Settings' in r[m]['reason']
                                                  for m in floats.MARKETS) and not T.calls, r)

keys.save('csfloat', {'api_key': 'csfloat-test-key-123'})
SEED = bytes(range(32))
PUB = ed25519.public_key(SEED).hex()
keys.save('dmarket', {'public_key': PUB, 'secret_key': SEED.hex() + PUB})
keys.save('waxpeer', {'api_key': 'waxpeer-test-key-456'})
floats._kept.clear()

print('a find')
r = floats.find(NAME, 0.15, 0.38, cap_s=10)
sent = {u.split('?')[0]: (u, h) for _, u, h, _ in T.calls}
chk('one request each', len(T.calls) == 3 and set(sent) == {CSF, DM, WX}, [c[1].split('?')[0] for c in T.calls])
cq = urllib.parse.parse_qs(urllib.parse.urlsplit(sent[CSF][0]).query)
chk('CSFloat: the name and the range', cq.get('market_hash_name') == [NAME] and cq.get('min_float') == ['0.15']
    and cq.get('max_float') == ['0.38'] and cq.get('type') == ['buy_now'] and cq.get('sort_by') == ['lowest_price'], cq)
dq = urllib.parse.parse_qs(urllib.parse.urlsplit(sent[DM][0]).query)
chk('DMarket: by name, cheapest first, signed', dq.get('title') == [NAME] and dq.get('gameId') == ['a8db']
    and dq.get('orderBy') == ['price'] and 'X-Request-Sign' in sent[DM][1] and 'floatPart' not in sent[DM][0], dq)
wq = urllib.parse.parse_qs(urllib.parse.urlsplit(sent[WX][0]).query)
chk('Waxpeer: by name, its key as the api parameter', wq.get('name') == [NAME] and wq.get('api') == ['waxpeer-test-key-456'], wq)
ids = {m: [x['id'] for x in r[m]['rows']] for m in floats.MARKETS}
chk('only the exact name, inside the range, not reserved, cheapest first',
    ids == {'csfloat': ['c2', 'c1'], 'dmarket': ['d1', 'd5'], 'waxpeer': ['w1', 'w3']}, ids)
c1 = next(x for x in r['csfloat']['rows'] if x['id'] == 'c1')
chk("CSFloat: USD from cents, float, pattern, its inspect link, the listing's own page",
    c1['price'] == 25.0 and c1['float'] == 0.2012 and c1['seed'] == 661 and c1['inspect'] == INSPECT
    and c1['url'] == 'https://csfloat.com/item/c1', c1)
chk('a link that is not a steam:// CS2 one is dropped', next(x for x in r['csfloat']['rows'] if x['id'] == 'c2')['inspect'] is None)
d1 = r['dmarket']['rows'][0]
chk("DMarket: USD from cents, its inspect link, DMarket's search for it", d1['price'] == 23.0 and d1['inspect'] == INSPECT
    and d1['url'].startswith('https://dmarket.com/') and 'Redline' in urllib.parse.unquote(d1['url']), d1)
chk('a pattern of 0 / no link: shown as none', r['dmarket']['rows'][1]['seed'] is None and r['dmarket']['rows'][1]['inspect'] is None)
w3 = r['waxpeer']['rows'][1]
chk('Waxpeer: USD from mills, the phase written out, no pattern or inspect link', w3['price'] == 24.0
    and w3['phase'] == 'Phase 2' and w3['seed'] is None and w3['inspect'] is None, w3)
chk('each says how many it looked through', [r[m]['scanned'] for m in floats.MARKETS] == [50, 100, 50]
    and r['csfloat']['ranged'] and not r['dmarket']['ranged'])
chk('each carries its name', [r[m]['label'] for m in floats.MARKETS] == ['CSFloat', 'DMarket', 'Waxpeer'],
    [r[m]['label'] for m in floats.MARKETS])

print('kept 5 minutes')
NOW[0] += 60                    # each marketplace's own window is open again (time.time keeps the 5 minutes)
n = len(T.calls)
floats.find(NAME, 0.15, 0.38, cap_s=5)
chk('the same ask again: nothing sent', len(T.calls) == n, T.calls[n:])
r2 = floats.find(NAME, 0.15, 0.17, cap_s=5)
chk('another range: only CSFloat asked again (the others are filtered here)',
    [c[1].split('?')[0] for c in T.calls[n:]] == [CSF], [c[1].split('?')[0] for c in T.calls[n:]])
chk('... and DMarket and Waxpeer narrowed to it', [x['id'] for x in r2['dmarket']['rows']] == ['d1']
    and [x['id'] for x in r2['waxpeer']['rows']] == ['w1'], r2['waxpeer'])
r3 = floats.find(NAME, 0.38, 0.15, cap_s=5)
chk('a range typed backwards is turned round', [x['id'] for x in r3['waxpeer']['rows']] == ['w1', 'w3'])

print('refused')
NOW[0] += 60
floats._kept.clear()
T.reset('GET', WX)
T.add('GET', WX, status=401, body={'success': False, 'msg': 'wrong api'})
r = floats.find(NAME, 0.15, 0.38, cap_s=10)
chk('Waxpeer refusing: a reason, the others still answer', r['waxpeer']['status'] == 'unavailable'
    and r['waxpeer']['reason'] and r['csfloat']['status'] == 'ok', r['waxpeer'])
chk('logos for the page: Steam and Skinport too', set(floats.looks(floats.MARKETS + ('steam', 'skinport')))
    == {'csfloat', 'dmarket', 'waxpeer', 'steam', 'skinport'})

print('the background reader')
got = {(s, c) for s, c, _ in item_reads.caps()}
chk('reads prices and history, never listings', not any(c == 'listings' for _, c in got)
    and ('csfloat', 'prices') in got and ('dmarket', 'sales_history') in got, sorted(got))

print('odd prices (buy side)')


def flagged(p):
    import time
    now = time.time()
    rs = [{'id': m, 'label': m, 'ask': a, 'ts': now - 60, 'listed': 5, 'cash': True} for m, a in
          (('a', p), ('b', 10.0), ('c', 10.5))]
    return best.rank(rs, 'buy', now=now)['rows'][0]['check']


chk('35% below every other: not odd (it was flagged from about 29%)', not flagged(6.5))
chk('45% below every other: odd', flagged(5.5))

print('float_search (the app)')
sys.path.insert(0, os.path.join(ROOT, 'app'))
import pf_bridge  # noqa: E402

FOUND = {'csfloat': {'status': 'ok', 'rows': [dict(c1, market='csfloat')], 'scanned': 50, 'ranged': True, 'label': 'CSFloat'},
         'dmarket': {'status': 'ok', 'rows': [dict(d1, market='dmarket')], 'scanned': 100, 'ranged': False, 'label': 'DMarket'},
         'waxpeer': {'status': 'no_key', 'reason': 'Add your Waxpeer key in Settings to see its floats.', 'label': 'Waxpeer'}}
pf_bridge.floats = lambda n, lo, hi: {'found': FOUND, 'looks': {'steam': {'title': 'Steam'}}}
pf_bridge.usd_to_gbp = lambda: 0.8
import server  # noqa: E402
res = server.float_search(NAME, 0.15, 0.38)
chk('in GBP, one list, cheapest first', [(x['market'], x['gbp']) for x in res['listings']] == [('dmarket', 18.4), ('csfloat', 20.0)],
    res.get('listings'))
chk('one line a marketplace: how many, or why none', [(m['id'], m['count'], m['status']) for m in res['markets']]
    == [('csfloat', 1, 'ok'), ('dmarket', 1, 'ok'), ('waxpeer', 0, 'no_key')] and res['markets'][2]['reason'], res['markets'])
pf_bridge.floats = lambda *a: None
chk('the Portfolio not loaded: a reason', server.float_search(NAME, 0, 1)['status'] == 'unavailable')
pf_bridge.floats = lambda *a: 1 / 0
chk('anything going wrong: a reason, never raises', server.float_search(NAME, 0, 1)['status'] == 'unavailable')

html = open(os.path.join(ROOT, 'web', 'vendor', 'ui-new.html'), encoding='utf-8').read()
chk('the page asks /api/floats and Steam together', '/api/floats?' in html and '/api/inspect?' in html
    and 'onclick="msFloats(${i})"' in html)

print('\nFLOATS VERIFIED' if not fails else f'\n*** {len(fails)} FAILED ***')
sys.exit(1 if fails else 0)
