#!/usr/bin/env python3
"""22 Oct 2026 (owner): first run (UI redesign 2, step 4;
.scratch/ui-redesign-2/issues/04-first-run.md), on an empty copy with the
fake Steam, in a real browser (headless Chromium through tools/cdp.py):
  * no account stored: the guide opens by itself; the keys window does not;
    pages don't change underneath it; Welcome sets the currency;
  * "Look around first" (or Escape) closes it for this visit only; every page
    then shows the one Connect card (Home, Inventory, the Portfolio's pages),
    whose button opens the guide at step 1; a new visit sees it again;
  * watching a public account: no values (a watched account is not in the
    Portfolio), Ready says where it shows; once anything is watched the guide
    stays shut;
  * signing in (the fake Steam's QR): the first read starts at once, a bar
    says so on the page, each marketplace shows a worth or "no prices yet"
    (never stuck), the primary is saved, Ready shows the items read and the
    optional extras; Home's banner lists the optional steps left, and Hide
    hides it for the whole app (another browser too);
  * 360 px: the guide fills the screen, 44 px buttons, nothing sideways;
    no script errors.

    python -X utf8 tools/test_first_run.py
"""
import atexit
import json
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



def api(path, body=None):
    req = urllib.request.Request(BASE + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json', 'Origin': BASE})
    return json.loads(DIRECT.open(req, timeout=60).read())['data']


def browser(w=1400, h=900):
    pg = cdp.Page(w, h)
    if w < 700:
        pg.size(w, h, mobile=True)
    atexit.register(pg.close)
    return pg


def wait(pg, expr, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        if pg.eval(expr) is True:
            return True
        pg.pump(0.3)
    return False


OPEN = "!document.getElementById('frGuide').hidden"
W = '76561198000000077'

print('an empty copy')
chk('no account stored, nothing watched', api('/pf/api/setup')['connected'] is False and not api('/pf/api/watched')['watched'])
p = browser()
p.goto(BASE + '/', 2)
chk('the guide opens by itself', wait(p, OPEN, 20))
p.pump(3)
chk('the keys window does not open by itself', not p.eval("document.getElementById('keySetup').classList.contains('open')"))
chk('Welcome: three steps and the currency', p.eval("document.querySelectorAll('#frBody .fr-step').length") == 3 and p.eval("!!document.getElementById('frCur')"))
p.eval("{ const c = document.getElementById('frCur'); c.value = 'EUR'; c.dispatchEvent(new Event('change')); } 1")
chk('... choosing EUR shows money in EUR everywhere', wait(p, "state.currency === 'EUR'", 5) and api('/pf/api/currency')['currency'] == 'EUR')
p.eval("{ const c = document.getElementById('frCur'); c.value = 'GBP'; c.dispatchEvent(new Event('change')); } 1")
wait(p, "state.currency === 'GBP'", 5)
p.eval("document.dispatchEvent(new KeyboardEvent('keydown', {key: '4', bubbles: true})); 1")
p.pump(0.3)
chk('pages do not change underneath it', p.eval("state.tab") == 'overview')
p.eval("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); 1")
chk('Escape closes it (look around first)', wait(p, "document.getElementById('frGuide').hidden", 3))
p.goto(BASE + '/', 4)
chk('... for this visit: a reload keeps it shut', not p.eval(OPEN))

print('the one Connect card')
chk('Home', wait(p, "!!document.querySelector('#pfHome .fr-connect')", 20))
p.eval("showTab('inventory'); 1")
chk('Inventory (with looking at a public inventory still below it)',
    wait(p, "(e => !!e && e.offsetParent !== null)(document.querySelector('#invSetup .fr-connect'))", 20) and p.eval("!!document.getElementById('invIdInput')"))
p.eval("showTab('pf_portfolio'); 1")
FD = "document.getElementById('pfFrame').contentDocument"
chk("the Portfolio's pages", wait(p, f"(() => {{ try {{ return /Add your Steam account/.test({FD}.getElementById('pfEmpty').innerText); }} catch (e) {{ return false; }} }})()", 30))
p.eval(f"{FD}.querySelector('#pfEmpty [data-fr-open]').click(); 1")
chk('... its button opens the guide at step 1', wait(p, OPEN + " && FR.step === 1", 5))
p.eval("frClose(true); 1")
q = browser()
q.goto(BASE + '/', 2)
chk('a new visit (another browser) sees the guide again', wait(q, OPEN, 20))

print('watching a public account')
q.eval("frGo(1); FR.how = 'watch'; frQrStop(); frRender(); 1")
q.eval(f"document.getElementById('frLink').value = '{W}'; frWatch(); 1")
chk('step 2: the marketplaces, no values (not in the Portfolio)', wait(q, "FR.step === 2 && FR.watch === true && document.querySelectorAll('.fr-mk').length > 0", 20)
    and 'Values appear once you sign in' in q.eval("document.getElementById('frBody').innerText"))
q.eval("frPrimary(); 1")
chk('Ready: watching it, shown in Inventory', wait(q, "FR.step === 3", 10) and 'Watching' in q.eval("document.getElementById('frBody').innerText")
    and q.eval("document.querySelector('#frFoot .k-btn').textContent") == 'Go to Inventory')
r = browser()
r.goto(BASE + '/', 6)
chk('once something is watched, the guide stays shut', not r.eval(OPEN))
api('/pf/api/watched', {'action': 'remove', 'steamid': W})

print('signing in')
s = browser()
s.goto(BASE + '/', 2)
wait(s, OPEN, 20)
s.eval("frGo(1); 1")
chk('step 1: the QR code', wait(s, "!!document.querySelector('#frQrBox svg')", 20))
chk('the fake Steam approves; on to step 2', wait(s, "FR.step === 2 && !!FR.sid", 60), s.eval("FR.qr && FR.qr.status"))
chk('the first read started at once, and the page says so', s.eval("!!FR.read") and (s.eval("FR.read.state") != 'running'
    or 'Reading your Steam inventory' in s.eval("document.getElementById('frReading').innerText")))
chk('the read ends', wait(s, "FR.read && FR.read.state === 'done'", 120), s.eval("JSON.stringify(FR.read)"))
chk('each marketplace shows a worth or "no prices yet", never stuck', wait(s,
    "[...document.querySelectorAll('.fr-mk .fr-v')].length > 0 && [...document.querySelectorAll('.fr-mk .fr-v')].every(v => !/pricing|after the read/.test(v.textContent))", 30),
    s.eval("[...document.querySelectorAll('.fr-mk .fr-v')].map(v => v.textContent)"))
chk('Steam is not offered', not s.eval("[...document.querySelectorAll('.fr-mk b')].some(b => b.textContent === 'Steam')"))
pick = s.eval("FR.markets[FR.markets.length - 1].id")
s.eval(f"FR.primary = '{pick}'; frRender(); frPrimary(); 1")
chk('the primary is saved', wait(s, "FR.step === 3", 10) and api('/pf/api/marketplaces')['primary'] == pick and api('/pf/api/setup')['steps']['primary']['done'])
t = s.eval("document.getElementById('frBody').innerText")
chk('Ready: the items read and the optional extras', 'read: 9 items' in t and 'Storage Units' in t and 'Marketplace keys' in t and 'Colours' in t, t[:300])
s.eval("document.querySelector('#frFoot .k-btn').click(); 1")
chk("Go to Home: Home's banner lists the optional steps left", wait(s, "!document.getElementById('hmSetup').hidden", 20)
    and 'optional step' in s.eval("document.getElementById('hmSetup').innerText"), s.eval("document.getElementById('hmSetup').innerText"))
s.eval("[...document.querySelectorAll('#hmSetup button')].find(b => b.textContent === 'Hide').click(); 1")
chk('Hide hides it for the whole app', wait(s, "document.getElementById('hmSetup').hidden", 5) and api('/pf/api/setup')['banner_hidden'] is True)
u = browser()
u.goto(BASE + '/', 6)
chk('another browser: no guide (an account is stored), no banner', not u.eval(OPEN) and wait(u, "!!document.querySelector('#pfHome') && document.getElementById('hmSetup').hidden", 10))

print('360 px')
v = browser(360, 780)
api('/pf/api/setup/banner', {'hidden': False})
v.goto(BASE + '/', 4)
v.eval("frOpen(1); 1")
v.pump(0.6)
chk("the guide fills the screen", v.eval("(r => r.width >= document.getElementById('frGuide').clientWidth - 1 && r.left <= 1)(document.querySelector('.fr-card').getBoundingClientRect())"), v.eval("(r => [r.left, r.width, innerWidth, document.documentElement.clientWidth])(document.querySelector('.fr-card').getBoundingClientRect())"))
hs = v.eval("[...document.querySelectorAll('#frGuide .k-btn, #frGuide .fr-choice')].map(b => Math.round(b.getBoundingClientRect().height))")
chk('buttons 44 px or taller', hs and min(hs) >= 44, hs)
chk('nothing scrolls sideways', v.eval("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))

errs = [e for pg in (p, q, r, s, u, v) for e in pg.events if e[0] == 'exception']
chk('no script errors', not errs, errs[:3])
print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
