#!/usr/bin/env python3
"""21 Oct 2026: the shared parts (web/vendor/kit.css) and the shared tokens
(web/vendor/tokens.css), UI redesign 2 step 1.

Both front ends, the tracker page and the framed Portfolio app, load the same
two files, so:
  * the Portfolio frame's own colour names follow the shared tokens in all
    four colour schemes, dark and light (no second copy of the colours left
    in embed-new.css or palettes.css);
  * every part (button, ghost button, chip, segmented switch, switch, tab,
    number card, pill, notice, table heading, Connect card) computes to the
    same look in both documents, in every scheme and mode;
  * the frame uses Inter, like the tracker;
  * 360 px: buttons, chips and the search box are 44 px tall, tabs 44 px.

    python -X utf8 tools/test_kit.py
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

print('no second copy of the colours')
emb = open(os.path.join(ROOT, 'portfolio', 'web', 'css', 'embed-new.css'), encoding='utf-8').read()
pal = open(os.path.join(ROOT, 'web', 'vendor', 'palettes.css'), encoding='utf-8').read()
chk('embed-new.css has no colour values for the shared tokens', '--bg0:' not in emb and '--accent:' not in emb and '#101117' not in emb)
chk('palettes.css no longer maps the frame itself', 'embed-new' not in pal)

PROBE = ('<div id="kitProbe" style="padding:20px">'
         '<button class="k-btn" id="kp-btn">Main</button><button class="k-btn k-ghost" id="kp-ghost">Second</button>'
         '<button class="k-chip on" id="kp-chip">7 days</button>'
         '<div class="k-seg" id="kp-seg"><button class="on" id="kp-segon">Tiles</button><button>Table</button></div>'
         '<button class="k-switch" role="switch" aria-checked="true" id="kp-sw" aria-label="x"></button>'
         '<div class="k-tabs"><button class="k-tab on" id="kp-tab">Gainers</button></div>'
         '<div class="k-cards"><div class="k-card" id="kp-card"><span class="k-k">Worth</span><span class="k-v" id="kp-v">£1,578</span></div></div>'
         '<span class="k-pill k-ok" id="kp-pill">OK</span><div class="k-notice" id="kp-note">Reading</div>'
         '<div class="k-list" id="kp-list"><table class="k-table"><thead><tr><th id="kp-th">Item</th></tr></thead>'
         '<tbody><tr><td id="kp-td">x</td></tr></tbody></table></div>'
         '<div class="k-empty" id="kp-empty"><h2>Add your Steam account</h2></div></div>')
PARTS = ['kp-btn', 'kp-ghost', 'kp-chip', 'kp-seg', 'kp-segon', 'kp-sw', 'kp-tab', 'kp-card', 'kp-v', 'kp-pill',
         'kp-note', 'kp-list', 'kp-th', 'kp-td', 'kp-empty']
PROPS = ['backgroundColor', 'color', 'borderTopColor', 'borderTopLeftRadius', 'fontFamily', 'fontSize', 'fontWeight',
         'height', 'paddingLeft', 'boxShadow']
LOOK = ("(d => { const o = {}; %s.forEach(id => { const e = d.getElementById(id); const c = getComputedStyle(e); "
        "o[id] = %s.map(k => c[k]).join(' | '); }); return JSON.stringify(o); })(%%s)" % (PARTS, PROPS))
FDOC = "document.getElementById('pfFrame').contentDocument"

p.goto(BASE + '/', 5)
p.eval("localStorage.setItem('cs2t_keys_setup_seen', '1'); typeof closeKeySetup === 'function' && closeKeySetup(); 1")
p.eval("showTab('pf_portfolio'); 1")
end = time.time() + 40
while time.time() < end and not p.eval(f"(() => {{ try {{ return !!{FDOC}.querySelector('main'); }} catch (e) {{ return false; }} }})()"):
    p.pump(0.5)
p.pump(1.5)
p.eval(f"{FDOC}.body.insertAdjacentHTML('beforeend', {PROBE!r}); document.body.insertAdjacentHTML('beforeend', {PROBE!r}); 1")

print('both front ends, every scheme and mode')
FVAR = "getComputedStyle(%s.documentElement).getPropertyValue('{}').trim()" % FDOC
VAR = "getComputedStyle(document.documentElement).getPropertyValue('{}').trim()"
for pal_id in ('classic', 'teal', 'amber', 'indigo'):
    for mode in ('dark', 'light'):
        p.eval(f"setPalette('{pal_id}'); setThemeFromSettings('{mode}'); 1")
        p.pump(0.6)
        pairs = [('--bg0', '--s0'), ('--bg2', '--s2'), ('--text0', '--t0'), ('--text2', '--t2'), ('--accent', '--acc'),
                 ('--border', '--line'), ('--up', '--up'), ('--down', '--down')]
        bad = [(f, t, p.eval(FVAR.format(f)), p.eval(VAR.format(t))) for f, t in pairs
               if p.eval(FVAR.format(f)).lower() != p.eval(VAR.format(t)).lower()]
        chk(f'{pal_id} {mode}: the frame\'s colours are the shared ones', not bad, bad[:3])
        a, b = p.eval(LOOK % 'document'), p.eval(LOOK % FDOC)
        import json
        ja, jb = json.loads(a), json.loads(b)
        diff = [(k, ja[k], jb[k]) for k in PARTS if ja[k] != jb[k]]
        chk(f"{pal_id} {mode}: every part looks the same in both", not diff, [(k, [x for x in zip(a.split(" | "), b.split(" | ")) if x[0] != x[1]]) for k, a, b in diff][:3])
p.eval("setPalette('classic'); setThemeFromSettings('dark'); 1")
chk('the frame uses Inter', 'Inter' in p.eval(f"getComputedStyle({FDOC}.body).fontFamily"), p.eval(f"getComputedStyle({FDOC}.body).fontFamily"))
chk('the frame page itself is painted from the shared canvas colour',
    p.eval(f"getComputedStyle({FDOC}.body).backgroundColor") == p.eval("getComputedStyle(document.body).backgroundColor"),
    [p.eval(f"getComputedStyle({FDOC}.body).backgroundColor"), p.eval("getComputedStyle(document.body).backgroundColor")])

print('360 px')
p.size(360, 780, mobile=True)
p.pump(0.6)
hs = p.eval("['kp-btn', 'kp-ghost', 'kp-chip', 'kp-tab'].map(id => Math.round(document.getElementById(id).getBoundingClientRect().height))")
chk('buttons, chips and tabs are 44 px tall', hs and min(hs) >= 44, hs)
errs = [e for e in p.events if e[0] == 'exception']
chk('no script errors', not errs, errs[:3])
print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
