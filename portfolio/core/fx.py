"""core/fx.py -- exchange rates from Frankfurter (no key), stored in the DB.

VENDORED from Track2 market/fx.py @ 977c688 (see VENDORED.md). Kept as in
Track2: Frankfurter v2 (`GET /v2/rates?base=..&quotes=..&expand=providers`,
a JSON list of {date, base, quote, rate, providers}), ONE request a base for
USD, GBP and EUR, `ecb_or_blend()` (ECB's own entry where ECB publishes the
pair, else the blend named by its providers), `_read_v2()`, FX_BASES (an
unpublished base gets no request), the 6 h lifetime and the stale fallback
(a failed fetch keeps the last stored rate rather than nothing).

Changed for this app:
  * Sent through core/http.py as source 'frankfurter', family 'rates': its
    own wait (core/backoff.py, Retry-After honoured when sent) and its own hourly budget (HOURLY_BUDGET,
    core/budget.py), counted in the request log and the Fetch status panel.
  * Rates live in the `fx_rates` table (migration 12), one row per (base,
    quote) with ECB's day (`rate_date`) and when it was fetched, instead of
    Track2's cache keys.
  * rate() says whether the rate is STALE (its day is more than STALE_DAYS
    old; ECB publishes on working days only): a stale rate is still used and
    shown with its date, and portfolio/flags.py flags what it converted.
    No stored rate = None: nothing is converted and nothing is guessed.
  * ensure() and backfill() (2026-10-08: each day's rate for the charts,
    one range request, then a short one a day) are the only functions that
    send; the rest only read the DB.

Facts re-read on 2026-10-01 at https://frankfurter.dev/ ("Requests are
rate-limited to prevent abuse, but there are no monthly or daily caps";
errors are {status, message}; ECB data at /v2/providers/ecb/rates) and its
OpenAPI description https://api.frankfurter.dev/v2/openapi.json (API 2.1.1:
providers items {key, date, rate, excluded?}).
"""
import urllib.parse
from datetime import datetime, timedelta, timezone

from core import clock, db, fetch_status, http

SOURCE, FAMILY = 'frankfurter', 'rates'
_ONE_DAY = timedelta(days=1)
FX_TTL = 6 * 3600
FX_SOURCE = 'ECB'
FX_URL = 'https://api.frankfurter.dev/v2/rates'
from core.currencies import CURRENCIES  # noqa: E402
FX_QUOTES = tuple(CURRENCIES)          # every currency the app can show (core/currencies.py)
STALE_DAYS = 4                      # a weekend plus a bank holiday
HOURLY_BUDGET = 12                  # one request a base; a few bases a day at most
DOCS = 'https://frankfurter.dev/'
FX_BASES = frozenset((
    'AED', 'AFN', 'ALL', 'AMD', 'ANG', 'AOA', 'ARS', 'AUD', 'AWG', 'AZN', 'BAM',
    'BBD', 'BDT', 'BHD', 'BIF', 'BMD', 'BND', 'BOB', 'BRL', 'BSD', 'BTN', 'BWP',
    'BYN', 'BZD', 'CAD', 'CDF', 'CHF', 'CLP', 'CMD', 'CNH', 'CNY', 'COP', 'CRC',
    'CUP', 'CVE', 'CZK', 'DJF', 'DKK', 'DOP', 'DZD', 'EGP', 'ERN', 'ETB', 'EUR',
    'FJD', 'FKP', 'GBP', 'GEL', 'GGP', 'GHS', 'GIP', 'GMD', 'GNF', 'GTQ', 'GYD',
    'HKD', 'HNL', 'HTG', 'HUF', 'IDR', 'ILS', 'IMP', 'INR', 'IQD', 'IRR', 'ISK',
    'JEP', 'JMD', 'JOD', 'JPY', 'KES', 'KGS', 'KHR', 'KMF', 'KPW', 'KRW', 'KWD',
    'KYD', 'KZT', 'LAK', 'LBP', 'LKR', 'LRD', 'LSL', 'LYD', 'MAD', 'MDL', 'MGA',
    'MKD', 'MMK', 'MNT', 'MOP', 'MRO', 'MRU', 'MUR', 'MVR', 'MWK', 'MXN', 'MYR',
    'MZN', 'NAD', 'NGN', 'NIO', 'NOK', 'NPR', 'NZD', 'OMR', 'PAB', 'PEN', 'PGK',
    'PHP', 'PKR', 'PLN', 'PYG', 'QAR', 'RON', 'RSD', 'RUB', 'RWF', 'SAR', 'SBD',
    'SCR', 'SDG', 'SEK', 'SGD', 'SHP', 'SLE', 'SOS', 'SRD', 'SSP', 'STN', 'SVC',
    'SYP', 'SZL', 'THB', 'TJS', 'TMT', 'TND', 'TOP', 'TRY', 'TTD', 'TWD', 'TZS',
    'UAH', 'UGX', 'USD', 'UYU', 'UZS', 'VES', 'VND', 'VUV', 'WST', 'XAF', 'XAG',
    'XAU', 'XCD', 'XCG', 'XDR', 'XOF', 'XPD', 'XPF', 'XPT', 'YER', 'ZAR', 'ZMW',
    'ZWG',
))

