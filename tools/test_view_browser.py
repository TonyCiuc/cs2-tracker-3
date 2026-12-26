#!/usr/bin/env python3
"""Phase V (16 Oct 2026): what you choose to see, in a real browser
(headless Chromium through tools/cdp.py, the seeded offline copy from
tools/check_mobile.py).

  * the Portfolio list: every row has Hide; a hidden item leaves the list
    (both accounts) and waits in a fold with its count, worth and Show again;
  * "Totals include hidden items": on, the big number stays; off, it leaves
    the hidden item out, says so, and the chart says its last day is not the
    big number; Home's portfolio card says so too;
  * the item window hides and shows its item;
  * Customise Home: a card switched off goes (the market card off: the left
    stack takes the row), a card moved up moves, the layout is still there
    after a reload (it is saved on the Pi), Reset puts it back;
  * at 390 px the Customise panel and the Portfolio rows fit; no script errors.

    python -X utf8 tools/test_view_browser.py
"""
import json
import os
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
_argv, sys.argv = sys.argv, [sys.argv[0]]
import cdp  # noqa: E402
import check_mobile as cm  # noqa: E402   (its seeded offline copy; cleans up after itself)
sys.argv = _argv

fails = []
FEVER, AK = 'Fever Case', 'AK-47 | Redline (Field-Tested)'
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


