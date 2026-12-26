#!/usr/bin/env python3
"""21 Oct 2026 (owner): the colour schemes, picked by each viewer in
Settings → Colours and kept in that browser (UI redesign 2, ticket 01).

  * every scheme passes text contrast, dark and light (read from
    web/vendor/palettes.css itself);
  * in a real browser (headless Chromium through tools/cdp.py, offline app):
    a fresh browser has the Original colours; picking a scheme recolours the
    page at once, marks its button and is stored in localStorage only (the
    server is never told); a reload keeps it before first paint; it works
    with Light; the framed Portfolio follows it, also when changed while the
    frame is open; Original takes it all back; a junk stored value is ignored;
  * 360 px: the picker's buttons are 44 px tall and nothing scrolls sideways.

    python -X utf8 tools/test_palettes.py
"""
import atexit
import os
import re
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


def lum(hx):
    r, g, b = (int(hx[i:i + 2], 16) / 255 for i in (1, 3, 5))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


print('contrast, every scheme, dark and light')
CSS = open(os.path.join(ROOT, 'web', 'vendor', 'palettes.css'), encoding='utf-8').read()
blocks = re.findall(r':root\[data-palette="(\w+)"\](:not\(\[data-theme="light"\]\)|\[data-theme="light"\])\s*\{([^}]*)\}', CSS)
chk('three schemes, each dark and light', len(blocks) == 6, len(blocks))
for name, sel, body in blocks:
    mode = 'light' if sel.startswith('[') else 'dark'
    tok = dict(re.findall(r'--([\w-]+):\s*(#[0-9a-fA-F]{6})', body))
    pairs = [('t0', 's0', 4.5), ('t1', 's2', 4.5), ('t2', 's2', 4.5), ('t2', 's0', 4.5), ('acc', 's2', 3.0),
             ('acc-ink', 'acc', 4.5), ('up', 's2', 3.0), ('down', 's2', 3.0)]
    bad = [(a, b, round(contrast(tok[a], tok[b]), 2)) for a, b, need in pairs if contrast(tok[a], tok[b]) < need]
    chk(f'{name} {mode}: text, accent and up/down readable', not bad, bad)

if not cdp.available():
    print('  skip: no chromium')
    sys.exit(1 if fails else 0)

TMP = tempfile.mkdtemp(prefix='palettes-')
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


