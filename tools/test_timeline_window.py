#!/usr/bin/env python3
"""Platform redesign, step 4 (20 Oct 2026; the owner's Q5/Q11/Q13): Changes is
your history only (portfolio/timeline.py), on a throwaway Portfolio, local
data only.

Checks:
  * filters: by category, in or out, a known price; trade offers are events,
    with their state (a filter of their own); a bad value is refused;
  * one event's window: each item's price that day is the recorded one, the
    day and the marketplace named (the primary marketplace's first, another
    one's named, the nearest earlier day within a week), else "not
    recorded"; today's price is apart from it, never shown as that day's;
    a trade of 12 items is one event listing all 12 with their photos;
  * each copy it moved, by asset id (its own record's, or Steam's history
    matched to the inventory reads): wear, float, Pattern, stickers and
    charms, its cost and where it is now; accounts are never mixed;
  * the answer about each copy: "Answered automatically" (marked by
    auto_answers, and by migration 29 for the answers made before), Undo,
    and once undone the answers to choose (a copy not in the workbook stops
    counting, and counts again when kept); one settled by a Storage Units
    read has no Undo here; an answer you give yourself is "yours";
  * a CSFloat sales CSV records the sale on a copy already answered "traded"
    by itself, CSFloat's fee taken off;
  * the routes pass the new filters.

    python -X utf8 tools/test_timeline_window.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='tlwin-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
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
from portfolio import auto_answers, confirmations, csvio, holdings, timeline as tl, venues  # noqa: E402

A, B = '76561190000000001', '76561190000000002'
AUG = 1785542400                      # 1 Aug 2026, 00:00 UTC
KNIFE, AK, STICKER, CASE = '★ Karambit | Fade (Factory New)', 'AK-47 | Redline (Field-Tested)', 'Sticker | Bymas', 'Kilowatt Case'
c = db.connect()
with c:
    for sid in (A, B):
        c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                  "VALUES (?, ?, 'active', 0, 1, 1)", (sid, 'acct' + sid[-1]))

    def ev(sid, ts, kind, desc, ins, outs, key):
        c.execute('INSERT INTO inv_events (steamid, event_ts, kind, description, items_out, items_in, dedup_key, '
                  'fetched_ts) VALUES (?,?,?,?,?,?,?,1)', (sid, ts, kind, desc, json.dumps(outs), json.dumps(ins), key))

    def copy(sid, aid, name, present=1, **kw):
        hid = holdings.holding_for(c, sid, name, NOW)
        cols = {'steamid': sid, 'asset_id': aid, 'holding_id': hid, 'present': present, 'first_seen_at': AUG,
                'last_seen_at': NOW, **kw}
        c.execute(f"INSERT INTO holding_assets ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                  list(cols.values()))
        return hid

    def price_day(name, source, day, price):
        c.execute("INSERT INTO price_daily (market_hash_name, source, kind, win, day, open, close, min, max, median, "
                  "count, currency, volume, first_ts, last_ts) VALUES (?, ?, 'sale_agg', '7d', ?, ?, ?, ?, ?, ?, 1, "
                  "'GBP', 5, 1, 1)", (name, source, day, price, price, price, price, price))

    # a trade on 10 Aug: the knife went out, the AK came in (Steam's history; the reads saw both copies)
    T = AUG + 9 * DAY + 3600
    ev(A, T, 'trade', 'You traded with …', [AK], [KNIFE], 'k1')
    copy(A, 'knife1', KNIFE, present=0, float=0.0123456, paint_seed=412, cost=900.0, cost_currency='GBP',
         cost_source='typed')
    copy(A, 'ak1', AK, float=0.25, paint_seed=7, cost=None,
         applied=json.dumps({'stickers': [{'name': 'Sticker | Bymas'}], 'charms': [{'name': 'Charm | Lil Ava'}]}))
    copy(B, 'ak1', AK, float=0.99, paint_seed=1)          # the same asset id on another account: never mixed in
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, last_seen_at, cls, "
              "evidence, status) VALUES (?, 'knife1', NULL, ?, 'gone', ?, ?, 'traded', ?, 'open')",
              (A, KNIFE, T + 600, T - 60, json.dumps({'source': 'inventory_history', 'kind': 'trade', 'at': T,
                                                      'steam_says': 'You traded with …'})))
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, cls, evidence, "
              "status) VALUES (?, 'ak1', NULL, ?, 'arrived', ?, 'no_cost', ?, 'info')",
              (A, AK, T + 600, json.dumps({'source': 'inventory_history', 'kind': 'trade', 'at': T})))
    # prices: the knife that day on DMarket only (Skinport is primary); the AK 3 days before on Skinport and
    # CSFloat (the primary first); today's prices differ from both
    price_day(KNIFE, 'dmarket', '2026-08-10', 1000.0)
    price_day(AK, 'csfloat', '2026-08-07', 11.0)
    price_day(AK, 'skinport', '2026-08-07', 12.0)
    for name, p in ((KNIFE, 1500.0), (AK, 20.0), (CASE, 0.9)):
        c.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                  "VALUES (?, 'skinport', 'ask', NULL, ?, ?, 'GBP', 3)", (name, NOW - 600, p))
    # a case bought on the Steam Market on 1 Aug (its copy not in the 5 Aug workbook), and a price only 9 days before
    c.execute("INSERT INTO market_purchases (steamid, purchaseid, asset_id, bought_ts, market_hash_name, paid_amount, "
              "paid_currency, fetched_ts) VALUES (?, 'p1', 'case1', ?, ?, 88, 'GBP', 1)", (A, AUG + 3600, CASE))
    copy(A, 'case1', CASE, review='pending')
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, cls, status) "
              "VALUES (?, 'case1', NULL, ?, 'unregistered', ?, 'unregistered', 'open')", (A, CASE, AUG + 7200))
    price_day(CASE, 'skinport', '2026-07-23', 0.5)
    # twelve stickers from one trade
    ev(A, AUG + 20 * DAY, 'trade', 'You traded with …', [STICKER] * 12, [], 'k2')
    c.execute("INSERT INTO item_icons (market_hash_name, icon, seen_at) VALUES (?, 'https://community.cloudflare.steamstatic.com/economy/image/st', 1)", (STICKER,))
    # trade offers: one accepted (incoming), one declined (sent)
    for oid, inc, state, give, get in (('o1', 1, 3, [], [{'assetid': '9', 'name': CASE, 'amount': 1}]),
                                       ('o2', 0, 7, [{'assetid': '8', 'name': KNIFE, 'amount': 1}], [])):
        c.execute("INSERT INTO trade_offers (steamid, offer_id, incoming, partner, state, items_give, items_get, "
                  "time_created, time_updated, first_seen_at, last_seen_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (A, oid, inc, '76561190000009999', state, json.dumps(give), json.dumps(get), AUG + 25 * DAY,
                   AUG + 25 * DAY, AUG + 25 * DAY, AUG + 25 * DAY))
    # a copy a Storage Units read settled (no Undo here)
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, last_seen_at, cls, "
              "evidence, status, decision, decided_at) VALUES (?, 'st1', NULL, 'Sticker | Stored', 'gone', ?, ?, "
              "'unexplained', ?, 'done', 'not_found', ?)", (A, AUG + 30 * DAY, AUG + 30 * DAY,
                                                            json.dumps({'source': None}), AUG + 31 * DAY))
    holdings.recount(c, A, NOW)
    holdings.recount(c, B, NOW)
c.close()

print('categories, filters, trade offers')
tl.rebuild(force=True)
p = tl.page(limit=200)
chk('trade offers are events, with their state', sorted((e['detail']['state'], e['kind']) for e in p['events']
                                                        if e['kind'] == 'offer') == [('accepted', 'offer'),
                                                                                    ('declined', 'offer')])
chk('... a filter of their own', [e['detail']['offer_id'] for e in tl.page(kind='offer', status='declined')['events']]
    == ['o2'])
chk('categories from the names', tl.category(KNIFE) == 'Knives & Gloves' and tl.category(AK) == 'Skins'
    and tl.category(STICKER) == 'Stickers' and tl.category(CASE) == 'Cases & Capsules'
    and tl.category('Charm | Lil Ava') == 'Charms' and tl.category('Music Kit | x') == 'Other')
knives = tl.page(cat='Knives & Gloves')['events']
chk('by category', knives and all('Knives & Gloves' in e['detail']['cats'] for e in knives), [e['title'] for e in knives])
ins = tl.page(direction='in')['events']
chk('came in only', ins and all(e['items_in'] for e in ins))
chk('went out only', all(e['items_out'] for e in tl.page(direction='out')['events']))
chk('with a price only', [e['kind'] for e in tl.page(priced=True)['events']] == ['buy'])
for bad in ({'cat': 'Boats'}, {'status': 'eaten'}, {'direction': 'up'}):
    try:
        tl.page(**bad)
        chk(f'refused: {bad}', False)
    except ValueError:
        chk(f'refused: {bad}', True)
chk('the filters are in the facets', tl.page()['facets']['categories'][0] == 'Knives & Gloves'
    and 'accepted' in tl.page()['facets']['offer_states'])

print('prices: that day, named; today, apart')
trade = next(e for e in p['events'] if e['kind'] == 'trade' and e['items_out'])
w = tl.event(trade['id'])
k, a = w['out']['items'][0], w['in']['items'][0]
chk("that day's price only on another marketplace: shown, named", k['then'] == 1000.0 and k['then_source'] == 'dmarket'
    and k['then_market'] == 'DMarket' and k['then_day'] == '2026-08-10', k)
chk('the nearest earlier day within a week, its day named; the primary marketplace first',
    a['then'] == 12.0 and a['then_day'] == '2026-08-07' and a['then_source'] == 'skinport', a)
chk("today's price is apart, never the day's", k['now'] == 1500.0 and a['now'] == 20.0 and w['day'] == '2026-08-10')
buy = next(e for e in p['events'] if e['kind'] == 'buy')
b = tl.event(buy['id'])
chk('a price more than a week before: not recorded', b['in']['items'][0]['then'] is None
    and b['in']['unpriced_then'] == 1, b['in'])
twelve = next(e for e in p['events'] if e['kind'] == 'trade' and len(e['items_in']) == 12)
tw = tl.event(twelve['id'])
chk('a trade of 12 items: one event, all 12 listed with photos', len(tw['in']['items']) == 12
    and all(x['icon'] == 'https://community.cloudflare.steamstatic.com/economy/image/st' for x in tw['in']['items']))

print("each copy, by asset id; accounts never mixed")
cp = {x['asset_id']: x for x in w['copies']}
chk('both copies of the trade', set(cp) == {'knife1', 'ak1'}, sorted(cp))
chk("the knife: wear, float, Pattern, cost, gone", cp['knife1']['wear'] == 'Factory New'
    and cp['knife1']['float'] == 0.0123456 and cp['knife1']['pattern'] == 412 and cp['knife1']['cost'] == 900.0
    and cp['knife1']['cost_label'] and cp['knife1']['state'] == 'no longer held' and cp['knife1']['side'] == 'out',
    cp['knife1'])
chk("the AK: this account's copy (not the other account's), its sticker and charm, no cost yet",
    cp['ak1']['float'] == 0.25 and cp['ak1']['stickers'] == ['Sticker | Bymas'] and cp['ak1']['charms']
    == ['Charm | Lil Ava'] and cp['ak1']['cost'] is None and cp['ak1']['held'] and cp['ak1']['side'] == 'in', cp['ak1'])
chk('a purchase: its copy by its own asset id', [x['asset_id'] for x in b['copies']] == ['case1'])

print('answered automatically, Undo, the answers after')
n = auto_answers.apply_open()
chk('the open questions are answered by themselves', n == 2, n)
w = tl.event(trade['id'])
ans = {x['asset_id']: x for x in w['answers']}
chk('the trade: "traded", answered automatically, with Undo', ans['knife1']['decision'] == 'traded'
    and ans['knife1']['auto'] and ans['knife1']['can_undo'] and not ans['knife1']['choices'], ans.get('knife1'))
chk('an arrival is not a question (no answer listed for it)', 'ak1' not in ans)
b = tl.event(buy['id'])
ca = b['answers'][0]
chk('the purchase: "counted", answered automatically', ca['decision'] == 'keep' and ca['auto'], ca)


def call(method, path, body=None):
    st, _, out = pfapp.dispatch(method, path, json.dumps(body).encode() if body is not None else b'',
                                {'Content-Type': 'application/json'})
    return st, json.loads(out)


def counted(aid):
    c = db.connect()
    try:
        return c.execute('SELECT quantity FROM holdings h JOIN holding_assets a ON a.holding_id=h.id '
                         'WHERE a.steamid=? AND a.asset_id=?', (A, aid)).fetchone()[0]
    finally:
        c.close()


chk('the case counts', counted('case1') == 1)
st, _ = call('POST', '/api/confirmations/undo', {'id': ca['id']})
ca = tl.event(buy['id'])['answers'][0]
chk('Undo: not answered, its answers to choose', st == 200 and not ca['answered'] and not ca['auto']
    and [x['action'] for x in ca['choices']] == ['keep', 'not_mine'], ca)
chk('... and the copy stops counting', counted('case1') == 0)
chk('... never answered again by itself', auto_answers.apply_open() == 0 and not tl.event(buy['id'])['answers'][0]['answered'])
st, _ = call('POST', '/api/confirmations/act', {'id': ca['id'], 'action': 'keep'})
ca = tl.event(buy['id'])['answers'][0]
chk('kept: it counts again, and the answer is yours', st == 200 and ca['answered'] and not ca['auto']
    and counted('case1') == 1, ca)
ka = tl.event(trade['id'])['answers'][0]
call('POST', '/api/confirmations/undo', {'id': ka['id']})
ka = tl.event(trade['id'])['answers'][0]
chk('a trade undone: sold (a price needed), traded, used, trade-up, left',
    [x['action'] for x in ka['choices']] == ['sold', 'traded', 'used', 'trade_up', 'ignore'] and ka['price_needed'], ka)
st, j = call('POST', '/api/confirmations/act', {'id': ka['id'], 'action': 'sold'})
chk('... a sale with no price is refused', st == 400 or not j.get('ok', True), (st, j))
st, _ = call('POST', '/api/confirmations/act', {'id': ka['id'], 'action': 'sold', 'price': '950'})
ka = tl.event(trade['id'])['answers'][0]
chk('... sold at the price typed', ka['decision'] == 'sold' and ka['amount'] == 950.0 and not ka['auto'], ka)
st, _ = call('POST', '/api/confirmations/act_many', {'ids': [ka['id']], 'action': 'traded'})
chk('"traded" can be given to many at once', st == 200)
c = db.connect()
with c:
    c.execute("UPDATE inventory_changes SET decision='ignore', status='done' WHERE asset_id='st1'")
c.close()
tl.rebuild(force=True)
c = db.connect()
with c:
    c.execute("UPDATE inventory_changes SET decision='not_found' WHERE asset_id='st1'")
c.close()
left = next(e for e in tl.page(kind='left')['events'])
la = tl.event(left['id'])['answers'][0]
chk('settled by a Storage Units read: no Undo here', la['by_read'] and not la['can_undo'], la)

print('answers made before step 4 (migration 29)')
c = db.connect()
with c:
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, name, change, noticed_at, cls, status, decision, "
              "decided_at, evidence) VALUES (?, 'm1', 'A', 'unregistered', 1, 'unregistered', 'done', 'keep', 50, NULL)",
              (A,))
    m1 = c.execute("SELECT id FROM inventory_changes WHERE asset_id='m1'").fetchone()[0]
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, name, change, noticed_at, cls, status, decision, "
              "decided_at, evidence) VALUES (?, 'm2', 'B', 'gone', 1, 'used', 'done', 'used', 200, '{\"at\": 5}')", (A,))
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, name, change, noticed_at, cls, status, decision, "
              "decided_at, user_undone, evidence) VALUES (?, 'm3', 'C', 'gone', 1, 'used', 'done', 'used', 300, 1, NULL)",
              (A,))
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, name, change, noticed_at, cls, status, decision, "
              "decided_at, evidence) VALUES (?, 'm4', 'D', 'gone', 1, 'used', 'done', 'used', 40, NULL)", (A,))
    c.execute("INSERT INTO app_settings (key, value, updated_at) VALUES ('changes.auto.batch', ?, 1) ON CONFLICT(key) "
              "DO UPDATE SET value=excluded.value", (json.dumps({'at': 100, 'ids': [m1]}),))
    for sql in dict(db.MIGRATIONS)[29]:
        c.execute(sql)
    got = {r[0]: json.loads(r[1] or '{}').get('auto') for r in c.execute(
        "SELECT asset_id, evidence FROM inventory_changes WHERE asset_id IN ('m1','m2','m3','m4')")}
c.close()
chk('the first run and later automatic answers are marked; yours (undone, or before) are not',
    got == {'m1': 1, 'm2': 1, 'm3': None, 'm4': None}, got)

print('a CSFloat sales CSV, after "traded" by itself')
venues.set_trading('csfloat', True)
c = db.connect()
with c:
    copy(A, 'f1', 'AWP | Asiimov (Field-Tested)', present=0, cost=50.0, cost_currency='GBP', cost_source='typed')
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, last_seen_at, cls, "
              "evidence, status) VALUES (?, 'f1', NULL, 'AWP | Asiimov (Field-Tested)', 'gone', ?, ?, 'traded', ?, 'open')",
              (A, NOW - 600, NOW - 900, json.dumps({'source': 'inventory_history', 'kind': 'trade', 'at': NOW - 800})))
c.close()
auto_answers.apply_open()
c = db.connect()
f1 = dict(c.execute("SELECT id, decision, evidence FROM inventory_changes WHERE asset_id='f1'").fetchone())
c.close()
chk('a CSFloat account\'s trade-away: "traded" by itself', f1['decision'] == 'traded'
    and json.loads(f1['evidence'])['auto'] == 1, f1)
csv = 'Item,Account,Price,Currency,Asset id\nAWP | Asiimov (Field-Tested),acct1,100,GBP,f1\n'
pv = csvio.preview_sales(csv)
chk('the CSV finds that copy', pv['counts']['ok'] == 1, pv['rows'])
r = csvio.propose_sales(csv)
c = db.connect()
f1 = dict(c.execute("SELECT decision, amount, evidence FROM inventory_changes WHERE asset_id='f1'").fetchone())
c.close()
ev1 = json.loads(f1['evidence'])
chk("... and records the sale: CSFloat's fee taken off, no longer marked automatic", r['proposed'] == 1
    and f1['decision'] == 'sold' and ev1.get('sold_on') == 'csfloat' and f1['amount'] < 100 and not ev1.get('auto'),
    (r.get('proposed'), f1))
chk('... once only', csvio.preview_sales(csv)['counts']['ok'] == 0)

print('the routes')
st, j = call('GET', '/api/timeline?cat=Stickers&dir=in&priced=0')
chk('/api/timeline passes category and direction', st == 200 and j['data']['events']
    and all('Stickers' in e['detail']['cats'] for e in j['data']['events']), st)
st, j = call('GET', '/api/timeline?kind=offer&status=accepted')
chk('... and an offer state', st == 200 and [e['detail']['offer_id'] for e in j['data']['events']] == ['o1'])
st, j = call('GET', '/api/timeline?priced=1')
chk('... and with a price only', st == 200 and all(e['amount'] is not None for e in j['data']['events']))
chk('a bad filter is refused', call('GET', '/api/timeline?cat=Boats')[0] == 400
    and call('GET', '/api/timeline?dir=sideways')[0] == 400)
st, j = call('GET', f"/api/timeline/event?id={trade['id']}")
chk('/api/timeline/event: copies and answers', st == 200 and j['data']['copies'] and j['data']['answers'])

print()
print('FAILED: ' + ', '.join(fails) if fails else 'all ok')
sys.exit(1 if fails else 0)
