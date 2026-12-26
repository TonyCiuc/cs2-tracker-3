"""marketplaces/client.py -- one manifest-driven client for every marketplace.

fetch(id, capability, currency=..., key=None) sends the capability's one
documented request through core/http.py (the source's wait, its documented
window, the request log) and maps the reply with the manifest's declarative
mapping: dotted paths and a fixed set of transforms, never code.

Replaces Track2's skinport.py / csfloat_adapter.py, keeping their lessons:
  * Brotli: Skinport refuses a request without `Accept-Encoding: br` (406).
    The stdlib cannot read Brotli, so when the transport can't decode it
    nothing is sent and the panel says to install it (Track2 skinport.py:42-51).
  * Retry-After is honoured when sent (core/backoff.py).
  * A key goes only to the marketplace it belongs to, only on a capability
    the manifest marks auth: true, and never into a log line or a reply.
  * Waxpeer takes its key as the query parameter `api` ("This is not a
    Bearer token", docs.waxpeer.com/authentication); core/redact.py masks it.
  * DMarket signs every request (dmarket_ed25519): the secret key never
    leaves this PC, only the signature of METHOD + path + query + body +
    timestamp does (docs.dmarket.com; dm-trading-tools' Python client).
  * A header key may carry its documented prefix ("Authorization: Bearer
    <key>", CS.Deals and ShadowPay, 1 Nov 2026).
  * A list with several rows for one item (White.market and ShadowPay give
    each Doppler phase its own row) keeps one point per item when its
    mapping says min_per_item: the cheapest, with the rows' counts added.
"""
import base64
import json
import math
import urllib.parse

from core import clock, fetch_status, fx, http, ratelimit, troubleshoot  # noqa: F401 (fx registers its panel row)
from marketplaces import ed25519, registry

HELD = 'held'


def register_all():
    """Each manifest's documented window and its rows in the Fetch status panel."""
    for m in registry.load_all().values():
        w = registry.window(m)
        if w:
            ratelimit.register(m['id'], *w)
        for name, cap in (m.get('capabilities') or {}).items():
            if cap:
                fetch_status.register_source(m['id'], name, f"{m['title']} {registry.CAP_LABELS[name].lower()}")


register_all()


# ── mapping ──────────────────────────────────────────────────────────────

def dig(obj, path):
    if path in (None, ''):
        return obj
    for part in str(path).split('.'):
        if isinstance(obj, dict):
            obj = obj.get(part)
        elif isinstance(obj, list) and part.isdigit() and int(part) < len(obj):
            obj = obj[int(part)]
        else:
            return None
    return obj


def transform(name, value):
    if value is None or name is None:
        return value
    if name == 'cents_to_units':
        return round(float(value) / 100.0, 2)
    if name == 'mills_to_units':                 # Waxpeer: "1000 = $1.00 USD"
        return round(float(value) / 1000.0, 2)
    if name == 'str_to_float':
        return float(value)
    raise ValueError(f'unknown transform {name!r}')


def _num(v):
    try:
        return None if v is None or isinstance(v, bool) else float(v)
    except (TypeError, ValueError):
        return None


def _count(v):
    """A count, also when the API sends it as a string ("87", DMarket)."""
    if isinstance(v, str) and v.strip().isdigit():
        return int(v)
    return v


def rows_of(data, paths):
    """The reply's list of rows, or None when there is no list where `paths`
    says: one dotted path or a list of them, the first list wins (CSFloat's
    docs show a bare array; its live API wraps it in {"data": [...]})."""
    for path in paths if isinstance(paths, list) else [paths]:
        rows = dig(data, path)
        if isinstance(rows, list):
            return rows
    return None


