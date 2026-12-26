"""portfolio/origins.py -- "Where did this come from?" (v1.3.0, the owner's decision 1).

Every copy that ARRIVED (portfolio/history.py records it, by asset id, from
an account's second complete read on) gets its origin worked out from data
already stored, strongest evidence first:

  token         its asset id is a token redemption
  steam_market  its asset id is a Steam Market purchase
  marketplace   a Skinport / DMarket / Waxpeer purchase matched by asset id
                (or the asset id Steam's trade history says it got), or one
                you picked
  unboxed       Steam's history: a container opened (case / capsule /
                terminal / souvenir package, from the container's name)
  trade_up      Steam's history: "Crafted"
  marketplace?  a purchase of the same item from up to 8 days before the copy
                was first seen (portfolio/venues.py's suggestions): listed
                with each candidate, closest first, for YOU to pick. Never
                picked for you, even when there is only one.
  trade         Steam's history: a trade, or Steam's trade history (key)
  drop          Steam's history: a game drop
  other         Steam's history said something else (its words kept)
  unknown       nothing explains it: asked, never guessed

Nothing is stored until you tap. A confirmed origin lives on the copy itself
(holding_assets.came_from / came_from_detail / came_from_at): one column, so a
copy can never have two. Confirming a marketplace purchase you picked applies
that purchase to the copy (venues.apply_suggestion), which takes it off the
"matches no copy" list; Undo takes both back. Local data only: no request.
"""
import json

from core import clock, db
from portfolio import containers

KINDS = ('steam_market', 'marketplace', 'unboxed', 'trade_up', 'token', 'trade', 'drop', 'other')
LABELS = {'steam_market': 'Steam Market', 'marketplace': 'Marketplace', 'unboxed': 'Unboxed',
          'trade_up': 'Trade-up', 'token': 'Tokens', 'trade': 'Trade', 'drop': 'Drop', 'other': 'Other'}
LIMIT = 500                       # newest arrivals listed (bounded work; the count says if more)
_EVENT_KIND = {'container_opened': 'unboxed', 'trade_up': 'trade_up', 'trade': 'trade', 'game_drop': 'drop',
               'market_purchase': 'steam_market'}


def _now():
    return int(clock.now())


def label(kind, detail=None):
    base = LABELS.get(kind, kind)
    if kind == 'unboxed' and detail:
        return f'{base} ({"souvenir package" if detail == "souvenir" else detail})'
    if kind == 'marketplace' and detail:
        return f'{base} ({detail})'
    return base


def _day(ts):
    import time
    return time.strftime('%d %b %Y', time.gmtime(ts)) if ts else ''


def _money(v, cur):
    return '' if v is None else f'{v:.2f} {cur}'


def _event_for(events, sid, ev):
    return events.get((sid, ev.get('at'), ev.get('kind')))


def _container(e):
    parts = [n for n in (e or {}).get('items_out') or [] if not n.rstrip().lower().endswith('key')]
    return (parts[0] if parts else None), containers.classify(parts[0]) if parts else 'other'


def _detect(c, ctx):
    """One arrived copy -> (detected or None, candidates). Stored rows only."""
    from marketplaces import registry
    key = (c['steamid'], c['asset_id'])
    if key in ctx['tokens']:
        return {'kind': 'token', 'detail': None, 'evidence': 'Its asset id is a token redemption'}, []
    if key in ctx['market']:
        p = ctx['market'][key]
        return {'kind': 'steam_market', 'detail': None,
                'evidence': f"Its asset id is a Steam Market purchase ({_day(p['bought_ts'])})"}, []
    v = ctx['venue'].get(key)
    if v:
        v = _trusted(v, ctx['trust'])
        lab = LINK_LABELS[v['link']] + (' (verified)' if v.get('verified') else '')
        return {'kind': 'marketplace', 'detail': registry.title(v['source']), 'source': v['source'],
                'link': v['link'], 'link_label': lab, 'certain': v['link'] == 'trade_id' or v.get('verified', False),
                'evidence': f"Bought on {registry.title(v['source'])} {_day(v['at'])}"
                            f"{', ' + _money(v['price'], v['currency']) if v['price'] is not None else ''}"
                            f"; {lab}: {v['why']}"}, []
    if c.get('bought_source'):
        return {'kind': 'marketplace', 'detail': registry.title(c['bought_source']), 'source': c['bought_source'],
                'evidence': f"Bought on {registry.title(c['bought_source'])} {_day(c['bought_at'])} (you picked it)"}, []
    ev = c['evidence'] or {}
    kind = _EVENT_KIND.get(ev.get('kind')) if ev.get('source') == 'inventory_history' else None
    if kind in ('unboxed', 'trade_up', 'steam_market'):
        d = {'kind': kind, 'detail': None, 'evidence': f"Steam's history says “{ev.get('steam_says')}” ({_day(ev.get('at'))})"}
        if kind == 'unboxed':
            name, ck = _container(_event_for(ctx['events'], c['steamid'], ev))
            d['detail'] = ck
            if name:
                d['evidence'] += f': {name}'
        return d, []
    cands = ctx['suggested'].get(key) or []
    if cands:
        many = len(cands) > 1 or any(x['ambiguous'] for x in cands)
        return {'kind': 'marketplace', 'detail': None, 'suggested': True, 'ambiguous': many,
                'evidence': ('A purchase of the same item from up to 8 days before this copy was first seen'
                             + (': several could be it. Pick one, or another origin. Not guessed.' if many
                                else ': is it this one? Tap to confirm, or pick another origin.'))}, cands
    if c['asset_id'] in ctx['traded']:
        return {'kind': 'trade', 'detail': None, 'evidence': "Steam's trade history (your Steam Web API key)"}, []
    if kind in ('trade', 'drop'):
        return {'kind': kind, 'detail': None,
                'evidence': f"Steam's history says “{ev.get('steam_says')}” ({_day(ev.get('at'))})"}, []
    if ev.get('source') == 'inventory_history':
        return {'kind': 'other', 'detail': None, 'evidence': f"Steam's history says “{ev.get('steam_says')}”"}, []
    return None, []


