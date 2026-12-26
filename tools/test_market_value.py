#!/usr/bin/env python3
"""Home's market card in pounds (owner, 2026-10-14: "94 out of what?").

market_value() prices one basket on each day: the liquid items (one variant,
30+ Skinport sales in 30 days, 90+ in 90), each counted as many times as it
sold in 30 days, at that day's sale price. Worked out by hand, "now" is
Wed 7 Jan 2026 12:00 UTC, so the window starts Thu 9 Oct 2025 (90 days):

  101 liquid items sold 30 times each: i000..i099, and "late", which has no
  price until 28 Nov (so it stays out: every reading prices the same 100).
  Also an item sold 5 times (not liquid) and one with two variants.

  20 Sep   9 everywhere (not read: the look-back starts 1 Oct)
   2 Oct  10 everywhere (before the window: read for the 8-day look-back)
   9 Oct  12, but i099 has no row: it keeps 10      -> 30 x (99 x 12 + 10) = 35,940
  28 Nov  12.5 everywhere                           -> 30 x 100 x 12.5    = 37,500
  31 Dec  the same as 28 Nov: not refreshed, left out
   1 Jan  15                                        -> 45,000
   5 Jan  only i000..i004 move, to 16 (5 of 101, under 10%): left out
   6 Jan  14, but i098 has no sale price: keeps 15 -> 30 x (99 x 14 + 15) = 42,030
   7 Jan  the same as 6 Jan (today, before the sales download): left out
  plus a seeded (approximate) row of 100 on 8 Dec, never counted.

  Compared with 6 Jan's 42,030: a day before -> 1 Jan (no reading on 5 Jan)
  -2,970 (-6.6%); 7 and 30 days -> 28 Nov +4,530 (+12.08%); 90 days -> no
  reading by 8 Oct, so the first, 9 Oct, +6,090 (+16.94%).

    python -X utf8 tools/test_market_value.py
"""
import atexit
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='market-value-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'app'))
import server  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


NOW = int(datetime(2026, 1, 7, 12, tzinfo=timezone.utc).timestamp())


def day(y, m, d):
    return int(datetime(y, m, d, tzinfo=timezone.utc).timestamp())


def database(liquid=100):
    c = sqlite3.connect(':memory:')
    c.row_factory = sqlite3.Row
    server._skinport.ensure_tables(c)
    c.execute('CREATE TABLE skinport_history (market_hash TEXT NOT NULL, ts INTEGER NOT NULL, ask REAL, median REAL, '
              'volume INTEGER, approx INTEGER DEFAULT 0, currency TEXT, PRIMARY KEY (market_hash, ts))')
    names = [f'i{k:03d}' for k in range(liquid)]
    sales = [(n, 30, 90, 1.0, 1.0, 1) for n in names + ['late']]
    sales += [('rare', 5, 90, 1.0, 1.0, 1), ('phases', 30, 90, 1.0, 1.0, 2)]
    c.executemany('INSERT INTO skinport_sales (market_hash, v30_volume, v90_volume, v30_median, v90_median, variants) '
                  'VALUES (?,?,?,?,?,?)', sales)

    def put(ts, prices, approx=0):
        c.executemany('INSERT OR REPLACE INTO skinport_history (market_hash, ts, ask, median, volume, approx, currency) '
                      'VALUES (?,?,?,?,?,?,?)', [(n, ts, p, p, 3, approx, 'GBP') for n, p in prices.items()])

    every = names + ['rare', 'phases']
    put(day(2025, 9, 20), {n: 9 for n in every})
    put(day(2025, 10, 2), {n: 10 for n in every})
    put(day(2025, 10, 9), {n: 12 for n in every if n != 'i099'})
    put(day(2025, 11, 28), {n: 12.5 for n in every + ['late']})
    put(day(2025, 12, 8), {n: 100 for n in every + ['late']}, approx=1)
    put(day(2025, 12, 31), {n: 12.5 for n in every + ['late']})
    put(day(2026, 1, 1), {n: 15 for n in every + ['late']})
    put(day(2026, 1, 5), {n: 16 if n in names[:5] else 15 for n in every + ['late']})
    put(day(2026, 1, 6), {n: 14 for n in every + ['late']})
    c.execute("UPDATE skinport_history SET median=NULL WHERE market_hash='i098' AND ts=?", (day(2026, 1, 6),))
    put(day(2026, 1, 7), {n: 14 for n in every + ['late'] if n != 'i098'})
    c.commit()
    return c


print('the basket, priced on each day')
r = server.market_value(database(), NOW)
chk('readings: 9 Oct, 28 Nov, 1 Jan, 6 Jan (31 Dec, 5 Jan and today repeat the day before)',
    [(p['day'], p['value']) for p in r['series']]
    == [('2025-10-09', 35940), ('2025-11-28', 37500), ('2026-01-01', 45000), ('2026-01-06', 42030)],
    [(p['day'], p['value']) for p in r['series']])
chk('100 items, 3,000 sales: "late", the 5-sale item and the two-variant item are out',
    (r['items'], r['sales']) == (100, 3000), (r['items'], r['sales']))
chk('in pounds', r['currency'] == 'GBP', r['currency'])
chk('highest 1 Jan (now -6.6%), lowest 9 Oct (now +16.94%)',
    (r['high'], r['low']) == ({'day': '2026-01-01', 'value': 45000, 'change': -2970, 'pct': -6.6},
                              {'day': '2025-10-09', 'value': 35940, 'change': 6090, 'pct': 16.94}),
    (r['high'], r['low']))

print('compared with now')
want = [{'days': 1, 'day': '2026-01-01', 'value': 45000, 'first': False, 'change': -2970, 'pct': -6.6},
        {'days': 7, 'day': '2025-11-28', 'value': 37500, 'first': False, 'change': 4530, 'pct': 12.08},
        {'days': 30, 'day': '2025-11-28', 'value': 37500, 'first': False, 'change': 4530, 'pct': 12.08},
        {'days': 90, 'day': '2025-10-09', 'value': 35940, 'first': True, 'change': 6090, 'pct': 16.94}]
for w, g in zip(want, r['compare']):
    chk(f"{w['days']} day(s) before: {w['day']}, {w['change']:+,} ({w['pct']:+}%)"
        + (', the first reading' if w['first'] else ''), g == w, g)
chk('one row for each of 1, 7, 30 and 90 days', len(r['compare']) == 4, len(r['compare']))

print('too little to show')
r = server.market_value(database(liquid=98), NOW)
chk('under 100 liquid items: a note, no series', r['series'] == [] and 'note' in r, r)
c = database()
c.execute('DELETE FROM skinport_history WHERE ts>?', (day(2025, 10, 9),))
r = server.market_value(c, NOW)
chk('one reading: shown with a note, no comparisons', len(r['series']) == 1 and 'note' in r and 'compare' not in r, r)

print('Home asks without a database: kept for 10 minutes')
server.DB_PATH = os.path.join(TMP, 'cs2tracker.db')
d = sqlite3.connect(server.DB_PATH)
database().backup(d)
d.close()
server._MV_CACHE.clear()
a = server.market_value(now=NOW)
b = server.market_value(now=NOW)
chk('the second answer is the first, not worked out again', a is b and len(a['series']) == 4)
server._MV_CACHE['v'] = (server._MV_CACHE['v'][0] - 601, a)
chk('after 10 minutes it is worked out again', server.market_value(now=NOW) is not a)

print()
if fails:
    print(f'FAILED: {len(fails)}')
    sys.exit(1)
print('market value: ok')