def map_rows(mapping, data):
    """The reply -> [{market_hash_name, kind, window, price, currency, quantity, volume}].
    A row without a name or a price is left out, never guessed. A price of
    zero or less is KEPT (the owner's data rule, slice 9b): portfolio/flags.py
    flags it as looking wrong, and the user corrects or dismisses it."""
    rows = rows_of(data, mapping.get('rows'))
    out = []
    for row in rows if isinstance(rows, list) else []:
        name = dig(row, mapping['item_key'])
        if not name:
            continue
        for p in mapping.get('points') or []:
            price = _num(transform(p.get('transform'), dig(row, p['price'])))
            if price is None or not math.isfinite(price):   # no price, NaN or infinite ("1e309"): nothing
                continue                                     # to keep (3 Nov 2026: inf used to pass)
            q = _count(dig(row, p['quantity'])) if p.get('quantity') else None
            vol = _count(dig(row, p['volume'])) if p.get('volume') else None
            out.append({'market_hash_name': name, 'kind': p['kind'], 'window': p.get('window'),
                        'icon': dig(row, mapping['icon']) if mapping.get('icon') else None,
                        'price': price,
                        'currency': (p.get('currency_fixed') or
                                     (dig(row, p['currency']) if p.get('currency') else None)),
                        'quantity': int(q) if isinstance(q, (int, float)) else None,
                        'volume': int(vol) if isinstance(vol, (int, float)) else None})
    return _cheapest_each(out) if mapping.get('min_per_item') else out


def _cheapest_each(points):
    """One point per (item, kind, window): the cheapest of its rows, the rows'
    counts added (each Doppler phase listed on its own row is still the same
    market hash name: its cheapest phase is the item's Asking price)."""
    best, counts = {}, {}
    for p in points:
        k = (p['market_hash_name'], p['kind'], p['window'])
        if p['quantity'] is not None:
            counts[k] = counts.get(k, 0) + p['quantity']
        if k not in best or (p['price'] <= 0, p['price']) < (best[k]['price'] <= 0, best[k]['price']):
            best[k] = p                   # a row at 0 or less is kept only when no row has a real price
    return [{**p, 'quantity': counts.get(k, p['quantity'])} for k, p in best.items()]


# ── sending ──────────────────────────────────────────────────────────────

def _fail(mid, cap, code, status=None, message=None):
    fetch_status.note_error(mid, cap, code, status)
    e = troubleshoot.explain(code, source=mid, host=urllib.parse.urlsplit(registry.get(mid).get('base_url') or '').hostname)
    return {'ok': False, 'code': code, 'status': status, 'message': message or e['fix']}


DMARKET_PREFIX = 'dmar ed25519 '


def dmarket_sign_headers(key, method, path_and_query, body, ts):
    """DMarket's three headers. The string signed is METHOD + route path +
    query (as sent) + body + timestamp; the secret key is 64 bytes in hex
    (seed + public key, as NaCl keeps it), and only its seed signs."""
    ts = str(int(ts))
    seed = bytes.fromhex(key['secret_key'])[:32]
    sig = ed25519.sign(seed, (method + path_and_query + (body or '') + ts).encode('utf-8'))
    return {'X-Api-Key': key['public_key'], 'X-Sign-Date': ts, 'X-Request-Sign': DMARKET_PREFIX + sig.hex()}


def _auth_headers(m, key, method='GET', path_and_query='', body=''):
    auth = m.get('auth') or {}
    if auth.get('style') == 'dmarket_ed25519':
        return dmarket_sign_headers(key, method, path_and_query, body, clock.now())
    if auth.get('style') == 'basic':
        a, b = (key.get(f['name'], '') for f in auth['fields'][:2])
        return {auth.get('header') or 'Authorization': 'Basic ' + base64.b64encode(f'{a}:{b}'.encode()).decode()}
    if auth.get('style') == 'header':
        return {auth['header']: (auth.get('prefix') or '') + key.get(auth['fields'][0]['name'], '')}
    return {}


def _fill(template, items, fill=None):
    """The documented body with "{titles}" -> the item names, "{count}" -> how
    many, and any other "{placeholder}" -> `fill` (v1.2 step 6: a page, a date)."""
    if template == '{titles}':
        return list(items or [])
    if template == '{count}':
        return str(len(items or []))
    if isinstance(template, str) and template[:1] == '{' and template[-1:] == '}' and template[1:-1] in (fill or {}):
        return fill[template[1:-1]]
    if isinstance(template, dict):
        return {k: _fill(v, items, fill) for k, v in template.items()}
    return template


