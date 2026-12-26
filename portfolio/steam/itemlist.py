"""steam/itemlist.py -- every CS2 item, grouped for Browse (31 Oct 2026).

owner: "Similarly how csfloat has it, I want to have buttons ... about all
skins in cs2 existance. Every single page needs to display the picture of the
item, item name, when I click on it, gives me the full availability of that
item, in terms of float, normal, star track, souvenir etc."

The public CS2 item list (icons.py reads it once a week for its pictures)
also says what each item is: its weapon and category, rarity, float range,
StatTrak/Souvenir, exterior, Doppler phase, collections and cases, a
sticker's effect and tournament, a container's type. keep() stores a slim
copy of each file read (<data>/itemlist/<file>.json: those fields only, no
descriptions or picture addresses); groups() makes one group of each thing
you'd call one item: a skin with all its exteriors, StatTrak and Souvenir
(Doppler phases share one market name, so one group lists its phases), a
music kit with its StatTrak twin, a sticker.

  keep(file, items)   the slim copy of one file of the list
  missing()           the files with no slim copy yet (or one kept before SLIM_V)
  groups()            {key: group}, rebuilt when a slim copy changes
  viewer(name)        what the 3D viewer is told to show for one market name
  parts(kind, q)      stickers or charms by name, for a Preview
  collections()       every collection, each item named by its Browse group (1 Nov 2026)
  collection(key)     one, by its id or its name; collection_of(name): an item's collections
  CATS                the categories, in Browse's order

1 Nov 2026 (owner: the 3D viewer in place of inspecting on a server): each slim
copy also keeps the game's own numbers the viewer is told an item by: a skin's
weapon (definition index) and finish (paint index), a sticker's, charm's,
patch's or pin's id, an agent's model name.
"""
import json
import os
import re
import threading

from core import config

FILES = ('skins_not_grouped', 'stickers', 'sticker_slabs', 'keychains', 'highlights', 'crates', 'keys',
         'agents', 'patches', 'graffiti', 'music_kits', 'collectibles', 'skins', 'collections')
# 'skins' is the same skins grouped (one entry per finish, no market name): only it names a skin's
# collections and cases, which it adds to the groups the others make
# (id, label): the bar's order
CATS = (('rifles', 'Rifles'), ('pistols', 'Pistols'), ('smgs', 'SMGs'), ('heavy', 'Heavy'), ('knives', 'Knives'),
        ('gloves', 'Gloves'), ('zeus', 'Zeus x27'), ('agents', 'Agents'), ('containers', 'Containers'),
        ('stickers', 'Stickers'), ('charms', 'Charms'), ('patches', 'Patches'), ('graffiti', 'Graffiti'),
        ('music', 'Music kits'), ('collectibles', 'Collectibles'))
_WEAPON_CATS = {'Rifles': 'rifles', 'Pistols': 'pistols', 'SMGs': 'smgs', 'Heavy': 'heavy', 'Knives': 'knives',
                'Gloves': 'gloves', 'Equipment': 'zeus'}
# a container's type as the list names it -> what the page calls it
_CRATE_TYPES = {'Souvenir': 'Souvenir Package', None: 'Other', '': 'Other'}
_STICKER_EFFECTS = {'Other': 'Paper'}
WEARS = {'Factory New': 'FN', 'Minimal Wear': 'MW', 'Field-Tested': 'FT', 'Well-Worn': 'WW', 'Battle-Scarred': 'BS'}
WEAR_ORDER = ('FN', 'MW', 'FT', 'WW', 'BS')
_WEAR_RE = re.compile(r' \((Factory New|Minimal Wear|Field-Tested|Well-Worn|Battle-Scarred)\)$')
# rarity, low to high, whatever the kind of item calls it (Rarity sort)
RARITY_RANK = {'Default': 0, 'Consumer Grade': 1, 'Base Grade': 1, 'Industrial Grade': 2, 'Mil-Spec Grade': 3,
               'High Grade': 3, 'Distinguished': 3, 'Restricted': 4, 'Remarkable': 4, 'Exceptional': 4,
               'Classified': 5, 'Exotic': 5, 'Superior': 5, 'Covert': 6, 'Extraordinary': 6, 'Master': 6,
               'Contraband': 7}
