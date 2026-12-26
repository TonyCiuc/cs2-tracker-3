#!/usr/bin/env python3
"""Market Search's cards on screen are read again on CSFloat (one item a
request) when their price there is over an hour old (26 Oct 2026: a card
for an item you don't hold showed a CSFloat price weeks old).

On a throwaway Portfolio, no network (portfolio/item_reads.py), the read
itself (read_now: window, key, request log) replaced by a recorder:
  * only a ticked marketplace with its key, answering one item a request;
  * a price read or stored in the last hour is not queued; an older one is;
  * the newest cards first, each once; the queue is capped;
  * at most SCREEN_SHARE of the window an hour; the rest waits;
  * a card queued over SCREEN_KEEP_S ago is dropped;
  * an item asked in the last hour is not queued again;
  * a read turned away stays queued (front), unmarked, and is read on the
    next screen; the reader waits for the window first;
  * Market Search's on_screen queues them.

    python -X utf8 tools/test_screen_reads.py
"""
import atexit
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='screen-')
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'app'))
import pf_bridge  # noqa: E402

if pf_bridge.load() is None:
    sys.exit(f'FAIL: the Portfolio did not load: {pf_bridge.error()}')
from core import clock, db  # noqa: E402
from portfolio import item_reads as ir  # noqa: E402

fails = []
NOW = [1_791_500_000]
clock.now = lambda: NOW[0]


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


def settle():
    end = time.time() + 5
    while ir._screen['running'] and time.time() < end:
        time.sleep(0.01)


print('which marketplaces')
chk('none without a key (CSFloat needs one)', 'csfloat' not in ir._screen_sources(), ir._screen_sources())
real_sources = ir._screen_sources
ir._screen_sources = lambda: ['csfloat']

reads = []
ir.read_now = lambda src, name, cap_s=20: (reads.append((src, name)), {'ok': True, 'stored': 1})[1]
c = db.connect()
with c:
    c.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
              "VALUES ('Fresh Case', 'csfloat', 'ask', NULL, ?, 1.0, 'USD', 1)", (NOW[0] - 600,))
    c.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
              "VALUES ('Old Case', 'csfloat', 'ask', NULL, ?, 1.0, 'USD', 1)", (NOW[0] - 20 * 86400,))
c.close()

print('what is queued')
ir.SCREEN_SHARE = 1.0
q = ir.screen_queue(['Fresh Case', 'Old Case', 'Never Priced'])
settle()
chk('a price from the last hour is not queued; an old one and one never priced are', q == {'csfloat': 2}, q)
chk('... and both are read', sorted(n for _, n in reads) == ['Never Priced', 'Old Case'], reads)
reads.clear()
q = ir.screen_queue(['Old Case', 'Never Priced'])
settle()
chk('asked in the last hour: not queued again', q == {'csfloat': 0} and reads == [], (q, reads))

print('the hourly share')
NOW[0] += 2 * 3600
ir._screen['sent'].clear()
ir.SCREEN_SHARE = 2 / 360                 # CSFloat's window: 360 an hour -> 2
ir.screen_queue([f'Card {i}' for i in range(5)])
settle()
chk('at most the share an hour', len(reads) == 2, reads)
chk('the newest cards first', [n for _, n in reads] == ['Card 0', 'Card 1'], reads)
chk('the rest wait in the queue', [q[1] for q in ir._screen['queue']] == ['Card 2', 'Card 3', 'Card 4'])
NOW[0] += ir.SCREEN_KEEP_S + 1
ir._screen['sent'].clear()
ir.screen_queue([])
settle()
chk('queued over SCREEN_KEEP_S ago: dropped (you moved on)', ir._screen['queue'] == [] and len(reads) == 2, ir._screen['queue'])

print('a read turned away (the window busy)')
NOW[0] += 2 * 3600
ir._screen['sent'].clear()
ir._screen['asked'].clear()
ir._screen['queue'].clear()
ir.SCREEN_SHARE = 1.0
answers = [{'ok': False, 'code': 'waiting', 'message': 'CSFloat: wait 4 s'}, {'ok': True, 'stored': 1}]
ir.read_now = lambda src, name, cap_s=20: (reads.append((src, name)), answers.pop(0) if answers else {'ok': True})[1]
reads.clear()
ir.screen_queue(['Busy Case'])
settle()
chk('it stays queued, not marked asked', [q[1] for q in ir._screen['queue']] == ['Busy Case']
    and ('csfloat', 'Busy Case') not in ir._screen['asked'], (ir._screen['queue'], ir._screen['asked']))
chk("... and doesn't count against the hour", ir._screen['sent'].get('csfloat') == [])
ir.screen_queue(['Busy Case'])
settle()
chk('the next screen reads it', reads == [('csfloat', 'Busy Case'), ('csfloat', 'Busy Case')]
    and ('csfloat', 'Busy Case') in ir._screen['asked'] and ir._screen['queue'] == [], reads)
from core import ratelimit  # noqa: E402
waits, real_admit, tries = [], ratelimit.admit, [2]
ratelimit.admit = lambda src, now=None: ('busy' if tries.__setitem__(0, tries[0] - 1) or tries[0] >= 0 else None)
ir._sleep = lambda s: waits.append(s)
ir.screen_queue(['Window Case'])
settle()
ratelimit.admit = real_admit
chk("it waits for the marketplace's window before reading", len(waits) == 2 and reads[-1] == ('csfloat', 'Window Case'), waits)

print('the queue')
ir.SCREEN_SHARE = 0.0
ir.screen_queue([f'Many {i}' for i in range(ir.SCREEN_QUEUE + 25)])
chk(f'capped at {ir.SCREEN_QUEUE}', len(ir._screen['queue']) == ir.SCREEN_QUEUE, len(ir._screen['queue']))
ir.screen_queue(['Many 3', 'Newest'])
chk('a new card goes first, one already queued is not added twice',
    ir._screen['queue'][0][1] == 'Newest' and sum(1 for x in ir._screen['queue'] if x[1] == 'Many 3') == 1)

print("Market Search's cards on screen")
got = []
real = ir.screen_queue
ir.screen_queue = lambda names, now=None: got.append(list(names)) or {}
ir.on_screen(['B Item', 'A Item'])
ir.screen_queue = real
chk('on_screen queues them', got == [['A Item', 'B Item']], got)
ir._screen_sources = real_sources

if fails:
    sys.exit(f'FAIL: {len(fails)} check(s): {fails}')
print('SCREEN READS VERIFIED')
