"""pf_bridge.py -- the Portfolio app (portfolio/, formerly the standalone
Track2-Portfolio v1.4.1) running inside this server.

His app is a package tree (app.py, core/, steam/, portfolio/, marketplaces/)
whose whole router is one pure function, `app.dispatch(method, path, body,
headers)`. This module loads it in-process and our Handler forwards every
request under PREFIX to it, prefix stripped, so his routes never collide with
ours (both apps have /api/history/...).

  * His data lives in data/portfolio/ (portfolio.db + secrets/), its own
    database, never cs2tracker.db (spec Q8).
  * His background jobs start SCHED_DELAY_S after boot (spec Q23: the
    startup reads of the page go first). His scheduler runs one job at a
    time already (one thread).
  * TRACK2P_FAKE_STEAM=1 serves Steam and the marketplaces from his fakes,
    fully offline (the offline test server sets it).

Loading never takes the tracker down: a failure is reported once and every
/pf/ request answers 503 with the reason.
"""
import json
import os
import sys
import threading

from paths import rooted

PF_ROOT = rooted('portfolio')
PREFIX = '/pf'
SCHED_DELAY_S = int(os.environ.get('CS2T_PF_SCHED_DELAY', '600') or 600)

_state = {'app': None, 'error': None, 'timer': None}
_lock = threading.Lock()


def data_dir():
    return os.environ.get('TRACK2P_DATA') or rooted('data', 'portfolio')


def load():
    """Import and boot his app once. -> the module, or None (see error())."""
    with _lock:
        if _state['app'] is not None or _state['error'] is not None:
            return _state['app']
        try:
            os.environ.setdefault('TRACK2P_DATA', rooted('data', 'portfolio'))
            if PF_ROOT not in sys.path:
                sys.path.insert(0, PF_ROOT)
            import app as pfapp          # his app.py: registers every route on import
            if os.path.dirname(os.path.abspath(pfapp.__file__)) != os.path.abspath(PF_ROOT):
                raise ImportError(f'"app" resolved to {pfapp.__file__}, not the Portfolio app')
            pfapp.boot()                 # data folder, DB migrations, secrets folder, fakes
            # Q16: the daily inventory read, registered LAST so it runs after
            # every other job of a look (the scheduler runs them in order).
            from core import scheduler
            from steam import jobs as steam_jobs
            if not any(name == 'steam.inventory' for name, _, _ in scheduler.JOBS):
                scheduler.register('steam.inventory', 10 * 60, steam_jobs.inventory_daily)
            _state['app'] = pfapp
        except Exception as e:           # never take the tracker down with it
            _state['error'] = f'{type(e).__name__}: {e}'
            print(f'[PF] the Portfolio app could not start: {_state["error"]}', flush=True)
        return _state['app']


def error():
    return _state['error']


def market_on(mid):
    """Is this marketplace ticked in Settings (portfolio/marketplaces/markets.py)?
    True while the Portfolio app is not loaded, so the tracker keeps its old
    behaviour in tests that never load it. Never raises."""
    if not loaded():
        return True
    try:
        from marketplaces import markets
        return markets.is_selected(mid)
    except Exception as e:
        _warn_once('market_on', e)
        return True


def market_lines(name, skip=(), errors=None):
    """Phase 3: the Portfolio's stored daily lines for one item, one per
    ticked marketplace (book currency), and remember the item as watched so
    it keeps being recorded. [] while not loaded. Never raises: a failure is
    appended to `errors` (2026-10-14), so the window can say why the other
    marketplaces' lines are missing instead of showing Steam alone."""
    if not loaded():
        return []
    try:
        from portfolio import price_history, pricing
        pricing.watch(name)
        return price_history.lines_for(name, skip=skip)
    except Exception as e:
        _warn_once('market_lines', e)
        if errors is not None:
            errors.append(f'{type(e).__name__}: {e}')
        return []


