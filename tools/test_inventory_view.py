#!/usr/bin/env python3
"""Phase I (16 Oct 2026): "Add to Portfolio" on the Inventory tab, in a real
browser (headless Chromium through tools/cdp.py) against the offline copy
(tools/serve_offline.py: network blocked, throwaway data).

The copy holds one Portfolio account with copies in every state (counted,
waiting in Changes, hidden baseline, Not mine, never read, a Service Medal)
and a cached Steam inventory showing them. Checks:
  * each tile carries its mark (In Portfolio / Waiting / Not mine / Add);
    the medal gets none;
  * the item window says how many copies here are in the Portfolio, fills
    the price in with today's price and names the marketplace, and says
    "was -> will be";
  * Add counts the copy (the mark turns to In Portfolio, Changes lists it
    as answered), and Undo puts it back, both from the item window;
  * the Not mine copy offers "Add anyway"; the medal offers nothing;
  * cards show the same line; "Not in Portfolio only" lists the rest;
  * another account's inventory shows no marks;
  * at 390 px the item window fits the screen; no script errors.

    python -X utf8 tools/test_inventory_view.py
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

TMP = tempfile.mkdtemp(prefix='invview-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
A, OTHER = '76561198000000001', '76561198000000077'
AK, ST, CASE, GL = ('AK-47 | Redline (Field-Tested)', 'Sticker | Cologne 2026 Gold', 'Revolution Case',
                    'Glock-18 | Fade (Factory New)')
data = os.path.join(TMP, 'data')
os.makedirs(os.path.join(data, 'portfolio'))
src = sqlite3.connect(f'file:{os.path.join(ROOT, "cs2tracker.db")}?mode=ro', uri=True)
dst = sqlite3.connect(os.path.join(data, 'cs2tracker.db'))
src.backup(dst)
src.close()


def item(aid, mhn, typ, rarity, color, ext=None, fl=None, seed=None, marketable=True):
    return {'asset_id': aid, 'name': mhn.replace(f' ({ext})', '') if ext else mhn, 'market_hash_name': mhn,
            'type': typ, 'weapon': None, 'exterior': ext, 'quality': None, 'rarity': rarity, 'rarity_color': color,
            'stattrak': False, 'souvenir': False, 'tradable': marketable, 'marketable': marketable, 'icon': None,
            'inspect': None, 'inspectable': False, 'steam_url': None, 'csfloat_url': None, 'float': fl,
            'paint_seed': seed, 'stickers': [], 'charms': [], 'patches': []}


ITEMS = [item('a1', AK, 'Classified Rifle', 'Classified', '#d32ce6', 'Field-Tested', 0.21, 101),
         item('a2', AK, 'Classified Rifle', 'Classified', '#d32ce6', 'Field-Tested', 0.25, 102),
         item('a3', AK, 'Classified Rifle', 'Classified', '#d32ce6', 'Field-Tested', 0.31, 103),
         item('b1', ST, 'Exotic Sticker', 'Exotic', '#8847ff'), item('b2', ST, 'Exotic Sticker', 'Exotic', '#8847ff'),
         item('b3', ST, 'Exotic Sticker', 'Exotic', '#8847ff'),
         item('d1', CASE, 'Base Grade Container', 'Base Grade', '#b0c3d9'),
         item('n1', GL, 'Restricted Pistol', 'Restricted', '#8847ff', 'Factory New', 0.012, 661),
         item('m1', '2024 Service Medal', 'Extraordinary Collectible', 'Extraordinary', '#eb4b4b', marketable=False)]
now = int(time.time())
for sid in (A, OTHER):
    dst.execute('INSERT OR REPLACE INTO cache VALUES (?,?,?,?)',
                (f'inv_{sid}', json.dumps({'items': ITEMS, 'count': len(ITEMS), 'complete': True}), now, now + 86400))
dst.commit()
dst.close()

SEED = r'''
import sys, time
sys.path.insert(0, sys.argv[1])
from core import db
from marketplaces import markets
A = sys.argv[2]
db.init(); markets.set_fee('waxpeer', 6)
db.set_setting('changes.auto', '0')    # platform step 1: answers are automatic; off here to see the questions
now = int(time.time()); c = db.connect()
with c:
    c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
              "VALUES (?, 'main account', 'active', 1, 1, 1)", (A,))
    def H(name, typ, qty, cost, price):
        hid = c.execute("INSERT INTO holdings (steamid, market_hash_name, name, type, quantity, status, buy_price, "
                        "buy_currency, created_at, updated_at) VALUES (?,?,?,?,?,'draft',?,'GBP',1,1)",
                        (A, name, name, typ, qty, cost)).lastrowid
        c.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                  "VALUES (?, 'waxpeer', 'ask', NULL, ?, ?, 'GBP', 5)", (name, now, price))
        return hid
    ak = H('AK-47 | Redline (Field-Tested)', 'Classified Rifle', 2, 8.0, 11.2)
    st = H('Sticker | Cologne 2026 Gold', 'Exotic Sticker', 1, 0.03, 0.41)
    ca = H('Revolution Case', 'Base Grade Container', 0, None, 0.62)
    for aid, hid, review in (('a1', ak, None), ('a2', ak, 'kept'), ('a3', ak, 'pending'), ('b1', st, 'baseline'),
                             ('b2', st, 'baseline'), ('b3', st, None), ('d1', ca, 'dismissed')):
        c.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, last_seen_at, "
                  "review) VALUES (?,?,?,1,1,1,?)", (A, aid, hid, review))
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, cls, status) "
              "VALUES (?, 'a3', ?, 'AK-47 | Redline (Field-Tested)', 'unregistered', ?, 'unregistered', 'open')",
              (A, ak, now - 3600))
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, cls, status, "
              "decision, decided_at) VALUES (?, 'd1', ?, 'Revolution Case', 'unregistered', ?, 'unregistered', 'done', "
              "'not_mine', ?)", (A, ca, now - 7200, now - 7000))
c.close()
db.set_setting('prices.waxpeer.prices.last', now)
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


def box():
    return p.eval("(document.getElementById('iiPf') || {}).innerText || ''")


p.goto(BASE + '/', 2)
p.eval(f"localStorage.setItem('cs2t_steamid', '{A}'); localStorage.setItem('cs2t_inv_view', 'ingame'); "
       "localStorage.setItem('cs2t_inv_tile', 'inspect'); localStorage.setItem('cs2t_keys_setup_seen', '1'); 1")
p.goto(BASE + '/', 4)
p.eval("showTab('inventory'); 1")
chk('the marks arrive', wait("document.querySelectorAll('.ig-pf').length >= 8"))
marks = json.loads(p.eval("JSON.stringify(Object.fromEntries(invTileList.map((it, i) => [it.asset_id, "
                          "(document.querySelector(`.ig-t[data-i=\"${i}\"] .ig-pf`) || {}).textContent || '']))) "))
chk('each tile carries its mark', marks == {'a1': 'In Portfolio', 'a2': 'In Portfolio', 'a3': 'Waiting', 'b1': 'Add',
                                            'b2': 'Add', 'b3': 'In Portfolio', 'd1': 'Not mine', 'n1': 'Add', 'm1': ''},
    marks)

p.eval("invPfOpenAsset('a3'); 1")
chk('the item window shows the Portfolio box', wait("/will be/.test((document.getElementById('iiPf') || {}).innerText)"))
t = box()
chk('it says what the Portfolio holds and waits', 'Not counted yet' in t and '2 of the 3 copies here' in t
    and '£8.00 each' in t, t)
chk("it fills in today's price and names the marketplace", p.eval("document.getElementById('iiPfPrice').value") == '11.20'
    and 'on Waxpeer' in t, t)
chk('it says was -> will be', 'was £8.00 → will be £9.07' in t, t)
p.eval("invPfCur.typed = '9'; invPfPaint(); invPfPreview(); 1")
chk('a typed price changes the average', wait("/will be £8\\.33/.test(document.getElementById('iiPf').innerText)"), box())
p.eval("invPfAdd(); 1")
chk('Add counts the copy', wait("/Added 1 copy at £9\\.00/.test(document.getElementById('iiPf').innerText)"), box())
chk('its tile turns to In Portfolio', wait("[...document.querySelectorAll('.ig-pf')].filter(e => e.textContent === "
                                           "'In Portfolio').length === 4"))
st = json.loads(DIRECT.open(BASE + f'/pf/api/inventory/status?steamid={A}').read())['data']
chk('the Portfolio counts it at the average', st['assets']['a3'] == 'counted'
    and abs(st['holdings'][AK]['buy_price'] - 8.3333) < 1e-3 and st['holdings'][AK]['counted'] == 3, st['holdings'][AK])
ans = json.loads(DIRECT.open(BASE + '/pf/api/confirmations').read())['data']['answered']
chk('Changes lists it as answered', any(a['change'] == 'inventory_add' for a in ans))
p.eval("invPfUndo(); 1")
chk('Undo from the window', wait("/Undone/.test(document.getElementById('iiPf').innerText)"), box())
st = json.loads(DIRECT.open(BASE + f'/pf/api/inventory/status?steamid={A}').read())['data']
chk('the copy is waiting again at the old price', st['assets']['a3'] == 'pending'
    and st['holdings'][AK]['buy_price'] == 8.0, st['holdings'][AK])

p.eval("closeInvInspect(); invPfOpenAsset('b1'); 1")
chk('a hidden copy: add the missing 2', wait("/Add 2 copies to Portfolio/.test(document.getElementById('iiPf').innerText)"),
    box())
p.eval("closeInvInspect(); invPfOpenAsset('d1'); 1")
chk('a Not mine copy: Add anyway', wait("/Add anyway/.test(document.getElementById('iiPf').innerText)")
    and 'You said this copy was Not mine' in box(), box())
p.eval("closeInvInspect(); invPfOpenAsset('m1'); 1")
p.pump(1)
chk('a medal: nothing to add', 'no market' in box() and not p.eval("!!document.getElementById('iiPfGo')"), box())
p.eval("closeInvInspect(); setInvView('cards'); 1")
p.pump(1)
lines = p.eval("document.querySelectorAll('#invGrid .inv-pfline').length")
adds = p.eval("document.querySelectorAll('#invGrid .inv-pfline button').length")
chk('cards carry the same line, with Add where it can be added', lines == 8 and adds == 5, (lines, adds))
p.eval("document.getElementById('invHighlight').value = 'notpf'; renderInventory(); 1")
chk('"Not in Portfolio only" lists the rest', p.eval("document.getElementById('invCount').textContent") == '5 / 9 items')
p.eval("document.getElementById('invHighlight').value = 'all'; setInvView('ingame'); 1")

p.size(390, 844, 2, True)
p.pump(1)
p.eval("invPfOpenAsset('a3'); 1")
wait("/will be/.test((document.getElementById('iiPf') || {}).innerText)")
fit = json.loads(p.eval("(() => { const b = document.getElementById('iiPf').getBoundingClientRect(); "
                        "const q = document.querySelector('.ii-panel'); return JSON.stringify([b.left, b.right, "
                        "q.scrollWidth, q.clientWidth, parseFloat(getComputedStyle(document.getElementById('iiPfPrice')).fontSize)]); })()"))
chk('at 390 px the box fits the screen, its boxes at 16 px', fit[0] >= 0 and fit[1] <= 390 and fit[2] <= fit[3]
    and fit[4] >= 16, fit)
p.eval("closeInvInspect(); 1")
p.size(1400, 1000)

p.eval(f"loadInventory('{OTHER}', false); 1")
p.pump(3)
chk("another account's inventory shows no marks", wait("INVENTORY.length === 9 && invSid === '" + OTHER + "'")
    and p.eval("document.querySelectorAll('.ig-pf').length") == 0
    and p.eval("document.querySelector('#invHighlight option[value=notpf]').hidden"))

errs = [e for e in p.events if e[0] == 'exception']
chk('no script errors', not errs, json.dumps(errs)[:600])

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
