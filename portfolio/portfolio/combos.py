"""portfolio/combos.py -- Combos saved in the app, and the loadout the 3D window
shares with them (1 Nov 2026).

owner: "a feature to test out Skin combos, coming from charms, guns, knifes,
gloves, agents etc" and, in the 3D window, "an option to change the character
model and the gloves". He chose: combos saved in the app (every device sees
them), the agent and gloves kept and shared by the 3D window and Combos.

A combo is what the page shows, by the names the 3D viewer is told
(3d.chainskins.net's embed): a gun, a knife, gloves (each a Browse group, its
finish, float and pattern; the gun's stickers and charm), an agent (its id and
up to 3 patches), how it's shown. Everything is checked and trimmed here: a
saved combo is only ever these fields, with these types. Nothing is sent.

  listing()            {combos: [...] newest first, loadout}
  save(combo, id)      a new combo, or that one changed -> the saved combo
  delete(id)
  set_loadout(lo)      the agent and gloves the 3D window and Combos wear
"""
import json
import re
import secrets

from core import clock, db

KEY = 'combos'
LOADOUT_KEY = 'combos.loadout'
MAX_COMBOS = 200
MAX_STICKERS = 5
MAX_PATCHES = 3
_CODE = re.compile(r'^[a-z0-9_]{1,80}$')              # an items_game name: weapon_ak47, cu_fireserpent_ak47_bravo
_AGENT = re.compile(r'^customplayer_[a-z0-9_]{1,80}$')
_ID = re.compile(r'^[a-z0-9]{6,24}$')
VIEWS = ('gun', 'knife', 'agent')


def _text(v, n=200):
    return v.strip()[:n] if isinstance(v, str) and v.strip() else None


def _int(v, lo, hi):
    if isinstance(v, bool):
        return None
    try:
        x = int(v)
    except (TypeError, ValueError):
        return None
    return x if lo <= x <= hi else None


def _float(v):
    if isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return round(x, 6) if 0 <= x <= 1 else None


def _part(p, pattern=False):
    """A sticker, charm or patch: {n, id} (+ the charm's pattern)."""
    if not isinstance(p, dict) or not _text(p.get('n')) or _int(p.get('id'), 1, 10**9) is None:
        return None
    out = {'n': _text(p['n']), 'id': _int(p['id'], 1, 10**9)}
    if pattern:
        out['pattern'] = _int(p.get('pattern'), 0, 100000) or 0
    return out


def _paints(ps):
    """A finish's choices (a Doppler's phases): [{paint, kit, phase}], at most 12."""
    out = []
    for x in (ps if isinstance(ps, list) else [])[:12]:
        if isinstance(x, dict) and _int(x.get('paint'), 0, 100000) is not None and isinstance(x.get('kit'), str) and _CODE.match(x['kit']):
            out.append({'paint': _int(x['paint'], 0, 100000), 'kit': x['kit'], 'phase': _text(x.get('phase'), 40)})
    return out


def _skin(p, gun=False):
    """A gun, knife or gloves: its Browse group, the viewer's item and finish, float and pattern."""
    if not isinstance(p, dict):
        return None
    key, item, kit = _text(p.get('key')), p.get('item'), p.get('kit')
    if not key or not (isinstance(item, str) and _CODE.match(item)) or not (isinstance(kit, str) and _CODE.match(kit)):
        return None
    out = {'key': key, 'name': _text(p.get('name')) or key, 'first': _text(p.get('first')), 'item': item, 'kit': kit,
           'def': _int(p.get('def'), 1, 100000), 'paint': _int(p.get('paint'), 0, 100000),
           'phase': _text(p.get('phase'), 40), 'float': _float(p.get('float')), 'seed': _int(p.get('seed'), 0, 1000) or 1,
           'mn': _float(p.get('mn')), 'mx': _float(p.get('mx')), 'paints': _paints(p.get('paints'))}
    if gun:
        sts = p.get('stickers') if isinstance(p.get('stickers'), list) else []
        out['stickers'] = [s for s in (_part(x) for x in sts[:MAX_STICKERS]) if s]
        out['charm'] = _part(p.get('charm'), pattern=True)
    return out


