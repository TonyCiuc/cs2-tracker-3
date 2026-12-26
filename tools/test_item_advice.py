#!/usr/bin/env python3
"""Buy, Sell or Wait in the item window, the Pi's side (1 Nov 2026, owner: "recomend
it's a good time to buy, sell or wait ... without making a bad mistake"; he chose
Cautious, weeks to two months, Steam's whole sales history read for any item
opened). portfolio/advice.py and steam/prices.want_history on a throwaway
Portfolio, no network:
  * like with like: the cheapest CASH listing against the same marketplaces' usual
    over 30 days (dollar prices at each day's rate); Steam's wallet price never
    counts as cheap, a stale or flagged price never counts;
  * Buy only 8%+ under, not falling, enough sales, saving 2p or more; under that,
    over it, falling: Wait with why; 30%+ under: check it first; too few days or
    sales: no call; a Doppler: no call (its phases are mixed);
  * Sell when this week's Skinport sales are 8%+ over three months' and not still
    climbing; climbing, under, near, falling fast: Hold or Wait with why; your
    copies and the profit each at the best cash price after its fee;
  * Steam's whole history: wanted items read before held ones, at once when the
    budget allows (its own thread), else queued; fresh for a day; held when
    Steam is off or nobody is signed in;
  * /api/item/advice: the verdicts, the chart's series, Steam's history asked for.

    python -X utf8 tools/test_item_advice.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='advice-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi


def _no_net(req, *a, **k):
    raise OSError('network blocked in test_item_advice')


os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'app'))
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))
import server  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


if server.pf_bridge.load() is None:
    sys.exit(f'FAIL: the Portfolio did not load: {server.pf_bridge.error()}')
urllib.request.urlopen = _no_net
from core import clock, db  # noqa: E402
from portfolio import advice as adv  # noqa: E402
from steam import prices  # noqa: E402

NOW = 1793577600            # 2 Nov 2026 00:00 UTC
clock.now = lambda: NOW
DAY = 86400


def day(k):
    return adv._day(NOW - k * DAY)


def days_of(prices_by_source):
    """{source: [price today-29 .. today]} -> cash_days' shape"""
    return {s: {day(29 - i): p for i, p in enumerate(ps) if p is not None} for s, ps in prices_by_source.items()}


def row(mid, price, cash=True, age=1.0, **kw):
    return dict({'id': mid, 'label': mid.title(), 'price': price, 'ask': price, 'cash': cash, 'age_h': age, 'stale': False,
                 'check': False, 'none_listed': False, 'net': round(price * 0.94, 2), 'fee_pct': 6.0, 'eligible': True,
                 'url': f'https://{mid}/x'}, **kw)


FLAT = days_of({'waxpeer': [20.0] * 30, 'dmarket': [20.4] * 30})
SALES = {'v7_median': 21.0, 'v7_volume': 20, 'v30_median': 21.0, 'v30_volume': 90, 'v90_median': 21.0, 'v90_volume': 250}
OWN0 = {'qty': 0, 'cost': None, 'costed': 0}


def buy(rows, days=FLAT, sales=SALES, name='AK-47 | Redline (Field-Tested)'):
    return adv.judge(rows, days, sales, dict(OWN0), NOW, name)


print('buying: like with like')
r = buy([row('waxpeer', 18.0), row('dmarket', 18.5), row('steam', 14.0, cash=False)])
chk('10% under the same marketplaces\' usual, steady, sold enough: Buy', r['buy']['action'] == 'buy'
    and r['buy']['headline'] == 'Buy: 10% under its usual price' and r['facts']['usual_listing'] == 20.0, r['buy'])
chk("... Steam's wallet price (£14) never the cheapest", r['facts']['cheapest']['id'] == 'waxpeer')
chk('... its numbers said', any('Cheapest now £18.00' in x and 'usually £20.00' in x for x in r['buy']['reasons']), r['buy']['reasons'])
r = buy([row('waxpeer', 19.0), row('dmarket', 19.5)])
chk('5% under: Wait, only 5% under', r['buy']['action'] == 'wait' and 'only 5% under' in r['buy']['headline'], r['buy']['headline'])
r = buy([row('waxpeer', 21.5)])
chk('over its usual: Wait, 8% over', r['buy']['action'] == 'wait' and '8% over' in r['buy']['headline'], r['buy']['headline'])
r = buy([row('waxpeer', 13.0)])
chk('35% under: check it first, never Buy', r['buy']['action'] == 'check' and 'Check it first' in r['buy']['headline'])
fall = days_of({'waxpeer': [22.0] * 23 + [19.5] * 7})
r = buy([row('waxpeer', 18.0)], days=fall)
chk('listings fell this week: Wait, prices are falling', r['buy']['action'] == 'wait' and r['buy']['headline'] == 'Wait: prices are falling'
    and r['facts']['trend_pct'] < -5, r['facts']['trend_pct'])