def csfloat_status(name):
    """2026-10-14, for the price-history window's CSFloat note: CSFloat has
    no price history, so its line is only the lowest asks recorded here.
    -> {has_key, ticked, held, readings, since_day, last_ts, every_h} or None
    while the Portfolio isn't loaded. Never raises."""
    if not loaded():
        return None
    try:
        from core import db
        from marketplaces import keys, markets, registry
        cap = ((registry.get('csfloat') or {}).get('capabilities') or {}).get('prices') or {}
        conn = db.connect()
        try:
            held = conn.execute('SELECT 1 FROM holdings WHERE market_hash_name=? AND quantity>0 LIMIT 1',
                                (name,)).fetchone() is not None
            r = conn.execute("SELECT COALESCE(SUM(count), 0), MIN(day), MAX(last_ts) FROM price_daily "
                             "WHERE source='csfloat' AND market_hash_name=?", (name,)).fetchone()
        finally:
            conn.close()
        return {'has_key': bool(keys.status('csfloat')['saved']), 'ticked': markets.is_selected('csfloat'),
                'held': held, 'readings': int(r[0] or 0), 'since_day': r[1], 'last_ts': r[2],
                'every_h': round(int(cap.get('every_s') or 43200) / 3600)}
    except Exception as e:
        _warn_once('csfloat_status', e)
        return None


_LISTINGS_CACHE = {}          # request signature -> (stored_at, result)
LISTINGS_CACHE_S = 15 * 60


def csfloat_listings(name, lo, hi, limit=12, cap_s=20):
    """2026-10-14: CSFloat's buy-now listings inside a float window for "Find
    listings near this float", through the Portfolio's client: its saved key,
    the shared CSFloat wait and window (a 429 here pauses the background reads
    too) and the request log. Two taps send one request; the caller waits at
    most cap_s. Kept 15 minutes.
    -> {'status': 'ok', 'listings', 'fetched_ts', 'cache_age_s'} or
       {'status': 'unavailable', 'reason'}; None while the Portfolio isn't
       loaded or has no CSFloat key (the caller uses its own .env key then).
    Never raises."""
    if not loaded():
        return None
    try:
        import time as _time
        from core import clock, flight, ratelimit
        from marketplaces import client, keys
        key = keys.get('csfloat')
        if not key:
            return None
        params = {'min_float': round(max(0.0, float(lo)), 6), 'max_float': round(float(hi), 6),
                  'limit': int(limit)}
        sig = json.dumps([name, params], sort_keys=True)
        hit = _LISTINGS_CACHE.get(sig)
        if hit and _time.time() - hit[0] < LISTINGS_CACHE_S:
            return dict(hit[1], cache_age_s=int(_time.time() - hit[0]))
        deadline = clock.now() + cap_s

        def go():
            st = ratelimit.status('csfloat')
            if st and not st['left'] and st['next_at']:
                wait = st['next_at'] - clock.now()
                if 0 < wait <= 8:
                    _time.sleep(wait + 0.05)       # the window opens in a moment; no lock is held
            r = client.fetch('csfloat', 'prices', key=key, name=name, extra=params,
                             timeout=max(3, min(12, deadline - clock.now())))
            if not r['ok']:
                return {'status': 'unavailable', 'reason': r.get('message') or 'CSFloat did not answer.'}
            from csfloat_adapter import _extract_listings, _validate_listing
            rows = [v for v in (_validate_listing(x) for x in _extract_listings(r['data'])) if v is not None]
            res = {'status': 'ok', 'listings': rows, 'fetched_ts': int(_time.time()), 'cache_age_s': 0}
            _LISTINGS_CACHE[sig] = (_time.time(), res)
            for k in [k for k, v in _LISTINGS_CACHE.items() if _time.time() - v[0] > LISTINGS_CACHE_S]:
                _LISTINGS_CACHE.pop(k, None)
            return res

        done, res = flight.once('csfloat_listings:' + sig, go, cap_s)
        if not done:
            return {'status': 'unavailable',
                    'reason': f'CSFloat has not answered in {max(1, round(cap_s))} s. Try again in a minute.'}
        if res.get('ok') is False:              # flight turned an exception into a result
            return {'status': 'unavailable', 'reason': res.get('message') or 'CSFloat lookup failed.'}
        return res
    except Exception as e:
        _warn_once('csfloat_listings', e)
        return {'status': 'unavailable', 'reason': f'CSFloat lookup failed ({type(e).__name__}).'}


