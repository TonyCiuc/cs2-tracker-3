"""marketplaces/registry.py -- the marketplace manifests shipped with the app.

An app cannot learn an unknown API from a key: a key says nothing about who
issued it. So every marketplace this app knows is a reviewed JSON manifest
in marketplaces/manifests/ (research note §1.1): its docs, auth, documented
capabilities with a declarative field mapping, documented rate limits and
fees, each with the URL it came from, and a bundled logo.

  load_all() / get(id)   the manifests, read once
  validate(m)            [] or the problems: manifest.schema.json (a small
                         JSON Schema subset is checked here, stdlib only)
                         plus the rules a schema can't say -- undocumented
                         means no endpoints, transforms from a fixed set,
                         the bundled logo exists
  public(id)             what the page may see: never a key

Adding a marketplace is a manifest PR, not a runtime feature, and only for
one whose own docs were read (VENDORED.md lists the ones still waiting).
"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
MANIFESTS = os.path.join(HERE, 'manifests')
LOGOS = os.path.join(HERE, 'logos')
SCHEMA_PATH = os.path.join(HERE, 'manifest.schema.json')
CAPABILITIES = ('prices', 'sales_history', 'listings', 'fees', 'whoami', 'trades', 'purchases')
CAP_LABELS = {'prices': 'Prices', 'sales_history': 'Sales history', 'listings': 'Listings', 'fees': 'Fees',
              'whoami': 'Your account (key check)', 'trades': 'Your trades', 'purchases': 'Your buy orders'}
TRANSFORMS = (None, 'cents_to_units', 'mills_to_units', 'str_to_float')
# Our own limit for a marketplace that documents none (owner, 2026-10-01):
# allowed only marked `documented: false` with a reason, and never looser
# than this many requests per second.
UNDOCUMENTED_MAX_RPS = 0.5

_cache = {}


def _schema():
    with open(SCHEMA_PATH, encoding='utf-8') as f:
        return json.load(f)


def _every():
    if not _cache:
        for name in sorted(os.listdir(MANIFESTS)):
            if name.endswith('.json'):
                with open(os.path.join(MANIFESTS, name), encoding='utf-8') as f:
                    m = json.load(f)
                _cache[m['id']] = m
    return _cache


def load_all():
    """The marketplaces: every manifest except Steam's own (engine "steam",
    v1.2), which has no key, no Settings card and its own paced reader
    (steam/prices.py)."""
    return {k: m for k, m in _every().items() if m.get('engine') != 'steam'}


def get(mid):
    return load_all().get(mid)


def manifest(mid):
    """Any manifest, Steam's included."""
    return _every().get(mid)


def title(mid):
    """The short name a price basis or a hero uses ("Steam Market")."""
    m = manifest(mid)
    if m is None:
        # v1.2 step 5b: a series stored under its own id (SteamApis' Buff163 line)
        for other in _every().values():
            t = (other.get('series_titles') or {}).get(mid)
            if t:
                return t
        return mid
    return m.get('short_title') or m.get('title') or mid


def waiting():
    """The marketplaces read but not confirmed: name, docs and why, never endpoints."""
    with open(os.path.join(HERE, 'waiting.json'), encoding='utf-8') as f:
        return json.load(f)['waiting']


def unavailable():
    """The marketplaces that can't be added (no public API, or closed), with why (1 Nov 2026)."""
    with open(os.path.join(HERE, 'waiting.json'), encoding='utf-8') as f:
        return json.load(f).get('unavailable') or []


# ── validation ────────────────────────────────────────────────────────────

_TYPES = {'object': dict, 'array': list, 'string': str, 'boolean': bool, 'number': (int, float),
          'integer': int, 'null': type(None)}


def _type_ok(value, t):
    if isinstance(t, list):
        return any(_type_ok(value, x) for x in t)
    if t in ('number', 'integer') and isinstance(value, bool):
        return False
    return isinstance(value, _TYPES[t])


def _check(value, schema, path, root, errs):
    if '$ref' in schema:
        schema = root['$defs'][schema['$ref'].rsplit('/', 1)[1]]
    if 'type' in schema and not _type_ok(value, schema['type']):
        errs.append(f'{path}: should be {schema["type"]}')
        return
    if value is None:
        return
    if 'enum' in schema and value not in schema['enum']:
        errs.append(f'{path}: {value!r} is not one of {schema["enum"]}')
    if 'pattern' in schema and isinstance(value, str) and not re.search(schema['pattern'], value):
        errs.append(f'{path}: {value!r} does not match {schema["pattern"]}')
    if isinstance(value, dict):
        for k in schema.get('required', []):
            if k not in value:
                errs.append(f'{path}: missing {k}')
        for k, sub in schema.get('properties', {}).items():
            if k in value:
                _check(value[k], sub, f'{path}.{k}' if path else k, root, errs)
    if isinstance(value, list) and 'items' in schema:
        for i, v in enumerate(value):
            _check(v, schema['items'], f'{path}[{i}]', root, errs)


