#!/usr/bin/env python3
"""
csfloat_adapter.py — live valuation for YOUR OWN portfolio via the CSFloat API.

Scope: this adapter is used ONLY to price items in the Investments portfolio.
It is never used for market-wide trending, arbitrage, or general search.

Security: the API key is read ONLY from config.CSFLOAT_API_KEY (which comes from
the environment / a git-ignored .env). It is sent as the Authorization header and
is NEVER printed, logged, or included in any error message or cached payload.

Behaviour:
  • Picks the cheapest valid comparable listing for an exact market_hash_name.
  • Converts CSFloat's USD-cent prices to GBP via a cached FX rate.
  • Records source + timestamp on every price.
  • Hard guard: a £0.00 / missing price is returned as status "unavailable"
    with a reason — never as a real price.
  • Surfaces float / wear / paint-seed / stickers / inspect-link for skins and
    flags "manual pattern review required" where a special pattern or collector
    premium can't be priced automatically.
  • SQLite response cache, per-minute rate limiting, retries with exponential
    backoff on 429 / 5xx / timeouts.
"""
import os
import json
import time
import random
import threading
import urllib.parse
import urllib.request
import urllib.error
from collections import deque
from datetime import datetime, timezone

try:
    import config as _cfg
except Exception:
    _cfg = None

from paths import rooted
DB_PATH = rooted('cs2tracker.db')

API_BASE          = getattr(_cfg, 'CSFLOAT_API_BASE', 'https://csfloat.com/api/v1')
CACHE_TTL         = int(getattr(_cfg, 'CACHE_CSFLOAT_PRICE', 1800))
MAX_PER_MINUTE    = int(getattr(_cfg, 'CSFLOAT_MAX_PER_MINUTE', 30))
SAMPLE_LISTINGS   = int(getattr(_cfg, 'CSFLOAT_SAMPLE_LISTINGS', 10))
FX_TTL            = 6 * 3600  # cache USD->GBP for 6 hours
FX_URL            = 'https://api.frankfurter.app/latest?from=USD&to=GBP'
USER_AGENT        = 'cs2tracker-portfolio/1.0 (+local)'


def _api_key():
    """The CSFloat key: the encrypted key store first (the same entry the
    Portfolio app uses, set in Settings -> Keys), else config's env value.
    Read at call time, so a key saved while the app runs applies at once.
    Empty string if unset."""
    try:
        import keystore
        k = keystore.csfloat_key()
        if k:
            return k
    except Exception:
        pass
    return (getattr(_cfg, 'CSFLOAT_API_KEY', '') or '').strip()


def has_api_key():
    return bool(_api_key())


def _now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')


# ═══════════════════════════════════════════════════════
#  SQLite cache (own tables; created idempotently)
# ═══════════════════════════════════════════════════════
import sqlite3

_db_lock = threading.Lock()


def _conn():
    c = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA journal_mode=WAL')
    c.execute('PRAGMA busy_timeout=5000')
    c.execute('PRAGMA synchronous=NORMAL')    # the SD card: see server.get_db()
    c.execute('PRAGMA temp_store=MEMORY')
    c.execute('PRAGMA cache_size=-16000')
    return c


def ensure_tables():
    with _db_lock:
        c = _conn()
        c.execute('''CREATE TABLE IF NOT EXISTS inv_price_cache (
            key      TEXT PRIMARY KEY,
            data     TEXT NOT NULL,
            fetched  INTEGER NOT NULL,
            expires  INTEGER NOT NULL
        )''')
        c.commit()
        c.close()


def _cache_get(key, allow_stale=False):
    try:
        c = _conn()
        row = c.execute('SELECT data, expires FROM inv_price_cache WHERE key=?', (key,)).fetchone()
        c.close()
        if row and (allow_stale or time.time() < row['expires']):
            return json.loads(row['data'])
    except Exception:
        pass
    return None


def _cache_set(key, data, ttl):
    try:
        with _db_lock:
            c = _conn()
            now = int(time.time())
            c.execute('INSERT OR REPLACE INTO inv_price_cache VALUES (?,?,?,?)',
                      (key, json.dumps(data), now, now + int(ttl)))
            c.commit()
            c.close()
    except Exception:
        pass


# ═══════════════════════════════════════════════════════
#  Rate limiter + HTTP with retries/backoff
# ═══════════════════════════════════════════════════════
class _RateLimiter:
    def __init__(self, per_minute):
        self.per_minute = max(1, per_minute)
        self.times = deque()
        self.lock = threading.Lock()

    def acquire(self, max_wait=None):
        """Reserve the next slot under the lock, then sleep outside it
        (2026-10-14: sleeping inside held every other caller too). False when
        the slot is further away than max_wait (nothing reserved)."""
        with self.lock:
            now = time.time()
            while self.times and now - self.times[0] > 60:
                self.times.popleft()
            at = now
            if len(self.times) >= self.per_minute:
                at = self.times[len(self.times) - self.per_minute] + 60.05
            if max_wait is not None and at - now > max_wait:
                return False
            self.times.append(at)
        if at > now:
            time.sleep(at - now)
        return True


