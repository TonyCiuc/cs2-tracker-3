#!/usr/bin/env python3
"""21 Oct 2026 (owner): the Basic / Advanced sidebar (UI redesign 2, step 1;
.scratch/ui-redesign-2/issues/02-basic-advanced-split.md).

In a real browser (headless Chromium through tools/cdp.py, the offline app):
  * a new browser: Basic = Home, Inventory, Portfolio, Combos (1 Nov 2026), Settings; Advanced
    folded with its 11 pages under four headings;
  * every Advanced page opens with one click, open or pinned ("these pages
    should be accessed if I click on it"); folded, the open page's own row
    still shows and the heading is marked;
  * fold/unfold and pins are kept in this browser only (no POSTs) and survive
    a reload; a pinned page sits between Portfolio and Settings; unpinned it
    goes back under its own heading, in its place;
  * a browser that used the app before starts with Advanced open;
  * the number keys keep their pages (4 = Movers), pinned or not;
  * icons only (Collapse, and 641-860 px): one ⋯ More icon pops the list out
    with names; a pick opens the page and closes it;
  * 360 px: the drawer shows names, 44 px rows and pins, nothing scrolls
    sideways; no script errors.

    python -X utf8 tools/test_sidebar.py
"""
import atexit
import os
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

TMP = tempfile.mkdtemp(prefix='sidebar-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
with socket.socket() as s:
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
block = 'http://127.0.0.1:9'
log = open(os.path.join(TMP, 'server.log'), 'w')
proc = subprocess.Popen([sys.executable, '-X', 'utf8', '-B', os.path.join(ROOT, 'tools', 'serve_offline.py')], cwd=ROOT,
                        env=dict(os.environ, OFFLINE_PORT=str(port), TMPDIR=TMP, HTTP_PROXY=block, HTTPS_PROXY=block,
                                 OFFLINE_SECRETS_DIR=os.path.join(TMP, 'secrets'), http_proxy=block,
                                 https_proxy=block),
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

ADV = ['pf_changes', 'pf_tokens', 'compare', 'volume', 'gl', 'pulse', 'arb', 'roi', 'snipes', 'history', 'archive']
SHOWN = "(t => { const b = document.querySelector(`.tab[data-tab=\"${t}\"]`); return !!b && b.offsetParent !== null; })"
BASIC = ("[...document.querySelectorAll('#navBasic .tab')].filter(b => b.offsetParent !== null)"
         ".map(b => b.dataset.tab).join(',')")
NAV = "JSON.parse(localStorage.getItem('cs2t_nav') || 'null')"


def fresh(legacy=False):
    p.goto(BASE + '/', 3)
    p.eval("localStorage.clear(); 1")
    if legacy:
        p.eval("localStorage.setItem('cs2t_theme', 'dark'); 1")
    p.eval("document.documentElement.innerHTML = ''; 1")
    p.goto(BASE + '/', 5)
    # no account in this copy: the first-run guide (step 4) would sit over everything; closed for this visit
    p.eval("localStorage.setItem('cs2t_keys_setup_seen', '1'); sessionStorage.setItem('cs2t_fr_closed', '1'); "
           "typeof frClose === 'function' && frClose(true); 1")


print('a new browser')
fresh()
chk('Basic = Home, Inventory, Portfolio, Combos, Settings', p.eval(BASIC) == 'overview,inventory,pf_portfolio,combos,settings', p.eval(BASIC))
chk('Advanced is folded, with 11 pages', p.eval("document.getElementById('advHead').getAttribute('aria-expanded')") == 'false'
    and p.eval("document.getElementById('advCount').textContent") == '11'
    and not any(p.eval(f"{SHOWN}('{t}')") for t in ADV), [t for t in ADV if p.eval(f"{SHOWN}('{t}')")])
chk('... and that is remembered for this browser', (p.eval(NAV) or {}).get('adv') == 'fold', p.eval(NAV))
p.eval("document.getElementById('advHead').click(); 1")
chk('a click opens Advanced: four headings, every page shown',
    p.eval("[...document.querySelectorAll('#advBody .side-sub')].map(h => h.textContent).join('|')") ==
    'Your history|Market|Opportunities|Research' and all(p.eval(f"{SHOWN}('{t}')") for t in ADV),
    [t for t in ADV if not p.eval(f"{SHOWN}('{t}')")])

print('every Advanced page opens on a click')
bad = []
for t in ADV:
    p.eval(f"document.querySelector('.tab[data-tab=\"{t}\"]').click(); 1")
    p.pump(0.4)
    if p.eval("state.tab") != t or not p.eval(f"document.querySelector('.tab[data-tab=\"{t}\"]').classList.contains('active')"):
        bad.append((t, p.eval("state.tab")))
chk('all 11 open, each marked in the sidebar', not bad, bad)

p.eval("showTab('gl'); 1")
p.eval("document.getElementById('advHead').click(); 1")
chk('folded again: Movers (open) still shows its own row, nothing else does',
    p.eval(f"{SHOWN}('gl')") and not any(p.eval(f"{SHOWN}('{t}')") for t in ADV if t != 'gl'))
chk('... and the Advanced heading is marked', p.eval("document.getElementById('advHead').classList.contains('has-active')"))
p.goto(BASE + '/', 4)
chk('folded is kept after a reload', p.eval("document.getElementById('advHead').getAttribute('aria-expanded')") == 'false')

print('pins')
p.eval("showTab('overview'); document.getElementById('advHead').click(); 1")
p.eval("navPin('pulse'); navPin('gl'); 1")
chk('pinned Movers and Signals sit between Portfolio and Settings, in their usual order',
    p.eval(BASIC) == 'overview,inventory,pf_portfolio,gl,pulse,combos,settings', p.eval(BASIC))
chk('... Advanced counts 9 now', p.eval("document.getElementById('advCount').textContent") == '9')
p.eval("document.getElementById('advHead').click(); 1")       # fold: pins stay visible
chk('folding Advanced leaves pinned pages in Basic', p.eval(f"{SHOWN}('gl')") and p.eval(f"{SHOWN}('pulse')"))
p.eval("document.querySelector('.tab[data-tab=\"pulse\"]').click(); 1")
p.pump(0.3)
chk('a pinned page opens on a click', p.eval("state.tab") == 'pulse')
p.goto(BASE + '/', 4)
chk('pins are kept after a reload', p.eval(BASIC) == 'overview,inventory,pf_portfolio,gl,pulse,combos,settings', p.eval(BASIC))
# from here on, count anything sent to the server (fold and pins must stay in this browser)
p.eval("window.__posts = 0; const _f = window.fetch; window.fetch = (u, o) => { if (o && o.method && o.method !== 'GET') "
       "window.__posts++; return _f(u, o); }; 1")
p.eval("document.getElementById('advHead').click(); navPin('gl'); 1")
order = p.eval("[...document.querySelectorAll('#advBody > *')].map(e => e.dataset.nav || ('#' + e.textContent)).join(',')")
chk('unpinned, Movers goes back under Market, in its place',
    order.startswith('#Your history,pf_changes,pf_tokens,#Market,compare,volume,gl,#Opportunities'), order)
chk('the pin buttons say what they do', p.eval("document.querySelector('.nav-row[data-nav=\"pulse\"] .nav-pin').getAttribute('aria-label')")
    == 'Unpin Signals from Basic'
    and p.eval("document.querySelector('.nav-row[data-nav=\"gl\"] .nav-pin').getAttribute('aria-label')") == 'Pin Movers to Basic')
p.eval("navPin('arb'); navPin('roi'); navPin('snipes'); 1")
chk('a heading with every page pinned hides', p.eval("[...document.querySelectorAll('#advBody .side-sub')].find(h => h.textContent === 'Opportunities').hidden"))
chk('kept in this browser only: nothing sent to the server', p.eval("window.__posts") == 0, p.eval("window.__posts"))
p.eval("navPin('arb'); navPin('roi'); navPin('snipes'); navPin('pulse'); 1")

print('number keys')
for key, tab in (('4', 'gl'), ('5', 'pulse'), ('1', 'overview'), ('0', 'archive')):
    p.eval("document.activeElement && document.activeElement.blur(); 1")
    p.eval(f"document.dispatchEvent(new KeyboardEvent('keydown', {{key: '{key}', bubbles: true}})); 1")
    p.pump(0.3)
    chk(f'key {key} opens {tab}', p.eval("state.tab") == tab, p.eval("state.tab"))
p.eval("navPin('gl'); 1")
p.eval("document.dispatchEvent(new KeyboardEvent('keydown', {key: '4', bubbles: true})); 1")
p.pump(0.3)
chk('key 4 still opens Movers once it is pinned', p.eval("state.tab") == 'gl', p.eval("state.tab"))
p.eval("navPin('gl'); 1")

print('a browser that used the app before')
fresh(legacy=True)
chk('starts with Advanced open', p.eval("document.getElementById('advHead').getAttribute('aria-expanded')") == 'true'
    and all(p.eval(f"{SHOWN}('{t}')") for t in ADV))

print('icons only')
for label, setup in (('Collapse at 1400 px', lambda: p.eval("toggleSidebar(true); 1")),
                     ('800 px wide', lambda: (p.eval("toggleSidebar(false); 1"), p.size(800, 900)))):
    setup()
    p.pump(0.4)
    chk(f'{label}: one ⋯ More icon, the list hidden',
        p.eval("getComputedStyle(document.querySelector('#advHead .ti-dots')).display") != 'none'
        and not any(p.eval(f"{SHOWN}('{t}')") for t in ADV))
    p.eval("document.getElementById('advHead').click(); 1")
    p.pump(0.3)
    chk(f'{label}: More pops the list out, with names',
        all(p.eval(f"{SHOWN}('{t}')") for t in ADV)
        and p.eval("getComputedStyle(document.querySelector('.tab[data-tab=\"roi\"] span')).display") != 'none')
    p.eval("document.querySelector('.tab[data-tab=\"roi\"]').click(); 1")
    p.pump(0.4)
    chk(f'{label}: a pick opens the page and closes the pop-out', p.eval("state.tab") == 'roi'
        and not p.eval("document.getElementById('navAdv').classList.contains('adv-pop')"))
    chk(f'{label}: More is marked while an Advanced page is open', p.eval("document.getElementById('advHead').classList.contains('has-active')"))
p.size(1400, 900)

print('360 px')
p.size(360, 780, mobile=True)
p.goto(BASE + '/', 4)
p.eval("toggleMenu(true); 1")
p.pump(0.5)
hs = p.eval("[...document.querySelectorAll('#advHead, #advBody .tab, #advBody .nav-pin')].filter(b => b.offsetParent !== null)"
            ".map(b => Math.round(b.getBoundingClientRect().height))")
chk('the drawer: Advanced heading, pages and pins 44 px tall', hs and min(hs) >= 44, hs)
chk('names show in the drawer', p.eval("getComputedStyle(document.querySelector('#advHead .adv-name')).display") != 'none')
p.eval("document.querySelector('.tab[data-tab=\"history\"]').click(); 1")
p.pump(0.5)
chk('a pick opens the page and closes the drawer', p.eval("state.tab") == 'history'
    and not p.eval("document.getElementById('appShell').classList.contains('menu-open')"))
chk('nothing scrolls sideways', p.eval("document.documentElement.scrollWidth <= document.documentElement.clientWidth"),
    [p.eval("document.documentElement.scrollWidth"), p.eval("document.documentElement.clientWidth")])

errs = [e for e in p.events if e[0] == 'exception']
chk('no script errors', not errs, errs[:3])
print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