def _sub(value, fill):
    value = str(value)
    for k, v in (fill or {}).items():
        value = value.replace('{' + k + '}', str(v))
    return value


def fetch(mid, cap_name, currency='GBP', key=None, timeout=30, items=None, name=None, fill=None, extra=None):
    """-> {ok, data, points?} or {ok: False, code, status, message}.
    `items`: the names for a batched capability (its body's "{titles}");
    `name`: the one item of a per-item capability (its params' "{name}", v1.2);
    `extra`: more query parameters on the same documented endpoint, over the
    capability's own (2026-10-14: CSFloat's float window, min_float/max_float)."""
    m = registry.get(mid)
    cap = (m or {}).get('capabilities', {}).get(cap_name)
    if not cap:
        return {'ok': False, 'code': 'unsupported', 'status': None,
                'message': f"{(m or {}).get('title', mid)} has no documented {cap_name} endpoint."}
    headers = {'Accept': 'application/json'}
    if (m.get('requires') or {}).get('accept_encoding') == 'br':
        if not getattr(http.transport(), 'decodes_brotli', False):
            return _fail(mid, cap_name, 'brotli_missing')
        headers['Accept-Encoding'] = 'br'
    elif (m.get('requires') or {}).get('accept_encoding') == 'gzip':
        # 1 Nov 2026: a whole-market list read every 10 minutes (Market.CSGO 2.5 MB,
        # White.market 10 MB): gzip, which the standard library reads, is a tenth of it
        headers['Accept-Encoding'] = 'gzip'
    params = {k: _sub(str(v).replace('{currency}', currency).replace('{name}', name or ''), fill)
              for k, v in (cap.get('params') or {}).items()}
    params.update({str(k): str(v) for k, v in (extra or {}).items() if v is not None})
    params = {k: v for k, v in params.items() if v != ''}        # an empty filter is not sent
    query = ('?' + urllib.parse.urlencode(params, quote_via=urllib.parse.quote)) if params else ''
    body = json.dumps(_fill(cap['body'], items, fill)) if cap.get('body') is not None else ''
    if body:
        headers['Content-Type'] = 'application/json'
    if cap.get('auth'):
        if not key:
            return {'ok': False, 'code': 'no_key', 'status': None,
                    'message': f"Add your {m['title']} key in Settings first."}
        headers.update(_auth_headers(m, key, cap['method'], cap['path'] + query, body))
    if cap.get('auth') and (m.get('auth') or {}).get('style') == 'query':
        # Waxpeer: the key is a query parameter (its docs). It never reaches a
        # log line: core/redact.py masks `api` like every other secret param.
        p = urllib.parse.urlencode({m['auth']['param']: key.get(m['auth']['fields'][0]['name'], '')})
        query = query + ('&' if query else '?') + p
    url = m['base_url'] + cap['path'] + query
    r = http.request(mid, cap_name, cap['method'], url, headers=headers, data=body.encode('utf-8') if body else None,
                     timeout=timeout, budgeted=False)
    if r.status == http.SKIPPED:
        return {'ok': False, 'code': HELD, 'status': None, 'message': r.reason}
    if r.status == 0:
        return {'ok': False, 'code': 'offline', 'status': 0,
                'message': troubleshoot.explain('offline', source=mid,
                                                host=urllib.parse.urlsplit(url).hostname)['fix']}
    if not r.ok:
        code = troubleshoot.classify(mid, r.status)
        e = troubleshoot.explain(code, source=mid)
        return {'ok': False, 'code': code, 'status': r.status, 'message': e['fix']}
    data = r.json()
    if data is None:
        return _fail(mid, cap_name, 'http_error', r.status, f"{m['title']} sent a reply that isn't JSON.")
    out = {'ok': True, 'status': r.status, 'data': data}
    if cap.get('mapping'):
        out['points'] = map_rows(cap['mapping'], data)
    return out
