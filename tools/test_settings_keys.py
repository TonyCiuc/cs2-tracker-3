#!/usr/bin/env python3
"""Platform redesign, step 5 (20 Oct 2026): Settings → Marketplaces keys
(scenarios 89-93), on a throwaway Portfolio and the marketplace fakes.

  * a saved key is never in a reply (the list, a test, a failed test) nor in a
    log line nor in the DB; the list shows only its last 4 characters ("key
    saved ··ab12"), and none for a part too short to hide the rest;
  * "Test" goes to that marketplace only, once, after you confirm; a refused
    key is marked on its own marketplace and every other one keeps its state;
  * a marketplace with no documented key test is never sent a test;
  * the primary marketplace: chosen among the ticked ones that price items,
    first in the list; an unticked one is refused.

    python -X utf8 tools/test_settings_keys.py
"""
import atexit
import io
import json
import logging
import os
import shutil
import sqlite3
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='setkeys-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import db, http, vault  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
vault.ensure()
LOG = io.StringIO()
h = logging.StreamHandler(LOG)
h.setLevel(logging.DEBUG)
logging.getLogger().addHandler(h)
logging.getLogger().setLevel(logging.DEBUG)

import app as pfapp  # noqa: E402
from marketplaces import fake as mfake, markets  # noqa: E402


class Refuses:
    """Every other marketplace host: 401, as a refused key."""
    decodes_brotli = True

    def __init__(self):
        self.calls = []

    def send(self, method, url, headers, data, timeout):
        self.calls.append(url.split('?')[0])
        return 401, [('Content-Type', 'application/json')], b'{"message":"invalid api key"}'


WP, REST = mfake.FakeWaxpeer(), Refuses()
http.set_transport(mfake.Router(WP, REST))

WP_KEY = 'wpkeyAAAA1111BBBB2222ab12'
CF_KEY = 'cfkeyZZZZ9999YYYY8888cd34'
SKP = {'client_id': 'skpclientidQQQQ7777ef56', 'client_secret': 'skpsecretWWWW6666XXXX5555'}
SECRETS = [WP_KEY, CF_KEY, *SKP.values()]


def call(method, path, body=None):
    raw = json.dumps(body).encode() if body is not None else b''
    st, _, out = pfapp.dispatch(method, path, raw, {'Content-Type': 'application/json'})
    return st, json.loads(out), out.decode('utf-8', 'replace')


def leaks(text):
    return [s for s in SECRETS if s in text or s[-8:] in text]


print('saving keys')
replies = []
for mid, fields in (('waxpeer', {'api_key': WP_KEY}), ('csfloat', {'api_key': CF_KEY}), ('skinport', SKP)):
    st, j, raw = call('POST', '/api/marketplaces/key', {'id': mid, 'fields': fields})
    replies.append(raw)
    chk(f'{mid}: saved', st == 200, j)
st, j, raw = call('GET', '/api/marketplaces')
replies.append(raw)
by = {m['id']: m['key'] for m in j['data']['marketplaces']}
chk('the list shows each key\'s last 4 characters only', (by['waxpeer']['tail'], by['csfloat']['tail'],
                                                          by['skinport']['tail']) == ('ab12', 'cd34', 'ef56'), by)
chk("... a client secret's ending never (only the first part's)", SKP['client_secret'][-4:] not in raw)
st, j, raw = call('POST', '/api/marketplaces/key', {'id': 'dmarket', 'fields': {'public_key': 'x', 'secret_key': 'y'}})
chk('a key of the wrong shape is refused, its own marketplace named', st == 400 and 'DMarket' in j['error'], j)

print('Test')
st, j, raw = call('POST', '/api/marketplaces/check', {'id': 'waxpeer'})
chk('not sent before you confirm', st == 400 and not any('/v1/user' in c[1] for c in WP.calls))
st, j, raw = call('POST', '/api/marketplaces/check', {'id': 'waxpeer', 'confirm': True})
replies.append(raw)
chk('Waxpeer accepts its key', st == 200 and j['data']['ok'], j)
chk('... one request, to Waxpeer only', [c for c in WP.calls if c[1].endswith('/v1/user')] == [('GET', 'https://api.waxpeer.com/v1/user')]
    and not REST.calls, (WP.calls, REST.calls))
st, j, raw = call('POST', '/api/marketplaces/check', {'id': 'csfloat', 'confirm': True})
replies.append(raw)
chk('CSFloat refuses its key: said plainly', st == 200 and not j['data']['ok'] and j['data']['message'], j)
chk('... sent to CSFloat only', REST.calls and all('csfloat.com' in u for u in REST.calls), REST.calls)
st, j, raw = call('GET', '/api/marketplaces')
replies.append(raw)
by = {m['id']: m['key'] for m in j['data']['marketplaces']}
chk('the refusal is marked on CSFloat only; Waxpeer stays accepted, Skinport untested',
    by['csfloat']['last_check_result'] not in (None, 'ok') and by['waxpeer']['last_check_result'] == 'ok'
    and by['skinport']['last_check_result'] is None, {k: v['last_check_result'] for k, v in by.items()})
chk("... and CSFloat's key is still saved (a refusal deletes nothing)", by['csfloat']['saved'])

print('never shown')
chk('no reply carries a key (or its last 8 characters)', not any(leaks(r) for r in replies),
    [leaks(r) for r in replies])
chk('no log line does', not leaks(LOG.getvalue()), leaks(LOG.getvalue()))
c = sqlite3.connect(os.path.join(TMP, 'portfolio.db'))
dump = '\n'.join(c.iterdump())
c.close()
chk('the DB holds none', not leaks(dump), leaks(dump))
chk('the secrets file is owner-only', oct(os.stat(os.path.join(TMP, 'secrets')).st_mode & 0o077) == '0o0')

print('the primary marketplace')
st, j, raw = call('POST', '/api/markets/primary', {'id': 'waxpeer'})
chk('a ticked one that prices items can be primary', st == 200 and j['data']['primary'] == 'waxpeer', j)
st, j, raw = call('GET', '/api/marketplaces')
chk('/api/marketplaces names it', j['data']['primary'] == 'waxpeer')
markets.set_selected([m for m in markets.selected_ids() if m != 'csfloat'])
st, j, raw = call('POST', '/api/markets/primary', {'id': 'csfloat'})
chk('an unticked one is refused', st == 400 and 'Tick' in j['error'], j)
st, j, raw = call('POST', '/api/markets/primary', {'id': 'steamapis'})
chk('one that prices nothing is refused', st == 400, j)
markets.set_selected([m for m in markets.selected_ids() if m != 'waxpeer'])
chk('unticking the primary one falls back to Skinport', markets.primary() == 'skinport', markets.primary())

print()
print('FAILED: ' + ', '.join(fails) if fails else 'all ok')
sys.exit(1 if fails else 0)