fetch_status.register_source(SOURCE, FAMILY, 'Exchange rates (Frankfurter)')


def _positive(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0


def ecb_or_blend(record):
    """(rate, source, date) for one v2 record fetched with expand=providers.
    Verbatim from Track2."""
    used = [p for p in (record.get('providers') or []) if isinstance(p, dict) and not p.get('excluded')]
    for p in used:
        if p.get('key') == FX_SOURCE and _positive(p.get('rate')):
            return p['rate'], FX_SOURCE, p.get('date') or record.get('date')
    if not used:
        return record.get('rate'), 'peg', record.get('date')
    if len(used) == 1:
        return record.get('rate'), used[0].get('key'), used[0].get('date') or record.get('date')
    return record.get('rate'), f'blend of {len(used)} sources', record.get('date')


def _read_v2(base, data):
    """{quote: {'rate', 'source', 'date'}} from a /v2/rates reply. Verbatim from Track2."""
    if not isinstance(data, list):
        return {}
    got = {}
    for record in data:
        if not isinstance(record, dict) or record.get('base') != base:
            continue
        quote = record.get('quote')
        if quote == base or quote not in FX_QUOTES:
            continue
        rate, source, date = ecb_or_blend(record)
        if _positive(rate):
            got[quote] = {'rate': rate, 'source': source, 'date': date}
    return got


QUOTES_KEY = 'fx.%s.quotes'          # the currency list the last fetch asked for


def _fetched_at(conn, base):
    """When this base's rates were last stored -- None when the app's currency
    list has changed since (core/currencies.py grew), so the next ensure() asks
    once for the new list instead of waiting out the 6 h. A currency
    Frankfurter itself leaves out does not make it ask again."""
    asked = db.get_setting(QUOTES_KEY % base)
    if asked is not None and asked != ','.join(FX_QUOTES):
        return None
    if asked is None:                  # stored before the list was recorded: still the three?
        have = {q for (q,) in conn.execute('SELECT quote FROM fx_rates WHERE base=?', (base,))}
        if have and not ({q for q in FX_QUOTES if q != base} <= have):
            return None
    r = conn.execute('SELECT MAX(fetched_at) FROM fx_rates WHERE base=?', (base,)).fetchone()
    return r[0] if r else None


def ensure(bases, home='GBP'):
    """Fetch each base's rates unless stored in the last 6 h. The only
    function here that sends. -> {base: 'home' | 'unsupported' | 'stored' |
    'fetched' | 'held' | 'failed'}"""
    out = {}
    now = int(clock.now())
    for base in sorted({str(b or '').upper() if str(b or '').isalpha() else str(b or '') for b in bases}):
        if base == home:
            out[base] = 'home'
            continue
        if base not in FX_BASES:
            out[base] = 'unsupported'
            continue
        conn = db.connect()
        try:
            last = _fetched_at(conn, base)
        finally:
            conn.close()
        if last and now - last < FX_TTL:
            out[base] = 'stored'
            continue
        q = urllib.parse.urlencode({'base': base, 'quotes': ','.join(FX_QUOTES), 'expand': 'providers'}, safe=',')
        r = http.request(SOURCE, FAMILY, 'GET', f'{FX_URL}?{q}', headers={'Accept': 'application/json'}, timeout=15)
        if r.status == http.SKIPPED:
            out[base] = 'held'
            continue
        got = _read_v2(base, r.json()) if r.ok else {}
        if not got:
            if r.ok:
                fetch_status.note_error(SOURCE, FAMILY, 'http_error', r.status)
            out[base] = 'failed'
            continue
        conn = db.connect()
        try:
            with conn:
                conn.executemany('INSERT INTO fx_rates (base, quote, rate, source, rate_date, fetched_at) '
                                 'VALUES (?,?,?,?,?,?) ON CONFLICT(base, quote) DO UPDATE SET rate=excluded.rate, '
                                 'source=excluded.source, rate_date=excluded.rate_date, fetched_at=excluded.fetched_at',
                                 [(base, q_, g['rate'], g['source'], g['date'], now) for q_, g in got.items()])
                # v1.1: the same rates kept under their own day (no extra request)
                conn.executemany('INSERT INTO fx_daily (base, quote, day, rate, source, fetched_at) VALUES (?,?,?,?,?,?) '
                                 'ON CONFLICT(base, quote, day) DO UPDATE SET rate=excluded.rate, '
                                 'source=excluded.source, fetched_at=excluded.fetched_at',
                                 [(base, q_, g['date'], g['rate'], g['source'], now) for q_, g in got.items()
                                  if g.get('date')])
        finally:
            conn.close()
        db.set_setting(QUOTES_KEY % base, ','.join(FX_QUOTES))
        out[base] = 'fetched'
    return out


def _age_days(date, now):
    """Days from the rate's day (taken at noon UTC) to `now`."""
    try:
        t = datetime.strptime(date, '%Y-%m-%d').replace(hour=12, tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None
    return (now - t) / 86400.0


def rate(base, to='GBP'):
    """{rate, source, date, fetched_at, stale, stale_reason} to convert one
    `base` into `to`, from the DB only; None when no rate is stored."""
    base, to = str(base or '').upper(), str(to or '').upper()
    if base == to:
        return {'rate': 1.0, 'source': None, 'date': None, 'fetched_at': None, 'stale': False, 'stale_reason': None}
    conn = db.connect()
    try:
        r = conn.execute('SELECT * FROM fx_rates WHERE base=? AND quote=?', (base, to)).fetchone()
    finally:
        conn.close()
    if not r:
        return None
    age = _age_days(r['rate_date'], clock.now())
    stale = age is None or age > STALE_DAYS
    reason = None
    if stale:
        reason = (f"The {base}→{to} rate is from {r['rate_date'] or 'an unknown day'}"
                  f"{f', {int(age)} days old' if age is not None else ''}: Frankfurter couldn't be asked for a newer one.")
    return {'rate': r['rate'], 'source': r['source'], 'date': r['rate_date'], 'fetched_at': r['fetched_at'],
            'stale': stale, 'stale_reason': reason}


def rate_on(base, to, day):
    """{rate, source, date} for converting on `day` (YYYY-MM-DD): that day's
    stored rate, else the latest stored day before it within STALE_DAYS (ECB
    publishes on working days only); None otherwise (the caller falls back
    to today's rate and says so). DB only, never sends."""
    base, to = str(base or '').upper(), str(to or '').upper()
    if base == to:
        return {'rate': 1.0, 'source': None, 'date': day}
    conn = db.connect()
    try:
        r = conn.execute('SELECT day, rate, source FROM fx_daily WHERE base=? AND quote=? AND day<=? '
                         'ORDER BY day DESC LIMIT 1', (base, to, day)).fetchone()
    finally:
        conn.close()
    if not r:
        return None
    try:
        gap = (datetime.strptime(day, '%Y-%m-%d') - datetime.strptime(r['day'], '%Y-%m-%d')).days
    except ValueError:
        return None
    if gap > STALE_DAYS:
        return None
    return {'rate': r['rate'], 'source': r['source'], 'date': r['day']}


HISTORY_KEY = 'fx.%s.history'        # "from..to": the days fx_daily holds for this base, as one range
HISTORY_DAYS = 400                   # the History tab's year, and a little more


def _read_range(base, data):
    """[(quote, day, rate, source)] from a /v2/rates?from=..&to=.. reply."""
    out = []
    for record in data if isinstance(data, list) else []:
        if not isinstance(record, dict) or record.get('base') != base:
            continue
        quote = record.get('quote')
        if quote == base or quote not in FX_QUOTES:
            continue
        rate_, source, _ = ecb_or_blend(record)
        if _positive(rate_) and record.get('date'):
            out.append((quote, record['date'], rate_, source))
    return out


def backfill(base='GBP', days=HISTORY_DAYS, today=None):
    """Keep fx_daily filled with every working day's rate for `base` over the
    last `days`, so a chart converts each day at that day's rate. Asks only
    for the days not stored yet: once for the whole range, then one short
    request a day. The second function here that sends.
    -> 'stored' | 'fetched' | 'held' | 'failed' | 'unsupported'"""
    base = str(base or '').upper()
    if base not in FX_BASES:
        return 'unsupported'
    today = today or datetime.fromtimestamp(clock.now(), timezone.utc).strftime('%Y-%m-%d')
    want_from = datetime.fromtimestamp(clock.now() - days * 86400, timezone.utc).strftime('%Y-%m-%d')
    have = (db.get_setting(HISTORY_KEY % base) or '').split('..')
    have_from, have_to = (have[0], have[1]) if len(have) == 2 else (None, None)
    if have_from and have_from <= want_from and have_to >= today:
        return 'stored'
    start = want_from if not have_from or have_from > want_from else have_to
    q = urllib.parse.urlencode({'base': base, 'quotes': ','.join(FX_QUOTES), 'expand': 'providers',
                                'from': start, 'to': today}, safe=',')
    r = http.request(SOURCE, FAMILY, 'GET', f'{FX_URL}?{q}', headers={'Accept': 'application/json'}, timeout=30)
    if r.status == http.SKIPPED:
        return 'held'
    got = _read_range(base, r.json()) if r.ok else []
    if not got:
        return 'failed'
    now = int(clock.now())
    conn = db.connect()
    try:
        with conn:
            conn.executemany('INSERT INTO fx_daily (base, quote, day, rate, source, fetched_at) VALUES (?,?,?,?,?,?) '
                             'ON CONFLICT(base, quote, day) DO UPDATE SET rate=excluded.rate, '
                             'source=excluded.source, fetched_at=excluded.fetched_at',
                             [(base, q_, d, rt, src, now) for q_, d, rt, src in got])
    finally:
        conn.close()
    db.set_setting(HISTORY_KEY % base, f'{min(start, have_from or start)}..{today}')
    return 'fetched'


def day_rates(base, to, from_day):
    """{day: rate} converting `base` into `to` for every day from `from_day`
    to today: each day's stored rate, else the last one before it within
    STALE_DAYS (weekends, holidays); a day with neither is left out (the
    caller uses today's rate and says so). One read, DB only."""
    base, to = str(base or '').upper(), str(to or '').upper()
    if base == to:
        return {}
    conn = db.connect()
    try:
        rows = conn.execute('SELECT day, rate FROM fx_daily WHERE base=? AND quote=? AND day>=? ORDER BY day',
                            (base, to, _day_minus(from_day, STALE_DAYS))).fetchall()
    finally:
        conn.close()
    out, i, last = {}, 0, None
    d = datetime.strptime(from_day, '%Y-%m-%d').replace(tzinfo=timezone.utc)
    end = datetime.fromtimestamp(clock.now(), timezone.utc)
    while d <= end:
        day = d.strftime('%Y-%m-%d')
        while i < len(rows) and rows[i]['day'] <= day:
            last = rows[i]
            i += 1
        if last and (d - datetime.strptime(last['day'], '%Y-%m-%d').replace(tzinfo=timezone.utc)).days <= STALE_DAYS:
            out[day] = last['rate']
        d += _ONE_DAY
    return out


def _day_minus(day, n):
    return (datetime.strptime(day, '%Y-%m-%d') - n * _ONE_DAY).strftime('%Y-%m-%d')


def cross_rates():
    """{'USD': 1.0, 'GBP': x, 'EUR': y} from the stored USD rates (what
    marketplaces/fees.skinport_high_value_over() needs), or None."""
    g, e = rate('USD', 'GBP'), rate('USD', 'EUR')
    if not g or not e:
        return None
    return {'USD': 1.0, 'GBP': g['rate'], 'EUR': e['rate']}


def label(r, base, to='GBP'):
    """'$1 = £0.7460 (ECB, 2026-09-18)' for showing beside a converted figure."""
    if not r:
        return None
    sign = {'GBP': '£', 'USD': '$', 'EUR': '€'}
    one = f"{sign.get(base, '')}1" if base in sign else f'1 {base}'
    val = f"{sign.get(to, '')}{r['rate']:.4f}" if to in sign else f"{r['rate']:.4f} {to}"
    return f"{one} = {val} ({r['source'] or 'Frankfurter'}, {r['date'] or 'date unknown'})"


def public():
    """Every stored rate, for the page."""
    conn = db.connect()
    try:
        rows = conn.execute('SELECT base, quote FROM fx_rates ORDER BY base, quote').fetchall()
    finally:
        conn.close()
    return [{'base': b, 'quote': q, **rate(b, q)} for b, q in rows]