def floats(name, lo, hi):
    """30 Oct 2026, Market Search's Floats: one item's listings inside a
    float range on CSFloat, DMarket and Waxpeer (marketplaces/floats.py),
    prices in USD, and how the page draws each marketplace, Steam's and
    Skinport's too. -> {'found': {market: answer}, 'looks': {market: logo}};
    None while the Portfolio isn't loaded. Never raises."""
    if not loaded():
        return None
    try:
        from marketplaces import floats as _floats
        return {'found': _floats.find(name, lo, hi),
                'looks': _floats.looks(_floats.MARKETS + ('steam', 'skinport'))}
    except Exception as e:
        _warn_once('floats', e)
        return None


def float_deals_mark(name, rows):
    """1 Nov 2026: Floats' listings (prices in GBP) marked cheap for their float and kept for the
    item (marketplaces/float_deals.py), so its card and window say so too. Never raises."""
    if not loaded():
        return rows
    try:
        from marketplaces import float_deals
        float_deals.remember(name, float_deals.mark(rows))
    except Exception as e:
        print(f'[FLOATS] deals not kept: {type(e).__name__}', flush=True)
    return rows


def float_deals(names):
    """{name: {at, deals}} kept for these items; {} while not loaded. Never raises."""
    if not loaded() or not names:
        return {}
    try:
        from marketplaces import float_deals as _fd
        return _fd.deals(list(names))
    except Exception:
        return {}


def item_advice(name, rows, sales):
    """1 Nov 2026: Buy, Sell or Wait for one item (portfolio/advice.py) from every ticked marketplace's
    prices (all_prices' rows, in pounds) and Skinport's sales. None while not loaded. Never raises."""
    if not loaded():
        return None
    try:
        from portfolio import advice
        return advice.advise(name, rows, sales)
    except Exception as e:
        _warn_once('item_advice', e)
        return None


def steam_history_want(name):
    """1 Nov 2026: Steam's whole sales history wanted for an item opened (steam/prices.want_history).
    Never raises."""
    if not loaded():
        return {'state': 'held', 'why': 'The Portfolio is still starting.'}
    try:
        from steam import prices
        return prices.want_history(name)
    except Exception as e:
        _warn_once('steam_history_want', e)
        return {'state': 'held', 'why': f'It could not be asked for ({type(e).__name__}).'}


def usd_to_gbp():
    """The Portfolio's USD->GBP rate (core/fx, through the shared seam), or None."""
    r = fx_rates('USD')
    return (r or {}).get('GBP')


def market_names(words):
    """Phase 3: {name: [marketplace label]} for every item a ticked
    marketplace has a stored price for, whose name contains every word.
    {} while not loaded. Never raises."""
    if not loaded() or not words:
        return {}
    try:
        from core import db
        from marketplaces import markets
        sel = set(markets.selected_ids())
        like = ' AND '.join('market_hash_name LIKE ?' for _ in words)
        args = [f'%{w}%' for w in words]
        out = {}
        conn = db.connect()
        try:
            for table in ('price_daily', 'price_points'):
                for n, src in conn.execute(f'SELECT DISTINCT market_hash_name, source FROM {table} WHERE {like} '
                                           'LIMIT 5000', args):
                    if markets.SOURCE_MARKET.get(src, src) in sel:
                        lab = markets.label(src)
                        if lab not in out.setdefault(n, []):
                            out[n].append(lab)
        finally:
            conn.close()
        return out
    except Exception as e:
        _warn_once('market_names', e)
        return {}


def tracked_names():
    """Held + watched item names (portfolio/pricing.tracked_names). Never raises."""
    if not loaded():
        return set()
    try:
        from portfolio import pricing
        return pricing.tracked_names()
    except Exception as e:
        _warn_once('tracked_names', e)
        return set()


def markets_view():
    """/pf/api/markets' answer, for the tracker's own use. None while not
    loaded. Never raises."""
    if not loaded():
        return None
    try:
        from marketplaces import markets
        return markets.view()
    except Exception as e:
        _warn_once('markets_view', e)
        return None


def best_prices(names, sides, own_rows, confirmed=False):
    """Phase 4: {side: {name: rank()}} -- every ticked marketplace's price
    for each item, the tracker's own Steam/Skinport rows (own_rows, GBP) plus
    the Portfolio's other marketplaces (read once for every side), ranked by
    marketplaces/best.py. confirmed: dated by the read that last confirmed
    each price (Market Search). None while not loaded. Never raises."""
    if not loaded():
        return None
    try:
        from marketplaces import asking, best, markets
        store = best.rows_from_store(names, confirmed=confirmed)
        credit = markets.best_includes_credit()
        both = asking.attach({n: (own_rows.get(n) or []) + store.get(n, []) for n in names})
        return {sd: {n: best.rank(both[n], sd, credit) for n in names} for sd in sides}
    except Exception as e:
        _warn_once('best_prices', e)
        return None


