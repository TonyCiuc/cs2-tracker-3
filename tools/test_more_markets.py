#!/usr/bin/env python3
"""The marketplaces added for their price lists (1 Nov 2026, owner: "what other
cs2 market places are there available for us to add? ... add them, every
single market place available. Then provide me a feature to select what market
places it can be tracked"). docs/portfolio/marketplaces-research.md has what
each one's own docs say.

On a throwaway Portfolio, no network (marketplaces/fake.py FakeFeeds answers
from tests/fixtures/<id>/, made-up values in each list's real shape):
  * five manifests that pass the registry's checks: Market.CSGO, White.market
    and LIS-SKINS (no key), CS.DEALS and ShadowPay (a key, sent as Bearer);
  * the real lists as read on 1 Nov 2026 (when this PC still has the copies)
    and the fixtures map to one Asking price per item: text dollars
    (Market.CSGO), cents (CS.DEALS), LIS-SKINS' tradable-now price, the cheapest
    Doppler phase (White.market, ShadowPay) with the rows' counts added;
  * an Update keeps a history only for what you hold or watch; every other
    item keeps its latest price (no price_points row), so Market Search and
    Browse have it and compacting leaves it alone;
  * a list whose prices don't sit with the other marketplaces' (a wrong
    currency) is not stored, and says why; one whose docs don't state its
    currency waits until it can be compared;
  * gzip is asked for; a keyed one sends nothing without its key;
  * the new ones appear ticked; unticked, no background job reads them.

    python -X utf8 tools/test_more_markets.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='moremk-')
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'app'))
import pf_bridge  # noqa: E402

if pf_bridge.load() is None:
    sys.exit(f'FAIL: the Portfolio did not load: {pf_bridge.error()}')
from core import db, fetch_status, fx, http, ratelimit  # noqa: E402
from marketplaces import asking, client, fake, keys, markets, registry  # noqa: E402
from portfolio import item_reads, price_history, pricing  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


NEW = ('marketcsgo', 'whitemarket', 'lisskins', 'csdeals', 'shadowpay')
FEEDS = fake.FakeFeeds()
http.set_transport(fake.Router(FEEDS, fake.FakeWaxpeer(), fake.FakeFrankfurter(), fake.FakeSkinport()))
fx.rate = lambda cur, home='GBP': {'rate': 0.75} if cur == 'USD' else ({'rate': 1.0} if cur == 'GBP' else None)
AK, KW, KAR = 'AK-47 | Redline (Field-Tested)', 'Kilowatt Case', '★ Karambit | Doppler (Factory New)'

print('the manifests')
for mid in NEW:
    m = registry.get(mid)
    chk(f'{mid}: passes the registry checks', m is not None and registry.validate(m) == [],
        registry.validate(m) if m else 'missing')
chk('Market.CSGO: its documented 5 a second', registry.limit_text(registry.get('marketcsgo')) == '5 requests per second')
chk('White.market and ShadowPay: our own cautious limit, said so',
    all('our own cautious limit' in registry.limit_text(registry.get(i)) for i in ('whitemarket', 'shadowpay')))
chk('CS.DEALS: its documented 30 a minute for every price',
    registry.limit_text(registry.get('csdeals')) == '30 requests per 1 min')
chk('LIS-SKINS and ShadowPay: a currency their docs don\'t state, said, and checked every read',
    all(registry.get(i)['capabilities']['prices'].get('currency_documented') is False
        and registry.get(i)['capabilities']['prices'].get('units_check') for i in ('lisskins', 'shadowpay')))
chk('none quotes a fee its own pages don\'t give', all(registry.get(i)['fees'] == [] for i in NEW))

print('the real lists, read 1 Nov 2026')
SAMPLES = os.environ.get('MORE_MARKETS_SAMPLES') or ''
if SAMPLES and os.path.isdir(SAMPLES):
    for mid, f in (('marketcsgo', 'tm.json'), ('whitemarket', 'wm.json'), ('lisskins', 'lis.json')):
        pts = client.map_rows(registry.get(mid)['capabilities']['prices']['mapping'],
                              json.load(open(os.path.join(SAMPLES, f), encoding='utf-8')))
        names = [p['market_hash_name'] for p in pts]
        ak = next((p for p in pts if p['market_hash_name'] == AK), None)
        zero = sum(1 for p in pts if p['price'] <= 0)          # kept (the owner's data rule): an Asking price of none listed
        chk(f'{mid}: about 20,000+ items, one point each, in dollars', len(pts) > 20000 and len(names) == len(set(names))
            and all(p['currency'] == 'USD' for p in pts) and zero <= 5, (len(pts), len(set(names)), zero))
        chk(f'... AK-47 | Redline (FT) between $10 and $60 with a listed count', ak and 10 < ak['price'] < 60
            and (ak['quantity'] or 0) > 0, ak)
else:
    print('  skip: no saved copies here (MORE_MARKETS_SAMPLES)')

print('the fixtures mapped')


def mapped(mid, fixture):
    return {p['market_hash_name']: p for p in client.map_rows(registry.get(mid)['capabilities']['prices']['mapping'],
                                                              json.load(open(os.path.join(fake.FIXTURE_ROOT, fixture))))}


tm = mapped('marketcsgo', 'marketcsgo/prices_usd.json')
chk('Market.CSGO: "16.250" -> 16.25 dollars, volume "371" -> 371 listed', tm[AK]['price'] == 16.25
    and tm[AK]['quantity'] == 371 and tm[AK]['currency'] == 'USD', tm[AK])
wm = mapped('whitemarket', 'whitemarket/prices_730.json')
chk('White.market: a Doppler\'s three phase rows -> the cheapest, their counts added', wm[KAR]['price'] == 1159.0
    and wm[KAR]['quantity'] == 6 and len(wm) == 3, wm.get(KAR))
lis = mapped('lisskins', 'lisskins/csgo.json')
chk('LIS-SKINS: the tradable-now price (16.1), not the locked one (15.8)', lis[AK]['price'] == 16.1, lis[AK])
chk('... an item with none tradable now has no price', 'AWP | Asiimov (Battle-Scarred)' not in lis, sorted(lis))
cd = mapped('csdeals', 'csdeals/prices_all.json')
chk('CS.DEALS: 1599 cents -> $15.99, stock 14', cd[AK]['price'] == 15.99 and cd[AK]['quantity'] == 14, cd[AK])
chk('... none listed (null): no price', 'Revolution Case' not in cd, sorted(cd))
one = client.map_rows(registry.get('whitemarket')['capabilities']['prices']['mapping'], [
    {'market_hash_name': KAR, 'price': '0.000', 'market_product_count': 1},
    {'market_hash_name': KAR, 'price': '1200.000', 'market_product_count': 1}])
chk('... a phase row at 0 never hides a real price', len(one) == 1 and one[0]['price'] == 1200.0, one)
odd = client.map_rows(registry.get('whitemarket')['capabilities']['prices']['mapping'], [
    {'market_hash_name': 'A', 'price': '1e309', 'market_product_count': 1},
    {'market_hash_name': 'B', 'price': 'nan', 'market_product_count': 1},
    {'market_hash_name': 'C', 'price': '-inf', 'market_product_count': 1},
    {'market_hash_name': 'D', 'price': '2.500', 'market_product_count': 1}])
chk('... an infinite or NaN price is never stored (3 Nov 2026: "1e309" used to pass)',
    [p['market_hash_name'] for p in odd] == ['D'], odd)
sp = mapped('shadowpay', 'shadowpay/prices.json')
chk('ShadowPay: the cheapest phase, volumes added', sp[KAR]['price'] == 1180.0 and sp[KAR]['quantity'] == 3, sp[KAR])

print('which are shown')
markets.invalidate()
avail = markets.available_ids()
chk('Market.CSGO, White.market and LIS-SKINS need no key: available and ticked',
    {'marketcsgo', 'whitemarket', 'lisskins'} <= set(markets.selected_ids()), markets.selected_ids())
chk('CS.DEALS and ShadowPay wait for a key', not ({'csdeals', 'shadowpay'} & set(avail)), avail)
v = {m['id']: m for m in markets.view()['markets']}
chk('their item links', v['marketcsgo']['search_url'].startswith('https://market.csgo.com/en/?search=')
    and v['whitemarket']['search_url'].startswith('https://white.market/item?appId=730&nameHash='), v['marketcsgo'])
chk('short names', v['marketcsgo']['label'] == 'Market.CSGO' and v['lisskins']['label'] == 'LIS-SKINS')

print('an Update: history for what you hold, the latest price for the rest')
NOW = int(time.time())
pricing.watch(AK)                     # watched: recorded like a held item
before = len(FEEDS.calls)
r = pricing.refresh('marketcsgo')
sent = FEEDS.calls[before:]
chk('one request, asking for gzip', r['ok'] and len(sent) == 1 and sent[0][4] == 'gzip', (r, sent))


def rows(sql, *a):
    c = db.connect()
    try:
        return c.execute(sql, a).fetchall()
    finally:
        c.close()


pts = rows("SELECT market_hash_name, price FROM price_points WHERE source='marketcsgo'")
lat = {r[0]: (r[1], r[2]) for r in rows("SELECT market_hash_name, price, id FROM price_latest WHERE source='marketcsgo'")}
chk('the held item has a history row', [p[0] for p in pts] == [AK], pts)
chk('every item has its latest price', set(lat) == set(tm) and lat[KW][0] == 0.54, lat)
chk('... the others with no history row behind them (id 0)', lat[KW][1] == 0 and lat[AK][1] > 0, lat)
a = asking.rows([KW])
row = next((x for x in a.get(KW, []) if x['id'] == 'marketcsgo'), None)
chk('Market Search\'s Asking price: $0.54 at 0.75 = £0.41, listed 10231', row and row['ask'] == 0.41
    and row['listed'] == 10231 and not row['none_listed'], row)
FEEDS.prices['marketcsgo/prices_usd.json'] = {'success': True, 'currency': 'USD', 'items': [
    {'market_hash_name': AK, 'volume': '370', 'price': '16.250'}, {'market_hash_name': KW, 'volume': '10000', 'price': '0.600'},
    {'market_hash_name': 'AWP | Asiimov (Battle-Scarred)', 'volume': '12', 'price': '71.900'}]}
db.set_setting(pricing._last_key('marketcsgo', 'prices'), NOW - 3600)
conn = db.connect()
with conn:                            # the first read two hours ago (a read's own seconds count as one read)
    conn.execute("UPDATE price_latest SET ts=ts-7200 WHERE source='marketcsgo'")
    conn.execute("UPDATE price_seen SET ts=ts-7200 WHERE source='marketcsgo'")
conn.close()
pricing.refresh('marketcsgo')
lat = {r[0]: r[1] for r in rows("SELECT market_hash_name, price FROM price_latest WHERE source='marketcsgo'")}
chk('a changed price replaces the latest one; still no history row', lat[KW] == 0.6 and
    len(rows("SELECT 1 FROM price_points WHERE source='marketcsgo' AND market_hash_name=?", KW)) == 0, lat)
a = asking.rows(['Sticker | Titan (Holo) | Katowice 2014'])
st = next((x for x in a.get('Sticker | Titan (Holo) | Katowice 2014', []) if x['id'] == 'marketcsgo'), None)
chk('an item the newer list left out: none listed', st and st['none_listed'], st)
price_history.rollup()
done = price_history.compact(now=NOW + 60 * 86400)
chk('compacting leaves a latest-only price alone', [tuple(r) for r in rows(
    "SELECT price FROM price_latest WHERE source='marketcsgo' AND market_hash_name=?", KW)] == [(0.6,)], done)
connect, sql = db.connect, []


def traced():
    c = connect()
    c.set_trace_callback(sql.append)
    return c


db.connect = traced
try:
    has = (pricing._has_prices('marketcsgo'), pricing._has_prices('csdeals'))
finally:
    db.connect = connect
# 1 Nov 2026: price_points has no index on source; the deploy trial's Home went 0.9 s -> 5.6 s
chk('has prices: asked of the latest prices, never a read of every recorded price',
    has == (True, False) and sql and not any('price_points' in s for s in sql), (has, sql))
del FEEDS.prices['marketcsgo/prices_usd.json']

print('a list that isn\'t in the currency it was taken to be in')
ratelimit.register('whitemarket', 100, 1)      # the test's reads come seconds apart; its own 1 per 10 s stays in the manifest
ref = [(f'Ref item {i}', 'waxpeer', 'ask', None, NOW - 600, 10.0 + i, 'USD', 5) for i in range(40)]
conn = db.connect()
with conn:
    conn.executemany('INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) '
                     'VALUES (?,?,?,?,?,?,?,?)', ref)
conn.close()
FEEDS.prices['whitemarket/prices_730.json'] = [{'market_hash_name': f'Ref item {i}', 'price': f'{(10.0 + i) * 92:.3f}',
                                                 'market_product_count': 1, 'paint_index': '0'} for i in range(40)]
r = pricing.refresh('whitemarket')
chk('92 times the others (roubles, say): refused, nothing stored', not r['ok'] and r['errors'][0]['code'] == 'units'
    and not rows("SELECT 1 FROM price_latest WHERE source='whitemarket'"), r['errors'])
chk('... said plainly', '92.00 times' in r['message'] and 'not used' in r['message'], r['message'])
chk('... and in the Fetch status panel', any(e['source'] == 'whitemarket' and (e.get('last_error') or {}).get('code') == 'units'
                                            for e in fetch_status.panel()['sources']))
FEEDS.prices['whitemarket/prices_730.json'] = [{'market_hash_name': f'Ref item {i}', 'price': f'{(10.0 + i) * 1.03:.3f}',
                                                 'market_product_count': 1, 'paint_index': '0'} for i in range(40)]
db.set_setting(pricing._last_key('whitemarket', 'prices'), 0)
r = pricing.refresh('whitemarket')
chk('the same items 1.03 times the others: stored', r['ok'] and len(rows("SELECT 1 FROM price_latest WHERE source='whitemarket'")) == 40, r['message'])
del FEEDS.prices['whitemarket/prices_730.json']
r = pricing.refresh('lisskins')
chk('LIS-SKINS (currency not in its docs) with too few items to compare: waits, nothing stored',
    not r['ok'] and r['errors'][0]['code'] == 'units' and 'can\'t be checked' in r['message']
    and not rows("SELECT 1 FROM price_latest WHERE source='lisskins'"), r['message'])
db.set_setting(pricing._last_key('whitemarket', 'prices'), 0)
r = pricing.refresh('whitemarket')
chk('White.market (dollars in its docs) with few in common: used', r['ok'] and rows(
    "SELECT 1 FROM price_latest WHERE source='whitemarket' AND market_hash_name=?", KAR), r['message'])

print('a key')
before = len(FEEDS.calls)
r = pricing.refresh('csdeals')
chk('CS.DEALS without its key: nothing sent', not r['ok'] and len(FEEDS.calls) == before, r)
keys.save('csdeals', {'api_key': 'csd_' + 'x' * 28})
r = pricing.refresh('csdeals')
sent = [c for c in FEEDS.calls[before:] if c[1] == 'api.cs.deals']
chk('with it: sent as "Authorization: Bearer ...", app_id 730', r['ok'] and sent and sent[-1][3] == 'Bearer', (r, sent))
chk('... its key check is GET /public/v1/user', keys.check('csdeals')['ok'] and FEEDS.calls[-1][2] == '/public/v1/user')
markets.on_key_saved('csdeals')
chk('... and CS.DEALS is shown', 'csdeals' in markets.selected_ids())

print('unticked: not tracked')
markets.set_selected(['skinport', 'waxpeer'])
before = len(FEEDS.calls)
item_reads.whole()
item_reads.daily()
item_reads.snapshot_tick()
item_reads.tick()
chk('no background job asks an unticked marketplace', len(FEEDS.calls) == before, FEEDS.calls[before:])
markets.set_selected(['skinport', 'waxpeer', 'marketcsgo'])
db.set_setting(pricing._last_key('marketcsgo', 'prices'), 0)
item_reads.whole()
chk('ticked again: read again', any(c[1] == 'market.csgo.com' for c in FEEDS.calls[before:]), FEEDS.calls[before:])

print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
