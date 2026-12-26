"""
steam/inventory.py -- read and parse a public CS2 inventory.

VENDORED from Track2 steam/inventory.py @ 977c688 (see VENDORED.md).
Verbatim: STEAM_IMG, _asset_props_map, the applied-sticker parser
(_parse_applied and its patterns), _parse_inv_item and _cut_short.
Changed:
  * 31 Oct 2026: _asset_props_map keeps property 6 (the item's own data)
    and _parse_inv_item fills %propid:6% with it: weapons' 2026 inspect
    links ended in that placeholder, unfilled, so they opened nothing; a
    link still holding a placeholder is now no link (app/server.py's twin
    does the same);
  * steam_inventory() fetches through core/http.py as (steam, inventory):
    the family wait, the hourly budget and the request log, with the bare
    `null` soft limit passed as soft_limited so it counts as a refusal and
    starts a wait (Track2 did the same through steam/fetch + steam/backoff);
  * no 5-minute response cache, no STEAM_LIMITER/stats, no Steam-off yet
    (slice 5); `fresh` is gone;
  * the sticker catalog index lookup is empty until market/catalog.py is
    vendored, so each sticker's `index` is None;
  * resolve_steamid / fetch_steam_profile_summary / _http_get_text are left
    behind: accounts come from the QR sign-in, which gives the steamid.

The section notes below are Track2's.
"""

import re
import urllib.parse

from core import clock as _clock
from core import http as _http

SOURCE, FAMILY = 'steam', 'inventory'
PAGE_SIZE = 2000
MAX_PAGES = 12

# From Track2 steam/fetch.py (verbatim), minus Accept-Encoding: core/http.py
# decodes gzip only, so ask for nothing it cannot read.
BROWSER_HEADERS = {
    'User-Agent':      'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36',
    'Accept':          'application/json, text/plain, */*',
    'Accept-Language': 'en-GB,en;q=0.9',
    'Referer':         'https://steamcommunity.com/market/',
    'Connection':      'keep-alive',
}

STEAM_IMG = 'https://community.cloudflare.steamstatic.com/economy/image/'

def _asset_props_map(data):
    """assetid -> {'float':.., 'paint_seed':..} from the inventory's
    `asset_properties` block. Steam now returns the exact Wear Rating
    (float) and Pattern Template (paint seed) in the PUBLIC inventory
    response — no login, no inspect API, no extra request needed. A charm's
    Charm Template is its pattern, kept in the same field."""
    out = {}
    for e in (data.get('asset_properties') or []):
        aid = e.get('assetid')
        if not aid:
            continue
        rec = {}
        for p in (e.get('asset_properties') or []):
            pid = p.get('propertyid')
            # 1 = Pattern Template; 3 = a charm's Charm Template (Phase 7, seen in a real read 2026-10-09)
            if pid in (1, 3) and p.get('int_value') is not None:
                try: rec['paint_seed'] = int(p['int_value'])
                except (TypeError, ValueError): pass
            elif pid == 2 and p.get('float_value') is not None:    # Wear Rating
                try: rec['float'] = float(p['float_value'])
                except (TypeError, ValueError): pass
            elif pid == 6 and isinstance(p.get('string_value'), str):   # the item itself, for its 2026 inspect link
                rec['inspect_data'] = p['string_value']
        if rec:
            out[aid] = rec
    return out

# ════════════════════════════════════════════════════════
#  APPLIED STICKERS / CHARMS
#  Steam does not expose applied stickers as structured fields. It renders them
#  into one of the item's `descriptions` blocks as an HTML fragment:
#
#    <div id="sticker_info" name="sticker_info" title="Sticker">
#      <center><img src="...Kato14_titan_holo.png"><img src="...">
#      <br>Sticker: Titan (Holo) | Katowice 2014, Reason Gaming | Katowice 2014
#      </center></div>
#
#  Charms use the same shape with id="keychain_info" and a "Charm:" label.
#  We key on the id/name attribute and the label word rather than the exact
#  markup, because the styling attributes change and the block is cosmetic.
#
#  ⚠ SCRAPE / WEAR % IS NOT AVAILABLE HERE. The public inventory only carries
#  the sticker NAME and IMAGE. Per-sticker wear lives in the item's protobuf
#  behind the inspect link (game coordinator), which needs a logged-in client
#  or a keyed third party. We surface names + value instead of faking a number.
# ════════════════════════════════════════════════════════
_APPLIED_BLOCK = re.compile(
    r'(?is)<div[^>]*(?:id|name|class)\s*=\s*"(sticker_info|keychain_info)"[^>]*>(.*?)</div>')
