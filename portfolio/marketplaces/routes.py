"""marketplaces/routes.py -- the Marketplaces settings card and price refresh."""
import mimetypes
import os

import app
from app import HttpError, ok, route
from marketplaces import float_deals, keys, markets, registry  # float_deals: its job registers on import
from portfolio import pricing, venues
from steam import trade_history


def _mid(req):
    mid = str(req.json().get('id') or '').strip()
    if not registry.get(mid):
        raise HttpError(400, 'Pick a marketplace from the list.')
    return mid


@route('GET', '/api/marketplaces')
def list_marketplaces(req):
    out = []
    for mid in sorted(registry.load_all(), key=lambda i: (i != 'skinport', i)):
        v = registry.public(mid)
        v['key'] = keys.status(mid)
        out.append(v)
    return ok({'marketplaces': out, 'primary': markets.primary(), 'currency': pricing.currency(),
               'waiting': registry.waiting(),
               'price_sources': pricing.price_sources(), 'venues': venues.view(),
               'steam_webapi': trade_history.status()})


# ── v1.2 step 6: "I trade here" and your own trades ───────────────────────

@route('GET', '/api/venues')
def venues_view(req):
    return ok(venues.view())


@route('POST', '/api/venues/trading')
def venues_trading(req):
    j = req.json()
    sids = j.get('steamids')
    r = venues.set_trading(str(j.get('id') or ''), j.get('on') is True,
                           [str(x) for x in sids] if isinstance(sids, list) else None)
    if not r['ok']:
        raise HttpError(400, r['error'])
    return ok(r)


@route('POST', '/api/venues/suggestion')
def venues_suggestion(req):
    """v1.2.1: your answer to a "suggested match: same item, same day". Local only."""
    j = req.json()
    try:
        tid = int(j.get('trade_id'))
    except (TypeError, ValueError):
        raise HttpError(400, 'Pick a suggestion from the list.')
    action = j.get('action')
    if action == 'apply':
        r = venues.apply_suggestion(tid, str(j.get('steamid') or ''), str(j.get('asset_id') or ''))
    elif action == 'dismiss':
        r = venues.dismiss_suggestion(tid)
    elif action == 'undo':
        r = venues.undo_suggestion(tid)
    else:
        raise HttpError(400, 'Apply, dismiss or undo.')
    if not r['ok']:
        raise HttpError(400, r['error'])
    return ok(r)


@route('POST', '/api/venues/item_id')
def venues_item_id(req):
    """v1.3.2: "Don't trust item ID" (trust false) or its Undo (trust true). Local only."""
    from portfolio import link_trust
    j = req.json()
    r = link_trust.set_trust(_mid(req), j.get('trust') is True)
    if not r['ok']:
        raise HttpError(400, r['error'])
    return ok(r)


@route('POST', '/api/venues/hint_window')
def venues_hint_window(req):
    """v1.3.2: your own Steam-trade hint window (hours before / after), or Reset. Local only."""
    from portfolio import link_trust
    j = req.json()
    mid = _mid(req)
    r = (link_trust.set_window(mid, reset=True) if j.get('reset') is True
         else link_trust.set_window(mid, j.get('before_h'), j.get('after_h')))
    if not r['ok']:
        raise HttpError(400, r['error'])
    return ok(r)


@route('POST', '/api/venues/read')
def venues_read(req):
    """Read now: only the marketplaces you trade on, only what is new."""
    return ok({'read': venues.tick()})


@route('POST', '/api/marketplaces/key')
def save_key(req):
    j = req.json()
    try:
        keys.save(str(j.get('id') or ''), j.get('fields') if isinstance(j.get('fields'), dict) else {})
    except keys.KeyError_ as e:
        raise HttpError(400, str(e))
    markets.on_key_saved(str(j.get('id') or ''))     # a new key shows its marketplace everywhere
    return ok({'saved': True})


@route('POST', '/api/marketplaces/key/remove')
def remove_key(req):
    keys.remove(_mid(req))
    return ok({'removed': True})


# ── 2026-10-08: the one display currency for the whole app ────────────────

@route('GET', '/api/currency')
def currency_view(req):
    from core import currencies
    return ok({'currency': currencies.display(), 'book': pricing.currency(), 'options': currencies.options()})


@route('POST', '/api/currency')
def currency_set(req):
    from core import currencies
    try:
        cur = currencies.set_display(req.json().get('currency'))
    except ValueError as e:
        raise HttpError(400, str(e))
    return ok({'currency': cur, 'book': pricing.currency(), 'options': currencies.options()})


