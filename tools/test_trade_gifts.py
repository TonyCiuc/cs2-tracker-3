#!/usr/bin/env python3
"""Gifts accepted by themselves (1 Nov 2026, owner: "an auto-accept trade
option ... on both accounts logged, ... only accept on one account, or not
accept at all ... through the settings menue"; he chose gifts only, from
anyone). steam/trade_offers.py against a scripted Steam, on a throwaway
Portfolio:
  * off by default: a gift pops up as any offer, nothing is accepted, nothing
    beyond GetTradeOffers is sent;
  * switched on per account, only while "Read my signed-in Steam pages by
    themselves" is on (the route says why not otherwise);
  * a gift (you give nothing, you get something): read again with the
    documented GetTradeOffer, then the offer page's Accept, sent with the
    account's sign-in (its sessionid, serverid 1, the offer, the partner, the
    offer page as Referer); "Gift from ... accepted by itself" pops up in
    place of "New trade offer", and its accepted state doesn't pop up again;
    Settings lists it;
  * an offer that asks for any of your items: never read again, never
    accepted, just its usual alert; a gift that changed (now asks for an
    item, no longer active): left to you, said why; Steam not answering:
    asked again on the next checks, said after three; Steam wanting it
    confirmed in its app: said; an expired sign-in: said;
  * an account switched off: its gifts wait; at most 20 an hour an account.

    python -X utf8 tools/test_trade_gifts.py
"""
import atexit
import base64
import json
import os
import shutil
import sys
import tempfile
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='tradegifts-')
atexit.register(shutil.rmtree, TMP, True)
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
from steam import authfetch, sessions, trade_offers as to  # noqa: E402

A, B = '76561190000000001', '76561190000000002'
PARTNER = 76561190000004321
c = db.connect()
with c:
    for sid in (A, B):
        c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                  "VALUES (?, ?, 'active', ?, 1, 1)", (sid, 'acct' + sid[-1], int(sid == B)))
c.close()
enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip('=')
TOK = {sid: f"{enc({'typ': 'JWT', 'alg': 'EdDSA'})}.{enc({'sub': sid, 'aud': ['web']})}.c2lnbmF0dXJl" for sid in (A, B)}
for sid in (A, B):
    sessions.save_session(f'{sid}%7C%7C{TOK[sid]}', 'sess' + sid[-1])
authfetch.set_signed_in_auto(False)

T = http.ScriptedTransport()
http.set_transport(T)


def call(method, path, body=None):
    raw = json.dumps(body).encode() if body is not None else b''
    st, hdrs, out = pfapp.dispatch(method, path, raw, {'Content-Type': 'application/json'})
    return st, json.loads(out)


def offer(oid, state=2, give=(), get=('2', '3')):
    return {'tradeofferid': oid, 'accountid_other': PARTNER - 76561197960265728, 'message': '',
            'expiration_time': NOW[0] + 14 * 86400, 'trade_offer_state': state, 'is_our_offer': False,
            'time_created': NOW[0] - 60, 'time_updated': NOW[0], 'escrow_end_date': 0,
            'items_to_give': [{'appid': 730, 'contextid': '2', 'assetid': a, 'classid': 'c' + a, 'instanceid': '0',
                               'amount': '1'} for a in give],
            'items_to_receive': [{'appid': 730, 'contextid': '2', 'assetid': a, 'classid': 'c' + a, 'instanceid': '0',
                                  'amount': '1'} for a in get]}


DESC = [{'appid': 730, 'classid': 'c' + a, 'instanceid': '0', 'market_hash_name': n} for a, n in
        (('1', 'AK-47 | Redline (Field-Tested)'), ('2', 'Recoil Case'), ('3', 'Kilowatt Case'))]
ACCEPT = 'https://steamcommunity.com/tradeoffer/'


def offers(*received):
    T.reset('GET', to.URL)
    T.add('GET', to.URL, body={'response': {'trade_offers_received': list(received), 'trade_offers_sent': [], 'descriptions': DESC}})


