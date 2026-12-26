#!/usr/bin/env python3
"""Platform redesign, step 5 (20 Oct 2026): the owner's acceptance test, on the
fakes (steam/fake.py; a Storage Units read as the reader names it), a
throwaway Portfolio, nothing sent anywhere.

  * a fresh install: no account -> /api/setup and /api/summary say so (the
    Connect card, no figures); Getting started lists every step;
  * QR sign-in -> the account; its inventory read -> every copy in the
    Portfolio once; the offer to read its Storage Units appears only now;
  * the Steam-client sign-in -> the offer says so; the read applied -> the
    stored copies count too, each asset once, and the offer goes;
  * marketplaces skipped, the primary kept -> setup done; a marketplace that
    can't be primary is refused;
  * a second account added to that setup: the earlier one's steps stay done,
    the new one is offered its Storage Units after its inventory read ("Not
    now" hides the offer for that account only);
  * removing an account takes its holdings out of every total (57); signing it
    in again brings them back (88).

    python -X utf8 tools/test_new_account_e2e.py
"""
import atexit
import base64
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='newacct-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
os.environ.pop('TRACK2P_FAKE_GC', None)
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import db, http, vault  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
vault.ensure()
import app as pfapp  # noqa: E402
from portfolio import holdings, storage_apply  # noqa: E402
from steam import fake  # noqa: E402

FS = fake.FakeSteam(polls_waiting=0, polls_scanned=0)
http.set_transport(FS)
A, B = '76561190000000001', '76561190000000002'


def call(method, path, body=None):
    raw = json.dumps(body).encode() if body is not None else b''
    st, _, out = pfapp.dispatch(method, path, raw, {'Content-Type': 'application/json'})
    return st, json.loads(out)


def get(path):
    st, j = call('GET', path)
    assert st == 200, (path, st, j)
    return j['data']


def jwt(claims):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip('=')   # noqa: E731
    return f"{enc({'typ': 'JWT', 'alg': 'EdDSA'})}.{enc(claims)}.c2lnbmF0dXJlLWZha2U"


def sign_in(kind=None, sid=None):
    st, j = call('POST', '/api/steam/qr/start', {'for': kind} if kind else {})
    if kind == 'storage':
        FS.override('PollAuthSessionStatus', 200, {'response': {'refresh_token': jwt(
            {'iss': 'steam', 'sub': sid, 'aud': ['client', 'web', 'renew', 'derive'], 'exp': 1808000000})}}, times=1)
    st, j = call('GET', '/api/steam/qr/poll?handle=' + j['data']['handle'])
    return j['data']


def copies(sid=None):
    c = db.connect()
    try:
        rows = c.execute('SELECT a.steamid, a.asset_id FROM holding_assets a WHERE ' + holdings.HELD
                         + (' AND a.steamid=?' if sid else ''), (sid,) if sid else ()).fetchall()
    finally:
        c.close()
    return [tuple(r) for r in rows]


def qty(sid=None):
    return sum(h['quantity'] for h in get('/api/holdings' + (f'?steamid={sid}' if sid else ''))['holdings'])


print('a fresh install')
s = get('/api/setup')
chk('no account: not connected, nothing done', not s['connected'] and not s['done']
    and [k for k, v in s['steps'].items() if not v['done']] == ['account', 'marketplaces', 'primary'], s)
chk('... the Storage Units step waits for an account', s['steps']['storage'] == {'done': True, 'offer': []})
sm = get('/api/summary')
chk('Home: not connected (the Connect card), no holdings', sm['connected'] is False and sm['coverage']['of'] == 0, sm)
chk('Portfolio: no holdings', get('/api/holdings')['holdings'] == [])

print('sign in, then the inventory read')
d = sign_in()
chk('the QR sign-in adds the account', d.get('state') == 'done' and get('/api/accounts')['accounts'][0]['steamid'] == A, d)
s = get('/api/setup')
chk('connected; the Storage Units offer waits for the inventory read', s['connected'] and s['steps']['account']['done']
    and s['steps']['storage']['offer'] == [], s['steps'])
st, j = call('POST', '/api/inventory/sync', {})
res = j['data']['results'] if st == 200 else []
chk('the inventory is read', st == 200 and res and all(r['ok'] for r in res), j)
inv = copies(A)
chk('every copy is in the Portfolio once', inv and len(inv) == len(set(inv)) and qty(A) == len(inv), (len(inv), qty(A)))
s = get('/api/setup')
offer = s['steps']['storage']['offer']
chk('now Getting started offers its Storage Units (not signed in for them yet)',
    [(o['steamid'], o['signed_in']) for o in offer] == [(A, False)], offer)