def wait(expr, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        if p.eval(expr) is True:
            return True
        p.pump(0.25)
    return False


VAR = "getComputedStyle(document.documentElement).getPropertyValue('{}').trim()"
FVAR = ("(() => {{ const f = document.getElementById('pfFrame'); const d = f && f.contentDocument; "
        "return d && d.documentElement ? getComputedStyle(d.documentElement).getPropertyValue('{}').trim() : null; }})()")
FATTR = ("(() => { const f = document.getElementById('pfFrame'); const d = f && f.contentDocument; "
         "return d && d.documentElement ? d.documentElement.getAttribute('data-palette') : 'no frame'; })()")

print('the tracker page')
p.goto(BASE + '/', 5)
p.eval("localStorage.removeItem('cs2t_palette'); localStorage.removeItem('cs2t_theme'); 1")
p.goto(BASE + '/', 5)
chk('a fresh browser has the Original colours', p.eval("document.documentElement.getAttribute('data-palette')") is None
    and p.eval(VAR.format('--acc')) == '#e9a13b', p.eval(VAR.format('--acc')))
chk('Original is the marked button', p.eval("document.querySelector('#palPick .pal-btn.on').dataset.pal") == 'classic')
p.eval("window.__posts = 0; const _f = window.fetch; window.fetch = (u, o) => { if (o && o.method && o.method !== 'GET') window.__posts++; return _f(u, o); }; 1")
p.eval("document.querySelector('#palPick [data-pal=\"teal\"]').click(); 1")
chk('picking Graphite & Teal recolours the page at once',
    p.eval("document.documentElement.getAttribute('data-palette')") == 'teal'
    and p.eval(VAR.format('--s0')) == '#0e1116' and p.eval(VAR.format('--acc')) == '#2bb3a3',
    [p.eval(VAR.format('--s0')), p.eval(VAR.format('--acc'))])
chk('... the page itself repaints (body background)',
    p.eval("getComputedStyle(document.body).backgroundColor") == 'rgb(14, 17, 22)',
    p.eval("getComputedStyle(document.body).backgroundColor"))
chk('... its button is marked', p.eval("document.querySelector('#palPick .pal-btn.on').dataset.pal") == 'teal'
    and p.eval("document.querySelector('#palPick [data-pal=\"teal\"]').getAttribute('aria-pressed')") == 'true')
chk('... it is kept in this browser, and the server is never told',
    p.eval("localStorage.getItem('cs2t_palette')") == 'teal' and p.eval("window.__posts") == 0)

p.goto(BASE + '/', 5)
chk('a reload keeps it', p.eval("document.documentElement.getAttribute('data-palette')") == 'teal'
    and p.eval(VAR.format('--acc')) == '#2bb3a3')
chk('... set before first paint (by the head script)',
    "cs2t_palette" in DIRECT.open(BASE + '/vendor/ui-new.html').read().decode().split('</script>')[0])
p.eval("setThemeFromSettings('light'); 1")
chk('with Light: the light version of the scheme', p.eval(VAR.format('--s0')) == '#f6f8fa'
    and p.eval(VAR.format('--acc')) == '#0b6a5f', [p.eval(VAR.format('--s0')), p.eval(VAR.format('--acc'))])

print('the framed Portfolio follows')
p.eval("showTab('pf_portfolio'); 1")
chk('the frame opens with the scheme', wait(f"{FATTR} === 'teal'", 30), p.eval(FATTR))
chk("... its own colours are the scheme's (light)", wait(f"{FVAR.format('--bg0')} === '#f6f8fa'", 10)
    and p.eval(FVAR.format('--accent')) == '#0b6a5f', [p.eval(FVAR.format('--bg0')), p.eval(FVAR.format('--accent'))])
p.eval("setPalette('indigo'); 1")
chk('changed while the frame is open: the frame follows', wait(f"{FATTR} === 'indigo'", 5)
    and p.eval(FVAR.format('--accent')) == '#4f46e5', p.eval(FVAR.format('--accent')))
p.eval("setThemeFromSettings('dark'); 1")
chk('... and dark', wait(f"{FVAR.format('--bg0')} === '#111318'", 5), p.eval(FVAR.format('--bg0')))
p.eval("setPalette('classic'); 1")
chk('Original takes it all back, page and frame', wait(f"{FATTR} === null", 5)
    and p.eval("document.documentElement.getAttribute('data-palette')") is None
    and p.eval(FVAR.format('--bg0')) == '#101117' and p.eval(VAR.format('--acc')) == '#e9a13b',
    [p.eval(FVAR.format('--bg0')), p.eval(VAR.format('--acc'))])
chk('... stored as Original', p.eval("localStorage.getItem('cs2t_palette')") == 'classic')

p.eval("localStorage.setItem('cs2t_palette', 'evil\"><x'); 1")
p.goto(BASE + '/', 5)
chk('a junk stored value is ignored', p.eval("document.documentElement.getAttribute('data-palette')") is None
    and p.eval("document.querySelector('#palPick .pal-btn.on').dataset.pal") == 'classic')
p.goto(BASE + '/pf/?embed=new&theme=dark&palette=evil#portfolio', 4)
chk('... and the frame ignores a junk palette in its address',
    p.eval("document.documentElement.getAttribute('data-palette')") is None)

print('360 px')
p.size(360, 780, mobile=True)
p.goto(BASE + '/', 5)
p.eval("openSettings('look'); 1")
p.pump(0.6)
hs = p.eval("[...document.querySelectorAll('#palPick .pal-btn')].map(b => Math.round(b.getBoundingClientRect().height))")
chk('the picker buttons are at least 44 px tall', hs and all(h >= 44 for h in hs), hs)
chk('nothing scrolls sideways', p.eval("document.documentElement.scrollWidth <= document.documentElement.clientWidth"),
    [p.eval("document.documentElement.scrollWidth"), p.eval("document.documentElement.clientWidth")])
p.eval("document.querySelector('#palPick [data-pal=\"amber\"]').click(); 1")
chk('picking on a phone works the same', p.eval("localStorage.getItem('cs2t_palette')") == 'amber')

errs = [e for e in p.events if e[0] == 'exception']
chk('no script errors', not errs, errs[:3])

print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