# v1.3.1 (owner, 2026-10-02; docs/marketplace-vs-trade-research.md options 1-2):
# how a matched purchase is tied to its copy, worked out from stored rows.
LINK_LABELS = {'trade_id': 'linked by trade ID', 'item_id': 'linked by item ID'}
ITEM_ID_CAVEAT = ("strong, not yet confirmed: the marketplace's docs don't say which Steam id this is, "
                  'so it waits for your tap')


def links(conn):
    """{(steamid, copy): the purchase linked to it, with link 'trade_id' |
    'item_id' and why}. Waxpeer: its trade_id is the Steam trade AND its
    item_id went in on that trade -> certain. Otherwise (Skinport / DMarket
    asset id, or a Waxpeer row whose trade id Steam doesn't confirm): item ID.
    A record not counted (a possible or confirmed duplicate) links nothing;
    of two purchases on one copy the first stored shows (portfolio/dupes.py
    lists the pair)."""
    from portfolio import dupes
    skip = dupes.ids('venue_trade')
    recv = {}
    for r in conn.execute("SELECT tradeid, asset_id, new_asset_id FROM steam_trades WHERE direction='received' "
                          'AND new_asset_id IS NOT NULL'):
        recv.setdefault(r['asset_id'], []).append((r['tradeid'], r['new_asset_id']))
    out = {}
    for r in conn.execute("SELECT id, source, steamid, matched, asset_id, price, currency, at, raw FROM venue_trades "
                          "WHERE kind='buy' AND matched IS NOT NULL ORDER BY id"):
        if r['id'] in skip or (r['steamid'], r['matched']) in out:
            continue
        via = [t for t, new in recv.get(r['asset_id'], []) if new == r['matched']]
        wax_tid = None
        if r['source'] == 'waxpeer':
            try:
                wax_tid = str((json.loads(r['raw'] or '{}') or {}).get('trade_id') or '') or None
            except (ValueError, AttributeError):
                wax_tid = None
        if wax_tid and wax_tid in via:
            link, why = 'trade_id', (f"Waxpeer's trade id {wax_tid} is the Steam trade that delivered it, and "
                                     f"Waxpeer's item id {r['asset_id']} is the item received in it")
        elif via:
            link, why = 'item_id', (f"the purchase's item id {r['asset_id']} came in on Steam trade {via[0]} as "
                                    f'this copy ({ITEM_ID_CAVEAT})')
        else:
            link, why = 'item_id', f"same asset id {r['asset_id']} ({ITEM_ID_CAVEAT})"
        out[(r['steamid'], r['matched'])] = {**{k: r[k] for k in ('source', 'steamid', 'matched', 'price',
                                                                  'currency', 'at')},
                                             'trade_id': r['id'], 'link': link, 'why': why}
    return out


def _trusted(v, trust):
    """v1.3.2: an item-ID link to a marketplace whose item ID is verified."""
    t = trust.get(v['source'])
    if v['link'] != 'item_id' or not t or not t['trusted']:
        return v
    p = t.get('proof') or {}
    note = (f"item ID verified on {_day(t.get('verified_at'))} by the {p.get('name') or 'purchase'} bought "
            f"{_day(p.get('at'))}, which Steam's trade history shows arriving as copy {p.get('copy')}")
    return {**v, 'verified': True, 'why': v['why'].replace(ITEM_ID_CAVEAT, note)}


