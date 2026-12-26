#!/usr/bin/env python3
"""21 Oct 2026 (owner): UI redesign 2, step 2 -- Home, Inventory and the
Portfolio on the shared parts, and one item panel.

In a real browser (headless Chromium through tools/cdp.py, the offline app):
  * Home: the shared title bar, Customise Home as its one action;
  * Inventory: title + Refresh (only once an inventory shows), four number
    cards, the filter bar, Tiles | Cards | Table (kept in this browser);
    every view sits in the list box: exactly 7 table rows show, the rest
    scroll inside it, the headings stay put, Tiles and Cards use the same
    height; a row opens the item panel; a card filters the list;
  * Portfolio: every holding in the list box (no "Show the other N"),
    exactly 7 showing, a count under it;
  * item windows: the item window, the pattern window, Inventory's panel,
    price history and craft value all sit against the right edge at full
    height; Escape closes only the top one; Back closes it (and ✕ takes its
    history entry back off); the Portfolio's own item panel does the same;
  * 360 px: panels fill the screen, nothing scrolls sideways; no script errors.

    python -X utf8 tools/test_page_kit_basic.py
"""
import atexit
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


VISIBLE7 = """(sel => { const b = document.querySelector(sel); if (!b) return -1; const bb = b.getBoundingClientRect();
  return [...b.querySelectorAll('tbody tr')].filter(r => { const q = r.getBoundingClientRect();
    return q.top >= bb.top - 1 && q.bottom <= bb.bottom + 1; }).length; })"""
RIGHT = """(el => { const r = el.getBoundingClientRect();
  const w = document.documentElement.clientWidth;
  return Math.abs(r.right - w) < 2 && r.top < 2 && Math.abs(r.bottom - innerHeight) < 2
    || [Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom), w, innerHeight].join(','); })"""

p.goto(BASE + '/', 3)
p.eval(f"localStorage.clear(); localStorage.setItem('cs2t_steamid', '{A}'); localStorage.setItem('cs2t_keys_setup_seen', '1'); 1")
p.goto(BASE + '/', 6)
p.eval("typeof closeKeySetup === 'function' && closeKeySetup(); 1")

print('Home')
chk('the shared title bar, Customise Home its one action',
    p.eval("document.querySelector('#panel-overview > .k-title h1').textContent") == 'Home'
    and p.eval("document.querySelectorAll('#panel-overview > .k-title button').length") == 1
    and 'Customise' in p.eval("document.querySelector('#panel-overview > .k-title button').textContent"))

# offline the holdings have no price, so Home has no figures: the cards stay hidden, then follow a summary
chk('no figures, no number cards', p.eval("document.getElementById('hmCards').hidden"))
p.eval("hmPaintCards({connected: true, worth: 1872.1, paid: 2094.45, profit: -222.35, profit_pct: -10.6, currency: 'GBP', "
       "source_label: 'CSFloat', accounts: [{copies: 4248}, {copies: 2073}]}); 1")
chk('four number cards (owner, 21 Oct 2026): Worth, Paid, Profit, Items',
    p.eval("[...document.querySelectorAll('#hmCards:not([hidden]) .k-k')].map(e => e.textContent).join(',')") == 'Worth if sold today,Paid,Profit,Items',
    p.eval("document.getElementById('hmCards').innerText"))
chk('... from the summary: £1,872.10 on CSFloat, a loss in red, 6,321 items in 2 accounts',
    p.eval("document.querySelector('#hmCards .k-v').textContent.trim()") == '£1,872.10'
    and 'CSFloat' in p.eval("document.querySelector('#hmCards .k-s').textContent")
    and p.eval("document.querySelectorAll('#hmCards .k-v')[2].classList.contains('k-down')")
    and p.eval("document.querySelectorAll('#hmCards .k-v')[3].textContent.trim()") == '6,321',
    p.eval("document.getElementById('hmCards').innerText"))
p.eval("hmPaintCards(null); 1")

print('Inventory')
p.eval("showTab('inventory'); 1")
chk('an inventory shows', wait("INVENTORY.length > 7 && document.getElementById('invLoaded').style.display !== 'none'", 60),
    p.eval("INVENTORY.length"))
