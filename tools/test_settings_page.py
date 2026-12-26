#!/usr/bin/env python3
"""21 Oct 2026 (owner): the one Settings page (UI redesign 2, step 3;
.scratch/ui-redesign-2/issues/06-one-settings-page.md).

In a real browser (headless Chromium through tools/cdp.py, the offline app):
  * the gear, the sidebar's Settings and old links (#pf_settings) open the page;
    the gear's side panel is gone;
  * Getting started (while not done), four status cards, and the sections:
    Steam accounts, Marketplaces, Look & sidebar, Updates & Steam speed,
    Backups & checks, Help & diagnostics; one shows at a time;
  * every setting of the old gear panel and Portfolio Settings is in its
    section ("What moved where"); the Portfolio's cards show only in theirs,
    in a frame as tall as they are (no scroll inside it);
  * one Steam speed: the Portfolio's own fetch-mode and budget controls are
    gone; matching your trades is on Historic Purchases, not in Settings;
  * Find a setting finds a setting and opens its section;
  * Backups: every 2 weeks, Back up now at the top beside the next date;
  * a setting still saves (refresh interval), colours still pick;
  * pins and Advanced folded/open in Look & sidebar;
  * a window the Portfolio opens (Steam sign-in) covers the whole screen;
  * 360 px: the list, then a section with "← Settings"; 44 px rows, nothing
    scrolls sideways; no script errors.

    python -X utf8 tools/test_settings_page.py
"""
import atexit
import calendar
import datetime
import json
import os
import sqlite3
import shutil
import socket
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