def _context(conn):
    from portfolio import link_trust, venues
    from steam import inv_history
    market = {(r['steamid'], r['asset_id']): dict(r) for r in conn.execute(
        'SELECT steamid, asset_id, bought_ts FROM market_purchases WHERE asset_id IS NOT NULL')}
    tokens = {(r['steamid'], r['asset_id']) for r in conn.execute('SELECT steamid, asset_id FROM token_redemptions')}
    venue = links(conn)
    traded = {r[0] for r in conn.execute(
        "SELECT new_asset_id FROM steam_trades WHERE direction='received' AND new_asset_id IS NOT NULL")}
    suggested = {}
    for s in venues.suggestions():
        if s['status'] != 'open':
            continue
        for c in s['candidates']:
            suggested.setdefault((c['steamid'], c['asset_id']), []).append(
                {'trade_id': s['trade_id'], 'source': s['source'], 'title': s['title'], 'price': s['price'],
                 'currency': s['currency'], 'at': s['at'], 'days_before': c.get('days_after', 0),
                 'ambiguous': s['ambiguous'], 'hint': c.get('hint')})
    for v in suggested.values():
        v.sort(key=lambda x: (not x['hint'], x['days_before'], x['trade_id']))
    return {'market': market, 'tokens': tokens, 'venue': venue, 'suggested': suggested,
            'trust': {m: link_trust.item_id(m) for m in link_trust.SOURCES},
            'traded': traded, 'events': {(e['steamid'], e['event_ts'], e['kind']): e for e in inv_history.events()}}


ARRIVALS_SQL = ("SELECT ic.steamid, ic.asset_id, ic.name, ic.noticed_at, ic.evidence, ic.holding_id, "
                'ha.first_seen_at, ha.bought_source, ha.bought_at, ha.came_from, ha.came_from_detail, ha.came_from_at, '
                'h.icon FROM inventory_changes ic '
                'JOIN holding_assets ha ON ha.steamid = ic.steamid AND ha.asset_id = ic.asset_id '
                'LEFT JOIN holdings h ON h.id = ha.holding_id '
                "WHERE ic.change = 'arrived' AND ic.status != 'returned' AND (ha.present = 1 OR ha.in_storage = 1) "
                "AND COALESCE(ha.review, '') NOT IN ('pending', 'baseline', 'dismissed') "
                'GROUP BY ic.steamid, ic.asset_id ORDER BY MAX(ic.noticed_at) DESC, ic.asset_id LIMIT ?')


def _arrivals(conn):
    out = []
    for r in conn.execute(ARRIVALS_SQL, (LIMIT + 1,)).fetchall():
        d = dict(r)
        d['evidence'] = json.loads(d['evidence']) if d['evidence'] else None
        out.append(d)
    return out


def view():
    """Every new copy, newest first: {items, counts, kinds}. Stored rows only."""
    from portfolio import link_trust
    conn = db.connect()
    try:
        rows = _arrivals(conn)
        link_trust.refresh(conn)          # v1.3.2: from stored rows, only when Where from? is opened
        ctx = _context(conn)
    finally:
        conn.close()
    items = []
    for c in rows[:LIMIT]:
        detected, cands = _detect(c, ctx)
        if c['came_from']:
            status = 'confirmed'
        elif detected is None:
            status = 'ask'
        elif detected.get('suggested'):
            status = 'pick'
        elif detected.get('link') == 'item_id' and not detected.get('certain'):
            status = 'linked'                  # v1.3.1: one tap each; v1.3.2: until the item ID is verified
        else:
            status = 'detected'
        detail = json.loads(c['came_from_detail']) if c['came_from_detail'] else {}
        items.append({'steamid': c['steamid'], 'asset_id': c['asset_id'], 'name': c['name'], 'icon': c['icon'],
                      'holding_id': c['holding_id'], 'first_seen_at': c['first_seen_at'], 'noticed_at': c['noticed_at'],
                      'status': status, 'detected': detected and {**detected, 'label': label(detected['kind'], detected.get('detail'))},
                      'candidates': cands,
                      'confirmed': {'kind': c['came_from'], 'label': label(c['came_from'], detail.get('detail')),
                                    'at': c['came_from_at'], **detail} if c['came_from'] else None})
    counts = {s: sum(1 for i in items if i['status'] == s) for s in ('detected', 'linked', 'pick', 'ask', 'confirmed')}
    counts['verified_item_id'] = sum(1 for i in items if i['status'] == 'detected'
                                     and (i['detected'] or {}).get('link') == 'item_id')
    counts['waiting'] = counts['detected'] + counts['linked'] + counts['pick'] + counts['ask']
    return {'items': items, 'counts': counts, 'more': len(rows) > LIMIT,
            'kinds': [{'kind': k, 'label': LABELS[k]} for k in KINDS], 'reverted': reverted()}


