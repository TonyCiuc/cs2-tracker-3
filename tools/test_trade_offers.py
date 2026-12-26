#!/usr/bin/env python3
"""Full build, Step 5 (19 Oct 2026): trade offer alerts (steam/trade_offers.py)
against a scripted Steam Web API, on a throwaway Portfolio.

Checks:
  * the account the Steam Web API key belongs to is checked with the key; an
    account signed in on the web with its access token, but by itself only
    while "Read my signed-in Steam pages by themselves" is on (a button press
    always may); neither the key nor the token is kept in the request log;
  * a new incoming offer pops up once, both sides counted and priced where a
    price is known, with "Open trade on Steam" (an https link to the offer);
    an offer you sent doesn't; a change of state (accepted) pops up once;
  * an offer in escrow, and copies a Storage Units read says are trade
    protected, say "tradable now" once their date passes: one alert per
    account per day, however many copies;
  * the checks use the Steam Web API's own limit, not the hourly Steam
    budget: none of it is counted there, and a used-up budget doesn't stop
    them (owner, 19 Oct, after the live budget ran out by 16:20);
  * the routes: status in /api/accounts, Check now, whose key it is;
  * the Web API only read (GetTradeOffers, GetTradeOffer); the one act is a
    gift's Accept (tools/test_trade_gifts.py), nothing declines or sends.

    python -X utf8 tools/test_trade_offers.py
"""
import atexit
import base64
import json
import os
import re
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='tradeoffers-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import clock, db, http, vault  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


NOW = [1792396800]
clock.now = lambda: NOW[0]
db.init()
vault.ensure()
import app as pfapp  # noqa: E402
from portfolio import alerts  # noqa: E402
from steam import authfetch, sessions, trade_history, trade_offers as to  # noqa: E402

A, B = '76561190000000001', '76561190000000002'
PARTNER = 76561190000004321
c = db.connect()
with c:
    for sid in (A, B):
        c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                  "VALUES (?, ?, 'active', ?, 1, 1)", (sid, 'acct' + sid[-1], int(sid == A)))
c.close()
KEY = 'ABCDEF0123456789ABCDEF0123456789'
trade_history.save_key(KEY)
to.set_owner(A)
enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip('=')
TOKEN = f"{enc({'typ': 'JWT', 'alg': 'EdDSA'})}.{enc({'sub': B, 'aud': ['web']})}.c2lnbmF0dXJl"
sessions.save_session(f'{B}%7C%7C{TOKEN}', 'sess1')
authfetch.set_signed_in_auto(False)

T = http.ScriptedTransport()
http.set_transport(T)


def call(method, path, body=None):
    raw = json.dumps(body).encode() if body is not None else b''
    st, hdrs, out = pfapp.dispatch(method, path, raw, {'Content-Type': 'application/json'})
    return st, json.loads(out)


def offer(oid, state, incoming=True, give=('1',), get=('2', '3'), escrow=0):
    return {'tradeofferid': oid, 'accountid_other': PARTNER - 76561197960265728, 'message': 'hi',
            'expiration_time': NOW[0] + 14 * 86400, 'trade_offer_state': state, 'is_our_offer': not incoming,
            'time_created': NOW[0] - 60, 'time_updated': NOW[0], 'escrow_end_date': escrow,
            'items_to_give': [{'appid': 730, 'contextid': '2', 'assetid': a, 'classid': 'c' + a, 'instanceid': '0',
                               'amount': '1'} for a in give],
            'items_to_receive': [{'appid': 730, 'contextid': '2', 'assetid': a, 'classid': 'c' + a, 'instanceid': '0',
                                  'amount': '1'} for a in get]}


DESC = [{'appid': 730, 'classid': 'c' + a, 'instanceid': '0', 'market_hash_name': n} for a, n in
        (('1', 'AK-47 | Redline (Field-Tested)'), ('2', 'Recoil Case'), ('3', 'Kilowatt Case'), ('9', 'Fracture Case'))]