_MAX_NAMES = 6           # collections or cases kept per item (a sticker can be in dozens of capsules)
# the slim copies' shape: 2 (1 Nov 2026) adds the viewer's numbers. A copy kept before is
# read again whole by the next hourly list run (icons.list_tick); Browse uses it until then
SLIM_V = 4                # 3 (1 Nov 2026): collections, and a case's knives and gloves; 4: the viewer's item|kit names
VERSIONS = '_versions.json'
# the files whose items have an id of their own (the list's def_index)
_ID_FILES = ('stickers', 'keychains', 'agents', 'patches', 'collectibles')
_CODE = re.compile(r'^[a-z0-9_]{1,80}$')   # an items_game name (weapon_ak47, cu_fireserpent_ak47_bravo)
_cache = {'sig': None, 'groups': {}}
_vcache = {'sig': None, 'names': {}}
_ccache = {'sig': None, 'list': [], 'by': {}, 'of': {}}
_MAX_RARE = 200          # a case's knives and gloves kept (the first case: 65)
# a collection names its stickers, charms and graffiti without what the market puts first
_COLL_PREFIX = {'sticker': 'Sticker | ', 'keychain': 'Charm | ', 'graffiti': 'Graffiti | '}
_lock = threading.Lock()


def folder():
    return os.path.join(config.data_dir(), 'itemlist')


def _path(file):
    return os.path.join(folder(), file + '.json')


def _int(v):
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if 0 < n < 10 ** 7 and not isinstance(v, bool) else None


def _name(v, field='name'):
    return v.get(field) if isinstance(v, dict) and isinstance(v.get(field), str) and v.get(field) else None


def slim(items, file=''):
    """The fields Browse uses of one file's items, those with a market name
    only (what can be listed; 'skins', by name: its collections and cases).
    Unknown shapes are skipped, never an error."""
    out = []
    for x in items if isinstance(items, list) else ():
        # 1 Nov 2026 (owner: "items to be selected based on their collection"): a collection, its
        # cases and what it holds by name; weapons (skins) or the rest (stickers, graffiti, charms, agents)
        if file == 'collections':
            if isinstance(x, dict) and isinstance(x.get('name'), str) and x['name'] and isinstance(x.get('id'), str):
                its, kinds = [], {}
                for it in x.get('contains') or []:
                    k = str((it or {}).get('id') or '').split('-')[0] if isinstance(it, dict) else ''
                    n = _name(it)
                    if n and k in _COLL_PREFIX and not n.startswith(_COLL_PREFIX[k]):
                        n = _COLL_PREFIX[k] + n         # the list names them bare; the market doesn't
                    if n and n not in its:
                        its.append(n)
                    kinds[k] = kinds.get(k, 0) + 1
                e = {'id': x['id'], 'n': x['name'], 'it': its,
                     'k': 'weapons' if kinds and max(kinds, key=kinds.get) == 'skin' else 'other'}
                if isinstance(x.get('release_date'), str) and x['release_date']:
                    e['dt'] = x['release_date'][:10]
                cr = [n for n in (_name(c) for c in (x.get('crates') or [])[:_MAX_NAMES]) if n]
                if cr:
                    e['cr'] = cr
                if its:
                    out.append(e)
            continue
        if file == 'skins' and isinstance(x, dict) and isinstance(x.get('name'), str) and x['name']:
            e = {'n': x['name']}
            for k, src in (('col', 'collections'), ('cr', 'crates')):
                names = [n for n in (_name(c) for c in (x.get(src) or [])[:_MAX_NAMES]) if n]
                if names:
                    e[k] = names
            if len(e) > 1:
                out.append(e)
            continue
        if not isinstance(x, dict) or not isinstance(x.get('market_hash_name'), str) or not x['market_hash_name']:
            continue
        if x.get('marketable') is False:
            continue
        e = {'n': x['market_hash_name']}
        for k, v in (('w', _name(x.get('weapon'))), ('c', _name(x.get('category'))), ('r', _name(x.get('rarity'))),
                     ('rc', _name(x.get('rarity'), 'color')), ('wear', _name(x.get('wear'))),
                     ('tn', _name(x.get('tournament')) or (x.get('tournament_event') if isinstance(x.get('tournament_event'), str) else None)),
                     ('tm', _name(x.get('team'))), ('ph', x.get('phase') if isinstance(x.get('phase'), str) else None),
                     ('ty', x.get('type') if isinstance(x.get('type'), str) else None),
                     ('ef', x.get('effect') if isinstance(x.get('effect'), str) else None)):
            if v:
                e[k] = v
        for k, src in (('mn', 'min_float'), ('mx', 'max_float')):
            v = x.get(src)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1:
                e[k] = v
        # 1 Nov 2026: the 3D viewer's numbers (a Doppler's phases each have their own finish)
        if file == 'skins_not_grouped':
            d, p = _int((x.get('weapon') or {}).get('weapon_id') if isinstance(x.get('weapon'), dict) else None), _int(x.get('paint_index'))
            if d:
                e['d'] = d
            if p:
                e['p'] = p
            # 1 Nov 2026 (Combos, the 3D window's gloves): the viewer names gloves and the weapon an agent
            # holds as item|kit, items_game's names (weapon_ak47|cu_fireserpent_ak47_bravo)
            for k, v in (('wi', (x.get('weapon') or {}).get('id') if isinstance(x.get('weapon'), dict) else None),
                         ('pk', (x.get('pattern') or {}).get('id') if isinstance(x.get('pattern'), dict) else None)):
                if isinstance(v, str) and _CODE.match(v):
                    e[k] = v
        elif file in _ID_FILES and _int(x.get('def_index')):
            e['d'] = _int(x.get('def_index'))
        if file == 'crates':            # a case's knives and gloves, for its collection (1 Nov 2026)
            rare = [n for n in (_name(r) for r in (x.get('contains_rare') or [])[:_MAX_RARE]) if n]
            if rare:
                e['rare'] = rare
        if file == 'agents':
            cp = (x.get('original') or {}).get('name') if isinstance(x.get('original'), dict) else None
            if isinstance(cp, str) and cp.startswith('customplayer_'):
                e['cp'] = cp
        if x.get('stattrak') is True:
            e['st'] = 1
        if x.get('souvenir') is True:
            e['sv'] = 1
        for k, src in (('col', 'collections'), ('cr', 'crates')):
            names = [n for n in (_name(c) for c in (x.get(src) or [])[:_MAX_NAMES]) if n]
            if names:
                e[k] = names
        out.append(e)
    return out


