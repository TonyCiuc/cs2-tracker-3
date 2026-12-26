#!/usr/bin/env python3
"""Warm answers: a page never waits for a kept answer to be worked out again
(25 Oct 2026; the live Home's first load took 15.4 s, the markets strip 7.6 s).

core/warm.py, and the two users of the rule (portfolio/flags.py,
portfolio/market_strip.py), on a throwaway Portfolio, no network:
  * no answer kept: worked out now; kept and fresh: given as it is;
  * kept but old: given at once, and worked out again in the background,
    one rebuild at a time;
  * a change (drop): the next read works it out before answering, and a
    rebuild that started before the change is not kept;
  * a rebuild that fails keeps the answer;
  * flags: the first read after a start or a change scans before answering;
    an old scan is redone in the background while the page reads at once;
    a change made during a scan leaves the next read to scan again;
  * both are kept warm by a background job every 5 minutes.

    python -X utf8 tools/test_warm.py
"""
import atexit
import os
import shutil
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='warm-')
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'app'))
import pf_bridge  # noqa: E402

if pf_bridge.load() is None:
    sys.exit(f'FAIL: the Portfolio did not load: {pf_bridge.error()}')
from core import scheduler, warm  # noqa: E402
from portfolio import flags, market_strip  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


def settle(cond, s=5):
    end = time.time() + s
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


print('core/warm')
calls = []


def build(v):
    def b():
        calls.append(v)
        return v
    return b


chk('nothing kept: worked out now', warm.answer(('t', 1), build('a'), 60) == 'a' and calls == ['a'])
chk('kept and fresh: given as it is, nothing worked out', warm.answer(('t', 1), build('b'), 60) == 'a' and calls == ['a'])
gate, slow = threading.Event(), []


def slow_build():
    gate.wait(5)
    slow.append(1)
    return 'c'


t0 = time.time()
got = warm.answer(('t', 1), slow_build, 0)
chk('kept but old: given at once', got == 'a' and time.time() - t0 < 1, (got, time.time() - t0))
chk('... one rebuild at a time', warm.answer(('t', 1), slow_build, 0) == 'a' and len(warm._building) == 1)
gate.set()
chk('... and the next read has the new answer', settle(lambda: not warm._building) and warm.answer(('t', 1), build('x'), 60) == 'c'
    and slow == [1])

gate.clear()
warm.answer(('t', 1), slow_build, 0)          # a rebuild starts...
warm.drop('t')                                # ...then a change
gate.set()
settle(lambda: not warm._building)
calls.clear()
chk('a change: the next read works it out before answering', warm.answer(('t', 1), build('d'), 60) == 'd' and calls == ['d'])
chk('... a rebuild that started before the change was not kept', warm._kept[('t', 1)][2] == 'd')
warm.drop('other')
chk('a change to another kind of answer leaves this one', warm.answer(('t', 1), build('e'), 60) == 'd')


def broken():
    raise RuntimeError('boom')


warm.answer(('t', 1), broken, 0)
settle(lambda: not warm._building)
chk('a rebuild that fails keeps the answer', warm.answer(('t', 1), build('f'), 60) == 'd')

print('flags')
scans, real_scan = [], flags._scan
fgate = threading.Event()
fgate.set()


def counted():
    fgate.wait(5)
    scans.append(1)
    return real_scan()


flags._scan = counted
flags.stale()
flags.scanned()
chk('the first read after a change scans before answering', scans == [1] and flags._scanned_at[0] > 0)
flags.scanned()
chk('a fresh scan is used as it is', scans == [1])
flags._scanned_at[0] = time.time() - flags.SCAN_EVERY_S - 1
fgate.clear()
t0 = time.time()
flags.scanned()
chk('an old scan: the page reads at once', time.time() - t0 < 1 and scans == [1])
chk('... and it is scanned again in the background', settle(lambda: flags._scan_lock._is_owned() is False and any(
    t.name == 'flags.scan' for t in threading.enumerate())))