def market_rows_all():
    """Market Search: {name: [row]} -- every ticked marketplace's Asking
    price for every item any of them prices, GBP (marketplaces/asking.rows;
    Steam and Skinport from the tracker's adapters). None while not loaded.
    Never raises."""
    if not loaded():
        return None
    try:
        from marketplaces import asking
        return asking.rows(None)
    except Exception as e:
        _warn_once('market_rows_all', e)
        return {}


def check_prices(names):
    """Market Search's Check prices now: the Portfolio's marketplaces that
    answer for many items a request (portfolio/item_reads.check_now).
    [] while not loaded. Never raises: a failure is one line saying so."""
    if not loaded():
        return []
    try:
        from portfolio import item_reads
        return item_reads.check_now(names)
    except Exception as e:
        _warn_once('check_prices', e)
        return [{'id': 'portfolio', 'label': 'Other marketplaces', 'requests': 0, 'ok': False,
                 'message': f'Could not ask the other marketplaces: {type(e).__name__}.'}]


def read_on_screen(names):
    """Market Search's cards on screen: DMarket (name-batched marketplaces)
    asked for those not confirmed in 5 minutes (portfolio/item_reads.on_screen).
    Call it off the request's thread. Never raises."""
    if not loaded():
        return []
    try:
        from portfolio import item_reads
        return item_reads.on_screen(names)
    except Exception as e:
        _warn_once('read_on_screen', e)
        return []


def pictures(names):
    """{name: what a page shows for its picture (steam/icons.shown), or None};
    one that can't be shown yet is copied here in the background. {} while
    not loaded. Never raises."""
    if not loaded():
        return {}
    try:
        from steam import icons
        return {n: u for n, u in icons.pictures(names).items() if u}
    except Exception as e:
        _warn_once('pictures', e)
        return {}


def remember_pictures(pairs):
    """Keep Steam's own pictures the tracker's reads carry ([(name, url)]),
    so every page can show them (steam/icons.remember). Never raises."""
    if not loaded():
        return 0
    try:
        from steam import icons
        return icons.remember((n, icons.steam_picture(u)) for n, u in pairs)
    except Exception as e:
        _warn_once('remember_pictures', e)
        return 0


def held_names():
    """Every item you hold, on any account (portfolio/pricing). Never raises."""
    if not loaded():
        return set()
    try:
        from portfolio import pricing
        return pricing._held_names()
    except Exception as e:
        _warn_once('held_names', e)
        return set()


def market_moves(names):
    """Phase 4: {name: [{market, change_pct, days}]} from the Portfolio's
    daily store (every ticked marketplace but Steam and Skinport). {} while
    not loaded. Never raises."""
    if not loaded():
        return {}
    try:
        from portfolio import price_history
        return price_history.moves(names)
    except Exception as e:
        _warn_once('market_moves', e)
        return {}


def market_fee(mid, default):
    """Settings' shared fee for a marketplace (percent), else `default`.
    Never raises."""
    if not loaded():
        return default
    try:
        from marketplaces import markets
        table = markets.fee_table()
        pct = table[mid] if mid in table else markets.fee(mid)['pct']
        return default if pct is None else float(pct)
    except Exception as e:
        _warn_once('market_fee', e)
        return default


def loaded():
    return _state['app'] is not None


# ── One shared limit (spec Q7) ────────────────────────────────────────────
# The tracker's own fetchers ask gate() before sending and call account()
# after, so its Steam / Skinport / Frankfurter traffic shares the Portfolio
# app's waits (persisted, Retry-After honoured), documented windows, learned
# hourly budget, fetch modes and request log. Both are no-ops until the app is
# loaded (the real server loads it at start; tests that never load it keep
# the tracker's old behaviour), and neither ever raises into a fetcher.

