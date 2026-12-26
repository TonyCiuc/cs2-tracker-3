"""steam_listings.py -- the cheapest real Steam Market listings of one item,
each one inspectable (24 Oct 2026, owner: "in the Market search, I wish to
have an option to inspect the item").

Steam's listing page (rebuilt by Valve in 2026) carries, for every listing,
what the game itself shows: its float ("Wear Rating"), pattern ("Pattern
Template"), finish, name tag, stickers, up to four pictures of that exact
item ("enhanced appearances"), and an Inspect in Game link that opens CS2 on
any Steam account; you don't have to own it. Nothing is made up: every row
is a listing someone has up for sale right now. A sticker's or charm's row
also says its id (and a charm's pattern), read from its link
(inspect_link.looks): other sites name them by it.

  listings(name, get) -> {status, name, total, listings: [...], url, fetched_ts}
                         or {status: 'unavailable', reason}

get(url) -> (text, status, location) is the only way out to the network (the
server passes its Steam fetch; a test passes a fake). Two requests the first
time an item is asked for (its listing group, then that group filtered to
the item's exterior and StatTrak/Souvenir), one after; kept LISTINGS_S.
Never raises.
"""
import json
import re
import threading
import time
import urllib.parse

import inspect_link

BASE = 'https://steamcommunity.com/market/listings/730/'
LISTINGS_S = 5 * 60
SHOWN = 10

WEAR_TAG = {'Factory New': 'WearCategory0', 'Minimal Wear': 'WearCategory1', 'Field-Tested': 'WearCategory2',
            'Well-Worn': 'WearCategory3', 'Battle-Scarred': 'WearCategory4'}
# Steam's property ids (its AssetPropertySchema, read 24 Oct 2026)
P_SEED, P_FLOAT, P_CHARM, P_NAMETAG, P_INSPECT, P_FINISH = 1, 2, 3, 5, 6, 7
# Doppler finishes by finish number: the phase is what sets their price
PHASE = {415: 'Ruby', 416: 'Sapphire', 417: 'Black Pearl', 418: 'Phase 1', 419: 'Phase 2', 420: 'Phase 3',
         421: 'Phase 4', 568: 'Emerald', 569: 'Phase 1', 570: 'Phase 2', 571: 'Phase 3', 572: 'Phase 4',
         617: 'Black Pearl', 618: 'Phase 2', 619: 'Sapphire', 852: 'Phase 1', 853: 'Phase 2', 854: 'Phase 3',
         855: 'Phase 4'}
CURRENCY = {1: 'USD', 2: 'GBP', 3: 'EUR'}

_GROUP = {}        # name -> Steam's listing group id ("G1807209A023004")
_CACHE = {}        # name -> (stored_at, result)
_LOCK = threading.Lock()
_INSPECT_RE = re.compile(r'^steam://(?:run|rungame)/730/[A-Za-z0-9/+%_.:-]*$')
_PIC_RE = re.compile(r'^https://[a-z0-9.-]+\.steamstatic\.com/[A-Za-z0-9/_.%-]+$')


def page_url(name):
    return BASE + urllib.parse.quote(name)


def filters(name):
    """The listing group's filters that leave only this exact item: its
    exterior, and Normal / StatTrak / Souvenir / knife (a group holds them all)."""
    wear = re.search(r'\(([^()]+)\)\s*$', name)
    wear = WEAR_TAG.get(wear.group(1)) if wear else None
    star, st = name.startswith('★'), 'StatTrak™' in name
    q = ('unusual_strange' if star and st else 'unusual' if star else 'strange' if st
         else 'tournament' if name.startswith('Souvenir ') else 'normal' if wear else None)
    out = {}
    if wear:
        out['category_Exterior'] = wear
    if q:
        out['category_Quality'] = q
    return out


def listings(name, get, now=None):
    name = (name or '').strip()
    if not name:
        return {'status': 'unavailable', 'reason': 'No item name.'}
    now = time.time() if now is None else now
    with _LOCK:
        hit = _CACHE.get(name)
    if hit and now - hit[0] < LISTINGS_S:
        return dict(hit[1], cache_age_s=int(now - hit[0]))
    try:
        res = _read(name, get)
    except Exception as e:
        return {'status': 'unavailable', 'reason': f'Steam\'s listing page could not be read ({type(e).__name__}).'}
    if res['status'] == 'ok':
        with _LOCK:
            _CACHE[name] = (now, res)
            for k in [k for k, v in _CACHE.items() if now - v[0] > LISTINGS_S]:
                _CACHE.pop(k, None)
    return dict(res, cache_age_s=0)


