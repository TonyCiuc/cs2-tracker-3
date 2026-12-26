#!/usr/bin/env python3
"""Inspect in 3D, in the page (1 Nov 2026, owner: "the servers kept
disconnecting me, i'm done with the server side inspecting skin ... inspect
the skins locally"; he chose 3d.chainskins.net's viewer, opening "In your
hand", a Preview "labelled Preview", and Inspect on a server and Inspect in
game removed).

In a real browser (headless Chromium, the offline app of the phone check,
tools/check_mobile.py), the Pi's answers stubbed (tools/test_v3d.py checks
the server's) and the viewer's page served by the browser itself at its own
address (a stand-in that says ready and loaded, and writes down what it was
told):
  * what each kind of item is in a match; Market Search's cards: one 3D icon
    on the picture's bottom right for what has a model (a gun, gloves, an
    agent, a sticker, a charm), none on a music kit, graffiti or a case, and
    nothing of the old Inspect in game / on a server anywhere;
  * a gun's icon: the window over everything, the viewer framed at its own
    address told the gun by its numbers, in your hand, the remembered
    background, the middle of its exterior, pattern 1, "Preview: not a real
    copy"; ready and loaded: the model shown;
  * the background, Turn it, the float and pattern: told without reloading;
    a sticker and a charm: a Preview link made by the Pi and loaded;
  * Real copies on Steam: a copy's In 3D shows that exact copy ("A real
    copy", its price, float and pattern); Make a Preview goes back;
  * a Doppler: its phases; gloves: no "In your hand"; a sticker: by its id,
    turned, no Preview settings; the list being read: said, nothing framed;
  * their site not answering: said, Try again; the viewer's own error: said;
  * a real copy from a listing row or your own item: In 3D; the item window's
    picture: 3D with its word, opening over it; Escape closes the top one;
    closing stops the viewer;
  * 390 px: the window the whole screen, nothing sideways, 44 px targets, no
    text under 13 px; no script errors.

    python -X utf8 tools/test_v3d_ui.py
"""
import base64
import json
import os
import sys
import time
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
sys.argv = sys.argv[:1]                       # check_mobile reads its own options from argv
import cdp  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


if not cdp.available():
    print('  skip: no chromium')
    sys.exit(0)

import check_mobile  # noqa: E402   (its made-up Portfolio and offline app)

# the viewer's frame in the page's own process, so the page's request interception sees it
_P = cdp.subprocess.Popen


def _popen(args, **k):
    if args and 'chrom' in str(args[0]):
        args = list(args) + ['--disable-site-isolation-trials', '--disable-features=IsolateOrigins,site-per-process']
    return _P(args, **k)


cdp.subprocess.Popen = _popen
BASE = check_mobile.start_server()
p = cdp.Page(1400, 900)
PAUSED = []
_ev = p._event


def _event(m):
    if m.get('method') == 'Fetch.requestPaused':
        PAUSED.append(m['params'])
    else:
        _ev(m)


p._event = _event
p.send('Fetch.enable', {'patterns': [{'urlPattern': 'https://3d.chainskins.net/*', 'requestStage': 'Request'}]})

# the stand-in viewer: ready, then loaded (or the viewer's own error for def 999); each message from the
# page answered with what it was told
FAKE = """<!doctype html><meta charset="utf-8"><body style="background:#223"><script>
const send = m => parent.postMessage(m, '*');
send({type: 'cs3d:ready', version: 1});
const q = new URLSearchParams(location.search);
const item = q.get('def') === '998' ? {kind: 'skin', canInspect: false} : {kind: 'skin'};   // 998: no inspect animation
setTimeout(() => send(q.get('def') === '999' ? {type: 'cs3d:error', message: 'unknown item'} : {type: 'cs3d:loaded', item}), 30);
addEventListener('message', e => send({type: 'cs3d:loaded', item, echo: e.data}));
</script>"""
HOLD = [False]           # True: their site doesn't answer (the request is left waiting)
SERVED = []


def serve():
    while PAUSED and not HOLD[0]:
        r = PAUSED.pop(0)
        SERVED.append(r['request']['url'])
        p.send('Fetch.fulfillRequest', {'requestId': r['requestId'], 'responseCode': 200,
                                        'responseHeaders': [{'name': 'Content-Type', 'value': 'text/html; charset=utf-8'}],
                                        'body': base64.b64encode(FAKE.encode()).decode()})


