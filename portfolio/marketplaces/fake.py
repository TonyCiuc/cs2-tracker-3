"""marketplaces/fake.py -- a fake Skinport answering from tests/fixtures/skinport,
a fake DMarket from tests/fixtures/dmarket, a fake Waxpeer from
tests/fixtures/waxpeer and a fake Frankfurter (made-up exchange rates), for the tests and for
TRACK2P_FAKE_STEAM=1 (this PC never calls a marketplace).
The real API sends Brotli; the fake sends plain JSON and says so by sending
no Content-Encoding, so it works without the brotli package."""
import datetime
import json
import os
import urllib.parse

FIXTURES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tests', 'fixtures', 'skinport')
HOST = 'api.skinport.com'


def _load(name):
    with open(os.path.join(FIXTURES, name), 'rb') as f:
        return f.read()


# v1.2 release: in the offline demo the fixture trades name copies the demo
# inventory holds (steam/fake.py), so bought-on tags, "Sold on a marketplace"
# and cost proposals show; the tests (demo off) keep the fixture ids.
DEMO_ASSETS = {'1': '40000000001', '4': '40000000002', '2001': '40000000004', '2003': '40000000005',
               '2002': '40000000006', '9999': '40000000020'}


def _demo_ids(rows, field):
    for r in rows:
        if str(r.get(field)) in DEMO_ASSETS:
            r[field] = DEMO_ASSETS[str(r[field])]