RATE = _RateLimiter(MAX_PER_MINUTE)


def _http_get_json(url, headers, timeout=20):
    """Real network call. Raises urllib.error.HTTPError / URLError on failure.
    NOTE: `headers` may contain the Authorization key — it is never logged."""
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        return json.loads(raw.decode('utf-8'))


def _capped(seconds, deadline):
    return seconds if deadline is None else max(0.0, min(seconds, deadline - time.time() - 2))


def _get_json_retry(url, headers, timeout=20, retries=3, deadline=None):
    """Rate-limited GET with exponential backoff on 429/5xx/timeouts.
    Returns parsed JSON or raises the last error. Never logs headers/keys.
    `deadline` (time.time(), 2026-10-14): never wait, send or retry past it."""
    delay = 1.0
    last = None
    for attempt in range(retries + 1):
        if deadline is not None:
            left = deadline - time.time()
            if left < 2 or not RATE.acquire(max_wait=left - 2):
                raise last or TimeoutError('out of time')
            timeout = max(2, min(timeout, deadline - time.time()))
        else:
            RATE.acquire()
        try:
            # Call through the module global so tests can monkeypatch it.
            return _http_get_json(url, headers, timeout)
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                ra = None
                try:
                    ra = e.headers.get('Retry-After')
                except Exception:
                    ra = None
                wait = float(ra) if (ra and str(ra).replace('.', '', 1).isdigit()) else delay
                time.sleep(_capped(min(wait, 30) + random.uniform(0, 0.3), deadline))
                delay *= 2
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
            if attempt < retries:
                time.sleep(_capped(delay + random.uniform(0, 0.3), deadline))
                delay *= 2
                continue
            raise
    if last:
        raise last


# ═══════════════════════════════════════════════════════
#  FX  (USD -> GBP)  — cached; last-good persisted
# ═══════════════════════════════════════════════════════
def get_usd_to_gbp():
    """Return (rate, source_str) or (None, reason). Uses cache, then live, then
    the last-good cached value if the live fetch fails."""
    cached = _cache_get('__fx_usd_gbp__')
    if cached and cached.get('rate'):
        return cached['rate'], cached.get('source', 'cached FX')
    try:
        data = _get_json_retry(FX_URL, {'User-Agent': USER_AGENT}, timeout=15, retries=2)
        rate = (data.get('rates') or {}).get('GBP')
        if rate and rate > 0:
            payload = {'rate': rate, 'source': 'frankfurter.app', 'ts': _now_iso()}
            _cache_set('__fx_usd_gbp__', payload, FX_TTL)
            return rate, 'frankfurter.app'
    except Exception:
        pass
    stale = _cache_get('__fx_usd_gbp__', allow_stale=True)
    if stale and stale.get('rate'):
        return stale['rate'], 'last-known FX'
    return None, 'FX rate unavailable'


# ═══════════════════════════════════════════════════════
#  Price selection
# ═══════════════════════════════════════════════════════
def _extract_listings(data):
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ('data', 'listings', 'results'):
            if isinstance(data.get(k), list):
                return data[k]
    return []


def _norm(s):
    return ' '.join((s or '').split()).strip().lower()


def unavailable(market_hash_name, reason):
    return {
        'status': 'unavailable',
        'market_hash_name': market_hash_name,
        'price_gbp': None,
        'price_usd': None,
        'currency': 'GBP',
        'source': 'CSFloat',
        'fetched': _now_iso(),
        'reason': reason,
    }


