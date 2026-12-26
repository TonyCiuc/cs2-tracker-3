"""steam/item_schema.py -- turn a Game Coordinator item into its Steam Market
name (full build, Step 2, 19 Oct 2026).

A Storage Unit read (steam/storage_read.py) gives each copy as numbers: a
definition index, a paint index, a float, a quality, attributes. The Portfolio
counts copies by market_hash_name. This module builds the name table from CS2's
own files, as SteamDatabase's GameTracking-CS2 publishes them:

    items_game.txt     definitions, prefabs, paint kits, sticker kits,
                       charms (keychain_definitions), music kits, graffiti tints,
                       highlight reels (a Souvenir highlight charm's match)
    csgo_english.txt   the English names for all of it

and keeps a compact table in <data>/item_schema.json. It is fetched again
(through core/http, at most every REFETCH_S) when a read turns up a definition,
paint, sticker or charm the table doesn't know.

    name(item) -> (market_hash_name, None) or (None, why)

It covers weapons and their skins (StatTrak™, Souvenir, ★ knives and gloves,
wear from the float), stickers, patches, charms (Sticker Slabs and Souvenir
highlight charms too), sealed graffiti, music kits,
agents, cases, capsules, keys, pins and other plain items. A name it can't make
is said so, never guessed: steam/storage_read's self-test compares every
main-inventory copy's name with Steam's own web inventory and blocks an apply
on any difference.
"""
import base64
import json
import os
import re
import threading
import time

from core import clock, config, http, ratelimit, redact

SOURCE, FAMILY = 'gamefiles', 'item_schema'
BASE = 'https://raw.githubusercontent.com/SteamDatabase/GameTracking-CS2/master/game/csgo/pak01_dir/'
ITEMS_URL = BASE + 'scripts/items/items_game.txt'
LANG_URL = BASE + 'resource/csgo_english.txt'
FILE = 'item_schema.json'
REFETCH_S = 6 * 3600
VERSION = 3                     # 2 (19 Oct): names by quality ("Active Genesis Terminal"); 3: highlight charms

ratelimit.register(SOURCE, 6, 3600)        # two files a fetch; a fetch at most every REFETCH_S

# definition indexes with a special name
STICKER, PATCH, KEYCHAIN, MUSIC_KIT, SPRAY, SPRAYPAINT, CASKET, PET = 1209, 4609, 1355, 1314, 1348, 1349, 1201, 4681
ATTR_STICKER0, ATTR_KEYCHAIN0, ATTR_MUSIC, ATTR_TINT, ATTR_KILL_EATER = 113, 299, 166, 233, 80
ATTR_KEYCHAIN0_STICKER, ATTR_FREE_REWARD = 321, 277      # a Sticker Slab's sticker; an unclaimed weekly drop
ATTR_KEYCHAIN0_HIGHLIGHT = 314                           # a highlight charm's match: a highlight_reels key
QUALITY_STRANGE, QUALITY_UNUSUAL, QUALITY_TOURNAMENT, QUALITY_VOLATILE = 9, 3, 12, 14
GC_ONLY_ID = 0xF000000000000000        # ids from here up are made by the game, never Steam assets
WEARS = ((0.07, 'Factory New'), (0.15, 'Minimal Wear'), (0.38, 'Field-Tested'), (0.45, 'Well-Worn'),
         (1.01, 'Battle-Scarred'))
KEEP = ('items', 'prefabs', 'paint_kits', 'sticker_kits', 'music_definitions', 'keychain_definitions',
        'graffiti_tints', 'qualities', 'highlight_reels')

_LOCK = threading.Lock()
_TABLE = [None]
_FETCHED = [0.0]


# ── KeyValues (Valve's text format) ──────────────────────────────────────

_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])|//[^\n]*|\[[^\]\n]*\]|([^\s"{}]+)')


def parse_kv(text, keep_top=None):
    """Valve KeyValues text -> nested dicts. A key that repeats merges its
    blocks (items_game.txt lists "items" many times). keep_top: at depth 2
    (under the root), only these sections are built; the rest is skipped."""
    root = {}
    stack = [root]
    key = None
    skipping = 0
    for m in _TOKEN.finditer(text):
        q, brace, bare = m.group(1), m.group(2), m.group(3)
        if q is None and brace is None and bare is None:
            continue                                   # a comment or a [$CONDITION]
        if skipping:
            if brace == '{':
                skipping += 1
            elif brace == '}':
                skipping -= 1
            continue
        if brace == '{':
            if key is None:
                continue
            if keep_top is not None and len(stack) == 2 and key not in keep_top:
                skipping, key = 1, None
                continue
            cur = stack[-1].get(key)
            if not isinstance(cur, dict):
                cur = {}
                stack[-1][key] = cur
            stack.append(cur)
            key = None
        elif brace == '}':
            if len(stack) > 1:
                stack.pop()
            key = None
        else:
            tok = q if q is not None else bare
            if key is None:
                key = tok
            else:
                stack[-1][key] = tok.replace('\\"', '"').replace('\\n', '\n')
                key = None
    return root