def reply(received=(), sent=()):
    T.reset('GET', to.URL)
    T.add('GET', to.URL, body={'response': {'trade_offers_received': list(received), 'trade_offers_sent': list(sent),
                                            'descriptions': DESC}})


print('who is checked, and with what')
reply([offer('501', 2)], [offer('601', 2, incoming=False)])
r = to.sync_account(A)
url = T.calls[-1][1]
chk("the key's account is checked with the key", r['ok'] and r['how'] == 'key' and f'key={KEY}' in url
    and 'access_token' not in url and T.calls[-1][0] == 'GET', r)
n = len(T.calls)
r = to.sync_account(B)
chk('a web sign-in is not used by itself while the switch is off, and nothing is sent',
    not r['ok'] and r['message'] == authfetch.AUTO_OFF_TEXT and len(T.calls) == n, r)
r = to.sync_account(B, by_button=True)
chk('a button press may use it: the access token', r['ok'] and r['how'] == 'sign-in'
    and f'access_token={TOKEN}' in T.calls[-1][1] and 'key=' not in T.calls[-1][1], r)
authfetch.set_signed_in_auto(True)
chk('... and so may the job once the switch is on', to.sync_account(B)['ok'])
authfetch.set_signed_in_auto(False)
c = db.connect()
logged = json.dumps([list(map(str, r)) for r in c.execute('SELECT * FROM request_log')])
c.close()
chk('neither the key nor the token is in the request log', KEY not in logged and TOKEN not in logged
    and TOKEN.split('.')[1] not in logged)

print('alerts')
got = [a for a in alerts.pending() if a['kind'] == 'trade_offer']
chk('a new incoming offer pops up once per account that sees it', len(got) == 1 and got[0]['ref'] == '501', got)
a = got[0]
chk('... from whom, both sides counted, "Open trade on Steam"',
    a['title'] == 'New trade offer from …4321' and a['body'].startswith('You give 1 item (')
    and ', you get 2 items (' in a['body'] and a['url'] == 'https://steamcommunity.com/tradeoffer/501/'
    and a['url_label'] == 'Open trade on Steam', a)
chk('an offer you sent does not pop up', not any(x['ref'] == '601' for x in alerts.pending()))
reply([offer('501', 2)])
to.sync_account(A)
chk('the same offer again: no second alert', len([x for x in alerts.pending() if x['kind'] == 'trade_offer']) == 1)
reply([offer('501', 3)])
to.sync_account(A)
st = [x for x in alerts.pending() if x['kind'] == 'trade_state']
chk('accepted: one alert', len(st) == 1 and st[0]['title'] == 'Trade offer from …4321: accepted', st)
to.sync_account(A)
chk('... once', len([x for x in alerts.pending() if x['kind'] == 'trade_state']) == 1)

print('tradable now')
reply([offer('502', 11, get=('9',), escrow=NOW[0] + 3600)])
to.sync_account(A)
named = {'inventory': [{'asset_id': f'h{i}', 'name': 'Sealed Genesis Terminal', 'tradable_after': NOW[0] + 7200}
                       for i in range(3)] + [{'asset_id': 'x1', 'name': 'Outside', 'tradable_after': NOW[0] + 7200,
                                              'outside': 'an unclaimed weekly drop choice'}],
         'units': [{'copies': [{'asset_id': 'u1', 'name': 'Recoil Case', 'tradable_after': NOW[0] + 3 * 86400}]}]}
to.watch_read(A, named)
chk('nothing is due yet', to.tradable_due() == 0)
NOW[0] += 8000
n = to.tradable_due()
tr = [x for x in alerts.pending() if x['kind'] == 'tradable']
chk("one alert for the day's copies (the escrow one and the 3 protected ones)",
    n == 1 and len(tr) == 1 and tr[0]['title'] == 'Fracture Case and 3 more are tradable now'
    and 'Sealed Genesis Terminal' in tr[0]['body'], tr)