def _build_price(market_hash_name, listing, rate, fx_src, manual_review):
    price_cents = listing.get('price')
    try:
        price_usd = float(price_cents) / 100.0
    except Exception:
        price_usd = 0.0
    # Hard guard: never present 0.00 (or negative) as a real price.
    if not price_usd or price_usd <= 0:
        return unavailable(market_hash_name, 'CSFloat listing had no valid price (£0.00 not shown)')
    if not rate:
        return unavailable(market_hash_name, 'USD->GBP FX rate unavailable; cannot value in GBP')
    price_gbp = round(price_usd * rate, 2)
    if price_gbp <= 0:
        return unavailable(market_hash_name, 'Converted price rounded to £0.00 — not shown')
    item = listing.get('item') or {}
    stickers = item.get('stickers') or []
    sticker_names = [s.get('name') for s in stickers if isinstance(s, dict) and s.get('name')]
    out = {
        'status': 'ok',
        'market_hash_name': market_hash_name,
        'price_gbp': price_gbp,
        'price_usd': round(price_usd, 2),
        'currency': 'GBP',
        'source': 'CSFloat (cheapest buy-now)',
        'fx': f'USD->GBP @ {round(rate, 4)} ({fx_src})',
        'fetched': _now_iso(),
        'reason': None,
        'listing_count': None,
        'float_value': item.get('float_value'),
        'wear_name': item.get('wear_name'),
        'paint_seed': item.get('paint_seed'),
        'paint_index': item.get('paint_index'),
        'inspect_link': item.get('inspect_link'),
        'stickers': sticker_names or None,
        'is_stattrak': item.get('is_stattrak'),
        'is_souvenir': item.get('is_souvenir'),
    }
    if manual_review:
        out['ref_note'] = 'Reference price — manual pattern review required (special pattern / collector premium)'
    return out


def price_for(market_hash_name, manual_review=False, use_cache=True, force=False):
    """Return a price dict for one item. Never raises; failures come back as
    status='unavailable' with a reason. £0.00 is never shown as a real price.

    force=True skips the cache READ (so a single-item refresh always fetches a
    live price) but still WRITES the fresh result back to the cache, so later
    views see the updated value. Rate limiting / backoff still apply."""
    name = (market_hash_name or '').strip()
    if not name:
        return unavailable(name, 'Empty item name')
    if not has_api_key():
        return unavailable(name, 'No CSFloat API key set (add CSFLOAT_API_KEY to .env)')

    cache_key = 'csf::' + name
    if use_cache and not force:
        cached = _cache_get(cache_key)
        if cached:
            return cached

    rate, fx_src = get_usd_to_gbp()

    url = API_BASE.rstrip('/') + '/listings?' + urllib.parse.urlencode({
        'limit': SAMPLE_LISTINGS,
        'sort_by': 'lowest_price',
        'type': 'buy_now',
        'market_hash_name': name,
    })
    headers = {'Authorization': _api_key(), 'User-Agent': USER_AGENT, 'Accept': 'application/json'}

    try:
        data = _get_json_retry(url, headers, timeout=12, retries=3, deadline=time.time() + 20)
    except urllib.error.HTTPError as e:
        code = getattr(e, 'code', '?')
        if code in (401, 403):
            return unavailable(name, f'CSFloat auth failed (HTTP {code}) — check API key')
        return unavailable(name, f'CSFloat request failed (HTTP {code})')
    except Exception as e:
        # Never include headers/keys — only the exception type.
        return unavailable(name, f'CSFloat request error ({type(e).__name__})')

    # Unavailable results are cached briefly so the accurate reason is shown
    # (and we don't hammer CSFloat), but re-checked far sooner than live prices.
    short_ttl = min(CACHE_TTL, 600)

    listings = _extract_listings(data)
    if not listings:
        res = unavailable(name, 'No CSFloat listings found for this exact item')
        if use_cache:
            _cache_set(cache_key, res, short_ttl)
        return res

    target = _norm(name)
    chosen = None
    for lst in listings:  # already sorted lowest-price first
        item = lst.get('item') or {}
        mhn = _norm(item.get('market_hash_name'))
        if mhn and mhn == target:
            price_cents = lst.get('price')
            if price_cents and float(price_cents) > 0:
                chosen = lst
                break
    if chosen is None:
        # Exact name not matched among listings → don't price a generic item.
        res = unavailable(name, 'No exact-name CSFloat listing with a valid price')
        if use_cache:
            _cache_set(cache_key, res, short_ttl)
        return res

    result = _build_price(name, chosen, rate, fx_src, manual_review)
    result['listing_count'] = len(listings)
    if use_cache:
        _cache_set(cache_key, result, CACHE_TTL if result.get('status') == 'ok' else short_ttl)
    return result


def cached_price(name):
    """Return the last cached price for an item WITHOUT making a network call.
    Read-only endpoints use this so viewing the portfolio never triggers a
    fetch. Items not yet valued come back as 'unavailable' with a clear reason."""
    name = (name or '').strip()
    if not name:
        return unavailable(name, 'Empty item name')
    cached = _cache_get('csf::' + name, allow_stale=True)
    if cached:
        return cached
    if not has_api_key():
        return unavailable(name, 'No CSFloat API key set (add CSFLOAT_API_KEY to .env)')
    return unavailable(name, 'Not valued yet — click Refresh to fetch a live price')


