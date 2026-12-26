#!/usr/bin/env python3
"""Smart (21 Nov 2026, owner; portfolio/smart.py, app/server.py smart_*):

  * a call goes on its shelves: Buy, Check first and Sell by their own
    verdicts; Wait only when on none of those and a side says wait; No call
    is on none;
  * Trending = Skinport sales this week TREND_UP% or more over the month's
    weekly rate, with at least TREND_MIN this week;
  * strongest call first on each shelf; Sell puts what you hold first;
  * smart.build gives each item exactly the call advice.judge gives it from
    the same prices, days and sales (the item window's call);
  * days_many == cash_days for each name; held_all == held for each name;
  * the server: /api/smart says 'building' before the first build, then
    serves a shelf with Market Search's filters, counts per shelf, and each
    card with its call; a build is saved and read back after a start.

    python -X utf8 tools/test_smart.py
"""
import atexit
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='smart-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'app'))
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))
import server  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


server.DB_PATH = os.path.join(TMP, 'cs2tracker.db')
server.init_db()
_c = server.get_db()
server._skinport.ensure_tables(_c)
_c.commit()
_c.close()
loaded = server.pf_bridge.load() is not None
if loaded:
    server.wire_portfolio()
chk('the Portfolio loads on a throwaway folder', loaded)
from core import db  # noqa: E402
from portfolio import advice, smart  # noqa: E402


def call(b, s):
    return {'buy': {'action': b, 'headline': b}, 'sell': {'action': s, 'headline': s},
            'facts': {'gap_pct': None, 'sales_level_pct': None, 'usual_listing': None, 'sales': {'n7': 0, 'n30': 0}}}


print('shelves')
for b, s, want in (('buy', 'wait', ['buy']), ('check', 'wait', ['check']), ('wait', 'sell', ['sell']),
                   ('buy', 'sell', ['buy', 'sell']), ('wait', 'wait', ['wait']), ('unknown', 'wait', ['wait']),
                   ('wait', 'unknown', ['wait']), ('unknown', 'unknown', [])):
    chk(f'buy {b}, sell {s} -> {want or "No call"}', smart.shelves_of(call(b, s)) == want, smart.shelves_of(call(b, s)))

print('trending')
for n7, n30, want in ((12, 30, True),    # rate 7/week: +71%
                      (8, 30, False),    # +14%
                      (9, 30, True),     # +28.6%
                      (4, 2, False),     # fewer than TREND_MIN this week
                      (6, 0, False)):    # no month to compare with
    t = smart.trend_pct({'v7_volume': n7, 'v30_volume': n30})
    chk(f'{n7} this week, {n30} this month -> trending {want}', (t is not None and t >= smart.TREND_UP) == want, t)
chk('no sales -> no trend', smart.trend_pct(None) is None)

print('order: strongest call first')
E = lambda **k: {'gap_pct': None, 'level_pct': None, 'n30': 0, 'held': 0, **k}   # noqa: E731
es = {'a': E(gap_pct=10), 'b': E(gap_pct=25), 'c': E(gap_pct=None), 'd': E(gap_pct=25)}
chk('Buy: furthest under first, then the name', sorted(es, key=lambda n: smart.order_key('buy', n, es[n])) == ['b', 'd', 'a', 'c'])
es = {'a': E(level_pct=30), 'b': E(level_pct=10, held=2), 'c': E(level_pct=50)}
chk('Sell: what you hold first, then furthest over', sorted(es, key=lambda n: smart.order_key('sell', n, es[n])) == ['b', 'c', 'a'])
es = {'a': E(n30=5), 'b': E(n30=90), 'c': E(n30=None)}
chk('Wait: most sold first', sorted(es, key=lambda n: smart.order_key('wait', n, es[n])) == ['b', 'a', 'c'])