def _agent(a, patches=True):
    if not isinstance(a, dict) or not (isinstance(a.get('id'), str) and _AGENT.match(a['id'])):
        return None
    out = {'key': _text(a.get('key')) or _text(a.get('name')), 'name': _text(a.get('name')) or a['id'], 'id': a['id']}
    if patches:
        ps = a.get('patches') if isinstance(a.get('patches'), list) else []
        out['patches'] = [x for x in (_part(p) for p in ps[:MAX_PATCHES]) if x]
    return out


def clean(c):
    """A combo as it is kept: only these fields, each checked. -> dict, or None (nothing in it)."""
    if not isinstance(c, dict):
        return None
    out = {'name': _text(c.get('name'), 60) or 'My combo', 'gun': _skin(c.get('gun'), gun=True),
           'knife': _skin(c.get('knife')), 'gloves': _skin(c.get('gloves')), 'agent': _agent(c.get('agent')),
           'view': c.get('view') if c.get('view') in VIEWS else 'gun',
           'hold': c.get('hold') if c.get('hold') in ('gun', 'knife') else 'gun'}
    return out if any(out[k] for k in ('gun', 'knife', 'gloves', 'agent')) else None


def _kept():
    try:
        d = json.loads(db.get_setting(KEY) or '[]')
    except ValueError:
        return []
    return [c for c in d if isinstance(c, dict) and isinstance(c.get('id'), str)] if isinstance(d, list) else []


def loadout():
    try:
        d = json.loads(db.get_setting(LOADOUT_KEY) or '{}')
    except ValueError:
        d = {}
    d = d if isinstance(d, dict) else {}
    return {'agent': _agent(d.get('agent'), patches=False), 'gloves': _skin(d.get('gloves'))}


def listing():
    # newest first; the same second: the one saved last first (each one saved goes to the end)
    return {'combos': sorted(reversed(_kept()), key=lambda c: -int(c.get('at') or 0)), 'loadout': loadout(), 'max': MAX_COMBOS}


def save(combo, cid=None):
    """-> {ok, combo} or {ok: False, error}"""
    c = clean(combo)
    if not c:
        return {'ok': False, 'error': 'Pick at least one item for the combo.'}
    kept = _kept()
    if cid is not None:
        if not (isinstance(cid, str) and _ID.match(cid)) or not any(x['id'] == cid for x in kept):
            return {'ok': False, 'error': 'That combo is not saved any more.'}
    elif len(kept) >= MAX_COMBOS:
        return {'ok': False, 'error': f'{MAX_COMBOS} combos are saved: delete one first.'}
    c['id'] = cid or secrets.token_hex(6)
    c['at'] = int(clock.now())
    kept = [x for x in kept if x['id'] != c['id']] + [c]
    db.set_setting(KEY, json.dumps(kept, separators=(',', ':')))
    return {'ok': True, 'combo': c}


def delete(cid):
    kept = _kept()
    left = [x for x in kept if x['id'] != cid]
    if len(left) == len(kept):
        return {'ok': False, 'error': 'That combo is not saved any more.'}
    db.set_setting(KEY, json.dumps(left, separators=(',', ':')))
    return {'ok': True}


def set_loadout(lo):
    """The agent (its arms in first person) and gloves worn; None takes one off. -> {ok, loadout}"""
    lo = lo if isinstance(lo, dict) else {}
    d = {'agent': _agent(lo.get('agent'), patches=False), 'gloves': _skin(lo.get('gloves'))}
    db.set_setting(LOADOUT_KEY, json.dumps(d, separators=(',', ':')))
    return {'ok': True, 'loadout': d}