def keep(file, items):
    """Store the slim copy of one file (written whole, then moved into place).
    -> how many items it holds"""
    rows = slim(items, file)
    os.makedirs(folder(), exist_ok=True)
    tmp = _path(file) + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(rows, f, ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, _path(file))
    v = _versions()
    if v.get(file) != SLIM_V:
        v[file] = SLIM_V
        tmp = os.path.join(folder(), VERSIONS + '.tmp')
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(v, f)
        os.replace(tmp, os.path.join(folder(), VERSIONS))
    return len(rows)


def _versions():
    try:
        with open(os.path.join(folder(), VERSIONS), encoding='utf-8') as f:
            v = json.load(f)
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def missing():
    v = _versions()
    return [f for f in FILES if not os.path.exists(_path(f)) or v.get(f) != SLIM_V]


def base(n):
    """An item's group: its market name without ★, StatTrak™, Souvenir and
    the exterior. -> (key, star, stattrak, souvenir, wear FN..BS or None)"""
    s = n.strip()
    star = s.startswith('★')
    s = s.lstrip('★').strip()
    st = s.startswith('StatTrak™ ')
    if st:
        s = s[len('StatTrak™ '):]
    sv = s.startswith('Souvenir ') and not s.startswith('Souvenir Charm')
    if sv:
        s = s[len('Souvenir '):]
    m = _WEAR_RE.search(s)
    wear = WEARS[m.group(1)] if m else None
    if m:
        s = s[:m.start()]
    return s, star, st, sv, wear


def _where(file, e):
    """(cat, sub) of one slim item."""
    if file == 'skins_not_grouped':
        cat = _WEAPON_CATS.get(e.get('c'))
        return (cat, e.get('w') or 'Other') if cat else (None, None)
    if file == 'stickers':
        return 'stickers', _STICKER_EFFECTS.get(e.get('ef'), e.get('ef') or 'Paper')
    if file == 'keychains':
        return 'charms', 'Charms'
    if file == 'highlights':
        return 'charms', 'Souvenir highlights'
    if file == 'sticker_slabs':
        return 'charms', 'Sticker slabs'
    if file == 'crates':
        return 'containers', _CRATE_TYPES.get(e.get('ty'), e.get('ty'))
    if file == 'keys':
        return 'containers', 'Keys'
    if file == 'agents':
        return 'agents', e.get('tm') or 'Other'
    if file == 'collectibles':
        return 'collectibles', e.get('ty') or 'Other'
    return {'patches': 'patches', 'graffiti': 'graffiti', 'music_kits': 'music'}.get(file), None


