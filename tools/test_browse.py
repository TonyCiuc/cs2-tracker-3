#!/usr/bin/env python3
"""Browse every CS2 item (.scratch/item-browser/spec.md; owner, 31 Oct 2026:
"Similarly how csfloat has it, I want to have buttons ... about all skins in
cs2 existance ... when I click on it, gives me the full availability of that
item, in terms of float, normal, star track, souvenir etc.").

On a throwaway Portfolio and tracker DB, no network:
  * the item list's slim copy keeps only what Browse uses (a market name;
    never a description or a picture address; not what can't be listed);
  * the list's job keeps a slim copy of each file it reads; a file with no
    copy yet is asked without its ETag, and the job runs before its week;
  * groups: a skin with every exterior, StatTrak™ and Souvenir; Doppler
    phases as one item listing its phases; a plain knife; a music kit with
    its StatTrak™ twin; stickers by effect, containers by type, charms,
    agents by side;
  * /api/browse: the categories and their counts, a category's sub-row, its
    tiles priced "from" the cheapest variant on Market Search's index
    (marketplace named, an older price after every up-to-date one), the
    search words, the sorts, paging; nothing yet: ready false;
  * /api/browse/item: exteriors x Normal / StatTrak™ / Souvenir, each variant
    priced as Market Search's cards are, an unknown key: None (the HTTP
    routes: tools/test_browse_ui.py).

    python -X utf8 tools/test_browse.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='browse-')
atexit.register(shutil.rmtree, TMP, True)


def _no_net(req, *a, **k):
    raise OSError('network blocked in test_browse')


os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'app'))
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))
import server  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


if server.pf_bridge.load() is None:
    sys.exit(f'FAIL: the Portfolio did not load: {server.pf_bridge.error()}')
urllib.request.urlopen = _no_net
from core import db, http, ratelimit  # noqa: E402
from marketplaces import keys, markets  # noqa: E402
from portfolio import pricing  # noqa: E402
from steam import icons, itemlist  # noqa: E402

AKA = 'https://community.akamai.steamstatic.com/economy/image/'
RAR = {'Classified': '#d32ce6', 'Covert': '#eb4b4b', 'High Grade': '#4b69ff', 'Remarkable': '#8847ff', 'Base Grade': '#b0c3d9'}


def skin(n, weapon, cat, rarity, mn, mx, wear=None, st=False, sv=False, phase=None, cols=(), crates=()):
    return {'market_hash_name': n, 'name': n, 'description': 'long text ' * 40, 'image': AKA + 'x' * 40,
            'weapon': {'id': 'w', 'weapon_id': 7, 'name': weapon}, 'category': {'id': 'c', 'name': cat},
            'pattern': {'id': 'p', 'name': 'p'}, 'min_float': mn, 'max_float': mx,
            'wear': {'id': 'w', 'name': wear} if wear else None, 'stattrak': st, 'souvenir': sv, 'phase': phase,
            'rarity': {'id': 'r', 'name': rarity, 'color': RAR[rarity]},
            'collections': [{'id': 'c', 'name': c, 'image': AKA} for c in cols],
            'crates': [{'id': 'k', 'name': c, 'image': AKA} for c in crates]}


RED = ['AK-47 | Redline (Minimal Wear)', 'AK-47 | Redline (Field-Tested)', 'StatTrak™ AK-47 | Redline (Field-Tested)',
       'Souvenir AK-47 | Redline (Field-Tested)']
FILES = {
    'skins_not_grouped': [
        skin(RED[0], 'AK-47', 'Rifles', 'Classified', 0.1, 0.7, 'Minimal Wear', cols=['The Phoenix Collection'], crates=['Operation Phoenix Weapon Case']),
        skin(RED[1], 'AK-47', 'Rifles', 'Classified', 0.1, 0.7, 'Field-Tested'),
        skin(RED[2], 'AK-47', 'Rifles', 'Classified', 0.1, 0.7, 'Field-Tested', st=True),
        skin(RED[3], 'AK-47', 'Rifles', 'Classified', 0.1, 0.7, 'Field-Tested', sv=True),
        skin('AWP | Asiimov (Field-Tested)', 'AWP', 'Rifles', 'Covert', 0.18, 1.0, 'Field-Tested'),
        skin('AWP | Safari Mesh (Field-Tested)', 'AWP', 'Rifles', 'Base Grade', 0.06, 0.8, 'Field-Tested'),
        skin('Glock-18 | Fade (Factory New)', 'Glock-18', 'Pistols', 'Covert', 0, 0.08, 'Factory New'),
        skin('★ Karambit | Doppler (Factory New)', 'Karambit', 'Knives', 'Covert', 0, 0.08, 'Factory New', phase='Phase 2'),
        skin('★ Karambit | Doppler (Factory New)', 'Karambit', 'Knives', 'Covert', 0, 0.08, 'Factory New', phase='Ruby'),
        skin('★ StatTrak™ Karambit | Doppler (Factory New)', 'Karambit', 'Knives', 'Covert', 0, 0.08, 'Factory New', st=True, phase='Ruby'),
        skin('★ Karambit', 'Karambit', 'Knives', 'Covert', 0, 1),
        skin('★ StatTrak™ Karambit', 'Karambit', 'Knives', 'Covert', 0, 1, st=True),
        skin('Zeus x27 | Olympus (Factory New)', 'Zeus x27', 'Equipment', 'Classified', 0, 0.67, 'Factory New'),
        {'name': 'No Market Name', 'weapon': {'name': 'AK-47'}, 'category': {'name': 'Rifles'}},
        'not a dict', {'market_hash_name': 'Odd Category', 'category': {'name': 'Spaceships'}}],
    'stickers': [{'market_hash_name': 'Sticker | Crown (Foil)', 'effect': 'Foil', 'rarity': {'name': 'Remarkable', 'color': RAR['Remarkable']},
                  'type': 'Other', 'tournament': None, 'image': AKA + 's'},
                 {'market_hash_name': 'Sticker | Lambda', 'effect': 'Other', 'rarity': {'name': 'High Grade', 'color': RAR['High Grade']}},
                 {'name': 'Sticker | Not Listable', 'effect': 'Gold'}],
    'keychains': [{'market_hash_name': 'Charm | Lil\' Smokey', 'rarity': {'name': 'High Grade', 'color': RAR['High Grade']}}],
    'highlights': [{'market_hash_name': 'Souvenir Charm | Austin 2025 Highlight | Lead By Example', 'tournament_event': 'Austin 2025'}],
    'crates': [{'market_hash_name': 'Fever Case', 'type': 'Case', 'contains_rare': [{'name': '★ Karambit | Doppler'}, {'name': '★ Karambit'}]}, {'market_hash_name': 'Austin 2025 Mirage Souvenir Package', 'type': 'Souvenir'},
               {'market_hash_name': 'Odd Box', 'type': None}],
    'keys': [{'market_hash_name': 'CS:GO Case Key', 'marketable': True}, {'market_hash_name': 'Unsellable Key', 'marketable': False}],
    'agents': [{'market_hash_name': 'Sir Bloody Darryl | The Professionals', 'team': {'name': 'Terrorist'}},
               {'market_hash_name': 'Cmdr. Davida | SWAT', 'team': {'name': 'Counter-Terrorist'}}],
    'skins': [{'name': 'AWP | Asiimov', 'collections': [{'name': 'The Operation Phoenix Collection'}], 'crates': [{'name': 'Operation Phoenix Weapon Case'}],
               'description': 'long text', 'image': AKA + 'g'},
              {'name': 'AK-47 | Redline', 'collections': [{'name': 'Not This One'}]},
              {'name': 'Unknown | Skin', 'collections': [{'name': 'Nowhere'}]}, {'name': 'AWP | Safari Mesh'}, 'junk'],
    # 1 Nov 2026: collections (a weapon one from a case, a sticker one naming its sticker bare)
    'collections': [{'id': 'collection-set-phoenix', 'name': 'The Phoenix Collection', 'release_date': '2014-02-20',
                     'crates': [{'name': 'Fever Case'}], 'image': AKA + 'c',
                     'contains': [{'id': 'skin-1', 'name': 'AK-47 | Redline'}, {'id': 'skin-2', 'name': 'AWP | Asiimov'},
                                  {'id': 'skin-3', 'name': 'Nothing | Here'}]},
                    {'id': 'collection-set-crown', 'name': 'Crown Sticker Collection', 'release_date': '2015-01-01',
                     'contains': [{'id': 'sticker-1', 'name': 'Crown (Foil)'}]}, {'name': 'no id'}, 'junk'],
    'music_kits': [{'market_hash_name': 'Music Kit | Darude, Moments CS:GO'},
                   {'market_hash_name': 'StatTrak™ Music Kit | Darude, Moments CS:GO'}],
}

print('the slim copy')
s = itemlist.slim(FILES['skins_not_grouped'])
r0 = s[0]
chk('only what can be listed, of the shapes known', [x['n'] for x in s][:4] == RED and len(s) == 14 and 'No Market Name' not in json.dumps(s),
    [x['n'] for x in s])
chk('what Browse uses, no description or picture address', r0 == {
    'n': RED[0], 'w': 'AK-47', 'c': 'Rifles', 'r': 'Classified', 'rc': '#d32ce6', 'wear': 'Minimal Wear', 'mn': 0.1, 'mx': 0.7,
    'col': ['The Phoenix Collection'], 'cr': ['Operation Phoenix Weapon Case']}, r0)
chk('a key that can\'t be sold is left out', [x['n'] for x in itemlist.slim(FILES['keys'])] == ['CS:GO Case Key'])
chk('junk: nothing, no error', itemlist.slim(None) == [] and itemlist.slim({'a': 1}) == [] and itemlist.slim([None, 3, 'x']) == [])

print("the list's job keeps a slim copy of each file it reads")
icons._sleep = lambda s: None
ratelimit.register(icons.LIST_SOURCE, 1000, 1)
chk('none yet: every file missing', itemlist.missing() == list(itemlist.FILES))
t = http.ScriptedTransport()
for f in icons.LIST_FILES:
    t.add('GET', icons.LIST_URL.format(f), 200, FILES.get(f, []), headers={'ETag': f'"{f}-1"'})
http.set_transport(t)
try:
    got = icons.list_tick(force=True)
finally:
    http.set_transport(None)
chk('read', got['failed'] == [], got)
chk('every file Browse uses has its copy', itemlist.missing() == [], itemlist.missing())
on_disk = json.load(open(os.path.join(itemlist.folder(), 'skins_not_grouped.json'), encoding='utf-8'))
chk('... the slim one', len(on_disk) == 14 and 'image' not in json.dumps(on_disk) and 'long text' not in json.dumps(on_disk))
os.remove(os.path.join(itemlist.folder(), 'agents.json'))
t = http.ScriptedTransport()
for f in icons.LIST_FILES:
    t.add('GET', icons.LIST_URL.format(f), 304 if f != 'agents' else 200, FILES.get(f, []) if f == 'agents' else b'')
http.set_transport(t)
try:
    got = icons.list_tick()                       # within the week: runs anyway, a copy is missing
finally:
    http.set_transport(None)
sent = {c[1]: (c[2] or {}).get('If-None-Match') for c in t.calls}
chk('a copy missing: the job runs within its week', len(t.calls) == len(icons.LIST_FILES), len(t.calls))
chk('... that file asked without its ETag, the others with theirs', sent.get(icons.LIST_URL.format('agents')) is None
    and sent.get(icons.LIST_URL.format('stickers')) == '"stickers-1"', sent)
chk('... and its copy is back', itemlist.missing() == [])
t = http.ScriptedTransport()
http.set_transport(t)
try:
    icons.list_tick()
finally:
    http.set_transport(None)
chk('every copy there, within the week: nothing asked', t.calls == [])

print('groups')
G = itemlist.groups()
g = G.get('AK-47 | Redline') or {}
chk('a skin: one group, every exterior, StatTrak™ and Souvenir', [(v['n'], v['wear'], v['st'], v['sv']) for v in g.get('variants', [])] == [
    (RED[0], 'MW', False, False), (RED[1], 'FT', False, False), (RED[3], 'FT', False, True), (RED[2], 'FT', True, False)], g.get('variants'))
chk('... its category, weapon, rarity, float range, collection and case', (g.get('cat'), g.get('sub'), g.get('weapon'), g.get('skin'),
    g.get('rarity'), g.get('color'), g.get('mn'), g.get('mx'), g.get('collections'), g.get('cases')) == (
    'rifles', 'AK-47', 'AK-47', 'Redline', 'Classified', '#d32ce6', 0.1, 0.7, ['The Phoenix Collection'], ['Operation Phoenix Weapon Case']), g)
d = G.get('Karambit | Doppler') or {}
chk('Doppler phases (one market name): one item, its phases listed', d.get('phases') == ['Phase 2', 'Ruby'] and d.get('star')
    and [v['n'] for v in d['variants']] == ['★ Karambit | Doppler (Factory New)', '★ StatTrak™ Karambit | Doppler (Factory New)'], d)
k = G.get('Karambit') or {}
chk('a plain knife: one item, no exterior, with its StatTrak™', k.get('skin') is None and k.get('cat') == 'knives'
    and [(v['wear'], v['st']) for v in k['variants']] == [(None, False), (None, True)], k)
chk('the Zeus: its own category', (G.get('Zeus x27 | Olympus') or {}).get('cat') == 'zeus')
m = G.get('Music Kit | Darude, Moments CS:GO') or {}
chk('a music kit with its StatTrak™ twin', m.get('cat') == 'music' and len(m['variants']) == 2, m)
chk('stickers by effect ("Other" is paper)', (G['Sticker | Crown (Foil)']['cat'], G['Sticker | Crown (Foil)']['sub'], G['Sticker | Lambda']['sub'])
    == ('stickers', 'Foil', 'Paper'))
chk('containers by type, keys with them', (G['Fever Case']['sub'], G['Austin 2025 Mirage Souvenir Package']['sub'], G['Odd Box']['sub'],
    G['CS:GO Case Key']['sub']) == ('Case', 'Souvenir Package', 'Other', 'Keys'))
hl = G.get('Souvenir Charm | Austin 2025 Highlight | Lead By Example') or {}
chk('a souvenir highlight: a charm, its name whole', hl.get('cat') == 'charms' and hl.get('sub') == 'Souvenir highlights'
    and hl['variants'][0]['sv'] is False and hl.get('tournament') == 'Austin 2025', hl)
chk('agents by side', (G['Sir Bloody Darryl | The Professionals']['sub'], G['Cmdr. Davida | SWAT']['sub']) == ('Terrorist', 'Counter-Terrorist'))
chk('an unknown category: left out', 'Odd Category' not in G)
chk("the grouped file: a skin's collections and cases (by name)", (G['AWP | Asiimov']['collections'], G['AWP | Asiimov']['cases'])
    == (['The Operation Phoenix Collection'], ['Operation Phoenix Weapon Case']), G['AWP | Asiimov'])
chk('... never over ones already known, never an item of its own', G['AK-47 | Redline']['collections'] == ['The Phoenix Collection']
    and 'Unknown | Skin' not in G and G['AWP | Safari Mesh']['collections'] == [])
chk('... its slim copy: names and those lists only', json.load(open(os.path.join(itemlist.folder(), 'skins.json'), encoding='utf-8')) == [
    {'n': 'AWP | Asiimov', 'col': ['The Operation Phoenix Collection'], 'cr': ['Operation Phoenix Weapon Case']},
    {'n': 'AK-47 | Redline', 'col': ['Not This One']}, {'n': 'Unknown | Skin', 'col': ['Nowhere']}])
chk('kept until a copy changes', itemlist.groups() is G)

print('a made-up market')
NOW = int(time.time())
H = 3600
server.MS_READ_ON_SCREEN = False
server.pf_bridge.share(asking_sources={'steam': server.ask_steam, 'skinport': server.ask_skinport})
server.DB_PATH = os.path.join(TMP, 'cs2tracker.db')
server.init_db()
keys.status = lambda mid: {'saved': False}
markets.invalidate()
markets.set_selected(['skinport', 'waxpeer'])
pricing._refresh_fees = lambda m, sd: []
pricing.fx.ensure = lambda *a, **k: {}
tc = server.get_db()
server._skinport.ensure_tables(tc)
with tc:
    tc.executemany('INSERT INTO skinport_items (market_hash, currency, min_price, quantity, item_page) VALUES (?,?,?,?,?)',
                   [(RED[0], 'GBP', 25.0, 3, None), (RED[1], 'GBP', 12.0, 40, None), (RED[2], 'GBP', 30.0, 2, None),
                    ('AWP | Asiimov (Field-Tested)', 'GBP', 80.0, 9, None), ('Fever Case', 'GBP', 0.5, 2000, None),
                    ('Sticker | Crown (Foil)', 'GBP', 900.0, 1, None)])
    tc.execute("INSERT OR REPLACE INTO skinport_meta (key, value) VALUES ('items_checked', ?)", (str(NOW - 600),))
    tc.execute("INSERT OR REPLACE INTO skinport_meta (key, value) VALUES ('items_synced', ?)", (str(NOW - 600),))
tc.close()
pc = db.connect()
with pc:
    pc.executemany("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                   "VALUES (?, 'waxpeer', 'ask', NULL, ?, ?, 'GBP', ?)",
                   [(RED[1], NOW - H // 2, 11.0, 6), ('Glock-18 | Fade (Factory New)', NOW - 9 * 24 * H, 700.0, 1)])
pc.close()
server.shared_stale('ms_index')

print('/api/browse')
b = server.browse_list()
chk('nothing picked: the categories and their counts, no tiles', b['ready'] and b['items'] == [] and
    [c['id'] for c in b['cats']][:7] == ['rifles', 'pistols', 'smgs', 'heavy', 'knives', 'gloves', 'zeus']
    and {c['id']: c['count'] for c in b['cats']}['rifles'] == 3 and {c['id']: c['count'] for c in b['cats']}['smgs'] == 0, b['cats'][:3])
b = server.browse_list('rifles', currency='GBP')
chk('Rifles: its weapons (the most first)', b['subs'] == [{'id': 'AWP', 'count': 2}, {'id': 'AK-47', 'count': 1}], b['subs'])
t0 = {x['name']: x for x in b['items']}
r = t0.get('AK-47 | Redline') or {}
chk('a tile: from the cheapest variant, where, StatTrak™ and Souvenir exist', (r.get('from') or {}).get('price') == 11.0
    and r['from']['label'] == 'Waxpeer' and r['from']['fresh'] and r['stattrak'] and r['souvenir'] and r['variants'] == 4, r)
chk('... how many are listed in all, its picture name, rarity', r.get('listed') == 3 + 40 + 6 + 2 and r.get('first') == RED[0]
    and r.get('rarity') == 'Classified' and r.get('color') == '#d32ce6', r)
chk('Lowest price first, one not listed last', [x['name'] for x in b['items']] == ['AK-47 | Redline', 'AWP | Asiimov', 'AWP | Safari Mesh']
    and t0['AWP | Safari Mesh']['from'] is None, [x['name'] for x in b['items']])
chk('Highest price', [x['name'] for x in server.browse_list('rifles', sort='price_desc')['items']] == ['AWP | Asiimov', 'AK-47 | Redline', 'AWP | Safari Mesh'])
chk('Rarity', [x['name'] for x in server.browse_list('rifles', sort='rarity')['items']] == ['AWP | Asiimov', 'AK-47 | Redline', 'AWP | Safari Mesh'])
chk('Name', [x['name'] for x in server.browse_list('rifles', sort='name')['items']] == ['AK-47 | Redline', 'AWP | Asiimov', 'AWP | Safari Mesh'])
chk('a weapon', [x['name'] for x in server.browse_list('rifles', sub='AWP')['items']] == ['AWP | Asiimov', 'AWP | Safari Mesh'])
chk('the search words, within the category', [x['name'] for x in server.browse_list('rifles', q='asii')['items']] == ['AWP | Asiimov'])
p1, p2 = server.browse_list('rifles', limit=2), server.browse_list('rifles', offset=2, limit=2)
chk('paging', [x['name'] for x in p1['items'] + p2['items']] == ['AK-47 | Redline', 'AWP | Asiimov', 'AWP | Safari Mesh'] and p1['more']
    and not p2['more'] and p1['total'] == 3)
gl = server.browse_list('pistols')['items'][0]
chk('only an out-of-date price: shown as older, after every up-to-date one', gl['from'] and not gl['from']['fresh'] and gl['from']['price'] == 700.0, gl)
st = server.browse_list('stickers')
chk('stickers: by effect, a sticker is one tile', [s['id'] for s in st['subs']] == ['Foil', 'Paper'] and st['total'] == 2, st['subs'])
chk('a single variant names what it is (for its item window)', st['items'][0]['variants'] == 1 and st['items'][0]['cls']['type'] == 'sticker', st['items'][0])
chk('a category with one sub-row value: no sub-row', server.browse_list('zeus')['subs'] == [])
chk('an unknown category: the bar only', server.browse_list('spaceships')['items'] == [])

print('/api/browse/item')
it = server.browse_item('AK-47 | Redline', 'GBP')
chk('every exterior there is, the columns there are', it['wears'] == ['MW', 'FT'] and it['cols'] == ['normal', 'stattrak', 'souvenir'], (it['wears'], it['cols']))
c = it['cells']
chk('each variant priced as the cards are: cheapest, where, listed', (c[RED[1]]['price'], c[RED[1]]['id'], c[RED[1]]['listed'])
    == (11.0, 'waxpeer', 46) and (c[RED[0]]['price'], c[RED[0]]['label']) == (25.0, 'Skinport'), c[RED[1]])
chk('... one with no price: none', c[RED[3]]['price'] is None, c[RED[3]])
chk('... what each is, for its item window', c[RED[2]]['cls']['stattrak'] and c[RED[3]]['cls']['souvenir'] and c[RED[0]]['cls']['type'] == 'rifle')
chk('its rarity, float range, collection and case', (it['rarity'], it['mn'], it['mx'], it['collections'], it['cases']) ==
    ('Classified', 0.1, 0.7, ['The Phoenix Collection'], ['Operation Phoenix Weapon Case']))
k = server.browse_item('Karambit')
chk('a plain knife: no exterior, Normal and StatTrak™', k['wears'] == [] and k['cols'] == ['normal', 'stattrak'] and k['star'])
chk('an unknown key: None', server.browse_item('Not An Item') is None)

print('collections (1 Nov 2026)')
cs = itemlist.collections()
chk('every collection, newest first, weapons or the rest', [(c['name'], c['kind']) for c in cs] == [
    ('Crown Sticker Collection', 'other'), ('The Phoenix Collection', 'weapons')], cs)
c = itemlist.collection('the phoenix collection')
chk('one by name (any case) or id: its items as Browse groups, what the list doesn\'t sell, its case\'s knives',
    c and c is itemlist.collection('collection-set-phoenix') and c['keys'] == ['AK-47 | Redline', 'AWP | Asiimov']
    and c['missing'] == ['Nothing | Here'] and c['rare'] == ['Karambit | Doppler', 'Karambit'] and c['cases'] == ['Fever Case'], c)
chk('a sticker named bare: found as the market names it', itemlist.collection('Crown Sticker Collection')['keys'] == ['Sticker | Crown (Foil)'])
chk('an item\'s collection, by any of its names; a knife from a case: none', itemlist.collection_of(RED[2]) == ['The Phoenix Collection']
    and itemlist.collection_of('★ Karambit | Doppler (Factory New)') == [])
b = server.browse_list()
chk('Collections in the bar, last', b['cats'][-1] == {'id': 'collections', 'label': 'Collections', 'count': 2}, b['cats'][-1])
b = server.browse_list('collections')
chk('its tiles: name, date, count, knives, the rarest pictures first', [(t['name'], t['date'], t['count'], t['rare']) for t in b['items']] == [
    ('Crown Sticker Collection', '2015-01-01', 1, 0), ('The Phoenix Collection', '2014-02-20', 2, 2)]
    and [x['n'] for x in b['items'][1]['pics']] == ['AWP | Asiimov (Field-Tested)', RED[0]], b['items'])
chk('... in two groups', b['subs'] == [{'id': 'Weapon collections', 'count': 1}, {'id': 'Stickers, charms, graffiti and agents', 'count': 1}], b['subs'])
chk('... a group, the words, by name', [t['name'] for t in server.browse_list('collections', sub='Weapon collections')['items']] == ['The Phoenix Collection']
    and [t['name'] for t in server.browse_list('collections', q='crown')['items']] == ['Crown Sticker Collection']
    and [t['name'] for t in server.browse_list('collections', sort='name')['items']] == ['Crown Sticker Collection', 'The Phoenix Collection'])
d = server.browse_collection('collection-set-phoenix', 'GBP')
chk('a collection: its items by rarity, rarest first, as Browse tiles', [(x['rarity'], [t['name'] for t in x['items']]) for x in d['sections']] == [
    ('Covert', ['AWP | Asiimov']), ('Classified', ['AK-47 | Redline'])] and d['sections'][1]['items'][0]['from']['price'] == 11.0, d['sections'])
chk('... then its case\'s knives', [t['name'] for t in d['rare']] == ['Karambit | Doppler', 'Karambit'] and d['cases'] == ['Fever Case'], d['rare'])
chk('... each tile names its collection', d['sections'][1]['items'][0]['collection'] == 'The Phoenix Collection')
chk('an unknown one: None', server.browse_collection('nope') is None)
m = server.market_search(q='redline', currency='GBP')
chk("Market Search's cards name their collection", m['items'] and all(x['collection'] == 'The Phoenix Collection' for x in m['items']), [x.get('collection') for x in m['items']])
m = server.market_search(q='phoenix', currency='GBP')
chk('... and words naming a collection offer it', m['collections'] == [{'id': 'collection-set-phoenix', 'name': 'The Phoenix Collection', 'count': 2}], m['collections'])

print('no list yet')
shutil.rmtree(itemlist.folder())
b = server.browse_list('rifles')
chk('not ready: the bar (and Collections), no tiles, no error', b['ready'] is False and b['items'] == [] and len(b['cats']) == len(itemlist.CATS) + 1, b)

print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
