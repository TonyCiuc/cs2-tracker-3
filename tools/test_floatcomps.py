#!/usr/bin/env python3
"""2026-10-14: the price-history window's CSFloat listings and wear ladder
never hang and always say why (app/server.float_comparables, wear_ladder,
app/pf_bridge.csfloat_listings, app/csfloat_adapter).

On 14 Oct the window sat on a bare spinner: "Find listings near this float"
could wait about 90 s (4 tries of 20 s plus sleeps, with a limiter that slept
while holding its lock) and "Update from Steam" about 25 s. Offline (urlopen
blocked, CSFloat answered from a script, a copy of the database), this checks:
  * listings go through the Portfolio's CSFloat client: same reply shape,
    the price in £ at the Portfolio's rate;
  * two taps send one request, and a second look within 15 minutes none;
  * a CSFloat that hangs is answered "unavailable" within the cap;
  * an error inside is an answer with a reason, never a 500;
  * the tracker's own limiter never sleeps while holding its lock, and its
    retries stop at the deadline;
  * a wear-ladder fetch that can't go says why at once and sends nothing;
  * a refused Steam lookup is not shown as "just fetched".

    python -X utf8 tools/test_floatcomps.py
"""
import atexit
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _no_net(*a, **k):
    raise AssertionError('network call attempted')


urllib.request.urlopen = _no_net
TMP = tempfile.mkdtemp(prefix='floatcomps-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
COPY = os.path.join(TMP, 'copy.db')
_s = sqlite3.connect(f'file:{os.path.join(ROOT, "cs2tracker.db")}?mode=ro', uri=True)
_d = sqlite3.connect(COPY)
_s.backup(_d)
_s.close()
_d.close()
os.environ['TRACK2P_DATA'] = os.path.join(TMP, 'pf')
os.environ['CS2T_SECRETS_DIR'] = os.path.join(TMP, 'secrets')
os.environ.pop('CSFLOAT_API_KEY', None)

os.chdir(ROOT)
sys.path.insert(0, os.path.join(ROOT, 'app'))
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))
import config  # noqa: E402,F401
import server  # noqa: E402
import pf_bridge  # noqa: E402
import csfloat_adapter  # noqa: E402
from core import db, fx, http  # noqa: E402
from marketplaces import keys  # noqa: E402

server.DB_PATH = COPY
fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


NAME = 'AK-47 | Aphrodite (Field-Tested)'


def listing(f, cents):
    return {'id': str(int(f * 1e9)), 'type': 'buy_now', 'price': cents, 'state': 'listed',
            'item': {'asset_id': '1', 'market_hash_name': NAME, 'float_value': f, 'paint_seed': 7,
                     'paint_index': 1, 'wear_name': 'Field-Tested'}}


class Transport:
    def __init__(self, body, delay=0.0):
        self.body, self.delay, self.sent, self.urls = body, delay, 0, []

    def send(self, method, url, headers, data, timeout):
        self.sent += 1
        self.urls.append(url)
        if self.delay:
            time.sleep(self.delay)
        return 200, [], json.dumps(self.body).encode()


os.makedirs(os.environ['TRACK2P_DATA'], exist_ok=True)
db.init()
fx.ensure = lambda *a, **k: {}
conn = db.connect()
with conn:
    for q, r in (('GBP', 0.75), ('EUR', 0.9)):
        conn.execute("INSERT INTO fx_rates (base, quote, rate, source, rate_date, fetched_at) VALUES "
                     "('USD',?,?,'test','2026-10-14',?)", (q, r, int(time.time())))
conn.close()
pf_bridge._state['app'] = object()          # as if the Portfolio app were loaded

print('no key anywhere')
if csfloat_adapter.has_api_key():
    print('  skip (a CSFLOAT_API_KEY is set on this machine)')
else:
    r = server.float_comparables(NAME, 0.18)
    chk('unavailable, and says where to add a key',
        r['status'] == 'unavailable' and 'Settings' in r['reason'], r)

keys.save('csfloat', {'api_key': 'test-key-not-real'})

print("through the Portfolio's CSFloat client")
t = Transport({'data': [listing(0.19, 1500), listing(0.17, 1400), listing(0.18, 1450)]})
http.set_transport(t)
r = server.float_comparables(NAME, 0.18)
chk('one request, with the float window', t.sent == 1 and 'min_float=0.135' in t.urls[0]
    and 'max_float=0.225' in t.urls[0] and 'limit=12' in t.urls[0], t.urls)
chk('the same reply shape as before', set(r) >= {'status', 'window', 'count', 'listings', 'source', 'fx', 'fetchedTs',
                                                 'cacheAgeS', 'caveat'} and r['status'] == 'ok' and r['count'] == 3, r)
