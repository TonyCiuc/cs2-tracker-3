#!/usr/bin/env python3
"""Security checks for the merged app (spec .scratch/portfolio-merge Q13/Q22):
what a hostile web page in the same browser can and cannot do, the encrypted
key store, keys never echoed or logged, signed-in background reads off by
default, and no code that can act on a Steam account.

Offline: urlopen blocked, the tracker DB is a copy, the key store and the
Portfolio data folder are temp folders, a real local server on a free port.

    python -X utf8 tools/test_security.py
"""
import http.client
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SENT = []


def _no_net(req, *a, **k):
    SENT.append(getattr(req, 'full_url', req))
    raise OSError('network blocked in test_security')


urllib.request.urlopen = _no_net
TMP = tempfile.mkdtemp(prefix='sec-')
COPY = os.path.join(TMP, 'copy.db')
_s = sqlite3.connect(f'file:{os.path.join(ROOT, "cs2tracker.db")}?mode=ro', uri=True)
_d = sqlite3.connect(COPY)
_s.backup(_d)
_s.close()
_d.close()
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets'),
                   'CS2T_SPEED_DIR': TMP, 'TRACK2P_FAKE_STEAM': '1'})
os.chdir(ROOT)
sys.path.insert(0, os.path.join(ROOT, 'app'))
import server  # noqa: E402

server.DB_PATH = COPY
fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


server.pf_bridge.load()
server.wire_portfolio()
srv = server.http.server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()


def req(method, path, body=None, headers=None):
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=20)
    h = {'Host': f'localhost:{PORT}', **(headers or {})}
    c.request(method, path, body=body, headers=h)
    r = c.getresponse()
    data = r.read()
    out = (r.status, {k.lower(): v for k, v in r.getheaders()}, data)
    c.close()
    return out


print('1. A HOSTILE WEB PAGE IN THE SAME BROWSER')
st, h, _ = req('GET', '/api/speed')
chk('the tracker answers its own page', st == 200)
chk('...without Access-Control-Allow-Origin, so other sites cannot read its data',
    'access-control-allow-origin' not in h, h.get('access-control-allow-origin'))
st, h, _ = req('OPTIONS', '/api/speed', headers={'Origin': 'https://evil.example',
                                                 'Access-Control-Request-Method': 'POST'})
chk('a CORS preflight grants nothing', 'access-control-allow-origin' not in h and st in (204, 200), st)
st, _, _ = req('GET', '/api/speed', headers={'Host': f'evil.example:{PORT}'})
chk('DNS rebinding (a foreign Host) is refused, tracker', st == 403, st)
st, _, _ = req('GET', '/pf/api/accounts', headers={'Host': f'evil.example:{PORT}'})
chk('DNS rebinding is refused, Portfolio too', st == 403, st)
st, _, _ = req('GET', '/api/speed', headers={'Host': f'127.0.0.1:{PORT}'})
chk('127.0.0.1 is accepted', st == 200, st)
st, _, _ = req('POST', '/api/speed', body='{"preset":"fast"}', headers={'Content-Type': 'text/plain'})
chk('a form-style POST (no JSON) cannot change Request speed', st == 403, st)
st, _, _ = req('POST', '/api/speed', body='{"preset":"fast"}',
               headers={'Content-Type': 'application/json', 'Origin': 'https://evil.example'})
chk('a POST from another origin cannot change Request speed', st == 403, st)
st, _, _ = req('POST', '/pf/api/marketplaces/key', body='{"id":"csfloat","fields":{"api_key":"X"}}',
               headers={'Content-Type': 'application/json', 'Origin': 'https://evil.example'})
chk('...nor save a key in the Portfolio', st == 403, st)
st, _, _ = req('POST', '/api/status', body='{}', headers={'Content-Type': 'application/json'})
chk("the tracker's own API stays GET-only", st == 405, st)
st, _, _ = req('GET', '/pf/../cs2tracker.db')
chk('no path escape out of the Portfolio web folder', st in (400, 404), st)