REVERTED_NOTE = ("DMarket says 'reverted': the purchase was undone, so it is never suggested for a copy and its "
                 'cost is not counted. Kept and listed; Settings -> Data checks flags it.')


def reverted():
    """v1.3.1 (owner): DMarket purchases with Status 'reverted', listed (never dropped, never suggested)."""
    from marketplaces import registry
    conn = db.connect()
    try:
        return [{'trade_id': r['id'], 'source': r['source'], 'title': registry.title(r['source']), 'name': r['name'],
                 'price': r['price'], 'currency': r['currency'], 'at': r['at'], 'asset_id': r['asset_id'],
                 'note': REVERTED_NOTE} for r in conn.execute(
            "SELECT * FROM venue_trades WHERE source='dmarket' AND kind='buy' AND status='reverted' "
            'ORDER BY at DESC, id LIMIT ?', (LIMIT,))]
    finally:
        conn.close()


def _find(steamid, asset_id):
    return next((i for i in view()['items'] if i['steamid'] == str(steamid) and i['asset_id'] == str(asset_id)), None)


def confirm(steamid, asset_id, kind=None, trade_id=None):
    """Your tap. kind None = the detected origin; or another origin; for a
    marketplace purchase you picked, its trade_id."""
    from portfolio import venues
    it = _find(steamid, asset_id)
    if not it:
        return {'ok': False, 'error': 'That copy is not in the list of new copies.'}
    if kind is not None and kind not in KINDS:
        return {'ok': False, 'error': 'Pick an origin from the list.'}
    det = it['detected'] or {}
    detail = {'evidence': det.get('evidence'), 'detail': det.get('detail'), 'source': det.get('source')}
    if trade_id is not None:
        cand = next((c for c in it['candidates'] if c['trade_id'] == int(trade_id)), None)
        if not cand:
            return {'ok': False, 'error': 'That purchase is not one of the suggested ones for this copy.'}
        r = venues.apply_suggestion(cand['trade_id'], steamid, asset_id)
        if not r['ok']:
            return r
        kind = 'marketplace'
        detail = {'evidence': f"Bought on {cand['title']} {_day(cand['at'])} (you picked it)", 'detail': cand['title'],
                  'source': cand['source'], 'trade_id': cand['trade_id']}
    elif kind is None:
        if not det or det.get('suggested'):
            return {'ok': False, 'error': 'Nothing was detected for sure here: pick a purchase or an origin.'}
        kind = det['kind']
    elif kind != det.get('kind') or det.get('suggested'):
        detail = {'evidence': 'Your answer', 'detail': None, 'source': None}
    conn = db.connect()
    try:
        with conn:
            conn.execute('UPDATE holding_assets SET came_from=?, came_from_detail=?, came_from_at=? '
                         'WHERE steamid=? AND asset_id=?',
                         (kind, json.dumps(detail), _now(), str(steamid), str(asset_id)))
    finally:
        conn.close()
    return {'ok': True}


def confirm_all():
    """One tap for every copy whose origin was detected for sure; unknown
    ones and suggested purchases are left for you."""
    n = 0
    for it in view()['items']:
        if it['status'] == 'detected' and confirm(it['steamid'], it['asset_id'])['ok']:
            n += 1
    return {'ok': True, 'confirmed': n}


def undo(steamid, asset_id):
    from portfolio import venues
    conn = db.connect()
    try:
        r = conn.execute('SELECT came_from, came_from_detail FROM holding_assets WHERE steamid=? AND asset_id=?',
                         (str(steamid), str(asset_id))).fetchone()
        if not r or not r['came_from']:
            return {'ok': False, 'error': 'Only a confirmed origin can be undone.'}
        detail = json.loads(r['came_from_detail'] or '{}')
        with conn:
            conn.execute('UPDATE holding_assets SET came_from=NULL, came_from_detail=NULL, came_from_at=NULL '
                         'WHERE steamid=? AND asset_id=?', (str(steamid), str(asset_id)))
    finally:
        conn.close()
    if detail.get('trade_id'):
        venues.undo_suggestion(detail['trade_id'])
    return {'ok': True}


def tags(text):
    """holdings.list_holdings: 'kind|detail,...' of the held copies -> [{kind, label, n}]."""
    out = {}
    for part in (text or '').split(','):
        if not part:
            continue
        kind, _, detail = part.partition('|')
        lab = label(kind, detail or None)
        e = out.setdefault(lab, {'kind': kind, 'label': lab, 'n': 0})
        e['n'] += 1
    return sorted(out.values(), key=lambda t: (-t['n'], t['label']))
