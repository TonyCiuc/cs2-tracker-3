#!/usr/bin/env python3
"""Combos and your agent and gloves, in the page (1 Nov 2026, owner: "an option to
change the character model and the gloves" in the 3D window, first person kept,
and "a feature to test out Skin combos ... something that's not added on the Home
page"). In a real browser (the offline app of the phone check, its Portfolio real:
combos and the loadout are saved there), the Pi's item answers stubbed
(tools/test_combos.py checks the server's) and the viewer's page a stand-in
served at its own address:
  * Combos in the sidebar's Basic, not on Home; empty, it says what to choose;
  * the picker: yours first and marked, by name, a tile chosen;
  * a gun in your hand (def, paint, float, pattern, first person); gloves and an
    agent told without reloading (loadout_gloves item|kit, loadout_agent) and kept;
    a knife; on the agent: the agent holding the gun, then the knife; a patch;
  * the combo's price; saved (name, list), opened again, deleted (asked first);
  * a screenshot saved; a share link shown; a random combo fills all four;
  * the 3D window: your agent and gloves in first person (shared), Default hands
    draws it again without them; Escape closes the picker over it, not it;
  * leaving the page stops its 3D; 390 px: nothing sideways, 44 px targets, no
    text under 13 px; no script errors.

    python -X utf8 tools/test_combos_ui.py
"""
import base64
import json
import os
import sys
import time
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
sys.argv = sys.argv[:1]
import cdp  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


if not cdp.available():
    print('  skip: no chromium')
    sys.exit(0)

import check_mobile  # noqa: E402

_P = cdp.subprocess.Popen


def _popen(args, **k):
    if args and 'chrom' in str(args[0]):
        args = list(args) + ['--disable-site-isolation-trials', '--disable-features=IsolateOrigins,site-per-process']
    return _P(args, **k)


cdp.subprocess.Popen = _popen
BASE = check_mobile.start_server()
DIRECT = check_mobile.DIRECT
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
# the stand-in viewer: ready, loaded; every message echoed back with what it was told; a screenshot and a share
# answered as the viewer does
FAKE = """<!doctype html><meta charset="utf-8"><body style="background:#223"><script>
const send = m => parent.postMessage(m, '*');
send({type: 'cs3d:ready', version: 1});
setTimeout(() => send({type: 'cs3d:loaded', item: {kind: 'skin'}}), 30);
addEventListener('message', e => {
  if (e.data.type === 'cs3d:screenshot') send({type: 'cs3d:screenshot', id: e.data.id, dataUrl: 'data:image/png;base64,iVBORw0KGgo='});
  else if (e.data.type === 'cs3d:share') send({type: 'cs3d:share', id: e.data.id, url: 'https://3d.chainskins.net/share/TESTCODE'});
  send({type: 'cs3d:loaded', item: {kind: 'skin'}, echo: e.data});
});
</script>"""
SERVED = []


def serve():
    while PAUSED:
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


def tile(key, name, first, v3d, price, own=False, star=False):
    return {'key': key, 'name': name, 'first': first, 'star': star, 'icon': None, 'color': '#eb4b4b', 'own': own, 'v3d': v3d,
            'from': {'price': price, 'id': 'dmarket', 'label': 'DMarket', 'fresh': True}}


AK = tile('AK-47 | Redline', 'AK-47 | Redline', 'AK-47 | Redline (Field-Tested)', {'kind': 'weapon', 'def': 7, 'item': 'weapon_ak47',
          'mn': 0.1, 'mx': 0.7, 'paints': [{'paint': 282, 'phase': None, 'kit': 'cu_ak47_cobra'}]}, 15.0)
AWP = tile('AWP | Asiimov', 'AWP | Asiimov', 'AWP | Asiimov (Field-Tested)', {'kind': 'weapon', 'def': 9, 'item': 'weapon_awp',
           'mn': 0.18, 'mx': 1, 'paints': [{'paint': 279, 'phase': None, 'kit': 'cu_awp_asimov'}]}, 60.0, own=True)
