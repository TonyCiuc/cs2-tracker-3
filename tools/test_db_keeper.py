#!/usr/bin/env python3
""""database is locked" at a connection's first PRAGMA (3 Nov 2026).

Live: 31 Oct-2 Nov, 20 failures in one minute on 1 Nov 21:01, others
scattered, on both databases. Cause (measured on a scratch DB): every call
opens and closes its own connection; when the LAST one closed, SQLite
checkpointed the whole WAL into the database and deleted it, holding the
database exclusively for seconds on the SD card, and every new connection
failed. core/db.init() (and server.init_db()) now keep one idle connection
open for the life of the process, so that close never happens mid-run.

    python -X utf8 tools/test_db_keeper.py
"""
import atexit
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# on the disk, not /tmp: /tmp is in memory on the Pi, where copying the WAL back
# is instant and the failure never shows
TMP = tempfile.mkdtemp(prefix='keeper-', dir='/var/tmp' if os.path.isdir('/var/tmp') else None)
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import config, db  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
path = os.path.abspath(config.db_path())
k = db._keepers.get(path)
chk('init() keeps one connection open on the data folder\'s DB', k is not None)
chk('... idle: no transaction, so it never blocks anyone', k is not None and not k.in_transaction)
db.init()
chk('... once per DB, however often init() runs', len([p for p in db._keepers if p == path]) == 1)
c = db.connect()
chk('every connection caps the WAL file it leaves behind (64 MB)',
    c.execute('PRAGMA journal_size_limit').fetchone()[0] == db.JOURNAL_SIZE_LIMIT)
c.close()

# the live failure, made big: a writer leaves a large WAL, then closes while
# others keep opening connections as the pages and jobs do
w = db.connect()
w.execute('PRAGMA wal_autocheckpoint=0')
w.execute('CREATE TABLE IF NOT EXISTS keeper_probe (x BLOB)')
blob = os.urandom(4096)
for _ in range(20):
    with w:
        w.executemany('INSERT INTO keeper_probe VALUES (?)', [(blob,)] * 1000)
wal_mb = os.path.getsize(path + '-wal') / 2 ** 20
errors, opened, slowest = [], [0], [0.0]
stop = threading.Event()


def opener():
    # two of these, like the pages and the jobs: whichever closes last would
    # copy the whole WAL back while the other one tries to open
    while not stop.is_set():
        try:
            o = sqlite3.connect(path, timeout=0.2)
            o.execute('PRAGMA synchronous=NORMAL')
            o.execute('SELECT COUNT(*) FROM sqlite_master').fetchall()
            t = time.time()
            o.close()
            slowest[0] = max(slowest[0], time.time() - t)
            opened[0] += 1
        except sqlite3.OperationalError as e:
            errors.append(str(e))
        time.sleep(0.003)


ths = [threading.Thread(target=opener) for _ in range(2)]
for th in ths:
    th.start()
time.sleep(0.1)
t0 = time.time()
w.close()
slowest[0] = max(slowest[0], time.time() - t0)
time.sleep(1.5)
stop.set()
for th in ths:
    th.join()
chk(f'a {wal_mb:.0f} MB WAL is never copied back by a closing connection (slowest close under 0.5 s)',
    slowest[0] < 0.5, f'{slowest[0]:.2f} s')
chk('no new connection meanwhile is told "database is locked"', not errors and opened[0] > 0,
    (opened[0], errors[:2]))

# with a connection kept open, recent writes stay in the WAL: a backup must
# still have them (core/backup.py copies through SQLite's backup API, which
# reads the WAL; a raw copy of the file alone would not)
import gzip  # noqa: E402
from core import backup  # noqa: E402
c = db.connect()
with c:
    c.execute('CREATE TABLE IF NOT EXISTS keeper_note (x TEXT)')
    c.execute("INSERT INTO keeper_note VALUES ('written just now')")
c.close()
chk('... that write is still in the WAL (not yet in the file itself)', os.path.getsize(path + '-wal') > 0)
r = backup.make(dest=os.path.join(TMP, 'bk'))
got = None
if r.get('ok'):
    raw = os.path.join(TMP, 'bk.sqlite3')
    with gzip.open(os.path.join(TMP, 'bk', r['name']), 'rb') as f, open(raw, 'wb') as g:
        shutil.copyfileobj(f, g)
    b = sqlite3.connect(raw)
    got = b.execute('SELECT x FROM keeper_note').fetchall()
    b.close()
chk('a backup made meanwhile has it', got == [('written just now',)], (r, got))

src = open(os.path.join(ROOT, 'app', 'server.py'), encoding='utf-8').read()
chk('the tracker\'s own DB does the same (server.init_db -> _keep_open)', 'def _keep_open' in src and
    '    _keep_open()' in src)

print()
print('FAIL: ' + ', '.join(fails) if fails else 'all ok')
sys.exit(1 if fails else 0)