def validate(m):
    root = _schema()
    errs = []
    _check(m, root, '', root, errs)
    caps = m.get('capabilities') or {}
    if m.get('documented') is False and m.get('engine') == 'steam':
        # v1.2: Steam documents no price API. Its JSON endpoints are allowed
        # only each marked documented: false with the reason it is used.
        for name in CAPABILITIES:
            cap = caps.get(name)
            if cap and (cap.get('documented') is not False or not str(cap.get('why') or '').strip()):
                errs.append(f'capabilities.{name}: an undocumented endpoint needs documented: false and its why')
        if not m.get('base_url'):
            errs.append('a manifest with endpoints needs base_url')
    elif m.get('documented') is False:
        if any(caps.get(c) for c in CAPABILITIES) or m.get('base_url'):
            errs.append('documented: false manifests may carry name, logo and fees only: no endpoints')
    elif not m.get('base_url'):
        errs.append('a documented manifest needs base_url')
    for name, cap in caps.items():
        if name not in CAPABILITIES:
            errs.append(f'capabilities.{name}: unknown capability')
        if not isinstance(cap, dict):
            continue
        if not str(cap.get('path', '')).startswith('/'):
            errs.append(f'capabilities.{name}.path must start with /')
        if cap.get('method') == 'POST' and not isinstance(cap.get('body'), dict):
            errs.append(f'capabilities.{name}: a POST capability needs its documented body')
        if cap.get('batch') and '"{titles}"' not in json.dumps(cap.get('body') or {}):
            errs.append(f'capabilities.{name}.batch: the body must take "{{titles}}"')
        if cap.get('per_item') and '{name}' not in json.dumps(cap.get('params') or {}):
            errs.append(f'capabilities.{name}: a per-item capability needs "{{name}}" in its params')
        if cap.get('daily') and not all((cap['daily'] or {}).get(k) for k in ('rows', 'price', 'ts')):
            errs.append(f'capabilities.{name}.daily needs rows, price and ts')
        for i, p in enumerate((cap.get('mapping') or {}).get('points') or []):
            if p.get('transform') not in TRANSFORMS:
                errs.append(f'capabilities.{name}.mapping.points[{i}]: unknown transform {p.get("transform")!r}')
        # 1 Nov 2026: a currency the docs don't state is taken only with its reason, and checked
        # against the other marketplaces on every read (pricing.units_problem) before it is used
        if cap.get('currency_documented') is False and (not str(cap.get('why_currency') or '').strip()
                                                         or not cap.get('units_check')):
            errs.append(f'capabilities.{name}: a currency its docs don\'t state needs why_currency and units_check')
        if cap.get('history') not in (None, 'tracked'):
            errs.append(f'capabilities.{name}.history: {cap.get("history")!r} is not "tracked"')
    for i, r in enumerate(m.get('rate_limits') or []):
        if r.get('documented', True) is False:
            if not str(r.get('why') or '').strip():
                errs.append(f'rate_limits[{i}]: a limit marked documented: false needs its why')
            if r.get('requests', 0) / float(r.get('per_s') or 1) > UNDOCUMENTED_MAX_RPS:
                errs.append(f'rate_limits[{i}]: our own limit must be cautious: at most '
                            f'{UNDOCUMENTED_MAX_RPS} requests per second')
    auth = m.get('auth') or {}
    if auth.get('prefix') is not None and (auth.get('style') != 'header' or not isinstance(auth['prefix'], str)):
        errs.append('auth.prefix: only a header key takes a prefix ("Bearer ")')
    if auth.get('style') == 'query' and not auth.get('param'):
        errs.append('auth: a query-parameter key needs its documented param name')
    logo = (m.get('logo') or {}).get('bundled')
    if logo and not os.path.isfile(os.path.join(LOGOS, logo)):
        errs.append(f'logo.bundled: {logo} is not in marketplaces/logos/')
    return errs


# ── what the page sees ───────────────────────────────────────────────────

def _span(seconds):
    s = int(seconds)
    if s == 1:
        return 'second'
    return f'{s // 60} min' if s % 60 == 0 and s < 3600 else (f'{s // 3600} h' if s % 3600 == 0 else f'{s} s')


def _tightest(m):
    lims = m.get('rate_limits') or []
    return min(lims, key=lambda r: r['requests'] / float(r['per_s'])) if lims else None


def window(m):
    """The tightest window, documented or our own: (requests, per_s) or None."""
    best = _tightest(m)
    return (best['requests'], float(best['per_s'])) if best else None


def limit_text(m):
    best = _tightest(m)
    if not best:
        return 'not documented'
    n = best['requests']
    text = f"{n} request{'' if n == 1 else 's'} per {_span(best['per_s'])}"
    return text if best.get('documented', True) else text + ' (not documented: our own cautious limit)'


def public(mid):
    m = get(mid)
    if not m:
        return None
    caps = []
    missing = m.get('missing') or {}
    for name in CAPABILITIES:
        cap = (m.get('capabilities') or {}).get(name)
        caps.append({'name': name, 'label': CAP_LABELS[name], 'available': bool(cap),
                     'needs_key': bool(cap and cap.get('auth')),
                     'reason': None if cap else missing.get(name, f"{m['title']}'s docs list no such endpoint."),
                     'source': cap.get('source') if cap else None})
    w = window(m)
    logo = m.get('logo') or {}
    auth = m.get('auth') or {}
    return {'id': m['id'], 'title': m['title'], 'homepage': m['homepage'], 'docs_url': m['docs_url'],
            'documented': m['documented'], 'checked': m['checked'],
            'logo_url': f"marketplaces/logos/{logo['bundled']}" if logo.get('bundled') else None,
            'fallback_letter': logo.get('fallback_letter'), 'color': logo.get('color'),
            'auth_fields': auth.get('fields') or [], 'auth_style': auth.get('style'),
            'key_hint': (auth.get('key_shape') or {}).get('hint'),
            'capabilities': caps,
            'rate_limit_text': limit_text(m),
            'rate_limit_documented': bool(w) and (_tightest(m).get('documented', True) is not False),
            'rate_limit_why': (_tightest(m) or {}).get('why'),
            'requires_brotli': (m.get('requires') or {}).get('accept_encoding') == 'br',
            'fees': m.get('fees') or [], 'fees_note': m.get('fees_note')}
