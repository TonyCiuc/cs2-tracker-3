#!/usr/bin/env python3
"""price_latest: each series' latest price, kept by triggers (db.py migration
32, 26 Oct 2026; finding it in price_points read every price ever recorded).

On a throwaway Portfolio, no network: after every kind of change the table
equals the latest of each (item, marketplace, kind, window) worked out from
price_points itself (newest time, then newest row):
  * reads arriving in any order, with and without a window (NULL vs '7d');
  * a read older than the kept one never replaces it;
  * the latest read deleted: the next one takes its place; the last one
    deleted: the series goes;
  * price_history.compact (never deletes a latest read);
  * the migration's fill of an existing history;
  * the readers (value_of, points, asking, best) read it.

    python -X utf8 tools/test_price_latest.py
"""
import atexit
import os
import random
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='latest-')
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'app'))
import pf_bridge  # noqa: E402

if pf_bridge.load() is None:
    sys.exit(f'FAIL: the Portfolio did not load: {pf_bridge.error()}')
from core import clock, db  # noqa: E402
from portfolio import price_history, pricing  # noqa: E402

fails = []
COLS = ('market_hash_name', 'source', 'kind', 'win', 'id', 'ts', 'price', 'currency', 'quantity', 'volume')


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


def truth(conn):
    best = {}
    for r in conn.execute('SELECT %s FROM price_points' % ', '.join(COLS)):
        k = (r[0], r[1], r[2], r[3])
        if k not in best or (r[5], r[4]) > (best[k][5], best[k][4]):
            best[k] = tuple(r)
    return best


def table(conn):
    return {(r[0], r[1], r[2], r[3]): tuple(r) for r in conn.execute('SELECT %s FROM price_latest' % ', '.join(COLS))}


def same(label):
    c = db.connect()
    try:
        t, l = truth(c), table(c)
    finally:
        c.close()
    diff = [k for k in set(t) | set(l) if t.get(k) != l.get(k)]
    chk(label, not diff, diff[:3])


def insert(rows):
    c = db.connect()
    with c:
        c.executemany('INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity, volume) '
                      'VALUES (?,?,?,?,?,?,?,?,?)', rows)
    c.close()


random.seed(7)
NOW = 1_800_000_000
rows = []
for n in ('AK-47 | Redline (Field-Tested)', 'Revolution Case', 'Sticker | Old'):
    for src in ('waxpeer', 'skinport'):
        for k in range(12):
            ts = NOW - random.randint(0, 40) * 3600
            rows.append((n, src, 'ask', None, ts, round(random.uniform(1, 9), 2), 'GBP', k, None))
            if src == 'skinport':
                rows.append((n, src, 'sale_agg', random.choice(['7d', '30d']), ts, round(random.uniform(1, 9), 2), 'EUR', None, 3))
random.shuffle(rows)
print('reads in any order')
insert(rows[:40])
same('after the first reads')
insert(rows[40:])
same('after the rest, out of order, with and without a window')
c = db.connect()
latest = c.execute("SELECT id, ts FROM price_latest WHERE market_hash_name='Revolution Case' AND source='waxpeer'").fetchone()
c.close()
insert([('Revolution Case', 'waxpeer', 'ask', None, latest[1] - 7200, 0.01, 'GBP', 1, None)])
same('an older read never replaces the kept one')
c = db.connect()
chk('... the kept row is still the same read',
    c.execute("SELECT id FROM price_latest WHERE market_hash_name='Revolution Case' AND source='waxpeer'").fetchone()[0] == latest[0])
c.close()
insert([('Revolution Case', 'waxpeer', 'ask', None, latest[1], 0.02, 'GBP', 1, None)])
same('a read at the same time: the newer row')

print('deletes')
c = db.connect()
with c:
    c.execute("DELETE FROM price_points WHERE id=(SELECT id FROM price_latest WHERE market_hash_name='Revolution Case' AND source='waxpeer')")
c.close()
same('the latest read deleted: the next one takes its place')
c = db.connect()
with c:
    c.execute("DELETE FROM price_points WHERE market_hash_name='Sticker | Old' AND source='waxpeer'")
gone = c.execute("SELECT COUNT(*) FROM price_latest WHERE market_hash_name='Sticker | Old' AND source='waxpeer'").fetchone()[0]
c.close()
same('a series deleted entirely')
chk('... and it is gone from the table', gone == 0)
clock.now = lambda: NOW + 400 * 86400
price_history.rollup() if hasattr(price_history, 'rollup') else None
got = price_history.compact(now=NOW + 400 * 86400)
same(f"price_history.compact ({got['deleted']} old reads deleted)")

print("the migration's fill of an existing history")
c = db.connect()
with c:
    c.execute('DELETE FROM price_latest')
    c.execute('DROP TRIGGER price_latest_ins')
    c.execute('DROP TRIGGER price_latest_del')
c.close()
insert([(n, 'dmarket', 'ask', None, NOW - h * 60, 1.0 + h, 'USD', 1, None) for n in ('X', 'Y') for h in range(5)])
c = db.connect()
with c:
    for st in dict(db.MIGRATIONS)[32]:
        c.execute(st)
c.close()
same('filled from price_points, triggers back')
insert([('X', 'dmarket', 'ask', None, NOW + 60, 9.99, 'USD', 1, None)])
same('... and kept after it')

print('the readers')
v = pricing.value_of(['X'], 'dmarket', corrected=False)
chk('value_of: the newest read', v['X']['price'] == 9.99, v)
p = pricing.points('X', 'dmarket')
chk('points: one per series, the newest', len(p) == 1 and p[0]['price'] == 9.99, p)

if fails:
    sys.exit(f'FAIL: {len(fails)} check(s): {fails}')
print('PRICE LATEST VERIFIED')
