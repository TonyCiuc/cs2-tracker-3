#!/usr/bin/env python3
"""Full build, Step 1 (19 Oct 2026): the foundations.

Builds a throwaway Portfolio data folder and checks:
  * migration 25: the new tables and holding_assets.storage_unit_id;
  * alerts (portfolio/alerts.py): one per (kind, ref), only https links, seen
    marks them, "Needs you" lists them without changing its total (the Changes
    badge), and the routes answer the same;
  * the Steam-client sign-in: begin_qr asks Steam for platform 1 (no website),
    the token is kept in steam_client_auth.json and never in a reply; a token
    without the 'client' audience is refused; sign-out forgets it; the web
    sign-in is untouched;
  * the Storage Units reader (steam/storage_read.py) through the fake helper
    (portfolio/gc/fake_read.py): the token goes on stdin only (the fake stops
    if it sees it in argv or env); a full read is complete; a unit that loads
    short is not; "close CS2" and a refused token come back as codes (a refused
    token marks the sign-in); a button read runs in the background, records one
    storage_reads row, the unit list and the raw reply (gzipped);
  * without node and without the fake, a read is refused with a plain reason.

    python -X utf8 tools/test_storage_foundations.py
"""
import atexit
import base64
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='storfound-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
os.environ.pop('TRACK2P_FAKE_GC', None)
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import db, http  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
import app as pfapp  # noqa: E402
from portfolio import alerts, confirmations  # noqa: E402
from steam import auth, fake, storage_read  # noqa: E402
from core import vault  # noqa: E402

vault.ensure()
A = '76561190000000001'


def call(method, path, body=None):
    raw = json.dumps(body).encode() if body is not None else b''
    st, hdrs, out = pfapp.dispatch(method, path, raw, {'Content-Type': 'application/json'})
    return st, json.loads(out)


print('migration 25')
conn = db.connect()
tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
cols = {r[1] for r in conn.execute('PRAGMA table_info(holding_assets)')}
conn.close()
chk('the new tables exist', {'storage_units', 'storage_reads', 'trade_offers', 'snipe_targets', 'snipe_hits',
                             'alerts'} <= tables, sorted(tables))
chk('holding_assets has storage_unit_id', 'storage_unit_id' in cols)
chk('schema is 25 or later', db.schema_version() >= 25, db.schema_version())

print('alerts')
before = confirmations.needs()
a1 = alerts.add('trade_offer', 'o1', 'New trade offer from Bob', 'You give 1, you get 2',
                'https://steamcommunity.com/tradeoffer/1/', 'Open trade on Steam', steamid=A)
again = alerts.add('trade_offer', 'o1', 'New trade offer from Bob')
bad = alerts.add('snipe', 'h1', 'Good buy', url='javascript:alert(1)')
chk('an alert is recorded once per (kind, ref)', a1 and again is None, (a1, again))
p = alerts.pending()
chk('pending lists both, newest first', [x['ref'] for x in p] == ['h1', 'o1'], [x['ref'] for x in p])
chk('only https links are kept', next(x for x in p if x['ref'] == 'h1')['url'] is None
    and next(x for x in p if x['ref'] == 'o1')['url'].startswith('https://'))
n = confirmations.needs()
k = next((x for x in n['kinds'] if x['key'] == 'alerts'), None)
chk('Needs you lists the alerts', k and k['count'] == 2 and k['counted'] is False, k)
chk("Needs you's total (the Changes badge) is unchanged", n['total'] == before['total'], (n['total'], before['total']))
st, j = call('GET', '/api/alerts')
chk('GET /api/alerts', st == 200 and len(j['data']['pending']) == 2)
st, j = call('POST', '/api/alerts/seen', {'ids': [a1]})
chk('POST /api/alerts/seen marks one', st == 200 and j['data']['seen'] == 1 and alerts.count() == 1)
st, j = call('POST', '/api/alerts/seen', {'all': True})
chk('... or all', st == 200 and alerts.count() == 0)
st, j = call('GET', '/api/alerts?recent=1')
chk('recent still lists seen ones', st == 200 and len(j['data']['recent']) == 2)
st, j = call('POST', '/api/alerts/seen', {'ids': 'x'})
chk('a bad body is refused', st == 400)
try:
    alerts.add('nonsense', 'x', 't')
    chk('an unknown kind is refused', False)
