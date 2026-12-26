"""steam/fake.py -- a fake Steam, answering from tests/fixtures/steam.

Used two ways, never touching the network:
  * by the tests, as core.http's transport;
  * by the app when TRACK2P_FAKE_STEAM=1, for offline demos and checks
    (the QR code, a sign-in, an inventory read), so this PC never calls
    Steam while developing.

It plays Steam's side of the QR sign-in: BeginAuthSessionViaQR (the
recorded reply's shape), then `polls_waiting` waiting polls and
`polls_scanned` scanned polls, then an approval for the next fake account
(cycling 1, 2, 1, ...), finalizelogin and the per-domain cookie transfers.
Inventories come from inventory_<steamid>.json when present; the Market
history from steam/fake_history.py (a signed-in cookie is required, or it
bounces to the sign-in page as Steam does). Any other request raises
ConnectionError, like being offline.
"""
import json
import os
import re
import threading
import urllib.parse

from steam import fake_history

FIXTURES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tests', 'fixtures', 'steam')
ACCOUNTS = 2


def _load(name):
    with open(os.path.join(FIXTURES, name), 'rb') as f:
        return f.read()


def _json(name):
    return json.loads(_load(name))


def render_inventory_history(events):
    """[{ts, description, out, in}] -> the page's rows, in the shape Track2
    measured (tradehistoryrow, a local date and time, +/- item groups)."""
    import html as _h
    import time as _t
    rows = []
    for e in events:
        lt = _t.localtime(e['ts'])
        date = f"{lt.tm_mday} {_t.strftime('%b, %Y', lt)}"
        clock = _t.strftime('%I:%M%p', lt).lstrip('0').lower()
        groups = ''
        for sign, names in (('-', e.get('out') or []), ('+', e.get('in') or [])):
            if names:
                groups += ('<div class="tradehistory_items tradehistory_items_withimages">'
                           f'<div class="tradehistory_items_plusminus">{sign}</div><div class="tradehistory_items_group">'
                           + ''.join(f'<span class="history_item"><span class="history_item_name">{_h.escape(n)}</span></span>'
                                     for n in names) + '</div></div>')
        rows.append(f'<div class="tradehistoryrow"><div class="tradehistory_date">{date}'
                    f'<div class="tradehistory_timestamp">{clock}</div></div><div class="tradehistory_content">'
                    f'<div class="tradehistory_event_description">{_h.escape(e["description"])}</div>{groups}</div></div>')
    return '<div class="inventory_history_table">' + ''.join(rows) + '</div>'