def one(o):
    T.reset('GET', to.ONE_URL)
    T.add('GET', to.ONE_URL, body={'response': {'offer': o}})


def accepts(status=200, body=None):
    T.reset('POST', ACCEPT)
    T.add('POST', ACCEPT, status=status, body=body if body is not None else {'tradeid': '777'})


def sent(since, method=None, prefix=''):
    return [x for x in T.calls[since:] if (method is None or x[0] == method) and x[1].startswith(prefix)]


def kinds(prefix):
    return [(a['kind'], a['title']) for a in alerts.pending() if a['ref'].startswith(prefix)]


print('off by default')
offers(offer('701'))
one(offer('701'))
accepts()
n = len(T.calls)
r = to.sync_account(B, by_button=True)
chk('a gift: its usual alert, nothing accepted, only GetTradeOffers sent', r['ok'] and kinds('701') == [
    ('trade_offer', 'New trade offer from …4321')] and [x[1].split('?')[0] for x in T.calls[n:]] == [to.URL], T.calls[n:])

print('switched on per account')
st, j = call('POST', '/api/trade_offers/auto_gift', {'steamid': B, 'on': True})
chk('not while "read by themselves" is off: said why', st == 400 and 'Read my signed-in Steam pages by themselves' in j.get('error', ''), (st, j))
authfetch.set_signed_in_auto(True)
st, j = call('POST', '/api/trade_offers/auto_gift', {'steamid': B, 'on': True})
chk('on for one account', st == 200 and j['data']['trade_offers']['accounts'][B]['auto_gift'] is True
    and j['data']['trade_offers']['accounts'][A]['auto_gift'] is False, j.get('data', {}).get('trade_offers'))
st, j = call('POST', '/api/trade_offers/auto_gift', {'steamid': '76561190000009999', 'on': True})
chk('an account not in the Portfolio: refused', st == 400, st)

print('a gift')
NOW[0] += 120
offers(offer('702'))
one(offer('702'))
accepts()
n = len(T.calls)
r = to.sync_account(B)
gets = sent(n, 'GET', to.ONE_URL)
posts = sent(n, 'POST', ACCEPT)
chk('read again with GetTradeOffer (that offer, the sign-in\'s token)', len(gets) == 1 and 'tradeofferid=702' in gets[0][1]
    and f'access_token={TOK[B]}' in gets[0][1], gets)
chk('... then its Accept', len(posts) == 1 and posts[0][1] == ACCEPT + '702/accept', posts)
form = dict(urllib.parse.parse_qsl((posts[0][3] or b'').decode(), keep_blank_values=True)) if posts else {}
hdr = posts[0][2] if posts else {}
chk('... with the sessionid, serverid 1, the offer, the partner', form == {'serverid': '1', 'tradeofferid': '702',
    'partner': str(PARTNER), 'captcha': '', 'sessionid': 'sess2'}, form)
chk('... the offer page as Referer, the sign-in cookie', hdr.get('Referer') == 'https://steamcommunity.com/tradeoffer/702/'
    and f'sessionid=sess2' in hdr.get('Cookie', '') and 'steamLoginSecure=' in hdr.get('Cookie', ''), hdr)
got = kinds('702')
chk('"accepted by itself" pops up, not "New trade offer"', got == [('trade_gift', 'Gift from …4321 accepted by itself')], got)
a = next(a for a in alerts.pending() if a['ref'] == '702:accepted')
chk('... what you got', a['body'].startswith('You got 2 items'), a['body'])
NOW[0] += 120
offers(offer('702', state=3))
n = len(T.calls)
to.sync_account(B)
chk('its accepted state doesn\'t pop up again, and it isn\'t accepted twice', kinds('702') == got and not sent(n, 'POST'), kinds('702'))
st, j = call('GET', '/api/accounts')
log = j['data']['trade_offers']['auto_log']
chk('Settings lists it', log and log[0]['offer_id'] == '702' and log[0]['outcome'] == 'accepted'
    and log[0]['get'] == ['Recoil Case', 'Kilowatt Case'], log[:1])