chk('title + Refresh, now that it shows', p.eval("document.querySelector('#panel-inventory > .k-title h1').textContent") == 'Inventory'
    and p.eval("!document.getElementById('invRefreshBtn').hidden"))
chk('four number cards', p.eval("[...document.querySelectorAll('#invCards .k-card .k-k')].map(e => e.textContent).join(',')")
    == 'Items,Worth,Pattern hits,Notable floats', p.eval("document.getElementById('invCards').innerText"))
chk('the filter bar: search, Show, Sort and the view switch',
    p.eval("!!document.querySelector('.k-filters #invSearch') && !!document.querySelector('.k-filters #invSort') "
           "&& document.querySelectorAll('.k-filters .inv-view button').length === 3"))
p.eval("setInvView('table'); 1")
p.pump(0.5)
n = p.eval("document.querySelectorAll('#invGrid tbody tr').length")
chk('Table: one row per item', n == len(p.eval("invShown")), [n, len(p.eval("invShown"))])
p.eval("document.querySelector('#invGrid .k-scroll').scrollIntoView({block: 'start'}); 1")
p.pump(0.3)
chk('exactly 7 rows show; the rest scroll inside the box', p.eval(VISIBLE7 + "('#invGrid .k-scroll')") == 7
    and p.eval("(b => b.scrollHeight > b.clientHeight)(document.querySelector('#invGrid .k-scroll'))"),
    p.eval(VISIBLE7 + "('#invGrid .k-scroll')"))
p.eval("document.querySelector('#invGrid .k-scroll').scrollTop = 200; 1")
p.pump(0.3)
chk('scrolled, the headings stay put', p.eval("(b => Math.abs(b.querySelector('th').getBoundingClientRect().top - b.getBoundingClientRect().top) < 2)"
                                               "(document.querySelector('#invGrid .k-scroll'))"))
chk('a count line under the list', 'shown' in (p.eval("(document.querySelector('#invGrid .k-foot') || {}).textContent") or ''))
h_table = p.eval("document.querySelector('#invGrid .k-scroll').getBoundingClientRect().height")
for v in ('ingame', 'cards'):
    p.eval(f"setInvView('{v}'); 1")
    p.pump(0.5)
    h = p.eval("document.querySelector('#invGrid .k-scroll').getBoundingClientRect().height")
    chk(f'{v}: the same box height as the table', abs(h - h_table) < 2, [h, h_table])
p.eval("setInvView('table'); 1")
p.goto(BASE + '/', 5)
p.eval("typeof closeKeySetup === 'function' && closeKeySetup(); showTab('inventory'); 1")
wait("document.querySelectorAll('#invGrid tbody tr').length > 0", 60)
chk('Table is kept after a reload', p.eval("invView") == 'table' and p.eval("document.querySelector('.inv-view button.on').dataset.view") == 'table')
np_ = p.eval("INVENTORY.filter(e => floatRank(e)).length")
if np_:
    p.eval("document.querySelectorAll('#invCards .k-card')[3].click(); 1")
    p.pump(0.3)
    chk('a card filters the list (Notable floats)', p.eval("document.getElementById('invHighlight').value") == 'float'
        and p.eval("invShown.length") == np_, [p.eval("invShown.length"), np_])
    p.eval("invShowOnly('float'); 1")

print('one item panel')
hist0 = p.eval("history.length")
p.eval("document.querySelector('#invGrid tbody tr').click(); 1")
p.pump(0.5)
chk("a row opens Inventory's panel, against the right edge at full height",
    p.eval("document.getElementById('invInspect').classList.contains('show')") and p.eval(RIGHT + "(document.querySelector('.ii-panel'))") is True,
    p.eval(RIGHT + "(document.querySelector('.ii-panel'))"))
p.eval("openHistory(invShown[0].market_hash_name); 1")
p.pump(1)
chk('price history opens as the same kind of panel', p.eval(RIGHT + "(document.querySelector('#hpOverlay .hp-modal'))") is True)
p.eval("window.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); 1")
p.pump(0.3)
chk('Escape closes only the top one', not p.eval("document.getElementById('hpOverlay').classList.contains('show')")
    and p.eval("document.getElementById('invInspect').classList.contains('show')"))