def price_many(items, progress=None):
    """Value a list of items (each {'match_name','manual_review'}), highest value
    first is the caller's concern. Returns {match_name: price_dict}. Uses cache +
    rate limiting; safe to call for the whole portfolio."""
    ensure_tables()
    out = {}
    total = len(items)
    for i, it in enumerate(items):
        nm = it.get('match_name') or it.get('name')
        if nm in out:
            continue
        out[nm] = price_for(nm, manual_review=bool(it.get('manual_review')))
        if progress:
            try:
                progress(i + 1, total, nm)
            except Exception:
                pass
    return out


# ═══════════════════════════════════════════════════════
#  FLOAT-BAND LISTING FETCH  (float-aware valuation feature)
#  Same documented /listings endpoint, same key handling, same rate limiter —
#  just adds min_float/max_float and caches by full request signature so an
#  identical query is never re-fetched per row.
# ═══════════════════════════════════════════════════════
def _validate_listing(lst):
    """Typed validation of one raw CSFloat listing. Returns a slim dict or
    None for malformed entries (missing item/name/price)."""
    if not isinstance(lst, dict):
        return None
    item = lst.get('item')
    if not isinstance(item, dict):
        return None
    mhn = item.get('market_hash_name')
    if not mhn or not isinstance(mhn, str):
        return None
    try:
        price = int(lst.get('price'))
    except (TypeError, ValueError):
        return None
    fv = item.get('float_value')
    if fv is not None:
        try:
            fv = float(fv)
        except (TypeError, ValueError):
            fv = None
    return {
        'price': price,
        'item': {
            'market_hash_name': mhn,
            'float_value': fv,
            'paint_seed': item.get('paint_seed'),
            'paint_index': item.get('paint_index'),
            'wear_name': item.get('wear_name'),
        },
        'created_at': lst.get('created_at'),
        'state': lst.get('state'),
    }


def fetch_listings(market_hash_name, min_float=None, max_float=None,
                   limit=None, use_cache=True, cache_ttl=None):
    """Fetch buy-now listings for an exact market_hash_name, optionally within
    a float window. Returns:
      {'status':'ok','listings':[...],'fetched_ts':int,'cache_age_s':int,
       'request': {...request signature, no key...}}
    or {'status':'unavailable','reason':...}. Never raises, never logs the key."""
    name = (market_hash_name or '').strip()
    if not name:
        return {'status': 'unavailable', 'reason': 'Empty item name'}
    if not has_api_key():
        return {'status': 'unavailable',
                'reason': 'No CSFloat API key set (add CSFLOAT_API_KEY to .env)'}

    limit = int(limit or max(SAMPLE_LISTINGS, 20))
    params = {'limit': limit, 'sort_by': 'lowest_price', 'type': 'buy_now',
              'market_hash_name': name}
    if min_float is not None:
        params['min_float'] = round(float(min_float), 6)
    if max_float is not None:
        params['max_float'] = round(float(max_float), 6)
    # Request signature = cache key. The Authorization header is NOT part of
    # the signature and never stored.
    sig = 'csfl::' + json.dumps(params, sort_keys=True)

    ttl = int(cache_ttl if cache_ttl is not None
              else 60 * int(getattr(getattr(_cfg, 'SETTINGS', None),
                                    'valuation_max_cache_minutes', 15) or 15))
    if use_cache:
        cached = _cache_get(sig)
        if cached:
            cached['cache_age_s'] = max(0, int(time.time()) - int(cached.get('fetched_ts') or 0))
            return cached

    url = API_BASE.rstrip('/') + '/listings?' + urllib.parse.urlencode(params)
    headers = {'Authorization': _api_key(), 'User-Agent': USER_AGENT,
               'Accept': 'application/json'}
    try:
        data = _get_json_retry(url, headers, timeout=20, retries=3)
    except urllib.error.HTTPError as e:
        code = getattr(e, 'code', '?')
        if code in (401, 403):
            return {'status': 'unavailable', 'reason': f'CSFloat auth failed (HTTP {code})'}
        return {'status': 'unavailable', 'reason': f'CSFloat request failed (HTTP {code})'}
    except Exception as e:
        return {'status': 'unavailable', 'reason': f'CSFloat request error ({type(e).__name__})'}

    raw = _extract_listings(data)
    listings = []
    for lst in raw:
        v = _validate_listing(lst)
        if v is not None:
            listings.append(v)
    result = {
        'status': 'ok',
        'listings': listings,
        'fetched_ts': int(time.time()),
        'cache_age_s': 0,
        'request': {'endpoint': '/listings', 'params': params, 'api_version': 'v1'},
    }
    if use_cache:
        _cache_set(sig, result, ttl if listings else min(ttl, 300))
    return result


# Ensure the cache table exists on import so standalone use "just works".
try:
    ensure_tables()
except Exception:
    pass