chk('sorted by float, £ at the Portfolio rate', [x['float'] for x in r['listings']] == [0.17, 0.18, 0.19]
    and r['listings'][0]['usd'] == 14.0 and r['listings'][0]['gbp'] == 10.5, r['listings'])
r2 = server.float_comparables(NAME, 0.18)
chk('a second look within 15 minutes sends nothing', t.sent == 1 and r2['status'] == 'ok', t.sent)

print('two taps, one request')
pf_bridge._LISTINGS_CACHE.clear()
t = Transport({'data': [listing(0.18, 1450)]}, delay=0.4)
http.set_transport(t)
time.sleep(10.1)                             # CSFloat's own window: one request per 10 s
out = []
ths = [threading.Thread(target=lambda: out.append(server.float_comparables(NAME, 0.18))) for _ in range(2)]
for th in ths:
    th.start()
for th in ths:
    th.join()
chk('two callers at once send one request', t.sent == 1 and all(o['status'] == 'ok' for o in out), (t.sent, out))

print('a CSFloat that hangs')
pf_bridge._LISTINGS_CACHE.clear()
time.sleep(10.1)
t = Transport({'data': [listing(0.18, 1450)]}, delay=2.0)
http.set_transport(t)
t0 = time.time()
r = pf_bridge.csfloat_listings(NAME, 0.1, 0.2, cap_s=0.5)
took = time.time() - t0
chk('answered within the cap, with a reason', took < 1.5 and r['status'] == 'unavailable'
    and 'not answered' in r['reason'], (round(took, 2), r))
time.sleep(2.2)

print('an error inside')
real = pf_bridge.csfloat_listings
pf_bridge.csfloat_listings = lambda *a, **k: 1 / 0
r = server.float_comparables(NAME, 0.18)
chk('an answer with a reason, not a 500', r['status'] == 'unavailable' and 'ZeroDivisionError' in r['reason'], r)
pf_bridge.csfloat_listings = real
http.set_transport(None)

print("the tracker's own CSFloat limiter (no Portfolio key)")
lim = csfloat_adapter._RateLimiter(1)
chk('the first slot is free', lim.acquire(max_wait=0) is True)
chk('a full minute refuses at once with max_wait', lim.acquire(max_wait=1) is False)
lim2 = csfloat_adapter._RateLimiter(1)
lim2.acquire()
threading.Thread(target=lim2.acquire, daemon=True).start()     # sleeps ~60 s for its slot
time.sleep(0.2)
t0 = time.time()
got = lim2.acquire(max_wait=0)
chk('a sleeping caller does not hold the lock', time.time() - t0 < 0.2 and got is False, round(time.time() - t0, 3))

calls = []


def failing(url, headers, timeout):
    calls.append(timeout)
    raise urllib.error.URLError('down')


csfloat_adapter._http_get_json = failing
csfloat_adapter.RATE = csfloat_adapter._RateLimiter(100)
t0 = time.time()
try:
    csfloat_adapter._get_json_retry('https://csfloat.com/x', {}, timeout=12, retries=3, deadline=time.time() + 4)
    raised = False
except Exception:
    raised = True
took = time.time() - t0
chk('retries stop at the deadline (4 s, not 1+2+4 s of sleeps)', raised and took < 4.5, (round(took, 2), calls))

print('the wear ladder')
real_gate = pf_bridge.gate
pf_bridge.gate = lambda source, family, budgeted=True: 'Steam is switched off in Request speed'
sent = []
real_po = server.steam_price_overview
server.steam_price_overview = lambda *a, **k: sent.append(a) or None
r = server.wear_ladder(NAME, refresh=True)
chk('a fetch that cannot go says why and sends nothing', r['held'] == 'Steam is switched off in Request speed'
    and r['fetched'] == 0 and not sent, (r['held'], r['fetched'], sent))
pf_bridge.gate = real_gate


def refused(name, currency='GBP', fresh=False):
    server._PO_LAST.answered = False          # Steam refused: the last known price comes back
    return {'lowest': 9.99, 'median': 9.5, 'fetchedAt': 1, 'currency': currency}


server.steam_price_overview = refused
r = server.wear_ladder(NAME, refresh=True)
fetched_rows = [b for b in r['bands'] if b.get('source') == 'fetched']
chk('a refused lookup is not shown as "just fetched"', not fetched_rows and r['refreshFailed'] == r['fetched'] > 0,
    (r['refreshFailed'], r['fetched'], [b.get('source') for b in r['bands']]))
chk('the reply carries the pace for the wait message', isinstance(r.get('paceS'), (int, float)), r.get('paceS'))
server.steam_price_overview = real_po

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
