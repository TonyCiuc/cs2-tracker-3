#!/usr/bin/env python3
"""Every database connection is tuned for the Pi's SD card.

With SQLite's default synchronous=FULL each small commit waited for the SD
card (5.6 ms each, measured on the Pi); in WAL mode synchronous=NORMAL is
safe against corruption and took 0.02 ms. This checks that a connection
from each of the app's three connection factories is in WAL mode with
synchronous=NORMAL:
  * app/server.py get_db()          (cs2tracker.db)
  * app/csfloat_adapter.py _conn()  (cs2tracker.db)
  * portfolio/core/db.py connect()  (portfolio.db)

    python -X utf8 tools/test_db_tuning.py
"""
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='db-tuning-')
os.environ['TRACK2P_DATA'] = TMP
os.environ['CS2T_SECRETS_DIR'] = os.path.join(TMP, 'secrets')
sys.path.insert(0, os.path.join(ROOT, 'app'))
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

import server  # noqa: E402
import csfloat_adapter  # noqa: E402
from core import db  # noqa: E402

fails = []
NORMAL = 1          # PRAGMA synchronous: 0 OFF, 1 NORMAL, 2 FULL


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


def tuning(conn):
    try:
        return (conn.execute('PRAGMA journal_mode').fetchone()[0],
                conn.execute('PRAGMA synchronous').fetchone()[0])
    finally:
        conn.close()


server.DB_PATH = csfloat_adapter.DB_PATH = os.path.join(TMP, 'cs2tracker.db')
db.init()
for label, factory in (('server.get_db()', server.get_db),
                       ('csfloat_adapter._conn()', csfloat_adapter._conn),
                       ('portfolio core/db.connect()', db.connect)):
    mode, sync = tuning(factory())
    chk(f'{label}: WAL with synchronous=NORMAL', mode == 'wal' and sync == NORMAL, (mode, sync))

print()
shutil.rmtree(TMP, ignore_errors=True)
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