_IMG_TAG = re.compile(r'(?is)<img[^>]*>')
_ATTR_SRC = re.compile(r'(?i)\bsrc\s*=\s*"([^"]*)"')
_ATTR_TITLE = re.compile(r'(?i)\btitle\s*=\s*"([^"]*)"')
# title is "<Type>: <Name>" — verified against real inventory data, where Type is
# one of Sticker / Charm / Souvenir Charm / Sticker Slab / Patch.
_TITLE_SPLIT = re.compile(r'^\s*(Sticker Slab|Souvenir Charm|Sticker|Charm|Patch)\s*:\s*(.+)$', re.I)
# fallback only: the trailing "<br>Sticker: a, b, c" line. Comma-joined, so a
# name containing a comma would split wrongly — that is exactly why the per-image
# title above is preferred (0 of 163 real stickers were missing one).
_TRAILING = re.compile(
    r'(?is)<br\s*/?>\s*(Sticker Slab|Souvenir Charm|Sticker|Charm|Patch)\s*:\s*(.*?)(?:</center>|</div>|$)')
_TAGS = re.compile(r'(?s)<[^>]+>')

# which bucket each label type belongs in
_APPLIED_BUCKET = {'sticker': 'stickers', 'sticker slab': 'stickers',
                   'charm': 'charms', 'souvenir charm': 'charms',
                   'patch': 'patches'}


def _parse_applied(desc):
    """-> {'stickers': [...], 'charms': [...], 'patches': [...]}, each entry
    {name, full_name, kind, icon, index}. Empty lists when the item has none, so
    the frontend can treat every item uniformly.

    Reads the per-image `title` attribute rather than the trailing comma-joined
    line: it pairs each name to its own image and cannot be broken by a name
    that contains a comma. The trailing line is kept as a fallback for blocks
    whose images somehow lack titles."""
    out = {'stickers': [], 'charms': [], 'patches': []}
    idx = {'charms': {}, 'stickers': {}}   # VENDORED: Track2's catalog index (market/catalog.py) is not here yet

    def add(kind, name, icon):
        kind_l = (kind or 'sticker').lower()
        bucket = _APPLIED_BUCKET.get(kind_l, 'stickers')
        # market_hash_name form: souvenir charms are still listed as "Charm | ..",
        # sticker slabs as "Sticker | .."
        prefix = 'Charm' if bucket == 'charms' else ('Patch' if bucket == 'patches' else 'Sticker')
        full = f'{prefix} | {name}'
        table = {'charms': idx['charms'], 'stickers': idx['stickers']}.get(bucket, {})
        # catalog.json only stores BASE sticker names ("Sticker | Imperial Esports
        # (Foil)"), never the tournament form ("... | Copenhagen 2024"), so the
        # index resolves for charms but rarely for stickers. It doesn't matter:
        # `full` IS the market_hash_name, which is all a market link needs.
        out[bucket].append({
            'name': name,                                  # "Titan (Holo) | Katowice 2014"
            'full_name': full,                             # market_hash_name form
            'kind': kind_l,                                # sticker / charm / patch / ...
            'icon': icon or None,
            'index': table.get(re.sub(r'\s+', ' ', full).strip().lower()),
            'steam_url': 'https://steamcommunity.com/market/listings/730/'
                         + urllib.parse.quote(full),
        })

    for b in (desc.get('descriptions') or []):
        val = b.get('value') or ''
        if 'sticker_info' not in val and 'keychain_info' not in val:
            continue
        for _kind, inner in _APPLIED_BLOCK.findall(val):
            got = 0
            for tag in _IMG_TAG.findall(inner):
                t = _ATTR_TITLE.search(tag)
                if not t:
                    continue
                m = _TITLE_SPLIT.match(t.group(1))
                if not m:
                    continue
                src = _ATTR_SRC.search(tag)
                add(m.group(1), m.group(2).strip(), src.group(1) if src else None)
                got += 1
            if got:
                continue
            m = _TRAILING.search(inner)          # fallback: no usable image titles
            if not m:
                continue
            for nm in [n.strip() for n in _TAGS.sub('', m.group(2)).split(',') if n.strip()]:
                add(m.group(1), nm, None)
    return out