def settle(expr, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        serve()
        v = p.eval(expr)
        if v and not (isinstance(v, dict) and '__error__' in v):
            return v
        p.pump(0.2)
    serve()
    return p.eval(expr)


LINK = 'steam://run/730//+csgo_econ_action_preview%2000180020B70628023093CAA6D8034A0D0899B1A7E03D10011802'
PREVIEW = 'steam://run/730//+csgo_econ_action_preview%20001807209A0238CD99B3F20340950562090800104C1D000000006209'
RIFLE = 'AK-47 | Redline (Field-Tested)'
DOPPLER = '★ Karambit | Doppler (Factory New)'
GLOVES = '★ Sport Gloves | Vice (Field-Tested)'
STICKER = 'Sticker | Titan (Holo) | Katowice 2014'
CHARM = "Charm | Lil' Ava"
AGENT = 'Number K | The Professionals'
CASE = 'Revolution Case'
WAIT = 'Glock-18 | Fade (Factory New)'
BAD = 'P250 | Nothing (Field-Tested)'
NOINS = 'Zeus x27 | Olympus (Factory New)'
V3D = {
    NOINS: {'status': 'ok', 'kind': 'weapon', 'def': 998, 'paints': [{'paint': 1, 'phase': None}], 'mn': 0, 'mx': 0.08},
    RIFLE: {'status': 'ok', 'kind': 'weapon', 'def': 7, 'paints': [{'paint': 282, 'phase': None}], 'mn': 0.1, 'mx': 0.7},
    DOPPLER: {'status': 'ok', 'kind': 'knife', 'def': 507, 'paints': [{'paint': 418, 'phase': 'Phase 1'}, {'paint': 415, 'phase': 'Ruby'}],
              'mn': 0, 'mx': 0.08},
    GLOVES: {'status': 'ok', 'kind': 'gloves', 'def': 5030, 'paints': [{'paint': 10048, 'phase': None}], 'mn': 0.06, 'mx': 0.8},
    STICKER: {'status': 'ok', 'kind': 'sticker', 'id': 76, 'paints': []},
    WAIT: {'status': 'wait', 'reason': 'The CS2 item list is being read for the 3D viewer. Try again in a few minutes.'},
    BAD: {'status': 'ok', 'kind': 'weapon', 'def': 999, 'paints': [{'paint': 1, 'phase': None}], 'mn': 0, 'mx': 1},
}
PARTS = {'sticker': [{'n': STICKER, 'id': 76}], 'charm': [{'n': CHARM, 'id': 1}]}
STEAM = {RIFLE: {'status': 'ok', 'total': 1263, 'listings': [
    {'name': RIFLE, 'price': 20.0, 'currency': 'GBP', 'gbp': 20.0, 'float': 0.3, 'seed': 661, 'pictures': [], 'stickers': [],
     'icon': None, 'inspect': LINK, 'looks': {}},
    {'name': RIFLE, 'price': 21.5, 'currency': 'GBP', 'gbp': 21.5, 'float': 0.31, 'seed': 12, 'pictures': [], 'stickers': [],
     'icon': None, 'inspect': 'steam://rungame/730/76561202255233023/+csgo_econ_action_preview%20S1A2D3', 'looks': {}}]}}


def stub():
    p.eval(f"""(() => {{ window.__v3d = {json.dumps(V3D)}; window.__parts = {json.dumps(PARTS)}; window.__steam = {json.dumps(STEAM)};
      window.__asked = []; window.__echo = [];
      if (!window.__hp) {{
        window.__hp = hpFetch;
        addEventListener('message', e => {{ if (e.origin === 'https://3d.chainskins.net' && e.data && e.data.echo) window.__echo.push(e.data.echo); }});
      }}
      hpFetch = (path, o) => {{
        const u = new URL(path, location.href), q = Object.fromEntries(u.searchParams);
        if (u.pathname.startsWith('/api/3d') || u.pathname === '/api/inspect') window.__asked.push([u.pathname, q]);
        if (u.pathname === '/api/3d') return Promise.resolve({{ok: true, data: window.__v3d[q.name] || {{status: 'none', reason: 'no model'}}}});
        if (u.pathname === '/api/3d/parts') return Promise.resolve({{ok: true, data: window.__parts[q.kind] || []}});
        if (u.pathname === '/api/3d/preview') return Promise.resolve({{ok: true, data: {{status: 'ok', inspect: {PREVIEW!r}}}}});
        if (u.pathname === '/api/inspect') return Promise.resolve({{ok: true, data: window.__steam[q.name] || {{status: 'ok', total: 0, listings: []}}}});
        return window.__hp(path, o);
      }};
      INS_FOUND.clear(); }})()""")


def cards(items):
    js = json.dumps([{'name': n, 'type': t, 'wear': w, 'skin': n.split(' | ')[1] if ' | ' in n else None,
                      'weapon': n.split(' | ')[0] if ' | ' in n else None, 'rows': [], 'cheapest': None,
                      'stattrak': False, 'souvenir': False, 'star': n.startswith('★')} for n, t, w in items])
    p.eval(f"MS.items = {js}; MS.total = MS.items.length; MS.more = false; MS.msg = ''; msPaint(); 1")


def card(name):
    return f"[...document.querySelectorAll('#msGrid .ms-card')].find(c => c.querySelector('.ms-skin').title === {name!r})"


def esc_key():
    for t in ('keyDown', 'keyUp'):
        p.send('Input.dispatchKeyEvent', {'type': t, 'key': 'Escape', 'code': 'Escape', 'windowsVirtualKeyCode': 27})
    p.pump(0.2)


def frame_q():
    src = p.eval("document.getElementById('v3dFrame').src") or ''
    u = urllib.parse.urlsplit(src)
    return f'{u.scheme}://{u.netloc}{u.path}', dict(urllib.parse.parse_qsl(u.query))


def echo():
    return p.eval("window.__echo.splice(0)") or []


def f_key(repeat=False):
    for t in ('keyDown', 'keyUp'):
        p.send('Input.dispatchKeyEvent', {'type': t, 'key': 'f', 'code': 'KeyF', 'windowsVirtualKeyCode': 70, 'autoRepeat': repeat})
    p.pump(0.3)


INSPECTS = "window.__echo.filter(m => m.type === 'cs3d:inspect').length"
INS = "document.getElementById('v3dInsBtn')"


TAG = "document.getElementById('v3dTag').innerText"
BODY = "document.getElementById('v3dBody')"
SHOWN = "document.getElementById('v3dDialog').classList.contains('show')"
# loaded, and nothing drawn over the frame (1 Nov: the message box's own display kept it over the model)
LOADED = ("V3D.loaded && getComputedStyle(document.getElementById('v3dMsg')).display === 'none'"
          " && document.getElementById('v3dFrame').getBoundingClientRect().width > 300")
try:
    p.goto(BASE + '/', 2)
    p.eval("localStorage.setItem('cs2t_keys_setup_seen', '1'); sessionStorage.setItem('cs2t_fr_closed', '1'); localStorage.removeItem('cs2t_v3d_map'); 1")
    p.goto(BASE + '/', 3)
    chk('the app opens', settle("typeof v3dOpen === 'function' && document.readyState === 'complete' && !!document.getElementById('msGrid')"))
    stub()

    print('what each kind is, and its icon')
    chk('Inspect in game and on a server are gone', p.eval("!document.getElementById('insDialog') && !document.getElementById('isvDialog')"
                                                        " && typeof isvOpen === 'undefined' && typeof insGame === 'undefined'"))
    chk('a gun: held, in first person', 'first person' in p.eval("INS_KINDS.hands.line"))
    cards([(RIFLE, 'rifle', 'FT'), (STICKER, 'sticker', None), (CHARM, 'charm', None), (AGENT, 'agent', None),
           ('Music Kit | Killer Mike, MICHAEL', 'music', None), ('Sealed Graffiti | Phoenix', 'graffiti', None), (CASE, 'case', None)])
    icons = p.eval("""Object.fromEntries([...document.querySelectorAll('#msGrid .ms-card')].map(c =>
      [c.querySelector('.ms-skin').title, [...c.querySelectorAll('.ins-ic')].map(b => b.getAttribute('aria-label'))]))""")
    chk('a gun, a sticker, a charm, an agent: one 3D icon', all(icons[n] == ['Inspect in 3D'] for n in (RIFLE, STICKER, CHARM, AGENT)), icons)
    chk('a music kit, graffiti, a case: none (no model)', all(icons[n] == [] for n in ('Music Kit | Killer Mike, MICHAEL', 'Sealed Graffiti | Phoenix', CASE)), icons)
    pos = p.eval(f"""(() => {{ const c = {card(RIFLE)}, a = c.querySelector('.ms-pic').getBoundingClientRect(),
      b = c.querySelector('.ins-ov').getBoundingClientRect(); return {{dBottom: a.bottom - b.bottom, dRight: a.right - b.right}}; }})()""")
    chk('on the picture, its bottom right', pos and 0 <= pos['dBottom'] <= 8 and -10 <= pos['dRight'] <= 8, pos)
    hs = p.eval(f"[...{card(RIFLE)}.querySelectorAll('.ins-ic')].map(b => [b.offsetWidth, b.offsetHeight])")
    chk('44 px to press', hs and all(w >= 44 and h >= 44 for w, h in hs), hs)

    print('a gun: in your hand, a Preview')
    p.eval(f"{card(RIFLE)}.querySelector('.ins-ic').click(); 1")
    chk('a window opens', settle(SHOWN))
    chk('the item asked for once', settle("window.__asked.filter(a => a[0] === '/api/3d').length") == 1
        and p.eval("window.__asked")[0] == ['/api/3d', {'name': RIFLE}])
    settle("document.getElementById('v3dFrame').src.startsWith('https://3d.chainskins.net')")
    addr, q = frame_q()
    chk('the viewer, framed at its own address (its embed)', addr == 'https://3d.chainskins.net/embed', addr)
    chk('... told the gun by its numbers, in your hand', q.get('def') == '7' and q.get('paint') == '282' and q.get('view') == 'fpv', q)
    chk('... the middle of Field-Tested, pattern 1, Mirage', q.get('float') == '0.265' and q.get('seed') == '1' and q.get('map') == 'de_mirage', q)
    chk('"Preview: not a real copy", with its float and pattern', settle(f"{TAG}.includes('Preview: not a real copy')")
        and 'float 0.265000 · pattern 1' in p.eval(TAG), p.eval(TAG))
    chk('ready and loaded: the model shown', settle(LOADED))
    chk('the item\'s name; what it is in a match', p.eval("document.getElementById('v3dName').textContent") == RIFLE
        and 'first person' in p.eval(f"{BODY}.innerText"))
    hit = p.eval("""(() => { const r = document.querySelector('#v3dDialog .v3d-box').getBoundingClientRect();
      const e = document.elementFromPoint(r.left + r.width / 2, r.top + 20); return !!e && !!e.closest('#v3dDialog'); })()""")
    chk('the window is on top', hit)

    print('Inspect: its animation, as often as you like')
    chk('it plays once by itself when it opens in your hand', settle(INSPECTS) == 1 and (p.pump(0.5) or True)
        and p.eval(INSPECTS) == 1, p.eval("window.__echo"))
    chk('an Inspect button, ready, 44 px', settle(f"!!{INS} && !{INS}.disabled")
        and p.eval(f"{INS}.offsetHeight") >= 44 and 'Inspect' in p.eval(f"{INS}.innerText"))
    chk('... saying it plays again, and F', 'press F' in p.eval(f"{BODY}.innerText"))
    echo()
    p.eval(f"for (let k = 0; k < 5; k++) {INS}.click(); 1")
    chk('pressed five times: told five times, nothing else', settle(f"{INSPECTS} >= 5") and (p.pump(0.5) or True)
        and [m['type'] for m in echo()] == ['cs3d:inspect'] * 5)
    f_key()
    chk('F: told once more', settle(INSPECTS) == 1 and len(echo()) == 1)
    f_key(repeat=True)
    chk('F held down (its repeats): not told', not p.eval("window.__echo.length"))
    p.eval("document.getElementById('v3dSeedIn').focus(); 1")
    f_key()
    chk('F while typing a pattern: not told', not p.eval("window.__echo.length"))
    p.eval("document.activeElement.blur(); 1")

    print('told without reloading')
    echo()
    p.eval(f"{BODY}.querySelector('.v3d-map select').value = 'de_dust2'; {BODY}.querySelector('.v3d-map select').dispatchEvent(new Event('change')); 1")
    e = settle("window.__echo.length") and echo()
    chk('the background: told, remembered', e and e[0] == {'type': 'cs3d:set', 'options': {'map': 'de_dust2'}}
        and p.eval("localStorage.getItem('cs2t_v3d_map')") == 'de_dust2', e)
    p.eval(f"[...{BODY}.querySelectorAll('.k-seg button')].find(b => b.innerText.includes('Turn it')).click(); 1")
    e = settle("window.__echo.length") and echo()
    chk('Turn it: told to turn', e and e[0] == {'type': 'cs3d:set', 'options': {'view': 'orbit'}}, e)
    chk('... no Inspect while it turns', not p.eval(INS))
    f_key()
    chk('... F: not told', not p.eval("window.__echo.length"))
    p.eval(f"{{ const r = {BODY}.querySelector('.v3d-fl input'); r.value = '0.2'; r.dispatchEvent(new Event('change')); }} 1")
    e = settle("window.__echo.length") and echo()
    chk('the float: told, inside Field-Tested', e and e[0] == {'type': 'cs3d:set', 'options': {'float': 0.2, 'seed': 1}}
        and 'float 0.200000' in p.eval(TAG), e)
    p.eval("{ const s = document.getElementById('v3dSeedIn'); s.value = '661'; s.dispatchEvent(new Event('change')); } 1")
    e = settle("window.__echo.length") and echo()
    chk('the pattern: told', e and e[0]['options'] == {'float': 0.2, 'seed': 661} and 'pattern 661' in p.eval(TAG), e)
    p.eval(f"{{ const r = {BODY}.querySelector('.v3d-fl input'); r.value = '0.9'; r.dispatchEvent(new Event('change')); }} 1")
    e = settle("window.__echo.length") and echo()
    chk('a float past Field-Tested: kept inside it', e and e[0]['options']['float'] == 0.38, e)

    print('stickers and a charm: a Preview link')
    p.eval(f"{{ const i = {BODY}.querySelector('input[aria-label=\"Find a sticker to add\"]'); i.value = 'titan'; i.dispatchEvent(new Event('input')); }} 1")
    chk('a sticker found by name', settle("!!document.querySelector('#v3dStkHits .v3d-hit')"))
    p.eval("document.querySelector('#v3dStkHits .v3d-hit').click(); 1")
    chk('the Pi makes the Preview\'s link', settle("window.__asked.some(a => a[0] === '/api/3d/preview')")
        and [a for a in p.eval("window.__asked") if a[0] == '/api/3d/preview'][-1][1] == {
            'def': '7', 'paint': '282', 'float': '0.38', 'seed': '661', 'stickers': '76~0~0'})
    e = settle("window.__echo.length") and echo()
    chk('... and the viewer loads it (turned, Dust II)', e and e[0] == {'type': 'cs3d:load', 'target': {'inspect': PREVIEW},
                                                                       'options': {'map': 'de_dust2', 'view': 'orbit'}}, e)
    chk('... "1 sticker", still a Preview', settle(f"{TAG}.includes('1 sticker')") and 'Preview' in p.eval(TAG), p.eval(TAG))
    p.eval(f"{{ const i = {BODY}.querySelector('input[aria-label=\"Find a charm\"]'); i.value = 'ava'; i.dispatchEvent(new Event('input')); }} 1")
    settle("!!document.querySelector('#v3dCharmHits .v3d-hit')")
    p.eval("document.querySelector('#v3dCharmHits .v3d-hit').click(); 1")
    chk('a charm too', settle("window.__asked.filter(a => a[0] === '/api/3d/preview').some(a => a[1].charm === '1~0')")
        and settle(f"{TAG}.includes('a charm')"))
    p.eval(f"{BODY}.querySelector('.v3d-parts .k-icon').click(); 1")
    chk('a sticker taken off', settle(f"!{TAG}.includes('sticker')"))
    echo()

    print('real copies')
    p.eval(f"[...{BODY}.querySelectorAll('button')].find(b => b.innerText.includes('Real copies on Steam')).click(); 1")
    chk('the cheapest on Steam, those the viewer can read', settle(f"{BODY}.querySelectorAll('.v3d-copies .v3d-copy').length") == 1)
    p.eval(f"{BODY}.querySelector('.v3d-copies .v3d-copy').click(); 1")
    e = settle("window.__echo.length") and echo()
    chk('a copy: that exact copy loaded', e and e[0]['type'] == 'cs3d:load' and e[0]['target'] == {'inspect': LINK}, e)
    chk('... "A real copy", its price, float and pattern', settle(f"{TAG}.includes('A real copy')")
        and '£20.00 · float 0.300000 · pattern 661' in p.eval(TAG), p.eval(TAG))
    chk('... no Preview settings on it', settle(f"!{BODY}.querySelector('.v3d-pv')"))
    p.eval(f"[...{BODY}.querySelectorAll('button')].find(b => b.innerText.includes('Make a Preview')).click(); 1")
    e = settle("window.__echo.length") and echo()
    chk('Make a Preview: back to it, its charm still on', e and e[-1]['type'] == 'cs3d:load' and e[-1]['target'] == {'inspect': PREVIEW}
        and settle(f"{TAG}.includes('Preview')") and 'a charm' in p.eval(TAG), e)
    esc_key()
    chk('Escape closes it, the viewer stopped', p.eval("document.getElementById('v3dDialog').hidden")
        and p.eval("document.getElementById('v3dFrame').src") == 'about:blank')

    print('other kinds')
    p.eval(f"v3dOpen({DOPPLER!r}, 'hands'); 1")
    settle(LOADED)
    ph = p.eval(f"[...{BODY}.querySelectorAll('.v3d-f select option')].map(o => o.textContent)")
    chk('a Doppler: its phases', ph == ['Phase 1', 'Ruby'], ph)
    _, q = frame_q()
    chk('... the background remembered, the middle of Factory New', q.get('map') == 'de_dust2' and q.get('float') == '0.035', q)
    chk('... a knife: its inspect played once by itself, Inspect there', settle(INSPECTS) == 1 and settle(f"!!{INS} && !{INS}.disabled"))
    echo()
    p.eval(f"{{ const s = {BODY}.querySelector('.v3d-f select'); s.value = '415'; s.dispatchEvent(new Event('change')); }} 1")
    e = settle("window.__echo.length") and echo()
    chk('... a phase: loaded by its own finish', e and e[0]['target'] == {'def': 507, 'paint': 415}, e)
    chk('... a knife: no stickers or charm', not p.eval(f"{BODY}.querySelector('input[aria-label=\"Find a sticker to add\"]')"))
    p.eval(f"v3dOpen({GLOVES!r}, 'gloves'); 1")
    settle(LOADED)
    _, q = frame_q()
    chk('gloves: turned, no "In your hand"', q.get('view') == 'orbit' and not p.eval(f"{BODY}.querySelector('.k-seg')"), q)
    chk('... no Inspect, nothing played', not p.eval(INS) and not p.eval(INSPECTS))
    p.eval(f"v3dOpen({STICKER!r}, 'sticker'); 1")
    settle(LOADED)
    _, q = frame_q()
    chk('a sticker: by its id, turned, no Preview settings', q.get('sticker') == '76' and q.get('view') == 'orbit'
        and not p.eval(f"{BODY}.querySelector('.v3d-pv')") and 'Goes on a gun' in p.eval(f"{BODY}.innerText"), q)
    chk('... no Inspect, nothing played', not p.eval(INS) and not p.eval(INSPECTS))
    echo()
    p.eval(f"v3dOpen({NOINS!r}, 'hands'); 1")
    settle(LOADED)
    chk('the viewer says it has no inspect animation: Inspect greyed, nothing played',
        settle(f"!!{INS} && {INS}.disabled") and (p.pump(0.5) or True) and not p.eval(INSPECTS))
    f_key()
    chk('... F: not told', not p.eval("window.__echo.length"))
    p.eval(f"v3dOpen({WAIT!r}, 'hands'); 1")
    chk('the list being read: said, nothing framed', settle("document.getElementById('v3dMsg').innerText.includes('being read')")
        and p.eval("document.getElementById('v3dFrame').src") == 'about:blank')
    p.eval(f"v3dOpen({BAD!r}, 'hands'); 1")
    chk('the viewer\'s own error: said, Try again', settle("document.getElementById('v3dMsg').innerText.includes(\"couldn't show it: unknown item\")")
        and 'Try again' in p.eval("document.getElementById('v3dMsg').innerText"))
    HOLD[0] = True
    p.eval(f"v3dOpen({RIFLE!r}, 'hands'); 1")
    chk('their site not answering: said after 25 s, Try again', settle(
        "document.getElementById('v3dMsg').innerText.includes(\"isn't answering\")", 35)
        and 'Try again' in p.eval("document.getElementById('v3dMsg').innerText"))
    HOLD[0] = False
    PAUSED.clear()
    p.eval("[...document.querySelectorAll('#v3dMsg button')].find(b => b.innerText.includes('Try again')).click(); 1")
    chk('... Try again: shown', settle(LOADED))
    p.eval("v3dClose(); 1")

    print('real copies elsewhere, and the item window')
    row = p.eval(f"msInsRow(window.__steam[{RIFLE!r}].listings[0], 0)")
    chk('a Steam listing row: In 3D, no Inspect in game', 'v3d-copy' in row and 'Inspect in game' not in row and 'In 3D' in row)
    row = p.eval(f"msInsRow(window.__steam[{RIFLE!r}].listings[1], 1)")
    chk('... an old-style link the viewer can\'t read: said', 'v3d-copy' not in row and 'can read' in row)
    own = p.eval(f"invInsActs({{market_hash_name: {RIFLE!r}, inspect: {LINK!r}, float: 0.31, seed: 12}})")
    chk('your own item: In 3D, its float and pattern', 'v3d-copy' in own and 'float 0.310000 · pattern 12' in own)
    p.eval(f"{card(RIFLE)}.querySelector('.ms-open').click(); 1")
    chk('the item window\'s picture: 3D, with its word', settle("[...document.querySelectorAll('#imPic .ins-ic')].map(b => b.innerText.trim()).join('|') === '3D'"),
        p.eval("[...document.querySelectorAll('#imPic .ins-ic')].map(b => b.innerText.trim())"))
    p.eval("document.querySelector('#imPic .ins-ic').click(); 1")
    chk('it opens over the item window', settle(SHOWN) and p.eval("document.getElementById('itemModal').classList.contains('open')"))
    esc_key()
    chk('Escape: the 3D window closes, the item window stays', p.eval("document.getElementById('v3dDialog').hidden")
        and p.eval("document.getElementById('itemModal').classList.contains('open')"))
    esc_key()

    print('390 px')
    p.size(390, 844, mobile=True)
    p.send('Emulation.setEmulatedMedia', {'features': [{'name': 'pointer', 'value': 'coarse'}, {'name': 'hover', 'value': 'none'}]})
    p.pump(0.6)
    p.eval(f"v3dOpen({RIFLE!r}, 'hands'); 1")
    settle(LOADED)
    _, q = frame_q()
    chk('a phone: the viewer told to go easy', q.get('quality') == 'lite', q)
    box = p.eval("(() => { const r = document.querySelector('#v3dDialog .v3d-box').getBoundingClientRect(); return [r.left, r.width]; })()")
    chk('the window: the whole width', box and box[0] <= 1 and box[1] >= 388, box)
    chk('nothing sideways', p.eval("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
        and p.eval("(() => { const b = document.querySelector('#v3dDialog .v3d-box'); return b.scrollWidth <= b.clientWidth + 1; })()"))
    hs = p.eval("""[...document.querySelectorAll('#v3dDialog button, #v3dDialog select, #v3dDialog input')].filter(e => e.offsetParent
      && e.type !== 'range').map(e => [e.className || e.tagName, Math.round(e.getBoundingClientRect().height)])""")
    small_t = [h for h in hs if h[1] < 44 and 'hp-x' not in h[0]]
    chk('44 px targets (Close aside, as every window\'s)', hs and not small_t, small_t[:4])
    small = p.eval("""[...document.querySelectorAll('#v3dDialog *')].filter(e => e.offsetParent && [...e.childNodes].some(t =>
      t.nodeType === 3 && t.textContent.trim()) && parseFloat(getComputedStyle(e).fontSize) < 13).map(e => e.className || e.tagName)""")
    chk('no text under 13 px', not small, small[:4])
    p.eval("v3dClose(); 1")
    errs = [e for e in p.events if e[0] == 'exception']
    chk('no script errors', not errs, errs[:3])
finally:
    p.close()

print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
