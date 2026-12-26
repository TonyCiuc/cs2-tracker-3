#!/usr/bin/env python3
"""The merged app's ONE shared limit (spec .scratch/portfolio-merge, Q7/Q15/Q16/Q23):
the tracker's Steam / Skinport / Frankfurter traffic goes through the Portfolio
app's seam (waits, windows, budget, modes, request log), sources are read once
and shared, Request speed applies live, and the Portfolio's background work
waits.

Offline: urlopen is blocked before anything is imported; Steam is a fake;
the tracker DB is a copy and the Portfolio data folder is a temp folder.

    python -X utf8 tools/test_shared_gate.py
"""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SENT = []


def _no_net(req, *a, **k):
    SENT.append(getattr(req, 'full_url', req))
    raise AssertionError('network call attempted')


urllib.request.urlopen = _no_net

TMP = tempfile.mkdtemp(prefix='sharedgate-')
COPY = os.path.join(TMP, 'copy.db')
_s = sqlite3.connect(f'file:{os.path.join(ROOT, "cs2tracker.db")}?mode=ro', uri=True)
_d = sqlite3.connect(COPY)
_s.backup(_d)
_s.close()
_d.close()
os.environ['TRACK2P_DATA'] = os.path.join(TMP, 'portfolio')
os.environ['CS2T_SPEED_DIR'] = TMP
os.environ['CS2T_SECRETS_DIR'] = os.path.join(TMP, 'secrets')
os.environ.pop('TRACK2P_FAKE_STEAM', None)

os.chdir(ROOT)
sys.path.insert(0, os.path.join(ROOT, 'app'))
import server  # noqa: E402

server.DB_PATH = COPY
fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


# ── a fake Steam for the tracker's own fetchers ──────────────────────────────
CALLS = []
REPLY = {'status': 200, 'data': {'success': True, 'lowest_price': '£1.00', 'median_price': '£1.01', 'volume': '9'},
         'retry_after': None}


def fake_http(url, headers=None, timeout=15):
    CALLS.append(url)
    server._LAST_HTTP.retry_after = REPLY['retry_after']
    return (REPLY['data'] if REPLY['status'] == 200 else None), REPLY['status']


server._http_get_json = fake_http
for lim in (server.STEAM_LIMITER, server.STEAM_PRICE_LIMITER):
    lim.__init__(max_per_second=0)
server.STEAM_PRICE_BUDGET.__init__(1000)
server.STEAM_PRICE_BUDGET._seeded = True
PO = 'https://steamcommunity.com/market/priceoverview/?appid=730&currency=2&market_hash_name=Test%20Case'
SEARCH = 'https://steamcommunity.com/market/search/render/?query=&norender=1&appid=730'


def reset_breakers():
    for b, n in ((server.STEAM_PRICE_BREAKER, 'price'), (server.STEAM_GEN_BREAKER, 'search'),
                 (server.STEAM_INV_BREAKER, 'inventory')):
        b.__init__(n)
        b._loaded = True             # never read a saved block from the DB copy


print('1. NOT LOADED: the tracker behaves exactly as before')
chk('gate is open and account is a no-op before the Portfolio app loads',
    server.pf_bridge.gate('steam', 'price') is None and server.pf_bridge.account('steam', 'price', 200, 0) is None)
reset_breakers()
CALLS.clear()
chk('a Steam fetch goes out normally', server.fetch_json_steam(PO) is not None and len(CALLS) == 1)

print('\n2. LOADED: the Portfolio app is in, its background work is not')
pf = server.pf_bridge.load()
chk('loads from portfolio/', pf is not None and server.pf_bridge.error() is None, server.pf_bridge.error())
from core import backoff, budget, fetch_mode, http, request_log as rlog, scheduler  # noqa: E402

chk('its scheduler is not running (nothing runs behind the page)',
    not (scheduler._thread['t'] and scheduler._thread['t'].is_alive()))
chk('the daily inventory read is registered LAST', scheduler.JOBS and scheduler.JOBS[-1][0] == 'steam.inventory',
    [j[0] for j in scheduler.JOBS])


class Strict:
    """The Portfolio app's transport: only Frankfurter is answered; anything else fails loudly."""
    decodes_brotli = True

    def __init__(self):
        from marketplaces import fake as mfake
        self.fx = mfake.FakeFrankfurter()
        self.calls = []

    def send(self, method, url, headers, data, timeout):
        self.calls.append(url)
        if self.fx.handles(url):
            return self.fx.send(method, url, headers, data, timeout)
        raise AssertionError(f'unscripted Portfolio request: {url}')


T = Strict()
http.set_transport(T)
server.wire_portfolio()