except ValueError:
    chk('an unknown kind is refused', True)

print('Steam-client sign-in')


def jwt(claims):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip('=')
    return f"{enc({'typ': 'JWT', 'alg': 'EdDSA'})}.{enc(claims)}.c2lnbmF0dXJlLWZha2U"


FS = fake.FakeSteam(polls_waiting=0, polls_scanned=0)
http.set_transport(FS)
web_before = vault.read_json(auth.AUTH_FILE)
st, j = call('POST', '/api/steam/qr/start', {'for': 'storage'})
chk('the storage sign-in starts', st == 200 and j['data']['handle'])
begin = [c for c in FS.calls if c[1].endswith('/BeginAuthSessionViaQR/v1/')][-1]
form = begin[3].decode()
chk('it asks for platform 1 (Steam client), with no website', 'platform_type=1' in form and 'website_id' not in form, form)
CLIENT_TOKEN = jwt({'iss': 'steam', 'sub': A, 'aud': ['client', 'web', 'renew', 'derive'], 'exp': 1808000000})
FS.override('PollAuthSessionStatus', 200, {'response': {'refresh_token': CLIENT_TOKEN, 'account_name': 'fake1'}}, times=1)
st, j = call('GET', '/api/steam/qr/poll?handle=' + j['data']['handle'])
chk('the poll finishes the storage sign-in', st == 200 and j['data'] == {'state': 'done', 'steamid': A, 'for': 'storage'},
    j)
saved = vault.read_json(auth.CLIENT_AUTH_FILE)
chk('the token is kept in steam_client_auth.json', saved.get(A, {}).get('refresh_token') == CLIENT_TOKEN)
chk('the web sign-in is untouched', vault.read_json(auth.AUTH_FILE) == web_before)
chk('no finalizelogin for a client sign-in', not any('finalizelogin' in c[1] for c in FS.calls))
st, j = call('GET', '/api/accounts')
txt = json.dumps(j)
chk('/api/accounts says it is signed in, without the token',
    st == 200 and j['data']['storage']['accounts'][A]['client']['signed_in_at'] and CLIENT_TOKEN not in txt
    and CLIENT_TOKEN.split('.')[1] not in txt)
st, j = call('POST', '/api/steam/qr/start', {'for': 'storage'})
FS.override('PollAuthSessionStatus', 200, {'response': {'refresh_token': jwt(
    {'iss': 'steam', 'sub': '76561190000000002', 'aud': ['web', 'renew', 'derive'], 'exp': 1808000000})}}, times=1)
st, j = call('GET', '/api/steam/qr/poll?handle=' + j['data']['handle'])
chk('a web-only token is refused for Storage Units', j['data']['state'] == 'failed'
    and 'Steam client' in j['data']['error'] and '76561190000000002' not in vault.read_json(auth.CLIENT_AUTH_FILE), j)
st, j = call('POST', '/api/steam/qr/start', {'for': 'nonsense'})
chk('an unknown sign-in kind is refused', st == 400)

print('the reader, through the fake helper')
conn = db.connect()
with conn:
    conn.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                 "VALUES (?, 'fake1', 'active', 1, 1, 1)", (A,))
conn.close()


def fixture(name, lines):
    path = os.path.join(TMP, name)
    with open(path, 'w') as f:
        for x in lines:
            f.write(json.dumps(x) + '\n')
    return path


def item(i, unit=None, **kw):
    return {'id': str(i), 'def_index': 7, 'paint_index': 282, 'paint_wear': 0.1 + i / 1000, 'paint_seed': i,
            'quality': 4, 'rarity': 5, 'casket_id': unit, **kw}


