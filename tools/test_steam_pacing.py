#!/usr/bin/env python3
"""Steam price-lookup guards: the pace, the hourly budget, skip-don't-queue,
and a block that survives a restart.

Offline: urlopen is blocked before the app is imported, Steam is simulated,
and everything runs against a copy of the database.

    python -X utf8 tools/test_steam_pacing.py
"""
import atexit
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import urllib.request
from http import HTTPStatus

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _no_net(*a, **k):
    raise AssertionError('network call attempted')


urllib.request.urlopen = _no_net

COPY = os.path.join(tempfile.mkdtemp(prefix='pacing-'), 'copy.db')
atexit.register(shutil.rmtree, os.path.dirname(COPY), True)   # /tmp is RAM on the Pi
_s = sqlite3.connect(f'file:{os.path.join(ROOT, "cs2tracker.db")}?mode=ro', uri=True)
_d = sqlite3.connect(COPY)
_s.backup(_d)
_s.close()
_d.close()

os.chdir(ROOT)
sys.path.insert(0, os.path.join(ROOT, 'app'))
import config  # noqa: E402
import server  # noqa: E402

server.DB_PATH = COPY
fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


CALLS = []
MODE = {'v': 'ok'}
PO = {'success': True, 'lowest_price': '£1.00', 'median_price': '£1.01', 'volume': '10'}


def fake_http(url, headers=None, timeout=15):
    CALLS.append(url)
    if MODE['v'] == 'ok':
        return PO, 200
    return None, 429


server._http_get_json = fake_http
URL = 'https://steamcommunity.com/market/priceoverview/?appid=730&currency=2&market_hash_name=Test%20Case'


def db(sql, args=()):
    conn = sqlite3.connect(COPY)
    rows = conn.execute(sql, args).fetchall()
    conn.commit()
    conn.close()
    return rows


def fresh_state(per_hour=1000):
    """A clean slate: no saved block, no pacing, a roomy budget."""
    CALLS.clear()
    db("DELETE FROM cache WHERE key IN ('steam_breaker_price','steam_breaker_search')")
    server.STEAM_PRICE_BREAKER.__init__('price')
    server.STEAM_PRICE_LIMITER.__init__(max_per_second=0)
    server.STEAM_PRICE_BUDGET.__init__(per_hour)
    server.STEAM_PRICE_BUDGET._seeded = True          # don't count the real history


print('1. THE SETTINGS')
chk('price pace is 10/min', config.STEAM_PRICE_PER_MINUTE == 10 and server.STEAM_PRICE_PER_MINUTE == 10)
chk('hourly allowance is set', config.STEAM_PRICE_PER_HOUR == 60 and server.STEAM_PRICE_BUDGET.per_hour == 60)
chk('server-side list lookups cut to 4', server.STEAM_ENRICH_TOP == 4)
chk('breaker trips after 2, pauses 30 min, caps at 6 h',
    (server.STEAM_BREAKER_TRIP, server.STEAM_BREAKER_COOLDOWN, server.STEAM_BREAKER_MAX_COOLDOWN) == (2, 1800, 21600))

print('\n2. A BLOCK SURVIVES A RESTART')
fresh_state()
MODE['v'] = '429'
for _ in range(server.STEAM_BREAKER_TRIP):
    server.fetch_json_steam(URL)
chk('trips after the configured number of 429s', server.STEAM_PRICE_BREAKER.state()[0] == 'open')
saved = db("SELECT data FROM cache WHERE key='steam_breaker_price'")
chk('the open state is written to the database', bool(saved) and 'opened_at' in saved[0][0])
server.STEAM_PRICE_BREAKER.__init__('price')        # what a restart does
CALLS.clear()
r = server.fetch_json_steam(URL)
chk('after a restart the block is remembered — nothing is sent', r is None and CALLS == [], len(CALLS))
st, left = server.STEAM_PRICE_BREAKER.state()
chk('...and it reports the time still to wait', st == 'open' and left > 0, left)

print('\n3. AN EXPIRED BLOCK: ONE TEST REQUEST, NOT A BURST')
db("UPDATE cache SET data=? WHERE key='steam_breaker_price'",
   ('{"opened_at": %d, "cooldown": 1800, "fails": 2}' % (time.time() - 4000),))
server.STEAM_PRICE_BREAKER.__init__('price')
CALLS.clear()
chk('state reads as probe', server.STEAM_PRICE_BREAKER.state()[0] == 'probe')
MODE['v'] = '429'
server.fetch_json_steam(URL)
server.fetch_json_steam(URL)
chk('exactly one request went out', len(CALLS) == 1, len(CALLS))
st, left = server.STEAM_PRICE_BREAKER.state()
chk('failed test doubles the pause (30 -> 60 min)', st == 'open' and server.STEAM_PRICE_BREAKER.cooldown == 3600,
    server.STEAM_PRICE_BREAKER.cooldown)