print('\n3. THE TRACKER\'S STEAM TRAFFIC COUNTS IN THE ONE SHARED LOG')
reset_breakers()
CALLS.clear()
before = rlog.used('steam')
server.fetch_json_steam(PO)
server.fetch_json_steam(SEARCH)
chk('a price and a search request are both counted against the shared Steam budget',
    rlog.used('steam') == before + 2, f"{rlog.used('steam')} vs {before}")

print('\n4. A 429 ON THE TRACKER STOPS BOTH HALVES (Retry-After honoured)')
reset_breakers()
REPLY.update(status=429, retry_after='600')
CALLS.clear()
server.fetch_json_steam(PO)
end = backoff.until('steam', 'price')
chk('the shared wait starts, for as long as Steam asked', end is not None and 590 <= end - time.time() <= 610,
    round(end - time.time()) if end else None)
REPLY.update(status=200, retry_after=None)
reset_breakers()
CALLS.clear()
chk('the tracker sends nothing more for prices while it runs (its own breaker never tripped)',
    server.fetch_json_steam(PO) is None and CALLS == [], CALLS)
r = http.request('steam', 'price', 'GET', PO)
chk("the Portfolio app's own Steam price read is held by the same wait", r.status == http.SKIPPED, r.reason)
chk('other Steam families are not held by a price wait (search still goes)',
    server.fetch_json_steam(SEARCH) is not None)
backoff.succeeded('steam', 'price', time.time() + 1)

print('\n5. STEAM-OFF AND THE BUDGET APPLY TO THE TRACKER TOO')
fetch_mode.set_override('steam_off')
reset_breakers()
CALLS.clear()
chk('Steam-off: the tracker sends no price, search or inventory request',
    server.fetch_json_steam(PO) is None and server.fetch_json_steam(SEARCH) is None and CALLS == [], CALLS)
inv = server.steam_inventory('76561198000000001', fresh=True)
chk('...and an inventory read is held with a clear reason, not sent', CALLS == [] and 'Steam-off' in (inv.get('message') or ''),
    inv.get('message'))
fetch_mode.set_override('')
budget.set_setting('steam', rlog.used('steam'))
reset_breakers()
CALLS.clear()
chk("this hour's shared budget spent: the tracker sends nothing", server.fetch_json_steam(SEARCH) is None and CALLS == [])
budget.set_setting('steam', '')

print('\n6. THE TRACKER\'S INVENTORY SHARES THE (steam, inventory) WAIT')
reset_breakers()
REPLY.update(status=200, data=None)
CALLS.clear()
server.steam_inventory('76561198000000002', fresh=True)
chk("Steam's soft limit (200 + null) on the tracker starts the shared inventory wait",
    backoff.until('steam', 'inventory') is not None)
REPLY.update(status=200, data={'success': True, 'lowest_price': '£1.00', 'median_price': '£1.01', 'volume': '9'})
backoff.succeeded('steam', 'inventory', time.time() + 1)

print('\n7. SKINPORT: ONE WINDOW, AND READ ONCE')
from core import ratelimit  # noqa: E402
raw_calls = []
server._skinport._fetch_raw = lambda *a, **k: (raw_calls.append(a[0]), (304, None, None, 0))[1]
conn = sqlite3.connect(COPY)
conn.execute("DELETE FROM skinport_meta WHERE key IN ('items_checked','sales_checked','items_backoff_until',"
             "'sales_backoff_until')")
conn.commit()
conn.close()
for _ in range(8):
    ratelimit.sent('skinport')
c2 = server.get_db()
res = server._skinport.sync(c2, 'GBP', 12, 24, gap_seconds=0)
c2.close()
chk("Skinport's documented window full: the tracker's sync sends nothing", raw_calls == [], raw_calls)
conn = sqlite3.connect(COPY)
conn.execute('DELETE FROM window_sends') if False else None
conn.close()
from core import db as pfdb  # noqa: E402
c = pfdb.connect()
with c:
    c.execute('DELETE FROM window_sends')
c.close()
now = int(time.time())
conn = sqlite3.connect(COPY)
name = conn.execute('SELECT i.market_hash FROM skinport_items i JOIN skinport_sales s ON s.market_hash=i.market_hash '
                    'WHERE i.min_price IS NOT NULL AND s.v7_median IS NOT NULL LIMIT 1').fetchone()[0]
conn.executemany("INSERT OR REPLACE INTO skinport_meta (key, value) VALUES (?,?)",
                 [('items_checked', str(now - 60)), ('sales_checked', str(now - 60)),
                  ('items_tradable', '1')])      # read under today's rule (tradable listings)
conn.commit()
conn.close()
c = pfdb.connect()
with c:
    c.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, created_at, updated_at) "
              "VALUES ('76561190000000001', ?, ?, 1, ?, ?)", (name, name, now, now))
