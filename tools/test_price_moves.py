#!/usr/bin/env python3
"""Price moves (5 Nov 2026, owner: "know a lot more details about certain
items going up in price, knowing the time and date when they went up, showing
small graphs if I hover ... 10 items each page").

portfolio/price_moves.py on a throwaway Portfolio, no network: held items'
own price reads on the figures' marketplace over 24 h / 7 days / 30 days,
each with its money move (worth after fees x the price's change), its %,
the time of its biggest jump, and its reads for the small graph; rising and
falling, 10 a page, by money or by %.

    python -X utf8 tools/test_price_moves.py
"""
import atexit
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='moves-')
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import db  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
import app as pfapp  # noqa: E402,F401
from marketplaces import markets  # noqa: E402
from portfolio import holdings, price_moves  # noqa: E402

NOW = int(time.time())
H = 3600
A = '76561190000000001'
markets.set_fee('waxpeer', 6)
db.set_setting('markets.primary', 'waxpeer')
_aid = [0]


def hold(name, qty, reads):
    """A held item (qty copies on account A) with its Waxpeer reads [(hours ago, price)]."""
    conn = db.connect()
    with conn:
        conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, created_at, updated_at) "
                     "VALUES (?,?,?,0,'draft',1,1)", (A, name, name))
        hid = conn.execute('SELECT id FROM holdings WHERE market_hash_name=?', (name,)).fetchone()[0]
        for _ in range(qty):
            _aid[0] += 1
            conn.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, "
                         "last_seen_at, cost, cost_currency, cost_source) VALUES (?,?,?,1,1,1,1.0,'GBP','market')",
                         (A, str(_aid[0]), hid))
        for ago, price in reads:
            conn.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                         "VALUES (?, 'waxpeer', 'ask', NULL, ?, ?, 'GBP', 5)", (name, NOW - int(ago * H), price))
        holdings.recount(conn, A, NOW)
    conn.close()


conn = db.connect()
with conn:
    conn.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                 "VALUES (?, 'a', 'active', 1, 1, 1)", (A,))
conn.close()

# ── slice 1: one item rising over 24 h ──────────────────────────────────────
X = 'AK-47 | Redline (Field-Tested)'
hold(X, 2, [(30, 4.0), (20, 4.0), (10, 5.0), (1, 5.0)])
m = price_moves.moves('24h', now=NOW)
up = m['up']['items']
chk('X is rising', [i['market_hash_name'] for i in up] == [X], up)
x = up[0] if up else {}
chk('from £4.00 (the read before the 24 h began) to £5.00: +25%', x.get('pct') == 25.0, x.get('pct'))
chk('in money: the price change x the copies held, +£1.00 x 2 = +£2.00 (as the row reads it)',
    x.get('amount') == 2.0, x.get('amount'))
chk('its worth today after the 6% fee: 2 x £4.70 = £9.40', x.get('worth') == 9.4, x.get('worth'))
j = x.get('jump') or {}
chk('its biggest jump: £4.00 -> £5.00 at the read 10 h ago, after the one 20 h ago',
    j.get('ts') == NOW - 10 * H and j.get('prev_ts') == NOW - 20 * H and j.get('from') == 4.0 and j.get('to') == 5.0, j)
chk('the small graph: the start price at the 24 h\'s start, every read in it, oldest first, the latest again at now',
    [p[1] for p in x.get('points', [])] == [4.0, 4.0, 5.0, 5.0, 5.0] and x['points'][0][0] == NOW - 24 * H
    and x['points'][-1][0] == NOW and x.get('last_ts') == NOW - 1 * H, x.get('points'))
chk('nothing falling', m['down']['items'] == [] and m['down']['total'] == 0, m['down'])
chk('named: Waxpeer, £', m['market'] == 'Waxpeer' and m['currency'] == 'GBP', (m.get('market'), m.get('currency')))

# ── slice 2: falling, 10 a page, by money or by % ──────────────────────────
# F01..F12 one copy each, £10.00 -> £(10 - 0.5 i): -£0.50 i
for i in range(1, 13):
    hold(f'F{i:02d}', 1, [(30, 10.0), (5, 10.0 - 0.5 * i)])
