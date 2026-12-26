#!/usr/bin/env python3
"""Phase 5: cross-market maths in the tracker and the load hardening.

  * 'confirmed': two or more marketplaces (Steam included or not) moved the
    same way by 5% or more;
  * liquidity on Steam's and Skinport's sales together, Steam's kept beside it;
  * shared_result: built once per lifetime, one rebuild at a time (in the
    background: an expired answer is given at once), the
    previous answer served meanwhile;
  * coalesce.together: identical requests arriving together are built once.

    python -X utf8 tools/test_cross_market.py
"""
import atexit
import os
import shutil
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['TRACK2P_DATA'] = tempfile.mkdtemp(prefix='crossmkt-')
atexit.register(shutil.rmtree, os.environ['TRACK2P_DATA'], True)   # /tmp is RAM on the Pi
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))
sys.path.insert(0, os.path.join(ROOT, 'app'))

import server  # noqa: E402
from core import coalesce  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


print('confirmed moves')
server._skinport_shown = lambda: False
moves = {}
server.pf_bridge.market_moves = lambda names: moves


def conf(name, steam=None):
    return server.cross_market_moves([name], {name: steam} if steam is not None else {})[name]['confirmed']


moves = {'A': [{'market': 'Waxpeer', 'change_pct': 6.0, 'days': 5}]}
chk('Steam +7% and Waxpeer +6%: confirmed', conf('A', 7.0))
chk('Steam -7% and Waxpeer +6%: not', not conf('A', -7.0))
chk('one marketplace alone: not', not conf('A'))
moves = {'B': [{'market': 'Waxpeer', 'change_pct': -8.0, 'days': 5}, {'market': 'DMarket', 'change_pct': -5.0, 'days': 5}]}
chk('two marketplaces without Steam: confirmed', conf('B'))
moves = {'C': [{'market': 'Waxpeer', 'change_pct': 4.9, 'days': 5}]}
chk('under 5%: not', not conf('C', 9.0))

print('liquidity on both markets')
server._skinport_shown = lambda: True
alone = server.liquidity_score(10, 200)
both = server.liquidity_all((10, 200), {'vol24': 30, 'listed': 50})
chk('both markets: faster than Steam alone', both['score'] > alone['score'], (alone['score'], both['score']))
chk("Steam's own kept beside it", both['steam'] == alone)
chk('says where the sales come from', 'Steam 10 + Skinport 30' in both['why'], both['why'])
chk('no Skinport row: Steam alone', server.liquidity_all((10, 200), None) == alone)
server._skinport_shown = lambda: False
chk('Skinport unticked: Steam alone', server.liquidity_all((10, 200), {'vol24': 30, 'listed': 50}) == alone)
chk('volume unknown: None', server.liquidity_all((None, 200), None) is None)

print('shared results')
built = []


def slow():
    built.append(1)
    time.sleep(0.3)
    return {'n': len(built)}


ts = [threading.Thread(target=lambda: server.shared_result('k', 60, slow)) for _ in range(8)]
[t.start() for t in ts]
[t.join() for t in ts]
chk('eight at once before any answer: built once', len(built) == 1, len(built))
chk('then served from memory', server.shared_result('k', 60, slow) == {'n': 1} and len(built) == 1)
server._SHARED['k']['at'] = 0                      # expired
t0 = time.time()
chk('expired: the last answer at once (26 Oct 2026: that request used to wait)',
    server.shared_result('k', 60, slow) == {'n': 1} and time.time() - t0 < 0.2)
time.sleep(0.05)
chk('while it rebuilds in the background, the others get the last answer too',
    server.shared_result('k', 60, slow) == {'n': 1} and len(built) == 2)
end = time.time() + 5
while server._SHARED['k']['lock'].locked() and time.time() < end:
    time.sleep(0.02)
chk('and the rebuild lands', server.shared_result('k', 60, slow) == {'n': 2} and len(built) == 2)
server._SHARED['k']['at'] = 0                      # expired again...
server.shared_result('k', 60, slow)                # ...a rebuild starts
server.shared_drop('k')                            # ...then the data under it changes
end = time.time() + 5
while server._SHARED['k']['lock'].locked() and time.time() < end:
    time.sleep(0.02)
chk('a rebuild that started before a change is not kept', server._SHARED['k']['val'] is None)
chk('the next request builds it afresh', server.shared_result('k', 60, slow) == {'n': 4} and len(built) == 4, len(built))

print('identical requests together')
calls = []


def page():
    calls.append(1)
    time.sleep(0.3)
    return ('page', len(calls))


res = []
ts = [threading.Thread(target=lambda: res.append(coalesce.together(('/api/x', ''), page))) for _ in range(6)]
[t.start() for t in ts]
[t.join() for t in ts]
chk('six identical requests: built once, all answered', len(calls) == 1 and len(res) == 6 and set(res) == {('page', 1)})
coalesce.together(('/api/x', ''), page)
chk('a later request builds afresh (nothing kept)', len(calls) == 2)


def boom():
    time.sleep(0.2)
    raise ValueError('bad')


errs = []


def call():
    try:
        coalesce.together(('/api/y', ''), boom)
    except ValueError as e:
        errs.append(str(e))


ts = [threading.Thread(target=call) for _ in range(3)]
[t.start() for t in ts]
[t.join() for t in ts]
chk('a failure reaches every waiter', errs == ['bad'] * 3, errs)

print('\nCROSS-MARKET VERIFIED' if not fails else f'\n*** {len(fails)} FAILED ***')
sys.exit(1 if fails else 0)