KNIFE = tile('Karambit | Doppler', 'Karambit | Doppler', '★ Karambit | Doppler (Factory New)', {'kind': 'knife', 'def': 507,
             'item': 'weapon_knife_karambit', 'mn': 0, 'mx': 0.08, 'paints': [{'paint': 419, 'phase': 'Phase 2', 'kit': 'am_doppler_phase2'},
             {'paint': 415, 'phase': 'Ruby', 'kit': 'am_ruby_marbleized'}]}, 1200.0, star=True)
GLOVES = tile('Sport Gloves | Vice', 'Sport Gloves | Vice', '★ Sport Gloves | Vice (Field-Tested)', {'kind': 'gloves', 'def': 5030,
              'item': 'sporty_gloves', 'mn': 0.06, 'mx': 0.8, 'paints': [{'paint': 10048, 'phase': None, 'kit': 'sporty_blue_pink'}]}, 500.0, star=True)
AGENT = tile('Bloody Darryl The Strapped | The Professionals', 'Bloody Darryl The Strapped | The Professionals',
             'Bloody Darryl The Strapped | The Professionals', {'kind': 'agent', 'id': 'customplayer_tm_professional_varf5'}, 7.0)
PATCH = tile('Patch | Crazy Banana', 'Patch | Crazy Banana', 'Patch | Crazy Banana', {'kind': 'patch', 'id': 4550}, 1.5)
PARTS = {'gun': [AWP, AK], 'knife': [KNIFE], 'gloves': [GLOVES], 'agent': [AGENT], 'patch': [PATCH], 'sticker': [], 'charm': []}
PRICE = {'items': [{'key': 'AK-47 | Redline', 'name': 'AK-47 | Redline (Field-Tested)', 'price': 15.0, 'label': 'DMarket', 'url': 'https://dm/x',
                    'stale': False}, {'name': 'Patch | Crazy Banana', 'price': None, 'label': None, 'url': None, 'stale': False}],
         'total': 15.0, 'priced': 1, 'count': 2, 'currency': 'GBP'}
RIFLE = 'AK-47 | Redline (Field-Tested)'


def stub():
    p.eval(f"""(() => {{ window.__parts = {json.dumps(PARTS)}; window.__asked = []; window.__echo = [];
      window.__rand = {json.dumps({'status': 'ok', 'gun': AK, 'knife': KNIFE, 'gloves': GLOVES, 'agent': AGENT, 'currency': 'GBP'})};
      if (!window.__hp) {{
        window.__hp = hpFetch;
        addEventListener('message', e => {{ if (e.origin === 'https://3d.chainskins.net' && e.data && e.data.echo) window.__echo.push(e.data.echo); }});
        window.__downloads = [];
        const click = HTMLAnchorElement.prototype.click;
        HTMLAnchorElement.prototype.click = function () {{ if (this.download) {{ window.__downloads.push([this.download, this.href.slice(0, 22)]); return; }} return click.call(this); }};
      }}
      hpFetch = (path, o) => {{
        const u = new URL(path, location.href), q = Object.fromEntries(u.searchParams);
        if (u.pathname.startsWith('/api/combos') || u.pathname.startsWith('/api/3d')) window.__asked.push([u.pathname, q]);
        if (u.pathname === '/api/combos/parts') {{
          const all = window.__parts[q.slot] || [], w = (q.q || '').toLowerCase();
          const items = all.filter(t => !w || t.name.toLowerCase().includes(w));
          return Promise.resolve({{ok: true, data: {{status: 'ok', items, total: items.length, more: false, currency: 'GBP'}}}});
        }}
        if (u.pathname === '/api/combos/random') return Promise.resolve({{ok: true, data: window.__rand}});
        if (u.pathname === '/api/combos/price') return Promise.resolve({{ok: true, data: {json.dumps(PRICE)}}});
        if (u.pathname === '/api/3d') return Promise.resolve({{ok: true, data: {{status: 'ok', ...{json.dumps(AK['v3d'])}}}}});
        return window.__hp(path, o);
      }}; return 1; }})()""")


def echo():
    return p.eval("window.__echo.splice(0)") or []


