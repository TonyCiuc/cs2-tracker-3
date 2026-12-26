#!/usr/bin/env python3
"""A whole-market answer is saved in short writes (25 Oct 2026).

Waxpeer's whole market as one write held the Portfolio's database for
9-18 s on the SD card, so a page that wrote meanwhile failed with
"database is locked". On a throwaway Portfolio, no network:
  * pricing.store_points saves every row, in name order, STORE_CHUNK a write;
  * another connection can write between those writes.

    python -X utf8 tools/test_store_chunks.py
"""
import atexit
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='storechunks-')
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'app'))
import pf_bridge  # noqa: E402

if pf_bridge.load() is None:
    sys.exit(f'FAIL: the Portfolio did not load: {pf_bridge.error()}')
from core import db  # noqa: E402
from portfolio import pricing  # noqa: E402

fails = []


def check(ok, what):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        fails.append(what)


N = pricing.STORE_CHUNK * 2 + 37
points = [{'market_hash_name': f'Item {i:05d}', 'kind': 'ask', 'window': None, 'price': 1.0 + i / 100,
           'currency': 'gbp', 'quantity': 1, 'volume': None} for i in reversed(range(N))]

commits, real = [], db.connect


class Watched:
    """A connection that counts its writes and lets another one write after each."""
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self.conn.__enter__()

    def __exit__(self, *a):
        out = self.conn.__exit__(*a)
        commits.append(time.time())
        other = real()
        try:
            other.execute('PRAGMA busy_timeout=0')     # must not need to wait at all
            with other:
                other.execute("INSERT INTO app_settings (key, value, updated_at) VALUES ('t.between', ?, 0) "
                              "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(len(commits)),))
        finally:
            other.close()
        return out

    def __getattr__(self, k):
        return getattr(self.conn, k)


db.connect = lambda: Watched(real())
try:
    pricing.store_points('waxpeer', points, 1_000_000, 'GBP')
finally:
    db.connect = real

conn = db.connect()
try:
    rows = conn.execute("SELECT market_hash_name, currency FROM price_points WHERE source='waxpeer' ORDER BY id").fetchall()
    between = conn.execute("SELECT value FROM app_settings WHERE key='t.between'").fetchone()
finally:
    conn.close()
check(len(rows) == N, f'every row saved ({len(rows)} of {N})')
check([r[0] for r in rows] == sorted(r[0] for r in rows), 'saved in name order')
check(all(r[1] == 'GBP' for r in rows), 'currency in capitals')
want = -(-N // pricing.STORE_CHUNK)
check(len(commits) == want, f'{want} writes of at most {pricing.STORE_CHUNK} ({len(commits)})')
check(between is not None and between[0] == str(want), 'another connection wrote between each write, without waiting')

if fails:
    sys.exit(f'FAIL: {len(fails)} check(s)')
print('STORE CHUNKS VERIFIED')
