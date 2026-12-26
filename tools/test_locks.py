#!/usr/bin/env python3
"""The big writes commit in chunks, and one failed start-up step never skips the rest (20 Nov 2026).

The stage 6 slow-write log showed, live: the price rollup holding portfolio.db's write lock 20-36 s in
one transaction (a flag write gave up after 15 s: "database is locked", and the start's warm-up stopped),
and the Skinport sync holding cs2tracker.db 11-45 s. Checked here, the network blocked:
  * price_history.rollup commits every ROLL_CHUNK days, writes the same rows, and a second rollup
    changes nothing; compact deletes a chunk a commit;
  * Skinport's items, sales, history point and history thinning commit every 1,000 rows, all rows written;
  * another connection can write between two chunks of a rollup (with a 0.5 s timeout);
  * pf_bridge._warm_up: a step that fails is named, and every later step still runs.

    python -X utf8 tools/test_locks.py
"""
import atexit
import contextlib
import io
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='locks-')
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets'),
                   'CS2T_SPEED_DIR': TMP})


def _no_net(*a, **k):
    raise OSError('test: network is blocked')


urllib.request.urlopen = _no_net
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))
sys.path.insert(0, os.path.join(ROOT, 'app'))

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


def commits(log):
    return sum(1 for s in log if s.strip().upper().startswith('COMMIT'))


from core import config, db  # noqa: E402

db.init()
from portfolio import price_history  # noqa: E402

DAY = 86400
NOW = int(time.time())
TODAY = NOW - NOW % DAY

# -- the price rollup ---------------------------------------------------------
print('the price rollup')
N = 1200
conn = db.connect()
with conn:
    for i in range(N):
        for k, p in enumerate((2.0, 1.0, 3.0)):
            conn.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                         "VALUES (?, 'waxpeer', 'ask', NULL, ?, ?, 'GBP', 1)", (f'Item {i:04d}', TODAY + 60 + k * 60, p + i / 1000))
conn.close()
calls = []
real_upsert = price_history._upsert_days


def watched_upsert(c, groups):
    calls.append((len(groups), c.in_transaction))
    return real_upsert(c, groups)


price_history._upsert_days = watched_upsert
r = price_history.rollup()
chk(f'{N} days rolled', r['rows'] == N, r)
chk('in chunks of 500: 500, 500, 200', [n for n, _ in calls] == [500, 500, 200], calls)
chk('each chunk starts with nothing open (the one before was committed)', all(not t for _, t in calls), calls)
conn = db.connect()
row = conn.execute("SELECT open, close, min, max, median, count FROM price_daily WHERE market_hash_name='Item 0007'").fetchone()
chk('a day rolled as before: open 2.007, close 3.007, min 1.007, max 3.007, median 2.007, 3 reads',
    row is not None and tuple(row) == (2.007, 3.007, 1.007, 3.007, 2.007, 3), tuple(row) if row else None)
before = [tuple(x) for x in conn.execute('SELECT * FROM price_daily ORDER BY market_hash_name, day')]
conn.close()
price_history.rollup(full=True)
conn = db.connect()
after = [tuple(x) for x in conn.execute('SELECT * FROM price_daily ORDER BY market_hash_name, day')]
conn.close()
chk('a full rollup again changes nothing', before == after)
price_history._upsert_days = real_upsert

print('another write gets in between two chunks')
got = {}


def writer():
    time.sleep(0.05)
    w = sqlite3.connect(config.db_path(), timeout=0.5)
    try:
        t = time.monotonic()
        with w:
            w.execute("INSERT OR REPLACE INTO app_settings (key, value, updated_at) VALUES ('locks.test', '1', 1)")
        got['waited'] = round(time.monotonic() - t, 2)
    except sqlite3.OperationalError as e:
        got['error'] = str(e)
    finally:
        w.close()


def paced_upsert(c, groups):
    real_upsert(c, groups)
    time.sleep(0.3)                  # a slow chunk, the write lock held inside it


price_history._upsert_days = paced_upsert
t = threading.Thread(target=writer)
t.start()
price_history.rollup(full=True)
t.join()
price_history._upsert_days = real_upsert
chk('a write from another connection (0.5 s timeout) went in during a rollup of 3 slow chunks', 'waited' in got, got)

print('compact')
real_connect = db.connect
log = []


def traced():
    c = real_connect()
    c.set_trace_callback(log.append)
    return c


conn = db.connect()
OLD = TODAY - 40 * DAY
with conn:
    for i in range(N):
        for k in range(2):
            conn.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                         "VALUES (?, 'waxpeer', 'ask', NULL, ?, ?, 'GBP', 1)", (f'Item {i:04d}', OLD + 60 + k * 60, 1.0))
conn.close()
price_history.rollup(full=True)
price_history.db.connect = traced
r = price_history.compact()
price_history.db.connect = real_connect
chk(f'both old reads of each of {N} items deleted (today\'s are the latest)', r['deleted'] == 2 * N, r)
chk('a commit every 500 deletes: 5', commits(log) == 5, (commits(log), r))

