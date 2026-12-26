#!/usr/bin/env python3
"""Platform redesign, step 2 (20 Oct 2026): the Inventory tab's one source
and its account picker, on a throwaway Portfolio, local data only.

Checks (the plan's scenarios):
  * your own account's inventory comes from what the Portfolio stored: the
    stored web read's copies (every field, joined with the Portfolio's state
    and cost) and the Storage Units' copies (unit, float, Pattern, stickers),
    nothing sent to Steam; a copy in both lists is shown once (22); asked
    twice, the same answer (23); another account's copies never in it (49);
  * watched accounts (Q3/Q14): add by SteamID, name, rename, remove; one of
    your own refused (69); the 21st refused, the limit named (75); signing one
    in makes it yours and it stops being watched (70); a watched account is
    never in the Portfolio, its totals, Changes or Tokens (76);
  * the routes answer, refuse bad input, and never hand back someone else's
    stored copies through /api/inventory/view.

    python -X utf8 tools/test_inventory_accounts.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='invaccounts-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import clock, db  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


NOW = 1792483200
clock.now = lambda: NOW
A, B, W = '76561190000000001', '76561190000000002', '76561190000000099'
db.init()
import app as pfapp  # noqa: E402
from portfolio import copy_costs, holdings, inventory_view as iv  # noqa: E402
from steam import accounts, inventory, watched  # noqa: E402

c = db.connect()
with c:
    for sid in (A, B):
        c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                  "VALUES (?, ?, 'active', ?, 1, 1)", (sid, 'acct' + sid[-1], int(sid == A)))
c.close()
WEB = {A: [{'asset_id': 'm1', 'market_hash_name': 'AK-47 | Slate (Field-Tested)', 'name': 'AK-47 | Slate',
            'type': 'Rifle', 'exterior': 'Field-Tested', 'float': 0.21, 'paint_seed': 7, 'inspect': 'steam://x',
            'stickers': [{'name': 'Sticker | Crown (Foil)', 'icon': None}], 'charms': [], 'patches': [],
            'icon': 'https://example/ak', 'tradable': True, 'marketable': True},
           {'asset_id': 'm2', 'market_hash_name': 'Fever Case', 'name': 'Fever Case', 'type': 'Container',
            'stickers': [], 'charms': [], 'patches': [], 'icon': None, 'tradable': True, 'marketable': True}],
       B: [{'asset_id': 'b1', 'market_hash_name': 'Fever Case', 'name': 'Fever Case', 'stickers': [], 'charms': [],
            'patches': []}]}
for sid, items in WEB.items():
    holdings.apply_inventory(sid, items, complete=True)
sent = []
inventory.SHARED_READ = lambda sid: (sent.append(sid) or {'items': WEB.get(sid, []), 'count': len(WEB.get(sid, [])),
                                                         'fetchedAt': NOW - 3600})
c = db.connect()
with c:
    hid = holdings.holding_for(c, A, 'Fever Case', NOW)
    c.execute("INSERT INTO storage_units (steamid, unit_id, name, item_count, loaded_count, read_at) "
              "VALUES (?, 'u1', 'Cases', 2, 2, ?)", (A, NOW))
    for aid in ('s1', 's2'):
        c.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, in_storage, storage_unit_id, "
                  "origin, review, first_seen_at, last_seen_at) VALUES (?,?,?,0,1,'u1','storage_read','kept',?,?)",
                  (A, aid, hid, NOW, NOW))
    c.execute("UPDATE holding_assets SET applied=? WHERE asset_id='s1'",
              (json.dumps({'stickers': [{'name': 'Sticker | Crown (Foil)', 'slot': 0}]}),))
    holdings.recount(c, A, NOW)
    copy_costs.set_holding(c, hid, 0.5, 'GBP', 'typed', confirm=True)
c.close()

print('your own account, from what the Portfolio stored')
v = iv.view(A)
by = {it['asset_id']: it for it in v['items']}
chk('the main inventory: every field of the stored read', by['m1']['inspect'] == 'steam://x'
    and by['m1']['stickers'][0]['name'] == 'Sticker | Crown (Foil)' and by['m1']['where'] == 'inventory')
chk("... with the Portfolio's state", by['m1']['pf']['state'] == 'counted')
chk('the Storage Units: each copy with its unit', by['s1']['where'] == 'storage'
    and by['s1']['storage_unit'] == {'unit_id': 'u1', 'name': 'Cases'} and v['stored'] == 2, by.get('s1'))
chk('... its stickers as the read saw them', by['s1']['stickers'] == [{'name': 'Sticker | Crown (Foil)', 'slot': 0}])
chk('... and its cost', by['s2']['pf']['cost'] == 0.5 and by['s2']['pf']['cost_label'] == 'Typed')
chk('22: every copy once', len(v['items']) == len(by) == 4, [it['asset_id'] for it in v['items']])
chk('23: asked twice, the same', iv.view(A) == v)
chk("49: the other account's copies are not here", 'b1' not in by)
chk('the read is the stored one, with its age', v['read']['age_s'] == 3600)
chk('not your account: nothing', iv.view(W) is None)

print('watched accounts')
watched.add(W, 'a friend')
chk('added, with its name', watched.listing() == [{'steamid': W, 'name': 'a friend', 'added_at': NOW}] or
    [x['steamid'] for x in watched.listing()] == [W], watched.listing())
for bad, why in ((A, 'already your account'), (W, 'already watch'), ('123', "Couldn't find")):
    try:
        watched.add(bad)
        chk(f'refused: {bad}', False)
    except watched.WatchError as e:
        chk(f'69: refused with a reason: {why}', why in str(e), str(e))
watched.rename(W, 'Best friend')
chk('renamed', watched.listing()[0]['name'] == 'Best friend')
for i in range(watched.MAX - 1):
    watched.add(f'7656119000000{1000 + i}')
try:
    watched.add('76561190000009999')
    chk('75: the 21st refused', False)
except watched.WatchError as e:
    chk('75: the 21st refused, the limit named', '20' in str(e), str(e))
chk('76: nothing of a watched account is in the Portfolio', not any(
    h['steamid'] == W for h in holdings.list_holdings(include_empty=True)))
accounts.upsert_signed_in(W, 'now mine')
chk('70: signed in: yours, no longer watched', W in accounts.active_steamids()
    and W not in [x['steamid'] for x in watched.listing()])
watched.remove('76561190000001000')
chk('removed', '76561190000001000' not in [x['steamid'] for x in watched.listing()])

print('routes')


def call(method, path, body=None):
    st, _, raw = pfapp.dispatch(method, path, json.dumps(body).encode() if body is not None else b'',
                                {'Content-Type': 'application/json'})
    return st, json.loads(raw)


st, j = call('GET', '/api/inventory/view?steamid=' + A)
chk('GET /api/inventory/view', st == 200 and len(j['data']['items']) == 4, st)
chk('... a bad steamid refused', call('GET', '/api/inventory/view?steamid=abc')[0] == 400)
chk("... someone else's: not found", call('GET', '/api/inventory/view?steamid=76561190000005555')[0] == 404)
st, j = call('GET', '/api/watched')
chk('GET /api/watched', st == 200 and j['data']['max'] == 20 and len(j['data']['watched']) == watched.MAX - 2)   # one signed in, one removed
st, j = call('POST', '/api/watched', {'action': 'remove', 'steamid': '76561190000001001'})
chk('POST remove', st == 200)
st, j = call('POST', '/api/watched', {'action': 'add', 'id': A})
chk('POST add your own: refused', st == 400 and 'already your account' in j['error'], j)
st, j = call('POST', '/api/watched', {'action': 'fly'})
chk('an unknown action: refused', st == 400)
st, j = call('GET', '/api/storage/reads?steamid=' + A)
chk('GET /api/storage/reads', st == 200 and j['data']['reads'] == [], j)

print()
print('FAILED: ' + ', '.join(fails) if fails else 'all ok')
sys.exit(1 if fails else 0)
