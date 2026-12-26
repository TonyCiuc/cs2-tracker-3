#!/usr/bin/env python3
"""The Moves tab's cards (22 Nov 2026; portfolio/moves_list.py, /api/moves_list), on a throwaway Portfolio,
no network:

  * every held item is a card (one with no price too); a hidden item is not;
  * First seen: from the price on the day the app first found the item (or the nearest day after it with
    one) to its price now, x the copies held; 24 h: price_moves' own move;
  * the filters (words, type, StatTrak, exterior, place, trade, float, pattern, price, move %, account,
    cost), All / Rising / Falling with their counts, the sorts, 24 a page and Show more;
  * a bad sort or direction refused; Home's /api/price_moves unchanged (the route: test_moves_list_ui.py).

    python -X utf8 tools/test_moves_list.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='moves-list-', dir='/var/tmp' if os.path.isdir('/var/tmp') else None)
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
import app as pfapp  # noqa: E402
from marketplaces import markets  # noqa: E402
from portfolio import holdings, moves_list, price_history, price_moves  # noqa: E402

NOW = int(time.time())
H, D = 3600, 86400
A, B = '76561190000000001', '76561190000000002'
markets.set_fee('waxpeer', 6)
db.set_setting('markets.primary', 'waxpeer')
_aid = [0]


def hold(name, qty, reads, first_days, acct=A, storage=0, tradable=1, floats=(), seeds=(), typ=None, cost=1.0):
    """A held item: qty copies on acct (the first `storage` in a Storage Unit), first found first_days ago,
    with its Waxpeer reads [(hours ago, price)]."""
    conn = db.connect()
    with conn:
        conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, type, quantity, status, tradable, marketable, "
                     "created_at, updated_at) VALUES (?,?,?,?,0,'draft',?,1,?,1)",
                     (acct, name, name, typ, tradable, NOW - first_days * D))
        hid = conn.execute('SELECT id FROM holdings WHERE market_hash_name=? AND steamid=?', (name, acct)).fetchone()[0]
        for i in range(qty):
            _aid[0] += 1
            conn.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, last_seen_at, "
                         "in_storage, float, paint_seed, cost, cost_currency, cost_source) VALUES (?,?,?,1,1,1,?,?,?,?,'GBP',?)",
                         (acct, str(_aid[0]), hid, 1 if i < storage else 0, floats[i] if i < len(floats) else None,
                          seeds[i] if i < len(seeds) else None, cost, 'market' if cost is not None else None))
        for ago, price in reads:
            conn.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                         "VALUES (?, 'waxpeer', 'ask', NULL, ?, ?, 'GBP', 5)", (name, NOW - int(ago * H), price))
        holdings.recount(conn, acct, NOW)
    conn.close()


conn = db.connect()
with conn:
    for s, n in ((A, 'alpha'), (B, 'bravo')):
        conn.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                     "VALUES (?, ?, 'active', 1, 1, 1)", (s, n))
conn.close()

# first found 40 days ago at £4.00, £5.00 now: +£1 x 2
AK = 'AK-47 | Redline (Field-Tested)'
hold(AK, 2, [(40 * 24 - 2, 4.0), (20 * 24, 4.5), (30, 4.8), (10, 5.0)], 40, floats=(0.21, 0.35), seeds=(661, 12), typ='Rifle')
# first found 20 days ago, its first price 15 days ago (the nearest day after): £3.00 -> £2.40, x1
ST = 'StatTrak™ M4A1-S | Hyper Beast (Minimal Wear)'
hold(ST, 1, [(15 * 24, 3.0), (5 * 24, 2.7), (2, 2.4)], 20, typ='Rifle', acct=B)
# a case, in a Storage Unit, trade locked, flat
CASE = 'Fever Case'
hold(CASE, 10, [(30 * 24, 0.5), (3, 0.5)], 30, storage=10, tradable=0, typ='Container', cost=None)
# a sticker no marketplace prices
NOPR = 'Sticker | Nobody Prices This'
hold(NOPR, 3, [], 10, typ='Sticker')
# a hidden item
HID = 'Glock-18 | Hidden Away (Field-Tested)'
hold(HID, 1, [(30, 1.0), (2, 2.0)], 10, typ='Pistol')
from portfolio import view as pview  # noqa: E402
conn = db.connect()
with conn:
    conn.execute("INSERT OR REPLACE INTO app_settings (key, value, updated_at) VALUES (?, ?, 1)", (pview.HIDDEN_KEY, json.dumps([HID])))
conn.close()
price_history.rollup(full=True)

# ── the cards ─────────────────────────────────────────────────────────────
full = moves_list.cards('first', now=NOW)
by = {c['market_hash_name']: c for c in full['cards']}
chk('every held item is a card, one with no price too', set(by) == {AK, ST, CASE, NOPR}, sorted(by))
chk('a hidden item is not', HID not in by)
ak = by[AK]
m = ak['move'] or {}
chk('First seen: £4.00 that day -> £5.00 now, x2 = +£2.00, +25%', m.get('amount') == 2.0 and m.get('pct') == 25.0
    and m.get('from_price') == 4.0 and m.get('to_price') == 5.0, m)
chk('its graph: from the first day to now', len(m.get('points') or []) >= 3 and m['points'][-1][0] == NOW, m.get('points'))
chk("the card: copies, worth after fees, first seen, price and its marketplace",
    ak['quantity'] == 2 and ak['worth'] and ak['first_seen'] == NOW - 40 * D and ak['price'] == 5.0 and ak['market'], ak)
chk('its floats and patterns', ak['floats'] == [0.21, 0.35] and ak['patterns'] == [12, 661], (ak['floats'], ak['patterns']))
chk('what it is (from its name while the item list is not read)', ak['type'] == 'rifles' and ak['weapon'] == 'AK-47'
    and ak['wear'] == 'FT', (ak['type'], ak['weapon'], ak['wear']))
s = by[ST]['move'] or {}
chk('no price on the first day: the nearest day after it (15 days ago): £3.00 -> £2.40', s.get('from_price') == 3.0
    and s.get('amount') == -0.6 and s.get('from_day') == price_history.day_of(NOW - 15 * D), s)
chk('StatTrak named', by[ST]['stattrak'] and not by[AK]['stattrak'])
chk('no price: listed, no move', by[NOPR]['price'] is None and by[NOPR]['move'] is None)
chk('a flat item: a move of £0', (by[CASE]['move'] or {}).get('amount') == 0.0, by[CASE]['move'])
chk('the case: in Storage Units, trade locked, a container', by[CASE]['storage'] == 10 and by[CASE]['locked'] == 10
    and by[CASE]['type'] == 'containers', (by[CASE]['storage'], by[CASE]['locked'], by[CASE]['type']))
chk('costs: what was recorded, and "No cost recorded"', {x['label'] for x in by[CASE]['costs']} == {moves_list.NO_COST}
    and moves_list.NO_COST not in {x['label'] for x in ak['costs']}, (by[CASE]['costs'], ak['costs']))
chk('accounts by name', [a['name'] for a in by[ST]['accounts']] == ['bravo'], by[ST]['accounts'])

# 24 h: price_moves' own move
day = moves_list.cards('24h', now=NOW)
d24 = {c['market_hash_name']: c['move'] for c in day['cards']}
pm = price_moves.moves('24h', now=NOW)
pmv = {i['market_hash_name']: i['amount'] for i in pm['up']['items'] + pm['down']['items']}
chk("24 h: the same move as Home's Biggest moves", all((d24.get(n) or {}).get('amount') == a for n, a in pmv.items()) and pmv,
    (pmv, {n: (v or {}).get('amount') for n, v in d24.items()}))

# ── a page: filters, directions, sorts ─────────────────────────────────────
def names(**k):
    p = moves_list.page(now=NOW, **k)
    return [c['market_hash_name'] for c in p['items']], p


got, p = names()
chk('All: counts of all, rising, falling', p['counts'] == {'all': 4, 'up': 1, 'down': 1}, p['counts'])
chk('by the move in £: the biggest first, no move last', got[:2] == [AK, ST] and set(got[2:]) == {CASE, NOPR}, got)
chk('Rising', names(direction='up')[0] == [AK])
chk('Falling', names(direction='down')[0] == [ST])
chk('words', names(f={'q': 'redline'})[0] == [AK])
chk('type', set(names(f={'types': ['rifles']})[0]) == {AK, ST})
chk('StatTrak', names(f={'cat': 'stattrak'})[0] == [ST])
chk('Normal', ST not in names(f={'cat': 'normal'})[0])
chk('exterior', names(f={'wears': ['MW']})[0] == [ST])
chk('Storage Units', names(f={'place': 'storage'})[0] == [CASE])
chk('inventory', CASE not in names(f={'place': 'inventory'})[0])
chk('trade locked', names(f={'trade': 'locked'})[0] == [CASE])
chk('float range: a copy in it', names(f={'flo': '0.3', 'fhi': '0.4'})[0] == [AK] and names(f={'flo': '0.5'})[0] == [])
chk('pattern', names(f={'pattern': '661'})[0] == [AK])
chk('price now', names(f={'lo': '1', 'hi': '4'})[0] == [ST])
chk('move %', names(f={'mlo': '10'})[0] == [AK] and names(f={'mhi': '-10'})[0] == [ST])
chk('account', names(f={'accounts': [B]})[0] == [ST])
chk('cost', names(f={'costs': [moves_list.NO_COST]})[0] == [CASE] and set(names(f={'costs': ['Steam Market']})[0]) == {AK, ST, NOPR})
chk('the counts follow the filters', names(f={'types': ['rifles']})[1]['counts'] == {'all': 2, 'up': 1, 'down': 1})
chk('by name', names(sort='name')[0] == sorted([AK, ST, CASE, NOPR], key=str.lower))
chk('by price', names(sort='price')[0][:3] == [AK, ST, CASE])
chk('newest first seen', names(sort='first')[0] == [NOPR, ST, CASE, AK])
first, p = names(limit=2)
more, p2 = names(limit=2, offset=2)
chk('a page, then Show more', len(first) == 2 and p['more'] and len(more) == 2 and not p2['more'] and not set(first) & set(more))
fa = p['facets']
chk('the filters offer what you hold', {x['id'] for x in fa['types']} == {'rifles', 'containers', 'stickers'}
    and {x['id'] for x in fa['accounts']} == {A, B} and fa['floats'] and fa['patterns'], fa['types'])
for bad in ({'sort': 'nope'}, {'direction': 'sideways'}):
    try:
        moves_list.page(now=NOW, **bad)
        chk(f'refused: {bad}', False)
    except ValueError:
        chk(f'refused: {bad}', True)

# the route (/api/moves_list) is checked through the server by test_moves_list_ui.py
chk("Home's /api/price_moves answer unchanged: up and down pages", set(pm) >= {'up', 'down', 'span', 'market', 'basis'})

print('\nall ok' if not fails else f'\n{len(fails)} FAILED')
sys.exit(1 if fails else 0)