def parse_lang(text):
    """csgo_english.txt -> {token (lower case): English text}."""
    out = {}
    for m in re.finditer(r'^\s*"([^"\n]+)"\s+"((?:[^"\\\n]|\\.)*)"', text, re.M):
        out.setdefault(m.group(1).lower(), m.group(2).replace('\\"', '"'))
    return out


# ── the compact table ────────────────────────────────────────────────────

def _loc(lang, tag):
    """A localisation token, with or without its '#' (items_game.txt has both)."""
    tag = str(tag or '').strip()
    return lang.get(tag.lstrip('#').lower()) if tag else None


def build(items_game, lang):
    """The parsed files -> the compact table this module names items with."""
    ig = items_game.get('items_game') or items_game
    prefabs = ig.get('prefabs') or {}

    def chain(d, seen=None):
        """The definition and every prefab it inherits from, nearest first."""
        seen = seen or set()
        out = [d]
        for p in str(d.get('prefab') or '').split():
            if p in prefabs and p not in seen:
                seen.add(p)
                out += chain(prefabs[p], seen)
        return out

    def look(d, field):
        for x in chain(d):
            if field in x:
                return x[field]
        return None

    # a quality's own name for an item, when the language file has one: the token
    # "<item token>^<quality>" ("Active Genesis Terminal" is a volatile Sealed Genesis
    # Terminal; the Souvenir Highlight Packages are "highlight")
    qnames = {str(q.get('value')): n for n, q in (ig.get('qualities') or {}).items() if isinstance(q, dict)}
    defs = {}
    for k, d in (ig.get('items') or {}).items():
        if not k.isdigit() or not isinstance(d, dict):
            continue
        token = look(d, 'item_name')
        name = _loc(lang, token)
        if not name:
            continue
        by_quality = {qv: v for qv, qn in qnames.items() for v in [_loc(lang, f'{token}^{qn}')] if v}
        pre = ' '.join(str(x.get('prefab') or '') for x in chain(d)).split()
        kind = 'item'
        if look(d, 'item_quality') == 'unusual' or look(d, 'craft_class') == 'unusual':
            kind = 'glove' if 'hands' in pre else 'knife'
        elif 'weapon_base' in pre or str(d.get('name', '')).startswith('weapon_'):
            kind = 'weapon'
        defs[k] = {'n': name, 'k': kind, **({'q': by_quality} if by_quality else {})}
    paints = {}
    for k, d in (ig.get('paint_kits') or {}).items():
        if k.isdigit() and isinstance(d, dict) and k != '0':
            n = _loc(lang, d.get('description_tag'))
            if n:
                paints[k] = n
    stickers, sprays = {}, {}
    for k, d in (ig.get('sticker_kits') or {}).items():
        if k.isdigit() and isinstance(d, dict) and k != '0':
            n = _loc(lang, d.get('item_name'))
            if n:
                (sprays if str(d.get('item_name', '')).lower().startswith('#spraykit') else stickers)[k] = n
                if k not in stickers:
                    stickers[k] = n
    charms = {k: _loc(lang, d.get('loc_name')) for k, d in (ig.get('keychain_definitions') or {}).items()
              if k.isdigit() and isinstance(d, dict) and _loc(lang, d.get('loc_name'))}
    # a highlight charm's match, by highlight_reels key: the language file names it by
    # the reel's id ("HighlightReel_bud2025_gf-karrigan-vs-vitality-on-overpass")
    reels = {k: n for k, d in (ig.get('highlight_reels') or {}).items() if k.isdigit() and isinstance(d, dict)
             for n in [_loc(lang, f"HighlightReel_{d.get('id')}")] if n}
    music = {k: _loc(lang, d.get('loc_name')) for k, d in (ig.get('music_definitions') or {}).items()
             if k.isdigit() and isinstance(d, dict) and _loc(lang, d.get('loc_name'))}
    tints = {}
    for d in (ig.get('graffiti_tints') or {}).values():
        if isinstance(d, dict) and str(d.get('id', '')).isdigit():
            n = lang.get(f"attrib_spraytintvalue_{d['id']}")
            if n:
                tints[d['id']] = n
    return {'v': VERSION, 'defs': defs, 'paints': paints, 'stickers': stickers, 'sprays': sprays,
            'charms': charms, 'reels': reels, 'music': music, 'tints': tints}


# ── naming ───────────────────────────────────────────────────────────────