# -- Skinport -----------------------------------------------------------------
print('Skinport')
import skinport  # noqa: E402

sp = sqlite3.connect(os.path.join(TMP, 'cs2tracker.db'))
sp.row_factory = sqlite3.Row
skinport.ensure_tables(sp)
M = 2500
items = [{'market_hash_name': f'Skin {i:04d}', 'currency': 'GBP', 'suggested_price': 2.0, 'min_price': 1.0 + i / 100,
          'max_price': 9.0, 'mean_price': 2.0, 'median_price': 2.0, 'quantity': 3, 'item_page': None,
          'created_at': 1, 'updated_at': 2} for i in range(M)]
sales = [{'market_hash_name': f'Skin {i:04d}', 'currency': 'GBP',
          **{k: {'volume': 5, 'min': 1.0, 'max': 2.0, 'avg': 1.5, 'median': 1.5}
             for k in ('last_24_hours', 'last_7_days', 'last_30_days', 'last_90_days')}} for i in range(M)]
answers = {'items': items, 'sales/history': sales}
skinport._fetch = lambda path, params, etag: (200, answers[path], 'e1', None)
log = []
sp.set_trace_callback(log.append)
r = skinport.sync_items(sp, force=True)
n = sp.execute('SELECT COUNT(*) FROM skinport_items').fetchone()[0]
chk(f'items: all {M} written', r['status'] == 'updated' and n == M, (r.get('status'), n))
chk('items: a commit every 1,000 rows (3) plus the last one', commits(log) == 4, commits(log))
log.clear()
r = skinport.sync_sales(sp, force=True)
n = sp.execute('SELECT COUNT(*) FROM skinport_sales').fetchone()[0]
chk(f'sales: all {M} written', n == M, (r.get('status'), n))
chk('sales: a commit every 1,000 rows (3) plus the last one', commits(log) == 4, commits(log))
sp.set_trace_callback(None)
sp.close()

print('Skinport history (the server)')
import server  # noqa: E402

server.DB_PATH = os.path.join(TMP, 'cs2tracker.db')
server.init_db()
c = server.get_db()
log = []
c.set_trace_callback(log.append)
r = server.skinport_history_record(c)
n = c.execute('SELECT COUNT(*) FROM skinport_history').fetchone()[0]
chk(f'history point: all {M} written', r['written'] == M and n == M, (r, n))
chk('history point: a commit every 1,000 rows (3)', commits(log) == 3, commits(log))
week = (NOW - 200 * DAY) // (7 * DAY) * (7 * DAY) + 4 * DAY        # a Monday, 200-odd days back
with c:
    c.executemany('INSERT OR REPLACE INTO skinport_history (market_hash,ts,ask,median,volume,approx,currency) '
                  "VALUES (?,?,1,1,1,0,'GBP')", [(f'Skin {i:04d}', week + d * DAY) for i in range(M) for d in range(3)])
log.clear()
r = server.thin_history(c, now=NOW)
n = c.execute('SELECT COUNT(*) FROM skinport_history WHERE ts<?', (NOW - 100 * DAY,)).fetchone()[0]
chk(f'thinning: {2 * M} deleted, one a week kept for each item', r['deleted'] == 2 * M and n == M, (r, n))
chk('thinning: a commit every 1,000 deletes (5) plus the last one', commits(log) == 6, commits(log))
c.close()

# -- the start-up warm-up -----------------------------------------------------
print('the start-up warm-up')
import pf_bridge  # noqa: E402
from portfolio import dashboard, flags, market_strip, moves_list, price_moves, summary  # noqa: E402

ran = []
price_history.rolled = lambda: ran.append('rollup')


def flag_warm(rescan=True):
    ran.append(f'flags rescan={rescan}')
    if rescan:
        raise sqlite3.OperationalError('database is locked')


flags.warm_up = flag_warm
dashboard.view_kept = lambda sid=None, source=None: ran.append('view') or {'hero': {}, 'holdings': []}
summary.first_screen = lambda *a, **k: ran.append('home')
price_moves.moves = lambda *a, **k: ran.append('moves')
market_strip.holdings_view = lambda *a, **k: ran.append('logos')
moves_list.cards = lambda *a, **k: ran.append('moves list')
out = io.StringIO()
with contextlib.redirect_stdout(out):
    pf_bridge._warm_up()
line = out.getvalue().strip()
chk('every step ran, in order, after the flag scan failed',
    ran == ['rollup', 'flags rescan=False', 'view', 'home', 'flags rescan=True', 'moves', 'logos', 'moves list'], ran)
chk('one line names the failed step and still says done', line.startswith('[PF] warm-up done:')
    and 'the flag scan failed' in line and 'database is locked' in line and 'the logos' in line, line)

print()
print('every check passed' if not fails else f'{len(fails)} FAILED: {fails}')
sys.exit(1 if fails else 0)