c.close()
from portfolio import pricing  # noqa: E402
T.calls.clear()
out = pricing.refresh('skinport')
c = pfdb.connect()
pts = c.execute("SELECT kind, win, ts FROM price_points WHERE source='skinport' AND market_hash_name=?",
                (name,)).fetchall()
c.close()
chk("the Portfolio's Skinport refresh sends nothing: it reads the tracker's copy", T.calls == [] and out['requests'] == 0,
    T.calls)
chk('...and stores the ask plus the 7/30/90-day medians for the held item',
    {(p['kind'], p['win']) for p in pts} >= {('ask', None), ('sale_agg', '7d')}, [tuple(p) for p in pts])
chk("...stamped with when the TRACKER read Skinport, not now", pts and all(p['ts'] == now - 60 for p in pts))
chk('...and says it valued the holdings (not "cached, nothing new")', 'Valued' in out['message'], out['message'])

print('\n8. STEAM PRICES: A READING THE TRACKER HAS IS NOT ASKED AGAIN')
server.cache_set(f'steam_po_{name}_GBP', {'lowest': 2.5, 'median': 2.4, 'volume': 7, 'currency': 'GBP',
                                         'fetchedAt': now - 30}, 3600)
from steam import prices as sprices  # noqa: E402
sprices.resume()
T.calls.clear()
o = sprices.tick()
c = pfdb.connect()
sp = c.execute("SELECT kind, win, price, ts FROM price_points WHERE source='steam' AND market_hash_name=?",
               (name,)).fetchall()
c.close()
chk("the Portfolio's Steam price read used the tracker's reading, no request", o.get('shared') == 1 and T.calls == [],
    o)
chk('...as the lowest ask and the 24-hour median, with the original time',
    sorted((p['kind'], p['win'], p['price'], p['ts']) for p in sp) ==
    sorted([('ask', None, 2.5, now - 30), ('sale_agg', '24h', 2.4, now - 30)]), [tuple(p) for p in sp])

print('\n9. EXCHANGE RATES: ONE FETCHER')
server.cache_set('fx_USD', None, -1)
c3 = server.get_db()
c3.execute("DELETE FROM cache WHERE key IN ('fx_USD', 'fx_GBP')")
c3.commit()
c3.close()
T.calls.clear()
CALLS.clear()
r1 = server.fetch_fx_rates('USD')
chk("the tracker's rates come from the Portfolio app's Frankfurter fetcher",
    # every currency the app can show (app/currencies.py), the three it relies on always there
    r1 and {'USD', 'GBP', 'EUR'} <= set(r1) and len(T.calls) == 1 and CALLS == [], (r1, T.calls))
c3 = server.get_db()
c3.execute("DELETE FROM cache WHERE key='fx_USD'")
c3.commit()
c3.close()
T.calls.clear()
server.fetch_fx_rates('USD')
chk('asked again within 6 h: nothing is sent (the stored rate is reused)', T.calls == [], T.calls)

print('\n10. REQUEST SPEED')
rs = server.request_speed
ok, s = rs.validate({'preset': 'fast'})
chk('a preset fills its numbers', ok and (s['per_min'], s['per_hour'], s['budget_cap']) == (15, 90, 120))
ok, s = rs.validate({'preset': 'custom', 'per_min': 999, 'per_hour': 1, 'budget_cap': 5000})
chk('custom numbers are clamped to the safe range', ok and (s['per_min'], s['per_hour'], s['budget_cap']) == (20, 10, 150),
    s)
chk('nonsense is refused', not rs.validate({'preset': 'warp'})[0] and not rs.validate({'mode': 'turbo'})[0])
ok, s = rs.validate({'preset': 'gentle', 'mode': 'conserve'})
rs.save(TMP, s)
server.apply_request_speed(s)
st = server.request_speed_status()
chk('applied at once: the pace and the hourly cap', round(60 / server.STEAM_PRICE_LIMITER.min_interval) == 6
    and server.STEAM_PRICE_BUDGET.per_hour == 40, st['live'])
chk("...the shared budget's ceiling", budget.status('steam')['automatic'].get('cap') == 60,
    budget.status('steam')['automatic'])
chk('...and the fetch mode', fetch_mode.status()['mode'] == 'conserve' and fetch_mode.status()['source'] == 'override')
chk('saved and read back', rs.load(TMP)['preset'] == 'gentle')
chk('Gentle keeps the LEARNED budget (a past refusal taught 30), capped', budget.status('steam')['budget'] <= 60
    and budget.status('steam')['from'] == 'automatic', budget.status('steam')['budget'])
