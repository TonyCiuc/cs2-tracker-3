"""marketplaces/floats.py -- Floats: one item's listings inside a float range, on
every marketplace that gives a listing's float (30 Oct 2026, owner: "if there is
an item that has such float or fits in that specific float, I wish for that
float to be added and highlighted from the specific market").

  csfloat  GET /api/v1/listings              the range sent (min_float/max_float): its cheapest 50 in it
  dmarket  GET /marketplace-api/v2/offers    its cheapest 100 of the name; the range kept here
  waxpeer  GET /v2/search-items-by-name      its cheapest 50 of the name; the range kept here

Steam's listings come from app/steam_listings.py (Market Search's Inspect, its
own pace); Skinport has no per-listing endpoint. Each read only when asked,
with that marketplace's saved key, kept KEEP_S; it waits for the marketplace's
own window (at most WAIT_MAX_S) and two asks of the same read send one request.
An inspect link is kept only when the marketplace sent a steam://run(game)/730/
one: the app never builds one.

find(name, lo, hi) -> {market: {'status': 'ok', 'rows', 'scanned', 'age_s'}
                        or {'status': 'no_key' | 'unavailable', 'reason'}}
a row: {market, id, price (USD), float, seed, phase, inspect, url}, cheapest first.
"""
import re
import threading
import time
import urllib.parse

from core import clock, flight, ratelimit
from marketplaces import client, keys, registry

MARKETS = ('csfloat', 'dmarket', 'waxpeer')
SCANNED = {'csfloat': 50, 'dmarket': 100, 'waxpeer': 50}     # the manifests' limits
KEEP_S = 5 * 60
WAIT_MAX_S = 12                  # a marketplace's window opens within this: wait for it
CAP_S = 25                       # find() answers within this, with what has come
LISTING_URL = {'csfloat': 'https://csfloat.com/item/{id}'}    # as Snipes links them
SEARCH_URL = {'dmarket': 'https://dmarket.com/ingame-items/item-list/csgo-skins?title={q}',
              'waxpeer': 'https://waxpeer.com/?game=csgo&search={q}'}
_INSPECT_RE = re.compile(r'^steam://(run|rungame)/730/')

_kept = {}                       # (market, name[, lo, hi]) -> (stored_at, result)
_kept_lock = threading.Lock()


def _num(v):
    try:
        return None if v is None or isinstance(v, bool) else float(v)
    except (TypeError, ValueError):
        return None


def _inspect(link):
    return link if isinstance(link, str) and _INSPECT_RE.match(link) else None


def _phase(p):
    """'phase-2' / 'black-pearl' / 'Phase 2' -> 'Phase 2' / 'Black Pearl'."""
    return ' '.join(w.capitalize() for w in str(p).replace('-', ' ').split()) if p else None


def _url(mid, name, lid=None):
    if lid and mid in LISTING_URL:
        return LISTING_URL[mid].format(id=urllib.parse.quote(str(lid), safe=''))
    return SEARCH_URL.get(mid, '').replace('{q}', urllib.parse.quote(name)) or None


def parse(mid, name, data):
    """One marketplace's reply -> its rows of this exact name, cheapest first.
    A row without a price or a float is left out (nothing to show for Floats)."""
    rows = []
    if mid == 'csfloat':
        raw = data.get('data') if isinstance(data, dict) else data
        for x in raw if isinstance(raw, list) else []:
            it = (x or {}).get('item') or {}
            if it.get('market_hash_name') != name:
                continue
            p = _num(x.get('price'))
            rows.append({'id': str(x.get('id') or ''), 'price': p / 100 if p is not None else None,
                         'float': _num(it.get('float_value')), 'seed': it.get('paint_seed'),
                         'phase': _phase(it.get('phase')), 'inspect': _inspect(it.get('inspect_link'))})
    elif mid == 'dmarket':
        for x in (data or {}).get('items') or [] if isinstance(data, dict) else []:
            a = (x or {}).get('attributes') or {}
            cs = a.get('cs2') or {}
            if a.get('title') != name or x.get('locked'):
                continue
            p = _num(x.get('priceCents'))
            rows.append({'id': str(x.get('offerId') or ''), 'price': p / 100 if p is not None else None,
                         'float': _num(cs.get('float')), 'seed': cs.get('paintSeed') or None,
                         'phase': _phase(cs.get('phase')), 'inspect': _inspect(cs.get('inspectInGameUri'))})
    elif mid == 'waxpeer':
        items = (data or {}).get('items') if isinstance(data, dict) else None
        if isinstance(items, dict):                # grouped by name (its docs)
            items = items.get(name) or []
        for x in items if isinstance(items, list) else []:
            if not isinstance(x, dict) or x.get('name', name) != name:
                continue
            p = _num(x.get('price'))
            rows.append({'id': str(x.get('item_id') or ''), 'price': p / 1000 if p is not None else None,
                         'float': _num(x.get('float')), 'seed': None,
                         'phase': _phase(x.get('phase')), 'inspect': None})
    out = []
    for r in rows:
        if r['price'] is None or r['price'] <= 0 or r['float'] is None or not 0 <= r['float'] <= 1:
            continue
        if not isinstance(r['seed'], int):
            r['seed'] = int(r['seed']) if isinstance(r['seed'], str) and r['seed'].isdigit() else None
        out.append(dict(r, market=mid, url=_url(mid, name, r['id'])))
    out.sort(key=lambda r: (r['price'], r['float']))
    return out


