#!/usr/bin/env python3
"""Stage 6, speed (20 Nov 2026, owner: "yes" to all six), on a throwaway Portfolio, no network.

  Q1  the Portfolio's view is kept (dashboard.view_kept, core/warm): a copy each read, dropped by a
      change you make, never older than VIEW_MAX_S; Home's daily closes kept with it
  Q2  just after a restart, /api/portfolio, /api/summary and /api/price_moves answer with the
      figures saved before it ("updating"), until the view is worked out; never after a change
  Q3  the odd-price check reads each other marketplace's latest from price_latest: the same row the
      raw points gave (ts, then id), ties between an ask and a sale read at one time included
  Q4  the warm-up can mark the stored flags read without scanning (flags.warm_up(rescan=False))
  Q6  a write that waits or holds the database SLOW_WRITE_S or more is logged with its job; a flag
      check that fails on "database is locked" never fails the Portfolio

    python -X utf8 tools/test_speed.py
"""
import atexit
import contextlib
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='speed-')
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import db, warm  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
import app as pfapp  # noqa: E402
from marketplaces import markets, registry  # noqa: E402
from portfolio import dashboard, flags, pricing, saved  # noqa: E402

DAY = 86400
NOW = int(time.time())
A = '76561190000000001'
AK, CASE = 'AK-47 | Redline (Field-Tested)', 'Revolution Case'
markets.set_fee('waxpeer', 6)
conn = db.connect()
with conn:
    conn.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                 "VALUES (?,'a','active',1,1,1)", (A,))
    for name, qty, cost, p in ((AK, 1, 18.5, 25.0), (CASE, 4, 0.4, 0.8)):
        conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, buy_price, buy_currency, "
                     "created_at, updated_at) VALUES (?,?,?,?,'draft',?,'GBP',1,1)", (A, name, name, qty, cost))
        conn.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                     "VALUES (?, 'waxpeer', 'ask', NULL, ?, ?, 'GBP', 5)", (name, NOW - 600, p))
conn.close()
db.set_setting('prices.waxpeer.prices.last', NOW)
db.set_setting('markets.primary', 'waxpeer')


def get(path):
    st, _, raw = pfapp.dispatch('GET', path, b'', {})
    return st, json.loads(raw)


def post_change():
    """A change through the app (a POST): the write hooks run."""
    st, _, _ = pfapp.dispatch('POST', '/api/view', json.dumps({'totals_include_hidden': True}).encode(),
                              {'Content-Type': 'application/json'})
    return st


# ── Q1: the kept view ──────────────────────────────────────────────────────
calls = [0]
real_view = dashboard.view


def counting(*a, **k):
    calls[0] += 1
    return real_view(*a, **k)


dashboard.view = counting
warm.drop()
v1 = dashboard.view_kept(None)
v1['hero']['net_total'] = -1.0
v1['holdings'][0]['change'] = 'mine'
v2 = dashboard.view_kept(None)
chk('Q1 a second read is the kept view: worked out once', calls[0] == 1, calls[0])
chk('Q1 each read gets its own copy: a caller writing its rows (summary writes each change) changes nobody else',
    v2['hero']['net_total'] != -1.0 and 'mine' != v2['holdings'][0].get('change'), v2['hero']['net_total'])
chk('Q1 kept: the view is ready for a page', dashboard.view_ready())
post_change()
chk('Q1 a change you make drops it: not ready, the next read works it out again', not dashboard.view_ready())
dashboard.view_kept(None)
chk('Q1 ... and it is', calls[0] == 2, calls[0])
key = next(k for k in warm.kept_keys('view') if len(k) == 3)
g, t, ans = warm._kept[key]
warm._kept[key] = (g, t - dashboard.VIEW_MAX_S - 1, ans)
dashboard.view_kept(None)
chk(f'Q1 a kept view older than {dashboard.VIEW_MAX_S} s is never shown: that read works it out', calls[0] == 3, calls[0])
dashboard.view = real_view

# one first build at a time: two reads at once, one build
warm.drop()
built = [0]
gate = threading.Event()


def slow_build():
    built[0] += 1
    gate.wait(2)
    return {'n': built[0]}


got = []
ts = [threading.Thread(target=lambda: got.append(warm.answer(('t', 1), slow_build, 60))) for _ in range(2)]
for t in ts:
    t.start()
