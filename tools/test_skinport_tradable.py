#!/usr/bin/env python3
"""Skinport prices are its tradable listings, and the index chart records again.

24 Oct 2026, two fixes checked on a throwaway cs2tracker.db, no network:
  * sync_items() asks Skinport with tradable=1 (its own default). The app sent
    tradable=0, which answers with the trade-locked listings alone.
  * the first read under the new rule replaces every row, even one whose
    updated_at hasn't moved, and notes the day (items_tradable_since);
  * an item the whole-market answer leaves out has nothing listed now: its row
    keeps no price, so it can't be the cheapest anywhere;
  * a later read with the same answer writes nothing;
  * market_index_record() writes the day's index level again (Market Search's
    index had taken its name, so every hourly record failed);
  * no module under app/ or portfolio/ defines one top-level name twice.

    python -X utf8 tools/test_skinport_tradable.py
"""
import ast
import collections
import os
import shutil
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _no_net(req, *a, **k):
    raise OSError('network blocked in test_skinport_tradable')


urllib.request.urlopen = _no_net
TMP = tempfile.mkdtemp(prefix='skinport-tradable-')
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets'),
                   'CS2T_SPEED_DIR': TMP, 'TRACK2P_FAKE_STEAM': '1'})
sys.path.insert(0, os.path.join(ROOT, 'app'))
import server  # noqa: E402

sp = server._skinport
fails = []
RED, GONE = 'AK-47 | Redline (Field-Tested)', 'AWP | Asiimov (Field-Tested)'


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


asked = []
ANSWER = [{'market_hash_name': RED, 'currency': 'GBP', 'min_price': 19.29, 'quantity': 527,
           'suggested_price': 22.97, 'median_price': 38.11, 'item_page': 'https://skinport.com/item/x',
           'created_at': 1, 'updated_at': 1792836613}]


def fake_fetch(path, params, etag=None, timeout=90):
    asked.append((path, dict(params), etag))
    if path != 'items':
        return 304, None, etag, 0
    return 200, [dict(r) for r in ANSWER], 'etag-2', 0


sp._fetch = fake_fetch
server.DB_PATH = os.path.join(TMP, 'cs2tracker.db')
server.init_db()
conn = server.get_db()
sp.ensure_tables(conn)
with conn:                       # read under the old rule: trade-locked prices, same updated_at
    for n, p in ((RED, 18.21), (GONE, 40.0)):
        conn.execute('INSERT INTO skinport_items (market_hash, currency, min_price, quantity, variants, updated_at) '
                     "VALUES (?, 'GBP', ?, 63, 1, 1792836613)", (n, p))

print('Skinport whole-market read')
sp._meta_set(conn, 'items_checked', int(time.time()))   # read an hour ago under the old rule
conn.commit()
r = sp.sync(conn, 'GBP', 12, 24, gap_seconds=0)
chk('the first sync after the update reads at once, inside the 12 h wait', bool(asked), r.get('items'))
items_asks = [a for a in asked if a[0] == 'items']
chk('asks for tradable listings (tradable=1)', items_asks and items_asks[-1][1].get('tradable') == 1, items_asks)
chk('the first read under the new rule ignores the old ETag', items_asks and items_asks[-1][2] is None)
got = sp.lookup(conn, [RED, GONE])
chk('Redline now reads the tradable £19.29, 527 listed',
    got[RED]['price'] == 19.29 and got[RED]['listed'] == 527, got.get(RED))
chk('an item left out of the answer has no price and none listed',
    got[GONE]['price'] is None and got[GONE]['listed'] == 0, got.get(GONE))
chk('the switch day is noted', sp._meta_get(conn, 'items_tradable_since') is not None)
r2 = sp.sync_items(conn, 'GBP')
chk('the same answer again writes nothing', r2.get('written') == 0, r2)
chk('a normal read sends the saved ETag', asked[-1][2] == 'etag-2', asked[-1][2])
conn.close()

print('Index chart')
conn = server.get_db()
with conn:
    for i in range(120):
        conn.execute('INSERT INTO skinport_sales (market_hash, currency, v30_volume, v30_median, v90_volume, '
                     "v90_median, variants) VALUES (?, 'GBP', 40, 10.0, 120, 9.5, 1)", (f'Item {i}',))
try:
    mi = server.market_index_record(conn)
    chk('market_index_record() writes the day\'s level', mi.get('level') is not None and mi.get('day'), mi)
except Exception as e:
    chk('market_index_record() runs', False, f'{type(e).__name__}: {e}')
n = conn.execute('SELECT COUNT(*) FROM market_index').fetchone()[0]
chk('one market_index row stored', n == 1, n)
conn.close()

print('No name defined twice in one module')
twice = []
for base in ('app', 'portfolio'):
    for dp, dn, fn in os.walk(os.path.join(ROOT, base)):
        dn[:] = [d for d in dn if d not in ('__pycache__', 'tests')]
        for f in fn:
            if f.endswith('.py'):
                p = os.path.join(dp, f)
                tree = ast.parse(open(p, encoding='utf-8').read())
                c = collections.Counter(x.name for x in tree.body
                                        if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)))
                twice += [f'{os.path.relpath(p, ROOT)}: {k}' for k, v in c.items() if v > 1]
chk('every top-level function and class name is defined once', not twice, twice)

print()
shutil.rmtree(TMP, ignore_errors=True)
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