chk('Home is connected', get('/api/summary')['connected'] is True)

print('Storage Units')
d = sign_in('storage', A)
chk('the Steam-client sign-in', d.get('state') == 'done', d)
chk('... the offer says it is signed in', [o['signed_in'] for o in get('/api/setup')['steps']['storage']['offer']] == [True])
c = db.connect()
with c:
    rid = c.execute("INSERT INTO storage_reads (steamid, at, status) VALUES (?, 1, 'read')", (A,)).lastrowid
c.close()


def cp(aid, name, fl=None, seed=None):
    return {'asset_id': aid, 'name': name, 'why': None, 'float': fl, 'paint_seed': seed, 'def_index': 1,
            'paint_index': 1, 'tradable_after': None}


READ = {'units': [{'unit_id': 'U1', 'name': 'Cases', 'item_count': 3, 'loaded': 3, 'error': None, 'copies': [
    cp('st1', 'Revolution Case'), cp('st2', 'Revolution Case'), cp('st3', 'AK-47 | Redline (Field-Tested)', 0.2, 7)]}],
    'inventory': [], 'unknown': []}
rep = storage_apply.apply(A, rid, READ, price_now=lambda name: (1.0, 'GBP'))
allc = copies(A)
chk('the read is applied: the stored copies count too', rep.get('added') == 3 and len(allc) == len(inv) + 3, rep)
chk('... each asset once', len(allc) == len(set(allc)) and qty(A) == len(allc), (len(allc), qty(A)))
s = get('/api/setup')
chk('the offer goes', s['steps']['storage'] == {'done': True, 'offer': []}, s['steps']['storage'])

print('marketplaces and the primary one')
st, j = call('POST', '/api/markets/primary', {'id': 'steam'})
chk('Steam cannot be the primary marketplace (credit is not cash)', st == 400, j)
st, j = call('POST', '/api/setup/skip', {'step': 'marketplaces'})
chk('marketplaces skipped', st == 200 and j['data']['steps']['marketplaces']['done'] and not j['data']['done'])
st, j = call('POST', '/api/setup/skip', {'step': 'primary'})
chk('the primary step cannot be skipped, only chosen', st == 400)
st, j = call('POST', '/api/markets/primary', {'id': 'skinport'})
chk('the primary kept (Skinport)', st == 200 and j['data']['primary'] == 'skinport')
s = get('/api/setup')
chk('setup done', s['done'], s['steps'])
chk('/api/marketplaces names the primary', get('/api/marketplaces')['primary'] == 'skinport')

print('a second account, added later')
d = sign_in()
chk('it signs in', d.get('state') == 'done' and len(get('/api/accounts')['accounts']) == 2, d)
s = get('/api/setup')
chk("the first account's steps stay done; nothing offered before its inventory read", s['done'], s['steps'])
call('POST', '/api/inventory/sync', {})
invb = copies(B)
s = get('/api/setup')
chk('after its read: its Storage Units are offered, only for it', invb
    and [o['steamid'] for o in s['steps']['storage']['offer']] == [B] and not s['done'], s['steps']['storage'])
st, j = call('POST', '/api/setup/skip', {'step': 'storage', 'steamid': B})
chk('"Not now" hides it for that account', st == 200 and j['data']['done'], j['data']['steps']['storage'])
both = qty()
chk('both accounts count', both == qty(A) + qty(B) and qty(B) == len(invb), (both, qty(A), qty(B)))

print('remove an account, sign it in again')
worth0 = get('/api/summary')
st, j = call('POST', '/api/accounts/remove', {'steamid': B})
chk('removed', st == 200, j)
chk('its holdings count nowhere: Portfolio, Home', qty() == qty(A) and get('/api/summary')['coverage']['of']
    < worth0['coverage']['of'], (qty(), qty(A)))
tok = get('/api/tokens')
chk('... nor in Tokens', all(r['steamid'] != B for r in tok['ledger']['redemptions'] if r['where']['state'] == 'by_name'))
chk('... but stay stored', len(copies(B)) == len(invb))
FS.next_account = 2                          # the fake's second account: B again
d = sign_in()
chk('signed in again', d.get('state') == 'done' and B in [a['steamid'] for a in get('/api/accounts')['accounts']], d)
chk('its holdings are back', qty() == both and get('/api/summary')['coverage']['of'] == worth0['coverage']['of'],
    (qty(), both))

print()
print('FAILED: ' + ', '.join(fails) if fails else 'all ok')
sys.exit(1 if fails else 0)
