#!/usr/bin/env python3
"""The item window's small charts read only that item's days (25 Oct 2026:
they read every item's 90 days on each marketplace and kept one, 1 s of the
window's 1.5 s on the Pi).

On a throwaway Portfolio, no network (portfolio/price_history.py): a few
names are read by name, a long list in one pass, and both give exactly the
same series (ladder, one price a day, sale days with no volume skipped).

    python -X utf8 tools/test_item_sparks.py
"""
import atexit
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='sparks-')
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'app'))
import pf_bridge  # noqa: E402

if pf_bridge.load() is None:
    sys.exit(f'FAIL: the Portfolio did not load: {pf_bridge.error()}')
from core import clock, db  # noqa: E402
from portfolio import price_history as ph  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


today = ph.day_of(clock.now())
d1, d2 = ph.day_of(clock.now() - ph.DAY), ph.day_of(clock.now() - 2 * ph.DAY)
old = ph.day_of(clock.now() - 200 * ph.DAY)
rows = []
for n, base in (('Item A', 1.0), ('Item B', 5.0), ('Other', 9.0)):
    for day, k in ((d2, 0), (d1, 1), (today, 2), (old, 3)):
        rows.append((n, 'waxpeer', 'ask', '', day, base + k, 'GBP', None))
        rows.append((n, 'waxpeer', 'sale_agg', '7d', day, base + k + 0.5, 'GBP', 3 if k != 1 else 0))
conn = db.connect()
with conn:
    conn.executemany('INSERT INTO price_daily (market_hash_name, source, kind, win, day, open, close, min, max, median, '
                     'count, currency, volume, first_ts, last_ts) VALUES (?,?,?,?,?,0,?,0,0,0,1,?,?,0,0)',
                     [(n, s, k, w, d, c, cur, v) for n, s, k, w, d, c, cur, v in rows])
conn.close()

by_name = ph._spark_series('waxpeer', {'Item A', 'Item B'})
ph.SPARK_BY_NAME = 0
one_pass = ph._spark_series('waxpeer', {'Item A', 'Item B'})
ph.SPARK_BY_NAME = 50
chk('a few names, read by name, give the same series as one pass', by_name == one_pass, (by_name, one_pass))
chk('only the names asked for', set(by_name['series']) == {'Item A', 'Item B'}, set(by_name['series']))
chk('within the 90 days, oldest first, one price a day', [d for d, _ in by_name['series']['Item A']] == [d2, d1, today])
chk('the ladder: the 7-day sale median where it had sales, else the ask',
    [p for _, p in by_name['series']['Item A']] == [1.5, 2.0, 3.5], by_name['series']['Item A'])
sp = ph.item_sparks('Item B', ['waxpeer', 'skinport'])
chk('the item window: one series per marketplace that has days', list(sp['series']) == ['waxpeer']
    and sp['series']['waxpeer'] == by_name['series']['Item B'], sp)

if fails:
    sys.exit(f'FAIL: {len(fails)} check(s): {fails}')
print('ITEM SPARKS VERIFIED')