TMP = tempfile.mkdtemp(prefix='pagekit-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
A = '76561198000000001'
data = os.path.join(TMP, 'data')
os.makedirs(os.path.join(data, 'portfolio'))
src = sqlite3.connect(f'file:{os.path.join(ROOT, "cs2tracker.db")}?mode=ro', uri=True)
dst = sqlite3.connect(os.path.join(data, 'cs2tracker.db'))
src.backup(dst)
src.close()
# 20 items, enough to fill the 7-row box: one rifle each in 19 skins, one with a notable float, and a case
SKINS = ['Redline', 'Asiimov', 'Vulcan', 'Bloodsport', 'Neon Rider', 'Fire Serpent', 'Case Hardened', 'Slate',
         'Phantom Disruptor', 'Ice Coaled', 'Nightwish', 'Frontside Misty', 'Legion of Anubis', 'Elite Build',
         'Point Disarray', 'Orbit Mk01', 'Wasteland Rebel', 'Jaguar', 'Empress']
ITEMS = [{'asset_id': f'a{i}', 'name': f'AK-47 | {n}', 'market_hash_name': f'AK-47 | {n} (Field-Tested)',
          'type': 'Rifle', 'weapon': 'AK-47', 'exterior': 'Field-Tested', 'quality': None, 'rarity': 'Classified',
          'rarity_color': '#d32ce6', 'stattrak': False, 'souvenir': False, 'tradable': True, 'marketable': True,
          'icon': None, 'inspect': None, 'inspectable': False, 'steam_url': None, 'csfloat_url': None,
          'float': 0.151 if i == 0 else 0.2 + i / 100, 'paint_seed': 100 + i, 'stickers': [], 'charms': [], 'patches': []}
         for i, n in enumerate(SKINS)]
ITEMS.append(dict(ITEMS[1], asset_id='c1', name='Revolution Case', market_hash_name='Revolution Case', type='Container',
                  weapon=None, exterior=None, rarity='Base Grade', rarity_color='#b0c3d9', float=None, paint_seed=None))
now = int(time.time())
dst.execute('INSERT OR REPLACE INTO cache VALUES (?,?,?,?)',
            (f'inv_{A}', json.dumps({'items': ITEMS, 'count': len(ITEMS), 'complete': True}), now, now + 86400))
dst.commit()
dst.close()
SEED = r'''
import json, sys, time
sys.path.insert(0, sys.argv[1])
from core import db
A, names = sys.argv[2], json.loads(sys.argv[3])
db.init()
now = int(time.time()); c = db.connect()
with c:
    c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
              "VALUES (?, 'main account', 'active', 1, 1, 1)", (A,))
    for i, name in enumerate(names):
        c.execute("INSERT INTO holdings (steamid, market_hash_name, name, type, quantity, status, buy_price, "
                  "buy_currency, created_at, updated_at) VALUES (?,?,?,'Rifle',1,'draft',?,'GBP',1,1)", (A, name, name, 5.0 + i))
        c.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                  "VALUES (?, 'waxpeer', 'ask', NULL, ?, ?, 'GBP', 5)", (name, now, 6.0 + i))
c.close()
db.set_setting('prices.waxpeer.prices.last', now)
'''
r = subprocess.run([sys.executable, '-X', 'utf8', '-I', '-c', SEED, os.path.join(ROOT, 'portfolio'), A,
                    json.dumps([it['market_hash_name'] for it in ITEMS[:12]])],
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
    sys.exit('FAIL: the offline app did not start')

p = cdp.Page(1400, 900)
atexit.register(p.close)


def wait(expr, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        if p.eval(expr) is True:
            return True
        p.pump(0.3)
    return False


FW = "(() => { const f = document.getElementById('setFrame'); return f && f.contentDocument; })()"
SHOWN_IN_FRAME = "(id => { const d = %s; const e = d && d.getElementById(id); return !!e && e.offsetParent !== null && getComputedStyle(e).display !== 'none'; })" % FW

p.goto(BASE + '/', 3)
p.eval(f"localStorage.clear(); localStorage.setItem('cs2t_steamid', '{A}'); localStorage.setItem('cs2t_keys_setup_seen', '1'); 1")
p.goto(BASE + '/', 6)
p.eval("typeof closeKeySetup === 'function' && closeKeySetup(); 1")

print('opening it')
chk("the gear's side panel is gone", p.eval("!document.getElementById('settingsDrawer')"))
p.eval("document.querySelector('.settings-btn').click(); 1")
p.pump(0.5)
chk('the gear opens the Settings page', p.eval("state.tab") == 'settings'
    and p.eval("document.getElementById('panel-settings').classList.contains('active')"))
p.eval("showTab('overview'); document.querySelector('.tab[data-tab=\"settings\"]').click(); 1")
chk("the sidebar's Settings opens it", p.eval("state.tab") == 'settings')
p.eval("showTab('overview'); showTab('pf_settings'); 1")
chk('an old link (#pf_settings) opens it', p.eval("state.tab") == 'settings')
chk('four status cards', wait("document.querySelectorAll('#setCards .k-card').length === 4", 15),
    p.eval("document.getElementById('setCards').innerText"))
names = p.eval("[...document.querySelectorAll('#setNav .set-navbtn span')].map(s => s.textContent)")
chk('the sections, Getting started first while it is not done', names == ['Getting started', 'Steam accounts', 'Marketplaces',
    'Look & sidebar', 'Updates & Steam speed', 'Backups & checks', 'Help & diagnostics'], names)
chk('... and a Getting started line over the cards', p.eval("!document.getElementById('setStart').hidden"))

print('every setting, in its section')
WHERE = {'look': ['currencySel', 'palPick', 'themeSeg', 'setPins', 'setAdvSeg'],
         'markets': ['mkSettings', 'mkCredit', 'setKeysLabel'],
         'speed': ['speedCard', 'refreshInterval', 'invTtlSel', 'seedHistory']}
for sec, ids in WHERE.items():
    p.eval(f"setShow('{sec}'); 1")
    p.pump(0.4)
    inside = [i for i in ids if p.eval(f"(e => !!e && e.closest('.set-sec') && e.closest('.set-sec').dataset.sec === '{sec}')(document.getElementById('{i}'))")]
    chk(f'{sec}: {", ".join(ids)}', inside == ids, inside)
    chk(f'{sec}: only this section shows', p.eval(f"[...document.querySelectorAll('.set-sec')].filter(s => !s.hidden).map(s => s.dataset.sec).join()") == sec)
p.eval("setShow('help'); 1")
chk('help: Diagnostics', p.eval("!![...document.querySelectorAll('.set-sec[data-sec=\"help\"] button')].find(b => /Diagnostics/.test(b.textContent))"))
FRAME = {'accounts': ['acctCard', 'histCard', 'steamKeyCard'], 'markets': ['mkCard'], 'safety': ['bkCard', 'dcCard'],
         'help': ['fetchCard', 'appInfo'], 'start': ['setupCard']}
ALL = sorted({i for v in FRAME.values() for i in v})
for sec, ids in FRAME.items():
    p.eval(f"setShow('{sec}'); 1")
    ok = wait(f"(() => {{ const d = {FW}; return !!d && d.documentElement.getAttribute('data-set-sec') === '{sec}' && !!d.querySelector('main'); }})()", 30)
    p.pump(1.5)
    shown = [i for i in ALL if p.eval(f"{SHOWN_IN_FRAME}('{i}')")]
    chk(f"{sec}: the Portfolio's cards {', '.join(ids)}, and no others", ok and shown == sorted(ids), shown)
p.eval("setShow('help'); 1")
p.pump(2)
chk('the frame is as tall as its cards (nothing scrolls inside it)', p.eval(
    "(f => { const d = f.contentDocument.documentElement; return d.scrollHeight <= f.clientHeight + 2 && f.clientHeight > 150; })(document.getElementById('setFrame'))"),
    p.eval("(f => [f.contentDocument.documentElement.scrollHeight, f.clientHeight])(document.getElementById('setFrame'))"))

p.eval("setShow('start'); 1")
wait(f"(() => {{ const d = {FW}; return !!d && !!d.querySelector('[data-setup-goto=mkCard]') && d.documentElement.getAttribute('data-set-sec') === 'start'; }})()", 20)
p.eval(f"{FW}.querySelector('[data-setup-goto=mkCard]').click(); 1")
chk("Getting started's Add a key opens Marketplaces", wait("setSec === 'markets'", 5), p.eval("setSec"))

print('one Steam speed; matching on Historic Purchases')
chk("Fetch status has no fetch-mode or budget controls of its own", p.eval(f"!{FW}.getElementById('fsMode') && !{FW}.getElementById('fsBudget')"))
p.eval("setShow('markets'); 1")
p.pump(2)
chk('Marketplaces holds no matching lists', p.eval(f"!{FW}.querySelector('#mkCard .sg-list') && !{FW}.querySelector('#mkCard .mk-unmatched')"))
p.eval("showTab('pf_changes'); 1")
PFD = "(() => { const f = document.getElementById('pfFrame'); return f && f.contentDocument; })()"
wait(f"!!({PFD} && {PFD}.querySelector('#chTabs [data-ch-tab=\"match\"]'))", 30)
p.eval(f"{PFD}.querySelector('#chTabs [data-ch-tab=\"match\"]').click(); 1")
chk('Historic Purchases has the matching as its To match tab (step 6), with its count',
    wait(f"(() => {{ const d = {PFD}; const m = d && d.getElementById('matchCard'); return !!m && !/Loading/.test(m.innerText)"
         f" && !!d.querySelector('#chTabs [data-ch-tab=\"match\"] .k-n'); }})()", 30))
p.eval(f"{PFD}.querySelector('#chTabs [data-ch-tab=\"timeline\"]').click(); 1")

print('Find a setting')
p.eval("showTab('settings'); setShow('accounts'); 1")
p.eval("{ const i = document.getElementById('setFind'); i.value = 'currency'; setFindPaint(); } 1")
chk('it finds Currency first', p.eval("setFindHits.length && setFindHits[0].label") == 'Currency', p.eval("setFindHits.map(h => h.label)"))
p.eval("setFindKey(new KeyboardEvent('keydown', {key: 'Enter'})); 1")
p.pump(0.6)
chk('... and Enter opens Look & sidebar at it', p.eval("setSec") == 'look' and p.eval("document.getElementById('setFindOut').hidden"))
p.eval("{ const i = document.getElementById('setFind'); i.value = 'backup'; setFindPaint(); } 1")
chk("it finds the Portfolio's Backups card too", p.eval("setFindHits.length && /Backups/.test(setFindHits[0].label)"), p.eval("setFindHits.map(h => h.label)"))
p.eval("setFindGo(0); 1")
chk('... opening Backups & checks', wait("setSec === 'safety'", 5))

print('backups every 2 weeks (22 Oct 2026)')
BK = f"{FW}.getElementById('bkCard')"
wait(f"(() => {{ const d = {FW}; return !!d && !!d.querySelector('#bkCard .bk-now'); }})()", 20)
chk('the schedule and Back up now at the top of Backups (one button)', p.eval(
    f"(c => {{ const n = c.querySelector('.bk-now'); return c.children[1] === n && /Automatic: every 2 weeks/.test(n.innerText)"
    f" && !!n.querySelector('[data-bk-now]') && c.querySelectorAll('[data-bk-now]').length === 1; }})({BK})"),
    p.eval(f"{BK}.innerText.slice(0, 200)"))
p.eval(f"{BK}.querySelector('[data-bk-now]').click(); 1")
chk('Back up now copies both databases', wait(f"/Portfolio: backed up/.test({BK}.innerText) && /Market data[^:]*: backed up/.test({BK}.innerText)", 60),
    p.eval(f"{BK}.innerText.slice(0, 300)"))
due = (datetime.datetime.now(datetime.timezone.utc).date() + datetime.timedelta(days=14))
nxt = json.loads(DIRECT.open(BASE + '/pf/api/backups', timeout=30).read())['data']
chk('the next automatic copy is 2 weeks after it, the newest 6 kept',
    nxt['next'] == calendar.timegm(due.timetuple()) and nxt['keep'] == 'the newest 6 copies' and nxt['every_days'] == 14, nxt.get('next'))
shown = p.eval(f"{BK}.querySelector('.bk-now').innerText")
chk('... and says when', f'next {due:%a} {due.day} {due:%b}, overnight' in shown, shown)
p.eval("setStatusAt = 0; setStatusLoad(); 1")
chk("the status card says when too", wait(f"/next {due.day} {due:%b}/.test(document.getElementById('setCards').innerText)", 15),
    p.eval("document.getElementById('setCards').innerText"))

print('saving still works')
p.eval("setShow('speed'); { const r = document.getElementById('refreshInterval'); r.value = '600'; r.dispatchEvent(new Event('change')); } 1")
chk('Refresh prices every: saved', p.eval("state.refreshInterval") in (600, '600'), p.eval("state.refreshInterval"))
p.eval("setShow('look'); document.querySelector('#palPick [data-pal=\"teal\"]').click(); 1")
chk('Colours: picked, in this browser', p.eval("localStorage.getItem('cs2t_palette')") == 'teal')
chk('... marked THIS BROWSER', 'THIS BROWSER' in p.eval("document.getElementById('palLabel').textContent"))
p.eval("setPalette('classic'); navPin('gl'); setPaintSidebar(); 1")
chk('Look & sidebar lists a pinned page, with Unpin', 'Movers' in p.eval("document.getElementById('setPins').innerText"))
p.eval("document.querySelector('#setPins button').click(); 1")
chk('... Unpin takes it back to Advanced', p.eval("navState.pins.length") == 0)
p.eval("setAdv('open'); 1")
chk('Advanced: Open, kept for this browser', p.eval("JSON.parse(localStorage.getItem('cs2t_nav')).adv") == 'open'
    and p.eval("document.getElementById('advHead').getAttribute('aria-expanded')") == 'true')

print("a window the Portfolio opens")
p.eval("setShow('accounts'); 1")
wait(f"(() => {{ const d = {FW}; return !!d && !!d.getElementById('acctCard'); }})()", 20)
p.eval("document.getElementById('setFrame').contentWindow.qrOpen(); 1")
p.pump(1)
chk('the Steam sign-in covers the whole screen', p.eval(
    "(f => { const r = f.getBoundingClientRect(); return f.classList.contains('set-frame-modal') && r.top === 0 && r.left === 0 "
    "&& Math.abs(r.width - innerWidth) < 2 && Math.abs(r.height - innerHeight) < 2; })(document.getElementById('setFrame'))"))
p.eval("document.getElementById('setFrame').contentWindow.qrClose(); 1")
p.pump(1)
chk('... and closed, the frame is back in the page', not p.eval("document.getElementById('setFrame').classList.contains('set-frame-modal')"))

print('360 px')
p.size(360, 780, mobile=True)
p.eval("showTab('overview'); showTab('settings'); 1")
p.pump(1)
chk('first the list of sections, no section yet', p.eval("getComputedStyle(document.getElementById('setNav')).display") != 'none'
    and p.eval("getComputedStyle(document.querySelector('.set-main')).display") == 'none')
hs = p.eval("[...document.querySelectorAll('#setNav .set-navbtn')].map(b => Math.round(b.getBoundingClientRect().height))")
chk('rows 44 px or taller', hs and min(hs) >= 44, hs)
p.eval("document.querySelector('#setNav .set-navbtn[data-sec=\"look\"]').click(); 1")
p.pump(0.5)
chk('a tap opens that section, with ← Settings', p.eval("setSec") == 'look'
    and p.eval("getComputedStyle(document.querySelector('.set-sec[data-sec=\"look\"] .set-back')).display") != 'none'
    and p.eval("getComputedStyle(document.getElementById('setNav')).display") == 'none')
chk('nothing scrolls sideways', p.eval("document.documentElement.scrollWidth <= document.documentElement.clientWidth"),
    [p.eval("document.documentElement.scrollWidth"), p.eval("document.documentElement.clientWidth")])
p.eval("document.querySelector('.set-sec[data-sec=\"look\"] .set-back').click(); 1")
p.pump(0.4)
chk('← Settings goes back to the list', p.eval("setSec") is None and p.eval("getComputedStyle(document.getElementById('setNav')).display") != 'none')

errs = [e for e in p.events if e[0] == 'exception']
chk('no script errors', not errs, errs[:3])
print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
