"""marketplaces/markets.py -- which marketplaces the whole app shows (2026-10-08).

One answer, used by the tracker pages and the Portfolio alike:

  * AVAILABLE: the app can actually fetch from it. Steam always; a manifest
    marketplace when one of its price capabilities needs no key (Skinport's
    and Waxpeer's prices), or when its key is saved (CSFloat, DMarket, and
    SteamApis, whose only data is Buff163's past prices).
  * SELECTED: the available ones you have not unticked in Settings. Steam is
    always selected: half the app is built on it. What is stored is the
    UNTICKED list, so a marketplace that becomes available (a key saved, a
    new manifest) shows by itself; saving a key also un-hides it.
  * Unticking hides it and, from 1 Nov 2026 (owner: "a feature to select what
    market places it can be tracked"), stops every background read of it too
    (the 10-minute, daily, batch and per-item jobs): unticked is not tracked.
    Ticking it back starts again; its chart has a gap for the time it was off.

Fees: one table for the tracker and the Portfolio. A marketplace's fee is
your Settings override when there is one, else what its own API lists
(DMarket, Waxpeer: pricing.fees_for), else the fee model's headline figure
(marketplaces/fees.py DEFAULT_PERCENT). Nothing here sends a request.
"""
import copy
import json
import threading
import time

from core import db
from marketplaces import fees, keys, registry

HIDDEN_KEY = 'markets.hidden'            # JSON list of marketplace ids you unticked
FEE_KEY = 'markets.fee.%s'               # your fee override, percent
CREDIT_KEY = 'markets.best_includes_credit'
PRIMARY_KEY = 'markets.primary'           # platform redesign: your primary marketplace (owner, 21 Oct: it values everything)
STEAM = 'steam'

# Short names for pages; the manifests' titles carry notes ("(paid, optional)").
LABELS = {'steam': 'Steam', 'skinport': 'Skinport', 'csfloat': 'CSFloat', 'dmarket': 'DMarket',
          'waxpeer': 'Waxpeer', 'steamapis': 'Buff163',
          # 1 Nov 2026 (owner: "add them, every single market place available")
          'marketcsgo': 'Market.CSGO', 'whitemarket': 'White.market', 'lisskins': 'LIS-SKINS',
          'csdeals': 'CS.DEALS', 'shadowpay': 'ShadowPay'}
# A stored price source that belongs to a marketplace under another id.
SOURCE_MARKET = {'buff163_steamapis': 'steamapis'}
# Item page on each site, {q} = the url-encoded market hash name.
SEARCH_URLS = {
    'steam': 'https://steamcommunity.com/market/listings/730/{q}',
    'skinport': 'https://skinport.com/market?search={q}',
    'csfloat': 'https://csfloat.com/search?market_hash_name={q}',
    'dmarket': 'https://dmarket.com/ingame-items/item-list/csgo-skins?title={q}',
    'waxpeer': 'https://waxpeer.com/?game=csgo&search={q}',
    'steamapis': 'https://buff.163.com/market/csgo#tab=selling&search={q}',
    # 1 Nov 2026: each opened in a browser with an item's name and showing it, except
    # LIS-SKINS (a bot check met the browser; its page names don't follow a fixed rule)
    'marketcsgo': 'https://market.csgo.com/en/?search={q}',
    'whitemarket': 'https://white.market/item?appId=730&nameHash={q}',
    'lisskins': 'https://lis-skins.com/market/csgo/?query={q}',
    'csdeals': 'https://cs.deals/market/csgo?search={q}',
    'shadowpay': 'https://shadowpay.com/csgo-items?search={q}',
}


def _keyless(m):
    caps = m.get('capabilities') or {}
    return any(caps.get(c) and not caps[c].get('auth') for c in ('prices', 'sales_history'))


def _fetches(m):
    caps = m.get('capabilities') or {}
    return bool(caps.get('prices') or caps.get('sales_history'))


CACHE_S = 30
_cache = {}
_cache_lock = threading.Lock()


def label(source, default=None):
    """The short name for a stored price source ('buff163_steamapis' -> its
    marketplace's label)."""
    mid = SOURCE_MARKET.get(source, source)
    return LABELS.get(mid, default if default is not None else mid)