class FakeSteam:
    def __init__(self, polls_waiting=2, polls_scanned=1):
        self.polls_waiting = polls_waiting
        self.polls_scanned = polls_scanned
        self.calls = []
        self.next_account = 1
        self._polls = 0
        self._overrides = {}      # url substring -> [(status, headers, body)]
        self._lock = threading.Lock()
        self._tokens = {}         # refresh token -> account index
        for i in range(1, ACCOUNTS + 1):
            self._tokens[_json(f'poll_approved_{i}.json')['response']['refresh_token']] = i
        self._last = 1
        self.histories = {}       # steamid -> fake_history.History (demo() when first asked)
        self.inv_events = {}      # steamid -> [{ts, description, out, in}], newest first (inventory history)
        self.inventories = {}     # steamid -> inventory reply body, in place of the fixture file

    def _signed_in(self, headers):
        m = re.search(r'steamLoginSecure=(7656\d{13})(?:%7C%7C|\|\|)', (headers or {}).get('Cookie') or '')
        return m.group(1) if m else None

    def _token_pages(self, method, host, path, url, headers):
        sid = self._signed_in(headers)
        if not sid:
            return 302, [('Location', f'https://{host}/login/home/')], b''
        html = [('Content-Type', 'text/html; charset=utf-8')]
        js = [('Content-Type', 'application/json')]
        if host == 'store.steampowered.com' and path == '/account/history/':
            name = f'tokens_history_{sid}.html'
            if os.path.exists(os.path.join(FIXTURES, name)):
                return 200, html, _load(name)
            return 200, html, (b'<html><title>fake&#39;s Account</title><table class="wallet_history_table"></table>'
                               b'<script>var g_historyCursor = null;</script></html>')
        if host == 'store.steampowered.com' and path == '/account/AjaxLoadMoreHistory/' and method == 'POST':
            name = f'tokens_history_more_{sid}.json'
            return 200, js, _load(name) if os.path.exists(os.path.join(FIXTURES, name)) else b'{"html":""}'
        if host == 'steamcommunity.com' and path == f'/profiles/{sid}/gcpd/730':
            more = 'ajax=1' in url
            name = f"credits_audit{'_more' if more else ''}_{sid}.{'json' if more else 'html'}"
            if os.path.exists(os.path.join(FIXTURES, name)):
                return 200, js if more else html, _load(name)
            return 200, html, b'<html><table class="generic_kv_table"></table></html>'
        return None

    def _myhistory(self, url, headers):
        m = re.search(r'steamLoginSecure=(7656\d{13})(?:%7C%7C|\|\|)', (headers or {}).get('Cookie') or '')
        if not m:
            return 302, [('Location', 'https://steamcommunity.com/login/home/?goto=market%2Fmyhistory')], b''
        h = self.histories.setdefault(m.group(1), fake_history.demo(m.group(1)))
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        start, count = int(q.get('start', ['0'])[0]), int(q.get('count', ['50'])[0])
        h.asked.append(start)
        n = len(h.asked)
        if n in getattr(h, 'refuse', ()):
            return 429, [('Content-Type', 'application/json')], b'null'
        if getattr(h, 'login_from', None) and n >= h.login_from:
            return 302, [('Location', 'https://steamcommunity.com/login/home/?goto=market%2Fmyhistory')], b''
        if getattr(h, 'before', None):
            h.before(h)
        return 200, [('Content-Type', 'application/json')], json.dumps(h.reply(start, count)).encode()

    def override(self, url_part, status, body, headers=None, eresult='1', times=None):
        """Answer requests whose URL contains `url_part` with this reply
        (`times` times, or always)."""
        if isinstance(body, (dict, list)) or body is None:
            body = json.dumps(body).encode()
        hdrs = list((headers or {}).items()) + [('X-eresult', eresult)]
        self._overrides[url_part] = {'reply': (status, hdrs, body), 'times': times}

    def _ok(self, body, cookies=()):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        return 200, [('Content-Type', 'application/json'), ('X-eresult', '1')] + \
            [('Set-Cookie', c) for c in cookies], body

    def send(self, method, url, headers, data, timeout):
        with self._lock:
            self.calls.append((method, url, dict(headers or {}), data))
            for part, o in list(self._overrides.items()):
                if part in url:
                    if o['times'] is not None:
                        o['times'] -= 1
                        if o['times'] <= 0:
                            del self._overrides[part]
                    return o['reply']
            path = urllib.parse.urlsplit(url).path
            host = urllib.parse.urlsplit(url).hostname
            if host == 'api.steampowered.com' and path == '/IEconService/GetTradeHistory/v1/':
                # v1.2 step 7: the sample reply (fake values); 403 without a key
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
                if not q.get('key'):
                    return 403, [('Content-Type', 'text/html')], b'<html>Forbidden</html>'
                body = _json('trade_history.json')
                since = int(q.get('start_after_time') or 0)
                body['response']['trades'] = [t for t in body['response']['trades'] if t['time_init'] > since]
                return self._ok(body)
            if path.endswith('/BeginAuthSessionViaQR/v1/'):
                self._polls = 0
                return self._ok(_load('begin_auth_session_via_qr.json'))
            if path.endswith('/PollAuthSessionStatus/v1/'):
                self._polls += 1
                if self._polls <= self.polls_waiting:
                    return self._ok(_load('poll_waiting.json'))
                if self._polls <= self.polls_waiting + self.polls_scanned:
                    return self._ok(_load('poll_scanned.json'))
                i = self.next_account
                self.next_account = i % ACCOUNTS + 1
                return self._ok(_load(f'poll_approved_{i}.json'))
            if host == 'login.steampowered.com' and path == '/jwt/finalizelogin':
                text = (data or b'').decode('utf-8', 'replace')
                i = next((n for tok, n in self._tokens.items() if tok in text), None)
                if i is None:
                    return self._ok(_load('finalizelogin_rejected.json'))
                self._last = i
                return self._ok(_load(f'finalizelogin_{i}.json'))
            if path == '/login/settoken' and host in ('steamcommunity.com', 'store.steampowered.com'):
                lss = _json(f'cookie_{self._last}.json')['steamLoginSecure']
                return self._ok(b'{"result":1}', [f'steamLoginSecure={lss}; Path=/; Secure; HttpOnly; SameSite=None'])
            if host == 'steamcommunity.com' and path == '/market/priceoverview/':
                return self._ok(fake_priceoverview(url))
            if host == 'steamcommunity.com' and path == '/market/pricehistory/':
                if not self._signed_in(headers):
                    return 400, [('Content-Type', 'application/json')], b'[]'
                return self._ok(fake_pricehistory(url))
            if host == 'steamcommunity.com' and path == '/market/myhistory/':
                return self._myhistory(url, headers)
            if path in ('/account/history/', '/account/AjaxLoadMoreHistory/') or '/gcpd/730' in path:
                got = self._token_pages(method, host, path, url, headers)
                if got:
                    return got
            m = re.match(r'^/profiles/(\d{17})/inventoryhistory/$', path or '')
            if host == 'steamcommunity.com' and m:
                if self._signed_in(headers) != m.group(1):
                    return 302, [('Location', 'https://steamcommunity.com/login/home/')], b''
                body = {'success': True, 'html': render_inventory_history(self.inv_events.get(m.group(1), [])),
                        'cursor': None}
                return 200, [('Content-Type', 'application/json')], json.dumps(body).encode()
            if host == 'steamcommunity.com' and path.startswith('/inventory/'):
                sid = path.split('/')[2]
                if sid in self.inventories:
                    return 200, [('Content-Type', 'application/json')], self.inventories[sid]
                name = f'inventory_{sid}.json'
                if os.path.exists(os.path.join(FIXTURES, name)):
                    return 200, [('Content-Type', 'application/json')], _load(name)
                return 403, [], b'null'
        raise ConnectionError('offline: fake Steam has no reply for this request')