P = 'Sticker | Cheap'
hold(P, 1, [(30, 0.10), (5, 0.02)])                 # -80%: a few pence in money
m = price_moves.moves('24h', now=NOW)
d = m['down']
chk('13 falling, 2 pages of 10', d['total'] == 13 and d['pages'] == 2 and len(d['items']) == 10, d['total'])
chk('by money, biggest fall first: F12 (-£6.00) ... F03',
    [i['market_hash_name'] for i in d['items']] == [f'F{i:02d}' for i in range(12, 2, -1)]
    and d['items'][0]['amount'] == -6.0, [(i['market_hash_name'], i['amount']) for i in d['items']])
p2 = price_moves.moves('24h', down_page=2, now=NOW)['down']
chk('page 2: F02, F01, then the cheap sticker', [i['market_hash_name'] for i in p2['items']] == ['F02', 'F01', P]
    and p2['page'] == 2, [i['market_hash_name'] for i in p2['items']])
chk('a page past the end gives the last page', price_moves.moves('24h', down_page=9, now=NOW)['down']['page'] == 2)
c = p2['items'][-1]
chk('the sticker as its reads say: -80%, £0.10 -> £0.02, -£0.08 (no rounding of its worth first)',
    c['pct'] == -80.0 and c['from_price'] == 0.10 and c['to_price'] == 0.02 and c['amount'] == -0.08, c)
bp = price_moves.moves('24h', sort='pct', now=NOW)['down']['items']
chk('by %: the sticker first (-80%), then F12 (-60%)', [i['market_hash_name'] for i in bp[:2]] == [P, 'F12'],
    [(i['market_hash_name'], i['pct']) for i in bp[:3]])
chk('the rising page is its own: still X alone on page 1', [i['market_hash_name'] for i in m['up']['items']] == [X])

# ── slice 3: hidden items are never listed ─────────────────────────────────
db.set_setting('view.hidden_items', '["F12"]')
d = price_moves.moves('24h', now=NOW)['down']
chk('F12 hidden: 12 falling, F11 first', d['total'] == 12 and d['items'][0]['market_hash_name'] == 'F11', d['total'])
db.set_setting('view.hidden_items', '[]')

# ── slice 4: 7 days and 30 days ────────────────────────────────────────────
W = 'AWP | Weekly (Minimal Wear)'
hold(W, 1, [(100, 3.0), (50, 6.0)])
chk('no read in the last 24 h: not in the 24 h lists',
    W not in [i['market_hash_name'] for i in price_moves.moves('24h', sort='pct', now=NOW)['up']['items']])
w = next((i for i in price_moves.moves('7d', now=NOW)['up']['items'] if i['market_hash_name'] == W), None)
chk('over 7 days, from its first read (none before the week): £3.00 -> £6.00, +100%, jump 50 h ago',
    w and w['pct'] == 100.0 and w['from_price'] == 3.0 and w['jump']['ts'] == NOW - 50 * H
    and w['jump']['prev_ts'] == NOW - 100 * H and w['points'][0][0] == NOW - 100 * H, w)
chk('30 days names its span', price_moves.moves('30d', now=NOW)['since_ts'] == NOW - 30 * 86400)
for bad in (dict(span='1y'), dict(sort='name')):
    try:
        price_moves.moves(now=NOW, **bad)
        chk(f'{bad} refused', False)
    except ValueError:
        chk(f'{bad} refused', True)

# ── slice 5: a long series is thinned for the graph, its jump kept ──────
L = 'Glove Case'
reads = [(29 * 24 - k * 3, 1.0) for k in range(200)]        # every 3 h for 25 days at £1.00
reads = [(a, 1.0 if k < 137 else 1.5) for k, (a, _) in enumerate(reads)]
hold(L, 1, reads)
g = next(i for i in price_moves.moves('30d', now=NOW)['up']['items'] if i['market_hash_name'] == L)
ts = [p[0] for p in g['points']]
chk('200 reads: at most 60 points on the graph (and now)', len(g['points']) <= price_moves.SPARK_MAX + 1, len(g['points']))
chk("and the jump's read and the one before it are among them",
    g['jump']['ts'] in ts and g['jump']['prev_ts'] in ts and ts == sorted(ts), g['jump'])

