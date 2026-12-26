#!/usr/bin/env python3
"""Platform redesign, step 5 (20 Oct 2026): the setup screens in a real browser
(headless Chromium through tools/cdp.py) against the offline app
(tools/serve_offline.py: network blocked, fake Steam, an empty Portfolio).

  * no account: Portfolio, Changes and Tokens show the one Connect card (its
    Sign in button opens the QR code) and no figures; Home (the tracker page)
    shows it too; Settings opens on Getting started, every step to do;
  * signed in and read (through the fakes): Getting started marks the account
    done and offers its Storage Units; Marketplaces has the primary picker at
    the top, the primary one first; "Keep Skinport" saves it; Skip hides the
    marketplace step; the Portfolio shows holdings, not the Connect card;
  * at 360 and 390 px: no sideways scroll, 44 px buttons in the new cards;
  * no script errors.

    python -X utf8 tools/test_setup_ui.py [--shots DIR]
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

TMP = tempfile.mkdtemp(prefix='setupui-')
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
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={'Content-Type': 'application/json'}, method='POST' if body is not None else 'GET')
    return json.loads(DIRECT.open(req, timeout=120).read())['data']


p = cdp.Page(1400, 1000)
atexit.register(p.close)


def wait(expr, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if p.eval(expr) is True:
            return True
        p.pump(0.25)
    return False


SHOTS = sys.argv[sys.argv.index('--shots') + 1] if '--shots' in sys.argv else None
if SHOTS:
    os.makedirs(SHOTS, exist_ok=True)


def shots(name, url, ready):
    if not SHOTS:
        return
    for theme in ('dark', 'light'):
        for w, h, mob in ((1400, 1000, False), (390, 844, True)):
            p.size(w, h, 2 if mob else 1, mob)
            p.goto(url, 3)
            p.eval(f"document.documentElement.setAttribute('data-theme', '{theme}'); 1")
            wait(ready, 20)
            p.pump(1)
            p.screenshot(os.path.join(SHOTS, f'{name}-{theme}-{w}.png'))
    p.size(1400, 1000)


VISIBLE = "(el => !!el && !el.hidden && el.offsetParent !== null)"

print('no account yet')
for tab in ('portfolio', 'changes', 'tokens'):
    p.goto(BASE + f'/pf/#{tab}', 3)
    el = {'portfolio': 'pfEmpty', 'changes': 'chEmpty', 'tokens': 'tkEmpty'}[tab]
    chk(f'{tab}: the Connect card, no figures', wait(f"{VISIBLE}(document.getElementById('{el}'))"
                                                  f" && /Add your Steam account/.test(document.getElementById('{el}').innerText)")
        and not p.eval("!!document.querySelector('.pf-summary, .tl-ev, .tk-item')"))
p.goto(BASE + '/pf/#portfolio', 3)
p.eval("document.querySelector('#pfEmpty [data-qr]').click(); 1")
chk('its Sign in button opens the QR code', wait("!document.getElementById('qrModal').hidden"))
p.eval("document.querySelector('[data-qr-close]') && document.querySelector('[data-qr-close]').click(); 1")
p.goto(BASE + '/pf/#settings', 3)
chk('Settings opens on Getting started, every step to do', wait(f"{VISIBLE}(document.getElementById('setupCard'))"
                                                                " && document.querySelectorAll('.setup-step').length === 4"
                                                                " && document.querySelectorAll('.setup-step.done').length === 1"),
    p.eval("document.getElementById('setupCard').innerText"))
# UI redesign 2, step 3: grouped by Settings section (Steam accounts with its
# Market history and Steam Web API key, then Marketplaces)
order = p.eval("[...document.querySelectorAll('#tab-settings > .card')].map(c => c.id).filter(Boolean).slice(0, 5)")
chk('then Steam accounts (with its history and key), then Marketplaces',
    order == ['setupCard', 'acctCard', 'histCard', 'steamKeyCard', 'mkCard'], order)
shots('setup-empty', BASE + '/pf/#settings', "document.querySelectorAll('.setup-step').length === 4")
shots('connect', BASE + '/pf/#portfolio', f"{VISIBLE}(document.getElementById('pfEmpty'))")
p.goto(BASE + '/', 4)
p.eval("typeof showTab === 'function' && showTab('overview'); 1")
chk('Home: the Connect card', wait("/Add your Steam account/.test((document.getElementById('pfHome') || {}).innerText || '')", 30),
    p.eval("(document.getElementById('pfHome') || {}).innerText"))

print('signed in and read (fakes)')
h = api('/pf/api/steam/qr/start', {})['handle']
for _ in range(20):
    d = api('/pf/api/steam/qr/poll?handle=' + h)
    if d.get('state') == 'done':
        break
    time.sleep(0.5)
chk('signed in through the fake', d.get('state') == 'done', d)
r = api('/pf/api/inventory/sync', {})
chk('inventory read', all(x['ok'] for x in r['results']), r)
p.goto(BASE + '/pf/#settings', 4)
chk('the account step is done, its Storage Units offered', wait("document.querySelectorAll('.setup-step.done').length === 1"
                                                                " && /Sign in for Storage Units/.test(document.getElementById('setupCard').innerText)"),
    p.eval("document.getElementById('setupCard').innerText"))
chk('Marketplaces: the primary picker at the top, the primary one listed first',
    wait("!!document.getElementById('mkPrimary')") and p.eval(
        "document.getElementById('mkPrimary').value === 'skinport' && document.querySelector('#mkCard .mk').classList.contains('mk-is-primary')"))
shots('setup-signed-in', BASE + '/pf/#settings', "!!document.getElementById('mkPrimary')")
p.size(1400, 1000)
p.goto(BASE + '/pf/#settings', 4)
wait("!!document.querySelector('[data-setup-primary]')")
p.eval("document.querySelector('[data-setup-primary]').click(); 1")
chk('"Keep Skinport" saves the primary', wait("document.querySelectorAll('.setup-step.done').length === 2", 20))
p.eval("document.querySelector('[data-setup-skip=\"marketplaces\"]').click(); 1")
chk('Skip hides the marketplace step', wait("document.querySelectorAll('.setup-step.done').length === 3", 20))
chk('... on the Pi too', api('/pf/api/setup')['steps']['marketplaces']['done'])
p.goto(BASE + '/pf/#portfolio', 4)
chk('the Portfolio shows holdings, not the Connect card', wait("document.getElementById('pfEmpty').hidden"
                                                               " && document.getElementById('pfBody').innerText.length > 100", 30),
    p.eval("document.getElementById('pfBody').innerText.slice(0, 200)"))

print('phone width')
for w in (360, 390):
    p.size(w, 800, 2, True)
    p.goto(BASE + '/pf/#settings', 4)
    wait(f"{VISIBLE}(document.getElementById('setupCard'))")
    wide = p.eval("document.documentElement.scrollWidth - document.documentElement.clientWidth")
    small = p.eval("[...document.querySelectorAll('#setupCard button, .mk-primary select, .empty.connect button')]"
                   ".filter(b => b.offsetParent && b.getBoundingClientRect().height < 44).map(b => b.innerText)")
    chk(f'{w} px: no sideways scroll; the new buttons are 44 px', wide == 0 and not small, (wide, small))
p.size(1400, 1000)

errs = [e for e in p.events if e[0] in ('exception', 'console.error')]
chk('no script errors', not errs, errs[:3])
print()
print('FAILED: ' + ', '.join(fails) if fails else 'all ok')
sys.exit(1 if fails else 0)