server.STEAM_PRICE_BREAKER.cooldown = 20000
server.STEAM_PRICE_BREAKER.opened_at = time.time() - 30000
server.STEAM_PRICE_BREAKER.probing = False
server.fetch_json_steam(URL)
chk('the pause never exceeds the 6 h cap', server.STEAM_PRICE_BREAKER.cooldown == 21600,
    server.STEAM_PRICE_BREAKER.cooldown)
server.STEAM_PRICE_BREAKER.opened_at = time.time() - 30000
MODE['v'] = 'ok'
CALLS.clear()
chk('a passing test resumes', server.fetch_json_steam(URL) == PO and server.STEAM_PRICE_BREAKER.state()[0] == 'closed')
server.STEAM_PRICE_BREAKER.__init__('price')
chk('...and the saved block is cleared, so a restart starts clean',
    server.STEAM_PRICE_BREAKER.state()[0] == 'closed')

print('\n4. THE HOURLY ALLOWANCE')
fresh_state(per_hour=5)
MODE['v'] = 'ok'
got = [server.fetch_json_steam(URL) for _ in range(8)]
chk('only the allowance is sent', len(CALLS) == 5, len(CALLS))
chk('the rest are skipped, not errors', got[5:] == [None, None, None])
chk('skipping is not mistaken for a Steam block', server.STEAM_PRICE_BREAKER.state()[0] == 'closed')
chk('reports when the next lookup frees up', 3500 <= server.STEAM_PRICE_BUDGET.seconds_until_free() <= 3600,
    server.STEAM_PRICE_BUDGET.seconds_until_free())
fresh_state(per_hour=10)
for _ in range(4):
    server.STEAM_PRICE_BUDGET.spend()
chk('under half used: background list builds may look prices up',
    server.STEAM_PRICE_BUDGET.available(keep_back=0.5))
server.STEAM_PRICE_BUDGET.spend()
chk('at half: background builds stop, the page you are on still can',
    not server.STEAM_PRICE_BUDGET.available(keep_back=0.5) and server.STEAM_PRICE_BUDGET.available())
chk('list builds consult the half-budget rule',
    'STEAM_PRICE_BUDGET.available(keep_back=0.5)' in open(os.path.join(ROOT, 'app', 'server.py'), encoding='utf-8').read())

print('\n5. A RESTART DOES NOT HAND OUT A FRESH HOUR')
now = int(time.time())
db("INSERT INTO price_history (market_hash, source, price, volume, recorded, currency) VALUES (?,?,?,?,?,?)",
   ('pacing-test-a', 'steam', 1.0, 1, now - 600, 'GBP'))
db("INSERT INTO price_history (market_hash, source, price, volume, recorded, currency) VALUES (?,?,?,?,?,?)",
   ('pacing-test-b', 'steam', 1.0, 1, now - 7200, 'GBP'))
real = db("SELECT COUNT(*) FROM price_history WHERE source='steam' AND recorded >= ?", (now - 3600,))[0][0]
b = server.SteamHourlyBudget(60)
chk("the last hour's successful lookups count against it", b.used() == real and real >= 1, f'{b.used()} vs {real}')

print('\n6. SKIP, DON\'T QUEUE')
lim = server.SteamRateLimiter(max_per_second=10 / 60)
t0 = time.time()
chk('first slot is immediate', lim.acquire(max_wait=12) is True and time.time() - t0 < 0.5)
before = lim.next_time
chk('a slot 6 s away with a 1 s limit is refused at once', lim.acquire(max_wait=1) is False and time.time() - t0 < 0.5)
chk('...and reserves nothing', lim.next_time == before)
chk('plain acquire() still paces (older call sites)', server.SteamRateLimiter(0).acquire() is True)
fresh_state()
server.STEAM_PRICE_LIMITER.__init__(max_per_second=10 / 60)
server.STEAM_PRICE_LIMITER.next_time = time.time() + 60        # a long queue ahead
MODE['v'] = 'ok'
t0 = time.time()
r = server.fetch_json_steam(URL)
chk('a lookup behind a long queue is skipped, not held', r is None and CALLS == [] and time.time() - t0 < 1)
server.STEAM_PRICE_BREAKER.opened_at = time.time() - 99999
server.STEAM_PRICE_BREAKER.cooldown = 1800
server.fetch_json_steam(URL)
chk('a skipped test request frees the test slot for the next call',
    server.STEAM_PRICE_BREAKER.probing is False)
fresh_state()

print('\n7. REQUEST LOGGING')
try:
    h = server.Handler.__new__(server.Handler)
    h.log_message('code %d, message %s', HTTPStatus.NOT_FOUND, 'nope')
    h.log_message('"%s" %s %s', 'GET /api/x HTTP/1.1', '200', '-')
    chk("an error page no longer crashes the request log", True)
except Exception as e:
    chk("an error page no longer crashes the request log", False, repr(e))

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('STEAM PACING VERIFIED')
