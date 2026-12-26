"""portfolio/inventory_view.py -- the Inventory tab for your own accounts
(the platform redesign, step 2, 20 Oct 2026; the owner's Q6, Q20).

One source: your own account's inventory is what the Portfolio already
stored, never a second read from Steam:

  * the main inventory: the last whole Steam read the Portfolio made of it
    (the tracker keeps it, steam/inventory.SHARED_READ: every field the tiles
    draw, stickers and inspect links included), each copy joined with what
    the Portfolio holds of it (counted or not, its cost and where that came
    from);
  * the Storage Units: every copy the last Storage Units read found, with its
    unit, float, Pattern and the stickers and charms the read saw
    (holding_assets.applied), pictured by name.

Reads only: nothing is sent, nothing is written. A watched account (someone
else's, steam/watched.py) is never read from here.
"""
import json

from core import clock, db

STEAM_IMG = 'https://community.cloudflare.steamstatic.com/economy/image/'


def _icon(url):
    if not url:
        return None
    return '/pf/' + url if url.startswith('icons/') else url


def _pf(row, copy_costs):
    """What the Portfolio says about one copy."""
    from portfolio import holdings
    if row is None:
        return {'state': 'new'}
    st = row['review'] if row['review'] in holdings.UNCOUNTED else (
        'counted' if (row['present'] or row['in_storage']) else 'gone')
    return {'state': st, 'cost': row['cost'], 'currency': row['cost_currency'], 'source': row['cost_source'],
            'cost_label': copy_costs.label(row['cost_source']) if row['cost'] is not None else None,
            'found': row['found_cost'], 'origin': row['origin'], 'holding_id': row['holding_id']}


def view(steamid):
    """-> {steamid, name, items: [...], read: {at, by, complete}, units:
    [{unit_id, name, item_count, loaded, read_at}], stored: n} or None when
    it is not one of your accounts."""
    from portfolio import copy_costs, holdings
    from steam import icons, inventory
    conn = db.connect()
    try:
        acct = conn.execute("SELECT * FROM accounts WHERE steamid=? AND status='active'", (steamid,)).fetchone()
        if not acct:
            return None
        rows = {r['asset_id']: dict(r) for r in conn.execute(
            'SELECT a.*, h.market_hash_name, h.name AS hname, h.type, h.exterior, h.rarity, h.rarity_color, h.icon, '
            'h.marketable, h.tradable FROM holding_assets a JOIN holdings h ON h.id=a.holding_id WHERE a.steamid=?',
            (steamid,))}
        units = [dict(r) for r in conn.execute('SELECT * FROM storage_units WHERE steamid=? ORDER BY name COLLATE NOCASE, '
                                               'unit_id', (steamid,))]
    finally:
        conn.close()
    read = None
    try:
        read = inventory.SHARED_READ(steamid) if inventory.SHARED_READ else None
    except Exception:
        read = None
    items, seen = [], set()
    for it in (read or {}).get('items') or []:
        aid = str(it.get('asset_id') or '')
        r = rows.get(aid)
        seen.add(aid)
        items.append({**it, 'where': 'inventory', 'pf': _pf(r, copy_costs)})
    if read is None:                      # no stored web read (a test, or the Portfolio alone): the copies it counts
        for aid, r in rows.items():
            if r['present']:
                seen.add(aid)
                items.append(_from_row(r, 'inventory', copy_costs))
    unit_name = {u['unit_id']: u['name'] for u in units}
    pics = icons.lookup([r['market_hash_name'] for r in rows.values() if r['in_storage'] and not r['icon']])
    stored, stacks = 0, {}
    for aid, r in sorted(rows.items(), key=lambda kv: (kv[1]['first_seen_at'] or 0, kv[0])):
        if aid in seen or not r['in_storage'] or r['storage_retired_by'] is not None:
            continue
        if (r['review'] or '') in holdings.UNCOUNTED:
            continue
        stored += 1
        # copies with nothing of their own (no float, Pattern or stickers) in one unit at one cost are one
        # tile, "x 497": a unit of cases would otherwise be hundreds of the same tile
        plain = r['float'] is None and r['paint_seed'] is None and not r['applied']
        key = (r['holding_id'], r['storage_unit_id'], r['cost'], r['cost_source'], r['origin'] == 'workbook') \
            if plain else None
        if key is not None and key in stacks:
            stacks[key]['count'] += 1
            continue
        it = _from_row(r, 'storage', copy_costs, pics)
        it['storage_unit'] = {'unit_id': r['storage_unit_id'], 'name': unit_name.get(r['storage_unit_id'])} \
            if r['storage_unit_id'] else None
        it['recorded_only'] = r['origin'] == 'workbook'
        it['count'] = 1
        if key is not None:
            stacks[key] = it
        items.append(it)
    now = int(clock.now())
    at = (read or {}).get('fetchedAt')
    return {'steamid': steamid, 'name': acct['account_name'] or steamid, 'items': items, 'stored': stored,
            'read': {'at': at, 'age_s': (now - at) if at else None, 'by': 'portfolio', 'stored_read': read is not None},
            'units': [{'unit_id': u['unit_id'], 'name': u['name'], 'item_count': u['item_count'],
                       'loaded': u['loaded_count'], 'read_at': u['read_at']} for u in units]}


def _from_row(r, where, copy_costs, pics=None):
    """A tile from what the Portfolio stored of a copy (a Storage Unit's, or
    with no web read kept). Fields with no value are left out (a Storage
    Unit's thousands of copies are sent in one reply)."""
    name = r['market_hash_name']
    applied = json.loads(r['applied']) if r.get('applied') else {}
    icon = r['icon'] or (pics or {}).get(name)
    it = {'asset_id': r['asset_id'], 'name': r['hname'] or name, 'market_hash_name': name, 'type': r['type'],
            'exterior': r['exterior'], 'rarity': r['rarity'], 'rarity_color': r['rarity_color'],
            'stattrak': 'StatTrak' in name, 'souvenir': name.startswith('Souvenir '),
            'tradable': bool(r['tradable']) if where == 'inventory' else None,
            # a holding only a Storage Units read made never learned it: unknown, not "no market"
            'marketable': True if r['marketable'] else (False if where == 'inventory' else None),
            'icon': _icon(icon), 'inspect': None, 'inspectable': False,
            'float': r['float'], 'paint_seed': r['paint_seed'],
            'stickers': applied.get('stickers') or [], 'charms': applied.get('charms') or [],
            'patches': applied.get('patches') or [], 'name_tag': applied.get('name_tag'),
            'where': where, 'pf': {k: v for k, v in _pf(r, copy_costs).items() if v is not None}}
    return {k: v for k, v in it.items() if v is not None and v != []}
