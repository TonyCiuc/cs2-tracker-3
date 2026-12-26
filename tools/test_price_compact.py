#!/usr/bin/env python3
"""The 6-hourly compact of raw price points reads only what it can delete
(portfolio/portfolio/price_history.compact; Phase D, 2026-10-13).

compact() loaded EVERY raw point into Python each run. The whole-market
reads (DMarket, Waxpeer) add ~27,000 points a day, kept 30 days: about
800,000 rows to load on the Pi every 6 hours. It now reads only points
older than the cut-off day. This runs the old way (copied below as it was)
and the new way on the same data and checks they delete the same points:
  * an item priced 3 times a day from 20 Aug to 13 Oct 2026 ("now" is 13 Oct
    12:00, cut-off day 13 Sep): old days rolled up lose their points, newer
    days keep theirs;
  * an item last priced on 28 Aug keeps its latest point (valuation reads it);
  * points added to an old day after its rollup keep that whole day;
  * series with a window ('7d') and with none (NULL) are told apart.

    python -X utf8 tools/test_price_compact.py
"""
import atexit
import calendar
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='price-compact-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import config, db  # noqa: E402
from portfolio import price_history  # noqa: E402

fails = []
DAY = 86400
NOW = calendar.timegm((2026, 10, 13, 12, 0, 0))


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


def old_compact(now, keep_days=price_history.KEEP_DAYS):
    """compact() as it was before Phase D: every raw point read into Python."""
    cutoff = price_history.day_of(now - keep_days * DAY)
    conn = db.connect()
    try:
        latest = {r[0] for r in conn.execute(
            'SELECT p.id FROM price_points p JOIN (SELECT market_hash_name, source, kind, win, MAX(ts) AS ts '
            'FROM price_points GROUP BY market_hash_name, source, kind, win) l ON p.market_hash_name=l.market_hash_name '
            'AND p.source=l.source AND p.kind=l.kind AND p.win IS l.win AND p.ts=l.ts')}
        rows = conn.execute('SELECT * FROM price_points ORDER BY ts, id').fetchall()
        rolled = {(r['market_hash_name'], r['source'], r['kind'], r['win'], r['day']): r['count']
                  for r in conn.execute('SELECT market_hash_name, source, kind, win, day, count FROM price_daily '
                                        'WHERE day < ?', (cutoff,))}
        doomed, kept = [], 0
        for key, ps in price_history._groups(rows).items():
            if key[4] >= cutoff:
                continue
            if rolled.get(key, 0) < len(ps):
                kept += len(ps)
                continue
            for p in ps:
                if p['id'] in latest:
                    kept += 1
                else:
                    doomed.append(p['id'])
        with conn:
            for i in range(0, len(doomed), 500):
                chunk = doomed[i:i + 500]
                conn.execute('DELETE FROM price_points WHERE id IN (%s)' % ','.join('?' * len(chunk)), chunk)
    finally:
        conn.close()
    return {'deleted': len(doomed), 'kept': kept}


def add(conn, name, source, win, first_ts, days, per_day):
    for d in range(days):
        for k in range(per_day):
            conn.execute('INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency) '
                         "VALUES (?,?,'ask',?,?,?,'USD')", (name, source, win, first_ts + d * DAY + 3600 * (1 + 7 * k),
                                                            1.0 + d / 100 + k / 1000))


def ids():
    conn = db.connect()
    try:
        return {r[0] for r in conn.execute('SELECT id FROM price_points')}
    finally:
        conn.close()


db.init()
conn = db.connect()
with conn:
    aug20 = calendar.timegm((2026, 8, 20, 0, 0, 0))
    add(conn, 'Daily Knife', 'dmarket', '', aug20, 55, 3)                         # 20 Aug .. 13 Oct
    add(conn, 'Daily Knife', 'skinport', '7d', aug20, 55, 1)
    add(conn, 'Gone Case', 'waxpeer', None, calendar.timegm((2026, 8, 25, 0, 0, 0)), 4, 2)   # 25-28 Aug only
conn.close()
price_history.rollup(full=True)
conn = db.connect()
with conn:   # a late point on an old day, after its rollup: that day is not fully rolled up
    add(conn, 'Daily Knife', 'dmarket', '', calendar.timegm((2026, 9, 1, 0, 0, 0)), 1, 1)
conn.close()

before = ids()
snap = os.path.join(TMP, 'snapshot.db')
# 3 Nov 2026: core/db keeps one connection open, so recent writes stay in the
# WAL; releasing it (the last connection closing) copies them into the file
# before it is copied raw, and nothing holds the file while it is swapped
db.release()
shutil.copyfile(config.db_path(), snap)
old = old_compact(NOW)
left_old = ids()
db.release()
shutil.copyfile(snap, config.db_path())
for ext in ('-wal', '-shm'):
    if os.path.exists(config.db_path() + ext):
        os.remove(config.db_path() + ext)
db.init()
seen = []
real_connect = db.connect


def traced():
    c = real_connect()
    c.set_trace_callback(seen.append)
    return c


db.connect = traced
new = price_history.compact(now=NOW)
db.connect = real_connect
left_new = ids()
reads = [q for q in seen if q.lstrip().upper().startswith('SELECT *') and 'price_points' in q]

chk('the fixture has points to delete and points to keep', 0 < len(before - left_old) < len(before),
    (len(before), len(left_old)))
chk('the new compact deletes exactly the points the old one did', left_new == left_old,
    {'only old kept': len(left_old - left_new), 'only new kept': len(left_new - left_old)})
chk('and reports the same counts', new == old, (old, new))
chk('it reads into Python only the points before the cut-off day', reads and all('ts<' in q for q in reads), reads)
conn = db.connect()
gone_case = conn.execute("SELECT COUNT(*) FROM price_points WHERE market_hash_name='Gone Case'").fetchone()[0]
sep1 = conn.execute("SELECT COUNT(*) FROM price_points WHERE market_hash_name='Daily Knife' AND source='dmarket' "
                    'AND ts>=? AND ts<?', (calendar.timegm((2026, 9, 1, 0, 0, 0)),
                                           calendar.timegm((2026, 9, 2, 0, 0, 0)))).fetchone()[0]
recent = conn.execute("SELECT COUNT(*) FROM price_points WHERE ts>=?",
                      (calendar.timegm((2026, 9, 13, 0, 0, 0)),)).fetchone()[0]
conn.close()
chk('an item last priced on 28 Aug keeps its latest point', gone_case == 1, gone_case)
chk('a day with a point added after its rollup keeps all 4', sep1 == 4, sep1)
chk('every point from the cut-off day (13 Sep) on is kept (31 days x 4)', recent == 31 * 4, recent)
chk('a second run deletes nothing', price_history.compact(now=NOW)['deleted'] == 0)

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
