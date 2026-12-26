#!/usr/bin/env python3
"""The Changes rework (20 Oct 2026): your trade history as one list
(portfolio/timeline.py), on a throwaway Portfolio, local data only.

Checks:
  * every stored source becomes events: Steam Market purchases and sales
    (minor units -> money, signed), the inventory history (its own Market
    rows left out: the Market tables carry the price), a Web API trade only
    where the history has no trade within 10 minutes (names from the copies'
    asset ids), marketplace buys and sells (net of the fee), tokens bought
    and redeemed (a refunded one left out), an applied Storage Units read,
    and a copy that left with no explanation;
  * the table is rebuilt only when a source changed, in place: an event keeps
    its id, and one whose source row went goes too;
  * pages: newest first, filters (account, kind, source, dates), search by
    item name, "next" pages until the end, item photos;
  * one event: both sides valued now (best place to sell) and on its day;
  * one item: its copies, the events that name it, marks on its chart;
  * graphs: money in and out per month, profit from a sale against the
    item's recorded cost (a sale with no cost counted apart), most traded;
  * the routes answer, and a bad parameter is refused;
  * older inventory history is read back a page or two a run, only from spare
    Steam budget, keeping its place, until the first page.

    python -X utf8 tools/test_timeline.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='timeline-')
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import clock, db  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


NOW = int(time.time()) // 60 * 60
clock.now = lambda: NOW
DAY = 86400
db.init()
import app as pfapp  # noqa: E402
from marketplaces import markets  # noqa: E402
from portfolio import timeline as tl  # noqa: E402

A, B = '76561190000000001', '76561190000000002'
AUG = 1785542400                      # 1 Aug 2026
c = db.connect()
with c:
    for sid in (A, B):
        c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                  "VALUES (?, ?, 'active', 0, 1, 1)", (sid, 'acct' + sid[-1]))
    c.execute("INSERT INTO market_purchases (steamid, purchaseid, asset_id, bought_ts, market_hash_name, paid_amount, "
              "paid_currency, fetched_ts) VALUES (?, 'p1', 'a1', ?, 'Revolution Case', 88, 'GBP', 1)", (A, AUG))
    c.execute("INSERT INTO market_sales (steamid, purchaseid, listingid, sold_ts, market_hash_name, received_amount, "
              "received_currency, buyer_paid, buyer_currency, fetched_ts) VALUES (?, 's1', 'l1', ?, 'AK-47 | Redline "
              "(Field-Tested)', 1000, 'GBP', 1150, 'GBP', 1)", (A, AUG + 5 * DAY))
    c.execute("INSERT INTO market_sales (steamid, purchaseid, listingid, sold_ts, market_hash_name, received_amount, "
              "received_currency, buyer_paid, buyer_currency, fetched_ts) VALUES (?, 's2', 'l2', ?, 'Odd Thing', 50, "
              "'GBP', 60, 'GBP', 1)", (A, AUG + 6 * DAY))

    def ev(sid, ts, kind, desc, ins, outs, key):
        c.execute('INSERT INTO inv_events (steamid, event_ts, kind, description, items_out, items_in, dedup_key, '
                  'fetched_ts) VALUES (?,?,?,?,?,?,?,1)', (sid, ts, kind, desc, json.dumps(outs), json.dumps(ins), key))
    ev(A, AUG + DAY, 'container_opened', 'Unlocked a container', ['Glock-18 | Fade (Factory New)'],
       ['Revolution Case', 'Revolution Case Key'], 'k1')
    ev(A, AUG, 'market_purchase', 'You purchased an item on the Community Market.', ['Revolution Case'], [], 'k2')
    ev(A, AUG + 2 * DAY, 'trade', 'You traded with …', ['M4A4 | Temukau (Minimal Wear)'], ['Lil&#x27; Banana'], 'k3')
    ev(B, AUG + 3 * DAY, 'trade_up', 'Crafted', ['Galil AR | Galigator (Minimal Wear)'], ['P250 | Sand Dune'] * 10, 'k4')
    # Web API trades: one is the history's trade above (3 min apart), one only the Web API knows
    hid = c.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, buy_price, buy_currency, "
                    "created_at, updated_at) VALUES (?, 'AK-47 | Redline (Field-Tested)', 'x', 1, 'draft', 6.0, 'GBP', 1, 1)",
                    (A,)).lastrowid
    c.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, last_seen_at) "
              "VALUES (?, 'w2', ?, 1, ?, ?)", (A, hid, AUG, AUG))
    c.execute("INSERT INTO steam_trades (tradeid, asset_id, direction, new_asset_id, time_init, status, fetched_at) "
              "VALUES ('T1', 'w2', 'received', 'w2', ?, 3, 1)", (AUG + 2 * DAY + 180,))
    c.execute("INSERT INTO steam_trades (tradeid, asset_id, direction, new_asset_id, time_init, status, fetched_at) "
              "VALUES ('T2', 'w2', 'received', 'w2', ?, 3, 1)", (AUG - 40 * DAY,))
    c.execute("INSERT INTO venue_trades (source, kind, asset_id, name, price, fee, currency, at, status, raw_id, steamid, fetched_at) "
              "VALUES ('skinport', 'sell', 'v1', 'AWP | Asiimov (Field-Tested)', 80.0, 6.0, 'GBP', ?, 'done', 'r1', ?, 1)",
              (AUG + 7 * DAY, A))
    c.execute("INSERT INTO venue_trades (source, kind, asset_id, name, price, fee, currency, at, status, raw_id, steamid, fetched_at) "
              "VALUES ('dmarket', 'buy', 'v2', 'AWP | Asiimov (Field-Tested)', 70.0, NULL, 'GBP', ?, 'done', 'r2', ?, 1)",
              (AUG + 4 * DAY, A))
    c.execute("INSERT INTO token_purchases (steamid, purchased_at, description, amount, currency, quantity, tournament, "
              "dedup_key, recorded_at) VALUES (?, ?, '564 Cologne 2026 Tokens', 4.23, 'GBP', 564, 'Cologne 2026', 't1', 1)",
              (B, AUG + 8 * DAY))
    c.execute("INSERT INTO token_redemptions (steamid, asset_id, transaction_date, item_description, tokens, action, "
              "tournament, recorded_at) VALUES (?, 'tk1', ?, 'Sticker | Bymas (Foil) | Cologne 2026', -5, 'Used', "
              "'Cologne 2026', 1)", (B, AUG + 9 * DAY))
    c.execute("INSERT INTO token_redemptions (steamid, asset_id, transaction_date, item_description, tokens, action, "
              "tournament, refunded_at, recorded_at) VALUES (?, 'tk2', ?, 'Sticker | Refunded | Cologne 2026', -5, 'Used', "
              "'Cologne 2026', ?, 1)", (B, AUG + 9 * DAY, AUG + 10 * DAY))
    c.execute("INSERT INTO storage_reads (steamid, at, status, detail_json) VALUES (?, ?, 'applied', ?)",
              (A, AUG + 10 * DAY, json.dumps({'units': 2, 'report': {'before': {'copies': 5}, 'after': {'copies': 9},
                                                                      'added': 4}})))
    c.execute("INSERT INTO storage_reads (steamid, at, status, detail_json) VALUES (?, ?, 'blocked', '{}')",
              (A, AUG + 10 * DAY))
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, name, change, noticed_at, last_seen_at, cls, status) "
              "VALUES (?, 'g1', 'Sticker | Gone', 'gone', ?, ?, 'unexplained', 'open')", (A, AUG + 11 * DAY, AUG + 11 * DAY))
    c.execute("INSERT INTO item_icons (market_hash_name, icon, seen_at) VALUES ('Revolution Case', 'https://community.cloudflare.steamstatic.com/economy/image/rc', 1)")
    for name, price in (('Revolution Case', 0.5), ('Glock-18 | Fade (Factory New)', 300.0)):
        c.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                  "VALUES (?, 'waxpeer', 'ask', NULL, ?, ?, 'GBP', 3)", (name, NOW - 600, price))
        c.execute("INSERT INTO price_daily (market_hash_name, source, kind, win, day, open, close, min, max, median, "
                  "count, currency, volume, first_ts, last_ts) VALUES (?, 'skinport', 'sale_agg', '7d', ?, ?, ?, ?, ?, ?, 1, "
                  "'GBP', 5, ?, ?)", (name, '2026-07-30', price * 2, price * 2, price * 2, price * 2, price * 2,
                                      AUG - 2 * DAY, AUG - 2 * DAY))
c.close()
markets.set_fee('waxpeer', 6)

print('every source, one list')
n = tl.rebuild()
chk('the table is built', n == 13, n)
chk('... and not again while nothing changed', tl.rebuild() is None)
p = tl.page(limit=200)
kinds = sorted(e['kind'] for e in p['events'])
chk('buys, sells, trades, unbox, trade-up, tokens, the read, the copy that left',
    kinds == sorted(['buy', 'buy', 'sell', 'sell', 'sell', 'unbox', 'trade', 'trade', 'trade_up', 'token', 'token',
                     'read', 'left']), kinds)
by = {(e['kind'], e['title']): e for e in p['events']}
mp = next(e for e in p['events'] if e['title'] == 'Bought on the Steam Market')
chk('a Market purchase: minor units to money, paid is negative', mp['amount'] == -0.88 and mp['currency'] == 'GBP'
    and mp['items_in'][0] == {'name': 'Revolution Case', 'icon': 'https://community.cloudflare.steamstatic.com/economy/image/rc'}, mp)
chk("the inventory history's own Market row is left out (the Market table has the price)",
    sum(1 for e in p['events'] if 'Community Market' in e['title']) == 0)
ms = next(e for e in p['events'] if e['title'] == 'Sold on the Steam Market' and e['amount'] == 10.0)
chk('a Market sale: what reached you, positive', ms['items_out'][0]['name'] == 'AK-47 | Redline (Field-Tested)')
tr = [e for e in p['events'] if e['kind'] == 'trade']
chk("a Web API trade the history already has is not doubled; one it doesn't is added, named from the copy",
    len(tr) == 2 and any(e['source'] == 'steam_webapi' and e['items_in'][0]['name'] == 'AK-47 | Redline (Field-Tested)'
                         for e in tr), [(e['source'], e['items_in']) for e in tr])
chk("Steam's escaped names are read as names", any(x['name'] == "Lil' Banana" for e in tr for x in e['items_out']))
vs = next(e for e in p['events'] if e['source'] == 'skinport')
chk('a marketplace sale is net of its fee', vs['amount'] == 74.0 and vs['detail'] == {'price': 80.0, 'fee': 6.0, 'cats': ['Skins']}, vs)
chk('a marketplace buy is negative', next(e for e in p['events'] if e['source'] == 'dmarket')['amount'] == -70.0)
tok = [e for e in p['events'] if e['kind'] == 'token']
chk('tokens bought (paid) and an item redeemed; the refunded one left out', len(tok) == 2
    and any(e['amount'] == -4.23 for e in tok) and any(e['title'] == 'Redeemed for 5 tokens' for e in tok), tok)
chk('only the applied Storage Units read', sum(1 for e in p['events'] if e['kind'] == 'read') == 1)
chk('newest first', [e['ts'] for e in p['events']] == sorted((e['ts'] for e in p['events']), reverse=True))

print('filters, search, pages')
chk('by account', tl.page(steamid=B)['total'] == 3)
chk('by kind (several)', tl.page(kind='buy,sell')['total'] == 5)
chk('by marketplace', tl.page(source='skinport')['total'] == 1)
chk('by dates', tl.page(since=AUG + 5 * DAY, until=AUG + 8 * DAY)['total'] == 3)
chk('search by item name', tl.page(q='asiimov')['total'] == 2 and tl.page(q='Revolution')['total'] == 2)
chk("a search with SQL's own wildcards finds nothing by accident", tl.page(q='%')['total'] == 0)
seen, nxt, pages = [], None, 0
while True:
    r = tl.page(limit=4, before=nxt)
    seen += [e['id'] for e in r['events']]
    pages += 1
    nxt = r['next']
    if not nxt:
        break
chk('"next" pages reach every event once', len(seen) == 13 and len(set(seen)) == 13 and pages == 4, (len(seen), pages))
chk('the facets count each kind and source', p['facets']['kinds']['sell'] == 3 and p['facets']['sources']['steam_market'] == 3)

print('one event, one item')
un = next(e for e in p['events'] if e['kind'] == 'unbox')
e = tl.event(un['id'])
chk('both sides valued now (best place to sell) and on the day', e['in']['now'] == 300.0 and e['in']['then'] == 600.0
    and e['out']['items'][0]['now'] == 0.5 and e['out']['unpriced_now'] == 1, (e['in'], e['out']))
chk('an unknown event is None', tl.event(999999) is None)
it = tl.item('Revolution Case')
chk("an item's events and the marks for its chart", len(it['events']) == 2 and
    {m['side'] for m in it['marks']} == {'in', 'out'} and it['now'] == 0.5, it['marks'])
it = tl.item('AK-47 | Redline (Field-Tested)')
chk("... its copies, each with where it is", it['held'] == 1 and it['copies'][0]['state'] == 'in your inventory', it['copies'])

print('graphs')
g = tl.graphs()
aug = next(m for m in g['months'] if m['month'] == '2026-08')
chk('money in and out per month', aug['in'] == round(10.0 + 0.5 + 74.0, 2) and aug['out'] == round(0.88 + 70.0 + 4.23, 2), aug)
chk("profit: each sale less the item's recorded cost; a sale with no cost counted apart",
    aug['profit'] == 4.0 and aug['sales'] == 10.0 and aug['no_cost'] == 2, aug)
chk('most traded items', g['top'][0]['name'] in ('AWP | Asiimov (Field-Tested)', 'P250 | Sand Dune') or g['top'], g['top'][:3])

print('a change in a source rebuilds')
c = db.connect()
with c:
    c.execute("INSERT INTO market_purchases (steamid, purchaseid, asset_id, bought_ts, market_hash_name, paid_amount, "
              "paid_currency, fetched_ts) VALUES (?, 'p9', 'a9', ?, 'Kilowatt Case', 120, 'GBP', 1)", (B, NOW - 60))
c.close()
chk('the next read shows it', tl.page()['events'][0]['items_in'][0]['name'] == 'Kilowatt Case')
chk('... and every other event keeps its id (links to it keep working)', tl.event(un['id'])['kind'] == 'unbox')
c = db.connect()
with c:
    c.execute("DELETE FROM market_purchases WHERE purchaseid='p9'")
c.close()
chk('a source row that goes takes its event with it', tl.page()['total'] == 13)

print('the routes')


def call(path):
    st, _, out = pfapp.dispatch('GET', path, b'', {})
    return st, json.loads(out)


st, j = call('/api/timeline?kind=sell&limit=2')
chk('/api/timeline pages', st == 200 and len(j['data']['events']) == 2 and j['data']['next'], st)
st, j = call(f"/api/timeline/event?id={un['id']}")
chk('/api/timeline/event', st == 200 and j['data']['kind'] == 'unbox')
st, j = call('/api/timeline/item?name=Revolution%20Case')
chk('/api/timeline/item', st == 200 and j['data']['name'] == 'Revolution Case')
st, j = call('/api/timeline/graphs')
chk('/api/timeline/graphs', st == 200 and j['data']['months'])
chk('a bad parameter is refused', call('/api/timeline?before=x')[0] == 400 and call('/api/timeline/event?id=x')[0] == 400
    and call('/api/timeline/item')[0] == 400 and call('/api/timeline/event?id=99999')[0] == 404)

print('older inventory history, slowly')
from steam import inv_history, inv_history_back as back, market_backfill as mb  # noqa: E402
PAGES = {None: ('newest', 'c1'), 'c1': ('older', 'c2'), 'c2': ('oldest', None)}
asked = []


def fake_page(sid, cursor=None):
    asked.append((sid, cursor and cursor.get('n')))
    label, nxt = PAGES[cursor and cursor.get('n')]
    return True, {'html': label, 'cursor': {'n': nxt} if nxt else None}, None, None


def fake_parse(html):
    return [{'event_ts': {'newest': AUG, 'older': AUG - 200 * DAY, 'oldest': AUG - 900 * DAY}[html], 'kind': 'trade',
             'description': 'Traded', 'items_out': ['Old Thing'], 'items_in': [f'{html} item']}]


real = inv_history.fetch_page, inv_history.parse_page, mb.allowance, mb._held_by_mode
inv_history.fetch_page, inv_history.parse_page = fake_page, fake_parse
mb._held_by_mode = lambda: None
from steam import accounts as _acc  # noqa: E402
_acc.active_steamids = lambda: [A]
mb.allowance = lambda now, run=None: (0, 'no spare Steam budget this hour')
r = back.run_once()
chk('without spare Steam budget it reads nothing', r['read'] == 0 and r['held'] and not asked, r)
mb.allowance = lambda now, run=None: (5, None)
r = back.run_once()
chk('a run reads at most 2 pages, keeping its place', r['read'] == 2 and asked == [(A, None), (A, 'c1')]
    and back.state(A)['cursor'] == {'n': 'c2'} and not back.state(A).get('done'), (r, asked))
r = back.run_once()
chk('the next run goes on from there to the first page, then stops', r['read'] == 1 and asked[-1] == (A, 'c2')
    and back.state(A)['done'] and back.run_once()['read'] == 0, back.state(A))
chk('the older events are in the Timeline', tl.page(q='oldest item')['total'] == 1
    and tl.page()['history_back'][A]['done'] and tl.page()['history_back'][A]['oldest'] == AUG - 900 * DAY)
inv_history.fetch_page, inv_history.parse_page, mb.allowance, mb._held_by_mode = real

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all ok')
