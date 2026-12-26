#!/usr/bin/env python3
"""Price history stays bounded (Phase 9, "thin after a year"; Phase D,
2026-10-12: after 90 days, for the SD card).

  * skinport_history's idx_sph_hash repeated its primary key exactly (about
    48 MB on the Pi): init_db() drops it, and a lookup by item still uses the
    primary key.
  * thin_history(): Skinport history older than 90 days keeps one row per ISO
    week (that week's latest) for items you neither hold nor watch; held or
    watched items keep every day. Worked out by hand: "now" is 7 Jan 2026
    12:00 UTC, so the cut-off is 9 Oct 2025 12:00; daily rows run from
    Mon 15 Sep 2025 to 20 Oct 2025. An unheld item keeps 21 Sep, 28 Sep,
    5 Oct and 9 Oct (the newest row before the cut-off in its week) and
    every day from 10 Oct; a held one keeps all 36 days.
  * The switch from a year to 90 days thins the gap between the two
    cut-offs exactly once.

    python -X utf8 tools/test_history_retention.py
"""
import atexit
import os
import shutil
import sqlite3
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='history-retention-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'app'))
import server  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


print('the duplicate index')
server.DB_PATH = os.path.join(TMP, 'cs2tracker.db')
c = sqlite3.connect(server.DB_PATH)          # a database as the Pi has it: with the old index
c.execute('CREATE TABLE skinport_history (market_hash TEXT NOT NULL, ts INTEGER NOT NULL, ask REAL, median REAL, '
          'volume INTEGER, approx INTEGER DEFAULT 0, currency TEXT, PRIMARY KEY (market_hash, ts))')
c.execute('CREATE INDEX idx_sph_hash ON skinport_history(market_hash, ts)')
c.commit()
c.close()
server.init_db()
c = server.get_db()
names = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='skinport_history'")]
plan = ' '.join(str(r[-1]) for r in c.execute(
    "EXPLAIN QUERY PLAN SELECT ts, median FROM skinport_history WHERE market_hash=? AND ts>=?", ('x', 0)))
c.close()
chk('init_db() drops idx_sph_hash', 'idx_sph_hash' not in names, names)
chk('a lookup by item still uses the primary key', 'sqlite_autoindex_skinport_history_1' in plan, plan)

print('thinning after 90 days')
import calendar  # noqa: E402
import datetime  # noqa: E402

NOW = calendar.timegm((2026, 1, 7, 12, 0, 0))
chk('the cut-off is 90 days', server.HISTORY_THIN_AFTER_DAYS == 90, server.HISTORY_THIN_AFTER_DAYS)
days = [datetime.date(2025, 9, 15) + datetime.timedelta(days=i) for i in range(36)]   # 15 Sep .. 20 Oct 2025
c = server.get_db()
with c:
    for name in ('Unheld Case', 'Held Case'):
        c.executemany('INSERT INTO skinport_history (market_hash, ts, ask, median, volume, approx, currency) '
                      "VALUES (?,?,1.0,1.0,5,0,'GBP')",
                      [(name, calendar.timegm(d.timetuple())) for d in days])
r = server.thin_history(c, now=NOW, keep_names={'Held Case'})
left = {n: [datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime('%m-%d') for (t,) in c.execute(
            'SELECT ts FROM skinport_history WHERE market_hash=? ORDER BY ts', (n,))] for n in ('Unheld Case', 'Held Case')}
c.close()
EXPECTED = ['09-21', '09-28', '10-05', '10-09'] + [f'10-{d:02d}' for d in range(10, 21)]
chk('an unheld item keeps one day a week before the cut-off, every day after it', left['Unheld Case'] == EXPECTED,
    left['Unheld Case'])
chk('a held item keeps every day', len(left['Held Case']) == 36, len(left['Held Case']))
chk('it says how many rows went', r.get('deleted') == 36 - len(EXPECTED), r)

c = server.get_db()
server.thin_history(c, now=NOW + 3 * 86400, keep_names={'Held Case'})    # cut-off 12 Oct 2025 12:00
left = [datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime('%m-%d') for (t,) in c.execute(
        "SELECT ts FROM skinport_history WHERE market_hash='Unheld Case' ORDER BY ts")]
c.close()
chk('a week the cut-off split is finished on a later run (6-12 Oct keeps only 12 Oct)',
    left == ['09-21', '09-28', '10-05', '10-12'] + [f'10-{d:02d}' for d in range(13, 21)], left)