# the tracker's own Steam kinds (server._describe_steam_url) -> seam families
STEAM_FAMILIES = {'price': 'price', 'history': 'price_history', 'search': 'search',
                  'inventory': 'inventory', 'resolve': 'resolve', 'steam': 'other'}
_warned = set()


def _warn_once(what, e):
    if what not in _warned:
        _warned.add(what)
        print(f'[PF] shared limit: {what} failed ({type(e).__name__}: {e}); the tracker carries on '
              f'with its own guards', flush=True)


def gate(source, family, budgeted=True):
    """None = may send now; otherwise why nothing may be sent."""
    if _state['app'] is None:
        return None
    try:
        from core import http
        return http.admit(source, family, budgeted=budgeted)
    except Exception as e:
        _warn_once('gate', e)
        return None


def account(source, family, status, started, latency_ms=None, retry_after=None, soft_limited=False):
    """Log one request that went out and let the shared seam react to it."""
    if _state['app'] is None:
        return
    try:
        from core import http
        http.record(source, family, int(status or 0), started, latency_ms=latency_ms,
                    retry_after=retry_after, soft_limited=soft_limited)
    except Exception as e:
        _warn_once('account', e)


def fx_rates(base):
    """{base: 1.0, 'USD': r, 'GBP': r, 'EUR': r} from the Portfolio app's ONE
    exchange-rate fetcher (Frankfurter v2, ECB, at most once a base per 6 h,
    through the seam), or None when it has no rate (the caller falls back)."""
    if _state['app'] is None:
        return None
    try:
        from core import fx
        base = str(base or '').upper()
        fx.ensure([base], home='')
        out = {base: 1.0}
        for q in fx.FX_QUOTES:          # every currency the app can show
            if q != base:
                r = fx.rate(base, q)
                if r:
                    out[q] = r['rate']
                elif q in ('USD', 'GBP', 'EUR'):
                    return None         # the three the app relies on must be there
        return out
    except Exception as e:
        _warn_once('fx', e)
        return None


def fx_day_rates(base, to, from_day):
    """{day: rate} from the Portfolio's daily exchange rates (core/fx.day_rates).
    {} while not loaded. Never raises."""
    if not loaded():
        return {}
    try:
        from core import fx
        return fx.day_rates(base, to, from_day)
    except Exception as e:
        _warn_once('fx_day_rates', e)
        return {}


def share(skinport=None, steam_overview=None, inventory_read=None, inventory_push=None, resolve=None,
          own_price_rows=None, asking_sources=None):
    """The tracker's own copies, handed to the Portfolio app so a source is
    read once (spec Q15): Skinport's bulk data, the priceoverview cache, the
    public Inventory read both ways (Q11/Q16), the profile-link resolver, and
    its Steam/Skinport price rows for the Best total (so the total and the
    item panel rank the same prices)."""
    if _state['app'] is None:
        return
    from portfolio import pricing
    from steam import inventory as sinv, prices as sprices, routes as sroutes
    if skinport:
        pricing.SHARED['skinport'] = skinport
    if steam_overview:
        sprices.SHARED_OVERVIEW = steam_overview
    if inventory_read:
        sinv.SHARED_READ = inventory_read
    if inventory_push:
        sinv.SHARED_PUSH = inventory_push
    if resolve:
        sroutes.RESOLVE = resolve
    if own_price_rows:
        from marketplaces import best
        best.OWN_ROWS = own_price_rows
    from marketplaces import asking
    for mid, fn in (asking_sources or {}).items():
        asking.register(mid, fn)


def back_up_too(label, src, dest, prefix):
    """Phase 9: back `src` up with the Portfolio's backup (portfolio/core/
    backup.py: same day, same rotation, each copy checked), into `dest`
    as <prefix><stamp>.sqlite3. False while not loaded. Never raises."""
    if _state['app'] is None:
        return False
    try:
        from core import backup
        backup.add_database(label, src, dest, prefix)
        return True
    except Exception as e:
        _warn_once('backup', e)
        return False


SEE_BACKUPS = 'see Portfolio → Settings → Backups'