time.sleep(0.3)
gate.set()
for t in ts:
    t.join(5)
chk('Q4 two reads before the first build is done: one build, both get it', built[0] == 1 and got == [{'n': 1}] * 2,
    (built[0], got))
chk('peek never builds', warm.peek(('t', 2)) is None and warm.peek(('t', 1)) == {'n': 1})

# Home's closes are kept with the view, and dropped with it
from portfolio import summary  # noqa: E402
cl = [0]
real_closes = summary._closes_now


def closes_counting(*a):
    cl[0] += 1
    return real_closes(*a)


summary._closes_now = closes_counting
warm.drop()
summary._closes('waxpeer', [AK, CASE])
summary._closes('waxpeer', [CASE, AK])
chk("Q1 Home's daily closes: kept (the same names in any order: one read)", cl[0] == 1, cl[0])
dashboard.stale()
summary._closes('waxpeer', [AK, CASE])
chk('Q1 ... and dropped with the view', cl[0] == 2, cl[0])
summary._closes_now = real_closes

# ── Q2: saved figures after a restart ───────────────────────────────────────
warm.drop()
saved._changed[0] = False
saved._saved_at.clear()
st, j = get('/api/portfolio?look=1')
chk('Q2 a normal read saves the Portfolio', st == 200 and os.path.isfile(os.path.join(TMP, 'saved', 'portfolio.json')))
st, s1 = get('/api/summary?look=1')
chk('Q2 ... and Home\'s card', st == 200 and os.path.isfile(os.path.join(TMP, 'saved', 'summary.json')))
st, m1 = get('/api/price_moves')
chk('Q2 ... and Moves (24 h)', st == 200 and os.path.isfile(os.path.join(TMP, 'saved', 'moves-24h.json')))
chk('Q2 at most every 10 minutes', not saved.save('portfolio', {'x': 1}))
worth = j['data']['hero']['net_total']

# "a restart": nothing kept, the warm-up not yet done (its build held back)
warm.drop()
for k in list(warm._kept):
    del warm._kept[k]
real_job = dashboard.warm_job
asked = [0]
dashboard.warm_job = lambda: asked.__setitem__(0, asked[0] + 1)
st, j2 = get('/api/portfolio?look=1')
u = j2['data'].get('updating') or {}
chk('Q2 after a restart: the saved Portfolio at once, marked updating with when it was saved',
    st == 200 and u.get('saved_at') and j2['data']['hero']['net_total'] == worth, j2['data'].get('updating'))
chk('Q2 ... and the new figures are being worked out', asked[0] == 1, asked[0])
st, s2 = get('/api/summary?look=1')
chk("Q2 Home's card: the saved one, updating", st == 200 and (s2['data'].get('updating') or {}).get('saved_at')
    and s2['data']['worth'] == s1['data']['worth'])
st, s3 = get('/api/summary?points=1')
chk("Q2 the chart's logos (points=1) are never the saved card", st == 200 and not s3['data'].get('updating'))
warm.drop('moves')
real_wo = __import__('portfolio.price_moves', fromlist=['x'])
st, m2 = get('/api/price_moves')
chk('Q2 Moves: the saved list, updating', st == 200 and (m2['data'].get('updating') or {}).get('saved_at')
    and m2['data']['up']['total'] == m1['data']['up']['total'], m2['data'].get('updating'))
dashboard.warm_job = real_job
dashboard.view_kept(None)
st, j3 = get('/api/portfolio?look=1')
chk('Q2 once the view is worked out: the new figures, not updating', st == 200 and not j3['data'].get('updating'))
for k in list(warm._kept):
    del warm._kept[k]
post_change()
st, j4 = get('/api/portfolio?look=1')
chk('Q2 after a change you made, never the saved figures (your change must show)',
    st == 200 and not j4['data'].get('updating'))
saved._changed[0] = False
p = os.path.join(TMP, 'saved', 'portfolio.json')
d = json.load(open(p))
d['saved_at'] -= saved.MAX_AGE_S + 1
json.dump(d, open(p, 'w'))
chk('Q2 saved figures older than 2 days are not shown', saved.load('portfolio') is None)