# v1.2: Steam as a price source. Made-up prices only (a stable number per item
# name), in the shapes of tests/fixtures/steam/priceoverview.json and
# pricehistory.json; Steam answers pricehistory only signed in (400 otherwise).
_SYMBOLS = {'1': ('$', ''), '2': ('£', ''), '3': ('', '€')}


def _fake_unit(name):
    import zlib
    return round(0.5 + (zlib.crc32(name.encode('utf-8')) % 5000) / 100.0, 2)


def _q(url):
    return {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).items()}


def fake_priceoverview(url):
    q = _q(url)
    pre, suf = _SYMBOLS.get(q.get('currency', '1'), ('$', ''))
    p = _fake_unit(q.get('market_hash_name', ''))

    def fmt(v):
        txt = f'{v:,.2f}'
        return f'{pre}{txt}{suf}' if not suf else f"{txt.replace(',', ' ').replace('.', ',')}{suf}"
    return {'success': True, 'lowest_price': fmt(p), 'volume': '1,204', 'median_price': fmt(round(p * 1.03, 2))}


def fake_pricehistory(url, days=30):
    import time as _t
    p = _fake_unit(_q(url).get('market_hash_name', ''))
    now = int(_t.time())
    rows = [[_t.strftime('%b %d %Y 01: +0', _t.gmtime(now - (days - i) * 86400)),
             round(p * (0.9 + 0.2 * ((i * 7) % 10) / 10), 3), str(10 + i)] for i in range(days)]
    return {'success': True, 'price_prefix': '£', 'price_suffix': '', 'prices': rows}


DEMO_ARRIVAL = {'assetid': '40000000020', 'classid': '5020', 'name': 'Fracture Case',
                'type': 'Base Grade Container'}
# Slice 9b: what the opened case gave, and what the trade-up made.
DEMO_UNBOXED = {'assetid': '40000000021', 'classid': '5021', 'name': 'P250 | Sand Dune (Field-Tested)',
                'type': 'Consumer Grade Pistol'}
DEMO_TRADEUP = {'assetid': '40000000022', 'classid': '5022', 'name': 'StatTrak™ M4A1-S | Printstream (Minimal Wear)',
                'type': 'StatTrak™ Covert Rifle'}
