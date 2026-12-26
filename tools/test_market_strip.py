#!/usr/bin/env python3
"""21 Oct 2026 (owner): the primary marketplace values everything, the
marketplace badges on every item, and the one-marketplace item chart
(portfolio/market_strip.py), on a throwaway Portfolio.

  * the Portfolio, its first screen and Home are on the primary marketplace
    by default; an item it has no price for is valued at the best other cash
    marketplace's price, labelled (19 Nov 2026, owner; until then it was
    unpriced), and the coverage counts it; changing the primary moves
    all of them; Home's ?source= shows one other marketplace and records no look;
  * the badges: primary first, each with its bundled logo; a row's figures on
    another marketplace equal that marketplace's own Portfolio view;
  * by name (the Inventory): the same price and after-fees figure;
  * the chart: one marketplace, a point only on a day with a price (a gap is
    not filled), its change, high and low, what you paid each, your buys and
    sales on it, one mark a day;
  * nothing is sent anywhere; a change you make drops the kept badges.

    python -X utf8 tools/test_market_strip.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='mkstrip-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import db, http  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


class NoNet:
    decodes_brotli = True

    def __init__(self):
        self.calls = []

    def send(self, method, url, headers, data, timeout):
        self.calls.append(url)
        raise OSError('blocked')


NET = NoNet()
http.set_transport(NET)
db.init()
import app as pfapp  # noqa: E402
from marketplaces import markets, registry  # noqa: E402
from portfolio import dashboard, market_strip, price_history, summary  # noqa: E402

DAY = 86400
NOW = int(time.time())
A = '76561190000000001'
AK, FEVER, WAXONLY, CASE = ('AK-47 | Redline (Field-Tested)', 'Fever Case', 'Sticker | Only On Waxpeer',
                            'Kilowatt Case')
# (name, copies, cost each, {source: {days ago: price}})
HELD = [(AK, 1, 18.50, {'skinport': {9: 20.0, 8: 21.0, 4: 24.0, 0: 23.0}, 'waxpeer': {0: 26.0}}),
        (FEVER, 10, 0.50, {'skinport': {0: 0.60}, 'waxpeer': {0: 0.70}}),
        (WAXONLY, 1, 3.00, {'waxpeer': {0: 5.00}})]
markets.set_selected(['skinport', 'waxpeer'])
markets.set_fee('waxpeer', 6)
conn = db.connect()
with conn:
    conn.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                 "VALUES (?,'user','active',1,1,1)", (A,))
    for name, qty, cost, by in HELD:
        conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, buy_price, buy_currency, "
                     "created_at, updated_at) VALUES (?,?,?,?,'draft',?,'GBP',1,1)", (A, name, name, qty, cost))
    for name, _, _, by in HELD + [(CASE, 0, 0, {'skinport': {0: 1.10}, 'waxpeer': {0: 1.00}})]:
        for src, days in by.items():
            for d, p in days.items():
                conn.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                             "VALUES (?, ?, 'ask', NULL, ?, ?, 'GBP', 5)", (name, src, NOW - d * DAY - 60, p))
    # your buys and sales of the AK (the Steam Market): two buys one day, a sale another
    for i, (d, amt) in enumerate(((8, 2010), (8, 2030), (4, None))):
        if amt:
            conn.execute("INSERT INTO market_purchases (steamid, purchaseid, asset_id, bought_ts, market_hash_name, "
                         "paid_amount, paid_currency, fetched_ts) VALUES (?,?,?,?,?,?,'GBP',1)",
                         (A, f'p{i}', f'a{i}', NOW - d * DAY, AK, amt))
        else:
            conn.execute("INSERT INTO market_sales (steamid, purchaseid, sold_ts, market_hash_name, received_amount, "
                         "received_currency, fetched_ts) VALUES (?,?,?,?,2400,'GBP',1)", (A, f's{i}', NOW - d * DAY, AK))
conn.close()
for src in ('skinport', 'waxpeer'):
    db.set_setting(f'prices.{src}.prices.last', NOW)


def call(method, path, body=None):
    raw = json.dumps(body).encode() if body is not None else b''
    st, _, out = pfapp.dispatch(method, path, raw, {'Content-Type': 'application/json'})
    return st, json.loads(out)


print('the primary values everything')
chk('the primary is Skinport, and it is the default view', markets.primary() == 'skinport'
    and dashboard.view_default() == 'skinport')
st, j = call('GET', '/api/portfolio')
d = j['data']
rows = {h['market_hash_name']: h for h in d['holdings']}
sp = dashboard.view(None, 'skinport')
chk('/api/portfolio is on Skinport with no source asked for', d['hero']['source'] == 'skinport', d['hero']['source'])
chk('the item Skinport has no price for takes Waxpeer\'s, marked "Not on Skinport" (19 Nov 2026)',
    (rows[WAXONLY]['value'] or {}).get('fallback') is True and rows[WAXONLY]['value']['source'] == 'waxpeer'
    and rows[WAXONLY]['value']['basis'] == 'Not on Skinport · Waxpeer price' and rows[WAXONLY]['net_total'] is not None,
    rows[WAXONLY]['value'])
chk('the worth is Skinport\'s view, that item included', d['summary']['worth'] == sp['hero']['net_total']
    and d['summary']['worth'] > 0 and (sp['hero'].get('filled') or {}).get('items') == 1,
    (d['summary']['worth'], sp['hero']['net_total'], sp['hero'].get('filled')))
chk('coverage: 3 of 3 valued', d['summary']['coverage']['valued'] == 3 and d['summary']['coverage']['of'] == 3,
    d['summary']['coverage'])
st, j = call('GET', '/api/summary')
home = j['data']
chk('Home shows the same worth, on Skinport', home['worth'] == d['summary']['worth'] and home['source'] == 'skinport')
ms = home['markets']
chk('Home lists the logos, the primary first', [m['id'] for m in ms][:1] == ['skinport'] and ms[0]['primary']
    and {m['id'] for m in ms} >= {'skinport', 'waxpeer'}, [m['id'] for m in ms])
chk('each with its bundled logo', all(m['logo_url'] and m['logo_url'].endswith('.png') for m in ms),
    [m['logo_url'] for m in ms])
look = db.get_setting(summary.LOOK_KEY)
st, j = call('GET', '/api/summary?source=waxpeer&look=1')
wx = dashboard.view(None, 'waxpeer')
chk('Home on one other marketplace: that marketplace\'s worth', st == 200 and j['data']['source'] == 'waxpeer'
    and j['data']['worth'] == wx['hero']['net_total'], (j['data'].get('worth'), wx['hero']['net_total']))
chk('... and it records no look', db.get_setting(summary.LOOK_KEY) == look)
st, j = call('GET', '/api/summary?source=nowhere')
chk('a marketplace that prices nothing is refused', st == 400, j)

print('changing the primary moves every figure')
st, j = call('POST', '/api/markets/primary', {'id': 'waxpeer'})
chk('Waxpeer saved as primary', st == 200 and markets.primary() == 'waxpeer', j)
st, j = call('GET', '/api/portfolio')
chk('the Portfolio is now on Waxpeer, every item priced', j['data']['hero']['source'] == 'waxpeer'
    and j['data']['summary']['worth'] == wx['hero']['net_total'] and j['data']['summary']['coverage']['valued'] == 3)
st, j = call('GET', '/api/summary')
chk('Home follows', j['data']['source'] == 'waxpeer' and j['data']['markets'][0]['id'] == 'waxpeer')
markets.set_primary('skinport')

print('the badges on each row')
strip = market_strip.holdings_view()
chk('the primary\'s figures are not sent again (the page has them)', 'skinport' not in strip['rows'], list(strip['rows']))
wrow = {h['id']: h for h in wx['holdings']}
same = all(strip['rows']['waxpeer'][hid] == [(h['value'] or {}).get('price'), h['net_each'], h['net_total'], h['pl'], h['pct']]
           for hid, h in wrow.items() if h['value'])
chk('a row on Waxpeer equals Waxpeer\'s own Portfolio view (price, after fees, total, P/L, %)', same,
    strip['rows']['waxpeer'])
chk('every Waxpeer-priced holding has a row', len(strip['rows']['waxpeer']) == 3)
st, j = call('GET', '/api/market_strip')
chk('/api/market_strip serves it', st == 200 and j['data']['rows']['waxpeer'] == {str(k): v for k, v in strip['rows']['waxpeer'].items()})
from core import warm  # noqa: E402
warm._kept[('strip', None)] = (warm._gen.get('strip', 0), time.monotonic(), {'sources': [], 'currency': {}, 'rows': {'x': {}}})
chk('a kept answer is given as it is', market_strip.holdings_view()['rows'] == {'x': {}})
call('POST', '/api/markets/primary', {'id': 'skinport'})
chk('a change you make drops the kept badges', ('strip', None) not in warm._kept
    and market_strip.holdings_view()['rows'] != {'x': {}})

print('by name (the Inventory)')
st, j = call('POST', '/api/market_strip/names', {'names': [AK, CASE, 'Not An Item']})
nm = j['data']['prices']
chk('a held item: each marketplace\'s price and after-fees figure', nm[AK]['skinport'][0] == 23.0
    and nm[AK]['waxpeer'] == [26.0, wrow[next(i for i, h in wrow.items() if h['market_hash_name'] == AK)]['net_each']], nm[AK])
chk('an item not in the Portfolio is priced too', nm[CASE]['skinport'][0] == 1.10 and nm[CASE]['waxpeer'][0] == 1.00, nm[CASE])
chk('an unknown name has no entry', 'Not An Item' not in nm)
st, j = call('POST', '/api/market_strip/names', {'names': 'AK'})
chk('names must be a list', st == 400)

print('the item chart: one marketplace')
st, j = call('GET', '/api/item_chart?name=' + AK.replace(' ', '%20').replace('|', '%7C') + '&range=30d')
c = j['data']
days = [p['day'] for p in c['points']]
chk('on the primary by default', st == 200 and c['source'] == 'skinport' and c['market'] == 'Skinport', c.get('source'))
chk('a point only on a day with a price (no point for the missing days)',
    days == [price_history.day_of(NOW - k * DAY - 60) for k in (9, 8, 4, 0)], days)
chk('each point has its after-fees figure', all(p['net'] is not None and p['net'] < p['price'] for p in c['points']))
s = c['stats']
chk('change over the range, high and low', (s['first'], s['last'], s['change'], s['high'], s['low']) == (20.0, 23.0, 3.0, 24.0, 20.0)
    and s['pct'] == 15.0, s)
chk('what you paid each', c['paid_each'] == 18.5, c['paid_each'])
mk = c['marks']
chk('your buys: one mark for the day, 2 of them, at £20.20 each', any(m['side'] == 'in' and m['count'] == 2 and m['each'] == 20.2
                                                                     for m in mk), mk)
chk('your sale: a mark on its day', any(m['side'] == 'out' and m['kind'] == 'sell' and m['count'] == 1 for m in mk), mk)
chk('the badges say which marketplaces have a line', {x['id']: x['has_line'] for x in c['sources']}.get('waxpeer') is True)
st, j = call('GET', '/api/item_chart?name=' + AK.replace(' ', '%20').replace('|', '%7C') + '&source=waxpeer&range=7d')
chk('another marketplace: its own line only', j['data']['source'] == 'waxpeer' and len(j['data']['points']) == 1
    and j['data']['points'][0]['price'] == 26.0, j['data']['points'])
st, j = call('GET', '/api/item_chart?name=' + WAXONLY.replace(' ', '%20').replace('|', '%7C'))
chk('an item the primary has no price for: no points, no figures (never borrowed)', j['data']['points'] == []
    and j['data']['stats'] is None)
hid = rows[FEVER]['id']
st, j = call('GET', f'/api/item_chart?holding={hid}')
chk('by holding id', st == 200 and j['data']['name'] == FEVER and j['data']['paid_each'] == 0.5, j.get('data', {}).get('name'))
st, j = call('GET', '/api/item_chart?holding=999999')
chk('an unknown holding: 404', st == 404)
st, j = call('GET', '/api/item_chart?name=x&source=steamapis_nothing')
chk('a marketplace that prices nothing: 400', st == 400)

print('logos and the network')
chk('every manifest is valid with its logo bundled', all(not registry.validate(registry.manifest(m))
                                                        for m in list(registry.load_all()) + ['steam']))
chk('nothing was sent anywhere', not NET.calls, NET.calls)

print()
print('FAILED: ' + ', '.join(fails) if fails else 'all ok')
sys.exit(1 if fails else 0)