# ── Q3: the odd-price check's other marketplaces, from price_latest ─────────
conn = db.connect()
with conn:
    for src, rows in (('skinport', [(NOW - 3000, 'ask', None, 20.0), (NOW - 1200, 'ask', None, 21.0),
                                    (NOW - 1200, 'sale_agg', '7', 22.5)]),
                      ('dmarket', [(NOW - 900, 'ask', None, 30.0), (NOW - 900, 'sale_agg', '7', 29.0)])):
        for ts, kind, win, price in rows:
            conn.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                         "VALUES (?,?,?,?,?,?,'GBP',1)", (AK, src, kind, win, ts, price))
    old, new = {}, {}
    for r in conn.execute("SELECT market_hash_name, source, price FROM price_points WHERE source<>'waxpeer' AND ts>=? "
                          "AND market_hash_name IN (?) ORDER BY ts, id", (NOW - pricing.ODD_FRESH_S, AK)):
        old[(r[0], r[1])] = r[2]
    for r in conn.execute("SELECT market_hash_name, source, price FROM price_latest WHERE source<>'waxpeer' AND ts>=? "
                          "AND market_hash_name IN (?) ORDER BY ts, id", (NOW - pricing.ODD_FRESH_S, AK)):
        new[(r[0], r[1])] = r[2]
conn.close()
chk('Q3 each other marketplace\'s latest read: the same from price_latest as from the raw points (a tie at one '
    'time between an ask and a sale read: the later row, both ways)', old == new and old[(AK, 'skinport')] == 22.5
    and old[(AK, 'dmarket')] == 29.0, (old, new))

# ── Q4: the warm-up marks the stored flags read without scanning ────────────
scans = [0]
real_scan = flags._scan
flags._scan = lambda: scans.__setitem__(0, scans[0] + 1)
flags._scanned_at[0] = 0.0
flags.warm_up(rescan=False)
chk('Q4 warm_up(rescan=False): pages read the stored flags, no scan yet', flags._scanned_at[0] == 1.0 and scans[0] == 0)
flags.warm_up()
chk('Q4 warm_up(): the scan', scans[0] == 1)
flags._scan = real_scan

# ── Q6: slow writes logged; a locked flag check never fails the page ────────
db.SLOW_WRITE_S = 0.3
out = io.StringIO()
from core import scheduler  # noqa: E402
with contextlib.redirect_stdout(out):
    a = db.connect()
    scheduler._ctx.job = 'prices.test'
    with a:
        a.execute("INSERT INTO app_settings (key, value, updated_at) VALUES ('speed.t', '1', 1) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value")
        time.sleep(0.4)
    scheduler._ctx.job = None
    b = db.connect()
    b.execute('PRAGMA busy_timeout=3000')
    a.execute('BEGIN IMMEDIATE')
    threading.Timer(0.5, a.commit).start()
    with b:
        b.execute("UPDATE app_settings SET value='2' WHERE key='speed.t'")
    with b:
        b.execute("UPDATE app_settings SET value='3' WHERE key='speed.t'")
    a.close()
    b.close()
log = out.getvalue()
chk('Q6 a transaction that holds the database: logged, with its job',
    'held the database 0.4 s (job prices.test), from: INSERT INTO app_settings' in log, log)
chk('Q6 a write that waits for the database: logged, with its thread',
    'waited or ran 0.' in log and '(thread MainThread): UPDATE app_settings' in log, log)
chk('Q6 a quick write: nothing', log.count('slow write') == 3, log.count('slow write'))
db.SLOW_WRITE_S = 5.0


def locked():
    raise sqlite3.OperationalError('database is locked')


real_scanned = flags.scanned
flags.scanned = locked
warm.drop()
with contextlib.redirect_stdout(io.StringIO()) as o:
    try:
        v = dashboard.view(None, 'waxpeer')
        ok = bool(v['holdings'])
    except Exception as e:
        ok, v = False, repr(e)
chk('Q6 the flag check failing on "database is locked" never fails the Portfolio (18 Nov: HTTP 500)',
    ok and 'check skipped for this page' in o.getvalue(), v if not ok else '')
flags.scanned = real_scanned

print()
print('every check passed' if not fails else f'{len(fails)} FAILED: {fails}')
sys.exit(1 if fails else 0)