# Slice 9c: a Revolution Case and its key bought on the Market (never in a
# read) and opened: a fully costed unboxing.
DEMO_UNBOXED_2 = {'assetid': '40000000023', 'classid': '5023', 'name': 'MAC-10 | Sakura (Field-Tested)',
                  'type': 'Restricted SMG'}
# v1.1: a sticker capsule, a terminal and a souvenir package, each bought on
# the Market and opened (one per Unboxings tab), and a duplicate: a second
# MAC-10 | Sakura bought on the Market beside the unboxed one, so the
# holding's new average needs the other copy's cost (flagged until typed).
DEMO_V11 = [
    {'assetid': '40000000025', 'classid': '5025', 'name': 'Sticker | Vitality | Paris 2023', 'type': 'High Grade Sticker'},
    {'assetid': '40000000026', 'classid': '5026', 'name': "Charm | Lil' Squirt", 'type': 'High Grade Charm'},
    {'assetid': '40000000027', 'classid': '5027', 'name': 'Souvenir MAG-7 | Navy Sheen (Field-Tested)',
     'type': 'Souvenir Mil-Spec Grade Shotgun'},
    {'assetid': '40000000024', 'classid': '5023', 'name': 'MAC-10 | Sakura (Field-Tested)', 'type': 'Restricted SMG'},
]
# v1.3.0: "Where did this come from?" also shows a token redemption (the
# fixture's redeemed sticker), a game drop, and a Glock bought on Skinport 7
# days before it arrived (marketplaces/fake.py's demo rows), a USP-S traded
# in from a friend, and an AK-47 | Slate bought on the Steam Market.
DEMO_V13 = [
    {'assetid': '90000000001', 'classid': '5031', 'name': 'Sticker | Fake Player (Holo) | Cologne 2026',
     'type': 'Remarkable Sticker'},
    {'assetid': '40000000051', 'classid': '5032', 'name': 'Sealed Graffiti | Recoil (Shark White)', 'type': 'Base Grade Graffiti'},
    {'assetid': '40000000052', 'classid': '5033', 'name': 'Glock-18 | Candy Apple (Factory New)', 'type': 'Mil-Spec Grade Pistol'},
    {'assetid': '40000000053', 'classid': '5034', 'name': 'USP-S | Cortex (Field-Tested)', 'type': 'Classified Pistol'},
    {'assetid': '40000000054', 'classid': '5035', 'name': 'AK-47 | Slate (Field-Tested)', 'type': 'Restricted Rifle'},
]
DEMO_GONE = ('40000000001', '40000000002', '40000000003', '40000000004', '40000000005', '40000000006',
             '40000000007', '40000000009')


def _add_item(inv, a):
    inv['assets'].append({'appid': 730, 'contextid': '2', 'assetid': a['assetid'], 'classid': a['classid'],
                          'instanceid': '0', 'amount': '1'})
    inv['descriptions'].append({'appid': 730, 'classid': a['classid'], 'instanceid': '0', 'currency': 0,
                                'tradable': 1, 'marketable': 1, 'name': a['name'], 'market_name': a['name'],
                                'market_hash_name': a['name'], 'type': a['type'], 'name_color': 'D2D2D2',
                                'tags': [], 'descriptions': []})


