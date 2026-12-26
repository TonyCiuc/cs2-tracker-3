#!/usr/bin/env python3
"""Every item's Steam picture from the public CS2 item list (25 Oct 2026,
owner: "after 4 hours, I still see inconsistencies in pictures in the market
search": 85% of stickers and 77% of charms had no picture known).

On a throwaway Portfolio, no network (portfolio/steam/icons.py):
  * list_tick reads every file of the list and remembers its Steam pictures
    (a market name, else the name; never a picture off Steam's image servers);
  * Steam's picture replaces a Waxpeer one, never a Steam picture already known;
  * the page is then shown Steam's picture;
  * the next fetch sends each file's ETag, and an unchanged file costs nothing;
  * a file that fails leaves the week's mark unset (asked again in an hour),
    the others are still saved; within the week nothing is asked;
  * a busy database ends a copying run, not the copying (cache_tick).

    python -X utf8 tools/test_item_list.py
"""
import atexit
import os
import shutil
import sqlite3
import sys
import tempfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='itemlist-')
atexit.register(shutil.rmtree, TMP, True)


def _no_net(req, *a, **k):
    raise OSError('network blocked in test_item_list')


urllib.request.urlopen = _no_net
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets'),
                   'CS2T_SPEED_DIR': TMP, 'TRACK2P_FAKE_STEAM': '1'})
sys.path.insert(0, os.path.join(ROOT, 'app'))
import pf_bridge  # noqa: E402

if pf_bridge.load() is None:
    sys.exit(f'FAIL: the Portfolio did not load: {pf_bridge.error()}')
from core import db, http, ratelimit  # noqa: E402
from steam import icons  # noqa: E402

fails = []
IMG = 'https://community.cloudflare.steamstatic.com/economy/image/'
AKA = 'https://community.akamai.steamstatic.com/economy/image/'
WAX = 'https://images.waxpeer.com/i/730-'


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


icons._sleep = lambda s: None
ratelimit.register(icons.LIST_SOURCE, 1000, 1)    # the test doesn't wait a second between files
icons.remember([('Sticker | Old Steam', IMG + 'oldsteamHASH0000000000'),
                ('Charm | Was Waxpeer', WAX + 'charm.webp')], replace=True)

FILES = {
    'skins_not_grouped': [{'market_hash_name': 'AK-47 | Redline (Field-Tested)', 'image': AKA + 'redlineHASH000000000'},
                          {'market_hash_name': None, 'name': 'Name Only', 'image': AKA + 'nameonlyHASH00000000'}],
    'stickers': [{'market_hash_name': 'Sticker | Old Steam', 'image': AKA + 'newsteamHASH00000000'},
                 {'name': 'Sticker | Off Steam', 'image': 'https://cdn.steamstatic.com/apps/730/icons/econ/x.png'},
                 {'name': 'Sticker | Github', 'image': 'https://raw.githubusercontent.com/x/y.png'}],
    'keychains': [{'market_hash_name': 'Charm | Was Waxpeer', 'image': AKA + 'charmHASH00000000000'}],
}


def script(t, status_of=None, etag=True):
    for f in icons.LIST_FILES:
        st = (status_of or {}).get(f, 200)
        t.add('GET', icons.LIST_URL.format(f), st, FILES.get(f, []) if st == 200 else b'',
              headers={'ETag': f'"{f}-1"'} if etag and st == 200 else None)
    return t


print('the first fetch')
t = script(http.ScriptedTransport())
http.set_transport(t)
try:
    got = icons.list_tick(force=True)
finally:
    http.set_transport(None)
chk('every file of the list is asked once', sorted(c[1] for c in t.calls) == sorted(icons.LIST_URL.format(f) for f in icons.LIST_FILES),
    len(t.calls))
chk('read, with its Steam pictures counted', got['files'] == len(icons.LIST_FILES) and got['failed'] == [] and got['pictures'] == 4, got)
p = icons.lookup(['AK-47 | Redline (Field-Tested)', 'Name Only', 'Sticker | Old Steam', 'Charm | Was Waxpeer',
                  'Sticker | Off Steam', 'Sticker | Github'])