def _wait_window(mid, deadline):
    st = ratelimit.status(mid)
    if st and not st['left'] and st['next_at']:
        wait = st['next_at'] - clock.now()
        if 0 < wait <= min(WAIT_MAX_S, deadline - clock.now()):
            time.sleep(wait + 0.05)           # the window opens in a moment; no lock is held


def read(mid, name, lo, hi, cap_s=CAP_S):
    """One marketplace's listings of `name` with a float in [lo, hi]. Never raises."""
    title = (registry.get(mid) or {}).get('title', mid)
    try:
        key = keys.get(mid)
        if not key:
            return {'status': 'no_key', 'reason': f'Add your {title} key in Settings to see its floats.'}
        ranged = mid == 'csfloat'             # the only one that filters by float itself
        sig = (mid, name, round(lo, 6), round(hi, 6)) if ranged else (mid, name)
        with _kept_lock:
            hit = _kept.get(sig)
        if hit and time.time() - hit[0] < KEEP_S:
            res = hit[1]
        else:
            deadline = clock.now() + cap_s

            def go():
                _wait_window(mid, deadline)
                extra = {'min_float': round(lo, 6), 'max_float': round(hi, 6)} if ranged else None
                r = client.fetch(mid, 'listings', key=key, name=name, extra=extra,
                                 timeout=max(3, min(15, deadline - clock.now())))
                if not r['ok']:
                    return {'status': 'unavailable', 'reason': r.get('message') or f'{title} did not answer.'}
                res = {'status': 'ok', 'rows': parse(mid, name, r['data']), 'at': time.time()}
                with _kept_lock:
                    _kept[sig] = (res['at'], res)
                    for k in [k for k, v in _kept.items() if time.time() - v[0] > KEEP_S]:
                        _kept.pop(k, None)
                return res

            done, res = flight.once('floats:' + repr(sig), go, cap_s)
            if not done:
                return {'status': 'unavailable',
                        'reason': f'{title} has not answered in {max(1, round(cap_s))} s. Try again in a minute.'}
            if res.get('ok') is False:            # flight turned an exception into a result
                return {'status': 'unavailable', 'reason': res.get('message') or f'{title} could not be read.'}
            if res.get('status') != 'ok':
                return res
        rows = [r for r in res['rows'] if lo <= r['float'] <= hi]
        return {'status': 'ok', 'rows': rows, 'scanned': SCANNED[mid], 'ranged': ranged,
                'age_s': int(time.time() - res['at'])}
    except Exception as e:
        return {'status': 'unavailable', 'reason': f'{title} could not be read ({type(e).__name__}).'}


def looks(ids):
    """{id: {title, logo_url, letter, color}}: how the page draws each marketplace (MK.logo)."""
    out = {}
    for mid in ids:
        m = registry.manifest(mid) or {}            # Steam's too (registry.get leaves it out)
        logo = m.get('logo') or {}
        out[mid] = {'title': registry.title(mid),
                    'logo_url': f"marketplaces/logos/{logo['bundled']}" if logo.get('bundled') else None,
                    'letter': logo.get('fallback_letter') or mid[:1].upper(), 'color': logo.get('color')}
    return out


def find(name, lo, hi, cap_s=CAP_S, markets=None):
    """Every marketplace in MARKETS (or those of `markets`: a background check asks only the
    ticked ones, 1 Nov 2026), read side by side; answers within cap_s."""
    use = tuple(m for m in MARKETS if markets is None or m in markets)
    lo, hi = max(0.0, float(lo)), min(1.0, float(hi))
    if lo > hi:
        lo, hi = hi, lo
    out = {}

    def one(mid):
        out[mid] = read(mid, name, lo, hi, cap_s)

    threads = [threading.Thread(target=one, args=(m,), name=f'floats:{m}', daemon=True) for m in use]
    for t in threads:
        t.start()
    end = time.monotonic() + cap_s + 1
    for t in threads:
        t.join(max(0.0, end - time.monotonic()))
    for m in use:
        title = (registry.get(m) or {}).get('title', m)
        if m not in out:
            out[m] = {'status': 'unavailable', 'reason': f'{title} has not answered in {round(cap_s)} s. Try again in a minute.'}
        out[m] = dict(out[m], label=title)
    return {m: out[m] for m in use}             # in this order, whichever answered first
