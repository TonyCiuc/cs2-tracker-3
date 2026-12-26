#!/usr/bin/env python3
"""Platform redesign, step 2 (20 Oct 2026): the Inventory tab's account
picker and Storage Units, in a real browser (headless Chromium through
tools/cdp.py) against the offline copy (tools/serve_offline.py: network
blocked, throwaway data).

The copy holds one Portfolio account with a stored web read and two copies
in a Storage Unit, one applied Storage Units read, and nothing watched.
Checks (the plan's scenarios):
  * the picker opens on your account (from the Pi, not this browser), with
    "Watch or look up"; your account shows what the Portfolio stored: the
    inventory and the Storage Units' copies, each with its unit, and a Where
    filter; copies with nothing of their own stacked as one tile; nothing
    is read from Steam for it;
  * beside it, Storage Units: the units, the Read button (signed in for
    Storage Units: no, so the sign-in), the past read with Undo (asked
    first, inline);
  * watch an account: its chip has the eye, its view has no Portfolio marks,
    no costs and no Storage Units, and says it is never part of your
    Portfolio (76, 77); rename it; stop watching it;
  * watching your own account is refused (69); Steam not answering for a
    watched account says so in words (74); a quick switch between accounts
    never mixes two grids (78);
  * at 360 and 390 px: no sideways scroll, 44 px targets; no script errors.

    python -X utf8 tools/test_inventory_picker.py
"""
import atexit
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import cdp  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


if not cdp.available():
    print('  skip: no chromium')
    sys.exit(0)

