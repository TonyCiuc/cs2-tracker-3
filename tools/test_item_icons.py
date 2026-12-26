#!/usr/bin/env python3
"""A picture for every item, by name (portfolio/steam/icons.py; the
pictures phase, ported from Portfolio 1.5.0).

Pictures came only from an item's own inventory read, so 300 of the 418
holdings (the 5 Aug workbook's) had none. Every value here is fake.

    python -X utf8 tools/test_item_icons.py
"""
import atexit
import os
import shutil
import sqlite3
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='item-icons-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import config, db  # noqa: E402

fails = []
SID = '76561190000000001'
IMG = 'https://community.cloudflare.steamstatic.com/economy/image/'


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


print('the database update')
# The Pi's database already has item_icons, made by the 1.5.0 build on 5 Oct.
os.makedirs(TMP, exist_ok=True)
c = sqlite3.connect(config.db_path())
c.execute('CREATE TABLE item_icons (market_hash_name TEXT PRIMARY KEY, icon TEXT NOT NULL, seen_at INTEGER NOT NULL)')
c.execute("INSERT INTO item_icons VALUES ('Kept From 5 Oct', ?, 1)", (IMG + 'kept',))
c.commit()
c.close()
db.init()
from steam import icons  # noqa: E402
chk('a picture remembered by the 1.5.0 build is kept', icons.get('Kept From 5 Oct') == IMG + 'kept')
conn = db.connect()
with conn:
    conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, icon, quantity, status, created_at, updated_at) "
                 "VALUES (?, 'Old One', 'Old One', ?, 1, 'draft', 1, 1)", (SID, IMG + 'old'))
    conn.execute('DROP TABLE item_icons')
    conn.execute('DELETE FROM schema_version WHERE version=24')     # the pictures migration
conn.close()
db.init()
chk('on a database without the table it is made, with the pictures holdings already have',
    icons.lookup(['Old One']) == {'Old One': IMG + 'old'}, icons.lookup(['Old One']))

print('remembering')
page = {'assets': {'730': {'2': {'111': {'market_hash_name': 'AWP | Old Sale', 'icon_url': 'abc123'}}}}}
chk("a Market history page's pictures are remembered by name", icons.harvest(page) == 1
    and icons.get('AWP | Old Sale') == IMG + 'abc123')
icons.harvest({'descriptions': [{'name': 'Opened Case', 'market_hash_name': 'Opened Case', 'icon_url': 'case1'}]})
chk('lookup gives the names it knows', icons.lookup(['Opened Case', 'Never Seen']) == {'Opened Case': IMG + 'case1'})
chk('a bad reply never breaks a read',
    icons.harvest(None) == 0 and icons.harvest('nonsense') == 0 and icons.harvest({'icon_url': 'x'}) == 0)

print('the Portfolio list')
from portfolio import holdings  # noqa: E402
conn = db.connect()
with conn:     # a workbook holding: no inventory read ever gave it a picture
    conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, created_at, updated_at) "
                 "VALUES (?, 'Revolution Case', 'Revolution Case', 534, 'draft', 1, 1)", (SID,))
    hid = conn.execute("SELECT id FROM holdings WHERE market_hash_name='Revolution Case'").fetchone()[0]
    conn.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, in_storage, first_seen_at, "
                 "last_seen_at, origin) VALUES (?, 'wb0805:1:1', ?, 0, 1, 1, 1, 'workbook')", (SID, hid))
    conn.execute("UPDATE holdings SET quantity=1 WHERE id=?", (hid,))
conn.close()
icons.remember([('Revolution Case', IMG + 'revolution')])
rows = {h['market_hash_name']: h for h in holdings.list_holdings()}
chk('a holding with no picture of its own shows the remembered one',
    rows['Revolution Case']['icon'] == IMG + 'revolution', rows['Revolution Case']['icon'])
chk('a holding with its own picture keeps it', rows['Old One']['icon'] == IMG + 'old', rows['Old One']['icon'])
holdings.apply_inventory(SID, [{'asset_id': '9', 'market_hash_name': 'AK | Sold', 'name': 'AK | Sold',
                                'type': 'Rifle', 'icon': IMG + 'ak'}], complete=True)
holdings.apply_inventory(SID, [], complete=True)                 # sold: no longer in the inventory
chk('an inventory read remembers its pictures, kept after the item is gone', icons.get('AK | Sold') == IMG + 'ak')

print("Waxpeer's price list")
import json  # noqa: E402
from core import http  # noqa: E402
from portfolio import pricing  # noqa: E402
WAX = {'success': True, 'items': [
    # a Steam picture with a size suffix: kept by its base address (real hashes are long)
    {'name': 'Kilowatt Case', 'count': 2210, 'min': 510,
     'img': 'https://community.cloudflare.steamstatic.com/economy/image/kiloCASE-0123456789_abcdef/360fx360f'},
    # a name whose picture the app already knows from Steam: not replaced
    {'name': 'Old One', 'count': 3, 'min': 900, 'img': IMG + 'fromWAXPEER-0123456789_abc'},
    # a picture on an unknown server: not used
    {'name': 'AK-47 | Odd (Field-Tested)', 'count': 1, 'min': 1000, 'img': 'https://example.invalid/ak.png'},
    # Waxpeer's own image server (98% of its list, seen 9 Oct): remembered for a copy on the Pi
    {'name': 'Fracture Case', 'count': 900, 'min': 300, 'img': 'https://images.waxpeer.com/i/730-fracture-case.webp'},
    # Steam's picture by class number (the other 2%)
    {'name': 'Huntsman Class', 'count': 1, 'min': 99000,
     'img': 'https://steamcommunity-a.akamaihd.net/economy/image/class/730/7993049672'},
    # Steam's other image hosts are the same pictures
    {'name': 'Sticker | Far Host', 'count': 7, 'min': 20,
     'img': 'https://steamcommunity-a.akamaihd.net/economy/image/farHOST-0123456789_abcdef'}]}