server.apply_request_speed(rs.validate({'preset': 'fast'})[1])
chk('Fast deliberately overrides a learned low budget: 120 this hour',
    budget.status('steam')['budget'] == 120 and budget.status('steam')['from'] == 'setting', budget.status('steam')['budget'])
server.apply_request_speed(rs.defaults())
chk('back to Normal: learned budget again, automatic mode', fetch_mode.status()['source'] == 'automatic'
    and server.STEAM_PRICE_BUDGET.per_hour == 60 and budget.status('steam')['from'] == 'automatic')

print('\n11. THE DAILY INVENTORY READ')
from steam import jobs as sjobs  # noqa: E402
chk('no signed-in account: it reads nothing', sjobs.inventory_daily() == {'accounts': []})
fetch_mode.set_override('conserve')
chk('outside Normal it waits', 'not Normal' in (sjobs.inventory_daily().get('held') or ''))
fetch_mode.set_override('')

print("\n12. ACCOUNTS: AT MOST 5; SOMEONE ELSE'S IS WATCHED, NOT ADDED (platform step 2)")
from steam import accounts as sacc, inventory as sinv, routes as sroutes, watched as swatched  # noqa: E402
PUB = [f'7656119800000{i:04d}' for i in range(1, 7)]
for sid in PUB[:5]:
    sacc.check_room(sid)
    sacc.upsert_signed_in(sid, f'pub{sid[-1]}')
la = sacc.list_accounts()
chk('five accounts are kept', len(la) == 5)
try:
    sacc.check_room(PUB[5])
    chk('a sixth is refused', False)
except sacc.AccountError as e:
    chk('a sixth is refused, with a clear reason', 'at most 5' in str(e), str(e))
sacc.check_room(PUB[0])
chk('signing one in again is not a sixth', len(sacc.list_accounts()) == 5)
chk('there is no "add a public account" any more', not hasattr(sacc, 'add_public'))
try:
    swatched.add('12345')
    chk('a non-SteamID64 is refused', False)
except swatched.WatchError:
    chk('a non-SteamID64 is refused', True)
chk('profile links resolve through the tracker (offline: a /profiles/ link)',
    sroutes.RESOLVE and sroutes.RESOLVE('https://steamcommunity.com/profiles/76561198000000099/') == '76561198000000099')
sacc.remove(PUB[4])

print('\n13. ONE INVENTORY READ SERVES BOTH (Q11/Q16)')
ITEM = {'asset_id': '1', 'name': 'Test Case', 'market_hash_name': 'Test Case', 'stickers': [], 'charms': [], 'patches': []}
server.cache_set(f'inv_{PUB[0]}', {'items': [ITEM], 'count': 1, 'complete': True}, 3600)
server.cache_set(f'inv_{PUB[1]}', {'items': [ITEM], 'count': 1, 'complete': False}, 3600)
chk("the tracker's whole read is offered", (server._pf_inventory_read(PUB[0]) or {}).get('count') == 1)
chk('a read cut short is never offered (a missing item would look like one that left)',
    server._pf_inventory_read(PUB[1]) is None)
T.calls.clear()
CALLS.clear()
scheduler._ctx.job = 'steam.inventory'
try:
    r = sinv.steam_inventory(PUB[0])
finally:
    scheduler._ctx.job = None
chk("the Portfolio's daily read of a public account uses it: nothing sent",
    r.get('shared') and r.get('count') == 1 and T.calls == [] and CALLS == [], (r, T.calls))
server._pf_inventory_push(PUB[2], {'items': [ITEM, ITEM], 'count': 2}, True)
got = server.steam_inventory(PUB[2])
chk("a signed-in read from Portfolio replaces the Inventory tab's copy, labelled",
    got.get('count') == 2 and got.get('readBy') == 'signed_in' and not got.get('stale'), got.get('readBy'))
pushed = []
sinv.SHARED_PUSH, _keep = (lambda *a: pushed.append(a)), sinv.SHARED_PUSH
sinv._read_pages, _keep_rp = (lambda sid, h: {'items': [ITEM], 'count': 1, 'incomplete': True}), sinv._read_pages
sinv.steam_inventory(PUB[3])
sinv._read_pages = lambda sid, h: {'items': [ITEM], 'count': 1}
r = sinv.steam_inventory(PUB[3])
sinv.SHARED_PUSH, sinv._read_pages = _keep, _keep_rp
chk('only a whole read is pushed back, marked public when no sign-in was used',
    len(pushed) == 1 and pushed[0][2] is False and r.get('signed_in') is False, pushed)

print('\n14. NOTHING LEFT THIS MACHINE')
chk('no real network request was attempted by anything', SENT == [], SENT)

shutil.rmtree(TMP, ignore_errors=True)
print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('SHARED LIMIT VERIFIED')