p.eval("history.back(); 1")
p.pump(0.6)
chk('Back closes the panel instead of leaving the page', not p.eval("document.getElementById('invInspect').classList.contains('show')")
    and p.eval("state.tab") == 'inventory')
p.eval("document.querySelector('#invGrid tbody tr').click(); 1")
p.pump(0.4)
p.eval("closeInvInspect(); 1")
p.pump(0.6)
chk('closing with ✕ takes its history entry back off', p.eval("history.state") is None, p.eval("history.state"))
for label, js, sel in (('the item window', "document.getElementById('itemModal').classList.add('open')", '#itemModal .modal'),
                       ('the pattern window', "document.getElementById('patternModal').classList.add('open')", '#patternModal .modal'),
                       ('craft value', "document.getElementById('cvOverlay').classList.add('show')", '#cvOverlay .hp-modal')):
    p.eval(js + "; 1")
    p.pump(0.4)
    chk(f'{label}: against the right edge at full height', p.eval(RIGHT + f"(document.querySelector('{sel}'))") is True,
        p.eval(RIGHT + f"(document.querySelector('{sel}'))"))
    p.eval("window.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); 1")
    p.pump(0.4)

print('Portfolio')
FD = "document.getElementById('pfFrame').contentDocument"
p.eval("showTab('pf_portfolio'); 1")
chk('the holdings list shows', wait(f"(() => {{ try {{ return {FD}.querySelectorAll('#pfList .pf-box .pu-list > *').length > 7; }} catch (e) {{ return false; }} }})()", 60))
p.pump(1)
p.eval(f"{FD}.querySelector('#pfList .pf-box').scrollIntoView(); 1")
p.pump(0.5)
vis = p.eval(f"""(b => {{ const bb = b.getBoundingClientRect(); return [...b.querySelectorAll('.pu-list > *')].filter(r => {{
  const q = r.getBoundingClientRect(); return q.top >= bb.top - 1 && q.bottom <= bb.bottom + 1; }}).length; }})({FD}.querySelector('#pfList .k-scroll'))""")
chk('exactly 7 holdings show; the rest scroll inside the box', vis == 7, vis)
nrows = p.eval(f"{FD}.querySelectorAll('#pfList .pf-box .pu-list > *').length")
chk('every holding is in the box (no "Show the other N" button)', not p.eval(f"!!{FD}.querySelector('[data-pf-all]')")
    and str(nrows) in p.eval(f"{FD}.querySelector('#pfList .k-foot').textContent"), [nrows, p.eval(f"{FD}.querySelector('#pfList .k-foot').textContent")])
p.eval(f"{FD}.querySelector('[data-pf-detail]').click(); 1")
chk("the Portfolio's item window opens", wait(f"!{FD}.getElementById('chModal').hidden", 10))
p.pump(0.6)
chk('... as a panel against the right edge', p.eval(f"""(m => {{ const r = m.getBoundingClientRect(), w = m.ownerDocument.defaultView;
  return Math.abs(r.right - w.document.documentElement.clientWidth) < 2 && r.top < 2; }})({FD}.querySelector('#chModal .ch-modal-box'))"""))
p.eval("history.back(); 1")
p.pump(0.6)
chk('Back closes it', p.eval(f"{FD}.getElementById('chModal').hidden"))

print('360 px')
p.size(360, 780, mobile=True)
p.eval("showTab('inventory'); 1")
p.pump(1)
p.eval("document.querySelector('#invGrid tbody tr').click(); 1")
p.pump(0.5)
chk("Inventory's panel fills the screen", p.eval("Math.abs(document.querySelector('.ii-panel').getBoundingClientRect().width - innerWidth) < 2"))
p.eval("closeInvInspect(); 1")
p.pump(0.4)
chk('nothing scrolls sideways', p.eval("document.documentElement.scrollWidth <= document.documentElement.clientWidth"),
    [p.eval("document.documentElement.scrollWidth"), p.eval("document.documentElement.clientWidth")])
chk('the filter bar swipes sideways instead', p.eval("getComputedStyle(document.querySelector('.inv-toolbar')).overflowX") == 'auto')

errs = [e for e in p.events if e[0] == 'exception']
chk('no script errors', not errs, errs[:3])
print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