t = (http.ScriptedTransport()
     .add('GET', 'https://api.waxpeer.com/v1/prices', 200, json.dumps(WAX))
     .add('GET', 'https://api.frankfurter.dev/', 503, '{}'))
http.set_transport(t)
try:
    pricing.refresh('waxpeer')
finally:
    http.set_transport(None)
chk("an item's picture comes from Waxpeer's price list, by its base Steam address",
    icons.get('Kilowatt Case') == IMG + 'kiloCASE-0123456789_abcdef', icons.get('Kilowatt Case'))
chk("a picture Steam already gave is not replaced", icons.get('Old One') == IMG + 'old', icons.get('Old One'))
chk('a picture on an unknown server is not used', icons.get('AK-47 | Odd (Field-Tested)') is None)
chk("a picture on Waxpeer's image server is remembered (for a copy kept on the Pi)",
    icons.get('Fracture Case') == 'https://images.waxpeer.com/i/730-fracture-case.webp', icons.get('Fracture Case'))
chk("Steam's picture by class number is kept on Steam's usual address",
    icons.get('Huntsman Class') == IMG + 'class/730/7993049672', icons.get('Huntsman Class'))
chk("Steam's other image hosts are kept, on Steam's usual address", icons.get('Sticker | Far Host') == IMG + 'farHOST-0123456789_abcdef',
    icons.get('Sticker | Far Host'))

print('copies kept on the Pi')
import hashlib  # noqa: E402
import app as pfapp  # noqa: E402   (the Portfolio's router: GET /icons/... is answered here)
from core import budget  # noqa: E402
REV = IMG + 'revolutionCASE-0123456789_abcdef'
HTML = IMG + 'answersHTML-0123456789_abcdef'
icons.remember([('Revolution Case', REV)])                    # its real picture, by a realistic hash
WAXPIC = 'https://images.waxpeer.com/i/730-fracture-case.webp'
WEBP = b'RIFF\x00\x00\x00\x00WEBPVP8 ' + b'\x00' * 100
conn = db.connect()
with conn:     # a held item whose only picture is on Waxpeer's image server
    conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, created_at, updated_at) "
                 "VALUES (?, 'Fracture Case', 'Fracture Case', 76, 'draft', 1, 1)", (SID,))
conn.close()
before = {h['market_hash_name']: h for h in holdings.list_holdings()}
chk("before its copy exists, a Waxpeer picture is not shown (the browser never loads from Waxpeer)",
    before['Fracture Case']['icon'] is None, before['Fracture Case']['icon'])
conn = db.connect()
with conn:     # a held item whose picture address answers with a web page
    conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, icon, quantity, status, created_at, updated_at) "
                 "VALUES (?, 'Html One', 'Html One', ?, 1, 'draft', 1, 1)", (SID, HTML))
conn.close()
PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 200                  # the start of a PNG file
t = (http.ScriptedTransport()
     .add('GET', REV + '/192fx144f', 200, PNG, headers={'Content-Type': 'image/png'})
     .add('GET', HTML + '/192fx144f', 200, b'<html>not a picture</html>', headers={'Content-Type': 'text/html'})
     .add('GET', WAXPIC, 200, WEBP, headers={'Content-Type': 'image/webp'}))
http.set_transport(t)
try:
    got = icons.cache_tick()
finally:
    http.set_transport(None)
rows = {h['market_hash_name']: h for h in holdings.list_holdings()}
key = hashlib.sha1(REV.encode()).hexdigest()
chk("a held item's picture is downloaded once (twice the size the pages show) and the list points at the copy",
    rows['Revolution Case']['icon'] == f'icons/{key}', (got, rows['Revolution Case']['icon']))
st, hdrs, body = pfapp.dispatch('GET', f'/icons/{key}/96fx72f', b'', {})
chk('the app serves the copy, whatever size suffix the page adds',
    st == 200 and body == PNG and hdrs.get('Content-Type') == 'image/png', (st, hdrs))
chk('with a long browser cache', 'max-age=' in hdrs.get('Cache-Control', ''), hdrs.get('Cache-Control'))
wkey = hashlib.sha1(WAXPIC.encode()).hexdigest()
chk("a Waxpeer picture is downloaded as it is (no Steam size suffix) and the list points at the copy",
    rows['Fracture Case']['icon'] == f'icons/{wkey}' and any(c[1] == WAXPIC for c in t.calls), rows['Fracture Case']['icon'])
st, hdrs, body = pfapp.dispatch('GET', f'/icons/{wkey}/96fx72f', b'', {})
chk('and is served as a WEBP picture', st == 200 and hdrs.get('Content-Type') == 'image/webp', (st, hdrs))
chk('a reply that is not a picture is not kept: the list keeps the Steam address',
    rows['Html One']['icon'] == HTML, rows['Html One']['icon'])
chk("the downloads never count against the Steam allowance", (budget.status('steam') or {}).get('used') == 0,
    budget.status('steam'))
http.set_transport(http.ScriptedTransport())                  # any request now would fail the test
try:
    again = icons.cache_tick()
finally:
    http.set_transport(None)
chk('the next pass sends nothing: one copy is kept, and a failed picture waits a day', again.get('sent') == 0, again)
st, _, _ = pfapp.dispatch('GET', '/icons/../../portfolio.db', b'', {})
chk('nothing outside the pictures folder can be asked for', st == 404, st)

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