def _demo_same_day():
    """v1.2.1, offline demo only: two of today's purchases under asset ids no
    copy has (as without a Steam Web API key), so Settings shows "suggested
    match: same item, same day" (one plain, one with two copies: ambiguous)."""
    from core import clock
    at = int(clock.now()) - 60
    iso = datetime.datetime.fromtimestamp(at, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')
    return [{'id': 90010 + i, 'type': 'purchase', 'sub_type': 'item_purchase', 'status': 'complete', 'amount': amt,
             'fee': 0, 'currency': 'EUR', 'created_at': iso, 'updated_at': iso,
             'items': [{'sale_id': 7010 + i, 'market_hash_name': name, 'asset_id': aid, 'amount': amt, 'currency': 'EUR'}]}
            for i, (name, aid, amt) in enumerate([('P250 | Sand Dune (Field-Tested)', '19000000001', 0.06),
                                                  ('MAC-10 | Sakura (Field-Tested)', '19000000002', 3.1)])] + _demo_v13()


def _demo_v13():
    """v1.3.0, offline demo only: a Glock bought 7 days ago under an asset id
    no copy has (trade protection: it arrives at the demo's next read, so
    "Where did this come from?" suggests it, 7 days before), and two rows read
    twice (the Fracture Case purchase and the AK-47 sale, new ids, same copy)
    so Settings, Data checks shows possible duplicates."""
    from core import clock
    def iso(ts):
        return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')
    week = iso(int(clock.now()) - 7 * 86400)
    return [
        {'id': 90020, 'type': 'purchase', 'sub_type': 'item_purchase', 'status': 'complete', 'amount': 1.9, 'fee': 0,
         'currency': 'EUR', 'created_at': week, 'updated_at': week,
         'items': [{'sale_id': 7020, 'market_hash_name': 'Glock-18 | Candy Apple (Factory New)',
                    'asset_id': '19000000003', 'amount': 1.9, 'currency': 'EUR'}]},
        {'id': 90021, 'type': 'purchase', 'sub_type': 'item_purchase', 'status': 'complete', 'amount': 0.45, 'fee': 0,
         'currency': 'EUR', 'created_at': '2026-09-10T12:00:00.000Z', 'updated_at': '2026-09-10T12:00:00.000Z',
         'items': [{'sale_id': 7021, 'market_hash_name': 'Fracture Case', 'asset_id': '40000000020', 'amount': 0.45,
                    'currency': 'EUR'}]},
        {'id': 90022, 'type': 'credit', 'sub_type': 'item_sale', 'status': 'complete', 'amount': 11.05, 'fee': 1.3,
         'currency': 'EUR', 'created_at': '2026-09-20T10:00:00.000Z', 'updated_at': '2026-09-20T10:05:00.000Z',
         'items': [{'sale_id': 7022, 'market_hash_name': 'AK-47 | Redline (Field-Tested)', 'asset_id': '40000000001',
                    'amount': 12.35, 'currency': 'EUR'}]},
    ]


# Extra made-up prices for the offline demo (TRACK2P_FAKE_STEAM=1) only, so
# the dashboard has more than a few priced items; the tests use the fixtures.
DEMO_ITEMS = [
    {'market_hash_name': 'Sticker | Titan (Holo) | Katowice 2014', 'price': 38.5},
    {'market_hash_name': 'StatTrak™ M4A1-S | Printstream (Minimal Wear)', 'price': 212.0},
    {'market_hash_name': 'Fracture Case', 'price': 0.42},
    {'market_hash_name': 'P250 | Sand Dune (Field-Tested)', 'price': 0.06},
    {'market_hash_name': 'MAC-10 | Sakura (Field-Tested)', 'price': 3.40},
    # v1.1 demo: a capsule, a terminal and a souvenir package opened
    {'market_hash_name': 'Sticker | Vitality | Paris 2023', 'price': 0.48},
    {'market_hash_name': 'Charm | Lil\' Squirt', 'price': 2.15},
    {'market_hash_name': 'Souvenir MAG-7 | Navy Sheen (Field-Tested)', 'price': 0.95},
    {'market_hash_name': 'Paris 2023 Legends Sticker Capsule', 'price': 0.31},
]


class FakeSkinport:
    decodes_brotli = True

    def __init__(self, demo=False):
        self.calls = []
        self.demo = demo

    def handles(self, url):
        return urllib.parse.urlsplit(url).hostname == HOST

    def send(self, method, url, headers, data, timeout):
        self.calls.append((method, url))
        path = urllib.parse.urlsplit(url).path
        ok = [('Content-Type', 'application/json')]
        if path == '/v1/items':
            if not self.demo:
                return 200, ok, _load('items.json')
            items = json.loads(_load('items.json'))
            for d in DEMO_ITEMS:
                items.append({'market_hash_name': d['market_hash_name'], 'currency': 'GBP', 'suggested_price': d['price'],
                              'item_page': 'x', 'market_page': 'x', 'min_price': d['price'], 'max_price': d['price'],
                              'mean_price': d['price'], 'median_price': d['price'], 'quantity': 9,
                              'created_at': 1700000000, 'updated_at': 1790000000})
            return 200, ok, json.dumps(items).encode()
        if path == '/v1/sales/history':
            if not self.demo:
                return 200, ok, _load('sales_history.json')
            # Slice 9b demo: a suspicious price (2 sales at 10x the 30-day
            # median) so the Flags list has one to show.
            rows = json.loads(_load('sales_history.json'))
            for r in rows:
                if r['market_hash_name'] == 'Kilowatt Case':
                    r['last_7_days'] = {'min': 4.5, 'max': 4.7, 'avg': 4.6, 'median': 4.6, 'volume': 2}
            return 200, ok, json.dumps(rows).encode()
        if path == '/v1/account/transactions':
            if not (headers or {}).get('Authorization', '').startswith('Basic '):
                return 401, ok, b'{"errors":[{"id":"authentication_required"}]}'
            # v1.2 step 6: your transactions (fixture, fake values), page by page
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
            body = json.loads(_load('account_transactions.json'))
            limit, page = int(q.get('limit') or 100), int(q.get('page') or 1)
            rows = body['data']
            if self.demo:
                for r in rows:
                    _demo_ids(r.get('items') or [], 'asset_id')
                rows[:0] = _demo_same_day()
            body['data'] = rows[(page - 1) * limit:page * limit]
            body['pagination'] = {'page': page, 'pages': max(1, -(-len(rows) // limit)), 'limit': limit,
                                  'order': q.get('order') or 'desc'}
            return 200, ok, json.dumps(body).encode()
        return 404, ok, b'{"errors":[{"id":"not_found"}]}'


DM_FIXTURES = os.path.join(os.path.dirname(FIXTURES), 'dmarket')
DM_HOST = 'api.dmarket.com'
DM_PREFIX = 'dmar ed25519 '
DM_DEMO = {'Sticker | Titan (Holo) | Katowice 2014': 5120, 'StatTrak™ M4A1-S | Printstream (Minimal Wear)': 27800,
           'Fracture Case': 55}          # made-up cents for the offline demo only


class FakeDMarket:
    """Checks each request's signature the way DMarket's API does (dm-trading-tools
    ci/verify_signing.py: METHOD + decoded path + raw query + body + X-Sign-Date,
    verified with the X-Api-Key public key), then answers from the fixtures."""
    decodes_brotli = True

    def __init__(self, demo=False):
        self.calls = []
        self.demo = demo

    def handles(self, url):
        return urllib.parse.urlsplit(url).hostname == DM_HOST

    def _signed(self, method, url, headers, data):
        from marketplaces import ed25519
        h = {k.lower(): v for k, v in (headers or {}).items()}
        sign, key, date = h.get('x-request-sign', ''), h.get('x-api-key', ''), h.get('x-sign-date', '')
        if not sign.startswith(DM_PREFIX):
            return False
        parts = urllib.parse.urlsplit(url)
        unsigned = (method + urllib.parse.unquote(parts.path) + ('?' + parts.query if parts.query else '')
                    + (data or b'').decode('utf-8') + date)
        try:
            return ed25519.verify(bytes.fromhex(key), unsigned.encode('utf-8'), bytes.fromhex(sign[len(DM_PREFIX):]))
        except ValueError:
            return False

    def send(self, method, url, headers, data, timeout):
        self.calls.append((method, url))
        ok = [('Content-Type', 'application/json')]
        if not self._signed(method, url, headers, data):
            return 401, ok, b'{"code":"Unauthorized","message":"bad signature"}'
        path = urllib.parse.urlsplit(url).path
        if method == 'GET' and path == '/account/v1/user':
            with open(os.path.join(DM_FIXTURES, 'account_user.json'), 'rb') as f:
                return 200, ok, f.read()
        if method == 'GET' and path == '/exchange/v1/customized-fees':
            with open(os.path.join(DM_FIXTURES, 'customized_fees.json'), 'rb') as f:
                return 200, ok, f.read()
        if method == 'GET' and path in ('/marketplace-api/v1/user-offers/closed',
                                        '/marketplace-api/v1/user-targets/closed'):
            # v1.2 step 6: your closed sell offers / buy orders (fixtures, fake values)
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
            fname = 'user_offers_closed.json' if 'offers' in path else 'user_targets_closed.json'
            with open(os.path.join(DM_FIXTURES, fname), encoding='utf-8') as f:
                body = json.load(f)
            since = int(q.get('OfferClosed.From') or q.get('Closed.From') or 0)
            body['Trades'] = [t for t in body['Trades'] if int(t.get('OfferClosedAt') or t.get('ClosedAt')) > since]
            if self.demo:
                _demo_ids(body['Trades'], 'AssetID')
            return 200, ok, json.dumps(body).encode()
        if method == 'GET' and path == '/trade-aggregator/v1/last-sales':
            with open(os.path.join(DM_FIXTURES, 'last_sales.json'), 'rb') as f:
                return 200, ok, f.read()
        if method == 'POST' and path == '/marketplace-api/v1/aggregated-prices':
            with open(os.path.join(DM_FIXTURES, 'aggregated_prices.json'), encoding='utf-8') as f:
                rows = json.load(f)['aggregatedPrices']
            if self.demo:
                rows += [{'title': t, 'orderBestPrice': {'Currency': 'USD', 'Amount': str(c - 3)}, 'orderCount': '9',
                          'offerBestPrice': {'Currency': 'USD', 'Amount': str(c)}, 'offerCount': '9'}
                         for t, c in DM_DEMO.items()]
            want = set(((json.loads(data or b'{}').get('filter') or {}).get('titles')) or [])
            return 200, ok, json.dumps({'aggregatedPrices': [r for r in rows if r['title'] in want],
                                        'nextCursor': ''}).encode()
        return 404, ok, b'{"code":"NotFound"}'


WP_FIXTURES = os.path.join(os.path.dirname(FIXTURES), 'waxpeer')
WP_HOST = 'api.waxpeer.com'
WP_DEMO = {'Sticker | Titan (Holo) | Katowice 2014': 49900, 'StatTrak™ M4A1-S | Printstream (Minimal Wear)': 271500,
           'Fracture Case': 560}        # made-up thousandths of a dollar, offline demo only


class FakeWaxpeer:
    """Waxpeer as its docs describe it: GET /v1/prices (no key) and
    GET /v1/user?api=<key> (403 {"success": false, "msg": "Missing API"}
    without one). Answers from tests/fixtures/waxpeer; every value is fake."""
    decodes_brotli = True

    def __init__(self, demo=False):
        self.calls = []
        self.demo = demo

    def handles(self, url):
        return urllib.parse.urlsplit(url).hostname == WP_HOST

    def send(self, method, url, headers, data, timeout):
        self.calls.append((method, url.split('?')[0]))       # never the key
        ok = [('Content-Type', 'application/json')]
        parts = urllib.parse.urlsplit(url)
        q = dict(urllib.parse.parse_qsl(parts.query))
        if method == 'GET' and parts.path == '/v1/prices':
            body = json.loads(_load_from(WP_FIXTURES, 'prices.json'))
            if self.demo:
                body['items'] += [{'name': n, 'count': 9, 'min': v, 'img': '', 'steam_price': v,
                                   'rarity_color': '#B0C3D9', 'rarity': '', 'type': ''} for n, v in WP_DEMO.items()]
            return 200, ok, json.dumps(body).encode()
        if method == 'GET' and parts.path == '/v1/user':
            if not q.get('api'):
                return 403, ok, b'{"success":false,"msg":"Missing API"}'
            return 200, ok, _load_from(WP_FIXTURES, 'user.json')
        if method == 'POST' and parts.path == '/v1/my-history':
            # v1.2 step 6: your trades (fixture, fake values), from `start` on
            if not q.get('api'):
                return 403, ok, b'{"success":false,"msg":"Missing API"}'
            body = json.loads(_load_from(WP_FIXTURES, 'my_history.json'))
            start = (json.loads(data or b'{}').get('start') or '')
            body['trades'] = [t for t in body['trades'] if t['date'] > start]
            if self.demo:
                _demo_ids(body['trades'], 'item_id')
            return 200, ok, json.dumps(body).encode()
        return 404, ok, b'{"success":false,"msg":"Not found"}'


# ── 1 Nov 2026: the marketplaces added for their price lists ─────────────
FIXTURE_ROOT = os.path.dirname(FIXTURES)
FEEDS = {   # host -> (method, path, fixture, needs a Bearer key)
    'market.csgo.com': [('GET', '/api/v2/prices/USD.json', 'marketcsgo/prices_usd.json', False)],
    'export.white.market': [('GET', '/v1/prices/730.json', 'whitemarket/prices_730.json', False)],
    'lis-skins.com': [('GET', '/market_export_json/csgo.json', 'lisskins/csgo.json', False)],
    'api.cs.deals': [('GET', '/public/v1/prices/all', 'csdeals/prices_all.json', True),
                     ('GET', '/public/v1/user', 'csdeals/user.json', True)],
    'api.shadowpay.com': [('GET', '/api/v2/user/items/prices', 'shadowpay/prices.json', True),
                          ('GET', '/api/v2/user/balance', 'shadowpay/balance.json', True)],
}


class FakeFeeds:
    """Market.CSGO, White.market, LIS-SKINS, CS.DEALS and ShadowPay as their docs
    describe them, answering from tests/fixtures/<id>/ (made-up values in each
    list's real shape). CS.DEALS and ShadowPay want "Authorization: Bearer <key>"
    (401 without). `prices` replaces a fixture's body for a test."""
    decodes_brotli = True

    def __init__(self):
        self.calls = []
        self.prices = {}

    def handles(self, url):
        return urllib.parse.urlsplit(url).hostname in FEEDS

    def send(self, method, url, headers, data, timeout):
        parts = urllib.parse.urlsplit(url)
        auth = (headers or {}).get('Authorization') or ''
        self.calls.append((method, parts.hostname, parts.path, auth.split(' ')[0] if auth else None,
                           (headers or {}).get('Accept-Encoding')))       # never the key itself
        ok = [('Content-Type', 'application/json')]
        for m, path, fixture, keyed in FEEDS[parts.hostname]:
            if m == method and path == parts.path:
                if keyed and not (auth.startswith('Bearer ') and len(auth) > 7):
                    return 401, ok, b'{"error":"UNAUTHORIZED"}'
                if fixture in self.prices:
                    return 200, ok, json.dumps(self.prices[fixture]).encode()
                return 200, ok, _load_from(FIXTURE_ROOT, fixture)
        return 404, ok, b'{"error":"NOT_FOUND"}'


def _load_from(folder, name):
    with open(os.path.join(folder, name), 'rb') as f:
        return f.read()


FX_HOST = 'api.frankfurter.dev'
# Made-up rates for the offline demo and the tests, as USD per one unit of
# each currency (so any base can be answered): never Frankfurter's real ones.
FX_USD_PER = {'USD': 1.0, 'GBP': 1.3405, 'EUR': 1.1723, 'PLN': 0.2744, 'CAD': 0.7231, 'SEK': 0.0952}


class FakeFrankfurter:
    """Frankfurter v2's /v2/rates shape (frankfurter.dev, its OpenAPI 2.1.1):
    a list of {date, base, quote, rate, providers: [{key, date, rate}]},
    every rate ECB's, dated `today` (the demo's clock day)."""
    decodes_brotli = True

    def __init__(self, today=None):
        self.calls = []
        self.today = today

    def handles(self, url):
        return urllib.parse.urlsplit(url).hostname == FX_HOST

    def send(self, method, url, headers, data, timeout):
        import time
        self.calls.append((method, url))
        ok = [('Content-Type', 'application/json')]
        parts = urllib.parse.urlsplit(url)
        q = dict(urllib.parse.parse_qsl(parts.query))
        base = q.get('base', 'EUR')
        if parts.path != '/v2/rates' or base not in FX_USD_PER:
            return 422, ok, json.dumps({'status': 422, 'message': f'invalid currency: {base}'}).encode()
        from core import clock
        day = self.today or time.strftime('%Y-%m-%d', time.gmtime(clock.now()))
        rows = []
        for quote in (q.get('quotes') or 'USD,GBP,EUR').split(','):
            if quote not in FX_USD_PER:
                continue
            r = round(FX_USD_PER[base] / FX_USD_PER[quote], 6)
            row = {'date': day, 'base': base, 'quote': quote, 'rate': r}
            if quote != base and q.get('expand') == 'providers':
                row['providers'] = [{'key': 'ECB', 'date': day, 'rate': r}]
            rows.append(row)
        return 200, ok, json.dumps(rows).encode()


class Router:
    """Sends each request to the first fake that handles its URL; the last
    one (fake Steam) takes the rest."""
    decodes_brotli = True

    def __init__(self, *fakes):
        self.fakes = fakes

    def send(self, method, url, headers, data, timeout):
        for f in self.fakes[:-1]:
            if f.handles(url):
                return f.send(method, url, headers, data, timeout)
        return self.fakes[-1].send(method, url, headers, data, timeout)


def seed_price_history(days=90):
    """Offline demo only (TRACK2P_FAKE_STEAM=1, POST /api/fake/price_history):
    made-up daily price points for the `days` days before each series' latest
    read, so the charts have shape. A deterministic random walk per series
    (seeded by its name) that ends at the real latest read; the latest read
    stays the latest. A series that already has older points is left alone,
    so this runs once. -> points added."""
    import random
    from core import db
    day = 86400
    conn = db.connect()
    try:
        series = conn.execute('SELECT market_hash_name, source, kind, win, MAX(ts) AS ts, MIN(ts) AS first '
                              'FROM price_points GROUP BY market_hash_name, source, kind, win').fetchall()
        rows = []
        for s in series:
            if s['first'] < s['ts'] - day / 2:
                continue
            last = conn.execute('SELECT * FROM price_points WHERE market_hash_name=? AND source=? AND kind=? AND '
                                'win IS ? AND ts=? ORDER BY id DESC', (s['market_hash_name'], s['source'], s['kind'],
                                                                       s['win'], s['ts'])).fetchone()
            rnd = random.Random(f"{s['market_hash_name']}|{s['source']}|{s['kind']}|{s['win']}")
            p, drift = last['price'], rnd.uniform(-0.004, 0.006)
            for d in range(1, days + 1):
                p = max(0.01, p * (1 - drift + rnd.gauss(0, 0.025)))
                rows.append((last['market_hash_name'], last['source'], last['kind'], last['win'], int(s['ts'] - d * day),
                             round(p, 2), last['currency'], last['quantity'], last['volume']))
        with conn:
            conn.executemany('INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, '
                             'quantity, volume) VALUES (?,?,?,?,?,?,?,?,?)', rows)
    finally:
        conn.close()
    return len(rows)


# ── v1.2 step 5b: CSFloat listings and SteamApis price history ──────────
CF_FIXTURES = os.path.join(os.path.dirname(FIXTURES), 'csfloat')
CF_HOST = 'csfloat.com'
SA_FIXTURES = os.path.join(os.path.dirname(FIXTURES), 'steamapis')
SA_HOST = 'marketplaceapi.steamapis.com'


def _fake_cents(name):
    import zlib
    return 50 + zlib.crc32(name.encode('utf-8')) % 5000


class FakeCSFloat:
    """CSFloat as docs.csfloat.com describes it: GET /api/v1/listings with
    `Authorization: <API-KEY>`, a top-level array of listings, prices in US
    cents. Every value is fake; any held item gets a made-up stable price."""
    decodes_brotli = True

    def __init__(self):
        self.calls = []

    def handles(self, url):
        return urllib.parse.urlsplit(url).hostname == CF_HOST

    def send(self, method, url, headers, data, timeout):
        self.calls.append((method, url))
        ok = [('Content-Type', 'application/json')]
        parts = urllib.parse.urlsplit(url)
        if not (headers or {}).get('Authorization'):
            return 401, ok, b'{"code":1,"message":"unauthorized"}'
        if method != 'GET' or parts.path != '/api/v1/listings':
            return 404, ok, b'{"code":4,"message":"not found"}'
        q = dict(urllib.parse.parse_qsl(parts.query))
        rows = json.loads(_load_from(CF_FIXTURES, 'listings.json'))
        name = q.get('market_hash_name')
        if name and name != rows[0]['item']['market_hash_name']:
            rows[0]['item']['market_hash_name'] = name
            rows[0]['price'] = _fake_cents(name)
        return 200, ok, json.dumps(rows[:int(q.get('limit') or 50)]).encode()


class FakeSteamApis:
    """SteamApis' GET /v2/price-history (docs.steamapis.com), X-API-Key
    header; answers the fixture's shape for any item. Fake values."""
    decodes_brotli = True

    def __init__(self):
        self.calls = []

    def handles(self, url):
        return urllib.parse.urlsplit(url).hostname == SA_HOST

    def send(self, method, url, headers, data, timeout):
        self.calls.append((method, url))
        ok = [('Content-Type', 'application/json')]
        parts = urllib.parse.urlsplit(url)
        if not (headers or {}).get('X-API-Key'):
            return 401, ok, b'{"error":"Missing API key","code":"UNAUTHORIZED"}'
        if parts.path != '/v2/price-history':
            return 404, ok, b'{"error":"Not found","code":"NOT_FOUND"}'
        q = dict(urllib.parse.parse_qsl(parts.query))
        body = json.loads(_load_from(SA_FIXTURES, 'price_history.json'))
        body['name'] = q.get('name', body['name'])
        return 200, ok, json.dumps(body).encode()
