#!/usr/bin/env python3
"""Market Search on Home (.scratch/market-search/spec.md, owner, 23 Oct 2026).

  * every item name sorted into a type, with its exterior and tags;
  * a price a later read confirmed (unchanged, so not saved again) counts as
    fresh in Market Search, and only there;
  * on a made-up market (the tracker's Steam and Skinport tables, the
    Portfolio's Waxpeer and DMarket reads): words find items; each card lists
    every ticked marketplace's price, cheapest first, the cheapest marked,
    with its saving on the next one (none on a tie) and a link for each line;
    an out-of-date price is dimmed; filters, sorts and Show more; an unticked
    marketplace is left out;
  * Check prices now asks Skinport and Waxpeer (whole market) and DMarket
    (these cards) once each, never CSFloat or Steam, and nothing again within
    5 minutes, not even an item DMarket has no price for;
  * a Steam picture is shown as it is, a Waxpeer one only once its copy is
    kept here (made in the background, asked for once).

    python -X utf8 tools/test_market_search.py
"""
import atexit
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='market-search-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'app'))
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))
import server  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


print('names sorted into types')
for name, want in (
        ('★ StatTrak™ Karambit | Fade (Factory New)',
         {'type': 'knife', 'wear': 'FN', 'weapon': 'Karambit', 'skin': 'Fade', 'star': True, 'stattrak': True,
          'souvenir': False}),
        ('★ Karambit', {'type': 'knife', 'wear': None, 'weapon': 'Karambit', 'skin': None, 'star': True}),
        ('★ Sport Gloves | Vice (Minimal Wear)', {'type': 'gloves', 'wear': 'MW', 'stattrak': False}),
        ('Souvenir AWP | Dragon Lore (Field-Tested)', {'type': 'rifle', 'wear': 'FT', 'souvenir': True, 'star': False}),
        ('StatTrak™ Glock-18 | Fade (Factory New)', {'type': 'pistol', 'stattrak': True, 'weapon': 'Glock-18'}),
        ('MAC-10 | Neon Rider (Battle-Scarred)', {'type': 'smg', 'wear': 'BS'}),
        ('Nova | Hyper Beast (Well-Worn)', {'type': 'heavy', 'wear': 'WW'}),
        ('Sticker | Crown (Foil)', {'type': 'sticker', 'wear': None, 'skin': 'Crown (Foil)'}),
        ('Sticker Slab | Crown (Foil)', {'type': 'charm', 'wear': None}),
        ('Souvenir Charm | Austin 2025 Highlight | Ropz', {'type': 'charm', 'souvenir': True}),
        ("'Two Times' McCoy | TACP Cavalry", {'type': 'agent', 'wear': None}),
        ('Fever Case', {'type': 'case', 'weapon': None, 'skin': None}),
        ('Paris 2023 Legends Sticker Capsule', {'type': 'case'}),
        ('Atlanta 2017 Legends (Holo-Foil)', {'type': 'case'}),
        ('Austin 2025 Mirage Souvenir Package', {'type': 'case', 'souvenir': False}),
        ('CS:GO Case Key', {'type': 'other'}),
        ('Sealed Graffiti | Lambda (Bazooka Pink)', {'type': 'other', 'wear': None}),
        ('StatTrak™ Music Kit | Darude, Moments CS:GO', {'type': 'other', 'stattrak': True}),
        ('Zeus x27 | Olympus (Factory New)', {'type': 'other', 'wear': 'FN'})):
    got = server.market_classify(name)
    chk(f'{name}: {want}', all(got.get(k) == v for k, v in want.items()), got)

if server.pf_bridge.load() is None:
    sys.exit(f'FAIL: the Portfolio did not load: {server.pf_bridge.error()}')
from core import clock  # noqa: E402
from marketplaces import best, client  # noqa: E402
from portfolio import pricing  # noqa: E402

print('a price confirmed by a later read is fresh in Market Search')
T1 = 1_800_000_000
T2 = T1 + 3 * 86400                     # three days on: the same price, not saved again
answer = {'Seen Skin': 4.0}