# ── slice 6: the start read is at most one more span old ───────────────
O = 'Operation Breakout Weapon Case'
hold(O, 1, [(24 * 20, 1.0), (10, 2.0), (2, 2.0)])     # read 20 days ago, then 10 h and 2 h ago
o = [i for i in price_moves.moves('24h', sort='pct', now=NOW)['up']['items'] if i['market_hash_name'] == O]
chk('24 h: a read 20 days old is not its start (nothing older than 48 h): flat in the 24 h, not listed', o == [], o)
o = next(i for i in price_moves.moves('30d', now=NOW)['up']['items'] if i['market_hash_name'] == O)
chk('30 days: that read is in the span: £1.00 -> £2.00', o['from_price'] == 1.0 and o['to_price'] == 2.0, o)

# ── slice 7: a marketplace quoting in dollars (CSFloat: USD; the book in £) ──
from marketplaces import keys  # noqa: E402
keys.save('csfloat', {'api_key': 'test-key-not-real'})
markets.set_fee('csfloat', 2)
db.set_setting('markets.primary', 'csfloat')
C = 'Sticker | Dollar (Holo)'
hold(C, 1, [])
conn = db.connect()
with conn:
    for ago, usd in ((30, 0.12), (5, 0.03)):
        conn.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                     "VALUES (?, 'csfloat', 'ask', NULL, ?, ?, 'USD', 5)", (C, NOW - ago * H, usd))
    conn.execute("INSERT INTO fx_rates (base, quote, rate, source, rate_date, fetched_at) VALUES ('USD','GBP',0.78,'test',?,?)",
                 (time.strftime('%Y-%m-%d', time.gmtime(NOW)), NOW))
conn.close()
cm = price_moves.moves('24h', now=NOW)
c = next((i for i in cm['down']['items'] if i['market_hash_name'] == C), None)
chk('on CSFloat, in £', cm['market'] == 'CSFloat' and cm['currency'] == 'GBP', (cm['market'], cm['currency']))
chk('$0.12 -> $0.03 at 0.78: £0.09 -> £0.02 (the rate is the stored one, not £0.02 / $0.03 = 0.667)',
    c and c['from_price'] == 0.09 and c['to_price'] == 0.02 and c['jump']['from'] == 0.09, c)
chk('-75%, -£0.07 (0.09 x 0.78 ... in £: ($0.03 - $0.12) x 0.78 = -£0.0702)', c and c['pct'] == -75.0 and c['amount'] == -0.07, c)
db.set_setting('markets.primary', 'waxpeer')

# ── slice 8: the newest read on the list, for the header ────────────────
chk('the answer says when the newest read was', price_moves.moves('24h', now=NOW).get('last_read_ts') == NOW - 1 * H)

# ── seam 2: GET /api/price_moves ─────────────────────────────────────────────────
import json  # noqa: E402


def get(path):
    st, _, out = pfapp.dispatch('GET', path, b'', {})
    j = json.loads(out)
    return st, j.get('data', j)


st, r = get('/api/price_moves?span=24h&sort=pct&down_page=2')
chk('GET /api/price_moves: 200, by %, falling page 2', st == 200 and r.get('sort') == 'pct' and r['down']['page'] == 2, st)
st, r = get('/api/price_moves')
chk('no arguments: 24 h by money, page 1', st == 200 and r['span'] == '24h' and r['sort'] == 'money'
    and r['up']['page'] == 1, (st, r.get('span')))
for q in ('span=1y', 'sort=name', 'up_page=x'):
    st, r = get('/api/price_moves?' + q)
    chk(f'{q}: 400 with words', st == 400 and r.get('error'), (st, r))

st, r = get('/api/price_moves')
before = r['down']['total']
st, _, _ = pfapp.dispatch('POST', '/api/view', json.dumps({'hide': 'F11'}).encode(), {'Content-Type': 'application/json'})
st2, r = get('/api/price_moves')
chk('hiding an item (POST /api/view) takes it off the kept answer at once',
    st == 200 and r['down']['total'] == before - 1 and 'F11' not in [i['market_hash_name'] for i in r['down']['items']],
    (st, before, r['down']['total']))
from core import scheduler  # noqa: E402
chk('kept warm by its own job, every 5 minutes', ('moves.warm', 300) in [(n, e) for n, e, _ in scheduler.JOBS])

print('\nall ok' if not fails else f'\n{len(fails)} FAILED')
sys.exit(1 if fails else 0)
