#!/usr/bin/env python3
"""Settings, Marketplaces: every marketplace, which are tracked (1 Nov 2026,
owner: "provide me a feature to select what market places it can be tracked").

In a real browser (headless Chromium, the offline app of the phone check,
tools/check_mobile.py):
  * the list: each marketplace the app can read, ticked = shown and read, with
    what it reads (whole market every 10 min, ...) and its fee box; the new
    ones (Market.CSGO, White.market, LIS-SKINS) there by themselves;
  * one that needs a key (CS.DEALS, ShadowPay) unticked with Add key, which
    opens the keys window where it is listed with where to get the key;
  * Can't be added: CS.MONEY and SkinSwap among them, each with why;
  * unticking one saves it and the server's view agrees;
  * a fee its own pages don't publish shows "—", not "its own";
  * 390 px: nothing sideways, the row's text whole (wrapped), 44 px targets;
    no script errors.

    python -X utf8 tools/test_more_markets_ui.py
"""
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


def settle(expr, sec=30):
    end = time.time() + sec
    while time.time() < end:
        v = p.eval(expr)
        if v and not (isinstance(v, dict) and '__error__' in v):
            return v
        p.pump(0.3)
    return p.eval(expr)


ROWS = """[...document.querySelectorAll('#mkSettings .mk-row')].map(r => ({
  name: r.querySelector('.mk-label').textContent.trim(), tag: r.querySelector('.mk-tag').textContent.trim(),
  on: r.querySelector('input[type=checkbox]').checked, off: r.querySelector('input[type=checkbox]').disabled,
  key: !!r.querySelector('.mk-key'), fee: (r.querySelector('.mk-fee input') || {}).placeholder}))"""
try:
    p.goto(BASE + '/', 2)
    p.eval("localStorage.setItem('cs2t_keys_setup_seen', '1'); sessionStorage.setItem('cs2t_fr_closed', '1'); 1")
    p.goto(BASE + '/', 3)
    chk('the app opens', settle("typeof setShow === 'function' && document.readyState === 'complete'"))
    p.eval("setShow('markets'); 1")
    chk('Settings, Marketplaces lists them', settle("document.querySelectorAll('#mkSettings .mk-row').length >= 8", 40))
    rows = {r['name']: r for r in p.eval(ROWS)}
    chk('Market.CSGO, White.market and LIS-SKINS: there, ticked, whole market every 10 min',
        all(rows.get(n, {}).get('on') and 'whole market every 10 min' in rows[n]['tag']
            for n in ('Market.CSGO', 'White.market', 'LIS-SKINS')), {n: rows.get(n) for n in ('Market.CSGO', 'LIS-SKINS')})
    chk('Steam always on', rows['Steam']['on'] and rows['Steam']['off'])
    chk('CS.DEALS and ShadowPay: need a key, unticked, Add key',
        all(rows.get(n, {}).get('key') and not rows[n]['on'] and rows[n]['off'] and 'needs a key' in rows[n]['tag']
            for n in ('CS.DEALS', 'ShadowPay')), {n: rows.get(n) for n in ('CS.DEALS', 'ShadowPay')})
    chk('a fee its own pages don\'t publish: "—"', rows['Market.CSGO']['fee'] == '—', rows['Market.CSGO']['fee'])
    cannot = p.eval("[...document.querySelectorAll('#mkSettings .mk-cannot li')].map(l => l.textContent)")
    chk('Can\'t be added: CS.MONEY and SkinSwap, each with why', any(c.startswith('CS.MONEY: It publishes no API') for c in cannot)
        and any(c.startswith('SkinSwap: ') for c in cannot) and any(c.startswith('BitSkins: Closed') for c in cannot), cannot[:3])
    chk('... folded until opened', p.eval("!document.querySelector('#mkSettings details').open"))

    print('untick one')
    p.eval("[...document.querySelectorAll('#mkSettings .mk-row')].find(r => r.querySelector('.mk-label').textContent.trim() === 'Market.CSGO')"
           ".querySelector('input').click(); 1")
    got = settle("""(async () => { const r = await fetch('/pf/api/markets', {cache: 'no-store'}); const j = await r.json();
      return !j.data.selected.includes('marketcsgo') && j.data.selected.includes('lisskins'); })()""", 15)
    chk('saved: the server no longer reads Market.CSGO, LIS-SKINS still on', got)
    chk('... the box shows it, its fee box gone', settle("""(() => { const r = [...document.querySelectorAll('#mkSettings .mk-row')]
      .find(r => r.querySelector('.mk-label').textContent.trim() === 'Market.CSGO');
      return r && !r.querySelector('input').checked && !r.querySelector('.mk-fee'); })()"""))
    p.eval("[...document.querySelectorAll('#mkSettings .mk-row')].find(r => r.querySelector('.mk-label').textContent.trim() === 'Market.CSGO')"
           ".querySelector('input').click(); 1")
    settle("""(async () => { const r = await fetch('/pf/api/markets', {cache: 'no-store'}); const j = await r.json();
      return j.data.selected.includes('marketcsgo'); })()""", 15)

    print('Add key')
    p.eval("[...document.querySelectorAll('#mkSettings .mk-row')].find(r => r.querySelector('.mk-label').textContent.trim() === 'CS.DEALS')"
           ".querySelector('.mk-key').click(); 1")
    chk('opens the keys window', settle("document.getElementById('keySetup').classList.contains('open') && "
                                        "document.getElementById('keySetupBody').textContent.includes('CS.DEALS')", 20))
    body = p.eval("document.getElementById('keySetupBody').textContent")
    chk('... CS.DEALS and ShadowPay there, with where to get the key', 'cs.deals: Settings, API' in body
        and 'shadowpay.com: your profile' in body, body[:200])
    p.eval("closeKeySetup(); 1")

    print('390 px')
    p.size(390, 844, mobile=True)
    p.send('Emulation.setEmulatedMedia', {'features': [{'name': 'pointer', 'value': 'coarse'}, {'name': 'hover', 'value': 'none'}]})
    p.pump(0.6)
    p.eval("document.getElementById('mkSettings').scrollIntoView(); 1")
    p.pump(0.5)
    chk('nothing sideways', p.eval("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
    chk('each row\'s text whole (wrapped, not cut)', p.eval(
        "[...document.querySelectorAll('#mkSettings .mk-tag')].every(t => t.scrollWidth <= t.clientWidth + 1)"))
    hs = p.eval("[...document.querySelectorAll('#mkSettings .mk-row, #mkSettings .mk-key, #mkSettings summary')]"
                ".filter(e => e.offsetParent).map(e => Math.round(e.getBoundingClientRect().height))")
    chk('44 px targets', hs and min(hs) >= 44, sorted(hs)[:4])
    small = p.eval("[...document.querySelectorAll('#mkSettings *')].filter(e => e.offsetParent && [...e.childNodes].some(t => "
                   "t.nodeType === 3 && t.textContent.trim()) && parseFloat(getComputedStyle(e).fontSize) < 13).map(e => e.className)")
    chk('no text under 13 px', not small, small[:4])
    chk('no script errors', not [e for e in p.events if e[0] == 'exception'], [e for e in p.events if e[0] == 'exception'][:2])
finally:
    p.close()

print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