def advance_demo(steam, now):
    """The offline demo's one step between two inventory reads, for fake
    account 1: an AK-47 sold on the Market, a Kilowatt Case moved to a
    Storage Unit, another traded for a Fracture Case, and the Service Medal
    gone with no explanation. Slice 9b adds: the third Kilowatt Case opened
    with a key no read ever saw (a P250 came out), the Titan sticker applied,
    and the other AK-47 and the AWP traded up into a StatTrak M4A1-S. Slice
    9c adds: a Revolution Case and its key bought on the Market (no read saw
    them) and opened, a MAC-10 out: costed case + key, proposed.
    Fixtures and made-up times only."""
    sid = '76561190000000001'
    inv = _json(f'inventory_{sid}.json')
    inv['assets'] = [a for a in inv['assets'] if a['assetid'] not in DEMO_GONE]
    a = DEMO_ARRIVAL
    inv['assets'].append({'appid': 730, 'contextid': '2', 'assetid': a['assetid'], 'classid': a['classid'],
                          'instanceid': '0', 'amount': '1'})
    inv['descriptions'].append({'appid': 730, 'classid': a['classid'], 'instanceid': '0', 'currency': 0,
                                'tradable': 1, 'marketable': 1, 'name': a['name'], 'market_name': a['name'],
                                'market_hash_name': a['name'], 'type': a['type'], 'name_color': 'D2D2D2',
                                'tags': [{'category': 'Type', 'internal_name': 'CSGO_Type_WeaponCase',
                                          'localized_category_name': 'Type', 'localized_tag_name': 'Container'}],
                                'descriptions': []})
    _add_item(inv, DEMO_UNBOXED)
    _add_item(inv, DEMO_TRADEUP)
    _add_item(inv, DEMO_UNBOXED_2)
    for x in DEMO_V11 + DEMO_V13:
        _add_item(inv, x)
    inv['total_inventory_count'] = len(inv['assets'])
    steam.inventories[sid] = json.dumps(inv).encode()
    t = int(now)
    steam.inv_events[sid] = [
        {'ts': t - 30 * 60, 'description': 'Crafted', 'out': ['AK-47 | Redline (Field-Tested)',
                                                               'AWP | Asiimov (Battle-Scarred)'],
         'in': [DEMO_TRADEUP['name']]},
        {'ts': t - 50 * 60, 'description': 'Sticker applied', 'out': ['Sticker | Titan (Holo) | Katowice 2014']},
        {'ts': t - 2 * 60, 'description': 'Unlocked a container', 'out': ['Kilowatt Case', 'Kilowatt Case Key'],
         'in': [DEMO_UNBOXED['name']]},
        {'ts': t - 20 * 60, 'description': 'Unlocked a container', 'out': ['Revolution Case', 'Revolution Case Key'],
         'in': [DEMO_UNBOXED_2['name']]},
        {'ts': t - 25 * 60, 'description': 'Unlocked a container', 'out': ['Paris 2023 Legends Sticker Capsule'],
         'in': [DEMO_V11[0]['name']]},
        {'ts': t - 26 * 60, 'description': 'Unlocked a container', 'out': ['Genesis Terminal'],
         'in': [DEMO_V11[1]['name']]},
        {'ts': t - 27 * 60, 'description': 'Unlocked a container', 'out': ['Paris 2023 Mirage Souvenir Package'],
         'in': [DEMO_V11[2]['name']]},
        {'ts': t - 2 * 3600, 'description': 'Moved to Storage Unit', 'out': ['Kilowatt Case']},
        {'ts': t - 40 * 60, 'description': 'Earned a new rank and got a drop', 'out': [],
         'in': [DEMO_V13[1]['name']]},
        {'ts': t - 45 * 60, 'description': 'You traded with Skinport', 'out': [], 'in': [DEMO_V13[2]['name']]},
        {'ts': t - 55 * 60, 'description': 'You traded with FakeFriend', 'out': [], 'in': [DEMO_V13[3]['name']]},
        {'ts': t - 3 * 3600, 'description': 'You traded with FakeFriend',
         'out': ['Kilowatt Case'], 'in': [a['name']]},
    ] + steam.inv_events.get(sid, [])
    h = steam.histories.setdefault(sid, fake_history.demo(sid))
    h.add(kind='purchase', name='Revolution Case', new_id='40000000031', paid=52, ts=t - 4 * 3600)
    h.add(kind='purchase', name='Revolution Case Key', new_id='40000000032', paid=219, ts=t - 4 * 3600 + 60)
    h.add(kind='purchase', name='Paris 2023 Legends Sticker Capsule', new_id='40000000033', paid=35, ts=t - 5 * 3600)
    h.add(kind='purchase', name='Genesis Terminal', new_id='40000000034', paid=120, ts=t - 5 * 3600 + 60)
    h.add(kind='purchase', name='Paris 2023 Mirage Souvenir Package', new_id='40000000035', paid=180,
          ts=t - 5 * 3600 + 120)
    h.add(kind='purchase', name='MAC-10 | Sakura (Field-Tested)', new_id='40000000041', paid=260, ts=t - 6 * 3600)
    h.add(kind='sale', name='AK-47 | Redline (Field-Tested)', paid=1380, ts=t - 3600)
    h.add(kind='purchase', name=DEMO_V13[4]['name'], new_id=DEMO_V13[4]['assetid'], paid=450, ts=t - 90 * 60)
    return {'ok': True, 'steamid': sid}