def storage():
    """Phase D (2026-10-13): the SD card and the backups, for Home's health line
    and headline. -> {diskFreeGb, diskTotalGb, diskLow (under 5 GB free),
    backupProblem: a sentence | None}, or None while not loaded. A failed copy
    comes before a failed check, then no copy for over STALE_DAYS; no copy yet (a
    new install's first hour) is not a problem. Never raises."""
    if not loaded():
        return None
    try:
        from core import backup
        d = backup.disk()
        sets = backup.sets()
        problem = None
        if any(s.get('error') for s in sets):
            problem = f'The last backup failed: {SEE_BACKUPS}'
        elif any(s['newest'] and s['check'] not in (None, 'ok') for s in sets):
            problem = f'The last backup failed its check: {SEE_BACKUPS}'
        elif any(s['newest'] and s['stale'] for s in sets):
            problem = f'No backup for over {backup.STALE_DAYS} days: {SEE_BACKUPS}'
        return {'diskFreeGb': round(d['free'] / backup.GB, 1), 'diskTotalGb': round(d['total'] / backup.GB, 1),
                'diskLow': d['low'], 'backupProblem': problem}
    except Exception as e:
        _warn_once('storage', e)
        return None


def digest_portfolio(since_ts, fixed=False):
    """The digest's portfolio section (spec Q5), from stored prices only (never
    sends). None when the Portfolio is not loaded; {'empty': ...} when it
    holds nothing.

    Phase U (2026-10-12): it is the Portfolio's own first screen
    (portfolio/summary.py): `value` is the worth after fees, and `change` is
    since your last look, as the Portfolio page and Home's card show it, so
    the three never disagree. Only a fixed window (?days=N, fixed=True)
    compares with the day of `since_ts` instead. Peeks: never records a look."""
    if _state['app'] is None:
        return None
    from portfolio import dashboard, price_history, summary
    s = summary.first_screen(since_day=price_history.day_of(since_ts) if fixed else None)
    if not s['coverage']['of']:
        return {'empty': 'No holdings yet: open Portfolio and read your inventory once.'}
    if not s['coverage']['valued']:
        return {'empty': 'Your holdings have no price yet: Portfolio → Update prices.'}
    ch = s['change'] or {}
    return {'value': s['worth'], 'afterFees': True, 'marketValue': s['market_value'], 'paid': s['paid'],
            'pl': s['profit'], 'plPct': s['profit_pct'], 'change': ch.get('amount'), 'changePct': ch.get('pct'),
            'sinceDay': ch.get('since_day'), 'currency': s['currency'], 'snapshots': len(s['line']['points']),
            'source': 'Best price' if s['source'] == dashboard.BEST else s['source_label'],
            'changeSource': s['line']['market']}


def apply_speed(settings):
    """Settings -> Request speed, the Portfolio half: the budget's ceiling and
    the fetch-mode override (the tracker's own pace is set by the server)."""
    if _state['app'] is None:
        return {'ok': False, 'why': 'the Portfolio app is not loaded'}
    try:
        from core import budget, fetch_mode
        budget.set_cap('steam', settings.get('budget_cap'))
        # Gentle / Normal / Custom: the budget stays LEARNED (80% of the fewest
        # requests in a refused hour, 14 days) under this ceiling. Fast is the
        # one deliberate override: its number is the hour's budget even when a
        # past refusal taught a lower one.
        budget.set_setting('steam', settings.get('budget_cap') if settings.get('preset') == 'fast' else '')
        r = fetch_mode.set_override(settings.get('mode') or '')
        return {'ok': bool(r.get('ok')), 'why': r.get('error')}
    except Exception as e:
        _warn_once('speed', e)
        return {'ok': False, 'why': f'{type(e).__name__}'}


def steam_status():
    """The shared Steam budget and fetch mode, for the Settings card."""
    if _state['app'] is None:
        return None
    try:
        from core import budget, fetch_mode
        return {'budget': budget.status('steam'), 'mode': fetch_mode.status()}
    except Exception as e:
        _warn_once('status', e)
        return None


