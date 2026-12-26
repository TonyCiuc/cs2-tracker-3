#!/usr/bin/env python3
"""CSFloat prices reach the Portfolio (portfolio/item_reads.read_one).

CSFloat's docs show GET /api/v1/listings answering a bare array, but its
live API wraps the array as {"data": [...]}. The Portfolio read only the
bare array, so every CSFloat read on the Pi (about 360 a day) stored
nothing and CSFloat never priced a holding. This builds a throwaway
Portfolio DB, answers CSFloat from a script (no network) and checks:
  * a reply in the live shape gives the item its CSFloat price;
  * a reply in the documented bare-array shape still does.

    python -X utf8 tools/test_csfloat_prices.py
"""
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='csfloat-prices-')
os.environ['TRACK2P_DATA'] = TMP
os.environ['CS2T_SECRETS_DIR'] = os.path.join(TMP, 'secrets')
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import clock, db, http  # noqa: E402
from marketplaces import keys  # noqa: E402
from portfolio import item_reads, pricing  # noqa: E402

fails = []
NOW = [1_791_500_000.0]
clock.now = lambda: NOW[0]      # core/clock.py: the one place the time is read, so a test can move it


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


def listing(name, cents):
    """One buy-now listing as CSFloat answers it (fields from docs.csfloat.com)."""
    return {'id': '100000000000000001', 'type': 'buy_now', 'price': cents, 'state': 'listed',
            'item': {'asset_id': '30000000001', 'market_hash_name': name, 'float_value': 0.21}}


def read_with_reply(name, body):
    """One CSFloat read of `name`, CSFloat answering with `body`. Each read
    is 11 s after the last: CSFloat's own limit is one request per 10 s."""
    NOW[0] += 11
    t = http.ScriptedTransport().add('GET', 'https://csfloat.com/api/v1/listings', 200, json.dumps(body))
    http.set_transport(t)
    try:
        return item_reads.read_one('csfloat', 'prices', name)
    finally:
        http.set_transport(None)


db.init()
keys.save('csfloat', {'api_key': 'test-key-not-real'})

print('the live reply shape')
KNIFE = '★ Kukri Knife | Crimson Web (Minimal Wear)'
read_with_reply(KNIFE, {'data': [listing(KNIFE, 10129)]})
v = pricing.value_of([KNIFE], source='csfloat').get(KNIFE)
chk('a {"data": [...]} reply gives the item its CSFloat lowest ask',
    v is not None and v['price'] == 101.29 and v['currency'] == 'USD' and v['kind'] == 'ask', v)

print('the documented reply shape')
REDLINE = 'AK-47 | Redline (Field-Tested)'
read_with_reply(REDLINE, [listing(REDLINE, 1655)])
v = pricing.value_of([REDLINE], source='csfloat').get(REDLINE)
chk('a bare-array reply (as docs.csfloat.com shows) still gives the price',
    v is not None and v['price'] == 16.55 and v['currency'] == 'USD', v)

print('how many a tick (3 Nov 2026: 665 held items, a fixed 3 a tick read each every ~1.5 days)')
n = item_reads.per_tick(665, 43200)
chk('665 held items, every 12 h: enough a tick to read them all within 12 h', n * 6 * 12 >= 665, n)
chk('... and CSFloat at most 15 a tick (90 an hour of our own 360)', item_reads.per_tick(100000, 43200) == 15)
chk('a few held items: still at least 3', item_reads.per_tick(5, 43200) == 3)
import threading  # noqa: E402
gate, ran = threading.Event(), []
orig_tick = item_reads.tick
item_reads.tick = lambda *a, **k: (ran.append(1), gate.wait(5))
try:
    first = item_reads.job()
    second = item_reads.job()
    gate.set()
    for t in threading.enumerate():
        if t.name == 'prices.items':
            t.join(5)
    third = item_reads.job()
    for t in threading.enumerate():
        if t.name == 'prices.items':
            t.join(5)
finally:
    item_reads.tick = orig_tick
chk('the scheduler job returns at once and reads on its own thread', first == {'started': True}, first)
chk('a tick still running is not doubled', second == {'running': True} and len(ran) == 2, (second, ran))

print()
shutil.rmtree(TMP, ignore_errors=True)
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