print('\n2. THE ENCRYPTED KEY STORE')
ks = server.keystore
# 18 Nov 2026: DPAPI exists only on Windows (app/keystore.py). On the Pi the files are plain JSON,
# owner-only, by design, so there the two encryption checks give way to the Pi's own: the folder 0700
# and every key file 0600, owned by the user the app runs as.
ON_WIN = os.name == 'nt'
if ON_WIN:
    chk('encrypted with DPAPI on this Windows PC', ks.encrypted())
else:
    print('  skip encrypted with DPAPI (Windows only; on the Pi the files are owner-only, checked below)')
chk('the folder is owner-only', ks.ensure() is True)
FAKE = 'FAKEkeyFORsecurityTEST0000000001'
st, _, _ = req('POST', '/pf/api/marketplaces/key', body=json.dumps({'id': 'csfloat', 'fields': {'api_key': FAKE}}),
               headers={'Content-Type': 'application/json'})
chk('a key saved through the page', st == 200, st)
raw = b''.join(open(os.path.join(ks.folder(), f), 'rb').read() for f in os.listdir(ks.folder()))
if ON_WIN:
    chk('is not readable on disk', FAKE.encode() not in raw)
else:
    import stat  # noqa: E402
    print('  skip is not readable on disk (Windows only: DPAPI)')
    modes = {f: stat.S_IMODE(os.stat(os.path.join(ks.folder(), f)).st_mode) for f in os.listdir(ks.folder())}
    chk('on the Pi: the key folder is 0700 and every key file 0600, owned by this user',
        stat.S_IMODE(os.stat(ks.folder()).st_mode) == 0o700 and modes and all(m == 0o600 for m in modes.values())
        and all(os.stat(os.path.join(ks.folder(), f)).st_uid == os.getuid() for f in modes),
        {f: oct(m) for f, m in modes.items()})
chk('the tracker reads it (shared entry)', server.csfloat_adapter._api_key() == FAKE if hasattr(server, 'csfloat_adapter')
    else __import__('csfloat_adapter')._api_key() == FAKE)
