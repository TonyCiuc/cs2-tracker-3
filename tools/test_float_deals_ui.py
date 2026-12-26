#!/usr/bin/env python3
"""Float deals, in the page (1 Nov 2026, owner: "display the float anywhere
possible when the price is reasonable or low for that float specifically").
In a real browser (the offline app of the phone check), the Pi's answers
stubbed (tools/test_float_deals.py checks the server's):
  * Market Search's card: "Float deal -25%" when one is kept for it, with
    where and its float; none: no tag;
  * Floats' rows: "25% under similar floats", the usual price in its title;
  * the item window: the deals kept for that exterior (price, float, pattern,
    where, how much under, In 3D, Open on), when checked; none found: said;
    not checked yet: said, Check in Floats;
  * 390 px: nothing sideways, 44 px targets, no text under 13 px; no script errors.

    python -X utf8 tools/test_float_deals_ui.py
"""
import json
import os
import sys
import time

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

BASE = check_mobile.start_server()
p = cdp.Page(1400, 900)
RED, AWP, M4 = 'AK-47 | Redline (Field-Tested)', 'AWP | Asiimov (Field-Tested)', 'M4A4 | Howl (Field-Tested)'
LINK = 'steam://run/730//+csgo_econ_action_preview%2000180020B70628023093CAA6D8034A0D0899B1A7E03D10011802'
KEPT = {RED: {'at': 0, 'deals': [{'market': 'csfloat', 'label': 'CSFloat', 'float': 0.2, 'gbp': 15.0, 'seed': 661, 'phase': None,
                                  'url': 'https://csfloat.com/item/1', 'inspect': LINK, 'pct': 25, 'usual': 20.0}]},
        AWP: {'at': 0, 'deals': []}}


