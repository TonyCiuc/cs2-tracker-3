#!/usr/bin/env python3
"""Inspect in 3D, the Pi's side (1 Nov 2026, owner: "the servers kept
disconnecting me, i'm done with the server side inspecting skin ... inspect
the skins locally"; he chose 3d.chainskins.net's viewer, a Preview "labelled
Preview", and Inspect on a server removed).

On a throwaway Portfolio, no network:
  * a Preview's link (app/inspect_link.preview): byte for byte the published
    tool vector (github.com/vlydev/cs2-masked-inspect-python, "Vector 2"); its
    float, pattern, stickers and charm read back by our own decoder; too many
    stickers, a second charm, a float over 1, a pattern over 1000: None;
  * the item list's slim copies keep the viewer's numbers (a skin's weapon and
    finish, each Doppler phase's own finish, a sticker's, charm's, patch's and
    pin's id, an agent's model) and say which copies were kept before them
    (missing(): read again whole by the list's next run);
  * viewer(name): a gun, a knife, gloves, a sticker, a charm, a patch, a pin
    (a coin isn't one), an agent; a case: None. parts(): stickers or charms
    by every word, shortest names first;
  * /api/3d's answer: the item, or "being read" (and the list's run started)
    while a copy is from before, or "no model"; /api/3d/preview: a link that
    decodes to what was asked, or why not; Inspect on a server is gone.

    python -X utf8 tools/test_v3d.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='v3d-')
atexit.register(shutil.rmtree, TMP, True)


def _no_net(req, *a, **k):
    raise OSError('network blocked in test_v3d')


os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'app'))
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))
import server  # noqa: E402
import inspect_link as il  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


if server.pf_bridge.load() is None:
    sys.exit(f'FAIL: the Portfolio did not load: {server.pf_bridge.error()}')
urllib.request.urlopen = _no_net
from steam import icons, itemlist  # noqa: E402

print("a Preview's link")
v2 = il.preview(60, 440, 0.005411375779658556, 353, rarity=5)
chk('the published tool vector, byte for byte', v2 == il.PREVIEW_HEAD + '00183C20B803280538E9A3C5DD0340E102C246A0D1', v2)
link = il.preview(7, 282, 0.15, 661, [{'slot': 0, 'id': 5144, 'wear': 0.0}, {'slot': 3, 'id': 7436}],
                  [{'slot': 0, 'id': 12, 'pattern': 23958}])
d = il.decode(link)
chk('read back: gun, finish, pattern, float', d and (d['defindex'], d['paintindex'], d['paintseed']) == (7, 282, 661)
    and abs(d['paintwear'] - 0.15) < 1e-6, d)
chk('... its stickers in their slots, its charm with its pattern', [(s['slot'], s['id']) for s in d['stickers']] == [(0, 5144), (3, 7436)]
    and d['charms'] == [{'slot': 0, 'id': 12, 'pattern': 23958}], d)
chk('no XOR key (a tool link), CS2\'s own link form', link.startswith('steam://run/730//+csgo_econ_action_preview%2000'))
six = [{'slot': k, 'id': 100 + k} for k in range(6)]
chk('six stickers, two charms, float 1.5, pattern 1001, no gun: none', il.preview(7, 282, 0.2, 1, six) is None
    and il.preview(7, 282, 0.2, 1, [], [{'id': 1}, {'id': 2}]) is None and il.preview(7, 282, 1.5, 1) is None
    and il.preview(7, 282, 0.2, 1001) is None and il.preview(0, 282) is None and il.preview('x', 1) is None)

print("the item list keeps the viewer's numbers")
FILES = {
    'skins_not_grouped': [
        {'market_hash_name': 'AK-47 | Redline (Field-Tested)', 'weapon': {'id': 'weapon_ak47', 'weapon_id': 7, 'name': 'AK-47'},
         'category': {'name': 'Rifles'}, 'paint_index': '282', 'min_float': 0.1, 'max_float': 0.7, 'wear': {'name': 'Field-Tested'},
         'pattern': {'id': 'cu_ak47_cobra', 'name': 'Redline'}},
        {'market_hash_name': '★ Karambit | Doppler (Factory New)', 'weapon': {'id': 'weapon_knife_karambit', 'weapon_id': 507, 'name': 'Karambit'},
         'category': {'name': 'Knives'}, 'paint_index': '418', 'phase': 'Phase 1', 'min_float': 0, 'max_float': 0.08,
         'pattern': {'id': 'am_doppler_phase1'}},
        {'market_hash_name': '★ Karambit | Doppler (Factory New)', 'weapon': {'id': 'weapon_knife_karambit', 'weapon_id': 507, 'name': 'Karambit'},
         'category': {'name': 'Knives'}, 'paint_index': '415', 'phase': 'Ruby', 'min_float': 0, 'max_float': 0.08,
         'pattern': {'id': 'am_ruby_marbleized'}},
        {'market_hash_name': '★ Sport Gloves | Vice (Field-Tested)', 'weapon': {'id': 'sporty_gloves', 'weapon_id': 5030, 'name': 'Sport Gloves'},
         'category': {'name': 'Gloves'}, 'paint_index': '10048', 'min_float': 0.06, 'max_float': 0.8, 'pattern': {'id': 'Not A Code!'}},
        {'market_hash_name': '★ Karambit', 'weapon': {'weapon_id': 507, 'name': 'Karambit'}, 'category': {'name': 'Knives'},
         'paint_index': None}],
    'stickers': [{'market_hash_name': 'Sticker | Titan (Holo) | Katowice 2014', 'def_index': '76'},
                 {'market_hash_name': 'Sticker | Titan | Katowice 2014', 'def_index': '75'},
                 {'market_hash_name': 'Sticker | Crown (Foil)', 'def_index': '84'}],
    'keychains': [{'market_hash_name': "Charm | Lil' Ava", 'def_index': '1'}],
    'patches': [{'market_hash_name': 'Patch | Crazy Banana', 'def_index': '4550'}],
    'collectibles': [{'market_hash_name': 'Dust II Pin', 'def_index': '6101', 'type': 'Pin'},
                     {'market_hash_name': 'Some Coin', 'def_index': '874', 'type': 'Premier Season Coin'}],
    'agents': [{'market_hash_name': 'Bloody Darryl The Strapped | The Professionals', 'def_index': '4613',
                'original': {'name': 'customplayer_tm_professional_varf5'}}],
}
s = itemlist.slim(FILES['skins_not_grouped'], 'skins_not_grouped')
chk("a skin: its weapon and finish", s[0]['d'] == 7 and s[0]['p'] == 282, s[0])
chk("... and their items_game names for Combos (weapon_ak47|cu_ak47_cobra); a name that isn't one: dropped",
    (s[0]['wi'], s[0]['pk']) == ('weapon_ak47', 'cu_ak47_cobra') and s[3]['wi'] == 'sporty_gloves' and 'pk' not in s[3], s[3])
chk('a plain knife: its weapon, no finish', s[4]['d'] == 507 and 'p' not in s[4], s[4])
chk('an agent: its model name', itemlist.slim(FILES['agents'], 'agents')[0]['cp'] == 'customplayer_tm_professional_varf5')
os.makedirs(itemlist.folder(), exist_ok=True)
for f in itemlist.FILES:
    with open(os.path.join(itemlist.folder(), f + '.json'), 'w') as fh:
        json.dump([], fh)
chk('copies kept before the viewer\'s numbers: missing (read again whole)', itemlist.missing() == list(itemlist.FILES), itemlist.missing())
started = []
icons.list_job = lambda: started.append(1) or {'started': True}
w = server.viewer3d('AK-47 | Redline (Field-Tested)')
chk('/api/3d meanwhile: being read, the list\'s run started', w['status'] == 'wait' and 'being read' in w['reason'] and started, w)
for f in itemlist.FILES:
    itemlist.keep(f, FILES.get(f, []))
chk('kept again: none missing', itemlist.missing() == [], itemlist.missing())

print('what the viewer is told')
v = itemlist.viewer('AK-47 | Redline (Field-Tested)')
chk('a gun: weapon 7, finish 282, its float range, its item|kit', v == {
    'kind': 'weapon', 'def': 7, 'paints': [{'paint': 282, 'phase': None, 'kit': 'cu_ak47_cobra'}], 'mn': 0.1, 'mx': 0.7, 'item': 'weapon_ak47'}, v)
v = itemlist.viewer('★ Karambit | Doppler (Factory New)')
chk('a Doppler: a knife, each phase its own finish', v['kind'] == 'knife' and v['paints'] == [
    {'paint': 418, 'phase': 'Phase 1', 'kit': 'am_doppler_phase1'}, {'paint': 415, 'phase': 'Ruby', 'kit': 'am_ruby_marbleized'}], v)
chk('gloves', itemlist.viewer('★ Sport Gloves | Vice (Field-Tested)')['kind'] == 'gloves')
chk('a sticker, a charm, a patch, a pin, an agent: by id', [(itemlist.viewer(n) or {}).get('id') for n in (
    'Sticker | Crown (Foil)', "Charm | Lil' Ava", 'Patch | Crazy Banana', 'Dust II Pin', 'Bloody Darryl The Strapped | The Professionals')]
    == [84, 1, 4550, 6101, 'customplayer_tm_professional_varf5'])
chk('a coin, a case, nothing: None', itemlist.viewer('Some Coin') is None and itemlist.viewer('Fever Case') is None
    and itemlist.viewer(None) is None)
p = itemlist.parts('sticker', 'titan katowice')
chk('stickers by every word, shortest name first', [x['n'] for x in p] == ['Sticker | Titan | Katowice 2014', 'Sticker | Titan (Holo) | Katowice 2014']
    and p[0]['id'] == 75, p)
chk('charms; another kind: nothing', itemlist.parts('charm', 'ava') == [{'n': "Charm | Lil' Ava", 'id': 1}]
    and server.viewer3d_parts('agent', 'darryl') == [])

print('/api/3d and /api/3d/preview')
w = server.viewer3d('AK-47 | Redline (Field-Tested)')
chk('the item', w['status'] == 'ok' and w['def'] == 7, w)
w = server.viewer3d('Fever Case')
chk('a case: no model, said', w['status'] == 'none' and 'no model' in w['reason'], w)
r = server.viewer3d_preview({'def': '7', 'paint': '282', 'float': '0.2', 'seed': '661', 'stickers': '76~0~0,84~2~0.5',
                             'charm': '1~420'})
d = il.decode(r.get('inspect'))
chk('a Preview link: what was asked', r['status'] == 'ok' and d and d['paintseed'] == 661 and [x['id'] for x in d['stickers']] == [76, 84]
    and d['stickers'][1]['slot'] == 2 and d['charms'][0]['pattern'] == 420, (r, d))
r = server.viewer3d_preview({'def': '7', 'paint': '282', 'float': '0.2', 'seed': '1', 'stickers': ','.join(f'{k}~{k}~0' for k in range(1, 7))})
chk('six stickers: why not', r['status'] == 'bad' and 'five stickers' in r['reason'], r)
r = server.viewer3d_preview({'def': '7', 'paint': '282', 'stickers': 'x~0~0'})
chk('a sticker that isn\'t a number: why not', r['status'] == 'bad', r)
chk('Inspect on a server is gone', not hasattr(server, 'inspect_server_list')
    and not os.path.exists(os.path.join(ROOT, 'app', 'inspect_servers.py')))

print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