_, _, body = req('GET', '/pf/api/marketplaces')
chk('it is never sent back to the page', FAKE not in body.decode('utf-8', 'replace'))
from core import db as pfdb  # noqa: E402
c = pfdb.connect()
dump = '\n'.join(str(tuple(r)) for t in [x[0] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
                 for r in c.execute(f'SELECT * FROM "{t}"'))
c.close()
chk('...and is in no Portfolio database table (incl. the request log)', FAKE not in dump)
c2 = sqlite3.connect(COPY)
dump2 = '\n'.join(str(r) for r in c2.execute('SELECT key, data FROM cache'))
c2.close()
chk('...nor in the tracker database', FAKE not in dump2)
from core import redact  # noqa: E402
chk('a key in a URL is masked in every log line',
    FAKE not in redact.redact_text(f'GET https://api.waxpeer.com/v1/user?api={FAKE}&x=1'))

print('\n3. SIGNED-IN STEAM PAGES: NOT READ BY ITSELF UNTIL SWITCHED ON')
from core import scheduler  # noqa: E402
from steam import authfetch, jobs  # noqa: E402
chk('off by default', authfetch.signed_in_auto() is False)
scheduler._ctx.job = 'steam.market'
r = authfetch.get('76561190000000001', 'https://steamcommunity.com/market/myhistory/', 'market')
chk('a background job reading a signed-in page is held, nothing sent', r[2] == 'held' and 'switched off' in r.message,
    (r[2], r.message))
chk('the Market history, tokens, backfill and renewal jobs stand down',
    all('held' in (fn() or {}) for fn in (jobs.market_daily, jobs.tokens_daily, jobs.backfill, jobs.renew)))
scheduler._ctx.job = None
chk('a button press (not a job) is not held by the switch',
    authfetch.get('76561190000000001', 'https://steamcommunity.com/market/myhistory/', 'market')[2] != 'held'
    or 'switched off' not in (authfetch.get('76561190000000001', 'x', 'market').message or ''))
authfetch.set_signed_in_auto(True)
scheduler._ctx.job = 'steam.market'
chk('switched on, a job may read again', not authfetch.background_held())
scheduler._ctx.job = None
authfetch.set_signed_in_auto(False)

print('\n4. NOTHING CAN ACT ON A STEAM ACCOUNT')
ACT = re.compile(r'sellitem|buylisting|createbuyorder|cancelbuyorder|removelisting|tradeoffer|acceptoffer|'
                 r'sendoffer|/market/sell|/market/buy|mobileconf|ajaxsell|/market/remove', re.I)
READ_NAMES = re.compile(r'GetTradeOffers?\b', re.I)   # Steam's read methods (one offer, a list): named in notes elsewhere
hits = []
for base in ('portfolio', 'app'):
    for d, _, files in os.walk(os.path.join(ROOT, base)):
        if 'tests' in d.split(os.sep) or 'node_modules' in d.split(os.sep):   # npm packages: checked below
            continue
        for f in files:
            if f.endswith(('.py', '.js', '.html')) and os.path.join(d, f) != os.path.join(
                    ROOT, 'portfolio', 'steam', 'trade_offers.py'):                  # checked below
                for n, line in enumerate(open(os.path.join(d, f), encoding='utf-8', errors='replace'), 1):
                    if ACT.search(READ_NAMES.sub('', line)):
                        hits.append(f'{os.path.relpath(os.path.join(d, f), ROOT)}:{n}')
chk('no buy / sell / list / trade / confirm endpoint anywhere in the code', not hits, hits[:5])
# Full build, Step 5: reading your offers (IEconService/GetTradeOffers, its
# ETradeOfferState, the reply's tradeofferid) and a link to one for you to open are allowed, in
# steam/trade_offers.py only; anything else there is still a hit.
# 18 Nov 2026: the owner's "gifts accepted by themselves" (1 Nov, 5ba411b) added ONE action there: the
# Accept of an incoming offer that asks for none of your items, switched on per account. That one
# line is allowed by name, and pinned below: it is the only action address, sent in one place, after
# GetTradeOffer (one offer, read) checks again that it is still a gift. The link pattern no longer
# hides an action after the offer's id (it used to let /tradeoffer/{id}/accept through unseen).
READ_ONLY = re.compile(r"GetTradeOffers?\b|ETradeOfferState|'tradeofferid'|steamcommunity\.com/tradeoffer/(\{id\}|<id>)/(?![a-z])",
                       re.I)                                   # the reply's offer id field is read, never sent
TO = os.path.join(ROOT, 'portfolio', 'steam', 'trade_offers.py')
GIFT_ACCEPT = "ACCEPT_URL = 'https://steamcommunity.com/tradeoffer/{id}/accept'"
to_hits = [n for n, line in enumerate(open(TO, encoding='utf-8'), 1)
           if ACT.search(READ_ONLY.sub('', line)) and line.strip() != GIFT_ACCEPT]
to_src = open(TO, encoding='utf-8').read()
chk('trade offers are read by GET (GetTradeOffers, GetTradeOffer), a link for you to open, nothing else but the gift accept',
    not to_hits and set(re.findall(r"http\.request\([^,]+,\s*[^,]+,\s*'([A-Z]+)'", to_src)) == {'GET'}
    and set(re.findall(r'https://api\.steampowered\.com/\S+?(?=[\'"?])', to_src))
    == {'https://api.steampowered.com/IEconService/GetTradeOffers/v1/',
        'https://api.steampowered.com/IEconService/GetTradeOffer/v1/'}, to_hits)


def _body(src, name):
    """The text of def `name` in src, up to the next top-level def."""
    m = re.search(r'^def ' + name + r'\(.*?(?=^def |\Z)', src, re.S | re.M)
    return m.group(0) if m else ''


acc, still = _body(to_src, 'accept_gift'), _body(to_src, '_still_gift')
chk('the gift accept: the only Steam action address, sent from one place, only after the offer is read again',
    re.findall(r'https://steamcommunity\.com/tradeoffer/\{id\}/([a-z]+)', to_src) == ['accept']
    and to_src.count('authfetch.post(') == 1 and to_src.count('ACCEPT_URL') == 2
    and 0 < acc.find('_still_gift(') < acc.find('if not ok:') < acc.find('authfetch.post(steamid, ACCEPT_URL'),
    (acc.find('_still_gift('), acc.find('authfetch.post(')))
chk('...and the read refuses an offer that asks for your items, that you sent, or that is no longer open',
    "if o.get('items_to_give'):\n        return False" in still and "if o.get('is_our_offer'):\n        return False" in still
    and "if o.get('trade_offer_state') != 2:\n        return False" in still)
# The Storage Units reader drives steam-user + globaloffensive, which can trade: it may
# touch only these of their methods and properties, and never by a computed name.
GC_ALLOWED = {'client': {'logOn', 'logOff', 'setPersona', 'gamesPlayed', 'on', 'steamID'},
              'csgo': {'on', 'inventory', 'getCasketContents', 'inspectItem'},
              'emitter': {'once', 'removeListener'}}
js = open(os.path.join(ROOT, 'portfolio', 'gc', 'read_storage.js'), encoding='utf-8').read()
used = set(re.findall(r'\b(client|csgo|emitter)\.([A-Za-z_]\w*)', js))
odd = sorted(f'{o}.{m}' for o, m in used if m not in GC_ALLOWED[o])
odd += [f'{o}[...]' for o in GC_ALLOWED if re.search(r'\b' + o + r'\s*\[', js)]
chk('the Storage Units reader uses only reading methods of the Steam libraries', not odd and used, odd)

print('\n5. WHAT CHANGED SINCE THE FIRST REVIEW (re-test before go-live)')
J = {'Content-Type': 'application/json'}
# platform step 2: someone else's account is watched (never in the Portfolio), not added
st, _, b = req('POST', '/pf/api/watched', json.dumps({'action': 'add', 'id': '<script>alert(1)</script>'}), J)
chk('a watched account needs a real SteamID64 or profile link', st == 400 and b'<script>' not in b, (st, b[:80]))
st, _, _ = req('POST', '/pf/api/watched', json.dumps({'action': 'add', 'id': '76561198000000777'}),
               {**J, 'Origin': 'https://evil.example'})
chk('...and cannot be added from another site', st == 403, st)
for i in range(20):
    req('POST', '/pf/api/watched', json.dumps({'action': 'add', 'id': f'765611980000008{i:02d}', 'name': f'p{i}'}), J)
st, _, b = req('POST', '/pf/api/watched', json.dumps({'action': 'add', 'id': '76561198000000899'}), J)
chk('a 21st watched account is refused (at most 20)', st == 400 and b'at most 20' in b, (st, b[:80]))
st, _, _ = req('POST', '/pf/api/accounts/add_public', json.dumps({'id': '76561198000000777'}), J)
chk('"add a public account" is gone', st == 404, st)
st, _, b = req('GET', '/pf/api/accounts')
chk('the accounts list carries no token or cookie', st == 200 and not re.search(rb'refresh_token|steamLoginSecure|sessionid', b))
for p in ('/api/inv/summary', '/api/inv/edit', '/api/inv/sell', '/api/archive/coverage', '/api/asset/refresh'):
    st, _, _ = req('GET', p)
    if st != 404:
        break
chk('the old Portfolio routes are gone (404)', st == 404, (p, st))
st, _, b = req('GET', '/api/diag')
chk('Diagnostics answers, and never with a key value', st == 200 and FAKE.encode() not in b
    and b'"csfloat": true' in b.replace(b'":true', b'": true'), (st, b[:120]))
chk('only localhost names are allowed unless CS2T_ALLOWED_HOSTS says otherwise',
    server.Handler.LOCAL_HOSTS == ('localhost', '127.0.0.1', '[::1]', '::1') if not os.environ.get('CS2T_ALLOWED_HOSTS')
    else True, server.Handler.LOCAL_HOSTS)

print('\n6. NOTHING LEFT THIS MACHINE')
chk('no real network request was attempted', SENT == [], SENT[:3])

srv.shutdown()
shutil.rmtree(TMP, ignore_errors=True)
print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('SECURITY VERIFIED')
