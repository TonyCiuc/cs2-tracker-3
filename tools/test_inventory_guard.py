#!/usr/bin/env python3
"""Inventory rate-limit guards: breaker, stale fallback, configurable cache.

Offline: urlopen is blocked before the app is imported and Steam's responses
are simulated, so this never touches the network or the live database.

    python -X utf8 tools/test_inventory_guard.py
"""
import atexit
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _no_net(*a, **k):
    raise AssertionError('network call attempted')


urllib.request.urlopen = _no_net

COPY = os.path.join(tempfile.mkdtemp(prefix='invguard-'), 'copy.db')
atexit.register(shutil.rmtree, os.path.dirname(COPY), True)   # /tmp is RAM on the Pi
_s = sqlite3.connect(f'file:{os.path.join(ROOT, "cs2tracker.db")}?mode=ro', uri=True)
_d = sqlite3.connect(COPY)
_s.backup(_d)
_s.close()
_d.close()

os.chdir(ROOT)
sys.path.insert(0, os.path.join(ROOT, 'app'))
import server  # noqa: E402

server.DB_PATH = COPY
server.STEAM_LIMITER.acquire = lambda *a, **k: None       # don't pace the test
fails = []
SID = '76561190000000077'


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


# ── a fake Steam ────────────────────────────────────────────────────────────
CALLS = []
MODE = {'v': 'ok'}
INV = {
    'assets': [{'assetid': '1', 'classid': 'c1', 'instanceid': '0'}],
    'descriptions': [{'classid': 'c1', 'instanceid': '0', 'market_hash_name': 'AK-47 | Redline (Field-Tested)',
                      'name': 'AK-47 | Redline', 'tradable': 1, 'marketable': 1, 'tags': [], 'descriptions': []}],
}


def fake_http(url, headers=None, timeout=15):
    CALLS.append((url, headers or {}))
    if MODE['v'] == 'ok':
        return INV, 200
    if MODE['v'] == '429':
        return None, 429
    if MODE['v'] == 'nulled':        # Steam's soft limit: HTTP 200 with `null`
        return None, 200
    return None, 0


server._http_get_json = fake_http


BREAKER_KEYS = ('steam_breaker_inventory', 'steam_breaker_price', 'steam_breaker_search')


def reset(clear_cache=True):
    CALLS.clear()
    # The breaker now saves its open state; clear that too or the next step
    # inherits the last one's block.
    conn = sqlite3.connect(COPY)
    conn.execute(f"DELETE FROM cache WHERE key IN ({','.join('?' * len(BREAKER_KEYS))})", BREAKER_KEYS)
    if clear_cache:
        conn.execute("DELETE FROM cache WHERE key LIKE 'inv_%'")
    conn.commit()
    conn.close()
    server.STEAM_INV_BREAKER.__init__('inventory')


print('1. NORMAL FETCH AND CACHING')
reset()
MODE['v'] = 'ok'
r = server.steam_inventory(SID, ttl=86400)
chk('fetches and parses', r.get('count') == 1 and len(CALLS) == 1)
chk('marked fresh, with a timestamp', r['stale'] is False and r['fetchedAt'] and r['ageSeconds'] == 0)
r2 = server.steam_inventory(SID, ttl=86400)
chk('second call is served from cache — no request', len(CALLS) == 1 and r2['count'] == 1)
chk('cached copy reports its age and ttl', r2['stale'] is False and r2['ttl'] == 86400)
r3 = server.steam_inventory(SID, fresh=True, ttl=86400)
chk('Refresh (fresh=1) does go to Steam', len(CALLS) == 2 and r3['stale'] is False)

print('\n2. THE CACHE WINDOW IS THE SETTING')
conn = sqlite3.connect(COPY)
exp, fet = conn.execute("SELECT expires, fetched FROM cache WHERE key=?", (f'inv_{SID}',)).fetchone()
conn.close()
chk('24h setting stores a 24h expiry', abs((exp - fet) - 86400) <= 2, exp - fet)
reset()
server.steam_inventory(SID, ttl=3600)
conn = sqlite3.connect(COPY)
exp, fet = conn.execute("SELECT expires, fetched FROM cache WHERE key=?", (f'inv_{SID}',)).fetchone()
conn.close()
chk('1h setting stores a 1h expiry', abs((exp - fet) - 3600) <= 2, exp - fet)
reset()
chk('absurdly small ttl is clamped up to the floor',
    server.steam_inventory(SID, ttl=5)['ttl'] == server.CACHE_INVENTORY_MIN)
reset()
chk('absurdly large ttl is clamped to the ceiling',
    server.steam_inventory(SID, ttl=99999999)['ttl'] == server.CACHE_INVENTORY_MAX)
reset()
chk('no ttl given -> the 24h default', server.steam_inventory(SID)['ttl'] == server.CACHE_INVENTORY)
chk('default really is a day', server.CACHE_INVENTORY == 86400)

print('\n3. RATE-LIMITED, WITH A CACHED COPY')
reset()
MODE['v'] = 'ok'
server.steam_inventory(SID, ttl=86400)          # seed a good copy
MODE['v'] = '429'
CALLS.clear()
r = server.steam_inventory(SID, fresh=True, ttl=86400)
chk('429 serves the last good inventory instead of an error',
    not r.get('error') and r.get('count') == 1 and r['stale'] is True)
chk('...and says why, and how old it is', r['reason'] == 'rate_limited' and r['ageSeconds'] is not None
    and 'rate-limited' in (r.get('message') or '').lower())
chk('one request was attempted, not a retry storm', len(CALLS) == 1, len(CALLS))