def invalidate():
    """Forget the cached catalogue and view: a key, tick, fee or switch changed."""
    with _cache_lock:
        _cache.clear()


def _cached(name, build):
    """build() at most every CACHE_S (each one reads the key store and the
    settings), shared by every request; a copy, so callers may change it."""
    with _cache_lock:
        hit = _cache.get(name)
        if hit and time.time() - hit[0] < CACHE_S:
            return copy.deepcopy(hit[1])
    val = build()
    with _cache_lock:
        _cache[name] = (time.time(), val)
    return copy.deepcopy(val)


def catalogue():
    return _cached('catalogue', _catalogue)


def _catalogue():
    """Every marketplace the app can talk to, available or not:
    [{id, label, available, needs_key, has_key, prices, history, cash, reads, limit}].
    reads (1 Nov 2026, Settings): 'whole' (its whole market in one request),
    'batch' (named items a batch at a time), 'item' (one item a request)."""
    out = [{'id': STEAM, 'label': LABELS[STEAM], 'available': True, 'needs_key': False, 'has_key': False,
            'prices': True, 'history': True, 'cash': False, 'reads': 'steam', 'limit': None}]
    for mid, m in sorted(registry.load_all().items(), key=lambda kv: (kv[0] != 'skinport', kv[0])):
        if not _fetches(m):
            continue
        caps = m.get('capabilities') or {}
        has_key = keys.status(mid)['saved']
        keyless = _keyless(m)
        pc = caps.get('prices') or caps.get('sales_history') or {}
        reads = 'item' if pc.get('per_item') else 'batch' if (pc.get('batch') or {}).get('max') else 'whole'
        out.append({'id': mid, 'label': LABELS.get(mid, m['title']), 'available': keyless or has_key,
                    'needs_key': not keyless, 'has_key': has_key,
                    'prices': bool(caps.get('prices')), 'history': bool(caps.get('sales_history')),
                    'cash': True, 'reads': reads, 'limit': registry.limit_text(m)})
    return out


def _hidden():
    try:
        got = json.loads(db.get_setting(HIDDEN_KEY) or '[]')
    except ValueError:
        return set()
    return {str(x) for x in got} if isinstance(got, list) else set()


def _save_hidden(ids):
    db.set_setting(HIDDEN_KEY, json.dumps(sorted(set(ids) - {STEAM})))
    invalidate()


def available_ids():
    return [m['id'] for m in catalogue() if m['available']]


def selected_ids():
    """Available and not unticked, Steam first."""
    hidden = _hidden()
    return [mid for mid in available_ids() if mid == STEAM or mid not in hidden]


def is_selected(mid):
    return SOURCE_MARKET.get(mid, mid) in selected_ids()


def filter_sources(source_ids):
    """Keep the price sources (a stored source id, e.g. 'buff163_steamapis')
    whose marketplace is selected. One selection read for the whole list."""
    sel = set(selected_ids())
    return [s for s in source_ids if SOURCE_MARKET.get(s, s) in sel]


def shown(sources):
    """The price-source rows ({'id': ...}, e.g. pricing.price_sources())
    whose marketplace is selected, in their order."""
    keep = set(filter_sources([s['id'] for s in sources]))
    return [s for s in sources if s['id'] in keep]


def set_selected(ids):
    """Tick exactly `ids` (Steam stays on). Unknown or unavailable ids are
    ignored. -> the new selection."""
    want = {str(i) for i in (ids or [])}
    _save_hidden([mid for mid in available_ids() if mid not in want])
    return selected_ids()


def on_key_saved(mid):
    """A key just saved: show that marketplace, even if it was unticked
    before (asked 2026-10-08: adding a key means you want to see it)."""
    hidden = _hidden()
    if mid in hidden:
        _save_hidden(hidden - {mid})


# ── fees ─────────────────────────────────────────────────────────────────

def fee_override(mid):
    return _cached(('fee_override', mid), lambda: _fee_override(mid))


def _fee_override(mid):
    v = db.get_setting(FEE_KEY % mid)
    try:
        return None if v in (None, '') else float(v)
    except ValueError:
        return None