def _read(file):
    try:
        with open(_path(file), encoding='utf-8') as f:
            rows = json.load(f)
        return rows if isinstance(rows, list) else []
    except (OSError, ValueError):
        return []


def build():
    """{key: group} from the slim copies on disk. A group:
    {key, cat, sub, name, weapon, skin, star, rarity, color, mn, mx,
     phases, collections, cases, tournament, variants: [{n, wear, st, sv}]}"""
    out = {}
    for file in FILES:
        if file in ('skins', 'collections'):
            continue
        for e in _read(file):
            n = e.get('n')
            if not isinstance(n, str):
                continue
            cat, sub = _where(file, e)
            if not cat:
                continue
            key, star, st, sv, wear = base(n)
            g = out.get(key)
            if g is None:
                weapon, _, skin = key.partition(' | ')
                g = out[key] = {
                    'key': key, 'cat': cat, 'sub': sub, 'name': key, 'weapon': e.get('w') or (weapon if skin else None),
                    'skin': skin or None, 'star': False, 'rarity': e.get('r'), 'color': e.get('rc'),
                    'mn': e.get('mn'), 'mx': e.get('mx'), 'phases': [], 'collections': e.get('col') or [],
                    'cases': e.get('cr') or [], 'tournament': e.get('tn'), 'variants': []}
            g['star'] = g['star'] or star
            if e.get('ph') and e['ph'] not in g['phases']:
                g['phases'].append(e['ph'])
            if not any(v['n'] == n for v in g['variants']):
                g['variants'].append({'n': n, 'wear': wear, 'st': st, 'sv': sv})
    for e in _read('skins'):              # a skin's collections and cases
        g = out.get(base(e['n'])[0]) if isinstance(e.get('n'), str) else None
        if g and not g['collections'] and not g['cases']:
            g['collections'], g['cases'] = e.get('col') or [], e.get('cr') or []
    for g in out.values():
        g['variants'].sort(key=lambda v: (v['st'], v['sv'], WEAR_ORDER.index(v['wear']) if v['wear'] else -1))
    return out