def _parse_inv_item(asset, desc, steamid64, props=None):
    props = props or {}
    tags = {t.get('category'): t for t in desc.get('tags', []) if t.get('category')}
    def tag(cat): return (tags.get(cat) or {}).get('localized_tag_name')
    mhn   = desc.get('market_hash_name') or desc.get('name') or ''
    rarity_t = tags.get('Rarity') or {}
    quality  = tag('Quality')            # Normal / StatTrak™ / Souvenir / ★
    exterior = tag('Exterior')           # Factory New / Minimal Wear / ...
    # inspect link (fill in owner + asset placeholders, and since 2026 the
    # item's own data, %propid:6%); one Steam left unfilled gives no link
    inspect = None
    for act in (desc.get('actions') or []):
        link = act.get('link') or ''
        if 'preview' in link.lower() or 'inspect' in (act.get('name','')).lower():
            inspect = (link.replace('%owner_steamid%', steamid64)
                           .replace('%assetid%', str(asset.get('assetid', '')))
                           .replace('%propid:6%', props.get('inspect_data') or ''))
            if re.search(r'%[a-z_]+(:\d+)?%', inspect) or inspect.endswith('%20'):
                inspect = None
            break
    marketable = int(desc.get('marketable', 0)) == 1
    applied = _parse_applied(desc)
    return {
        # Steam's per-copy id — the only stable handle on an individual item.
        # Used by the Investments registry to build composite asset UIDs.
        'asset_id':        str(asset.get('assetid', '')),
        'name':            desc.get('name') or mhn,
        'market_hash_name': mhn,
        'type':            tag('Type'),
        'weapon':          tag('Weapon'),
        'exterior':        exterior,
        'quality':         quality,
        'rarity':          rarity_t.get('localized_tag_name'),
        'rarity_color':    ('#' + rarity_t['color']) if rarity_t.get('color') else None,
        'stattrak':        bool(quality and 'StatTrak' in quality),
        'souvenir':        bool(quality and 'Souvenir' in quality),
        'tradable':        int(desc.get('tradable', 0)) == 1,
        'marketable':      marketable,
        'icon':            STEAM_IMG + desc['icon_url'] if desc.get('icon_url') else None,
        'inspect':         inspect,
        'inspectable':     bool(inspect),
        'steam_url':       (f'https://steamcommunity.com/market/listings/730/{urllib.parse.quote(mhn)}'
                            if marketable and mhn else None),
        # CSFloat is a marketplace search — only meaningful for marketable items
        # (medals/coins/badges are Not Marketable, so no link/buttons for them).
        'csfloat_url':     (f'https://csfloat.com/search?market_hash_name={urllib.parse.quote(mhn)}'
                            if marketable and mhn else None),
        # Exact float (Wear Rating) + paint seed (Pattern Template), straight from
        # the public inventory data. None for un-floated items (cases/medals/etc.).
        'float':           props.get('float'),
        'paint_seed':      props.get('paint_seed'),
        # Applied stickers / charms, parsed out of the rendered HTML block.
        # Names + images only — Steam does not expose per-sticker wear here.
        'stickers':        applied['stickers'],
        'charms':          applied['charms'],
        'patches':         applied['patches'],
    }

def _cut_short(items, reason, message):
    """R22b: a multi-page read that stopped before its last page. It carries
    the items it did read, flagged so no caller takes it for the whole
    inventory: a missing asset here proves nothing about whether it left.
    Never cached, so the next read asks Steam again for the whole list."""
    return {'items': items, 'count': len(items), 'incomplete': True, 'reason': reason,
            'message': (f'Steam stopped answering after {len(items)} items, so this inventory '
                        f'is incomplete and nothing missing from it counts as gone. {message}')}


def _soft_limited(resp):
    """The inventory endpoint's soft rate limit: HTTP 200 with a bare `null`."""
    return resp.json() is None