def wear_of(f):
    if f is None:
        return None
    for top, label in WEARS:
        if float(f) < top:
            return label
    return None


def _attr(item, def_index):
    """An integer attribute: its value, else its bytes (base64, as the
    helper sends the GC's value_bytes) read as a little-endian uint32."""
    for a in item.get('attribute') or []:
        if a.get('def_index') == def_index:
            if a.get('value') is not None:
                return a['value']
            try:
                b = base64.b64decode(a.get('bytes') or '')
            except ValueError:
                return None
            return int.from_bytes(b[:4], 'little') if len(b) >= 4 else None
    return None


def _first(lst):
    return (lst or [{}])[0].get('sticker_id') if lst else None


def applied(item, table=None):
    """Platform step 2: the stickers and charms a GC item carries, and its
    name tag, named from the table (kept on its copy: the Inventory and the
    Timeline show them). -> {stickers, charms, name_tag} or None when it
    carries none. A Sticker or Charm ITEM carries its own kit: that is its
    name, not something applied to it. Reads only the table."""
    t = table or get()
    if not t or item.get('def_index') in (STICKER, PATCH, KEYCHAIN, SPRAY, SPRAYPAINT):
        return None
    out = {'stickers': [], 'charms': [], 'name_tag': item.get('custom_name') or None}
    for s in item.get('stickers') or []:
        n = t['stickers'].get(str(s.get('sticker_id')))
        if n:
            out['stickers'].append({'name': n, 'full_name': 'Sticker | ' + n, 'slot': s.get('slot'),
                                    'wear': s.get('wear')})
    for k in item.get('keychains') or []:
        n = t['charms'].get(str(k.get('sticker_id')))
        if n:
            out['charms'].append({'name': n, 'full_name': 'Charm | ' + n, 'slot': k.get('slot'),
                                  'pattern': k.get('pattern')})
    return out if (out['stickers'] or out['charms'] or out['name_tag']) else None


def name(item, table=None):
    """A GC item (as read_storage.js gives it) -> (market_hash_name, None) or
    (None, why). Reads only the table: no request is sent."""
    t = table or get()
    if not t:
        return None, 'the name table is not loaded'
    d = item.get('def_index')
    dk = str(d)
    q = item.get('quality')
    if d == STICKER or d == PATCH:
        sid = _first(item.get('stickers')) or _attr(item, ATTR_STICKER0)
        n = t['stickers'].get(str(sid))
        return (('Sticker | ' if d == STICKER else 'Patch | ') + n, None) if n else (None, f'sticker kit {sid}')
    if d == KEYCHAIN:
        kid = _first(item.get('keychains')) or _attr(item, ATTR_KEYCHAIN0)
        n = t['charms'].get(str(kid))
        if not n:
            return None, f'charm {kid}'
        sid = _attr(item, ATTR_KEYCHAIN0_STICKER)
        if sid is not None:                       # a Sticker Slab: named after the sticker it holds
            sn = t['stickers'].get(str(sid))
            return (f'{n} | {sn}', None) if sn else (None, f'sticker kit {sid}')
        souv = 'Souvenir ' if q == QUALITY_TOURNAMENT else ''
        rid = _attr(item, ATTR_KEYCHAIN0_HIGHLIGHT)
        if rid is not None:                       # a highlight charm: named after its match, as Steam names it
            rn = (t.get('reels') or {}).get(str(rid))
            return (f'{souv}Charm | {n} | {rn}', None) if rn else (None, f'highlight {rid}')
        return f'{souv}Charm | {n}', None
    if d in (SPRAY, SPRAYPAINT):
        sid = _first(item.get('stickers')) or _attr(item, ATTR_STICKER0)
        n = t['sprays'].get(str(sid)) or t['stickers'].get(str(sid))
        tint = t['tints'].get(str(_attr(item, ATTR_TINT))) if _attr(item, ATTR_TINT) is not None else None
        if not n:
            return None, f'graffiti {sid}'
        return f"{'Sealed Graffiti' if d == SPRAY else 'Graffiti'} | {n}" + (f' ({tint})' if tint else ''), None
    if d == MUSIC_KIT:
        mid = _attr(item, ATTR_MUSIC)
        n = t['music'].get(str(mid))
        if not n:
            return None, f'music kit {mid}'
        st = 'StatTrak™ ' if (item.get('kill_eater_value') is not None or q == QUALITY_STRANGE) else ''
        return f'{st}Music Kit | {n}', None
    df = t['defs'].get(dk)
    if not df:
        return None, f'definition {d}'
    base, kind = (df.get('q') or {}).get(str(q)) or df['n'], df['k']
    paint = item.get('paint_index')
    if kind in ('weapon', 'knife', 'glove'):
        star = '★ ' if kind in ('knife', 'glove') or q == QUALITY_UNUSUAL else ''
        st = 'StatTrak™ ' if (item.get('kill_eater_value') is not None or q == QUALITY_STRANGE) and kind != 'glove' else ''
        souv = 'Souvenir ' if q == QUALITY_TOURNAMENT else ''
        if not paint:                                 # a plain weapon or a vanilla knife: no wear
            return f'{star}{st}{souv}{base}', None
        pn = t['paints'].get(str(paint))
        if not pn:
            return None, f'paint {paint}'
        w = wear_of(item.get('paint_wear'))
        if not w:
            return None, 'no float'
        return f'{star}{st}{souv}{base} | {pn} ({w})', None
    base = base.replace('(Holo/Foil)', '(Holo-Foil)')     # the Market's own spelling of a capsule's name
    if q == QUALITY_TOURNAMENT and not base.startswith('Souvenir'):
        return f'Souvenir {base}', None
    return base, None