TMP = tempfile.mkdtemp(prefix='invpick-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
A, W, X = '76561198000000001', '76561198000000055', '76561198000000066'
data = os.path.join(TMP, 'data')
os.makedirs(os.path.join(data, 'portfolio'))
src = sqlite3.connect(f'file:{os.path.join(ROOT, "cs2tracker.db")}?mode=ro', uri=True)
dst = sqlite3.connect(os.path.join(data, 'cs2tracker.db'))
src.backup(dst)
src.close()


def item(aid, mhn, typ):
    return {'asset_id': aid, 'name': mhn, 'market_hash_name': mhn, 'type': typ, 'weapon': None, 'exterior': None,
            'quality': None, 'rarity': 'Base Grade', 'rarity_color': '#b0c3d9', 'stattrak': False, 'souvenir': False,
            'tradable': True, 'marketable': True, 'icon': None, 'inspect': None, 'inspectable': False, 'steam_url': None,
            'csfloat_url': None, 'float': None, 'paint_seed': None, 'stickers': [], 'charms': [], 'patches': []}


MINE = [item('a1', 'Revolution Case', 'Base Grade Container'), item('a2', 'Fever Case', 'Base Grade Container')]
THEIRS = [item('w1', 'Kilowatt Case', 'Base Grade Container'), item('w2', 'Kilowatt Case', 'Base Grade Container'),
          item('w3', 'Dreams & Nightmares Case', 'Base Grade Container')]
now = int(time.time())
for sid, items in ((A, MINE), (W, THEIRS)):
    dst.execute('INSERT OR REPLACE INTO cache VALUES (?,?,?,?)',
                (f'inv_{sid}', json.dumps({'items': items, 'count': len(items), 'complete': True}), now, now + 86400))
dst.commit()
dst.close()

SEED = r'''
import json, sys, time
sys.path.insert(0, sys.argv[1])
from core import db
A = sys.argv[2]
db.init()
now = int(time.time()); c = db.connect()
with c:
    c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
              "VALUES (?, 'main account', 'active', 1, 1, 1)", (A,))
    def H(name, qty, cost):
        return c.execute("INSERT INTO holdings (steamid, market_hash_name, name, type, quantity, status, buy_price, "
                         "buy_currency, cost_known, created_at, updated_at) VALUES (?,?,?,'Base Grade Container',?,"
                         "'draft',?,'GBP',?,1,1)", (A, name, name, qty, cost, qty)).lastrowid
    rv, fv = H('Revolution Case', 3, 0.5), H('Fever Case', 1, 0.4)
    for aid, hid, stored in (('a1', rv, 0), ('a2', fv, 0), ('s1', rv, 1), ('s2', rv, 1)):
        c.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, in_storage, storage_unit_id, origin, "
                  "review, cost, cost_currency, cost_source, first_seen_at, last_seen_at) VALUES (?,?,?,?,?,?,?,?,?,'GBP',"
                  "'typed',1,1)", (A, aid, hid, 1 - stored, stored, 'u1' if stored else None,
                                   'storage_read' if stored else None, 'kept' if stored else None,
                                   0.5 if hid == rv else 0.4))
    c.execute("INSERT INTO storage_units (steamid, unit_id, name, item_count, loaded_count, read_at) "
              "VALUES (?, 'u1', 'Cases', 2, 2, ?)", (A, now - 600))
    rid = c.execute("INSERT INTO storage_reads (steamid, at, status, detail_json) VALUES (?, ?, 'applied', ?)",
                    (A, now - 600, json.dumps({'units': 1, 'stored': 2, 'complete': True, 'undo': {'inserted': []},
                                               'report': {'before': {'copies': 2, 'stored': 0},
                                                          'after': {'copies': 4, 'stored': 2}, 'added': 2}}))).lastrowid
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, name, change, noticed_at, cls, evidence, status, "
              "decision, decided_at) VALUES (?, ?, 'Storage Unit read', 'storage_read', ?, 'storage_read', ?, 'done', "
              "'storage_read', ?)", (A, f'read:{rid}', now - 600, json.dumps(
                  {'source': 'storage_read', 'read_id': rid, 'report': {'before': {'copies': 2, 'stored': 0},
                                                                        'after': {'copies': 4, 'stored': 2},
                                                                        'added': 2}}), now - 600))
c.close()
'''
r = subprocess.run([sys.executable, '-X', 'utf8', '-I', '-c', SEED, os.path.join(ROOT, 'portfolio'), A],
                   env=dict(os.environ, TRACK2P_DATA=os.path.join(data, 'portfolio'),
                            CS2T_SECRETS_DIR=os.path.join(TMP, 'seed-secrets')),
                   capture_output=True, text=True, timeout=120)
if r.returncode:
    sys.exit('FAIL: could not make the test Portfolio:\n' + r.stderr[-2000:])

with socket.socket() as s:
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
block = 'http://127.0.0.1:9'
log = open(os.path.join(TMP, 'server.log'), 'w')
proc = subprocess.Popen([sys.executable, '-X', 'utf8', '-B', os.path.join(ROOT, 'tools', 'serve_offline.py')], cwd=ROOT,
                        env=dict(os.environ, OFFLINE_PORT=str(port), OFFLINE_PF_DATA=data, TMPDIR=TMP, HTTP_PROXY=block,
                                 HTTPS_PROXY=block, http_proxy=block, https_proxy=block),
                        stdout=log, stderr=subprocess.STDOUT)
atexit.register(lambda: (proc.terminate(), proc.wait(10)))
BASE = f'http://127.0.0.1:{port}'
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))
for _ in range(240):
    try:
        DIRECT.open(BASE + '/api/status', timeout=2).read()
        break
    except Exception:
        if proc.poll() is not None:
            break
        time.sleep(0.5)
else:
    sys.exit('FAIL: the offline copy did not start')

p = cdp.Page(1400, 1000)
atexit.register(p.close)


