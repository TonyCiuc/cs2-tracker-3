#!/usr/bin/env python3
"""The whole market of a name-batched marketplace (portfolio/item_reads.snapshot_tick).

  * walks every item name any marketplace answered for, a few batches a tick;
  * remembers where it stopped and starts over at the end;
  * only with a key; a refused request is retried with the same names;
  * an unchanged price is skipped unless you hold or watch the item.

    python -X utf8 tools/test_snapshot.py
"""
import atexit
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='snapshot-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ['TRACK2P_DATA'] = TMP
os.environ['CS2T_SECRETS_DIR'] = os.path.join(TMP, 'secrets')
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import clock, db  # noqa: E402
from marketplaces import client, keys, markets  # noqa: E402
from portfolio import item_reads, pricing  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
now = int(clock.now())
names = [f'Item {i:03d}' for i in range(250)]
conn = db.connect()
with conn:
    conn.executemany("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity, "
                     "volume) VALUES (?, 'waxpeer', 'ask', NULL, ?, 1, 'USD', 1, NULL)", [(n, now) for n in names])
    conn.execute("INSERT INTO holdings (steamid, market_hash_name, quantity, created_at, updated_at) "
                 "VALUES ('1', 'Item 000', 1, 1, 1)")
conn.close()
calls, mode = [], {'ok': True}


def fake_fetch(source, cap, **kw):
    calls.append((source, list(kw.get('items') or [])))
    if not mode['ok']:
        return {'ok': False, 'status': 429, 'code': 'rate_limited', 'message': 'slow down', 'points': []}
    return {'ok': True, 'status': 200, 'code': None, 'message': '',
            'points': [{'market_hash_name': n, 'kind': 'ask', 'window': None, 'price': 2.0, 'currency': 'USD',
                        'quantity': 3, 'volume': None} for n in kw['items']]}


client.fetch = fake_fetch
print('no key')
chk('nothing is asked without a DMarket key', item_reads.snapshot_tick() == {} and not calls)
keys.get = lambda mid: {'public_key': 'x', 'secret_key': 'y'} if mid == 'dmarket' else None
keys.status = lambda mid: {'saved': mid == 'dmarket'}       # its key saved: DMarket is shown and ticked
markets.invalidate()
pricing.price_sources = lambda: [{'id': 'dmarket', 'state': 'ready'}]

print('unticked (1 Nov 2026: not tracked)')
markets.set_selected(['skinport'])
chk('an unticked DMarket is not walked', item_reads.snapshot_tick(per_tick=2) == {} and not calls, calls[:1])
markets.set_selected(['skinport', 'dmarket'])

print('walking the market')
r = item_reads.snapshot_tick(per_tick=2)['dmarket']
chk('two batches of 100 a tick', len(calls) == 2 and [len(c[1]) for c in calls] == [100, 100], [len(c[1]) for c in calls])
chk('every answered item stored', r['stored'] == 200, r)
r = item_reads.snapshot_tick(per_tick=2)['dmarket']
chk('the next tick carries on, and the end starts over', calls[2][1][0] == 'Item 200' and r['after'] == '', r)
item_reads.snapshot_tick(per_tick=1)
chk('then from the top again', calls[3][1][0] == 'Item 000', calls[3][1][:1])
conn = db.connect()
n0 = conn.execute("SELECT COUNT(*) FROM price_points WHERE source='dmarket' AND market_hash_name='Item 000'").fetchone()[0]
n1 = conn.execute("SELECT COUNT(*) FROM price_points WHERE source='dmarket' AND market_hash_name='Item 001'").fetchone()[0]
conn.close()
chk('a held item keeps every read; an unchanged one is skipped', n0 == 2 and n1 == 1, (n0, n1))

print('refused')
mode['ok'] = False
before, sent = db.get_setting(item_reads.SNAP_CURSOR % 'dmarket'), len(calls)
item_reads.snapshot_tick(per_tick=2)
chk('stops at the first refusal', len(calls) == sent + 1, len(calls) - sent)
chk('and keeps its place', db.get_setting(item_reads.SNAP_CURSOR % 'dmarket') == before)

print('\nSNAPSHOT VERIFIED' if not fails else f'\n*** {len(fails)} FAILED ***')
sys.exit(1 if fails else 0)