print('\n4. THE BREAKER STOPS US DIGGING THE HOLE DEEPER')
trip = server.STEAM_BREAKER_TRIP
for _ in range(trip):
    server.steam_inventory(SID, fresh=True, ttl=86400)
before = len(CALLS)
r = server.steam_inventory(SID, fresh=True, ttl=86400)
chk(f'after {trip} rejections the breaker opens — no further requests leave',
    len(CALLS) == before, f'{len(CALLS)} vs {before}')
chk('a paused response still returns the cached items', r.get('count') == 1 and r['stale'] is True)
chk('and reports how long it is holding off', (r.get('pausedFor') or 0) > 0, r.get('pausedFor'))
st, left = server.STEAM_INV_BREAKER.state()
chk('breaker state is open', st == 'open' and left > 0)
chk('the market breakers are untouched',
    server.STEAM_PRICE_BREAKER.state()[0] == 'closed' and server.STEAM_GEN_BREAKER.state()[0] == 'closed')

print('\n5. WITH NO CACHED COPY AT ALL')
reset()
MODE['v'] = '429'
r = server.steam_inventory(SID, ttl=86400)
chk('429 and nothing cached -> a clear error, not empty items',
    r.get('error') is True and r['reason'] == 'rate_limited' and r.get('message'))
reset()
MODE['v'] = 'nulled'
r = server.steam_inventory(SID, ttl=86400)
chk("Steam's 200+`null` soft limit counts as rate-limited too", r.get('error') and r['reason'] == 'rate_limited')

print('\n6. A COPY THAT IS TOO OLD IS NOT PASSED OFF AS USABLE')
reset()
MODE['v'] = 'ok'
server.steam_inventory(SID, ttl=300)
conn = sqlite3.connect(COPY)
old = int(time.time()) - server.INVENTORY_STALE_MAX - 3600
conn.execute("UPDATE cache SET fetched=?, expires=? WHERE key=?", (old, old + 300, f'inv_{SID}'))
conn.commit()
conn.close()
MODE['v'] = '429'
r = server.steam_inventory(SID, ttl=300)
chk('a copy older than the stale limit is refused, not shown', r.get('error') is True)

print('\n7. RECOVERY')
reset()
MODE['v'] = '429'
for _ in range(server.STEAM_BREAKER_TRIP):
    server.steam_inventory(SID, ttl=86400)
chk('breaker open after repeated failures', server.STEAM_INV_BREAKER.state()[0] == 'open')
# simulate the cooldown elapsing (re-creating the breaker no longer does: the
# block is saved and a restart must remember it)
server.STEAM_INV_BREAKER.opened_at = time.time() - server.STEAM_INV_BREAKER.cooldown - 1
MODE['v'] = 'ok'
r = server.steam_inventory(SID, fresh=True, ttl=86400)
chk('once Steam answers again, normal service resumes',
    r.get('count') == 1 and r['stale'] is False and server.STEAM_INV_BREAKER.state()[0] == 'closed')

print('\n8. THE HEADER THAT MAKES IT WORK AT ALL')
# Measured 2026-09-17: /inventory/ answers 429 to EVERY request that is not
# marked as an XHR — instantly, no Retry-After, forever. It reads exactly like
# an IP ban and no amount of waiting clears it. Alternating runs 10s apart:
#   app headers 429 429 | +Referer 429 429 | no Referer 429 429 | +XHR 200 200
reset()
MODE['v'] = 'ok'
server.steam_inventory(SID, fresh=True, ttl=86400)
sent = CALLS[-1][1]
chk('the inventory request is marked as an XHR',
    sent.get('X-Requested-With') == 'XMLHttpRequest', sent.get('X-Requested-With'))
chk('INVENTORY_HEADERS carries it', server.INVENTORY_HEADERS.get('X-Requested-With') == 'XMLHttpRequest')
chk('and a steamcommunity Referer',
    'steamcommunity.com' in (server.INVENTORY_HEADERS.get('Referer') or ''))

print('\n9. WIRING')
srv = open(os.path.join(ROOT, 'app', 'server.py'), encoding='utf-8').read()
chk('route forwards the ttl', "ttl=params.get('ttl')" in srv)
chk('inventory no longer hard-codes a 5-minute cache', 'cache_set(ck, result, 300)' not in srv)
# index.html is only the UI loader now; the wiring must hold in the interface.
for _f in ('ui-new.html',):
    idx = open(os.path.join(ROOT, 'web', 'vendor', _f), encoding='utf-8').read()
    print(f'  [{_f}]')
    # Full build, Step 6: a player lookup reads again after 10 min; a watched inventory uses the setting
    # (platform step 2: your own accounts are the Portfolio's stored read, not this cache)
    chk(f'{_f}: client sends the setting', "'&ttl=' + (invViewKind === 'lookup' ? 600 : (state.invTtl || 86400))" in idx)
    chk(f'{_f}: setting has a control and a default', 'invTtlSel' in idx and 'invTtl: 86400' in idx)
    chk(f'{_f}: settings drawer initialises it', "getElementById('invTtlSel')" in idx)
    chk(f'{_f}: inventory tab has a Refresh control', 'id="invRefreshBtn"' in idx)
    chk(f'{_f}: Retry is withheld while blocked', "const blocked = reason === 'paused'" in idx)
    chk(f'{_f}: age is painted for the user', 'function paintInvAge' in idx and 'inv-agechip' in idx)
    chk(f'{_f}: countdown disables Refresh', 'function invHoldRefresh' in idx and 'btn.disabled = true' in idx)

print('\nINVENTORY GUARDS VERIFIED' if not fails else f'\n*** {len(fails)} FAILURES ***')
for f in fails:
    print('  -', f)
sys.exit(1 if fails else 0)