def _read(name, get):
    group = _GROUP.get(name)
    if not group:
        text, status, loc = get(page_url(name))
        m = re.match(r'^https://steamcommunity\.com/market/listings/730/(G[0-9A-F]+)', loc or '')
        if m:
            group = _GROUP[name] = m.group(1)
        elif status == 429:
            return _no('Steam is busy (too many requests). Try again in a minute.')
        elif status != 200 or not text:
            return _no(f'Steam did not answer (HTTP {status or "no answer"}).')
    if group:
        q = urllib.parse.urlencode(filters(name))
        text, status, _ = get(BASE + group + ('?' + q if q else ''))
        if status == 429:
            return _no('Steam is busy (too many requests). Try again in a minute.')
        if status != 200 or not text:
            return _no(f'Steam did not answer (HTTP {status or "no answer"}).')
    page = _page(text)
    if page is None:
        return _no('Steam\'s listing page has changed: the listings could not be found on it.')
    rows = [r for r in (_row(x) for x in page.get('listings') or [])
            if r and r['name'] == name]
    rows.sort(key=lambda r: (r['price'] is None, r['price'] or 0))
    return {'status': 'ok', 'name': name, 'total': page.get('total_count'), 'listings': rows[:SHOWN],
            'url': page_url(name), 'fetched_ts': int(time.time())}


def _no(reason):
    return {'status': 'unavailable', 'reason': reason}


def _page(text):
    """The first page of listings from the page's own data (Valve's
    server-rendered state: a JSON script holding the page's queries)."""
    m = re.search(r'<script type="application/json" id="valve-ssr-data"[^>]*>(.*?)</script>', text, re.S)
    if not m:
        return None
    ctx = (json.loads(m.group(1)).get('renderContext') or {}).get('queryData')
    for x in (json.loads(ctx) if isinstance(ctx, str) else ctx or {}).get('queries') or []:
        key, data = x.get('queryKey') or [], (x.get('state') or {}).get('data')
        if key[:1] == ['market_item_search'] and isinstance(data, dict) and data.get('pages'):
            return data['pages'][0]
    return None


def _row(x):
    d, a = x.get('description') or {}, x.get('asset') or {}
    props = {p.get('propertyid'): p for p in a.get('asset_properties') or []}

    def val(pid):
        p = props.get(pid) or {}
        return p.get('float_value', p.get('int_value', p.get('string_value')))

    try:
        price = (int(x.get('unPrice') or 0) + int(x.get('unFee') or 0)) / 100.0 or None
    except (TypeError, ValueError):
        price = None
    fl, seed, fin = val(P_FLOAT), val(P_SEED), val(P_FINISH)
    try:
        fin = int(fin) if fin is not None else None
        seed = int(seed) if seed is not None else None
        fl = float(fl) if fl is not None else None
    except (TypeError, ValueError):
        return None
    link = _inspect(d, a, x, props)
    return {'id': str(x.get('listingid') or ''), 'name': d.get('market_hash_name') or '',
            'price': price, 'currency': CURRENCY.get(x.get('eCurrency')),
            'float': fl, 'seed': seed, 'phase': PHASE.get(fin),
            'name_tag': val(P_NAMETAG) if isinstance(val(P_NAMETAG), str) else None,
            'stickers': [s for s in (_sticker(t) for t in a.get('asset_accessories') or []) if s][:6],
            'inspect': link,
            'looks': inspect_link.looks(link),     # a sticker's or charm's id (and pattern), from its link
            'pictures': [p['url'] for p in x.get('enhanced_appearances') or []
                         if isinstance(p, dict) and _PIC_RE.match(p.get('url') or '')][:4],
            'icon': _icon(d.get('icon_url'), '360fx360f')}


def _sticker(t):
    """A sticker, patch or charm on the item: {name, icon, scrape (0-1, or None)}."""
    d = (t or {}).get('description') or {}
    if not d.get('market_hash_name'):
        return None
    scrape = next((p.get('float_value') for p in t.get('parent_relationship_properties') or []
                   if p.get('propertyid') == 4), None)
    return {'name': d['market_hash_name'], 'scrape': scrape,
            'icon': _icon(d.get('icon_url'), '64fx64f')}


def _icon(code, size):
    return ('https://community.akamai.steamstatic.com/economy/image/' + code + '/' + size
            if re.match(r'^[A-Za-z0-9_-]+$', code or '') else None)


def _inspect(d, a, x, props):
    """The listing's Inspect in Game link, its placeholders filled in; None
    when it has none, or anything is left unfilled."""
    for act in (d.get('actions') or []) + (d.get('market_actions') or []):
        link = (act or {}).get('link') or ''
        if 'csgo_econ_action_preview' not in link:
            continue
        link = re.sub(r'%propid:(\d+)%', lambda m: str((props.get(int(m.group(1))) or {}).get('string_value') or ''), link)
        link = (link.replace('%assetid%', str(a.get('id') or a.get('assetid') or ''))
                    .replace('%listingid%', str(x.get('listingid') or '')))
        if re.search(r'%[a-z_]+%', link) or link.endswith('%20') or not _INSPECT_RE.match(link):
            return None
        return link
    return None