def frame_q(fid='cbFrame'):
    src = p.eval(f"document.getElementById('{fid}').src") or ''
    u = urllib.parse.urlsplit(src)
    return f'{u.scheme}://{u.netloc}{u.path}', dict(urllib.parse.parse_qsl(u.query))


def pick(name):
    """In the open picker: wait for the tile, then choose it."""
    settle(f"[...document.querySelectorAll('#cbPickGrid .cbp-tile')].some(b => b.querySelector('.cbp-name').textContent.includes({name!r}))")
    p.eval(f"[...document.querySelectorAll('#cbPickGrid .cbp-tile')].find(b => b.querySelector('.cbp-name').textContent.includes({name!r})).click(); 1")
    p.pump(0.3)


def slot_btn(slot, text):
    return p.eval(f"""(() => {{ const s = [...document.querySelectorAll('#cbSlots .cb-slot')].find(x => x.getAttribute('aria-label') === {slot!r});
      const b = s && [...s.querySelectorAll('button')].find(x => x.textContent.includes({text!r})); if (b) b.click(); return !!b; }})()""")


def esc_key():
    for t in ('keyDown', 'keyUp'):
        p.send('Input.dispatchKeyEvent', {'type': t, 'key': 'Escape', 'code': 'Escape', 'windowsVirtualKeyCode': 27})
    p.pump(0.3)