def wax_fetch(source, cap_name, **kw):
    return {'ok': True, 'status': 200, 'code': None, 'message': '',
            'points': [{'market_hash_name': n, 'kind': 'ask', 'window': None, 'price': p, 'currency': 'GBP',
                        'quantity': 3, 'volume': None} for n, p in answer.items()]}


client.fetch = wax_fetch
pricing._refresh_fees = lambda m, s: []
pricing.fx.ensure = lambda *a, **k: {}
real_now = clock.now
clock.now = lambda: T1
pricing.refresh('waxpeer')
clock.now = lambda: T2
pricing.refresh('waxpeer')
clock.now = real_now
row = (best.rows_from_store(['Seen Skin'])['Seen Skin'] or [{}])[0]
chk('the rest of the app: as before, dated when the price last changed', row.get('ts') == T1, row)
row = (best.rows_from_store(['Seen Skin'], confirmed=True)['Seen Skin'] or [{}])[0]
chk('Market Search: dated when a read last confirmed it', row.get('ts') == T2, row)
chk('the price is the stored one', row.get('ask') == 4.0, row)

print('a made-up market')
import time  # noqa: E402
from core import db  # noqa: E402
from marketplaces import keys, markets  # noqa: E402
from steam import icons  # noqa: E402

NOW = int(time.time())
H = 3600
server.MS_READ_ON_SCREEN = False          # its own check, at the end
server.pf_bridge.share(asking_sources={'steam': server.ask_steam, 'skinport': server.ask_skinport})   # as wire_portfolio does
db.set_setting(pricing._last_key('waxpeer', 'prices'), 0)   # the check above read in 2027: no whole read to judge by yet
server.DB_PATH = os.path.join(TMP, 'cs2tracker.db')
server.init_db()
keys.status = lambda mid: {'saved': mid == 'dmarket'}      # DMarket's key "saved": it is offered and ticked
markets.invalidate()
markets.set_selected(['skinport', 'waxpeer', 'dmarket'])
RED = 'AK-47 | Redline (Field-Tested)'
RED_ST = 'StatTrak™ AK-47 | Redline (Field-Tested)'
KARA = '★ Karambit | Fade (Factory New)'
FEVER = 'Fever Case'
ASII = 'AWP | Asiimov (Battle-Scarred)'
tc = server.get_db()
server._skinport.ensure_tables(tc)
with tc:
    tc.executemany('INSERT INTO skinport_items (market_hash, currency, min_price, quantity, item_page) '
                   'VALUES (?,?,?,?,?)',
                   [(RED, 'GBP', 10.0, 5, 'https://skinport.com/item/redline'), (RED_ST, 'GBP', 30.0, 2, None),
                    (KARA, 'GBP', 1500.0, 1, None), (FEVER, 'GBP', 0.5, 2000, None)])
    tc.executemany('INSERT INTO skinport_sales (market_hash, currency, v24_volume, v7_volume) VALUES (?,?,?,?)',
                   [(RED, 'GBP', 3, 20), (FEVER, 'GBP', 400, 3000)])
    tc.execute("INSERT OR REPLACE INTO skinport_meta (key, value) VALUES ('items_checked', ?)", (str(NOW - 600),))
    tc.execute("INSERT OR REPLACE INTO skinport_meta (key, value) VALUES ('items_synced', ?)", (str(NOW - 30 * H),))
    tc.executemany("INSERT INTO price_history (market_hash, source, price, volume, currency, recorded) "
                   "VALUES (?, 'steam', ?, ?, 'GBP', ?)",
                   [(RED, 12.0, 40, NOW - H), (ASII, 40.0, 5, NOW - 5 * 24 * H)])