# Merged app (.scratch/portfolio-merge Q11/Q16/Q21): the tracker's own public
# Inventory read and this one are shared, both ways, so one Steam read serves both.
#   SHARED_READ(steamid) -> the tracker's last COMPLETE public read
#                           {'items', 'count', 'fetchedAt'}, or None
#   SHARED_PUSH(steamid, result, signed_in) -> hands a fresh complete read to
#                           the tracker's Inventory (it replaces the older copy)
# Registered by app/pf_bridge.py; None in tests.
SHARED_READ = None
SHARED_PUSH = None
SHARED_MAX_AGE = 24 * 3600


def steam_inventory(steamid64):
    """Fetch + parse a CS2 inventory. Returns {items, count} or
    {error, reason, message}. One request per 2000 items.

    Merged app: for a SIGNED-IN account the read carries its sign-in cookie
    when a person asked for it (a button), or when background signed-in reads
    are switched on: Steam then shows its owner everything, including what a
    public read hides. A background read of an account it may not read signed
    in uses the tracker's recent complete public read instead of asking Steam
    again (SHARED_READ). Every complete read is handed to the tracker
    (SHARED_PUSH), labelled signed-in or not.

    R22b (Track2): a read cut short after its first page (a 429, a wait, a
    network error, an unexpected reply, or the 12-page cap) returns what it
    read with 'incomplete': True, 'reason' and 'message'. Callers must not
    treat a missing asset in it as gone."""
    from core import scheduler
    from steam import authfetch, sessions
    session = sessions.load_sessions().get(steamid64)
    signed = bool(session) and not authfetch.background_held()
    if scheduler.in_job() and not signed and SHARED_READ:
        try:
            got = SHARED_READ(steamid64)
        except Exception:
            got = None
        if got and isinstance(got.get('items'), list) and _clock.now() - (got.get('fetchedAt') or 0) < SHARED_MAX_AGE:
            return {'items': got['items'], 'count': len(got['items']), 'shared': True,
                    'fetchedAt': got.get('fetchedAt')}
    headers = dict(BROWSER_HEADERS)
    if signed:
        headers['Cookie'] = (f"steamLoginSecure={authfetch.cookie_for(session, 'community')}; "
                             f"sessionid={session.get('sessionid')}")
    out = _read_pages(steamid64, headers)
    out['signed_in'] = signed
    out['protected'] = _read_protected(steamid64, headers, out) if signed else \
        {'read': False, 'reason': 'not_signed_in', 'count': 0}
    if SHARED_PUSH and not out.get('error') and not out.get('incomplete'):
        try:
            SHARED_PUSH(steamid64, out, signed)
        except Exception:
            pass
    return out


PROTECTED_CONTEXT = '16'
# "cache_expiration" on a trade-locked item's description is when its lock ends
# (ISO time); else the owner text's "... until Nov 8, 2026 (7:00:00) GMT".
_UNTIL_RE = re.compile(r'(?i)(?:until|after)\s+([A-Z][a-z]{2,8}\.?\s+\d{1,2},\s+\d{4})\s*\((\d{1,2}):(\d{2}):(\d{2})\)\s*GMT')


def protected_until(desc):
    """When Steam says a trade-protected copy's protection ends (epoch s), or
    None: never guessed (no "7 days after it arrived")."""
    import calendar
    import time as _t
    ce = (desc or {}).get('cache_expiration')
    if isinstance(ce, str):
        try:
            return calendar.timegm(_t.strptime(ce.replace('Z', ''), '%Y-%m-%dT%H:%M:%S'))
        except ValueError:
            pass
    for block in ((desc or {}).get('owner_descriptions') or []) + ((desc or {}).get('descriptions') or []):
        m = _UNTIL_RE.search(_TAGS.sub(' ', str((block or {}).get('value') or '')))
        if m:
            for fmt in ('%b %d, %Y', '%B %d, %Y'):
                try:
                    day = _t.strptime(m.group(1).replace('.', ''), fmt)
                    return calendar.timegm(day[:3] + (int(m.group(2)), int(m.group(3)), int(m.group(4)), 0, 0, 0))
                except ValueError:
                    continue
    return None