def _sig():
    sig = []
    for f in FILES:
        try:
            st = os.stat(_path(f))
            sig.append((f, st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append((f, None, None))
    return tuple(sig)


def groups():
    """build(), kept until a slim copy on disk changes."""
    sig = _sig()
    with _lock:
        if _cache['sig'] != sig:
            _cache['groups'] = build()
            _cache['sig'] = sig
        return _cache['groups']


# ── the 3D viewer's numbers (1 Nov 2026) ──
# What 3d.chainskins.net's embed is told an item by (its README, "URL parameters"):
# a weapon, knife or gloves by def + paint, a sticker, charm, patch or pin by its
# id, an agent by its model name.
_SKIN_KINDS = {'Knives': 'knife', 'Gloves': 'gloves'}


def _viewer_names():
    names = {}
    for e in _read('skins_not_grouped'):
        n = e.get('n')
        if not isinstance(n, str) or not e.get('d'):
            continue
        v = names.setdefault(n, {'kind': _SKIN_KINDS.get(e.get('c'), 'weapon'), 'def': e['d'], 'paints': [],
                                 'mn': e.get('mn'), 'mx': e.get('mx'), 'item': e.get('wi')})
        if e.get('p') and all(x['paint'] != e['p'] for x in v['paints']):
            v['paints'].append({'paint': e['p'], 'phase': e.get('ph'), 'kit': e.get('pk')})
    for file, kind in (('stickers', 'sticker'), ('keychains', 'charm'), ('patches', 'patch')):
        for e in _read(file):
            if isinstance(e.get('n'), str) and e.get('d'):
                names.setdefault(e['n'], {'kind': kind, 'id': e['d']})
    for e in _read('collectibles'):
        if isinstance(e.get('n'), str) and e.get('d') and e.get('ty') == 'Pin':
            names.setdefault(e['n'], {'kind': 'pin', 'id': e['d']})
    for e in _read('agents'):
        if isinstance(e.get('n'), str) and e.get('cp'):
            names.setdefault(e['n'], {'kind': 'agent', 'id': e['cp']})
    return names


def _viewer_index():
    sig = _sig()
    with _lock:
        if _vcache['sig'] != sig:
            _vcache['names'] = _viewer_names()
            _vcache['sig'] = sig
        return _vcache['names']


def viewer(name):
    """-> {kind: weapon|knife|gloves, def, item, paints: [{paint, phase, kit}], mn, mx}
    or {kind: sticker|charm|patch|pin|agent, id}, or None (not in the list,
    or a kind the viewer doesn't show: cases, graffiti, music kits...)."""
    v = _viewer_index().get(name) if isinstance(name, str) else None
    return dict(v, paints=list(v.get('paints') or [])) if v else None


def parts(kind, q='', limit=24):
    """Stickers ('sticker') or charms ('charm') whose name has every word of q,
    for a Preview: [{n, id}], shortest names first."""
    words = [w for w in str(q or '').lower().split() if w][:6]
    out = [(n, v['id']) for n, v in _viewer_index().items()
           if v['kind'] == kind and all(w in n.lower() for w in words)]
    out.sort(key=lambda x: (len(x[0]), x[0]))
    return [{'n': n, 'id': i} for n, i in out[:max(1, min(int(limit or 24), 60))]]


# ── collections (1 Nov 2026) ──
# owner: "I want for items to be selected based on their collection, I want to have an option (with the
# full pictures) to browse the collection i want to browse, and also for each single item that in there,
# to have an option to display the full collection name based on search. Also the item when i click on
# it." He chose all 110, grouped: weapon collections, each case's knives and gloves at the end, then the
# sticker, graffiti, charm and agent ones. Each item is named by its Browse group (base()), so Browse's
# tiles, prices and windows serve it; a graffiti is listed by its plain name and sold by colour (one group
# each), so it is its first colour's group.

def _collections_build(gs):
    graffiti = {}
    for k in gs:
        if k.startswith('Sealed Graffiti | '):
            graffiti.setdefault(k[len('Sealed Graffiti | '):].rsplit(' (', 1)[0], k)
    rare = {e['n']: e['rare'] for e in _read('crates') if isinstance(e.get('n'), str) and e.get('rare')}

    def key_of(n):
        k = base(n)[0]
        return k if k in gs else graffiti.get(n[len('Graffiti | '):] if n.startswith('Graffiti | ') else n)
    out, by, of = [], {}, {}
    for e in _read('collections'):
        if not isinstance(e.get('n'), str) or not isinstance(e.get('id'), str):
            continue
        keys, missing = [], []
        for n in e.get('it') or []:
            k = key_of(n)
            if k and k not in keys:
                keys.append(k)
            elif not k:
                missing.append(n)
        rk = []
        for c in e.get('cr') or []:
            for n in rare.get(c) or []:
                k = key_of(n)
                if k and k not in rk and k not in keys:
                    rk.append(k)
        c = {'id': e['id'], 'name': e['n'], 'date': e.get('dt'), 'kind': e.get('k') or 'other',
             'cases': e.get('cr') or [], 'keys': keys, 'rare': rk if e.get('k') == 'weapons' else [], 'missing': missing}
        out.append(c)
        by[c['id']] = by[c['name'].lower()] = c
        for k in keys:
            of.setdefault(k, []).append(c['name'])
    out.sort(key=lambda c: (c['date'] or '', c['name']), reverse=True)
    return out, by, of


def _collections_index():
    sig = _sig()
    gs = groups()                       # before the lock: groups() takes it too
    with _lock:
        if _ccache['sig'] != sig:
            _ccache['list'], _ccache['by'], _ccache['of'] = _collections_build(gs) if groups_ready() else ([], {}, {})
            _ccache['sig'] = sig
        return _ccache


def groups_ready():
    return os.path.exists(_path('collections'))


def collections():
    """Every collection, newest first: {id, name, date, kind: weapons|other, cases, keys (its items'
    Browse groups), rare (its cases' knives and gloves), missing (names the list doesn't sell)}."""
    return list(_collections_index()['list'])


def collection(key):
    """One collection by its id or its name (any case), or None."""
    return _collections_index()['by'].get(str(key or '').strip().lower()) or _collections_index()['by'].get(str(key or '').strip())


def collection_of(name):
    """An item's collections, by name ([] when it is in none: a knife from a case, a souvenir package)."""
    return list(_collections_index()['of'].get(base(name)[0]) or [])
