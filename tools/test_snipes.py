#!/usr/bin/env python3
"""Full build, Step 7 (19 Oct 2026): Snipes (portfolio/snipes.py) against a
scripted CSFloat, on a throwaway Portfolio.

Checks:
  * a target is checked against the wishes: CSFloat is asked once, with the
    item and its float window (documented: market_hash_name, buy now, lowest
    price first, min_float / max_float); seeds (typed, or a Pattern Archive
    tier), phases (a Doppler's own paint index) and price are matched on the
    Pi; a listing outside them is not kept;
  * a listing at or below the good-buy price pops up once, with "Open listing
    on CSFloat" (https, the listing itself); one gone from the next read is no
    longer a live good buy; prices in USD are shown in the target's currency;
  * Pause, Delete / Undo, up / down; editing clears the old hits; due targets
    are checked most overdue first, at most 2 a minute;
  * Snipes wait while CSFloat's own window is in use and take at most half of
    what it allows in an hour;
  * no CSFloat key: a plain reason, nothing sent;
  * the routes; the dashboard reads the DB only and answers 30 targets in
    under 300 ms.

    python -X utf8 tools/test_snipes.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='snipes-')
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
from portfolio import alerts, snipes  # noqa: E402

LIST_URL = 'https://csfloat.com/api/v1/listings'
T = http.ScriptedTransport()
http.set_transport(T)
c = db.connect()
with c:
    c.execute("INSERT INTO fx_rates (base, quote, rate, source, rate_date, fetched_at) VALUES "
              "('USD', 'GBP', 0.75, 'ECB', '2026-10-18', ?)", (NOW[0],))
c.close()
# a small Pattern Archive: Case Hardened AK tiers, a Karambit Doppler's phases
snipes._ARCHIVE['by'] = {
    (7, 44): [{'def_index': 7, 'paint_index': 44, 'tiers': [
        {'rank': 1, 'label': 'Tier 1', 'seeds': [661]}, {'rank': 2, 'label': 'Tier 2', 'seeds': [151, 179]}]}],
    (507, 415): [{'def_index': 507, 'paint_index': 415, 'phase': 'Ruby', 'tiers': []}],
    (507, 418): [{'def_index': 507, 'paint_index': 418, 'phase': 'Phase 1', 'tiers': []}],
}


def call(method, path, body=None):
    raw = json.dumps(body).encode() if body is not None else b''
    st, hdrs, out = pfapp.dispatch(method, path, raw, {'Content-Type': 'application/json'})
    return st, json.loads(out)


def listing(lid, cents, fl, seed, d=7, p=44, name='AK-47 | Case Hardened (Field-Tested)'):
    return {'id': lid, 'type': 'buy_now', 'price': cents, 'state': 'listed',
            'item': {'asset_id': 'a' + lid, 'def_index': d, 'paint_index': p, 'paint_seed': seed, 'float_value': fl,
                     'market_hash_name': name}}


def reply(rows):
    T.reset('GET', LIST_URL)
    T.add('GET', LIST_URL, body=rows)


def snipe_alerts():
    return [a for a in alerts.pending() if a['kind'] == 'snipe']


print('no key')
t = snipes.create({'name': 'AK-47 | Case Hardened (Field-Tested)', 'def_index': 7, 'paint_index': 44,
                   'float_min': 0.15, 'float_max': 0.30, 'tiers': ['1'], 'seeds': [151], 'price_min': 1,
                   'price_max': 1000, 'good_price': 700, 'currency': 'GBP', 'markets': ['csfloat']})
r = snipes.check(t)
chk('a plain reason, nothing sent', 'key' in (r['csfloat'].get('error') or '') and not T.calls, r)
from marketplaces import keys  # noqa: E402
keys.save('csfloat', {'api_key': 'csfloat-test-key-123'})

print('a check')
reply([listing('1', 99000, 0.20, 661),            # Tier 1, £742.50: kept, not a good buy
       listing('2', 90000, 0.25, 151),            # typed seed, £675: a good buy
       listing('3', 50000, 0.22, 5),              # a seed nobody asked for
       listing('4', 1000, 0.21, 179),             # Tier 2 (not asked for)
       listing('5', 200000, 0.18, 661)])          # Tier 1 but over the price range (£1,500)
r = snipes.check(t)
url = T.calls[-1][1]
chk('CSFloat asked once, with the item and its float window', len(T.calls) == 1
    and 'market_hash_name=AK-47%20%7C%20Case%20Hardened%20%28Field-Tested%29' in url and 'min_float=0.15' in url
    and 'max_float=0.3' in url and 'type=buy_now' in url and 'sort_by=lowest_price' in url, url)
chk("... and its price range in US cents (CSFloat's documented min_price / max_price), 2% wider for the rate",
    'min_price=130' in url and 'max_price=136000' in url, url)
c = db.connect()
hits = {h['listing_id']: dict(h) for h in c.execute('SELECT * FROM snipe_hits WHERE target_id=?', (t['id'],))}
c.close()
chk('the wished seeds within the price range are kept, nothing else', sorted(hits) == ['1', '2'], sorted(hits))
chk('... priced in the target\'s currency, with the tier', hits['1']['price'] == 742.5 and hits['1']['currency'] == 'GBP'
    and json.loads(hits['1']['tier']) == [1, 'Tier 1'] and hits['2']['good'] == 1 and hits['1']['good'] == 0, hits)
a = snipe_alerts()
chk('the good buy pops up once, "Open listing on CSFloat"', len(a) == 1 and a[0]['url'] == 'https://csfloat.com/item/2'
    and a[0]['url_label'] == 'Open listing on CSFloat' and a[0]['title'].startswith('Good buy: AK-47 | Case Hardened')
    and 'CSFloat £675.00' in a[0]['body'] and 'pattern 151' in a[0]['body'], a)
reply([listing('1', 99000, 0.20, 661)])
NOW[0] += 600
snipes.check(t)
c = db.connect()
live = {h['listing_id']: h['good'] for h in c.execute('SELECT * FROM snipe_hits WHERE target_id=?', (t['id'],))}
c.close()
chk('a listing gone from the next read is no longer a live good buy', live.get('2') == 0, live)
chk('... and nothing pops up twice', len(snipe_alerts()) == 1)
v = snipes.view()
tv = next(x for x in v['targets'] if x['id'] == t['id'])
chk('the dashboard: the best live listing per marketplace', tv['best']['csfloat']['listing_id'] == '1'
    and tv['good_now'] == 0, tv['best'])

print('Doppler phases')
k = snipes.create({'name': '★ Karambit | Doppler (Factory New)', 'def_index': 507, 'paint_index': 418,
                   'phases': ['Ruby'], 'good_price': 5000, 'currency': 'USD', 'markets': ['csfloat']})
reply([listing('k1', 300000, 0.01, 10, d=507, p=418, name='★ Karambit | Doppler (Factory New)'),
       listing('k2', 480000, 0.02, 20, d=507, p=415, name='★ Karambit | Doppler (Factory New)')])
NOW[0] += 60
snipes.check(k)
c = db.connect()
kh = {h['listing_id']: dict(h) for h in c.execute('SELECT * FROM snipe_hits WHERE target_id=?', (k['id'],))}
c.close()
chk('the phase comes from the listing\'s own paint index: only the Ruby', sorted(kh) == ['k2']
    and kh['k2']['phase'] == 'Ruby' and kh['k2']['price'] == 4800.0 and kh['k2']['good'] == 1, kh)

print('pause, delete, order, edit')
snipes.act(t['id'], 'pause')
NOW[0] += 3600
chk('a paused target is not due', t['id'] not in [x['id'] for x in snipes.due()])
snipes.act(t['id'], 'resume')
chk('... resumed, it is', t['id'] in [x['id'] for x in snipes.due()])
snipes.act(k['id'], 'up')
chk('up / down', [x['id'] for x in snipes.view()['targets']][:2] == [k['id'], t['id']])
snipes.act(k['id'], 'delete')
chk('delete hides it, and keeps it for Undo', k['id'] not in [x['id'] for x in snipes.view()['targets']]
    and k['id'] in [x['id'] for x in snipes.view()['deleted']])
snipes.act(k['id'], 'undelete')
chk('... Undo brings it back', k['id'] in [x['id'] for x in snipes.view()['targets']])
snipes.update(t['id'], {'float_max': 0.25})
c = db.connect()
n = c.execute('SELECT COUNT(*) FROM snipe_hits WHERE target_id=?', (t['id'],)).fetchone()[0]
c.close()
chk('editing clears the old hits (worked out again at the next check)', n == 0 and snipes.get(t['id'])['float_max'] == 0.25)
try:
    snipes.update(t['id'], {'float_min': 0.4})
    chk('an upside-down float range is refused', False)
except ValueError as e:
    chk('an upside-down float range is refused', 'upside down' in str(e))

print('the budget')
for i in range(5):
    snipes.create({'name': f'Item {i}', 'markets': ['csfloat']})
reply([])
NOW[0] += 3600
calls = len(T.calls)
before = [x['id'] for x in snipes.due()]
snipes._sleep = lambda s: NOW.__setitem__(0, NOW[0] + int(s) + 1)       # each wait lets CSFloat's window pass
out = snipes.run_batch(most=3)
chk('a batch checks the most overdue, one per CSFloat window', list(out) == before[:3] and len(T.calls) - calls == 3, out)
snipes._sleep = lambda s: None                                           # no time passes
calls = len(T.calls)
out = snipes.run_batch(most=3)
chk('... and stops as soon as CSFloat says wait; the target stays first in line',
    list(out) == [before[3]] and out[before[3]]['csfloat'] == {'held': True} and len(T.calls) == calls
    and snipes.due()[0]['id'] == before[3], out)
snipes._BATCH_LOCK.acquire()
chk('the job starts a batch in its own thread, never two at once', snipes.job() == {'busy': True})
snipes._BATCH_LOCK.release()
live = sum(1 for x in snipes.view()['targets'] if not x['paused'])
chk('the tab says how often each is really checked (3 a minute: half of CSFloat\'s window)',
    snipes.per_minute() == 3 and snipes.view()['pace_min'] == max(snipes.every_min(), -(-live // 3)),
    (snipes.view()['pace_min'], live))
NOW[0] += 1
c = db.connect()
with c:
    c.execute("INSERT INTO window_sends (source, ts) VALUES ('csfloat', ?)", (NOW[0] - 2,))
c.close()
calls = len(T.calls)
r = snipes.check(snipes.get(t['id']))
chk("while CSFloat's own window is in use, a Snipe waits", r['csfloat'] == {'held': True} and len(T.calls) == calls, r)
NOW[0] += 30
c = db.connect()
with c:
    c.execute("INSERT OR REPLACE INTO request_log (hour_ts, source, family, sent) VALUES (?, 'csfloat', 'listings', 180)",
              (NOW[0] - NOW[0] % 3600,))
c.close()
r = snipes.check(snipes.get(t['id']))
chk('half of what CSFloat allows in an hour (180 of 360) used: Snipes wait', r['csfloat'] == {'held': True}, r)

print('an inspect link waits for a running Storage Units read (pre-deploy review)')
from steam import auth, storage_read  # noqa: E402
import base64  # noqa: E402
enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip('=')
auth.connect_client(enc({'typ': 'JWT'}) + '.' + enc({'iss': 'steam', 'sub': '76561190000000001', 'aud': ['client'],
                                                      'exp': 1808000000}) + '.c2ln', 'acct')
os.environ['TRACK2P_FAKE_GC'] = os.path.join(ROOT, 'portfolio', 'tests', 'fixtures', 'gc', 'read_sample.jsonl')
storage_read._LOCK.acquire()
try:
    snipes.inspect('steam://rungame/730/76561202255233023/+csgo_econ_action_preview%20S76561198000000001A123D456')
    chk('refused while a read runs (one sign-in to CS2 at a time)', False)
except ValueError as e:
    chk('refused while a read runs (one sign-in to CS2 at a time)', 'already running' in str(e), str(e))
finally:
    storage_read._LOCK.release()
os.environ.pop('TRACK2P_FAKE_GC')

print('routes and speed')
st, j = call('GET', '/api/snipes')
chk('GET /api/snipes', st == 200 and len(j['data']['targets']) >= 7 and j['data']['markets'] == ['csfloat'])
st, j = call('POST', '/api/snipes/save', {'name': 'M4A4 | Howl (Minimal Wear)', 'good_price': 4000})
chk('save a new one', st == 200 and j['data']['name'] == 'M4A4 | Howl (Minimal Wear)')
new_id = j['data']['id']
st, j = call('POST', '/api/snipes/save', {'id': new_id, 'good_price': 3500})
chk('... and edit it', st == 200 and j['data']['good_price'] == 3500)
st, j = call('POST', '/api/snipes/save', {'name': ''})
chk('an empty one is refused, plainly', st == 400 and 'Pick an item' in j.get('error', ''), j)
st, j = call('POST', '/api/snipes/act', {'id': new_id, 'action': 'pause'})
chk('act', st == 200 and j['data']['paused'])
st, j = call('POST', '/api/snipes/settings', {'every_min': 15})
chk('how often (5-60 min)', st == 200 and snipes.every_min() == 15)
st, j = call('POST', '/api/snipes/settings', {'every_min': 2})
chk('... out of range refused', st == 400 and snipes.every_min() == 15)
for i in range(30 - len(snipes.view()['targets'])):
    snipes.create({'name': f'Filler {i}', 'markets': ['csfloat']})
c = db.connect()
with c:
    for tt in snipes.view()['targets']:
        for m in range(20):
            c.execute("INSERT OR IGNORE INTO snipe_hits (target_id, market, listing_id, name, price, currency, good, "
                      "first_seen_at, last_seen_at) VALUES (?, 'csfloat', ?, ?, ?, 'GBP', 0, ?, ?)",
                      (tt['id'], f'f{m}', tt['name'], 10 + m, NOW[0], NOW[0]))
c.close()
t0 = time.perf_counter()
calls = len(T.calls)
st, j = call('GET', '/api/snipes')
ms = (time.perf_counter() - t0) * 1000
chk(f'30 targets in under 300 ms, nothing sent ({ms:.0f} ms)', st == 200 and len(j['data']['targets']) == 30
    and ms < 300 and len(T.calls) == calls)

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all ok')