print('never what asks for your items')
NOW[0] += 120
offers(offer('703', give=('1',)))
n = len(T.calls)
to.sync_account(B)
chk('an offer asking for an item: not read again, not accepted, its usual alert', not sent(n, 'GET', to.ONE_URL)
    and not sent(n, 'POST') and kinds('703') == [('trade_offer', 'New trade offer from …4321')], kinds('703'))
NOW[0] += 120
offers(offer('704'))
one(offer('704', give=('1',)))
n = len(T.calls)
to.sync_account(B)
chk('a gift that now asks for an item: left to you, said why', not sent(n, 'POST')
    and ('trade_gift', 'Gift from …4321 not accepted: it now asks for your items') in kinds('704'), kinds('704'))
NOW[0] += 120
offers(offer('705'))
one(offer('705', state=6))
n = len(T.calls)
to.sync_account(B)
chk('... one no longer active: left, said', not sent(n, 'POST') and any('canceled now' in t for _, t in kinds('705')), kinds('705'))

print('when Steam doesn\'t take it')
NOW[0] += 120
offers(offer('706'))
one(offer('706'))
accepts(status=500, body=b'{"strError": "There was an error accepting this trade offer (16)"}')
for k in range(3):
    NOW[0] += 120
    to.sync_account(B)
    if k < 2:
        chk(f'Steam not answering ({k + 1}): asked again next time, nothing said yet', not any(x[0] == 'trade_gift' for x in kinds('706')),
            kinds('706'))
chk('... said after three tries', any(t.startswith('Gift from …4321 not accepted: not accepted after 3 tries') for _, t in kinds('706')), kinds('706'))
NOW[0] += 120
n = len(T.calls)
to.sync_account(B)
chk('... and not tried a fourth time', not sent(n, 'POST'))
NOW[0] += 120
offers(offer('709'))
one(offer('709'))
accepts()
keep = authfetch.background_held
authfetch.background_held = lambda: True            # the app's own Steam allowance holds the accept
for _ in range(4):
    NOW[0] += 120
    to.sync_account(B)
authfetch.background_held = keep
chk('held by the app\'s own allowance: not a try, nothing said', not any(x[0] == 'trade_gift' for x in kinds('709')), kinds('709'))
NOW[0] += 120
to.sync_account(B)
chk('... accepted once it isn\'t', ('trade_gift', 'Gift from …4321 accepted by itself') in kinds('709'), kinds('709'))
NOW[0] += 120
offers(offer('707'))
one(offer('707'))
accepts(body={'needs_mobile_confirmation': True, 'tradeofferid': '707'})
to.sync_account(B)
chk('Steam wanting it confirmed in its app: said', ('trade_gift', 'Gift from …4321 not accepted: Steam wants it confirmed in the Steam app')
    in kinds('707'), kinds('707'))

print('which accounts, how many')
NOW[0] += 120
offers(offer('708'))
one(offer('708'))
accepts()
n = len(T.calls)
to.sync_account(A)
chk('an account switched off: its gift waits', not sent(n, 'POST') and kinds('708') == [('trade_offer', 'New trade offer from …4321')], kinds('708'))
NOW[0] += 3600
offers(*[offer(str(800 + k)) for k in range(22)])
T.reset('GET', to.ONE_URL)
for k in range(22):
    T.add('GET', to.ONE_URL, body={'response': {'offer': offer(str(800 + k))}})
accepts()
n = len(T.calls)
to.sync_account(B)
chk('at most 20 an hour an account', len(sent(n, 'POST')) == 20, len(sent(n, 'POST')))
NOW[0] += 3700
n = len(T.calls)
to.sync_account(B)
chk('... the rest the next hour', len(sent(n, 'POST')) == 2, len(sent(n, 'POST')))
st, j = call('POST', '/api/trade_offers/auto_gift', {'steamid': B, 'on': False})
chk('switched off again', st == 200 and j['data']['trade_offers']['accounts'][B]['auto_gift'] is False)

print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