print('the hourly prune')
c = server.get_db()
with c:
    c.execute('DELETE FROM skinport_history')
    c.execute(f"DELETE FROM app_meta WHERE key='{server._THIN_KEY}'")
    for name in ('Unheld Case', 'Held Case'):
        c.executemany('INSERT INTO skinport_history (market_hash, ts, ask, median, volume, approx, currency) '
                      "VALUES (?,?,1.0,1.0,5,0,'GBP')", [(name, calendar.timegm(d.timetuple())) for d in days])
c.close()


def rows(name):
    c = server.get_db()
    try:
        return c.execute('SELECT COUNT(*) FROM skinport_history WHERE market_hash=?', (name,)).fetchone()[0]
    finally:
        c.close()


server.prune_once(now=NOW)
chk('without the Portfolio (what you hold is unknown) nothing is thinned', rows('Unheld Case') == 36, rows('Unheld Case'))
os.environ.update({'CS2T_SPEED_DIR': TMP, 'TRACK2P_FAKE_STEAM': '1'})
server.pf_bridge.load()
from core import db as pfdb  # noqa: E402  (the Portfolio's, loaded above)
pc = pfdb.connect()
with pc:
    pc.execute("INSERT INTO holdings (steamid, market_hash_name, quantity, created_at, updated_at) "
               "VALUES ('76561190000000001', 'Held Case', 3, 1, 1)")
pc.close()
server.prune_once(now=NOW)
chk('with it, an item you hold keeps every day and the rest are thinned',
    rows('Held Case') == 36 and rows('Unheld Case') == 15, (rows('Held Case'), rows('Unheld Case')))
c = server.get_db()
with c:      # a row back in a week thinning has touched (Tue 8 Oct 2025, week 6-12 Oct)
    c.execute("INSERT INTO skinport_history (market_hash, ts, ask, median, volume, approx, currency) "
              "VALUES ('Unheld Case', ?, 1.0, 1.0, 5, 0, 'GBP')", (calendar.timegm((2025, 10, 8, 0, 0, 0)),))
c.close()
server.prune_once(now=NOW + 3600)
chk('the thinning runs once a day: an hour later nothing more goes', rows('Unheld Case') == 16, rows('Unheld Case'))
server.prune_once(now=NOW + 86400)
chk('a day later it runs again (6-12 Oct keeps only 10 Oct: 14 rows)', rows('Unheld Case') == 14, rows('Unheld Case'))

print('the switch from a year to 90 days')
first = datetime.date(2024, 11, 4)                     # Mon 4 Nov 2024 .. Wed 7 Jan 2026
all_days = [first + datetime.timedelta(days=i) for i in range(430)]
c = server.get_db()
with c:
    c.execute('DELETE FROM skinport_history')
    c.execute(f"DELETE FROM app_meta WHERE key='{server._THIN_KEY}'")
    for name in ('Unheld Case', 'Held Case'):
        c.executemany('INSERT INTO skinport_history (market_hash, ts, ask, median, volume, approx, currency) '
                      "VALUES (?,?,1.0,1.0,5,0,'GBP')", [(name, calendar.timegm(d.timetuple())) for d in all_days])
NEW = server.HISTORY_THIN_AFTER_DAYS
server.HISTORY_THIN_AFTER_DAYS = 365
server.thin_history(c, now=NOW, keep_names={'Held Case'})        # what the Pi ran until now
server.HISTORY_THIN_AFTER_DAYS = NEW
server.thin_history(c, now=NOW + 86400, keep_names={'Held Case'})   # after the update: cut-off 10 Oct 2025 12:00
got = [datetime.datetime.fromtimestamp(t, datetime.timezone.utc).date().isoformat() for (t,) in c.execute(
       "SELECT ts FROM skinport_history WHERE market_hash='Unheld Case' ORDER BY ts")]
held = c.execute("SELECT COUNT(*) FROM skinport_history WHERE market_hash='Held Case'").fetchone()[0]
again = server.thin_history(c, now=NOW + 86400, keep_names={'Held Case'})
c.close()
want = {}
for d in all_days:            # rows at midnight: 10 Oct 00:00 is before the 12:00 cut-off
    want[d if d > datetime.date(2025, 10, 10) else tuple(d.isocalendar())[:2]] = d.isoformat()
chk('every week before the new cut-off keeps one row, its newest; every day after it stays',
    got == sorted(want.values()), [x for x in got if x not in want.values()][:4] or sorted(set(want.values()) - set(got))[:4])
chk('the week the new cut-off splits keeps Fri 10 Oct, then every day',
    [x for x in got if '2025-10-06' <= x <= '2025-10-12'] == ['2025-10-10', '2025-10-11', '2025-10-12'],
    [x for x in got if '2025-10-06' <= x <= '2025-10-12'])
chk('the held item keeps all 430 days', held == 430, held)
chk('a second run changes nothing', again.get('deleted') == 0, again)

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