flags.stale()                                 # a change while that scan runs
fgate.set()
settle(lambda: len(scans) == 2 and not any(t.name == 'flags.scan' for t in threading.enumerate()))
chk('a change during a scan: the next read scans again', flags._scanned_at[0] == 0.0, flags._scanned_at[0])
flags.scanned()
chk('... and it does, before answering', len(scans) == 3 and flags._scanned_at[0] > 0, len(scans))
print('right after a start (the warm-up)')
flags._scanned_at[0] = 0.0                    # as after a start
fgate.clear()
scans.clear()
w = threading.Thread(target=flags.warm_up)
w.start()
settle(lambda: flags._scanned_at[0] == 1.0)
t0 = time.time()
flags.scanned()
chk('while it scans, a page reads the stored flags at once', time.time() - t0 < 1 and scans == [], time.time() - t0)
fgate.set()
w.join(5)
chk('... and the scan lands', scans == [1] and flags._scanned_at[0] > 1)
import pf_bridge as _pfb  # noqa: E402
chk('the merged app starts the warm-up with the app', callable(getattr(_pfb, '_warm_up', None))
    and "name='pf.warm-up'" in open(_pfb.__file__).read())
flags._scan = real_scan

print('the markets strip')
v1 = market_strip.holdings_view()
chk('worked out once, then kept', ('strip', None) in warm._kept and market_strip.holdings_view() is v1)
market_strip.stale()
chk('a change you make drops it', ('strip', None) not in warm._kept)

print('the Inventory\'s prices by name')
a1 = market_strip.names(['AK-47 | Redline (Field-Tested)', 'Revolution Case'])
chk('kept for the same list of names, in any order',
    market_strip.names(['Revolution Case', 'AK-47 | Redline (Field-Tested)']) is a1)
chk('another list is worked out on its own', market_strip.names(['Revolution Case']) is not a1)
market_strip.stale()
chk('a change you make drops them', market_strip.names(['AK-47 | Redline (Field-Tested)', 'Revolution Case']) is not a1)

print('a request that changes nothing keeps them')
import json  # noqa: E402
import app as pfapp  # noqa: E402


def post(path, body):
    st, _, out = pfapp.dispatch('POST', path, json.dumps(body).encode(), {'Content-Type': 'application/json'})
    return st


market_strip.holdings_view()
flags.scan()
chk('the Inventory asking prices by name (a read sent as a POST)', post('/api/market_strip/names', {'names': ['x']}) == 200
    and ('strip', None) in warm._kept and flags._scanned_at[0] > 0)
chk('a pop-up marked seen', post('/api/alerts/seen', {'all': True}) == 200
    and ('strip', None) in warm._kept and flags._scanned_at[0] > 0)
post('/api/markets/primary', {'id': 'skinport'})
chk('a real change (a primary picked) drops them', ('strip', None) not in warm._kept and flags._scanned_at[0] == 0.0)

print('the item window finds its holding by id')
from portfolio import holding_prices, holdings  # noqa: E402
from core import db  # noqa: E402
c = db.connect()
with c:
    for i, (name, q) in enumerate((('AK-47 | Redline (Field-Tested)', 2), ('Revolution Case', 5), ('Gone Case', 0))):
        c.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, buy_price, buy_currency, "
                  "cost_state, created_at, updated_at) VALUES (?,?,?,?,'draft',?,'GBP','set',1,1)",
                  ('76561190000000001', name, name, q, 1.5 + i))
c.close()
everyone = holdings.list_holdings(None, include_empty=True)
chk('the same holding as picking it from the whole list (an empty one too)',
    len(everyone) == 3 and all(holding_prices.find(h['id']) == h for h in everyone), len(everyone))
chk('an unknown id: none', holding_prices.find(10 ** 9) is None)

print('kept warm')
jobs = {n: (every, fn) for n, every, fn in scheduler.JOBS}
chk('flags: every 5 minutes, in the background', jobs.get('flags.warm') == (300, flags.scan_soon), jobs.get('flags.warm'))
chk('markets strip: every 5 minutes', jobs.get('strip.warm', (None,))[0] == 300)

if fails:
    sys.exit(f'FAIL: {len(fails)} check(s): {fails}')
print('WARM ANSWERS VERIFIED')