tc.close()
pc = db.connect()
with pc:
    pc.execute("DELETE FROM price_points WHERE market_hash_name='Seen Skin'")    # the check above: not this market
    pc.executemany("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                   "VALUES (?, ?, 'ask', NULL, ?, ?, 'GBP', ?)",
                   [(RED, 'waxpeer', NOW - H // 2, 9.0, 4), (RED, 'dmarket', NOW - H, 9.5, 7),
                    (RED_ST, 'waxpeer', NOW - 3 * 24 * H, 28.0, 1),       # unchanged for 3 days ...
                    (KARA, 'dmarket', NOW - H, 1450.0, 1), (FEVER, 'waxpeer', NOW - H // 2, 0.45, 900)])
pc.close()
pricing.mark_seen('waxpeer', [RED_ST], NOW - 20 * 60)                     # ... but a read 20 min ago confirmed it


def find(**kw):
    return server.market_search(**kw)


def card(res, name):
    return next((c for c in res['items'] if c['name'] == name), None)


print('searching by name')
res = find(q='redline')
chk('"redline" finds both Redlines and nothing else', sorted(c['name'] for c in res['items']) == sorted([RED, RED_ST]),
    [c['name'] for c in res['items']])
c = card(res, RED) or {}
chk('the card says what it is', (c.get('type'), c.get('wear'), c.get('weapon'), c.get('skin')) ==
    ('rifle', 'FT', 'AK-47', 'Redline'), c)
rows = c.get('rows') or []
chk('one line per marketplace that prices it, cheapest first',
    [(r['id'], r['price']) for r in rows] == [('waxpeer', 9.0), ('dmarket', 9.5), ('skinport', 10.0), ('steam', 12.0)],
    [(r['id'], r['price']) for r in rows])
chk('the cheapest is marked', (c.get('cheapest') or {}).get('id') == 'waxpeer' and rows and rows[0]['cheapest'],
    c.get('cheapest'))
chk('each line links to the item on that marketplace',
    next(r['url'] for r in rows if r['id'] == 'skinport') == 'https://skinport.com/item/redline', rows)
chk('how much less than the next marketplace', c.get('saving') == {'vs': 'DMarket', 'amount': 0.5, 'pct': 5.3},
    c.get('saving'))
chk("Skinport is dated by the read that last confirmed it (10 min ago), not its last change (30 h)",
    next(r['age_h'] for r in rows if r['id'] == 'skinport') == 0.2, rows)
c = card(res, RED_ST) or {}
chk('a price unchanged for 3 days but confirmed 20 min ago is fresh, and the cheapest',
    (c.get('cheapest') or {}).get('id') == 'waxpeer' and (c.get('cheapest') or {}).get('price') == 28.0, c.get('rows'))
c = card(find(q='asiimov'), ASII) or {}
chk('a 5-day-old Steam price is dimmed, and nothing is the cheapest',
    c.get('cheapest') is None and [r.get('stale') for r in c.get('rows') or []] == [True], c)
c = card(res, RED_ST) or {}
chk("a line with no address of its own links to the marketplace's search",
    next((r['url'] for r in c.get('rows') or [] if r['id'] == 'skinport'), '').startswith('https://skinport.com/market?search='),
    c.get('rows'))


def names(**kw):
    return [c['name'] for c in find(**kw)['items']]


print('Asking price rules (24 Oct 2026)')
c = card(find(q='redline'), RED) or {}
rows = c.get('rows') or []
chk('each line says how many are listed', [r.get('listed') for r in rows] == [4, 7, 5, None], [(r['id'], r.get('listed')) for r in rows])
OLD, LEFT, ZERO, SPNONE = ('Glock-18 | Candy Apple (Factory New)', 'MP9 | Hot Rod (Factory New)',
                           'P90 | Asiimov (Field-Tested)', 'USP-S | Orion (Minimal Wear)')
pc = db.connect()
with pc:
    pc.executemany("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                   "VALUES (?, ?, 'ask', NULL, ?, ?, 'GBP', ?)",
                   [(OLD, 'waxpeer', NOW - 2 * H, 1.0, 9), (OLD, 'dmarket', NOW - 2 * H, 1.2, 9),
                    (LEFT, 'waxpeer', NOW - 5 * H, 3.0, 2), (LEFT, 'dmarket', NOW - H, 3.5, 4),
                    (ZERO, 'dmarket', NOW - H, 0.0, 0), (ZERO, 'waxpeer', NOW - 10 * 60, 6.0, 3)])
pc.close()
tc = server.get_db()
with tc:
    tc.executemany('INSERT INTO skinport_items (market_hash, currency, min_price, quantity) VALUES (?,?,?,?)',
                   [(SPNONE, 'GBP', None, 0)])
tc.close()
pc = db.connect()
with pc:
    pc.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
               "VALUES (?, 'waxpeer', 'ask', NULL, ?, 11.0, 'GBP', 6)", (SPNONE, NOW - 10 * 60))
pc.close()
pricing.mark_seen('waxpeer', [LEFT], NOW - 5 * H)
pricing.mark_seen('waxpeer', [RED, RED_ST, FEVER, ZERO, SPNONE, OLD], NOW - 10 * 60)
pc = db.connect()
with pc:                                  # OLD: confirmed 2 h ago, before the 10-minute read existed
    pc.execute("UPDATE price_seen SET ts=? WHERE source='waxpeer' AND market_hash_name=?", (NOW - 2 * H, OLD))
pc.close()
db.set_setting(pricing._last_key('waxpeer', 'prices'), NOW - 10 * 60)   # Waxpeer's whole market, read 10 min ago
server.shared_drop('ms_index')


def line(name, mid):
    c = card(find(q=name.split(' | ')[1].split(' (')[0].lower()), name) or {}
    return c, next((r for r in c.get('rows') or [] if r['id'] == mid), {})


c, r = line(OLD, 'waxpeer')
chk('Waxpeer confirmed 2 h ago (read whole every 10 min): out of date, dimmed, not the cheapest',
    r.get('stale') and not r.get('cheapest') and (c.get('cheapest') or {}).get('id') == 'dmarket', c.get('rows'))
c, r = line(LEFT, 'waxpeer')
chk("Waxpeer's last whole read left it out: none listed, no price, not the cheapest",
    r.get('none') and r.get('price') is None and (c.get('cheapest') or {}).get('id') == 'dmarket', c.get('rows'))
c, r = line(ZERO, 'dmarket')
chk('DMarket with 0 listed: none listed, never £0.00', r.get('none') and r.get('price') is None
    and (c.get('cheapest') or {}).get('id') == 'waxpeer', c.get('rows'))
c, r = line(SPNONE, 'skinport')
chk('Skinport with no tradable listing: none listed', r.get('none') and r.get('price') is None
    and (c.get('cheapest') or {}).get('id') == 'waxpeer', c.get('rows'))
chk('a none listed line comes last', (c.get('rows') or [{}])[-1].get('id') == 'skinport', c.get('rows'))
pricing.mark_seen('waxpeer', [LEFT], NOW - 10 * 60)    # the rest of this test: Waxpeer as it was
db.set_setting(pricing._last_key('waxpeer', 'prices'), 0)
pc = db.connect()
with pc:
    pc.execute('DELETE FROM price_points WHERE market_hash_name IN (?,?,?,?)', (OLD, LEFT, ZERO, SPNONE))
pc.close()
tc = server.get_db()
with tc:
    tc.execute('DELETE FROM skinport_items WHERE market_hash=?', (SPNONE,))
tc.close()
server.shared_drop('ms_index')

print('a tie')
TIE = 'P250 | Sand Dune (Field-Tested)'
pc = db.connect()
with pc:
    pc.executemany("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                   "VALUES (?, ?, 'ask', NULL, ?, ?, 'GBP', 5)", [(TIE, 'waxpeer', NOW - H, 0.05), (TIE, 'dmarket', NOW - H, 0.05)])
pc.close()
tc = server.get_db()
with tc:
    tc.execute("INSERT INTO skinport_items (market_hash, currency, min_price, quantity) VALUES (?, 'GBP', 0.08, 50)", (TIE,))
tc.close()
server.shared_drop('ms_index')
c = card(find(q='sand dune'), TIE) or {}
chk('two marketplaces share the cheapest price: no saving claimed', c.get('saving') is None, c.get('saving'))
chk('... and Biggest saving does not count it', TIE not in names(sort='saving')[:5], names(sort='saving'))
pc = db.connect()
with pc:
    pc.execute('DELETE FROM price_points WHERE market_hash_name=?', (TIE,))
pc.close()
tc = server.get_db()
with tc:
    tc.execute('DELETE FROM skinport_items WHERE market_hash=?', (TIE,))
tc.close()
server.shared_drop('ms_index')

print('filters')
chk('Knives', names(types=['knife']) == [KARA], names(types=['knife']))
chk('Rifles and cases', sorted(names(types=['rifle', 'case'])) == sorted([RED, RED_ST, ASII, FEVER]))
chk('StatTrak™ only', names(cat='stattrak') == [RED_ST])
chk('★ only', names(cat='star') == [KARA])
chk('Normal: no StatTrak™, Souvenir or ★', sorted(names(cat='normal')) == sorted([RED, ASII, FEVER]))
chk('Field-Tested', sorted(names(wears=['FT'])) == sorted([RED, RED_ST]))
chk('price from 5 to 100: the cheapest price decides', sorted(names(lo=5, hi=100)) == sorted([RED, RED_ST]),
    names(lo=5, hi=100))
chk('a price filter leaves out items with no fresh price', ASII not in names(lo=0))
chk('priced on DMarket', sorted(names(on=['dmarket'])) == sorted([RED, KARA]))

print('sorts')
chk('nothing typed: the most listed first', names()[:2] == [FEVER, RED], names())
chk('lowest price first, no fresh price last', names(sort='price_asc') == [FEVER, RED, RED_ST, KARA, ASII],
    names(sort='price_asc'))
chk('highest price first', names(sort='price_desc') == [KARA, RED_ST, RED, FEVER, ASII], names(sort='price_desc'))
chk('biggest saving first: Fever 10%, StatTrak 6.7%, Redline 5.3%, Karambit 3.3%, Asiimov none',
    names(sort='saving') == [FEVER, RED_ST, RED, KARA, ASII], names(sort='saving'))
chk('by name', names(sort='name') == sorted([RED, RED_ST, KARA, FEVER, ASII], key=str.lower))
chk('typed words: the closest name first', names(q='ak redline')[0] == RED, names(q='ak redline'))

print('show more')
p1, p2 = find(sort='name', limit=2), find(sort='name', limit=2, offset=2)
chk('5 items in all, 2 a page, more to show', (p1['total'], len(p1['items']), p1['more']) == (5, 2, True), p1['total'])
chk('the next page carries on where the first stopped',
    [c['name'] for c in p1['items'] + p2['items']] == names(sort='name')[:4])
chk('the last page says there is no more', find(sort='name', limit=2, offset=4)['more'] is False)

print('only ticked marketplaces')
markets.set_selected(['skinport', 'waxpeer'])
c = card(find(q='redline'), RED) or {}
chk('DMarket unticked: not on the card', 'dmarket' not in [r['id'] for r in c.get('rows') or []], c.get('rows'))
chk('nor in the index', names(on=['dmarket']) == [])
markets.set_selected(['skinport', 'waxpeer', 'dmarket'])

print('Check prices now')
keys.status = lambda mid: {'saved': mid in ('dmarket', 'csfloat')}    # CSFloat's key too: it still isn't asked
keys.get = lambda mid: 'test-key' if mid in ('dmarket', 'csfloat') else None
markets.invalidate()
markets.set_selected(['skinport', 'waxpeer', 'dmarket', 'csfloat'])
sent = []


def market_fetch(source, cap_name, **kw):
    sent.append((source, tuple(kw.get('items') or ())))
    if source == 'dmarket':
        pts = [(n, 8.0 if n == RED else 1450.0) for n in kw.get('items') or ()]
    else:
        pts = [(RED, 9.0), (RED_ST, 28.0), (FEVER, 0.45)]
    return {'ok': True, 'status': 200, 'code': None, 'message': '',
            'points': [{'market_hash_name': n, 'kind': 'ask', 'window': None, 'price': p, 'currency': 'GBP',
                        'quantity': 2, 'volume': None} for n, p in pts]}


def skinport_sync(conn, currency='GBP', force=False):
    sent.append(('skinport', ()))
    conn.execute("INSERT OR REPLACE INTO skinport_meta (key, value) VALUES ('items_checked', ?)", (str(int(time.time())),))
    conn.commit()
    return {'status': 'unchanged', 'http': 304, 'written': 0, 'total': None}


client.fetch = market_fetch
server._skinport.sync_items = skinport_sync
db.set_setting('prices.waxpeer.prices.last', NOW - 3600)
before = card(find(q='redline'), RED)['cheapest']
r = server.market_check([RED, KARA])
chk('asks Skinport and Waxpeer once each (their whole market), DMarket once for the cards shown',
    sorted(sent) == [('dmarket', tuple(sorted([RED, KARA]))), ('skinport', ()), ('waxpeer', ())], sent)
chk('never CSFloat or Steam (one item a request)', not [s for s in sent if s[0] in ('csfloat', 'steam')], sent)
chk('says who was asked', sorted(a['id'] for a in r['asked']) == ['dmarket', 'skinport', 'waxpeer'], r)
chk('and why CSFloat and Steam were not', 'CSFloat' in r['message'] and 'Steam' in r['message'], r['message'])
after = card(find(q='redline'), RED)['cheapest']
chk("the card shows DMarket's new price at once (not after the 5-minute index)",
    (before['id'], after['id'], after['price']) == ('waxpeer', 'dmarket', 8.0), (before, after))
sent.clear()
r = server.market_check([RED, KARA])
chk('again within 5 minutes: nothing is sent', sent == [], sent)
chk('and it says nothing needed asking', all(a['requests'] == 0 for a in r['asked']), r)
sent.clear()
server.market_check([RED, FEVER])
chk('a card not checked yet: DMarket is asked for that one only', sent == [('dmarket', (FEVER,))], sent)
NONE = 'Sticker | Nobody Sells This'
real_fetch = client.fetch
client.fetch = lambda source, cap_name, **kw: (sent.append((source, tuple(kw.get('items') or ()))) or
                                               {'ok': True, 'status': 200, 'code': None, 'message': '', 'points': []})
sent.clear()
server.market_check([NONE])
server.market_check([NONE])
chk('an item DMarket has no price for is asked about once, not on every click', sent == [('dmarket', (NONE,))], sent)
client.fetch = real_fetch

print('pictures')
import types  # noqa: E402
from core import http  # noqa: E402
PNG = b'\x89PNG\r\n\x1a\n' + b'0' * 64
icons.remember([(RED, icons.STEAM_IMG + 'redlinehash0123456789'), (FEVER, 'https://images.waxpeer.com/i/fever.png')])
asked = []


def picture_get(src, family, method, url, **kw):
    asked.append(url)
    return types.SimpleNamespace(status=200, ok=True, body=PNG)


http.request = picture_get
icons._sleep = lambda s: None
c = card(find(q='redline'), RED) or {}
chk("a Steam picture is shown from Steam's image server", (c.get('icon') or '').startswith(icons.STEAM_IMG), c.get('icon'))
c = card(find(q='fever'), FEVER) or {}
chk('a Waxpeer picture is not shown from Waxpeer: a placeholder first', c.get('icon') is None, c.get('icon'))
got = None
for _ in range(50):                         # the copy is kept in the background, a moment later
    got = (card(find(q='fever'), FEVER) or {}).get('icon')
    if got:
        break
    time.sleep(0.1)
chk('then its copy kept here is shown', (got or '').startswith('icons/'), (got, asked))
chk("Waxpeer's picture was asked for once", asked.count('https://images.waxpeer.com/i/fever.png') == 1, asked)

print('the cards on screen are read again in the background')
markets.set_selected(['skinport', 'waxpeer', 'dmarket', 'steam'])
server.shared_drop('ms_index')
on_screen, steam_asked = [], []
server.pf_bridge.read_on_screen = lambda names: on_screen.append(sorted(names))


def fake_overview(name, currency='GBP', fresh=False):
    steam_asked.append(name)
    server._PO_LAST.answered = True
    return None


server.steam_price_overview = fake_overview
server.MS_STEAM_GAP_S = 0
server.MS_READ_ON_SCREEN = True
res = find(q='redline')
res2 = find(q='asiimov')
for _ in range(50):
    if len(on_screen) >= 2 and not server._ms_steam_busy[0]:
        break
    time.sleep(0.1)
chk('DMarket (and the like) is asked for exactly the cards on screen', on_screen[:2] ==
    [sorted(c['name'] for c in res['items']), sorted(c['name'] for c in res2['items'])], on_screen)
chk('Steam is asked for a card with no Steam price or one over a day old, not a fresh one (Redline, 1 h)',
    steam_asked == [RED_ST, ASII], steam_asked)
server.MS_READ_ON_SCREEN = False

print('\nMARKET SEARCH VERIFIED' if not fails else f'\n*** {len(fails)} FAILED ***')
sys.exit(1 if fails else 0)