def wait(expr, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if p.eval(expr):
            return True
        p.pump(0.25)
    return False


def text(sel):
    return p.eval(f"(document.querySelector({json.dumps(sel)}) || {{}}).innerText || ''")


p.goto(BASE + '/', 2)
p.eval("localStorage.setItem('cs2t_inv_view', 'ingame'); localStorage.setItem('cs2t_keys_setup_seen', '1'); 1")
p.goto(BASE + '/', 4)
p.eval("showTab('inventory'); 1")

print('your account, as the Portfolio stored it')
chk('the picker opens on your account (from the Pi)', wait("invSid === '" + A + "' && INVENTORY.length === 3", 20),
    p.eval("[invSid, INVENTORY.length]"))
chk('... its chip is on, and there is "Watch or look up"', 'main account' in text('.inv-pick.on')
    and 'Watch or look up' in text('#invPicker'), text('#invPicker'))
chk('the inventory and the Storage Units copies: the two same ones stacked, with their unit',
    p.eval("INVENTORY.filter(i => i.where === 'storage').map(i => i.storage_unit.name + ' x' + i.count).join()") == 'Cases x2'
    and p.eval("[...document.querySelectorAll('.ig-tag.su')].map(e => e.textContent).join()") == '×2',
    p.eval("[...document.querySelectorAll('.ig-tag.su')].map(e => e.textContent).join()"))
p.eval("document.getElementById('invWhere').value = 'storage'; renderInventory(); 1")
chk('Where: in Storage Units', p.eval("document.getElementById('invCount').textContent") == '2 / 4 items'
    and not p.eval("document.getElementById('invWhere').hidden"))
p.eval("document.getElementById('invWhere').value = 'all'; renderInventory(); 1")
st = text('#invStore')
chk('Storage Units beside it: the units and copies counted', '1 unit · 2 copies counted' in st, st)
chk('... not signed in for Storage Units: the sign-in, not the Read button', 'Sign in for Storage Units' in st
    and not p.eval("[...document.querySelectorAll('#invStore button')].some(b => /Read Storage Units/.test(b.textContent))"))
p.eval("document.getElementById('invStoreReads').open = true; 1")
chk('the past read, with what it counted and Undo', wait("/4 copies counted \\(was 2\\)/.test(document.getElementById('invStoreReadsBody').innerText)"
                                                       " && !!document.querySelector('#invStoreReadsBody button')"),
    text('#invStoreReadsBody'))
p.eval("document.querySelector('#invStoreReadsBody button').click(); 1")
chk('Undo asks first, here (no pop-up)', wait("/Undo this read\\?/.test(document.getElementById('invStoreReadsBody').innerText)"))
p.eval("[...document.querySelectorAll('#invStoreReadsBody button')].find(b => b.textContent.trim() === 'Keep').click(); 1")
chk('Keep leaves it applied', wait("!/Undo this read\\?/.test(document.getElementById('invStoreReadsBody').innerText)"))

print('the cash-out totals count copies, not names')
import urllib.parse  # noqa: E402
q = urllib.parse.quote('Revolution Case\x1fFever Case')
one = json.loads(DIRECT.open(BASE + f'/api/cashout?names={q}').read())['data']
many = json.loads(DIRECT.open(BASE + f'/api/cashout?names={q}&qty=' + urllib.parse.quote('3\x1f1')).read())['data']
rev = (one['items'].get('Revolution Case') or {}).get('spNet')
chk('three of a case count three times', rev is not None and abs(many['summary']['skinportCash']
    - one['summary']['skinportCash'] - 2 * rev) < 0.011, (one['summary'], many['summary'], rev))
chk('... and the copies are counted as copies', many['summary']['total'] == one['summary']['total'] + 2,
    (one['summary']['total'], many['summary']['total']))
chk('the page sends the copies it holds', wait("/of 4 here/.test((document.querySelector('.co-note') || {}).innerText || '')", 20),
    p.eval("(document.querySelector('.co-note') || {}).innerText"))

print('watched accounts')
p.eval("invToggleSwitch(); 1")
p.eval(f"document.getElementById('invSwitchInput').value = '{A}'; invWatchAdd(); 1")
chk('69: your own account cannot be watched', wait("/already your account/.test(document.getElementById('invBanner').innerText)"),
    text('#invBanner'))
p.eval(f"document.getElementById('invSwitchInput').value = '{W}'; document.getElementById('invSwitchName').value = 'Friend';"
       " invWatchAdd(); 1")
chk('watched: a chip with the eye, and its inventory', wait("invSid === '" + W + "' && INVENTORY.length === 3", 20)
    and p.eval("!!document.querySelector('.inv-pick.on[data-kind=\"watched\"] .ti-eye')"), text('#invPicker'))
chk('76/77: never part of your Portfolio: no marks, no costs, no Storage Units',
    'never part of your Portfolio' in text('#invWho') and p.eval("document.querySelectorAll('.ig-pf').length") == 0
    and p.eval("document.getElementById('invStore').hidden"), text('#invWho'))
watched = json.loads(DIRECT.open(BASE + '/pf/api/watched').read())['data']['watched']
chk('kept on the Pi, with its name', [(x['steamid'], x['name']) for x in watched] == [(W, 'Friend')], watched)
pf = json.loads(DIRECT.open(BASE + '/pf/api/holdings').read())['data']['holdings']
chk("nothing of it is in the Portfolio", not any(h['steamid'] == W for h in pf))
p.eval("invWatchRenameOpen(); document.getElementById('invRenameInput').value = 'Best friend'; invWatchRename(); 1")
chk('renamed', wait("/Best friend/.test(document.getElementById('invPicker').innerText)"), text('#invPicker'))

print('a quick switch never mixes two grids (78)')
p.eval(f"invPick('{A}'); invPick('{W}'); invPick('{A}'); 1")
chk('the last pick wins', wait("invSid === '" + A + "' && INVENTORY.length === 3 && !INVENTORY.some(i => i.asset_id === 'w1')", 20)
    and p.eval("!!document.querySelector('.inv-pick.on[data-kind=\"own\"]')"), p.eval("[invSid, INVENTORY.length]"))

print('Steam not answering for a watched account (74)')
p.eval(f"invToggleSwitch(); document.getElementById('invSwitchInput').value = '{X}'; invWatchAdd(); 1")
chk('said in words, with no grid of someone else', wait("/Steam didn.t answer/.test(document.getElementById('invBanner').innerText)", 30)
    and p.eval("INVENTORY.length") == 0, text('#invBanner'))

print('stop watching')
p.eval(f"invPick('{W}'); 1")
wait("invSid === '" + W + "'", 20)
p.eval("invWatchRemove(); 1")
chk('asked first, here', wait("/Stop watching this account\\?/.test(document.getElementById('invWhoActions').innerText)"))
p.eval("invWatchRemove(); 1")
chk('no longer watched: still on screen, kept nowhere', wait("!document.querySelector('.inv-pick[data-sid=\"" + W + "\"]')")
    and 'Looking at another account' in text('#invWho'), text('#invWho'))

for w in (360, 390):
    p.size(w, 800, 2, True)
    p.eval(f"invPick('{A}'); 1")
    wait("invSid === '" + A + "' && !!document.querySelector('#invStore .inv-store-head')", 20)
    p.pump(1)
    m = p.eval("[document.documentElement.scrollWidth, document.documentElement.clientWidth, Math.min(...[...document."
               "querySelectorAll('.inv-pick, #invStore .btn')].map(b => b.getBoundingClientRect().height))]")
    chk(f'at {w} px no sideways scroll, 44 px chips and buttons', m and m[0] <= m[1] and m[2] >= 44, m)
p.size(1400, 1000)

SHOTS = sys.argv[sys.argv.index('--shots') + 1] if '--shots' in sys.argv else None
if SHOTS:                                   # for a look: your account (with Storage Units) and a watched one
    os.makedirs(SHOTS, exist_ok=True)
    for theme in ('dark', 'light'):
        p.eval(f"document.documentElement.setAttribute('data-theme', '{theme}'); 1")
        for w, h, mob in ((1400, 1000, False), (390, 844, True)):
            p.size(w, h, 2 if mob else 1, mob)
            p.eval(f"invPick('{A}'); 1")
            wait("invSid === '" + A + "' && !!document.querySelector('#invStore .inv-store-head')", 20)
            p.eval("document.getElementById('invStoreReads').open = true; window.scrollTo(0, 0); 1")
            p.pump(1.5)
            p.screenshot(os.path.join(SHOTS, f'inventory-own-{theme}-{w}.png'))
    p.size(1400, 1000)

errs = [e for e in p.events if e[0] == 'exception']
chk('no script errors', not errs, json.dumps(errs)[:600])

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