def settle(expr, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        v = p.eval(expr)
        if v and not (isinstance(v, dict) and '__error__' in v):
            return v
        p.pump(0.2)
    return p.eval(expr)


try:
    p.goto(BASE + '/', 2)
    p.eval("localStorage.setItem('cs2t_keys_setup_seen', '1'); sessionStorage.setItem('cs2t_fr_closed', '1'); 1")
    p.goto(BASE + '/', 3)
    chk('the app opens', settle("typeof imDeals === 'function' && document.readyState === 'complete'"))
    p.eval(f"""(() => {{ const K = {json.dumps(KEPT)}; for (const k in K) K[k].at = Math.round(Date.now() / 1000) - 600;
      window.__hp = hpFetch;
      hpFetch = (path, o) => {{
        const u = new URL(path, location.href);
        if (u.pathname === '/pf/api/float_deals') {{ const n = u.searchParams.get('names');
          return Promise.resolve({{ok: true, data: K[n] ? {{[n]: K[n]}} : {{}}}}); }}
        return window.__hp(path, o);
      }}; }})()""")

    print('the card')
    p.eval(f"""MS.items = [{{name: {RED!r}, type: 'rifle', wear: 'FT', weapon: 'AK-47', skin: 'Redline', rows: [], cheapest: null,
        stattrak: false, souvenir: false, star: false, collection: null, float_deal: {{pct: 25, gbp: 15.0, float: 0.2, label: 'CSFloat'}}}},
      {{name: {AWP!r}, type: 'rifle', wear: 'FT', weapon: 'AWP', skin: 'Asiimov', rows: [], cheapest: null, stattrak: false,
        souvenir: false, star: false, collection: null, float_deal: null}}];
      MS.total = 2; MS.more = false; MS.msg = ''; MS.colls = []; msPaint(); 1""")
    tags = p.eval("[...document.querySelectorAll('#msGrid .ms-card')].map(c => (c.querySelector('.ms-deal') || {}).textContent || '')")
    chk('a deal kept: "Float deal −25%"; none: no tag', tags == ['Float deal −25%', ''], tags)
    chk('... where and its float in its title', 'float 0.2000 on CSFloat is 25% under' in p.eval("document.querySelector('#msGrid .ms-deal').title"))

    print("Floats' rows")
    html = p.eval(f"msFloatsRow({{market: 'csfloat', label: 'CSFloat', float: 0.2, gbp: 15.0, price: 18.75, seed: 661, inspect: null, url: null,"
                  f" deal: {{pct: 25, usual: 20.0, near: 6}}}}, 0)")
    chk('"25% under similar floats", the usual price in its title', 'fl-deal' in html and '25% under similar floats' in html
        and 'nearest floats: £20.00' in html, html[:300])
    chk('... a row without one: no tag', 'fl-deal' not in p.eval("msFloatsRow({market: 'csfloat', label: 'CSFloat', float: 0.3, gbp: 20, price: 25}, 1)"))

    print('the item window')
    p.eval(f"msOpenCard({{name: {RED!r}, type: 'rifle', wear: 'FT', weapon: 'AK-47', skin: 'Redline', star: false, stattrak: false, souvenir: false}}); 1")
    t = settle("(document.getElementById('imDeals') || {}).innerText || ''")
    chk('the deals kept for that exterior, when checked', t.startswith('Float deals checked 10 min ago') or t.startswith('Float deals\nchecked'), t[:80])
    t1 = ' '.join(t.split())
    chk('... price, float, pattern, where, how much under, the usual', '£15.00 float 0.2000 · pattern 661 on CSFloat · 25% under similar floats (usual £20.00)' in t1, t1)
    chk('... In 3D (that copy) and Open on CSFloat', p.eval("!!document.querySelector('#imDeals .v3d-copy')")
        and p.eval("document.querySelector('#imDeals a.k-btn').href") == 'https://csfloat.com/item/1')
    p.eval("closeItemModal(); 1")
    p.eval(f"msOpenCard({{name: {AWP!r}, type: 'rifle', wear: 'FT', weapon: 'AWP', skin: 'Asiimov', star: false, stattrak: false, souvenir: false}}); 1")
    chk('none found: said', settle("((document.getElementById('imDeals') || {}).innerText || '').includes('No listing was 10% or more under')"))
    p.eval("closeItemModal(); 1")
    p.eval(f"msOpenCard({{name: {M4!r}, type: 'rifle', wear: 'FT', weapon: 'M4A4', skin: 'Howl', star: false, stattrak: false, souvenir: false}}); 1")
    chk('not checked yet: said, Check in Floats', settle("((document.getElementById('imDeals') || {}).innerText || '').includes('not checked yet')")
        and 'Check in Floats' in p.eval("document.getElementById('imDeals').innerText"))
    p.eval("closeItemModal(); 1")
    p.eval("const c = document.getElementById('imDeals'); 1")

    print('390 px')
    p.size(390, 844, mobile=True)
    p.send('Emulation.setEmulatedMedia', {'features': [{'name': 'pointer', 'value': 'coarse'}, {'name': 'hover', 'value': 'none'}]})
    p.pump(0.6)
    p.eval(f"msOpenCard({{name: {RED!r}, type: 'rifle', wear: 'FT', weapon: 'AK-47', skin: 'Redline', star: false, stattrak: false, souvenir: false}}); 1")
    settle("!!document.querySelector('#imDeals .v3d-copy')")
    chk('nothing sideways', p.eval("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
    hs = p.eval("[...document.querySelectorAll('#imDeals .k-btn')].map(b => Math.round(b.getBoundingClientRect().height))")
    chk('44 px targets', hs and min(hs) >= 44, hs)
    small = p.eval("""[...document.querySelectorAll('#imDeals *, #msGrid .ms-deal')].filter(e => e.offsetParent && [...e.childNodes].some(t =>
      t.nodeType === 3 && t.textContent.trim()) && parseFloat(getComputedStyle(e).fontSize) < 13).map(e => e.className || e.tagName)""")
    chk('no text under 13 px', not small, small[:4])
    errs = [e for e in p.events if e[0] == 'exception']
    chk('no script errors', not errs, errs[:3])
finally:
    p.close()

print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