def outside_steam(item):
    """Why a GC item isn't in Steam's inventory at all, or None. The game
    keeps these itself (items_game.txt names the attributes): unclaimed weekly
    drop choices, pets, and ids it made up. A pet "cannot trade"; seen 19 Oct,
    a named one is missing from its owner's signed-in list too."""
    try:
        if int(item.get('id')) >= GC_ONLY_ID:
            return 'made by the game, not a Steam item'
    except (TypeError, ValueError):
        return 'no asset id'
    if _attr(item, ATTR_FREE_REWARD):
        return 'an unclaimed weekly drop choice'
    if item.get('def_index') == PET:
        return "a pet, which Steam doesn't list"
    return None


def owner_only(item):
    """An item Steam lists to its owner only: an active (volatile) terminal.
    Seen 19 Oct: missing from the public inventory read, on the signed-in one
    as "Active Genesis Terminal"."""
    return item.get('quality') == QUALITY_VOLATILE


def unknown(items, table=None):
    """The things in these items the table doesn't know -> set of reasons."""
    t = table or get()
    out = set()
    for it in items:
        n, why = name(it, t)
        if n is None and why and why != 'no float':
            out.add(why)
    return out


# ── the cached table and its fetch ───────────────────────────────────────

def _path():
    return os.path.join(config.data_dir(), FILE)


def get():
    """The table: in memory, else <data>/item_schema.json, else None."""
    if _TABLE[0] is None:
        try:
            with open(_path(), encoding='utf-8') as f:
                t = json.load(f)
            if t.get('v') == VERSION:
                _TABLE[0] = t
                _FETCHED[0] = float(t.get('fetched_at') or 0)
        except (OSError, ValueError):
            pass
    return _TABLE[0]


def info():
    t = get()
    return None if not t else {'fetched_at': t.get('fetched_at'), 'defs': len(t['defs']), 'paints': len(t['paints']),
                               'stickers': len(t['stickers']), 'charms': len(t['charms'])}


def _download(url):
    r = http.request(SOURCE, FAMILY, 'GET', url, timeout=60, budgeted=False)
    if not r.ok:
        raise RuntimeError(r.reason or r.error or f'HTTP {r.status}')
    return r.body.decode('utf-8-sig', 'replace')


def fetch(force=False):
    """Fetch both files, build the table and keep it. At most every REFETCH_S
    unless forced. -> (table or None, error or None). Never raises."""
    with _LOCK:
        if not force and get() and clock.now() - _FETCHED[0] < REFETCH_S:
            return get(), None
        try:
            t0 = time.time()
            lang = parse_lang(_download(LANG_URL))
            ig = parse_kv(_download(ITEMS_URL), keep_top=KEEP)
            t = build(ig, lang)
        except Exception as e:
            redact.log('SCHEMA', f'fetch failed: {type(e).__name__}: {e}')
            _FETCHED[0] = clock.now()                 # not again straight away
            return get(), f"couldn't fetch CS2's item names ({type(e).__name__})"
        t['fetched_at'] = int(clock.now())
        t['build_s'] = round(time.time() - t0, 1)
        os.makedirs(config.data_dir(), exist_ok=True)
        tmp = _path() + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(t, f, separators=(',', ':'))
        os.replace(tmp, _path())
        _TABLE[0], _FETCHED[0] = t, clock.now()
        return t, None


def ensure_for(items):
    """Before naming a read: the table, fetched if missing, or again when these
    items hold something it doesn't know (at most every REFETCH_S)."""
    t = get()
    if t is None:
        return fetch(force=True)
    if unknown(items, t) and clock.now() - _FETCHED[0] >= REFETCH_S:
        return fetch(force=True)
    return t, None


def set_table(t):
    """Tests: use this table."""
    _TABLE[0] = t
    _FETCHED[0] = clock.now()