print('build = the item window\'s call')
NOW = int(time.time())
DAY = 86400
conn = db.connect()
names = ['AK-47 | Redline (Field-Tested)', 'AWP | Atheris (Field-Tested)', 'Fever Case', 'Sticker | Crown (Foil)']
base = {names[0]: 17.0, names[1]: 3.0, names[2]: 0.5, names[3]: 900.0}
with conn:
    for n, p in base.items():
        for d in range(40):
            day = advice._day(NOW - d * DAY)
            for src, k in (('skinport', 1.0), ('csfloat', 1.02)):
                conn.execute("INSERT OR REPLACE INTO price_daily (market_hash_name, source, kind, win, day, open, close, min, max, median, "
                             "count, currency, first_ts, last_ts) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             (n, src, 'ask', '', day, p * k, p * k, p * k, p * k, p * k, 1, 'GBP', NOW, NOW))
conn.close()
rows_of = {names[0]: [{'id': 'skinport', 'label': 'Skinport', 'cash': True, 'price': 14.0, 'net': 12.5, 'age_h': 1},
                      {'id': 'csfloat', 'label': 'CSFloat', 'cash': True, 'price': 14.5, 'net': 14.0, 'age_h': 2}],
           names[1]: [{'id': 'skinport', 'label': 'Skinport', 'cash': True, 'price': 3.0, 'net': 2.6, 'age_h': 1},
                      {'id': 'csfloat', 'label': 'CSFloat', 'cash': True, 'price': 3.1, 'net': 3.0, 'age_h': 1}],
           names[2]: [{'id': 'skinport', 'label': 'Skinport', 'cash': True, 'price': 0.3, 'net': 0.27, 'age_h': 1}],
           names[3]: [{'id': 'skinport', 'label': 'Skinport', 'cash': True, 'price': 400.0, 'net': 350, 'age_h': 1},
                      {'id': 'csfloat', 'label': 'CSFloat', 'cash': True, 'price': 410.0, 'net': 400, 'age_h': 1}]}
sales = {names[0]: {'v7_median': 15, 'v7_volume': 40, 'v30_median': 15, 'v30_volume': 90, 'v90_median': 15, 'v90_volume': 300},
         names[1]: {'v7_median': 3.6, 'v7_volume': 20, 'v30_median': 3.6, 'v30_volume': 60, 'v90_median': 3.0, 'v90_volume': 200},
         names[2]: {'v7_median': 0.5, 'v7_volume': 30, 'v30_median': 0.5, 'v30_volume': 120, 'v90_median': 0.5, 'v90_volume': 400}}
got = smart.build(names, lambda part: {n: {'rows': rows_of[n]} for n in part}, sales, now=NOW, chunk=3)
same = True
for n in names:
    want = advice.judge(rows_of[n], advice.cash_days(n, NOW), sales.get(n), advice.held(n), NOW, n)
    e = smart.entry(want, sales.get(n), advice.held(n))
    if got[n] != e:
        same = False
        print('    differs:', n, got[n], e)
chk('every item: the same call as advice.judge', same)
chk('a Redline 18% under its usual -> Buy shelf', got[names[0]]['shelves'] == ['buy'], got[names[0]])
chk('Atheris selling 20% over its 3 months -> Sell shelf', 'sell' in got[names[1]]['shelves'], got[names[1]])
chk('a case 40% under its usual -> Check first, never Buy', got[names[2]]['shelves'] == ['check'], got[names[2]])
chk('a sticker with no sales -> No call', got[names[3]]['shelves'] == [], got[names[3]])
dm = smart.days_many(names + ['Nothing at all'], NOW)
chk('days_many == cash_days for each', all(dm[n] == advice.cash_days(n, NOW) for n in names) and dm['Nothing at all'] == {})

print('the server')
server.SMART.update(entries=None, at=0.0)
d = server.smart_page('buy')
chk('before the first build: building', d['status'] == 'building' and d['items'] == [])
idx = {n: {'cls': server.market_classify(n), 'low': rows_of[n][0]['price'], 'last': None, 'ids': frozenset({'skinport'}),
           'listed': 1, 'saving_pct': None, 'cheapest': 'skinport'} for n in names}
server.ms_index = lambda: idx
server.SMART.update(entries=got, at=time.time() - 3600)
d = server.smart_page('buy', limit=12)
chk('the Buy shelf lists the Redline with its call', d['status'] == 'ok' and [c['name'] for c in d['items']] == [names[0]]
    and d['items'][0]['call']['buy']['action'] == 'buy', [c['name'] for c in d['items']])
chk('counts per shelf', d['counts']['buy'] == 1 and d['counts']['sell'] >= 1, d['counts'])
d = server.smart_page('buy', types=['case'])
chk("Market Search's filters apply (Cases: no Buy)", d['total'] == 0 and d['counts']['buy'] == 0)
d = server.smart_page('sell', trending=True)
chk('Trending on the Sell shelf: Atheris (20 this week, 14/week usual)', [c['name'] for c in d['items']] == [names[1]],
    [c['name'] for c in d['items']])
server.SMART.update(entries=None)
ok = server.smart_load_saved() is False
chk('nothing saved yet: nothing loaded', ok)
import json  # noqa: E402
with open(server._smart_path(), 'w', encoding='utf-8') as f:
    json.dump({'at': time.time() - 7200, 'took_s': 9, 'entries': got}, f)
chk('a saved build is read back', server.smart_load_saved() and server.SMART['entries'] == got)
with open(server._smart_path(), 'w', encoding='utf-8') as f:
    json.dump({'at': time.time() - 3 * 86400, 'took_s': 9, 'entries': got}, f)
server.SMART.update(entries=None)
chk('a saved build 3 days old is not', server.smart_load_saved() is False and server.SMART['entries'] is None)

print()
print('FAILED: ' + ', '.join(fails) if fails else 'all ok')
sys.exit(1 if fails else 0)