r = buy([row('waxpeer', 18.0)], sales=dict(SALES, v7_median=19.5))
chk('sales fell 7% this week: Wait too', r['buy']['action'] == 'wait' and 'falling' in r['buy']['headline'])
r = buy([row('waxpeer', 18.0, age=30)])
chk('a price over a day old: not used (no fresh price)', r['buy']['action'] == 'unknown', r['buy'])
r = buy([row('waxpeer', 12.0, check=True), row('dmarket', 19.9)])
chk('a price flagged as looking wrong: not used', r['facts']['cheapest']['id'] == 'dmarket' and r['buy']['action'] == 'wait')
few = days_of({'waxpeer': [None] * 20 + [20.0] * 10})
r = buy([row('waxpeer', 17.0)], days=few)
chk('10 days recorded: no call, said why', r['buy']['action'] == 'unknown' and 'Too few days' in r['buy']['reasons'][0], r['buy'])
r = buy([row('waxpeer', 17.0)], sales=dict(SALES, v30_volume=4))
chk('4 sold in 30 days: no call', r['buy']['action'] == 'unknown' and 'Only 4 sold' in ' '.join(r['buy']['reasons']))
pen = days_of({'waxpeer': [0.11] * 30})
r = buy([row('waxpeer', 0.10)], days=pen, name='Revolution Case')
chk('a penny under a 11p case (9%): Wait, only a penny', r['buy']['action'] == 'wait' and 'penny' in r['buy']['headline'], r['buy']['headline'])
r = buy([row('dmarket', 18.0), row('lisskins', 16.0)], days=days_of({'dmarket': [20.0] * 30}))
chk('a cheaper listing where little history is kept: a tip, the call on the same marketplaces',
    r['buy']['action'] == 'buy' and any('Lisskins has it for £16.00' in x for x in r['buy']['reasons']), r['buy']['reasons'])
r = buy([row('waxpeer', 18.0)], name='★ Karambit | Doppler (Factory New)')
chk('a Doppler: no call either way, said why', r['buy']['action'] == r['sell']['action'] == 'unknown' and 'phases' in r['buy']['headline'])

print('selling')
def sell(sales, days=FLAT, own=None, rows=None):
    return adv.judge(rows or [row('waxpeer', 20.0), row('skinport', 20.5, net=18.86, fee_pct=8.0), row('steam', 25.0, cash=False, net=21.74)],
                     days, sales, own or dict(OWN0), NOW, 'AK-47 | Redline (Field-Tested)')['sell']
s = sell(dict(SALES, v7_median=23.0, v90_median=21.0, v30_median=22.5))
chk('this week 10% over three months, not climbing: Sell', s['action'] == 'sell' and s['headline'] == 'Sell: it sells 10% over its usual', s)
s = sell(dict(SALES, v7_median=23.0, v90_median=21.0, v30_median=21.5))
chk('... still climbing (7% over the month): Hold', s['action'] == 'wait' and 'still climbing' in s['headline'], s['headline'])
s = sell(dict(SALES, v7_median=19.0, v30_median=19.5, v90_median=21.0))
chk('10% under its usual: Hold, selling now locks a low price', s['action'] == 'wait' and 'under its usual' in s['headline']
    and 'lock in a low price' in s['reasons'][0], s)
s = sell(dict(SALES, v7_median=17.0, v30_median=20.0, v90_median=21.0))
chk('this week 15% under the month: falling fast, no call either way', s['action'] == 'wait' and s['headline'] == 'Wait: falling fast'
    and s['confidence'] == 'low', s['headline'])
s = sell(dict(SALES, v7_median=21.3))
chk('near its usual: Hold', s['action'] == 'wait' and 'near its usual' in s['headline'])
s = sell(dict(SALES, v7_volume=1))
chk('one sale this week: no call', s['action'] == 'unknown')
s = sell(dict(SALES, v7_median=23.0, v30_median=22.5, v90_median=21.0), own={'qty': 3, 'cost': 15.0, 'costed': 3})
chk('your copies: the best cash price after its fee (Skinport £18.86 over Waxpeer £18.80), the profit each',
    any('Best now: Skinport, £18.86 after its fee' in x for x in s['reasons'])
    and any('You hold 3; at that price each makes +£3.86 over its cost £15.00' in x for x in s['reasons']), s['reasons'])

print('the data it reads')
c = db.connect()
with c:
    for k in range(30):
        c.execute("INSERT INTO price_daily (market_hash_name, source, kind, win, day, open, close, min, max, median, count, currency, "
                  "first_ts, last_ts) VALUES (?, 'waxpeer', 'ask', '', ?, 25, 25, 25, 25, 25, 3, 'USD', 1, 1)", ('AWP | Atheris (Field-Tested)', day(k)))
        c.execute("INSERT INTO price_daily (market_hash_name, source, kind, win, day, open, close, min, max, median, count, currency, "
                  "first_ts, last_ts) VALUES (?, 'steam', 'ask', '', ?, 30, 30, 30, 30, 30, 3, 'GBP', 1, 1)", ('AWP | Atheris (Field-Tested)', day(k)))
    c.execute("INSERT INTO price_daily (market_hash_name, source, kind, win, day, open, close, min, max, median, count, currency, volume, "
              "first_ts, last_ts) VALUES (?, 'steam', 'sale_daily', '', ?, 31, 31, 31, 31, 31, 1, 'GBP', 40, 1, 1)", ('AWP | Atheris (Field-Tested)', day(3)))
    c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) VALUES ('76561190000000001', 'a', 'active', 1, 1, 1)")
    c.execute("INSERT INTO holdings (steamid, market_hash_name, name, type, quantity, status, buy_price, buy_currency, created_at, updated_at) "
              "VALUES ('76561190000000001', 'AWP | Atheris (Field-Tested)', 'AWP | Atheris', 'Rifle', 2, 'active', 2.5, 'GBP', 1, 1)")
