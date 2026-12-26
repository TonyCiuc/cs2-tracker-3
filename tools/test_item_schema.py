#!/usr/bin/env python3
"""Full build, Step 2 (19 Oct 2026): naming Game Coordinator items
(steam/item_schema.py) and checking them against Steam's own list
(portfolio/storage_apply.self_test).

A small items_game.txt + csgo_english.txt in CS2's own format (prefab chains,
repeated sections, tokens with and without '#', comments) checks:
  * the KeyValues reader merges repeated sections and skips unwanted ones;
  * weapons and skins with wear from the float, StatTrak™, Souvenir, ★ knives
    (StatTrak™ too, and a vanilla knife without wear), ★ gloves, stickers,
    patches, charms, Souvenir highlight charms with their match (from repeated
    highlight_reels sections), sealed graffiti with its tint, music kits
    (StatTrak™ too), agents, cases and a capsule's Holo-Foil spelling;
  * what it can't name is said, never guessed (an unknown paint, definition,
    sticker; a default weapon);
  * the table is kept in the data folder and fetched through core/http, again
    only for something unknown and at most every 6 h;
  * the self-test: names and asset ids must match Steam's web inventory
    exactly; one difference, an unnamed copy, a copy only one side has, an
    incomplete or failed web read each block it; pets are left out (the game
    keeps them, Steam doesn't list them);
  * the real copies that held back reddead00700's first read (19 Oct): two
    highlight charms named as Steam names them, and the pet left out.

    python -X utf8 tools/test_item_schema.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='schema-')
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import clock, db, http  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
from steam import item_schema as s  # noqa: E402
from portfolio import storage_apply  # noqa: E402

ITEMS_GAME = r'''"items_game"
{
	"prefabs"
	{
		"weapon_base" { "item_quality" "normal" }
		"rifle" { "prefab" "weapon_base weapon_supports_stickers" }
		"weapon_ak47_prefab" { "prefab" "rifle" "item_name" "#SFUI_WPNHUD_AK47" }
		"melee" { "prefab" "weapon_base" }
		"melee_unusual" { "prefab" "melee" "craft_class" "unusual" }
		"hands" { "item_quality" "normal" }
		"hands_paintable" { "prefab" "hands" "craft_class" "unusual" }
		"csgo_tool" { "item_quality" "unique" }
		"weapon_case_base" { "prefab" "csgo_tool" }
	}
	"items"
	{
		"7" { "name" "weapon_ak47" "prefab" "weapon_ak47_prefab" }
		"507" { "name" "weapon_knife_karambit" "prefab" "melee_unusual" "item_name" "#SFUI_WPNHUD_KnifeKaram" }
		"5030" { "name" "sporty_gloves" "prefab" "hands_paintable" "item_name" "#CSGO_Wearable_v_sporty_glove" }
		"1209" { "name" "sticker" "prefab" "csgo_tool" "item_name" "#CSGO_Tool_Sticker" }
	}
	"qualities"
	{
		"unique" { "value" "4" }
		"volatile" { "value" "14" }
	}
	"graffiti_tints"
	{
		"brick_red" { "id" "1" "hex_color" "#874444" }
	}
	// a comment, and a section nobody needs
	"quest_definitions" { "113" { "name" "not a paint" } }
	"items"
	{
		"4609" { "name" "patch" "prefab" "csgo_tool" "item_name" "#CSGO_Tool_Patch" }
		"1355" { "name" "keychain" "prefab" "csgo_tool" "item_name" "#CSGO_Tool_Keychain" }
		"1348" { "name" "spray" "prefab" "csgo_tool" "item_name" "#CSGO_Tool_Spray" }
		"1314" { "name" "musickit" "prefab" "csgo_tool" }
		"4711" { "name" "customplayer_sas" "item_name" "#CSGO_CustomPlayer_ctm_sas_variantf" }
		"4001" { "name" "crate_community_1" "prefab" "weapon_case_base" "item_name" "#CSGO_crate_community_1" }
		"4324" { "name" "crate_sticker_pack_atlanta" "prefab" "weapon_case_base" "item_name" "#CSGO_crate_atl_legends_holofoil" }
	}
	"paint_kits"
	{
		"0" { "name" "default" "description_tag" "#PaintKit_Default_Tag" }
		"282" { "name" "cu_ak47_cobra" "description_tag" "#PaintKit_cu_ak47_cobra_Tag" }
		"113" { "name" "ak47_t_bus" "description_tag" "PaintKit_ak47_t_bus_Tag" }
		"38" { "name" "aa_fade" "description_tag" "#PaintKit_aa_fade_Tag" }
		"10048" { "name" "glove_sport_vice" "description_tag" "#PaintKit_sporty_vice_Tag" }
	}
	"sticker_kits"
	{
		"0" { "name" "default" "item_name" "#StickerKit_Default" }
		"76" { "name" "cologne2014_navi_holo" "item_name" "#StickerKit_cologne2014_navi_holo" }
		"4552" { "name" "patch_fnatic" "item_name" "#PatchKit_fnatic" }
	}
	"sticker_kits"
	{
		"1697" { "name" "spray_std_axes_crossed" "item_name" "#SprayKit_std_axes_crossed" }
	}
	"keychain_definitions"
	{
		"2" { "name" "kc_missinglink_banana" "loc_name" "#keychain_kc_missinglink_banana" }
		"37" { "name" "kc_sticker_display_case" "loc_name" "#keychain_kc_sticker_display_case" }
		"83" { "name" "kc_bud2025" "loc_name" "#keychain_kc_bud2025" "item_quality" "tournament" }
	}
	"highlight_reels"
	{
		"723" { "id" "bud2025_sf-zywoo-vs-spirit-on-mirage" "map" "de_mirage" }
	}
	"highlight_reels"
	{
		"860" { "id" "bud2025_gf-karrigan-vs-vitality-on-overpass" "map" "de_overpass" }
	}
	"music_definitions"
	{
		"3" { "name" "valve_cs2_01" "loc_name" "#musickit_valve_cs2_01" }
	}
}
'''
LANG = '﻿' + r'''"lang"
{
"Language" "English"
"Tokens"
{
// comment
"SFUI_WPNHUD_AK47"		"AK-47"
"SFUI_WPNHUD_KnifeKaram"		"Karambit"
"CSGO_Wearable_v_sporty_glove"		"Sport Gloves"
"CSGO_Tool_Sticker"		"Sticker"
"PaintKit_cu_ak47_cobra_Tag"		"Redline"
"PaintKit_ak47_t_bus_Tag"		"The Outsiders"
"PaintKit_aa_fade_Tag"		"Fade"
"PaintKit_sporty_vice_Tag"		"Vice"
"StickerKit_cologne2014_navi_holo"		"Natus Vincere (Holo) | Cologne 2014"
"PatchKit_fnatic"		"Fnatic"
"SprayKit_std_axes_crossed"		"Crossed Axes"
"keychain_kc_missinglink_banana"		"Lil' Banana"
"keychain_kc_sticker_display_case"		"Sticker Slab"
"keychain_kc_bud2025"		"Budapest 2025 Highlight"
"HighlightReel_bud2025_sf-zywoo-vs-spirit-on-mirage"		"ZywOo vs Spirit on Mirage"
"HighlightReel_bud2025_gf-karrigan-vs-vitality-on-overpass"		"karrigan vs Vitality on Overpass"
"musickit_valve_cs2_01"		"Valve, CS2"
"CSGO_CustomPlayer_ctm_sas_variantf"		"B Squadron Officer | SAS"
"CSGO_crate_community_1"		"Winter Offensive Weapon Case"
"CSGO_crate_community_1^volatile"		"Active Winter Offensive Weapon Case"
"CSGO_crate_atl_legends_holofoil"		"Atlanta 2017 Legends (Holo/Foil)"
"Attrib_SprayTintValue_1"		"Brick Red"
"Quoted"		"Say \"hi\""
}
}
'''

print('reading the files')
kv = s.parse_kv(ITEMS_GAME, keep_top=s.KEEP)
ig = kv['items_game']
chk('repeated sections merge', set(ig['items']) == {'7', '507', '5030', '1209', '4609', '1355', '1348', '1314', '4711',
                                                    '4001', '4324'} and '1697' in ig['sticker_kits'])
chk('unwanted sections are skipped', 'quest_definitions' not in ig)
lang = s.parse_lang(LANG)
chk('tokens are read case-blind, quotes unescaped', lang['sfui_wpnhud_ak47'] == 'AK-47' and lang['quoted'] == 'Say "hi"')
T = s.build(kv, lang)
s.set_table(T)

print('naming')


def it(d, paint=None, wear=None, seed=None, q=4, ke=None, stickers=None, keychains=None, attrs=None):
    return {'def_index': d, 'paint_index': paint, 'paint_wear': wear, 'paint_seed': seed, 'quality': q,
            'kill_eater_value': ke, 'stickers': stickers or [], 'keychains': keychains or [], 'attribute': attrs or []}


CASES = [
    (it(7, 282, 0.2), 'AK-47 | Redline (Field-Tested)'),
    (it(7, 282, 0.0699), 'AK-47 | Redline (Factory New)'),
    (it(7, 282, 0.07), 'AK-47 | Redline (Minimal Wear)'),
    (it(7, 282, 0.38), 'AK-47 | Redline (Well-Worn)'),
    (it(7, 282, 0.45), 'AK-47 | Redline (Battle-Scarred)'),
    (it(7, 113, 0.1), 'AK-47 | The Outsiders (Minimal Wear)'),
    (it(7, 282, 0.2, q=9, ke=12), 'StatTrak™ AK-47 | Redline (Field-Tested)'),
    (it(7, 282, 0.2, q=12), 'Souvenir AK-47 | Redline (Field-Tested)'),
    (it(507, 38, 0.01, q=3), '★ Karambit | Fade (Factory New)'),
    (it(507, 38, 0.01, q=3, ke=0), '★ StatTrak™ Karambit | Fade (Factory New)'),
    (it(507, None, None, q=3), '★ Karambit'),
    (it(5030, 10048, 0.2, q=3), '★ Sport Gloves | Vice (Field-Tested)'),
    (it(1209, stickers=[{'slot': 0, 'sticker_id': 76}]), 'Sticker | Natus Vincere (Holo) | Cologne 2014'),
    (it(4609, attrs=[{'def_index': 113, 'value': 4552}]), 'Patch | Fnatic'),
    (it(1355, keychains=[{'slot': 0, 'sticker_id': 2}]), "Charm | Lil' Banana"),
    (it(1348, stickers=[{'slot': 0, 'sticker_id': 1697}], attrs=[{'def_index': 233, 'value': 1}]),
     'Sealed Graffiti | Crossed Axes (Brick Red)'),
    (it(1314, attrs=[{'def_index': 166, 'value': 3}]), 'Music Kit | Valve, CS2'),
    (it(1314, q=9, ke=0, attrs=[{'def_index': 166, 'value': 3}]), 'StatTrak™ Music Kit | Valve, CS2'),
    (it(4711), 'B Squadron Officer | SAS'),
    (it(4001), 'Winter Offensive Weapon Case'),
    (it(4324), 'Atlanta 2017 Legends (Holo-Foil)'),
    (it(7), 'AK-47'),
    (it(7, q=9, ke=3), 'StatTrak™ AK-47'),
    # the GC sends value_bytes; the helper passes them on as base64
    (it(1314, attrs=[{'def_index': 166, 'value': None, 'bytes': 'AwAAAA=='}]), 'Music Kit | Valve, CS2'),
    (it(1355, attrs=[{'def_index': 299, 'value': None, 'bytes': 'AgAAAA=='},
                     {'def_index': 306, 'value': None, 'bytes': 'OfYAAA=='}]), "Charm | Lil' Banana"),
    (it(1355, q=8, attrs=[{'def_index': 299, 'value': None, 'bytes': 'JQAAAA=='},
                          {'def_index': 321, 'value': None, 'bytes': 'TAAAAA=='}]),
     'Sticker Slab | Natus Vincere (Holo) | Cologne 2014'),
    # a Souvenir highlight charm: its match is a highlight_reels key (attribute 314)
    (it(1355, q=12, attrs=[{'def_index': 299, 'value': None, 'bytes': 'UwAAAA=='},
                           {'def_index': 314, 'value': None, 'bytes': 'XAMAAA=='}]),
     'Souvenir Charm | Budapest 2025 Highlight | karrigan vs Vitality on Overpass'),
    (it(1355, q=12, attrs=[{'def_index': 299, 'value': 83}, {'def_index': 314, 'value': 723}]),
     'Souvenir Charm | Budapest 2025 Highlight | ZywOo vs Spirit on Mirage'),
]
bad = [(want, s.name(i)) for i, want in CASES if s.name(i) != (want, None)]
chk(f'{len(CASES)} kinds of item are named exactly', not bad, bad)
chk('an unknown paint is said, not guessed', s.name(it(7, 999, 0.2)) == (None, 'paint 999'))
chk('an unknown definition is said', s.name(it(31337)) == (None, 'definition 31337'))
chk('an unknown sticker is said', s.name(it(1209, stickers=[{'slot': 0, 'sticker_id': 5}])) == (None, 'sticker kit 5'))
chk('a Sticker Slab with an unknown sticker is said', s.name(it(1355, attrs=[{'def_index': 299, 'value': 37},
                                                                        {'def_index': 321, 'value': 5}]))
    == (None, 'sticker kit 5'))
chk('repeated highlight_reels sections merge', set(T['reels']) == {'723', '860'}, T['reels'])
chk("a highlight charm whose match the table doesn't know is said", s.name(it(1355, q=12, attrs=[
    {'def_index': 299, 'value': 83}, {'def_index': 314, 'value': 999}])) == (None, 'highlight 999'))
chk('broken attribute bytes are not read as a number', s._attr({'attribute': [{'def_index': 166, 'bytes': '%%'}]}, 166)
    is None and s._attr({'attribute': [{'def_index': 166, 'bytes': 'AQ=='}]}, 166) is None)
chk('unknown() lists what to fetch again', s.unknown([it(7, 999, 0.2), it(7), it(31337)]) == {'paint 999',
                                                                                          'definition 31337'})

print('items the game keeps outside Steam')
chk('an id the game made up', s.outside_steam({'id': '17293822569102708641', 'def_index': 4001}))
chk('an unclaimed weekly drop choice', s.outside_steam(
    {'id': '54173560616', 'attribute': [{'def_index': 277, 'value': None, 'bytes': 'AQAAAA=='}]})
    == 'an unclaimed weekly drop choice')
chk('an active (volatile) terminal is a Steam item, listed to its owner only (seen 19 Oct)',
    s.outside_steam({'id': '54225577512', 'quality': 14}) is None and s.owner_only({'quality': 14})
    and not s.owner_only({'quality': 4}))
chk("an item's name for its quality, from the language file's token^quality (\"Active Genesis Terminal\")",
    s.name(it(4001, q=14)) == ('Active Winter Offensive Weapon Case', None)
    and s.name(it(4001)) == ('Winter Offensive Weapon Case', None))
chk("a pet: the game keeps it, Steam doesn't list it (seen 19 Oct)",
    s.outside_steam({'id': '53991510227', 'def_index': 4681, 'quality': 4}) == "a pet, which Steam doesn't list")
chk('an ordinary item is a Steam item', s.outside_steam({'id': '54225569511', 'quality': 4,
                                                          'attribute': [{'def_index': 75, 'value': 1792972800}]})
    is None)

print('the table, kept and fetched')
s._TABLE[0] = None
chk('no table before the first fetch', s.get() is None)
ts = http.ScriptedTransport()
http.set_transport(ts)
ts.add('GET', s.LANG_URL, body=LANG.encode())
ts.add('GET', s.ITEMS_URL, body=ITEMS_GAME.encode())
t, err = s.ensure_for([it(7, 282, 0.2)])
chk('the first read fetches both files through core/http', t and not err and s.name(it(7, 282, 0.2))[0]
    == 'AK-47 | Redline (Field-Tested)', err)
chk('the table is kept in the data folder', os.path.exists(os.path.join(TMP, 'item_schema.json')))
calls = len(ts.calls)
s._TABLE[0] = None
chk('it is read back after a restart', s.get() and s.get()['paints']['282'] == 'Redline')
t, err = s.ensure_for([it(7, 999, 0.2)])
chk('something unknown within 6 h does not fetch again', t is s.get() and len(ts.calls) == calls)
s._FETCHED[0] -= 7 * 3600
t, err = s.ensure_for([it(7, 999, 0.2)])
chk('after 6 h something unknown fetches again', len(ts.calls) == calls + 2)
t, err = s.ensure_for([it(7, 282, 0.2)])
chk('nothing unknown fetches nothing', len(ts.calls) == calls + 2)
ts.reset('GET', s.LANG_URL)
ts.add('GET', s.LANG_URL, status=503)
s._FETCHED[0] -= 7 * 3600
t, err = s.ensure_for([it(7, 999, 0.2)])
chk('a failed fetch keeps the table it had and says why', t is s.get() and t['paints']['282'] == 'Redline' and err, err)

print('the self-test')
gc = [{'asset_id': '1', 'name': 'AK-47 | Redline (Field-Tested)', 'why': None},
      {'asset_id': '2', 'name': 'Winter Offensive Weapon Case', 'why': None}]
web = {'items': [{'asset_id': '1', 'market_hash_name': 'AK-47 | Redline (Field-Tested)'},
                 {'asset_id': '2', 'market_hash_name': 'Winter Offensive Weapon Case'}], 'count': 2}
st = storage_apply.self_test(gc, web)
chk('matching names and ids pass', st['ok'] and st['matched'] == 2, st)
web2 = {'items': [web['items'][0], {'asset_id': '2', 'market_hash_name': 'Winter Offensive Case'}]}
st = storage_apply.self_test(gc, web2)
chk('one different name blocks it', not st['ok'] and st['mismatched'] == [
    {'asset_id': '2', 'ours': 'Winter Offensive Weapon Case', 'steam': 'Winter Offensive Case'}], st)
st = storage_apply.self_test(gc + [{'asset_id': '3', 'name': None, 'why': 'paint 9'}],
                             {'items': web['items'] + [{'asset_id': '3', 'market_hash_name': 'X'}]})
chk('an unnamed copy blocks it', not st['ok'] and st['unnamed'][0]['why'] == 'paint 9')
st = storage_apply.self_test(gc, {'items': web['items'][:1]})
chk('a copy only the GC has blocks it', not st['ok'] and st['only_gc'][0]['asset_id'] == '2')
st = storage_apply.self_test(gc[:1], web)
chk('a copy only Steam lists blocks it', not st['ok'] and st['only_web'][0]['asset_id'] == '2')
st = storage_apply.self_test(gc, {**web, 'incomplete': True})
chk('an incomplete web read blocks it', not st['ok'] and 'incomplete' in st['reason'])
st = storage_apply.self_test(gc, {'error': True, 'message': 'private'})
chk('a failed web read blocks it', not st['ok'] and 'private' in st['reason'])
st = storage_apply.self_test([], {'items': []})
chk('nothing to compare blocks it', not st['ok'])
later = int(clock.now()) + 86400
extra = [{'asset_id': '7', 'name': 'Storage Unit', 'why': None, 'def_index': 1201},
         {'asset_id': '8', 'name': None, 'why': None, 'outside': 'an unclaimed weekly drop choice'},
         {'asset_id': '9', 'name': 'AK-47 | Redline (Field-Tested)', 'why': None, 'tradable_after': later}]
st = storage_apply.self_test(gc + extra, web)
chk('units, items outside Steam and held items a public read hides are left out',
    st['ok'] and st['skipped'] == {'units': 1, 'outside_steam': 1, 'held_hidden': 1}, st)
st = storage_apply.self_test(gc + extra, {**web, 'signed_in': True})
chk('a signed-in read shows held items, so a missing one blocks it',
    not st['ok'] and [x['asset_id'] for x in st['only_gc']] == ['9'], st)
st = storage_apply.self_test(gc + extra[2:], {'items': web['items'] + [{'asset_id': '9', 'market_hash_name': 'X'}]})
chk('a held item Steam does list is still compared', not st['ok'] and st['mismatched'][0]['asset_id'] == '9', st)

print('a real read (scrubbed, trimmed: portfolio/tests/fixtures/gc)')
FIX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'portfolio', 'tests', 'fixtures', 'gc')
read = [json.loads(x) for x in open(os.path.join(FIX, 'read_sample.jsonl'), encoding='utf-8')]
res = {'inventory': next(x for x in read if x['type'] == 'inventory')['items'],
       'units': [x for x in read if x['type'] == 'unit']}
with open(os.path.join(FIX, 'names_sample.json'), encoding='utf-8') as f:
    s.set_table(json.load(f))
with open(os.path.join(FIX, 'web_sample.json'), encoding='utf-8') as f:
    web = json.load(f)
real_now = clock.now
clock.now = lambda: 1792396800                  # 19 Oct 2026, the day of the read: its trade holds still run
named = storage_apply.name_read(res)
chk('every copy in its units is named', not named['unknown'] and all(c['name'] for u in named['units']
                                                                   for c in u['copies']), named['unknown'])
st = storage_apply.self_test(named['inventory'], web)
chk("the main inventory matches Steam's list, leaving out units, game-only items and hidden held items",
    st['ok'] and st['matched'] == web['count'] and st['skipped'] == {'units': 2, 'outside_steam': 2, 'held_hidden': 4},
    {k: v for k, v in st.items() if k != 'matched'})
want = {"Charm | ", 'Sticker Slab | ', 'Music Kit | '}
got = {w for w in want for c in named['inventory'] if (c['name'] or '').startswith(w)}
chk('charms, Sticker Slabs and a music kit read from their attribute bytes', got == want, got)
volatile = next(c for c in named['inventory'] if c['def_index'] == 5176 and c['owner_only'])
chk('the active terminal is named as Steam names it', volatile['name'] == 'Active Genesis Terminal', volatile)
signed = {**web, 'signed_in': True, 'items': web['items'] + [{'asset_id': volatile['asset_id'],
                                                               'market_hash_name': 'Active Genesis Terminal'}]}
st = storage_apply.self_test([c for c in named['inventory'] if (c.get('tradable_after') or 0) <= clock.now()
                              or c['def_index'] == 1201 or c['outside']], signed)
chk("a signed-in list shows it, and it matches (19 Oct: 'Sealed' here, 'Active' on Steam blocked the read)",
    st['ok'] and not st['mismatched'], {k: v for k, v in st.items() if k != 'matched'})
st = storage_apply.self_test([dict(volatile, name='Sealed Genesis Terminal')], {'items': [
    {'asset_id': volatile['asset_id'], 'market_hash_name': 'Active Genesis Terminal'}], 'signed_in': True})
chk('a blocked read says which copy, both names', 'first: Sealed Genesis Terminal here, Active Genesis Terminal on Steam'
    in st['reason'], st['reason'])
hl = json.load(open(os.path.join(FIX, 'read_highlights.json'), encoding='utf-8'))
named_hl = storage_apply.name_read({'inventory': hl['inventory'], 'units': []})
by = {c['asset_id']: c for c in named_hl['inventory']}
chk("19 Oct, reddead00700: both highlight charms are named as Steam names them",
    all(by[w['asset_id']]['name'] == w['market_hash_name'] for w in hl['web']['items']),
    [(by[w['asset_id']]['name'], w['market_hash_name']) for w in hl['web']['items']])
st = storage_apply.self_test(named_hl['inventory'], hl['web'])
chk('... and the pet is left out, so the read goes ahead', st['ok'] and st['matched'] == 2
    and st['skipped']['outside_steam'] == 1, {k: v for k, v in st.items() if k != 'matched'})
clock.now = real_now

print()
print('FAILED: ' + ', '.join(fails) if fails else 'all ok')
sys.exit(1 if fails else 0)
