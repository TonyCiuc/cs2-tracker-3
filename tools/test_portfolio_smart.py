#!/usr/bin/env python3
"""Portfolio Smart (23 Nov 2026; portfolio/portfolio_smart.py), on a throwaway Portfolio, no network:

  * the shelves: Sell NOW! (Sell, 20%+ over usual, sales turning down), Good Sell (other Sells), Hold (the rest,
    with its reason); profit never changes a shelf;
  * only paid-for copies show; unboxed / not recorded ones are hidden and counted, and shown with all=1;
  * profit after fees against the recorded cost, "no cost" otherwise; a fully locked item after the sellable;
  * the sorts, 24 a shelf, a bad sort refused; Market Smart's sales turn figure.

    python -X utf8 tools/test_portfolio_smart.py
"""
import atexit
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='pf-smart-', dir='/var/tmp' if os.path.isdir('/var/tmp') else None)
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets'),
                   'CS2T_SMART_JSON': os.path.join(TMP, 'smart.json')})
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
from portfolio import holdings, portfolio_smart as ps, price_history, smart  # noqa: E402

NOW = int(time.time())
H, D = 3600, 86400
A = '76561190000000001'
markets.set_fee('waxpeer', 6)
db.set_setting('markets.primary', 'waxpeer')
_aid = [0]


def hold(name, copies, price, tradable=1):
    """copies: [(cost_source, cost)]: 'market' = Steam Market (paid), None = not recorded (hidden)."""
    conn = db.connect()
    with conn:
        conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, type, quantity, status, tradable, marketable, "
                     "created_at, updated_at) VALUES (?,?,?,'Rifle',0,'draft',?,1,?,1)", (A, name, name, tradable, NOW - 20 * D))
        hid = conn.execute('SELECT id FROM holdings WHERE market_hash_name=?', (name,)).fetchone()[0]
        for src, cost in copies:
            _aid[0] += 1
            conn.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, last_seen_at, "
                         "in_storage, cost, cost_currency, cost_source) VALUES (?,?,?,1,1,1,0,?,'GBP',?)",
                         (A, str(_aid[0]), hid, cost, src))
        conn.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                     "VALUES (?, 'waxpeer', 'ask', NULL, ?, ?, 'GBP', 5)", (name, NOW - 2 * H, price))
        holdings.recount(conn, A, NOW)
    conn.close()


conn = db.connect()
with conn:
    conn.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                 "VALUES (?, 'alpha', 'active', 1, 1, 1)", (A,))
conn.close()

HOT, SELL, KEEP, MIX, FREE, LOCK = ('AK-47 | Hot (Field-Tested)', 'AWP | Sell (Field-Tested)', 'M4A4 | Keep (Field-Tested)',
                                    'FAMAS | Mixed (Field-Tested)', 'MP9 | Unboxed (Field-Tested)', 'SG 553 | Locked (Field-Tested)')
hold(HOT, [('market', 4.0)], 10.0)
hold(SELL, [('market', 20.0)], 10.0)
hold(KEEP, [('market', None)], 5.0)
hold(MIX, [('market', 1.0), (None, None), (None, None)], 3.0)
hold(FREE, [(None, None)], 2.0)
hold(LOCK, [('market', 1.0)], 6.0, tradable=0)
price_history.rollup(full=True)


def ent(sell='wait', level=None, turn=None, n30=10, sell_head='Wait: near its usual', buy_head='Wait', win=True):
    w = {'best_sell': {'id': 'csfloat', 'label': 'CSFloat', 'price': 10.0, 'net': 9.8, 'fee_pct': 2, 'url': 'https://csfloat.com/x'},
         'v90': 7.0, 'n7': 12, 'n90': 60} if win else {}
    return {**w, 'shelves': [], 'buy': {'action': 'wait', 'headline': buy_head}, 'sell': {'action': sell, 'headline': sell_head},
            'level_pct': level, 'gap_pct': None, 'sales_trend_pct': turn, 'n30': n30}


ENTS = {HOT: ent('sell', 35, -4), SELL: ent('sell', 35, 2), KEEP: ent(sell_head='Hold: still rising'),
        MIX: ent('sell', 10, -1), LOCK: ent('sell', 40, -9)}
OLD = ent('sell', 40, -9, win=False)   # an older smart.json: no best-sell fields -> Watch, never Sell window
real_load, real_held = smart.load_entries, smart.held_all
smart.load_entries = lambda: ENTS