# ── final audit (2026-10-11): the one look for the whole app ─────────────
# The chosen look used to be kept here so every device opened the same one.
# Phase U (2026-10-12) removed the classic look, so there is only one: both
# calls answer "new", and an old page that still sends "classic" gets "new"
# back instead of an error. Anything else is refused, as before.
LOOKS = ('classic', 'new')


@route('GET', '/api/look')
def look_view(req):
    return ok({'look': 'new'})


@route('POST', '/api/look')
def look_set(req):
    look = str(req.json().get('look') or '')
    if look not in LOOKS:
        raise HttpError(400, 'Pick classic or new.')
    return ok({'look': 'new'})


# ── 2026-10-08: which marketplaces the whole app shows, and their fees ────

# 1 Nov 2026: listings cheap for their float, kept per item (marketplaces/float_deals.py)
@route('GET', '/api/float_deals')
def float_deals_view(req):
    names = [n for n in str(req.arg('names') or '').split('\x1f') if n][:60]
    return ok(float_deals.deals(names))


@route('GET', '/api/markets')
def markets_view(req):
    return ok(markets.view())


@route('POST', '/api/markets/selected')
def markets_selected(req):
    ids = req.json().get('ids')
    if not isinstance(ids, list):
        raise HttpError(400, 'Send the ticked marketplaces as a list.')
    markets.set_selected([str(i) for i in ids])
    return ok(markets.view())


@route('POST', '/api/markets/fee')
def markets_fee(req):
    j = req.json()
    try:
        markets.set_fee(str(j.get('id') or ''), j.get('pct'))
    except ValueError as e:
        raise HttpError(400, str(e))
    return ok(markets.view())


@route('POST', '/api/markets/primary')
def markets_primary(req):
    """Platform step 5: your primary marketplace (since 21 Oct it values
    everything: dashboard.view_default(); before then single-market views only:
    "How you got them", Tokens, the chart line). Local only."""
    r = markets.set_primary(str(req.json().get('id') or ''))
    if not r['ok']:
        raise HttpError(400, r['error'])
    return ok(markets.view())


@route('POST', '/api/markets/credit')
def markets_credit(req):
    markets.set_best_includes_credit(req.json().get('on') is True)
    return ok(markets.view())


@route('POST', '/api/marketplaces/detect')
def detect(req):
    """Shape only: nothing is sent anywhere."""
    return ok(keys.guess(req.json().get('text')))


@route('POST', '/api/marketplaces/check')
def check(req):
    j = req.json()
    mid = _mid(req)
    if j.get('confirm') is not True:
        raise HttpError(400, 'Checking a key sends it to that marketplace: confirm first.')
    return ok(keys.check(mid))


@route('POST', '/api/prices/refresh')
def refresh_prices(req):
    src = str(req.json().get('source') or 'skinport')
    if src == 'best':                      # the default view: each ticked marketplace (final audit)
        return ok(pricing.refresh_best())
    if src not in {s['id'] for s in pricing.price_sources()}:
        raise HttpError(400, 'Pick a marketplace that has prices.')
    return ok(pricing.refresh(src))


@route('POST', '/api/prices/item_now')
def price_item_now(req):
    """2026-10-14: the price-history window's "Get CSFloat price now": one
    item's lowest ask, read at once (portfolio/item_reads.read_now)."""
    from portfolio import item_reads
    j = req.json()
    src = str(j.get('source') or 'csfloat')
    if src not in {s for s, c, _ in item_reads.caps() if c == 'prices'}:
        raise HttpError(400, "That marketplace can't be asked for one item's price.")
    return ok(item_reads.read_now(src, j.get('name')))


def logo(path):
    name = path.rsplit('/', 1)[-1]
    full = os.path.join(registry.LOGOS, name)
    if '/' in path[len('/marketplaces/logos/'):] or not os.path.isfile(full):
        return None
    ctype = mimetypes.guess_type(full)[0] or 'application/octet-stream'
    with open(full, 'rb') as f:
        return 200, {'Content-Type': ctype + ('; charset=utf-8' if 'svg' in ctype else ''),
                     'Cache-Control': 'max-age=86400'}, f.read()


app.STATIC_HANDLERS.append(('/marketplaces/logos/', logo))


# ── v1.2 step 7: the optional Steam Web API key (trade times) ────────────

@route('POST', '/api/steam/webapi_key')
def steam_webapi_key(req):
    try:
        trade_history.save_key(req.json().get('key'))
    except trade_history.KeyProblem as e:
        raise HttpError(400, str(e))
    return ok({'saved': True})


@route('POST', '/api/steam/webapi_key/remove')
def steam_webapi_key_remove(req):
    trade_history.remove_key()
    return ok({'removed': True})
