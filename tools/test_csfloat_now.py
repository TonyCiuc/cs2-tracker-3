#!/usr/bin/env python3
"""2026-10-14: "Get CSFloat price now" in the price-history window
(portfolio/item_reads.read_now, core/flight.once, price_history.roll_item,
app/pf_bridge.csfloat_status).

CSFloat has no price history: its line on a chart is only the lowest asks
recorded here, about twice a day for items you hold. The window says so and
offers one lookup on request. This builds a throwaway Portfolio DB, answers
CSFloat from a script (no network) and checks:
  * without a key nothing is sent and the window is told to add one;
  * a lookup stores the ask and today's point is on the chart at once;
  * two taps on one item send one request;
  * CSFloat's own window (1 request / 10 s) is waited for when it opens soon;
  * a 429 gives a plain reason and starts the usual wait;
  * a CSFloat that hangs never keeps the window waiting past the cap, and
    what it answers later is still stored;
  * no listing for the exact item is said plainly;
  * csfloat_status counts the readings and says since when.

    python -X utf8 tools/test_csfloat_now.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='csfloat-now-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ['TRACK2P_DATA'] = TMP
os.environ['CS2T_SECRETS_DIR'] = os.path.join(TMP, 'secrets')
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))
sys.path.insert(0, os.path.join(ROOT, 'app'))

from core import backoff, clock, db, http, ratelimit  # noqa: E402
from marketplaces import keys  # noqa: E402
from portfolio import item_reads, price_history  # noqa: E402
import pf_bridge  # noqa: E402

fails = []
NOW = [1_791_500_000.0]
clock.now = lambda: NOW[0]
slept = []
item_reads._sleep = lambda s: (slept.append(s), NOW.__setitem__(0, NOW[0] + s))


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


def listing(name, cents):
    return {'id': '100000000000000001', 'type': 'buy_now', 'price': cents, 'state': 'listed',
            'item': {'asset_id': '30000000001', 'market_hash_name': name, 'float_value': 0.21}}


class Transport:
    """Answers every CSFloat request with `body` after `delay` seconds; counts them."""
    def __init__(self, body, status=200, delay=0.0, headers=None):
        self.body, self.status, self.delay, self.headers = body, status, delay, headers or []
        self.sent, self.timeouts = 0, []

    def send(self, method, url, headers, data, timeout):
        self.sent += 1
        self.timeouts.append(timeout)
        if self.delay:
            time.sleep(self.delay)
        return self.status, self.headers, json.dumps(self.body).encode()


def fresh_window():
    NOW[0] += 60                    # well past CSFloat's own 1-per-10 s window
    backoff.succeeded('csfloat', 'prices', NOW[0] - 1)


db.init()
pf_bridge._state['app'] = object()        # as if the Portfolio app were loaded
KNIFE = '★ Kukri Knife | Crimson Web (Minimal Wear)'
conn = db.connect()
with conn:
    conn.execute("INSERT INTO holdings (steamid, market_hash_name, quantity, created_at, updated_at) "
                 "VALUES ('1', ?, 1, 1, 1)", (KNIFE,))
    day = price_history.day_of(NOW[0])          # CSFloat asks are in USD; the book is in GBP
    conn.execute("INSERT INTO fx_rates (base, quote, rate, source, rate_date, fetched_at) VALUES ('USD','GBP',0.75,'test',?,?)",
                 (day, int(NOW[0])))
    conn.execute("INSERT INTO fx_daily (base, quote, day, rate, source, fetched_at) VALUES ('USD','GBP',?,0.75,'test',?)",
                 (day, int(NOW[0])))
conn.close()

print('no key')
t = Transport({'data': [listing(KNIFE, 10129)]})
http.set_transport(t)
r = item_reads.read_now('csfloat', KNIFE)
chk('nothing is sent without a key', t.sent == 0 and not r['ok'] and r['code'] == 'no_key', r)
chk('the window is told where to add one', 'Settings' in (r['message'] or ''), r['message'])
st = pf_bridge.csfloat_status(KNIFE)
chk('csfloat_status: no key, held, no readings', st and not st['has_key'] and st['held'] and st['readings'] == 0, st)

keys.save('csfloat', {'api_key': 'test-key-not-real'})

print('one lookup')
fresh_window()
r = item_reads.read_now('csfloat', KNIFE)
chk('the ask is stored', r['ok'] and r['stored'] == 1 and t.sent == 1, r)
chk('the socket timeout is at most 12 s', t.timeouts and t.timeouts[-1] <= 12, t.timeouts)
lines = price_history.lines_for(KNIFE)
cs = [ln for ln in lines if ln['source'] == 'csfloat']
chk("today's point is on the chart at once (no wait for the 5-minute rollup)",
    cs and cs[0]['points'] and cs[0]['points'][-1]['day'] == price_history.day_of(NOW[0]), lines)
chk('the scheduler counts it as read', int(item_reads.state('csfloat', 'prices')['read'].get(KNIFE) or 0) == int(NOW[0]))
st = pf_bridge.csfloat_status(KNIFE)
chk('csfloat_status: 1 reading since today, key saved',
    st['has_key'] and st['readings'] == 1 and st['since_day'] == price_history.day_of(NOW[0]), st)

print('two taps, one request')
fresh_window()
t = Transport({'data': [listing(KNIFE, 10200)]}, delay=0.4)
http.set_transport(t)
out = []
ths = [threading.Thread(target=lambda: out.append(item_reads.read_now('csfloat', KNIFE))) for _ in range(2)]
for th in ths:
    th.start()
for th in ths:
    th.join()
chk('two callers at once send one request', t.sent == 1, t.sent)
chk('both get the answer', len(out) == 2 and all(o['ok'] for o in out), out)

print("CSFloat's own window")
fresh_window()
ratelimit.sent('csfloat', NOW[0] - 3)       # a background read went 3 s ago
slept.clear()
t = Transport({'data': [listing(KNIFE, 10300)]})
http.set_transport(t)
r = item_reads.read_now('csfloat', KNIFE)
chk('waits for the window (about 7 s) instead of refusing', slept and 6.5 <= slept[0] <= 7.5 and r['ok'], (slept, r))

print('a 429')
fresh_window()
t = Transport({'error': 'slow down'}, status=429, headers=[('Retry-After', '120')])
http.set_transport(t)
r = item_reads.read_now('csfloat', KNIFE)
chk("a plain reason, not stored", not r["ok"] and r["message"] and r.get("stored") == 0, r)
chk('the usual wait starts (background reads hold too)', http.admit('csfloat', 'prices') is not None)

print('a CSFloat that hangs')
fresh_window()
t = Transport({'data': [listing(KNIFE, 10400)]}, delay=2.0)
http.set_transport(t)
t0 = time.time()
r = item_reads.read_now('csfloat', KNIFE, cap_s=0.5)
took = time.time() - t0
chk('the window is answered within the cap', took < 1.5 and r['code'] == 'running', (round(took, 2), r))
chk('it says the price is added when CSFloat answers', 'added when it answers' in r['message'], r['message'])
time.sleep(2.2)
conn = db.connect()
n = conn.execute("SELECT COUNT(*) FROM price_points WHERE source='csfloat' AND price=104.0").fetchone()[0]
conn.close()
chk('the late answer is still stored', n == 1, n)

print('no listing for the exact item')
fresh_window()
t = Transport({'data': []})
http.set_transport(t)
r = item_reads.read_now('csfloat', 'AK-47 | Nothing Like This (Field-Tested)')
chk('said plainly', r['ok'] and r['stored'] == 0 and 'no buy-now listing' in r['message'], r)

print('roll_item')
conn = db.connect()
days = conn.execute("SELECT day, count FROM price_daily WHERE source='csfloat' AND market_hash_name=?",
                    (KNIFE,)).fetchall()
conn.close()
chk("one daily row a day, counting that day's readings", len(days) == 1 and days[0]['count'] == 4, [tuple(d) for d in days])
price_history.rollup()
conn = db.connect()
again = conn.execute("SELECT count FROM price_daily WHERE source='csfloat' AND market_hash_name=?", (KNIFE,)).fetchall()
conn.close()
chk('the regular rollup agrees with it', [a[0] for a in again] == [4], [a[0] for a in again])

http.set_transport(None)
print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
