#!/usr/bin/env python3
"""A picture for every item in every section (25 Oct 2026, owner: "I wish to
have a photo already loaded ... all photos should appear where the skin is
search, shown, displayed, all sections").

On a throwaway Portfolio, no network (portfolio/steam/icons.py, app/pf_bridge,
app/server.py, web/vendor/ui-new.html):
  * pictures(names): Steam's picture as Steam's address, a kept copy as
    icons/<key>, a Waxpeer picture with no copy yet as nothing (the browser
    never loads from Waxpeer) and asked for in the background;
  * the background fill keeps a copy of every picture that can only be shown
    as one, not just held items, held ones first; Steam's are not copied for
    items you don't hold (they are shown from Steam);
  * fill() runs on its own thread, one run at a time;
  * Steam's search answers (Most Traded) leave their pictures behind;
  * /api/pictures, and every list in the page draws one.

    python -X utf8 tools/test_pictures.py
"""
import atexit
import hashlib
import os
import shutil
import sys
import tempfile
import threading
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='pictures-')
atexit.register(shutil.rmtree, TMP, True)


def _no_net(req, *a, **k):
    raise OSError('network blocked in test_pictures')


urllib.request.urlopen = _no_net
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets'),
                   'CS2T_SPEED_DIR': TMP, 'TRACK2P_FAKE_STEAM': '1'})
sys.path.insert(0, os.path.join(ROOT, 'app'))
import pf_bridge  # noqa: E402

if pf_bridge.load() is None:
    sys.exit(f'FAIL: the Portfolio did not load: {pf_bridge.error()}')
from core import db, http  # noqa: E402
from steam import icons  # noqa: E402

fails = []
SID = '76561190000000001'
IMG = 'https://community.cloudflare.steamstatic.com/economy/image/'
WAX = 'https://images.waxpeer.com/i/'
WEBP = b'RIFF\x00\x00\x00\x00WEBPVP8 ' + b'\x00' * 100
PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 200


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


def key(u):
    return hashlib.sha1(u.encode()).hexdigest()


STEAMPIC = IMG + 'steamAWPpicture-0123456789_abc'
icons.remember([('AWP | Steam One', STEAMPIC), ('Held Case', WAX + '730-held-case.webp'),
                ('Not Held A', WAX + '730-not-held-a.webp'), ('Not Held B', WAX + '730-not-held-b.webp'),
                ('On Screen', WAX + '730-on-screen.webp'), ('Steam Not Held', IMG + 'steamNOTheld-0123456789_abc')])
conn = db.connect()
with conn:
    conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, created_at, updated_at) "
                 "VALUES (?, 'Held Case', 'Held Case', 5, 'draft', 1, 1)", (SID,))
conn.close()

print('pictures(names)')
started = []
real_want = icons.want
icons.want = lambda names: started.extend(names)
p = icons.pictures(['AWP | Steam One', 'Not Held A', 'Unknown Item', 'AWP | Steam One'])
chk("Steam's picture: Steam's address (the page adds its size)", p['AWP | Steam One'] == STEAMPIC, p)
chk('a Waxpeer picture with no copy yet: nothing shown', p['Not Held A'] is None, p)
chk('... and it is asked for in the background', started == ['Not Held A'], started)
chk('an item with no picture known: nothing, and nothing asked', p['Unknown Item'] is None and 'Unknown Item' not in started)
chk('the bridge (/api/pictures) leaves out what has nothing to show',
    pf_bridge.pictures(['AWP | Steam One', 'Unknown Item']) == {'AWP | Steam One': STEAMPIC})
icons.want = real_want

print('the background fill')
t = http.ScriptedTransport()
for n in ('held-case', 'not-held-a', 'not-held-b', 'on-screen'):
    t.add('GET', f'{WAX}730-{n}.webp', 200, WEBP, headers={'Content-Type': 'image/webp'})
http.set_transport(t)
try:
    got = icons.cache_tick(limit=1, fill=True)
    first = [c[1] for c in t.calls]
    with icons._lock:
        icons._wanted[:] = ['On Screen']
    got2 = icons.cache_tick(limit=1, fill=True)
    second = [c[1] for c in t.calls][len(first):]
    got3 = icons.cache_tick(limit=50, fill=True)
finally:
    http.set_transport(None)