def main():
    if not cdp.available():
        print('  skip: no chromium')
        return
    base = cm.start_server()
    p = cdp.Page(1400, 1000)

    def wait(expr, seconds=20):
        end = time.time() + seconds
        while time.time() < end:
            if p.eval(expr):
                return True
            p.pump(0.25)
        return False

    def api(path, body=None):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers={'Content-Type': 'application/json'})
        return json.load(DIRECT.open(req))['data']

    try:
        p.goto(base + '/', settle=2)
        p.eval("localStorage.setItem('cs2t_keys_setup_seen', '1'); 1")

        print('the Portfolio list')
        p.goto(base + '/pf/', settle=3)
        chk('every row has Hide', wait("document.querySelectorAll('.pu-rw .pu-eye').length > 3"))
        names = "[...document.querySelectorAll('.pu-list .pu-row .pu-nm')].map(e => e.textContent)"
        worth0 = p.eval("document.querySelector('.pu-worth').textContent")
        p.eval(f"document.querySelector('.pu-eye[data-pf-hide={json.dumps(FEVER)}]').click(); 1")
        chk('a hidden item waits in a fold', wait("/1 hidden item/.test((document.querySelector('[data-pf-hidden]') || {}).textContent || '')"))
        chk('and leaves the list', FEVER not in p.eval(names), p.eval(names))
        chk('totals include it by default: the big number stays',
            p.eval("document.querySelector('.pu-worth').textContent") == worth0 and not p.eval("!!document.querySelector('.pu-hidnote')"))
        chk('saved on the Pi', api('/pf/api/view')['hidden_items'] == [FEVER])
        p.eval("document.getElementById('pfTotalsHidden').click(); 1")
        chk('switched off: the big number leaves it out and says so',
            wait("/leaves out 1 hidden item/.test((document.querySelector('.pu-hidnote') || {}).textContent || '')")
            and p.eval("document.querySelector('.pu-worth').textContent") != worth0,
            p.eval("document.querySelector('.pu-cap').textContent"))
        s = api('/pf/api/summary')
        chk('the figures agree', s['hidden']['counted'] is False and s['hidden']['count'] == 1, s['hidden'])
        note = p.eval("(document.querySelector('.pu-note') || {}).textContent || ''")
        chk('the chart says its last day is not the big number', 'includes your hidden items' in note, note)
        p.eval("document.querySelector('[data-pf-hidden]').click(); 1")
        chk('the fold shows it, with Show again', wait("!!document.querySelector('.pu-eye-txt')"))

        print('Home')
        p.goto(base + '/', settle=5)
        chk("Home's card says it leaves the hidden item out",
            wait("/leaves out 1 hidden item/.test((document.querySelector('#pfHome .hm-hidnote') || {}).textContent || '')"))

        print('the item window')
        p.goto(base + '/pf/', settle=3)
        wait("document.querySelectorAll('.pu-row').length > 2")
        p.eval("document.querySelector('.pu-eye-txt') || document.querySelector('[data-pf-hidden]').click(); 1")
        wait("!!document.querySelector('.pu-eye-txt')")
        p.eval("document.querySelector('.pu-eye-txt').click(); 1")
        chk('nothing hidden: the fold and switch go', wait("!document.querySelector('[data-pf-hidden], #pfTotalsHidden')"))
        chk('Show again brings it back', p.eval(f"[...document.querySelectorAll('.pu-list .pu-row .pu-nm')].some(e => e.textContent === {json.dumps(FEVER)})"))
        p.eval(f"[...document.querySelectorAll('.pu-row')].find(r => r.querySelector('.pu-nm').textContent === {json.dumps(AK)}).click(); 1")
        chk('the item window offers Hide', wait("/Hide from the Portfolio list/.test((document.getElementById('chHide') || {}).textContent || '')"))
        p.eval("document.querySelector('#chHide button').click(); 1")
        chk('and hides it', wait("/Show it in the Portfolio list again/.test((document.getElementById('chHide') || {}).textContent || '')")
            and api('/pf/api/view')['hidden_items'] == [AK])
        p.eval("document.querySelector('#chHide button').click(); 1")
        wait("/Hide from the Portfolio list/.test((document.getElementById('chHide') || {}).textContent || '')")
        api('/pf/api/view', {'totals_include_hidden': True})

        print('Customise Home')
        p.goto(base + '/', settle=4)
        p.eval("openHomeCustom(); 1")
        chk('the panel lists every card', wait("document.querySelectorAll('#hmCustom .hmc-row').length === 11"))   # + Snipes, - Needs you (platform step 4), + Market Search, + the moves ticker's own tick (31 Oct)
        p.eval("[...document.querySelectorAll('#hmCustom .hmc-row')].find(r => /CS2 market value/.test(r.textContent)).querySelector('input').click(); 1")
        chk('the market card off: gone, and the stack takes the row',
            wait("document.getElementById('marketValue').classList.contains('hm-off') && document.querySelector('.home-hero').classList.contains('hm-solo')")
            and p.eval("document.getElementById('marketValue').getBoundingClientRect().height") == 0)
        p.eval("hmMove('top', 3, -1); 1")
        order = "[...document.querySelector('.hm-left').children].map(e => e.id)"
        chk('Snipes moved up', wait(f"JSON.stringify({order}) === JSON.stringify(['pfHome','hmAccounts','hmSnipes','hmMovers'])"),
            p.eval(order))
        p.eval("hmMove('rows', 4, -1); 1")                  # Market Search is the first row (23 Oct 2026)
        rows = "[...document.getElementById('hmRows').children].map(e => e.id)"
        chk('Charts moved above Steam Trending',
            wait(f"JSON.stringify({rows}) === JSON.stringify(['hmSearch','digestCard','hmStats','hmCharts','hmTrend'])"), p.eval(rows))
        p.goto(base + '/', settle=4)
        chk('still there after a reload (saved on the Pi)', wait(f"JSON.stringify({order}) === JSON.stringify(['pfHome','hmAccounts','hmSnipes','hmMovers'])")
            and p.eval("document.getElementById('marketValue').classList.contains('hm-off')"))
        p.size(390, 844, 2, True)
        p.pump(1)
        p.eval("openHomeCustom(); 1")
        wait("document.querySelectorAll('#hmCustom .hmc-row').length === 9")
        fit = p.eval("[document.documentElement.scrollWidth, document.getElementById('hmCustom').getBoundingClientRect().right]")
        chk('at 390 px the panel fits', fit[0] <= 390 and fit[1] <= 390, fit)
        p.eval("hmSave({home_reset: true}); 1")
        chk('Reset puts Home back', wait(f"JSON.stringify({order}) === JSON.stringify(['pfHome','hmAccounts','hmMovers','hmSnipes'])")
            and wait("!document.getElementById('marketValue').classList.contains('hm-off')"))
        p.goto(base + '/pf/', settle=3)
        wait("document.querySelectorAll('.pu-rw').length > 2")
        w = p.eval("[document.documentElement.scrollWidth, Math.max(...[...document.querySelectorAll('.pu-eye')].map(e => e.getBoundingClientRect().right))]")
        chk('at 390 px the Portfolio rows and their Hide fit', w[0] <= 390 and w[1] <= 390, w)
        errs = [e for e in p.events if e[0] == 'exception']
        chk('no script errors', not errs, errs[:3])
    finally:
        p.close()


main()
print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