PICK_OPEN = "document.getElementById('cbPick').classList.contains('show')"
try:
    p.goto(BASE + '/', 2)
    p.eval("localStorage.setItem('cs2t_keys_setup_seen', '1'); sessionStorage.setItem('cs2t_fr_closed', '1'); 1")
    p.goto(BASE + '/', 4)
    p.eval("typeof closeKeySetup === 'function' && closeKeySetup(); 1")
    stub()

    print('the page')
    basic = p.eval("[...document.querySelectorAll('#navBasic .tab')].filter(b => b.offsetParent !== null).map(b => b.dataset.tab).join()")
    chk("Combos in the sidebar's Basic, above Settings", basic == 'overview,inventory,pf_portfolio,combos,settings', basic)
    chk('... not on Home', not p.eval("!!document.querySelector('#panel-overview #cbFrame, #panel-overview .cb-wrap')"))
    p.eval("document.querySelector('.tab[data-tab=\"combos\"]').click(); 1")
    chk('it opens', settle("state.tab === 'combos' && document.getElementById('panel-combos').classList.contains('active')"))
    chk('empty: it says what to choose, nothing drawn', settle("/Choose a gun to hold it/.test(document.getElementById('cbMsg').innerText)")
        and p.eval("document.getElementById('cbFrame').src") == 'about:blank')

    print('the picker')
    p.eval("document.querySelector('#cbMsg .k-btn').click(); 1")
    chk('Choose a gun: the picker, its title', settle(PICK_OPEN) and p.eval("document.getElementById('cbPickTitle').textContent") == 'Choose a gun')
    tiles = settle("[...document.querySelectorAll('#cbPickGrid .cbp-tile')].map(b => b.innerText.replace(/\\s+/g, ' ').trim())")
    chk('yours first and marked, each with its price', tiles == ['AWP | Asiimov Yours from £60.00', 'AK-47 | Redline from £15.00'], tiles)
    p.eval("{ const q = document.getElementById('cbPickQ'); q.value = 'redline'; q.dispatchEvent(new Event('input')); } 1")
    chk('by name', settle("document.querySelectorAll('#cbPickGrid .cbp-tile').length === 1")
        and ['/api/combos/parts', 'redline'] in [[a[0], a[1].get('q')] for a in p.eval("window.__asked")])
    pick('AK-47 | Redline')
    chk('chosen: the picker closes', not p.eval(PICK_OPEN))

    print('a gun in your hand')
    settle("document.getElementById('cbFrame').src.startsWith('https://3d.chainskins.net/')")
    url, q = frame_q()
    chk('the viewer: the gun by its numbers, in first person, a float in its lowest exterior, pattern 1',
        url == 'https://3d.chainskins.net/embed' and (q.get('def'), q.get('paint'), q.get('view'), q.get('seed')) == ('7', '282', 'fpv', '1')
        and 0.1 <= float(q['float']) < 0.15 and 'loadout_gloves' not in q and 'loadout_agent' not in q, q)
    chk('... the gun in its slot', 'AK-47 | Redline' in p.eval("document.getElementById('cbSlots').innerText"))
    chk('... drawn', settle("document.getElementById('cbMsg').hidden"))
    echo()

    print('gloves and an agent: told, and kept')
    slot_btn('Gloves', 'Choose gloves')
    pick('Sport Gloves | Vice')
    e = settle("window.__echo.find(m => m.type === 'cs3d:set' && m.options.loadout_gloves) || null")
    chk('gloves told without reloading: item|kit, their float and pattern', e and e['options']['loadout_gloves'] == 'sporty_gloves|sporty_blue_pink'
        and 0.06 <= e['options']['loadout_gloves_float'] < 0.07 and e['options']['loadout_gloves_seed'] == 1, e)
    slot_btn('Agent', 'Choose an agent')
    pick('Bloody Darryl')
    e = settle("window.__echo.find(m => m.type === 'cs3d:set' && m.options.loadout_agent) || null")
    chk("an agent: its arms", e and e['options']['loadout_agent'] == 'customplayer_tm_professional_varf5', e)
    lo = settle(f"""fetch('/pf/api/combos', {{cache: 'no-store'}}).then(r => r.json()).then(j => j.data.loadout)""")
    chk('... both kept in the app', lo and lo['agent']['id'] == 'customplayer_tm_professional_varf5' and lo['gloves']['kit'] == 'sporty_blue_pink', lo)
    echo()

    print('a knife, then on the agent')
    slot_btn('Knife', 'Choose a knife')
    pick('Karambit | Doppler')
    e = settle("window.__echo.find(m => m.type === 'cs3d:load') || null")
    chk('the knife in your hand, its first phase, still wearing them', e and e['target'] == {'def': 507, 'paint': 419}
        and e['options']['view'] == 'fpv' and e['options']['loadout_gloves'] == 'sporty_gloves|sporty_blue_pink', e)
    p.eval("[...document.querySelectorAll('#cbSlots .cb-slot[aria-label=\"Knife\"] select')][0].value = '415'; "
           "document.querySelector('#cbSlots .cb-slot[aria-label=\"Knife\"] select').dispatchEvent(new Event('change')); 1")
    e = settle("(l => l.length && l[l.length - 1].target.paint === 415 ? l[l.length - 1] : null)(window.__echo.filter(m => m.type === 'cs3d:load'))")
    chk('... a phase: Ruby (the last drawing asked)', e and e['target']['paint'] == 415, e)
    echo()
    p.eval("[...document.querySelectorAll('#cbViews button')].find(b => /On the agent/.test(b.textContent)).click(); 1")
    e = settle("window.__echo.find(m => m.type === 'cs3d:load') || null")
    chk('on the agent: the agent, holding the gun, wearing the gloves', e and e['target'] == {'character': 'customplayer_tm_professional_varf5'}
        and e['options']['loadout_weapon'] == 'weapon_ak47|cu_ak47_cobra' and e['options']['loadout_gloves'] == 'sporty_gloves|sporty_blue_pink'
        and 'view' not in e['options'], e)
    p.eval("[...document.querySelectorAll('#cbHold button')].find(b => /knife/.test(b.textContent)).click(); 1")
    e = settle("window.__echo.find(m => m.type === 'cs3d:set' && m.options.loadout_weapon) || null")
    chk('... holding the knife (its Ruby kit)', e and e['options']['loadout_weapon'] == 'weapon_knife_karambit|am_ruby_marbleized', e)
    echo()
    p.eval("cbView('gun'); cbView('agent'); cbHold('knife'); 1")      # the knife chosen while the agent is still drawing
    # three drawings asked (the gun, the agent, the agent again with the knife): the last one answered decides
    e = settle("(m => m.length >= 3 ? m[m.length - 1] : null)(window.__echo.filter(x => x.type === 'cs3d:load'))")
    chk('... chosen while the agent is still drawing: the whole combo sent again, holding the knife (not lost)', e
        and e['target'] == {'character': 'customplayer_tm_professional_varf5'} and e['options']['loadout_weapon'] == 'weapon_knife_karambit|am_ruby_marbleized', e)
    slot_btn('Agent', 'Add a patch')
    pick('Crazy Banana')
    e = settle("window.__echo.find(m => m.type === 'cs3d:set' && 'agent_patches' in m.options) || null")
    chk('a patch on the agent', e and e['options']['agent_patches'] == '4550~1', e)

    print('the price, saving')
    chk("the combo's price: each piece, the total, how many priced", settle("/Total £15.00/.test(document.getElementById('cbPrice').innerText.replace(/\\s+/g, ' '))")
        and '1 of 2 priced' in p.eval("document.getElementById('cbPrice').innerText"), p.eval("document.getElementById('cbPrice').innerText"))
    p.eval("document.getElementById('cbName').value = 'Red Ruby'; [...document.querySelectorAll('#cbSaved button')].find(b => /^\\s*Save\\s*$/.test(b.textContent)).click(); 1")
    chk('saved: in the list, from the app', settle("[...document.querySelectorAll('#cbSaved .cb-list li')].some(li => /Red Ruby/.test(li.innerText))"))
    saved = json.loads(DIRECT.open(BASE + '/pf/api/combos', timeout=30).read())['data']['combos']
    chk('... with every piece, the patch and how it is shown', len(saved) == 1 and saved[0]['gun']['kit'] == 'cu_ak47_cobra'
        and saved[0]['knife']['kit'] == 'am_ruby_marbleized' and saved[0]['agent']['patches'] == [{'n': 'Patch | Crazy Banana', 'id': 4550}]
        and (saved[0]['view'], saved[0]['hold']) == ('agent', 'knife'), saved)
    slot_btn('Gun', 'Remove')
    chk('a piece removed', 'None chosen.' in p.eval("document.querySelector('#cbSlots .cb-slot[aria-label=\"Gun\"]').innerText"))
    p.eval("[...document.querySelectorAll('#cbSaved .cb-list button')].find(b => b.textContent.trim() === 'Open').click(); 1")
    chk('opened again: it is back', settle("'AK-47 | Redline' && /AK-47 \\| Redline/.test(document.querySelector('#cbSlots .cb-slot[aria-label=\"Gun\"]').innerText)"))

    print('screenshot, share link')
    echo()
    p.eval("[...document.querySelectorAll('#cbTools button')].find(b => /Screenshot/.test(b.textContent)).click(); 1")
    chk('a screenshot saved under the combo\'s name', settle("window.__downloads.length === 1") and p.eval("window.__downloads[0]")
        == ['Red Ruby.png', 'data:image/png;base64,'], p.eval("window.__downloads"))
    p.eval("[...document.querySelectorAll('#cbTools button')].find(b => /Share link/.test(b.textContent)).click(); 1")
    chk('a share link shown, to copy or open', settle("(document.getElementById('cbShareUrl') || {}).value === 'https://3d.chainskins.net/share/TESTCODE'")
        and p.eval("document.querySelector('#cbShare a').href") == 'https://3d.chainskins.net/share/TESTCODE')
    p.eval("window.confirm = () => true; [...document.querySelectorAll('#cbSaved .cb-list button')].find(b => /Delete/.test(b.getAttribute('aria-label') || '')).click(); 1")
    chk('deleted (asked first)', settle("!document.querySelector('#cbSaved .cb-list')")
        and json.loads(DIRECT.open(BASE + '/pf/api/combos', timeout=30).read())['data']['combos'] == [])

    print('a random combo')
    p.eval("[...document.querySelectorAll('#panel-combos .k-title button')].find(b => /Random/.test(b.textContent)).click(); 1")
    txt = settle("(t => /AK-47/.test(t) && /Karambit/.test(t) && /Sport Gloves/.test(t) && /Bloody Darryl/.test(t) ? t : '')(document.getElementById('cbSlots').innerText)")
    chk('all four filled', bool(txt))

    print('the 3D window: your agent and gloves, shared')
    p.eval("showTab('overview'); 1")
    chk('leaving the page stops its 3D', settle("document.getElementById('cbFrame').src === 'about:blank'"))
    p.eval(f"v3dOpen({RIFLE!r}, 'hands'); 1")
    settle("document.getElementById('v3dFrame').src.startsWith('https://3d.chainskins.net/')")
    url, q = frame_q('v3dFrame')
    chk('in your hand with your agent and gloves', (q.get('view'), q.get('loadout_agent'), q.get('loadout_gloves'))
        == ('fpv', 'customplayer_tm_professional_varf5', 'sporty_gloves|sporty_blue_pink'), q)
    row = settle("(document.querySelector('#v3dBody .lo-row') || {}).innerText || ''")
    chk('... named in the window, with Look at the gloves and Default hands', 'Agent: Bloody Darryl' in row and 'Gloves: ★ Sport Gloves | Vice' in row
        and 'Look at the gloves' in row and 'Default hands' in row, row)
    p.eval("[...document.querySelectorAll('#v3dBody .lo-btn')][1].click(); 1")
    chk('its picker over the 3D window', settle(PICK_OPEN))
    esc_key()
    chk('Escape closes the picker, not the window', not p.eval(PICK_OPEN) and p.eval("document.getElementById('v3dDialog').classList.contains('show')"))
    p.eval("[...document.querySelectorAll('#v3dBody .lo-row button')].find(b => /Default hands/.test(b.textContent)).click(); 1")
    settle("!new URL(document.getElementById('v3dFrame').src).searchParams.get('loadout_agent')")
    url, q = frame_q('v3dFrame')
    chk('Default hands: drawn again without them, kept', 'loadout_agent' not in q and 'loadout_gloves' not in q
        and json.loads(DIRECT.open(BASE + '/pf/api/combos', timeout=30).read())['data']['loadout'] == {'agent': None, 'gloves': None}, q)
    p.eval("v3dView('orbit'); 1")
    chk('turning it: no hands row (they only show in your hand)', not p.eval("!!document.querySelector('#v3dBody .lo-row')"))
    p.eval("v3dClose(); 1")

    print('390 px')
    p.size(390, 844, mobile=True)
    p.send('Emulation.setEmulatedMedia', {'features': [{'name': 'pointer', 'value': 'coarse'}, {'name': 'hover', 'value': 'none'}]})
    p.pump(0.6)
    p.eval("showTab('combos'); 1")
    settle("document.querySelectorAll('#cbSlots .cb-slot').length === 4")
    p.pump(1)
    chk('nothing sideways', p.eval("document.documentElement.scrollWidth <= document.documentElement.clientWidth"),
        p.eval("[document.documentElement.scrollWidth, document.documentElement.clientWidth]"))
    TARGETS = """[...document.querySelectorAll('#panel-combos button, #panel-combos select, #panel-combos input:not([type=range]), #cbPick button, #cbPick input')]
      .filter(b => b.offsetParent !== null).map(b => [b.className || b.tagName, Math.round(b.getBoundingClientRect().height)]).filter(x => x[1] < 44)"""
    small = p.eval(TARGETS)
    chk('44 px targets on the page', not small, small[:5])
    slot_btn('Knife', 'Change')
    settle("document.querySelectorAll('#cbPickGrid .cbp-tile').length > 0")
    chk('... and in the picker (the whole screen)', not p.eval(TARGETS) and p.eval("document.querySelector('#cbPick .cbp-box').getBoundingClientRect().width") >= 389,
        p.eval(TARGETS)[:5])
    text = p.eval("""[...document.querySelectorAll('#panel-combos *, #cbPick *')].filter(e => e.offsetParent && [...e.childNodes].some(t =>
      t.nodeType === 3 && t.textContent.trim()) && parseFloat(getComputedStyle(e).fontSize) < 13).map(e => e.className || e.tagName)""")
    chk('no text under 13 px', not text, text[:5])
    chk('nothing sideways with the picker open', p.eval("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
    p.eval("cbPickClose(); 1")
    errs = [e for e in p.events if e[0] == 'exception']
    chk('no script errors', not errs, errs[:3])
finally:
    p.close()

print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