chk('held items first', first == [WAX + '730-held-case.webp'], first)
chk('a card on screen next, before the rest of the list', second == [WAX + '730-on-screen.webp'], second)
calls = [c[1] for c in t.calls]
chk('then every other picture known that can only be shown as a copy', {WAX + '730-not-held-a.webp',
                                                                          WAX + '730-not-held-b.webp'} <= set(calls), calls)
chk("Steam's pictures of items not held are not copied (shown from Steam)",
    not any('steamNOTheld' in c for c in calls), calls)
chk('nothing is left, and nothing was asked twice', got3['left'] == 0 and len(calls) == len(set(calls)), (got3, calls))
p = icons.pictures(['Not Held B'])     # kept: nothing asked in the background
chk('once kept, it is shown from the copy', p['Not Held B'] == 'icons/' + key(WAX + '730-not-held-b.webp'), p)
http.set_transport(http.ScriptedTransport())
try:
    again = icons.cache_tick(limit=50, fill=True)
finally:
    http.set_transport(None)
chk('the next run sends nothing', again['sent'] == 0, again)

print('fill() on its own thread')
gate = threading.Event()
real_tick = icons._cache_tick
icons._cache_tick = lambda limit, fill=False: (gate.wait(5), {'sent': 0, 'kept': 0, 'left': 0})[1]
t0 = time.time()
a = icons.fill()
b = icons.fill()
chk('it returns at once (the scheduler thread is not held)', a == {'started': True} and time.time() - t0 < 1, a)
time.sleep(0.2)
chk('a run still going is left to finish', b == {'started': False} or icons.fill() == {'started': False})
gate.set()
time.sleep(0.2)
icons._cache_tick = real_tick
chk('the scheduler runs fill every 10 minutes', 'icons.cache' in open(icons.__file__).read()
    and "scheduler.register('icons.cache', 600, fill)" in open(icons.__file__).read())

print("Steam's search answers")
import server  # noqa: E402
server.fetch_json_steam = lambda url: {'success': True, 'results': [
    {'hash_name': 'Fever Case', 'name': 'Fever Case', 'sell_price': 50, 'sell_listings': 9,
     'asset_description': {'icon_url': 'feverCASEicon-0123456789_abcdef'}}]}
server._steam_search({}, 10)
chk("Most Traded's search leaves Steam's own picture behind", icons.get('Fever Case') == IMG + 'feverCASEicon-0123456789_abcdef',
    icons.get('Fever Case'))
chk('a picture off Steam is not kept by the bridge', pf_bridge.remember_pictures([('X', 'https://evil.example/x.png')]) == 0)

print('the page')
src = open(os.path.join(ROOT, 'app', 'server.py'), encoding='utf-8').read()
chk('/api/pictures answers from the bridge', "elif path == '/api/pictures':" in src and 'pf_bridge.pictures(_names)' in src)
tl = open(os.path.join(ROOT, 'portfolio', 'portfolio', 'timeline.py'), encoding='utf-8').read()
chk('the Timeline sends what a page can show (never a Waxpeer address)',
    "return {k: icons.shown(v) for k, v in out.items()}" in tl)
html = open(os.path.join(ROOT, 'web', 'vendor', 'ui-new.html'), encoding='utf-8').read()
for label, snippet in (('Price Gaps (every pair)', '<td>${itemPic(x.name)}'), ('Price Gaps (Steam and Skinport)', '${itemPic(a.name)}<div class="arb-name"><strong>${a.name}</strong>\n'),
                       ('Underpriced', '<td class="arb-c-item">${itemPic(a.name)}'), ('Price History search', '${itemPic(it.name)}<span class="hs-name'),
                       ('Most Traded', '${itemPic(item.hashName)}<div class="ti-name"'), ('Gainers and losers', '${itemPic(item.hashName)}<div class="gl-name"'),
                       ('Volume', '<td>${itemPic(r.hashName)}'), ('Signals', '${itemPic(r.name)}<div class="pulse-item">'),
                       ("Home's movers", "pic: it => itemPic(it.market_hash_name, 'ipic-s')"), ("Home's digest", "${itemPic(p.name, 'ipic-s')}"),
                       ("Home's price cards", "${itemPic(it.hashName, 'ipic-xs')}")):
    chk(f'{label}: a picture on every row', snippet in html)
chk('one filler asks /api/pictures for every empty slot', "fetch('/api/pictures?names='" in html and 'new MutationObserver' in html)

print('\nPICTURES VERIFIED' if not fails else f'\n*** {len(fails)} FAILED ***')
sys.exit(1 if fails else 0)