def fee(mid):
    """-> {pct, default_pct, overridden, basis}. pct None = no figure known."""
    default, basis = None, None
    if mid in fees.DEFAULT_PERCENT:
        default, basis = fees.DEFAULT_PERCENT[mid], 'the fee model (marketplaces/fees.py)'
    else:
        from portfolio import pricing
        f = pricing.fees_for(mid) if mid in registry.load_all() else None
        if f and f.get('default_pct') is not None:
            default, basis = float(f['default_pct']), f"{LABELS.get(mid, mid)}'s own API"
    over = fee_override(mid)
    return {'pct': over if over is not None else default, 'default_pct': default,
            'overridden': over is not None, 'basis': 'your setting' if over is not None else basis}


def set_fee(mid, pct):
    """Save a fee override (percent, 0-50), or clear it with None."""
    if mid not in {m['id'] for m in catalogue()}:
        raise ValueError('Pick a marketplace from the list.')
    if pct is None or pct == '':
        db.set_setting(FEE_KEY % mid, None)
        invalidate()
        return fee(mid)
    try:
        v = float(pct)
    except (TypeError, ValueError):
        raise ValueError('A fee is a number of percent.')
    if not 0 <= v <= 50:
        raise ValueError('A fee is between 0 and 50 percent.')
    db.set_setting(FEE_KEY % mid, round(v, 2))
    invalidate()
    return fee(mid)


def fee_table():
    """{marketplace id: fee percent or None} for every listed marketplace,
    cached like view(): pages ask for a fee once per price row."""
    return _cached('fees', lambda: {m['id']: m['fee']['pct'] for m in view()['markets']})


def best_includes_credit():
    return db.get_setting(CREDIT_KEY) == '1'


def set_best_includes_credit(on):
    db.set_setting(CREDIT_KEY, '1' if on else '0')
    invalidate()


def primary():
    """Your primary marketplace: the one views that need ONE marketplace use
    ("How you got them", Tokens, a chart line). Worth stays each item's best
    place to sell. Skinport unless you chose another ticked one that prices
    items (Settings, platform step 5)."""
    sel = selected_ids()
    v = db.get_setting(PRIMARY_KEY)
    if v and v in sel and v != STEAM:
        return v
    return 'skinport' if 'skinport' in sel else next((m for m in sel if m != STEAM), 'skinport')


def set_primary(mid):
    """-> {ok} or {ok: False, error}"""
    from marketplaces import registry
    m = registry.manifest(mid) or {}
    if mid == STEAM or not (m.get('capabilities') or {}).get('prices'):
        return {'ok': False, 'error': 'Pick a marketplace that prices items (Steam credit cannot be cashed out).'}
    if mid not in selected_ids():
        return {'ok': False, 'error': 'Tick that marketplace first.'}
    db.set_setting(PRIMARY_KEY, mid)
    invalidate()
    return {'ok': True, 'primary': mid}


def view():
    """What Settings and every page read: GET /api/markets."""
    return _cached('view', _view)


def _view():
    sel = selected_ids()
    rows = []
    for m in catalogue():
        if not m['available']:
            continue
        rows.append({**m, 'selected': m['id'] in sel, 'locked': m['id'] == STEAM,
                     'fee': fee(m['id']), 'search_url': SEARCH_URLS.get(m['id'])})
    # 1 Nov 2026 (owner: "provide me a feature to select what market places it can be tracked"):
    # Settings lists every marketplace: those waiting for a key, and those that can't be added, with why
    others = [{**m, 'search_url': SEARCH_URLS.get(m['id'])} for m in catalogue() if not m['available']]
    cannot = ([{'id': w['id'], 'label': w['title'], 'url': w.get('homepage'), 'reason': w['reason']}
               for w in registry.unavailable()]
              + [{'id': w['id'], 'label': w['title'], 'url': w.get('docs_url'), 'reason': w['reason']}
                 for w in registry.waiting()])
    return {'markets': rows, 'selected': sel, 'best_includes_credit': best_includes_credit(), 'primary': primary(),
            'source_market': dict(SOURCE_MARKET), 'others': others, 'cannot': cannot}