OK_LINES = [{'type': 'stage', 'stage': 'logon'}, {'type': 'account', 'steamid': '{steamid}'},
            {'type': 'stage', 'stage': 'gc'},
            {'type': 'inventory', 'items': [item(1), item(2), {'id': '900', 'def_index': 1201,
                                                                 'casket_contained_item_count': 2}]},
            {'type': 'unit', 'unit_id': '900', 'name': 'Cases', 'item_count': 2, 'loaded': 2,
             'items': [item(10, '900'), item(11, '900')]},
            {'type': 'done', 'units': 1}]
os.environ['TRACK2P_FAKE_GC'] = fixture('ok.jsonl', OK_LINES)
r = storage_read.run_helper(A)
chk('a full read is complete', r['ok'] and r['complete'] and len(r['inventory']) == 3 and len(r['units']) == 1, r)
chk('the token went on stdin only (the fake checks argv and env)', r['code'] != 'leak', r['code'])
os.environ['TRACK2P_FAKE_GC'] = fixture('short.jsonl', [
    {'type': 'account', 'steamid': '{steamid}'}, {'type': 'inventory', 'items': []},
    {'type': 'unit', 'unit_id': '900', 'name': 'Cases', 'item_count': 3, 'loaded': 2, 'items': [item(10, '900'),
                                                                                                item(11, '900')]},
    {'type': 'done', 'units': 1}])
r = storage_read.run_helper(A)
chk('a unit that loads short makes the read incomplete', r['ok'] and not r['complete'])
os.environ['TRACK2P_FAKE_GC'] = fixture('ingame.jsonl', [
    {'type': 'account', 'steamid': '{steamid}'},
    {'type': 'error', 'code': 'in_game', 'message': 'playing elsewhere'}])
r = storage_read.run_helper(A)
chk('"close CS2" comes back as in_game', not r['ok'] and r['code'] == 'in_game' and 'Close CS2' in r['message'], r)
os.environ['TRACK2P_FAKE_GC'] = fixture('noend.jsonl', [{'type': 'account', 'steamid': '{steamid}'}])
r = storage_read.run_helper(A)
chk('a helper that stops without "done" is a failure', not r['ok'] and r['code'] == 'steam')
os.environ['TRACK2P_FAKE_GC'] = fixture('slow.jsonl', [{'type': 'sleep', 's': 5}, {'type': 'done', 'units': 0}])
t0 = time.time()
r = storage_read.run_helper(A, timeout=1)
chk('a helper that runs too long is stopped', not r['ok'] and r['code'] == 'timeout' and time.time() - t0 < 4,
    (r['code'], round(time.time() - t0, 1)))
os.environ['TRACK2P_FAKE_GC'] = fixture('other.jsonl', [{'type': 'account', 'steamid': '76561190000000009'},
                                                        {'type': 'inventory', 'items': []}, {'type': 'done', 'units': 0}])
r = storage_read.run_helper(A)
chk('a reply for another account is refused', not r['ok'] and r['code'] == 'wrong_account')

print('a button read, in the background')
os.environ['TRACK2P_FAKE_GC'] = fixture('ok2.jsonl', [{'type': 'sleep', 's': 0.3}] + OK_LINES)
st, j = call('POST', '/api/storage/read', {'steamid': A})
chk('the read starts', st == 200 and j['data']['state'] == 'running', j)
st, j2 = call('POST', '/api/storage/read', {'steamid': A})
chk('a second read waits its turn', j2['data']['state'] == 'refused' and j2['data']['code'] == 'busy', j2)
for _ in range(100):
    st, j = call('GET', '/api/storage/status?steamid=' + A)
    if j['data']['state'] != 'running':
        break
    time.sleep(0.1)
