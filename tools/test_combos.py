#!/usr/bin/env python3
"""Combos and your agent and gloves, the Pi's side (1 Nov 2026, owner: "an option
to change the character model and the gloves" in the 3D window, and "a feature
to test out Skin combos, coming from charms, guns, knifes, gloves, agents etc";
he chose: the agent and gloves kept and shared, combos saved in the app, every
item with yours first, the combo's price). On a throwaway Portfolio, no network:
  * the pickers (/api/combos/parts): each slot's items the 3D viewer can show,
    with the names it is told (a skin's item|kit, each Doppler phase's own; an
    agent's model; a patch's, sticker's or charm's id); a skin without them (a
    vanilla knife) left out; yours first, then the cheapest; by name; in pages;
    "being read" (and the list's run started) while the list is from before;
  * a random combo: a gun, a knife, gloves and an agent, each from its own kind;
  * the price (/api/combos/price): a piece priced as the exterior its float is
    (the nearest one sold), never StatTrak or Souvenir; stickers, a charm and
    patches by name; the total of those priced; a bad request: 400;
  * saved combos (/pf/api/combos...): only known fields with checked values
    kept, newest first, changed in place, deleted, 200 at most; the loadout
    (agent and gloves) kept; none of it makes the pages work their figures out.

    python -X utf8 tools/test_combos.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='combos-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _no_net(req, *a, **k):
    raise OSError('network blocked in test_combos')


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
import app as pfapp  # noqa: E402
from portfolio import combos  # noqa: E402
from steam import icons, itemlist  # noqa: E402


def skin(n, wid, item, cat, kit, paint, mn, mx, wear=None, st=False, phase=None):
    return {'market_hash_name': n, 'weapon': {'id': item, 'weapon_id': wid, 'name': n.split(' | ')[0].lstrip('★ ')},
            'category': {'name': cat}, 'pattern': {'id': kit, 'name': 'x'} if kit else None, 'paint_index': str(paint) if paint else None,
            'min_float': mn, 'max_float': mx, 'wear': {'name': wear} if wear else None, 'stattrak': st, 'phase': phase,
            'rarity': {'name': 'Covert', 'color': '#eb4b4b'}}


FILES = {
    'skins_not_grouped': [
        skin('AK-47 | Redline (Minimal Wear)', 7, 'weapon_ak47', 'Rifles', 'cu_ak47_cobra', 282, 0.1, 0.7, 'Minimal Wear'),
        skin('AK-47 | Redline (Field-Tested)', 7, 'weapon_ak47', 'Rifles', 'cu_ak47_cobra', 282, 0.1, 0.7, 'Field-Tested'),
        skin('StatTrak™ AK-47 | Redline (Field-Tested)', 7, 'weapon_ak47', 'Rifles', 'cu_ak47_cobra', 282, 0.1, 0.7, 'Field-Tested', st=True),
        skin('AWP | Asiimov (Field-Tested)', 9, 'weapon_awp', 'Rifles', 'cu_awp_asimov', 279, 0.18, 1.0, 'Field-Tested'),
        skin('Glock-18 | Fade (Factory New)', 4, 'weapon_glock', 'Pistols', 'aa_fade', 38, 0, 0.08, 'Factory New'),
        skin('M4A4 | Nameless (Factory New)', 16, 'weapon_m4a1', 'Rifles', None, 999, 0, 1, 'Factory New'),      # no kit: left out
        skin('★ Karambit | Doppler (Factory New)', 507, 'weapon_knife_karambit', 'Knives', 'am_doppler_phase2', 419, 0, 0.08, 'Factory New',
             phase='Phase 2'),
        skin('★ Karambit | Doppler (Factory New)', 507, 'weapon_knife_karambit', 'Knives', 'am_ruby_marbleized', 415, 0, 0.08, 'Factory New',
             phase='Ruby'),
        skin('★ Karambit', 507, 'weapon_knife_karambit', 'Knives', None, None, 0, 1),                            # vanilla: left out
        skin('★ Sport Gloves | Vice (Field-Tested)', 5030, 'sporty_gloves', 'Gloves', 'sporty_blue_pink', 10048, 0.06, 0.8, 'Field-Tested'),
        skin('★ Sport Gloves | Vice (Minimal Wear)', 5030, 'sporty_gloves', 'Gloves', 'sporty_blue_pink', 10048, 0.06, 0.8, 'Minimal Wear')],
    'agents': [{'market_hash_name': 'Bloody Darryl The Strapped | The Professionals', 'def_index': '4613',
                'original': {'name': 'customplayer_tm_professional_varf5'}, 'rarity': {'name': 'Superior', 'color': '#d32ce6'}}],
    'patches': [{'market_hash_name': 'Patch | Crazy Banana', 'def_index': '4550'}],
    'stickers': [{'market_hash_name': 'Sticker | Titan (Holo) | Katowice 2014', 'def_index': '76'}],
    'keychains': [{'market_hash_name': "Charm | Lil' Ava", 'def_index': '1'}],
}
os.makedirs(itemlist.folder(), exist_ok=True)
for f in itemlist.FILES:
    itemlist.keep(f, FILES.get(f, []))
PRICE = {'AK-47 | Redline (Field-Tested)': 15.0, 'AK-47 | Redline (Minimal Wear)': 30.0, 'AWP | Asiimov (Field-Tested)': 60.0,
         'Glock-18 | Fade (Factory New)': 900.0, '★ Karambit | Doppler (Factory New)': 1200.0, '★ Sport Gloves | Vice (Field-Tested)': 500.0,
         'Bloody Darryl The Strapped | The Professionals': 7.0, 'Patch | Crazy Banana': 1.5, 'Sticker | Titan (Holo) | Katowice 2014': 40000.0,
         'StatTrak™ AK-47 | Redline (Field-Tested)': 40.0}
server.ms_index = lambda: {n: {'low': p, 'cheapest': 'dmarket', 'listed': 5} for n, p in PRICE.items()}
server.pf_bridge.held_names = lambda: {'AWP | Asiimov (Field-Tested)'}
server.MS_READ_ON_SCREEN = False
asked = []


STEAM_ONLY = {"Charm | Lil' Ava": 3.0}


def fake_all_prices(names, side='sell', currency=None, confirmed=False):
    """Each item on DMarket (cash) and on Steam at half that (wallet money: never the cheapest); a charm on Steam only."""
    asked.append(list(names))
    out = {}
    for n in names:
        if n in PRICE:
            rows = [{'id': 'dmarket', 'label': 'DMarket', 'cash': True, 'price': PRICE[n], 'url': f'https://dm/{n}', 'stale': False},
                    {'id': 'steam', 'label': 'Steam', 'cash': False, 'price': round(PRICE[n] / 2, 2), 'url': 'https://steam', 'stale': False}]
            out[n] = {'rows': rows, 'best': rows[1]}
        elif n in STEAM_ONLY:
            r = {'id': 'steam', 'label': 'Steam', 'cash': False, 'price': STEAM_ONLY[n], 'url': 'https://steam', 'stale': False}
            out[n] = {'rows': [r], 'best': r}
    return out


server.all_prices = fake_all_prices

print('the pickers')
g = server.combo_parts('gun')
names = [t['name'] for t in g['items']]
chk('the guns the viewer shows: yours first, then the cheapest; one without its item|kit left out',
    g['status'] == 'ok' and names == ['AWP | Asiimov', 'AK-47 | Redline', 'Glock-18 | Fade'], names)
ak = g['items'][1]
chk('... with what the viewer is told: weapon_ak47|cu_ak47_cobra, its finish and float range',
    ak['v3d'] == {'kind': 'weapon', 'def': 7, 'item': 'weapon_ak47', 'mn': 0.1, 'mx': 0.7,
                  'paints': [{'paint': 282, 'phase': None, 'kit': 'cu_ak47_cobra'}]}, ak['v3d'])
chk('... yours marked, a price, a picture name', g['items'][0]['own'] and not ak['own'] and ak['from']['price'] == 15.0
    and ak['first'].startswith('AK-47 | Redline'), (g['items'][0]['own'], ak['from'], ak['first']))
k = server.combo_parts('knife')['items']
chk('a knife: each Doppler phase its own kit; a vanilla knife left out', [t['name'] for t in k] == ['Karambit | Doppler']
    and [(p['phase'], p['kit']) for p in k[0]['v3d']['paints']] == [('Phase 2', 'am_doppler_phase2'), ('Ruby', 'am_ruby_marbleized')], k)
gl = server.combo_parts('gloves')['items']
chk('gloves', [t['v3d']['item'] for t in gl] == ['sporty_gloves'] and gl[0]['v3d']['paints'][0]['kit'] == 'sporty_blue_pink')
chk("an agent: its model; a patch, a sticker, a charm: their ids", [server.combo_parts(s)['items'][0]['v3d'] for s in ('agent', 'patch', 'sticker', 'charm')]
    == [{'kind': 'agent', 'id': 'customplayer_tm_professional_varf5'}, {'kind': 'patch', 'id': 4550}, {'kind': 'sticker', 'id': 76},
        {'kind': 'charm', 'id': 1}])
r = server.combo_parts('gun', q='glock')
chk('by name', [t['name'] for t in r['items']] == ['Glock-18 | Fade'] and r['total'] == 1)
r = server.combo_parts('gun', offset=1, limit=1)
chk('in pages', [t['name'] for t in r['items']] == ['AK-47 | Redline'] and r['more'] and r['total'] == 3, r['total'])

print('a random combo')
r = server.combo_random()
chk('a gun, a knife, gloves and an agent, each of its own kind', r['status'] == 'ok'
    and r['gun']['v3d']['kind'] == 'weapon' and r['knife']['v3d']['kind'] == 'knife' and r['gloves']['v3d']['kind'] == 'gloves'
    and r['agent']['v3d']['kind'] == 'agent', {k: (r.get(k) or {}).get('name') for k in ('gun', 'knife', 'gloves', 'agent')})

print('the price')
p = server.combo_price([{'key': 'AK-47 | Redline', 'float': 0.2}, {'key': 'Sport Gloves | Vice', 'float': 0.07},
                        {'key': 'Karambit | Doppler', 'float': 0.01}, {'key': 'Bloody Darryl The Strapped | The Professionals', 'float': None},
                        {'key': 'Not | An Item', 'float': 0.2}],
                       ['Patch | Crazy Banana', "Charm | Lil' Ava"])
got = [(x['name'], x['price']) for x in p['items']]
chk('each piece as the exterior its float is (gloves at 0.07: Minimal Wear, not listed here), never StatTrak',
    got[:4] == [('AK-47 | Redline (Field-Tested)', 15.0), ('★ Sport Gloves | Vice (Minimal Wear)', None),
                ('★ Karambit | Doppler (Factory New)', 1200.0), ('Bloody Darryl The Strapped | The Professionals', 7.0)], got)
chk('... an unknown piece left out; the patch and the charm by name', got[4:] == [('Patch | Crazy Banana', 1.5), ("Charm | Lil' Ava", 3.0)], got)
chk("each at its cheapest CASH listing: Steam's wallet price (half) never; Steam's only when nothing else lists it, said so",
    [x['label'] for x in p['items'][:4] if x['price'] is not None] == ['DMarket'] * 3 and p['items'][5]['label'] == 'Steam'
    and p['items'][5]['wallet'] and not p['items'][0]['wallet'], [(x['label'], x.get('wallet')) for x in p['items']])
chk('the total of those priced, and how many were', p['total'] == 1226.5 and (p['priced'], p['count']) == (5, 6), p)
chk('a float with no exterior of its own: the nearest sold (AK at 0.05 -> Minimal Wear)',
    server.combo_price([{'key': 'AK-47 | Redline', 'float': 0.05}], [])['items'][0]['name'] == 'AK-47 | Redline (Minimal Wear)')

print('the routes')
httpd = server.http.server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
BASE = f'http://127.0.0.1:{httpd.server_address[1]}'


def get(path):
    try:
        with DIRECT.open(BASE + path, timeout=30) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


st, j = get('/api/combos/parts?slot=gloves')
chk('/api/combos/parts', st == 200 and j['data']['items'][0]['v3d']['item'] == 'sporty_gloves')
st, j = get('/api/combos/parts?slot=boots')
chk('... a slot not known: 400', st == 400, (st, j))
st, j = get('/api/combos/price?' + urllib.parse.urlencode({'c': json.dumps({'pieces': [{'key': 'AK-47 | Redline', 'float': 0.2}], 'names': []})}))
chk('/api/combos/price', st == 200 and j['data']['total'] == 15.0, j)
bad = [get('/api/combos/price?' + urllib.parse.urlencode({'c': c}))[0] for c in ('{not json', json.dumps({'pieces': 'x'}))]
chk('... not JSON, not lists: 400', bad == [400, 400], bad)
st, j = get('/api/combos/random')
chk('/api/combos/random', st == 200 and j['data']['status'] == 'ok')

print('the list from before: being read')
started = []
icons.list_job = lambda: started.append(1) or {'started': True}
with open(os.path.join(itemlist.folder(), '_versions.json')) as f:
    v = json.load(f)
v['skins_not_grouped'] = 3
with open(os.path.join(itemlist.folder(), '_versions.json'), 'w') as f:
    json.dump(v, f)
w = server.combo_parts('gloves')
chk('the pickers wait, the list\'s run started', w['status'] == 'wait' and 'being read' in w['reason'] and started, w)
chk('... a random combo too', server.combo_random()['status'] == 'wait')
v['skins_not_grouped'] = itemlist.SLIM_V
with open(os.path.join(itemlist.folder(), '_versions.json'), 'w') as f:
    json.dump(v, f)

print('saved combos')
hooks = []
pfapp._WRITE_HOOKS.append(lambda: hooks.append(1))


def post(path, body):
    st, h, b = pfapp.dispatch('POST', path, json.dumps(body).encode(), {'Content-Type': 'application/json'})
    return st, json.loads(b)


GUN = {'key': 'AK-47 | Redline', 'name': 'AK-47 | Redline', 'first': 'AK-47 | Redline (Field-Tested)', 'item': 'weapon_ak47',
       'kit': 'cu_ak47_cobra', 'def': 7, 'paint': 282, 'float': 0.2, 'seed': 661, 'mn': 0.1, 'mx': 0.7,
       'paints': [{'paint': 282, 'kit': 'cu_ak47_cobra', 'phase': None}], 'own': True, 'evil': '<script>',
       'stickers': [{'n': 'Sticker | Titan (Holo) | Katowice 2014', 'id': 76}] * 7, 'charm': {'n': "Charm | Lil' Ava", 'id': 1, 'pattern': 5}}
AGENT = {'key': 'Bloody Darryl', 'name': 'Bloody Darryl The Strapped | The Professionals', 'id': 'customplayer_tm_professional_varf5',
         'patches': [{'n': 'Patch | Crazy Banana', 'id': 4550}] * 4}
st, j = post('/api/combos/save', {'combo': {'name': 'Red day ' * 20, 'gun': GUN, 'agent': AGENT, 'view': 'agent', 'hold': 'gun',
                                            'knife': {'key': 'Karambit | Doppler', 'item': 'weapon knife', 'kit': 'x'}, 'extra': 1}})
c = j['data']['combo']
chk('saved: the known fields only, each checked', st == 200 and set(c) == {'name', 'gun', 'knife', 'gloves', 'agent', 'view', 'hold', 'id', 'at'}
    and 'evil' not in c['gun'] and 'own' not in c['gun'] and c['view'] == 'agent', c)
chk('... a name at most 60, five stickers, three patches, a piece with a bad item name dropped',
    len(c['name']) <= 60 and len(c['gun']['stickers']) == 5 and len(c['agent']['patches']) == 3 and c['knife'] is None
    and c['gun']['charm'] == {'n': "Charm | Lil' Ava", 'id': 1, 'pattern': 5}, c)
chk('... its float, pattern, range and phases kept', (c['gun']['float'], c['gun']['seed'], c['gun']['mn'], c['gun']['mx']) == (0.2, 661, 0.1, 0.7)
    and c['gun']['paints'] == [{'paint': 282, 'kit': 'cu_ak47_cobra', 'phase': None}])
cid = c['id']
st, j = post('/api/combos/save', {'combo': {'name': 'Second', 'gun': dict(GUN, float=0.5)}})
st2, j2 = post('/api/combos/save', {'id': cid, 'combo': {'name': 'Red day', 'gun': dict(GUN, seed=1)}})
st, h, body = pfapp.dispatch('GET', '/api/combos', b'', {})
lst = json.loads(body)['data']['combos']
chk('changed in place, newest first', st2 == 200 and [x['name'] for x in lst] == ['Red day', 'Second'] and lst[0]['id'] == cid
    and lst[0]['gun']['seed'] == 1, [x['name'] for x in lst])
chk('nothing in it, an id not saved: refused', post('/api/combos/save', {'combo': {'name': 'empty'}})[0] == 400
    and post('/api/combos/save', {'id': 'abcdef123456', 'combo': {'gun': GUN}})[0] == 409)
st, j = post('/api/combos/delete', {'id': cid})
st2, j2 = post('/api/combos/delete', {'id': cid})
chk('deleted; again: not saved any more', st == 200 and st2 == 409 and len(combos.listing()['combos']) == 1, (st, st2))
combos.MAX_COMBOS = 2
post('/api/combos/save', {'combo': {'gun': GUN}})
st, j = post('/api/combos/save', {'combo': {'gun': GUN}})
chk('at most 200 (2 here): delete one first', st == 409 and 'delete one' in j['error'], j)
combos.MAX_COMBOS = 200

print('the loadout')
st, j = post('/api/combos/loadout', {'loadout': {'agent': dict(AGENT, patches=[]), 'gloves': {
    'key': 'Sport Gloves | Vice', 'name': '★ Sport Gloves | Vice', 'first': '★ Sport Gloves | Vice (Field-Tested)', 'item': 'sporty_gloves',
    'kit': 'sporty_blue_pink', 'def': 5030, 'paint': 10048, 'float': 0.3, 'seed': 12}}})
lo = combos.listing()['loadout']
chk('the agent and gloves kept', st == 200 and lo['agent']['id'] == 'customplayer_tm_professional_varf5'
    and (lo['gloves']['item'], lo['gloves']['kit'], lo['gloves']['float'], lo['gloves']['seed']) == ('sporty_gloves', 'sporty_blue_pink', 0.3, 12), lo)
post('/api/combos/loadout', {'loadout': {'agent': {'id': 'not_an_agent'}, 'gloves': None}})
chk('... taken off, or not an agent: none', combos.listing()['loadout'] == {'agent': None, 'gloves': None})
chk("none of it makes the pages work their figures out", not hooks)

httpd.shutdown()
print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
