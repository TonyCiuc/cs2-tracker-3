#!/usr/bin/env python3
"""A price far above every other marketplace is held back (13 Dec 2026, owner: one CSFloat
listing of GBP 986 on a GBP 149 item, a GBP 190 charm worth 0.50, were counted in full).

    python -X utf8 tools/test_price_far.py
"""
import atexit
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='far-')
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import db  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
import app as pfapp  # noqa: E402,F401
from portfolio import pricing  # noqa: E402

NOW = int(time.time())


def put(name, source, price, ago_h=1):
    conn = db.connect()
    with conn:
        conn.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                     "VALUES (?, ?, 'ask', NULL, ?, ?, 'GBP', 3)", (name, source, NOW - ago_h * 3600, price))
    conn.close()


def val(name, source='csfloat'):
    return pricing.value_of([name], source)[name]


put('Far Charm', 'csfloat', 190.0)                 # far above both others
put('Far Charm', 'skinport', 0.5)
put('Far Charm', 'waxpeer', 0.6)
v = val('Far Charm')
chk('a read 300 times the others is held at their median', abs(v['price'] - 0.55) < 1e-6 and v.get('held'), v['price'])
chk('and says why', (v['held'] or {}).get('why') == 'others' and 'held back' in v['basis'])

put('Lone Glock', 'csfloat', 986.0)                # first-ever read, one other marketplace, a day stale
put('Lone Glock', 'waxpeer', 148.0, ago_h=200)
v = val('Lone Glock')
chk('a first-ever read against one old other price is held', abs(v['price'] - 148.0) < 1e-6, v['price'])

put('Real Knife', 'csfloat', 300.0)                # 2x: a real gap between marketplaces stays
put('Real Knife', 'skinport', 150.0)
chk('a 2x gap is kept', val('Real Knife')['price'] == 300.0)

put('Cheap Sticker', 'csfloat', 0.50)              # 5x but under GBP 5 apart: kept
put('Cheap Sticker', 'skinport', 0.10)
chk('a small-money gap is kept', val('Cheap Sticker')['price'] == 0.50)

put('Only Here', 'csfloat', 500.0)                 # nobody else has it: nothing to judge by
chk('no other marketplace: kept', val('Only Here')['price'] == 500.0)

put('Low One', 'csfloat', 1.0)                     # low side never held
put('Low One', 'skinport', 50.0)
chk('a low read is kept', val('Low One')['price'] == 1.0)

put('Ancient', 'csfloat', 400.0)
put('Ancient', 'skinport', 10.0, ago_h=24 * 60)    # 60 days old: not evidence
chk('another marketplace older than 30 days is ignored', val('Ancient')['price'] == 400.0)

print('\nFAILED: ' + ', '.join(fails) if fails else '\nALL OK')
sys.exit(1 if fails else 0)