chk('... an item the game keeps outside Steam is not watched', 'Outside' not in json.dumps(tr))
NOW[0] += 3 * 86400
n = to.tradable_due()
chk('a later day: its own alert', n == 1 and 'Recoil Case is tradable now' in
    [x['title'] for x in alerts.pending() if x['kind'] == 'tradable'])
chk('... and each only once', to.tradable_due() == 0)

print("the Steam Web API's own limit, not the hourly Steam budget (owner, 19 Oct)")
from core import budget, ratelimit  # noqa: E402
c = db.connect()
by_source = dict(c.execute("SELECT source, COALESCE(SUM(sent), 0) FROM request_log WHERE family='trade_offers' "
                           "GROUP BY source").fetchall())
c.close()
chk("each check is logged as the Steam Web API's, none in the Steam budget the price reads share",
    by_source.get('steam_webapi') == len([x for x in T.calls if x[1].startswith(to.URL)]) and 'steam' not in by_source,
    by_source)
lim = ratelimit.status('steam_webapi')
chk('... held to our own 600 an hour, far under the documented 100,000 a day',
    lim and int(lim['requests'] * 3600 / lim['per_s']) == 600, lim)
st = budget.status('steam')
hour = NOW[0] - NOW[0] % 3600
c = db.connect()
with c:
    c.execute("INSERT INTO request_log (hour_ts, source, family, sent) VALUES (?, 'steam', 'test_prices', ?)",
              (hour, st['left']))
c.close()
n = len(T.calls)
r = to.sync_account(A)
chk("with the hour's Steam budget used up, a check still goes", r['ok'] and len(T.calls) == n + 1
    and budget.status('steam')['left'] == 0, r)
c = db.connect()
with c:
    c.execute("DELETE FROM request_log WHERE family='test_prices'")
c.close()

print('the job and the routes')
reply([])
out = to.job()
chk('the job checks the key account, and leaves the web sign-in alone while the switch is off',
    out[A]['ok'] and not out[B]['ok'], out)
st, j = call('GET', '/api/accounts')
t = j['data'].get('trade_offers') or {}
chk('/api/accounts says when each was checked and whose key it is', t.get('owner') == A and t.get('key_saved')
    and t['accounts'][A]['last'] and KEY not in json.dumps(j) and TOKEN not in json.dumps(j), t)
st, j = call('POST', '/api/trade_offers/check', {})
chk('Check now checks every account (a button: the sign-in may be used)',
    st == 200 and j['data'][A]['ok'] and j['data'][B]['ok'], j)
st, j = call('POST', '/api/trade_offers/owner', {'steamid': B})
chk('the key can be said to be the other account\'s', st == 200 and to.owner() == B)
st, j = call('POST', '/api/trade_offers/owner', {'steamid': '123'})
chk('... not a stranger\'s', st == 400 and to.owner() == B)

print('reads; the only act is a gift\'s Accept (1 Nov 2026, tools/test_trade_gifts.py)')
src = open(os.path.join(ROOT, 'portfolio', 'steam', 'trade_offers.py'), encoding='utf-8').read()
methods = set(re.findall(r"http\.request\([^,]+,\s*[^,]+,\s*'([A-Z]+)'", src))
urls = set(re.findall(r"https://api\.steampowered\.com/[A-Za-z/0-9]+", src))
chk('the Web API: GETs only, to GetTradeOffers and GetTradeOffer', methods == {'GET'}
    and urls == {'https://api.steampowered.com/IEconService/GetTradeOffers/v1/',
                 'https://api.steampowered.com/IEconService/GetTradeOffer/v1/'}, (methods, urls))
posts = re.findall(r"authfetch\.post\(\s*steamid,\s*([A-Z_]+)\.format", src)
chk('one POST: the Accept of a gift; nothing declines, cancels or sends an offer', posts == ['ACCEPT_URL']
    and "ACCEPT_URL = 'https://steamcommunity.com/tradeoffer/{id}/accept'" in src
    and not re.search(r'Decline|Cancel|/new/send|/decline|/cancel', src.split('# ── gifts accepted by themselves')[1]), posts)

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all ok')