def _read_protected(steamid64, headers, out):
    """2 Nov 2026 (the trade-detection round): since Valve's Trade Protection
    (2025), an item RECEIVED IN A TRADE sits in inventory context 16 for 7
    days, and a read of context 2 leaves it out; only its signed-in owner can
    see context 16 (a public read answers {"success":1} and nothing). Proven
    on the live data: a swap between the owner's two accounts left both and arrived
    on neither, and an item bought on another marketplace showed up 7 days late.

    Read after a usable context-2 read; its copies are added to out['items']
    flagged protected (context '16', protected_until). -> {read, count,
    reason, message}. A failed read changes nothing else: the caller keeps
    every copy last seen in context 16 as it was (holdings.apply_inventory)."""
    if out.get('error'):
        return {'read': False, 'reason': 'skipped', 'count': 0}
    got = _read_pages(steamid64, headers, PROTECTED_CONTEXT)
    if got.get('error') or got.get('incomplete'):
        return {'read': False, 'reason': got.get('reason'), 'message': got.get('message'), 'count': 0}
    have = {it['asset_id'] for it in out.get('items') or []}
    extra = [it for it in got['items'] if it['asset_id'] not in have]
    out['items'] = list(out.get('items') or []) + extra
    out['count'] = len(out['items'])
    return {'read': True, 'count': len(extra)}


def _read_pages(steamid64, headers, context='2'):
    """The page loop (Track2's, unchanged but for the headers passed in and,
    from 2 Nov 2026, the context: '2' the inventory, '16' trade-protected)."""
    RATE_HELP = ("Steam's inventory endpoint is heavily rate-limited by Valve and this network is "
                 "being throttled. Nothing is wrong with your account; the app waits and tries later. "
                 "Also confirm your CS2 inventory is set to Public (Edit Profile -> Privacy -> Inventory -> Public).")
    items, start, pages = [], None, 0
    while True:
        if pages >= MAX_PAGES:
            return _cut_short(items, 'too_large',
                              'It has more than 12 pages of 2000, the most one read asks for.')
        pages += 1
        url = f'https://steamcommunity.com/inventory/{steamid64}/730/{context}?l=english&count={PAGE_SIZE}'
        if start:
            url += f'&start_assetid={start}'
        r = _http.request(SOURCE, FAMILY, 'GET', url, headers=headers, timeout=20,
                          soft_limited=_soft_limited)
        if r.status == _http.SKIPPED:
            msg = (r.reason or 'Steam asked us to wait') + '. Nothing is sent to Steam until then.'
            if items:
                return _cut_short(items, 'rate_limited', msg)
            return {'error': True, 'reason': 'rate_limited', 'message': msg}
        if r.status == 403:
            return {'error': True, 'reason': 'private',
                    'message': 'That inventory is private. Set Steam -> Edit Profile -> Privacy -> "Inventory" to Public.'}
        if r.status == 429 or r.soft_limited:
            from core import backoff as _backoff
            wait = _backoff.wait_message(SOURCE, FAMILY, then=f'. {RATE_HELP}')
            if items:
                return _cut_short(items, 'rate_limited', wait or RATE_HELP)
            return {'error': True, 'reason': 'rate_limited', 'status': r.status, 'message': wait or RATE_HELP}
        if r.status == 0:
            if items:
                return _cut_short(items, 'network', 'Could not reach Steam for the next page.')
            return {'error': True, 'reason': 'network',
                    'message': "Can't reach Steam. Check the internet connection and retry."}
        data = r.json() if r.ok else None
        if not isinstance(data, dict):
            if items:
                return _cut_short(items, 'unavailable',
                                  f'Steam returned an unexpected response (HTTP {r.status}) for the next page.')
            return {'error': True, 'reason': 'unavailable', 'status': r.status,
                    'message': f'Steam returned an unexpected response (HTTP {r.status}). Wait a moment and retry.'}
        descs = {f"{d.get('classid')}_{d.get('instanceid')}": d for d in (data.get('descriptions') or [])}
        aprops = _asset_props_map(data)
        for a in (data.get('assets') or []):
            d = descs.get(f"{a.get('classid')}_{a.get('instanceid')}")
            if d:
                it = _parse_inv_item(a, d, steamid64, aprops.get(a.get('assetid')))
                it['context'] = context
                if context == PROTECTED_CONTEXT:
                    it['protected'] = True
                    it['protected_until'] = protected_until(d)
                items.append(it)
        if data.get('more_items') and data.get('last_assetid'):
            start = data['last_assetid']
        else:
            break
    return {'items': items, 'count': len(items)}