chk("a new item takes Steam's picture, on the address the pages use", p.get('AK-47 | Redline (Field-Tested)') == IMG + 'redlineHASH000000000', p)
chk('an item with no market name goes by its name', p.get('Name Only') == IMG + 'nameonlyHASH00000000', p)
chk("Steam's picture replaces a Waxpeer one", p.get('Charm | Was Waxpeer') == IMG + 'charmHASH00000000000', p)
chk('a Steam picture already known stays', p.get('Sticker | Old Steam') == IMG + 'oldsteamHASH0000000000', p)
chk("a picture off Steam's image servers is not taken", 'Sticker | Off Steam' not in p and 'Sticker | Github' not in p, p)
shown = icons.pictures(['Charm | Was Waxpeer'])
chk("the page is shown Steam's picture", shown == {'Charm | Was Waxpeer': IMG + 'charmHASH00000000000'}, shown)
chk("the week's mark is set", float(db.get_setting(icons.LIST_AT_KEY) or 0) > 0)

print('within the week')
t = http.ScriptedTransport()
http.set_transport(t)
try:
    got = icons.list_tick()
finally:
    http.set_transport(None)
chk('nothing is asked', t.calls == [] and got['files'] == 0, (t.calls, got))

print('a week later')
db.set_setting(icons.LIST_AT_KEY, 1)
t = http.ScriptedTransport()
for f in icons.LIST_FILES:
    t.add('GET', icons.LIST_URL.format(f), 304)
http.set_transport(t)
try:
    got = icons.list_tick()
finally:
    http.set_transport(None)
sent = {c[1]: c[2].get('If-None-Match') for c in t.calls}
chk("each file's ETag is sent", all(sent.get(icons.LIST_URL.format(f)) == f'"{f}-1"' for f in icons.LIST_FILES), sent)
chk('an unchanged file costs nothing', got['unchanged'] == len(icons.LIST_FILES) and got['pictures'] == 0, got)

print('a file that fails')
db.set_setting(icons.LIST_AT_KEY, 1)
db.set_setting(icons.LIST_ETAGS_KEY, '{}')
FILES['crates'] = [{'market_hash_name': 'Fever Case', 'image': AKA + 'feverHASH00000000000'}]
t = script(http.ScriptedTransport(), {'stickers': 503})
http.set_transport(t)
try:
    got = icons.list_tick()
finally:
    http.set_transport(None)
chk('it is named, the others are read', got['failed'] == ['stickers'] and got['files'] == len(icons.LIST_FILES) - 1, got)
chk('their pictures are saved', icons.get('Fever Case') == IMG + 'feverHASH00000000000')
chk("the week's mark stays unset (asked again in an hour)", float(db.get_setting(icons.LIST_AT_KEY) or 0) == 1)

print('saved in short writes')
icons.LIST_CHUNK, writes, real = 2, [], db.connect


class Counted:
    def __init__(self, c):
        self.c = c

    def __enter__(self):
        return self.c.__enter__()

    def __exit__(self, *a):
        writes.append(1)
        return self.c.__exit__(*a)

    def __getattr__(self, k):
        return getattr(self.c, k)


db.connect = lambda: Counted(real())
try:
    icons.remember_steam([(f'Item {i}', IMG + f'item{i}HASH0000000000') for i in range(5)])
finally:
    db.connect = real
chk('5 pictures, 2 a write: 3 writes', len(writes) == 3, len(writes))

print('a busy database ends a copying run, not the copying')
real_tick = icons._cache_tick


def busy(*a, **k):
    raise sqlite3.OperationalError('database is locked')


icons._cache_tick = busy
try:
    got = icons.cache_tick(limit=5, fill=True)
finally:
    icons._cache_tick = real_tick
chk('the run returns, saying why', got.get('error') == 'OperationalError', got)
chk('the next run can start', not icons._tick_lock.locked())
chk('the job is registered', any(n == 'icons.list' for n, _, _ in __import__('core.scheduler', fromlist=['JOBS']).JOBS))

if fails:
    sys.exit(f'FAIL: {len(fails)} check(s): {fails}')
print('ITEM LIST VERIFIED')