chk('it finishes', j['data']['state'] == 'done' and j['data']['read_id'], j)
rid = j['data']['read_id']
conn = db.connect()
row = conn.execute('SELECT * FROM storage_reads WHERE id=?', (rid,)).fetchone()
units = conn.execute('SELECT * FROM storage_units WHERE steamid=?', (A,)).fetchall()
conn.close()
det = json.loads(row['detail_json'])
chk('one storage_reads row, not applied (a dry run, or blocked: no name table offline)',
    row['status'] in ('dry_run', 'blocked') and det['stored'] == 2 and det['complete'] and 'report' in det, dict(row))
chk('the unit list is kept', [(u['unit_id'], u['name'], u['item_count'], u['loaded_count']) for u in units]
    == [('900', 'Cases', 2, 2)])
raw = storage_read.load_raw(rid)
chk('the raw reply is kept, gzipped', raw and len(raw['units'][0]['items']) == 2
    and os.path.exists(os.path.join(TMP, 'storage_reads', f'{rid}.json.gz')))
chk('... and holds no token', CLIENT_TOKEN not in json.dumps(raw))
holdings_rows = db.connect().execute('SELECT COUNT(*) FROM holding_assets').fetchone()[0]
chk('a dry run changes no holdings', holdings_rows == 0)
st, j = call('GET', '/api/accounts')
s = j['data']['storage']['accounts'][A]
chk('Settings sees the last read and its units', s['last_read']['id'] == rid and len(s['units']) == 1)

print('a helper that talks a lot on stderr, and a read that cannot be saved (pre-deploy review)')
os.environ['TRACK2P_FAKE_GC'] = fixture('noisy.jsonl', [{'type': 'stderr', 'bytes': 300000}] + OK_LINES)
t0 = time.time()
r = storage_read.run_helper(A, timeout=20)
chk('300 KB on stderr (more than a pipe holds) does not stall the read', r['ok'] and time.time() - t0 < 10,
    (r.get('code'), round(time.time() - t0, 1)))
real_record = storage_read.record
storage_read.record = lambda *a, **k: (_ for _ in ()).throw(OSError('disk full'))
os.environ['TRACK2P_FAKE_GC'] = fixture('ok3.jsonl', OK_LINES)
st, j = call('POST', '/api/storage/read', {'steamid': A})
for _ in range(100):
    st, j = call('GET', '/api/storage/status?steamid=' + A)
    if j['data']['state'] != 'running':
        break
    time.sleep(0.1)
storage_read.record = real_record
chk('a read that cannot be saved ends as failed, saying why (the page stops asking)',
    j['data']['state'] == 'failed' and 'could not be saved' in (j['data'].get('message') or ''), j['data'])
chk('... and the next read can start', storage_read._LOCK.acquire(blocking=False) and (storage_read._LOCK.release() or True))

print('refused reads')
os.environ['TRACK2P_FAKE_GC'] = fixture('reject.jsonl', [{'type': 'error', 'code': 'token_rejected', 'message': 'x'}])
r = storage_read.run_helper(A)
chk('a refused token marks the sign-in', r['code'] == 'token_rejected'
    and auth.client_signed_in()[A]['needs_signin'] and auth.client_token(A) is None)
st, j = call('POST', '/api/storage/read', {'steamid': A})
chk('a read without a working sign-in is refused', j['data']['state'] == 'refused'
    and j['data']['code'] == 'not_signed_in', j)
st, j = call('POST', '/api/storage/read', {'steamid': '76561190000000009'})
chk('an account not in the Portfolio is refused', j['data']['code'] == 'not_account')
os.environ.pop('TRACK2P_FAKE_GC')
_which = shutil.which
shutil.which = lambda n: None
ok, code = storage_read.available()
chk('without node a read is refused with a plain reason', not ok and code == 'node_missing'
    and 'Node.js' in storage_read.MESSAGES[code])
shutil.which = _which
st, j = call('POST', '/api/storage/sign_out', {'steamid': A})
chk('sign-out forgets the Storage Units sign-in', st == 200 and A not in vault.read_json(auth.CLIENT_AUTH_FILE))

print()
print('FAILED: ' + ', '.join(fails) if fails else 'all ok')
sys.exit(1 if fails else 0)