c.close()
adv.fx.rate_on = lambda base, to, d: {'rate': 0.8} if base == 'USD' else None
adv.fx.rate = lambda base, to='GBP': {'rate': 0.8} if base == 'USD' else None
d = adv.cash_days('AWP | Atheris (Field-Tested)', NOW)
chk("the cash marketplaces' days in pounds at each day's rate ($25 at 0.80 = £20); Steam's never among them",
    list(d) == ['waxpeer'] and len(d['waxpeer']) == 30 and set(d['waxpeer'].values()) == {20.0}, d.keys())
chk('your copies on every account, their cost each', adv.held('AWP | Atheris (Field-Tested)') == {'qty': 2, 'cost': 2.5, 'costed': 2})
a = adv.advise('AWP | Atheris (Field-Tested)', [row('waxpeer', 17.5)], SALES, NOW)
chk('you hold it: selling first; the chart\'s series: the cheapest cash listing each day, Steam\'s sales',
    a['primary'] == 'sell' and len(a['listings']) == 30 and a['listings'][0]['price'] == 20.0
    and a['steam'] == [{'day': day(3), 'price': 31.0, 'volume': 40}], (a['primary'], a['listings'][:1], a['steam']))

print("Steam's whole sales history, for any item opened")
held_names = ['Held Case']
prices._held_names = lambda: list(held_names)
prices._steamid = lambda: '76561190000000001'
prices.held = lambda: None
prices.allowance = lambda now: (0, 'no spare Steam budget this hour')
w = prices.want_history('AWP | Atheris (Field-Tested)', NOW)
chk('no spare budget: queued, said why', w == {'state': 'queued', 'why': 'no spare Steam budget this hour'}, w)
chk('... read before the held items', prices._history_due(NOW) == ['AWP | Atheris (Field-Tested)', 'Held Case'], prices._history_due(NOW))
read = []
prices.read_history = lambda sid, name: read.append(name) or {'ok': True, 'currency': 'GBP', 'days': [{'day': day(1), 'price': 3.0, 'volume': 9}],
                                                               'unreadable': []}
prices.allowance = lambda now: (2, None)
w = prices.want_history('AWP | Atheris (Field-Tested)', NOW)
for _ in range(50):
    if read and not prices._want_lock.locked():
        break
    time.sleep(0.05)
chk('budget to spare: read at once on its own thread, that item only', w == {'state': 'reading'} and read == ['AWP | Atheris (Field-Tested)'], (w, read))
chk('... then fresh for a day', prices.want_history('AWP | Atheris (Field-Tested)', NOW + 3600)['state'] == 'fresh'
    and prices.want_history('AWP | Atheris (Field-Tested)', NOW + DAY + 1)['state'] in ('reading', 'queued'))
prices.held = lambda: 'Steam is off in Conserve.'
chk('Steam held (Conserve, off): said, nothing asked', prices.want_history('Other Item', NOW) == {'state': 'held', 'why': 'Steam is off in Conserve.'})
prices.held = lambda: None
prices._steamid = lambda: None
chk('nobody signed in: said', 'Sign in to Steam' in prices.want_history('Other Item', NOW)['why'])

print('/api/item/advice')
server.all_prices = lambda names, side='sell', currency=None, confirmed=False: {
    n: {'rows': [row('waxpeer', 17.5), row('steam', 30.0, cash=False)], 'currency': 'GBP'} for n in names}
server._skinport_sales_of = lambda name: SALES
r = server.item_advice('AWP | Atheris (Field-Tested)')
chk('the verdicts, in pounds, Steam\'s history asked for (read above: fresh)', r['status'] == 'ok' and r['currency'] == 'GBP'
    and r['buy']['action'] == 'buy' and r['sell']['action'] in ('wait', 'sell', 'unknown') and r['steam_history']['state'] == 'fresh',
    (r['buy']['headline'], r['steam_history']))
import threading  # noqa: E402
httpd = server.http.server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
D = urllib.request.build_opener(urllib.request.ProxyHandler({}))
j = json.load(D.open(f'http://127.0.0.1:{httpd.server_address[1]}/api/item/advice?name=' + urllib.request.quote('AWP | Atheris (Field-Tested)'), timeout=30))
try:
    D.open(f'http://127.0.0.1:{httpd.server_address[1]}/api/item/advice', timeout=30)
    st = 200
except urllib.error.HTTPError as e:
    st = e.code
chk('the route; no name: 400', j['ok'] and j['data']['buy']['action'] == 'buy' and st == 400, st)
httpd.shutdown()

print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