def diag():
    """Settings -> Diagnostics, the Portfolio half: is it loaded, its background
    jobs (when each last ran), accounts and holdings. Local reads only."""
    if _state['app'] is None:
        return {'loaded': False, 'error': _state.get('error')}
    from core import clock, db, scheduler
    from steam import accounts, authfetch
    now = clock.now()
    jobs = []
    for name, every, _fn in scheduler.JOBS:
        last = float(db.get_setting(scheduler._key(name)) or 0)
        jobs.append({'name': name, 'every_min': round(every / 60), 'ago_min': round((now - last) / 60) if last else None})
    accts = accounts.list_accounts()
    conn = db.connect()
    try:
        held = conn.execute('SELECT COUNT(*) FROM holdings WHERE quantity>0').fetchone()[0]
    finally:
        conn.close()
    t = scheduler._thread['t']
    return {'loaded': True, 'running': bool(t and t.is_alive()), 'jobs': jobs, 'holdings': held,
            'accounts': len(accts), 'signed_in': sum(1 for a in accts if a['signed_in']),
            'signed_in_auto': authfetch.signed_in_auto()}


def _warm_up():
    """Right after a start, before the background jobs (SCHED_DELAY_S): the
    flags check and the markets strip are worked out now, in the background,
    so the first page doesn't wait for them (26 Oct 2026: ~13 s). Never raises.
    20 Nov 2026 (stage 6, owner: "yes"): one after another, the Portfolio and
    Home first. All four at once read the same price history off the SD card
    together: the first Portfolio took about 3 minutes live (54 s alone)."""
    import time
    t0 = time.monotonic()
    steps = []
    try:
        from portfolio import dashboard, flags, market_strip, moves_list, price_history, price_moves, summary
    except Exception as e:
        print(f'[PF] warm-up skipped: {type(e).__name__}: {e}', flush=True)
        return

    def step(label, *fns):
        # 20 Nov 2026 (stage 6): each step on its own. Live, a flag write that timed out on "database is
        # locked" (the rollup's one long transaction, since split) skipped Moves and the logos too.
        try:
            for fn in fns:
                fn()
            steps.append(f'{label} {time.monotonic() - t0:.0f} s')
        except Exception as e:
            steps.append(f'{label} failed at {time.monotonic() - t0:.0f} s ({type(e).__name__}: {e})')

    step('the rollup', price_history.rolled)       # 3 Nov 2026: the first rollup since the start, before any page
    step('the stored flags', lambda: flags.warm_up(rescan=False))   # pages read the flags stored before the restart
    v = {}
    step('Portfolio and Home', lambda: v.setdefault('v', dashboard.view_kept(None)),   # their view, then Home's line
         lambda: summary.first_screen(None, mark=False, view=v['v']))
    step('the flag scan', flags.warm_up)
    step('Moves', price_moves.moves)               # 5 Nov 2026: Home's moves card and the Moves tab (24 h)
    step('the logos', lambda: market_strip.holdings_view(None))
    step('the Moves list', lambda: moves_list.cards('first'))   # 22 Nov 2026: the Moves tab opens on First seen
    print(f"[PF] warm-up done: {', '.join(steps)}", flush=True)


def start_background(delay_s=None):
    """Boot now; start his scheduler after the delay (Q23)."""
    if load() is None:
        return False
    from core import scheduler
    try:                                 # 3 Nov 2026: an update or restart reads each account soon
        from steam import jobs as steam_jobs
        steam_jobs.on_start()
    except Exception as e:
        print(f'[PF] start-up read not asked: {type(e).__name__}: {e}', flush=True)
    wait = SCHED_DELAY_S if delay_s is None else delay_s
    t = threading.Timer(max(0, wait), scheduler.start)
    t.daemon = True
    t.start()
    _state['timer'] = t
    threading.Thread(target=_warm_up, daemon=True, name='pf.warm-up').start()
    print(f'[PF] Portfolio ready at /pf/ (data: {data_dir()}); background jobs start in {wait // 60} min',
          flush=True)
    return True


def handles(path):
    return path == PREFIX or path.startswith(PREFIX + '/')


def dispatch(method, raw_path, body, headers):
    """-> (status, {header: value}, body bytes) for a request under PREFIX."""
    if raw_path == PREFIX or raw_path.startswith(PREFIX + '?'):
        # Relative asset URLs need the trailing slash.
        return 301, {'Location': PREFIX + '/' + raw_path[len(PREFIX):]}, b''
    pf = load()
    if pf is None:
        msg = json.dumps({'ok': False, 'error': f'The Portfolio app could not start ({_state["error"]}).'})
        return 503, {'Content-Type': 'application/json; charset=utf-8'}, msg.encode('utf-8')
    return pf.dispatch(method, raw_path[len(PREFIX):] or '/', body, headers)
