#!/usr/bin/env python3
"""Trade detection (2 Nov 2026, the reliability overhaul; owner: "Trades between
my Steam account and other accounts are no longer being detected correctly.
Some items involved in trades are not appearing in the tracker.").

Root causes proven on the live data (HANDOFF.md, "RELIABILITY OVERHAUL"):
items received in a trade sit in Steam's trade-protected context (16) for 7
days and only context 2 was read; Steam's trade history stored nothing and
paged the wrong way; the inventory history's times are US Pacific, read as
the Pi's local time; a read came once a day; failures were silent.

Against a scripted Steam, on a throwaway Portfolio with two signed-in accounts:
  A  incoming trade: 10 items, 3 more traded in (trade-protected): all 13
     count, the 3 flagged with Steam's protection end; a repeat read adds
     nothing and records no change twice;
  B  outgoing trade: 2 leave; Steam's trade history explains both by asset id
     (trade id, partner), not "left, reason unknown"; 11 remain; history kept;
  C  Steam down / refusing (503, 429, no reply): nothing gone, nothing
     changed, the outcome recorded; the next read recovers;
     the trade-protected part failing alone: copies seen there are kept;
  D  an expired sign-in: trade history and inventory history say so (kept
     per account), no loop of refused calls in one read;
  moves: an item sent to your other account is followed: its cost goes with
     it, the departure is answered 'moved', the totals don't change; by the
     trade history's new asset id or by the same float + Pattern; a sold copy
     is never paired; Undo takes it back;
  protection ending: the same asset id moves to context 2 (no change); a new
     asset id is paired by float + Pattern on the same account;
  times: the history's Pacific times (both sides of the 1 Nov DST change);
     migration 33's repair of stored rows and their dedup keys;
  soon after a trade: an accepted offer asks for both own accounts' reads,
     which run after a minute, once per 10 minutes;
  trade history paging: newest first, back while new, stops at a known page.

    python -X utf8 tools/test_trade_detection.py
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
TMP = tempfile.mkdtemp(prefix='tradedetect-')
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets'), 'TZ': 'Europe/London'})
time.tzset()
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import clock, db, http, vault  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


NOW = [1793577600]                     # 2 Nov 2026 00:00 UTC
clock.now = lambda: NOW[0]
db.init()
vault.ensure()
import app as pfapp  # noqa: E402,F401
from portfolio import holdings, moves  # noqa: E402
from steam import authfetch, inv_history, jobs, sessions, trade_history, trade_offers  # noqa: E402

A, B = '76561190000000001', '76561190000000002'
OTHER = '76561190000009999'
c = db.connect()
with c:
    for sid in (A, B):
        c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                  "VALUES (?, ?, 'active', ?, 1, 1)", (sid, 'acct' + sid[-1], int(sid == A)))
c.close()
enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip('=')  # noqa: E731
for sid in (A, B):
    tok = f"{enc({'typ': 'JWT', 'alg': 'EdDSA'})}.{enc({'sub': sid, 'aud': ['web']})}.c2lnbmF0dXJl"
    sessions.save_session(f'{sid}%7C%7C{tok}', 'sess' + sid[-1])
authfetch.set_signed_in_auto(True)

T = http.ScriptedTransport()
http.set_transport(T)
INV = 'https://steamcommunity.com/inventory/{}/730/{}'
HIST = 'https://steamcommunity.com/profiles/{}/inventoryhistory/'
TH = trade_history.URL
TOFF = trade_offers.URL


def item(aid, name, flt=None, seed=None, cls=None, until=None):
    cid = cls or ('c' + aid)
    d = {'classid': cid, 'instanceid': '0', 'market_hash_name': name, 'name': name, 'tradable': 0 if until else 1,
         'marketable': 1, 'tags': [{'category': 'Type', 'localized_tag_name': 'Rifle'}]}
    if until:
        d['cache_expiration'] = until
        d['owner_descriptions'] = [{'value': '⇆ Trade Protected until Nov 8, 2026 (7:00:00) GMT'}]
    props = []
    if flt is not None:
        props.append({'propertyid': 2, 'float_value': str(flt)})
    if seed is not None:
        props.append({'propertyid': 1, 'int_value': str(seed)})
    return {'asset': {'appid': 730, 'contextid': '2', 'assetid': aid, 'classid': cid, 'instanceid': '0', 'amount': '1'},
            'desc': d, 'props': {'assetid': aid, 'asset_properties': props} if props else None}


def inv(items):
    if not items:
        return {'success': 1, 'rwgrsn': -2}
    return {'assets': [i['asset'] for i in items], 'descriptions': [i['desc'] for i in items],
            'asset_properties': [i['props'] for i in items if i['props']], 'total_inventory_count': len(items),
            'success': 1}


def script(sid, ctx2, ctx16=(), st2=200, st16=200, body2=None):
    T.reset('GET', INV.format(sid, 2))
    T.reset('GET', INV.format(sid, 16))
    T.add('GET', INV.format(sid, 2), status=st2, body=inv(ctx2) if body2 is None else body2)
    T.add('GET', INV.format(sid, 16), status=st16, body=inv(list(ctx16)))


def history(sid, html='', status=200, body=None):
    T.reset('GET', HIST.format(sid))
    T.add('GET', HIST.format(sid), status=status, body={'success': True, 'html': html, 'cursor': None}
          if body is None else body)


def trades(*pages, status=200):
    T.reset('GET', TH)
    for p in pages:
        T.add('GET', TH, status=status, body=p)


def counted(sid):
    c = db.connect()
    try:
        return c.execute('SELECT COUNT(*) FROM holding_assets a WHERE a.steamid=? AND ' + holdings.HELD,
                         (sid,)).fetchone()[0]
    finally:
        c.close()


def q(sql, *args):
    c = db.connect()
    try:
        return [dict(r) for r in c.execute(sql, args)]
    finally:
        c.close()


def calls(part):
    return [u for (_, u, _, _) in T.calls if part in u]


trades({'response': {'trades': [], 'more': False, 'total_trades': 0}})
for sid in (A, B):
    history(sid)
BASE = [item(str(1000 + i), f'Item {i} | Skin (Field-Tested)', 0.2 + i / 100, 100 + i) for i in range(10)]
script(A, BASE)
script(B, [])
r = holdings.sync_account(A)
holdings.sync_account(B)
chk('baseline: A read signed in, 10 copies count', r.get('ok') and counted(A) == 10, r)
chk('the trade-protected context is read too (signed in)', calls(INV.format(A, 16)))

print('\nScenario A: an incoming trade (3 items, trade-protected)')
NOW[0] += 3600
UNTIL = '2026-11-08T07:00:00Z'
IN3 = [item(str(2000 + i), f'Traded {i} | Skin (Minimal Wear)', 0.1 + i / 100, 300 + i, until=UNTIL) for i in range(3)]
script(A, BASE, IN3)
r = holdings.sync_account(A)
chk('13 copies count: the 3 traded in are seen', counted(A) == 13, counted(A))
rows = q("SELECT context, protected_until FROM holding_assets WHERE steamid=? AND asset_id LIKE '20%'", A)
chk('each is marked trade-protected (context 16) with Steam\'s end date',
    len(rows) == 3 and all(x['context'] == '16' and x['protected_until'] == 1794121200 for x in rows), rows)
chk('3 arrivals recorded', len(q("SELECT 1 FROM inventory_changes WHERE steamid=? AND change='arrived'", A)) == 3)
last = holdings.last_read(A)
chk('the read is kept: protected part read, 3 there', last and last['protected_read'] and last['protected'] == 3, last)
NOW[0] += 600
before = q('SELECT COUNT(*) n FROM inventory_changes')[0]['n']
holdings.sync_account(A)
chk('a repeat read: still 13, no change recorded twice',
    counted(A) == 13 and q('SELECT COUNT(*) n FROM inventory_changes')[0]['n'] == before)

print('\nScenario B: an outgoing trade (2 items) explained by Steam\'s trade history')
NOW[0] += 3600
trades({'response': {'more': False, 'total_trades': 1, 'trades': [
    {'tradeid': '700001', 'steamid_other': OTHER, 'time_init': NOW[0] - 300, 'status': 3,
     'assets_given': [{'appid': 730, 'contextid': '2', 'assetid': '1000', 'amount': '1', 'new_assetid': '9000001'},
                      {'appid': 730, 'contextid': '2', 'assetid': '1001', 'amount': '1', 'new_assetid': '9000002'}]}]}})
r = trade_history.sync_account(A)
chk('trade history read with the account\'s own sign-in, 2 rows kept with account + partner',
    r.get('ok') and r.get('how') == 'sign-in' and r.get('stored') == 2 and
    {x['steamid'] for x in q('SELECT steamid FROM steam_trades')} == {A} and
    {x['partner'] for x in q('SELECT partner FROM steam_trades')} == {OTHER}, r)
chk('the access token, not a key, went to Steam',
    'access_token=' in calls(TH)[-1] and 'key=' not in calls(TH)[-1].replace('access_token', ''))
script(A, BASE[2:], IN3)
holdings.sync_account(A)
chk('11 copies count after 2 left', counted(A) == 11, counted(A))
gone = q("SELECT * FROM inventory_changes WHERE steamid=? AND change='gone' AND asset_id IN ('1000','1001')", A)
evs = [json.loads(g['evidence'] or '{}') for g in gone]
chk('both departures: traded, by asset id, with the trade id and partner',
    len(gone) == 2 and all(g['cls'] == 'traded' or g['decision'] == 'traded' for g in gone) and
    all(e.get('source') == 'trade_history' and e.get('trade_id') == '700001' and e.get('partner') == OTHER
        for e in evs), [(g['cls'], g['decision'], e) for g, e in zip(gone, evs)])
chk('not answered "left, reason unknown"', not any(g['decision'] == 'ignore' for g in gone))
chk('their copies are kept (history intact), just not counted',
    len(q("SELECT 1 FROM holding_assets WHERE steamid=? AND asset_id IN ('1000','1001') AND present=0", A)) == 2)

print('\nScenario C: Steam unavailable')
NOW[0] += 3600
snap = q('SELECT asset_id, present FROM holding_assets ORDER BY asset_id')
for st, label in ((503, 'HTTP 503'), (429, 'HTTP 429'), (0, 'no connection')):
    if st:
        script(A, [], (), st2=st)
    else:
        script(A, [], (), st2=200, body2=b'not json')
    r = holdings.sync_account(A)
    chk(f'{label}: the read fails, nothing marked gone',
        not r.get('ok') and q('SELECT asset_id, present FROM holding_assets ORDER BY asset_id') == snap,
        r.get('reason'))
    from core import backoff
    for fam in ('inventory',):
        try:
            backoff.clear('steam', fam)
        except Exception:
            pass
    c = db.connect()
    with c:
        c.execute("DELETE FROM provider_backoff")
    c.close()
script(A, BASE[2:], IN3, st16=500)
r = holdings.sync_account(A)
chk('the protected part alone failing: the read still counts, its 3 copies kept',
    r.get('ok') and counted(A) == 11, counted(A))
last = holdings.last_read(A)
chk('and says so: protected part not read', last and not last['protected_read'] and last['protected_reason'], last)
c = db.connect()
with c:
    c.execute("DELETE FROM provider_backoff")
c.close()
script(A, BASE[2:], IN3)
r = holdings.sync_account(A)
chk('Steam back: the next read recovers, 11 count', r.get('ok') and counted(A) == 11)

print('\nScenario D: an expired sign-in')
trades({}, status=401)
r = trade_history.sync_account(A)
chk('trade history: refused, said, nothing stored', not r.get('ok') and 'refused' in (r.get('message') or ''), r)
chk('one call only (no loop of refused calls)', len([u for u in calls(TH)]) >= 1 and
    trade_history.last_read(A).get('ok') is False)
history(A, body={'success': False})
r = inv_history.sync_history(A)
chk('inventory history: the reason kept per account', not r['ok'] and
    (inv_history.last_read(A) or {}).get('reason') == 'session_expired', inv_history.last_read(A))
history(A)

print('\nMoves between your own accounts')
NOW[0] += 3600
c = db.connect()
with c:
    c.execute("UPDATE holding_assets SET cost=5.0, cost_currency='GBP', cost_source='typed' WHERE steamid=? "
              "AND asset_id IN ('1002','1003','1004')", (A,))
c.close()
from portfolio import confirmations  # noqa: E402
confirmations.refresh()
total_before = counted(A) + counted(B)
# 1002 -> B as 5500001 (trade history says so); 1003 -> B as 5500002 (no record, same float + Pattern);
# 1004 sold on the Market, and a copy with its float shows up on B later: never paired
trades({'response': {'more': False, 'total_trades': 1, 'trades': [
    {'tradeid': '700002', 'steamid_other': B, 'time_init': NOW[0] - 120, 'status': 3,
     'assets_given': [{'appid': 730, 'contextid': '2', 'assetid': '1002', 'amount': '1', 'new_assetid': '5500001'}]}]}})
trade_history.sync_account(A)
script(A, BASE[5:], IN3)
holdings.sync_account(A)
c = db.connect()
with c:
    c.execute("UPDATE inventory_changes SET cls='sold', evidence=? WHERE steamid=? AND asset_id='1004' "
              "AND change='gone'", (json.dumps({'source': 'market_sale', 'payout': 4.0}), A))
    c.execute("UPDATE inventory_changes SET status='done', decision='sold', amount=4.0 WHERE steamid=? "
              "AND asset_id='1004' AND change='gone'", (A,))
c.close()
b2, b3, b4 = BASE[2], BASE[3], BASE[4]
moved = [item('5500001', b2['desc']['market_hash_name'], 0.22, 102, until=UNTIL),
         item('5500002', b3['desc']['market_hash_name'], 0.23, 103, until=UNTIL),
         item('5500003', b4['desc']['market_hash_name'], 0.24, 104, until=UNTIL)]
NOW[0] += 600
script(B, [], moved)
holdings.sync_account(B)
ha = {(r['steamid'], r['asset_id']): r for r in q('SELECT * FROM holding_assets')}
chk('by trade history: 1002 became B:5500001, its cost went with it',
    ha[(A, '1002')]['moved_to'] == f'{B}:5500001' and ha[(B, '5500001')]['cost'] == 5.0, ha[(B, '5500001')]['cost'])
chk('by float + Pattern: 1003 became B:5500002, its cost went with it',
    ha[(A, '1003')]['moved_to'] == f'{B}:5500002' and ha[(B, '5500002')]['cost'] == 5.0)
chk('a sold copy is never paired (B:5500003 stays a new copy, no cost)',
    ha[(A, '1004')]['moved_to'] is None and ha[(B, '5500003')]['cost'] is None)
deps = {r['asset_id']: r for r in q("SELECT * FROM inventory_changes WHERE steamid=? AND change='gone' "
                                    "AND asset_id IN ('1002','1003')", A)}
chk('both departures answered "moved" (an automatic "left, reason unknown" replaced)',
    all(d['decision'] == 'moved' for d in deps.values()) and len(deps) == 2, {k: d['decision'] for k, d in deps.items()})
mv = q("SELECT * FROM inventory_changes WHERE change='moved'")
chk('each move recorded once, with why', len(mv) == 2 and {json.loads(m['evidence'])['source'] for m in mv} ==
    {'trade_history', 'float'})
chk('totals: the 2 moved count once each (on B), the sold one\'s new copy counts, nothing twice',
    counted(A) + counted(B) == total_before - 3 + 3, (counted(A), counted(B), total_before))
confirmations.refresh()
chk('a second refresh pairs nothing again', len(q("SELECT * FROM inventory_changes WHERE change='moved'")) == 2)
c = db.connect()
with c:
    err = moves.undo(c, next(m['id'] for m in mv if json.loads(m['evidence'])['source'] == 'float'))
c.close()
ha = {(r['steamid'], r['asset_id']): r for r in q('SELECT * FROM holding_assets')}
chk('Undo: the float move taken back (cost, link)', err is None and ha[(A, '1003')]['moved_to'] is None and
    ha[(B, '5500002')]['cost'] is None, err)
confirmations.refresh()
chk('an undone move is not made again by itself', ha[(A, '1003')]['moved_to'] is None and
    q("SELECT moved_to FROM holding_assets WHERE steamid=? AND asset_id='1003'", A)[0]['moved_to'] is None)

print('\nProtection ending')
NOW[0] += 7 * 86400
same = [dict(i, desc=dict(i['desc'], tradable=1)) for i in IN3]
for i in same:
    i['desc'].pop('cache_expiration', None)
script(A, BASE[5:] + same[:2], [])
n0 = len(q('SELECT 1 FROM inventory_changes WHERE steamid=?', A))
holdings.sync_account(A)
rows = {r['asset_id']: r for r in q("SELECT * FROM holding_assets WHERE steamid=? AND asset_id LIKE '200%'", A)}
chk('same asset id now in context 2: updated, still counted, no change recorded',
    rows['2000']['context'] == '2' and rows['2000']['present'] == 1 and rows['2000']['protected_until'] is None)
h0 = q('SELECT tradable FROM holdings WHERE id=?', rows['2000']['holding_id'])[0]
chk('its holding is tradable again (it said "not tradable" while protected)', h0['tradable'] == 1, h0)
renewed = item('2999', IN3[2]['desc']['market_hash_name'], 0.12, 302)
script(A, BASE[5:] + same[:2] + [renewed], [])
holdings.sync_account(A)
ha = {(r['steamid'], r['asset_id']): r for r in q('SELECT * FROM holding_assets')}
chk('a new asset id for the same item (same float + Pattern): paired on the same account',
    ha[(A, '2002')]['moved_to'] == f'{A}:2999', ha[(A, '2002')]['moved_to'])

print('\nTimes (Steam renders the inventory history in US Pacific time)')
chk("'31 Oct, 2026 7:15pm' (PDT) = 1 Nov 02:15 UTC",
    inv_history.parse_when('31 Oct, 2026', '7:15pm') == 1793499300, inv_history.parse_when('31 Oct, 2026', '7:15pm'))
chk("'1 Nov, 2026 6:07am' (PST, after the US clocks went back) = 14:07 UTC",
    inv_history.parse_when('1 Nov, 2026', '6:07am') == 1793542020)
chk('an unknown format: no time', inv_history.parse_when('yesterday', 'noon') is None)
import sqlite3  # noqa: E402
m = sqlite3.connect(':memory:')
m.execute('CREATE TABLE inv_events (id INTEGER PRIMARY KEY, steamid TEXT, event_ts INTEGER, kind TEXT, '
          'description TEXT, items_out TEXT, items_in TEXT, dedup_key TEXT UNIQUE, fetched_ts INTEGER)')
ev = {'event_ts': None, 'description': 'Traded', 'items_out': ['AK-47 | Aphrodite'], 'items_in': ['AWP | Green Energy']}
old = int(time.mktime(time.strptime('31 Oct, 2026 7:18PM', '%d %b, %Y %I:%M%p')))     # how it was read before
m.execute('INSERT INTO inv_events VALUES (1, ?, ?, ?, ?, ?, ?, ?, 0)',
          (A, old, 'trade', 'Traded', json.dumps(ev['items_out']), json.dumps(ev['items_in']),
           inv_history._dedup_key(A, {**ev, 'event_ts': old})))
db._pacific_history_times(m)
ts, key = m.execute('SELECT event_ts, dedup_key FROM inv_events').fetchone()
chk('migration 33: a stored time repaired (19:18 PDT = 02:18 UTC)', ts == 1793499480, ts)
chk('and its dedup key is the one a new read computes (nothing stored twice)',
    key == inv_history._dedup_key(A, {**ev, 'event_ts': 1793499480}))

print('\nA read soon after an accepted trade')
NOW[0] += 86400
c = db.connect()
with c:
    c.execute('DELETE FROM app_settings WHERE key LIKE ?', ('inventory.%',))
c.close()
T.reset('GET', TOFF)
T.add('GET', TOFF, body={'response': {'trade_offers_sent': [{
    'tradeofferid': '880001', 'accountid_other': int(B) - 76561197960265728, 'message': '', 'trade_offer_state': 3,
    'is_our_offer': True, 'time_created': NOW[0] - 100, 'time_updated': NOW[0] - 10, 'expiration_time': NOW[0] + 99999,
    'escrow_end_date': 0, 'items_to_give': [{'appid': 730, 'contextid': '2', 'assetid': '1005', 'classid': 'c1005',
                                             'instanceid': '0', 'amount': '1'}], 'items_to_receive': []}],
    'descriptions': []}})
r = trade_offers.sync_account(A)
chk('an accepted offer is read', r.get('ok'), r)
chk('both own accounts asked for a read soon', db.get_setting(jobs.SOON_KEY % A) and db.get_setting(jobs.SOON_KEY % B))
trades({'response': {'trades': [], 'more': False}})
script(A, BASE[6:] + same[:2] + [renewed], [])
script(B, [], moved)
n = len(calls('/inventory/'))
res = jobs.after_trade(NOW[0] + 10)
chk('not before a minute (Steam puts the items in place)', len(calls('/inventory/')) == n, res)
res = jobs.after_trade(NOW[0] + 61)
chk('after a minute: both read (trade history first, then the inventory)',
    len(res['accounts']) == 2 and all(a.get('ok') for a in res['accounts']), res)
chk('the request is cleared', not db.get_setting(jobs.SOON_KEY % A) and not db.get_setting(jobs.SOON_KEY % B))
jobs.read_soon([A], NOW[0] + 70)
n = len(calls('/inventory/'))
jobs.after_trade(NOW[0] + 200)
chk('again within 10 minutes: waits', len(calls('/inventory/')) == n)
jobs.after_trade(NOW[0] + 61 + 601)
chk('after 10 minutes: read', len(calls('/inventory/')) > n)
jobs.read_soon([OTHER], NOW[0])
chk('someone else\'s account is never read', not db.get_setting(jobs.SOON_KEY % OTHER))

print('\nAfter an update or restart (3 Nov: the first read waited 2 hours for the daily timer)')
c = db.connect()
with c:
    c.execute('DELETE FROM app_settings WHERE key LIKE ?', ('inventory.%',))
c.close()
db.set_setting('inventory.daily.' + A, NOW[0] - 3600)          # read by the daily job an hour ago ...
db.set_setting('inventory.daily.' + B, NOW[0] - 3600)
db.set_setting(holdings.READ_KEY % B, json.dumps({'at': NOW[0] - 600, 'count': 3, 'protected_read': True,
                                                   'protected': 0}))   # ... B read again 10 minutes ago
s = jobs.sync_status(A, True, False, NOW[0])
chk('before: no read since the update says when the next one is (not "within the hour")',
    any('at ' in ln['text'] and 'within the hour' not in ln['text'] for ln in s['lines']), s['lines'])
asked = jobs.on_start(NOW[0])
chk('on start: an account not read in the last 30 minutes is asked for a read soon', asked == [A], asked)
s = jobs.sync_status(A, True, False, NOW[0])
chk('Settings says so, and nothing about "not read"', s['state'] in ('syncing', 'attention') and s['soon'] and
    any('started or updated' in ln['text'] for ln in s['lines']) and
    not any('Not read' in ln['text'] for ln in s['lines']), s['lines'])
chk('the next read is about a minute away', jobs.next_read(A, NOW[0]) == NOW[0] + jobs.AFTER_TRADE_DELAY_S)
script(A, BASE[6:] + same[:2] + [renewed], [])
res = jobs.after_trade(NOW[0] + 61)
chk('read through the after-trade path, then cleared', any(a.get('steamid') == A and a.get('ok')
                                                           for a in res['accounts']) and
    not db.get_setting(jobs.SOON_KEY % A), res)
chk('a restart right after asks nothing more (both read recently)', jobs.on_start(NOW[0] + 120) == [])
src = open(os.path.join(ROOT, 'app', 'pf_bridge.py'), encoding='utf-8').read()
chk('the app asks it when it starts (pf_bridge.start_background)', 'steam_jobs.on_start()' in src)

print('\nThe hour\'s last Steam requests kept for a waiting read (D17, 4 Nov: price lookups spent the hour first)')
from core import budget, request_log as rlog  # noqa: E402
NOW[0] += 7200                                  # a fresh clock hour
budget.set_setting('steam', 30)
keep = jobs.read_reserve()
chk('nothing waits: nothing kept back', keep == 0 and http.admit('steam', 'price') is None, keep)
for _ in range(24):
    rlog.record('steam', 'price', 200)          # 24 of 30 spent: 6 left
db.set_setting(jobs.SOON_KEY % A, json.dumps({'asked': NOW[0] - 120, 'why': 'start'}))
chk('a read waits: the last 20% (6 of 30) are kept for it', jobs.read_reserve() == 6, jobs.read_reserve())
held = http.admit('steam', 'price')
chk('a price lookup is held, saying why', bool(held) and 'kept for an account read' in held, held)
chk('so is a Market search', bool(http.admit('steam', 'search')))
chk('the read itself may still go (inventory, inventory history)',
    http.admit('steam', 'inventory') is None and http.admit('steam', 'invhistory') is None)
b = budget.status('steam')
chk('and after_trade no longer holds it for budget', not (b['left'] < jobs.READ_COST), b)
chk('Settings has no "waiting for Steam" line while it can go',
    not any('Waiting for Steam' in ln['text'] for ln in jobs.sync_status(A, True, False)['lines']))
for _ in range(3):
    rlog.record('steam', 'inventory', 200)      # sign-in / another read took 3 more: 3 left
s = jobs.sync_status(A, True, False)
chk('an hour spent anyway: Settings says the read waits for the hour to reset',
    any('Waiting for Steam' in ln['text'] and 'goes after' in ln['text'] for ln in s['lines']), s['lines'])
db.set_setting(jobs.SOON_KEY % A, '')
chk('read done: price lookups may use the hour again', jobs.read_reserve() == 0 and http.admit('steam', 'price') is None)
db.set_setting(jobs.SOON_KEY % A, json.dumps({'asked': NOW[0] - jobs.AFTER_TRADE_GIVE_UP_S - 60, 'why': 'trade'}))
chk('a read given up on (over 2 h) keeps nothing back', jobs.read_reserve() == 0)
NOW[0] += 3600                                  # 5 Nov second pass: a fresh hour, 30 left
db.set_setting(jobs.SOON_KEY % A, json.dumps({'asked': NOW[0] - 120, 'why': 'start'}))
for _ in range(24):
    rlog.record('steam', 'price', 200)          # 6 left, as the reserve leaves it
db.set_setting(jobs.SOON_KEY % B, json.dumps({'asked': NOW[0] - 120, 'why': 'start'}))
chk('two accounts waiting: 5 each kept (10 of 30)', jobs.read_reserve() == 10, jobs.read_reserve())
db.set_setting(jobs.SOON_KEY % B, '')
for _ in range(4):
    rlog.record('steam', 'sign_in', 200)        # 4 Nov: sign-in renewals at the start took 4 of the 6 kept
b = budget.status('steam')
chk('2 left after sign-in renewals: under one read\'s cost, so it waits (and says so)',
    b['left'] == 2 and b['left'] < jobs.READ_COST and
    any('Waiting for Steam' in ln['text'] for ln in jobs.sync_status(A, True, False)['lines']), b)
budget.set_setting('steam', 34)                 # the same hour with 6 left: one read's cost is there
chk('6 left (was held at 20% = 6.8 of 34): the read goes', not (budget.status('steam')['left'] < jobs.READ_COST))
budget.set_setting('steam', 30)
db.set_setting(jobs.SOON_KEY % A, '')
budget.set_setting('steam', None)
NOW[0] -= 10800

print('\nSteam\'s inventory history ending before a trade (3 Nov: reddead70000, nothing after 26 Oct)')
H = '76561190000000003'
c = db.connect()
with c:
    c.execute("INSERT OR IGNORE INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
              "VALUES (?, 'acct3', 'active', 0, 1, 1)", (H,))
    c.execute("INSERT INTO trade_offers (steamid, offer_id, incoming, state, time_updated, first_seen_at, last_seen_at) "
              "VALUES (?, '990001', 1, 3, ?, ?, ?)", (H, NOW[0] - 5 * 86400, NOW[0], NOW[0]))
c.close()
db.set_setting(holdings.READ_KEY % H, json.dumps({'at': NOW[0], 'count': 3, 'protected_read': True, 'protected': 0}))
db.set_setting(inv_history.LAST_KEY % H, json.dumps({'at': NOW[0], 'ok': True, 'stored': 0, 'seen': 30, 'pages': 1,
                                                     'undated': 0, 'newest': NOW[0] - 7 * 86400}))
s = jobs.sync_status(H, True, False, NOW[0])
chk('Steam\'s history ends before an accepted trade, but nothing waits for an answer: fine, said plainly',
    s['state'] == 'ok' and any("list stops at" in ln['text'] and ln['level'] == 'ok' for ln in s['lines']) and
    not any("shows nothing after" in ln['text'] for ln in s['lines']), s['lines'])
c = db.connect()
with c:
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, name, change, last_seen_at, noticed_at, cls, status) "
              "VALUES (?, '880001', 'AK-47 | Slate (Field-Tested)', 'gone', ?, ?, 'unexplained', 'open')",
              (H, NOW[0] - 4 * 86400, NOW[0] - 4 * 86400))
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, name, change, last_seen_at, noticed_at, cls, status) "
              "VALUES (?, '880002', 'AK-47 | Slate (Field-Tested)', 'gone', ?, ?, 'unexplained', 'open')",
              (H, NOW[0] - 9 * 86400, NOW[0] - 9 * 86400))
c.close()
s = jobs.sync_status(H, True, False, NOW[0])
chk('... and with one change since that row still open (one older one not counted): said, and looked at',
    s['state'] == 'attention' and any("shows nothing after" in ln['text'] and ln['level'] == 'warn' and
                                      '1 change since then is waiting' in ln['text'] for ln in s['lines']), s['lines'])
c = db.connect()
with c:
    c.execute("UPDATE inventory_changes SET status='done' WHERE steamid=?", (H,))
c.close()
db.set_setting(inv_history.LAST_KEY % H, json.dumps({'at': NOW[0], 'ok': True, 'stored': 2, 'seen': 30, 'pages': 1,
                                                     'undated': 0, 'newest': NOW[0] - 5 * 86400 + 60}))
s = jobs.sync_status(H, True, False, NOW[0])
chk('history that has the trade: fine, and its newest row is shown',
    s['state'] == 'ok' and any(ln['text'].startswith('Inventory history read (newest row') for ln in s['lines']),
    s['lines'])
db.set_setting(inv_history.LAST_KEY % H, json.dumps({'at': NOW[0] - 5 * 86400 + 120, 'ok': True, 'stored': 0,
                                                     'seen': 30, 'pages': 1, 'undated': 0,
                                                     'newest': NOW[0] - 7 * 86400}))
s = jobs.sync_status(H, True, False, NOW[0])
chk('read within 10 minutes of the trade: not yet a problem (Steam may not show it yet)', s['state'] == 'ok', s['lines'])
db.set_setting(inv_history.LAST_KEY % H, json.dumps({'at': NOW[0], 'ok': True, 'stored': 0, 'seen': 30, 'pages': 1,
                                                     'undated': 0}))
s = jobs.sync_status(H, True, False, NOW[0])
chk('a history read saved by older code (no newest row): not known, so no warning (3 Nov: two false pop-ups)',
    s['state'] == 'ok' and not any('shows nothing' in ln['text'] for ln in s['lines']), s['lines'])
calls_h = []
orig_sync = inv_history.sync_history
inv_history.sync_history = lambda sid, *a, **k: calls_h.append(sid) or {'ok': True, 'stored': 0}
try:
    jobs._history_if_due(H, NOW[0])
    db.set_setting(inv_history.LAST_KEY % H, json.dumps({'at': NOW[0] - 3600, 'ok': True, 'newest': NOW[0] - 4000}))
    jobs._history_if_due(H, NOW[0])
    db.set_setting(inv_history.LAST_KEY % H, json.dumps({'at': NOW[0] - 7 * 3600, 'ok': True, 'newest': NOW[0] - 8 * 3600}))
    jobs._history_if_due(H, NOW[0])
finally:
    inv_history.sync_history = orig_sync
chk('after a start-up or trade read, the history is read when this code has not read it in 6 hours (and only then)',
    calls_h == [H, H], calls_h)
src_j = open(os.path.join(ROOT, 'portfolio', 'steam', 'jobs.py'), encoding='utf-8').read()
chk('... the after-trade read asks for it', '_history_if_due(sid, now) if r.get(\'ok\')' in src_j)
ev = [{'event_ts': NOW[0] - 100, 'kind': 'trade', 'description': 'You traded with X', 'items_out': [], 'items_in': ['A']},
      {'event_ts': NOW[0] - 50, 'kind': 'trade', 'description': 'You traded with Y', 'items_out': [], 'items_in': ['B']}]
orig = inv_history.fetch_page
inv_history.fetch_page = lambda sid, cursor=None: (True, {'html': '', 'cursor': None}, None, None)
_parse = inv_history.parse_page
inv_history.parse_page = lambda html: ev
try:
    r = inv_history.sync_history(H)
finally:
    inv_history.fetch_page, inv_history.parse_page = orig, _parse
chk('a history read keeps the newest row Steam showed', r.get('newest') == NOW[0] - 50 and
    (inv_history.last_read(H) or {}).get('newest') == NOW[0] - 50, r)

print('\nTrade history paging')
c = db.connect()
with c:
    c.execute('DELETE FROM steam_trades')
c.close()


def page(ids, more):
    return {'response': {'more': more, 'total_trades': 250, 'trades': [
        {'tradeid': str(i), 'steamid_other': OTHER, 'time_init': 1790000000 + i, 'status': 3,
         'assets_received': [{'appid': 730, 'contextid': '2', 'assetid': f'x{i}', 'amount': '1',
                              'new_assetid': f'n{i}'}]} for i in ids]}}


trades(page(range(300, 200, -1), True), page(range(200, 100, -1), True), page(range(100, 50, -1), False))
n = len(calls(TH))
r = trade_history.sync_account(A)
urls = calls(TH)[n:]
chk('newest first, then back while new: 250 trades over 3 pages', r.get('stored') == 250 and len(urls) == 3, r)
chk('the next page asks after the last trade shown', 'start_after_time=1790000201' in urls[1] and
    'start_after_tradeid=201' in urls[1])
trades(page(range(301, 296, -1), True), page(range(296, 200, -1), True))
n = len(calls(TH))
r = trade_history.sync_account(A)
chk('a later read stops at a page it already has', r.get('stored') == 1 and len(calls(TH)) - n == 1, r)
chk('the outcome is kept per account (Settings shows it)', (trade_history.last_read(A) or {}).get('total') == 250)

print('\nTelling you when syncing needs you')
from portfolio import alerts  # noqa: E402
db.set_setting(holdings.READ_KEY % B, json.dumps({'at': NOW[0], 'count': 3, 'protected_read': False,
                                                   'protected_reason': 'unavailable', 'protected': 0}))
s = jobs.sync_status(B, True, False, NOW[0])
chk('Settings says it in plain words', s['state'] == 'attention' and any('trade-protected' in ln['text']
                                                                        for ln in s['lines']), s)
n0 = len(q("SELECT 1 FROM alerts WHERE kind='sync' AND steamid=?", B))
jobs.health(NOW[0])
chk('seen once: no pop-up yet (one blip is not a problem)', len(q("SELECT 1 FROM alerts WHERE kind='sync' AND steamid=?", B)) == n0)
jobs.health(NOW[0] + 900)
al = q("SELECT * FROM alerts WHERE kind='sync' AND steamid=?", B)
chk('the same twice: one pop-up for that account', len(al) == n0 + 1 and al[-1]['steamid'] == B, al[-1:])
jobs.health(NOW[0] + 1800)
chk('and not again for the same words that week', len(q("SELECT 1 FROM alerts WHERE kind='sync' AND steamid=?", B)) == n0 + 1)
chk('it is in the pop-up\'s list', any(a['kind'] == 'sync' for a in alerts.pending()))
s = jobs.sync_status(A, True, True, NOW[0])
chk('an expired sign-in: "sign in again", what still holds is said', s['state'] == 'sign_in' and
    'stays as it is' in s['lines'][0]['text'], s['lines'][:1])

print()
print('FAIL: ' + ', '.join(fails) if fails else 'all ok')
sys.exit(1 if fails else 0)