# ── the shelves ───────────────────────────────────────────────────────────
p = ps.page(now=NOW)
sh = {k: [c['market_hash_name'] for c in v['items']] for k, v in p['shelves'].items()}
chk('Sell NOW!: a Sell, 20%+ over usual, sales turning down', set(sh['now']) == {HOT, LOCK}, sh)
chk('Good Sell: the other Sells (over usual but still rising; not 20% over)', set(sh['good']) == {SELL, MIX}, sh)
chk('an older smart.json (no best sell fields) is never Sell window', ps.tier(OLD) == 'good' and ps.tier({**ENTS[HOT], 'n7': 5}) == 'good' and ps.tier({**ENTS[HOT], 'sales_trend_pct': -2}) == 'good')
chk('fees: net under 10% over usual is Watch', ps.tier({**ENTS[HOT], 'v90': 9.5}) == 'good')
chk('Hold: the rest', sh['hold'] == [KEEP], sh)
keep = p['shelves']['hold']['items'][0]
chk('Hold says why', keep['reason'] == 'Hold: still rising', keep['reason'])
chk('a locked item: after the sellable, marked locked', sh['now'][-1] == LOCK and p['shelves']['now']['items'][-1]['locked'])

# ── which copies show ─────────────────────────────────────────────────────
by = {c['market_hash_name']: c for v in p['shelves'].values() for c in v['items']}
chk('an unboxed / not recorded item is hidden', FREE not in by)
chk('a mixed item shows only its paid copy', by[MIX]['quantity'] == 1 and by[MIX]['hidden_copies'] == 2, by[MIX])
chk('the note counts what is hidden: 1 item, 3 copies', p['hidden'] == {'items': 1, 'copies': 3}, p['hidden'])
alls = ps.page(now=NOW, show_hidden=True)
names_all = {c['market_hash_name'] for v in alls['shelves'].values() for c in v['items']}
chk('all=1: the unboxed item too, on Hold (no call)', FREE in names_all and
    alls['shelves']['hold']['items'][-1]['reason'] in ('No call yet', 'Wait'), alls['shelves']['hold']['items'])
chk('all=1: the mixed item counts all 3 copies', {c['market_hash_name']: c for v in alls['shelves'].values()
                                                 for c in v['items']}[MIX]['quantity'] == 3)

# ── profit ────────────────────────────────────────────────────────────────
smart.held_all = lambda: {HOT: {'qty': 1, 'cost': 4.0, 'costed': 1}, SELL: {'qty': 1, 'cost': 20.0, 'costed': 1},
                          KEEP: {'qty': 1, 'cost': None, 'costed': 0}, MIX: {'qty': 3, 'cost': 1.0, 'costed': 1},
                          LOCK: {'qty': 1, 'cost': 1.0, 'costed': 1}}
p = ps.page(now=NOW)
by = {c['market_hash_name']: c for v in p['shelves'].values() for c in v['items']}
chk('profit after fees vs cost: worth less £4', by[HOT]['profit'] == round(by[HOT]['worth'] - 4.0, 2) and by[HOT]['profit'] > 0,
    by[HOT])
chk('a loss stays on its shelf (profit never moves it)', by[SELL]['profit'] < 0 and by[SELL]['shelf'] == 'good', by[SELL])
chk('no cost recorded', by[KEEP]['no_cost'] and by[KEEP]['profit'] is None)
chk('profit %', by[HOT]['profit_pct'] == round(by[HOT]['profit'] / 4.0 * 100, 1), by[HOT]['profit_pct'])

# ── sorts and paging ──────────────────────────────────────────────────────
good = lambda s: [c['market_hash_name'] for c in ps.page(now=NOW, sort=s)['shelves']['good']['items']]  # noqa: E731
chk('strongest first: furthest over usual', good('strength') == [SELL, MIX], good('strength'))
chk('by profit £', good('money') == [MIX, SELL], good('money'))
chk('by name', good('name') == sorted([SELL, MIX], key=str.lower))
one = ps.page(now=NOW, limit=1)['shelves']['good']
chk('a shelf: first `limit`, then Show more', len(one['items']) == 1 and one['more'] and one['total'] == 2)
chk('words', [c['market_hash_name'] for v in ps.page(now=NOW, f={'q': 'mixed'})['shelves'].values() for c in v['items']] == [MIX])
try:
    ps.page(now=NOW, sort='nope')
    chk('a bad sort refused', False)
except ValueError:
    chk('a bad sort refused', True)

# ── Market Smart's own pieces ─────────────────────────────────────────────
chk('sales turn: this week under the month', smart.sales_turn({'v7_median': 9, 'v30_median': 10, 'v7_volume': 5}) == -10.0)
chk('sales turn: too few sales', smart.sales_turn({'v7_median': 9, 'v30_median': 10, 'v7_volume': 2}) is None)
chk('no call yet: Hold', ps.tier(None) == 'hold' and ps.reason(None) == 'No call yet')
smart.load_entries, smart.held_all = real_load, real_held
import json  # noqa: E402
with open(os.environ['CS2T_SMART_JSON'], 'w') as f:
    json.dump({'at': 123, 'entries': {HOT: ENTS[HOT]}}, f)
smart._SAVED['read'] = 0          # the pages above read it (no file yet): kept a minute
chk('the saved calls are read from smart.json', smart.load_entries().get(HOT) and smart.entries_at() == 123)

print('\nall ok' if not fails else f'\n{len(fails)} FAILED')
sys.exit(1 if fails else 0)
