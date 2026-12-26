#!/usr/bin/env python3
"""Home's moves ticker (31 Oct 2026, owner: "an alert, similar like on the news,
constantly rotating with all my skins which have the highest highs, and the
most lowest lows in the last 24 hours, where it shows the full portfolio
value ... if i take the portfolio tracker down, that thing also down ... The
alert needs to be yellow, displaying numbers in green, if they are overly
positive, and in red if they are negative, showing positive with + and
amount of percentage went up and down").

In a real browser (headless Chromium, the offline app with the phone check's
made-up Portfolio, tools/check_mobile.py):
  * a yellow band across the top of the Portfolio card: your portfolio's worth
    and its change, then the rises (green, ▲ +£ (+%)) and the falls (red,
    ▼ −£ (−%)), each item opening its price history;
  * "24 h" when it compares with yesterday's prices, else the day it does;
  * it moves on its own all the time (31 Oct, owner: "moves to the left all
    the time, but slowly so it's readable, but there is a button to 1x - 2x.
    Very small button for it"): on under the mouse, under "reduce motion",
    and a short row repeats to fill the band; only Pause or a finger stops
    it; copies (hidden from screen readers, not tabbable) make it seamless;
  * the speed: slow at 1×, twice that at 2×, a small chip that says which,
    kept in this browser;
  * Customise Home: its own tick under "Your portfolio" (saved on the Pi);
    the Portfolio card ticked off takes it away too;
  * 390 px: nothing sideways, 44 px targets, no text under 13 px; no script errors.

    python -X utf8 tools/test_ticker_ui.py
"""
import os
import sys
import time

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

BASE = check_mobile.start_server()
p = cdp.Page(1400, 900)


def settle(expr, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        v = p.eval(expr)
        if v:
            return v
        p.pump(0.3)
    return p.eval(expr)


def open_home():
    p.goto(BASE + '/', 2)
    p.eval("localStorage.setItem('cs2t_keys_setup_seen', '1'); sessionStorage.setItem('cs2t_fr_closed', '1'); 1")
    p.goto(BASE + '/', 3)
    return settle("!document.getElementById('hmTicker').hidden && TK.laid", 60)


SL = "document.querySelector('#hmTicker .hm-tk-view').scrollLeft"


def moved(seconds):
    """How far it moved in that time (px), across the loop's wrap."""
    a = p.eval(SL)
    p.pump(seconds)
    return (p.eval(SL) - a) % p.eval("TK.run")


try:
    print('the band')
    p.goto(BASE + '/', 1)
    p.eval("localStorage.removeItem('cs2t_tk_speed'); 1")
    chk('Home shows the ticker', open_home())
    chk('across the top of the Portfolio card', p.eval("document.getElementById('pfHome').firstElementChild.id") == 'hmTicker')
    chk('yellow', p.eval("getComputedStyle(document.getElementById('hmTicker')).backgroundColor") == 'rgb(255, 214, 10)',
        p.eval("getComputedStyle(document.getElementById('hmTicker')).backgroundColor"))
    run = p.eval("document.querySelector('#hmTicker .hm-tk-run').innerText.replace(/\\s+/g, ' ')") or ''
    worth = p.eval("hmMoney(TK.s.worth, TK.s.currency)")
    chk('first your portfolio, its worth and its change', run.startswith(f'Your portfolio {worth} '), run[:80])
    ups = p.eval("[...document.querySelectorAll('#hmTicker .hm-tk-run:not(.hm-tk-copy) .hm-tk-i:not(.hm-tk-tot) .hm-tk-v')].map(e => e.textContent)")
    chk('then the rises, each ▲ +£ (+%)', ups and len(ups) == len(p.eval("TK.s.day.up"))
        and all(v.startswith('▲ +£') and '(+' in v and v.endswith('%)') for v in ups), ups)
    chk('... in green', p.eval("getComputedStyle(document.querySelector('#hmTicker .hm-tk-v.pos')).color") == 'rgb(0, 92, 38)')
    chk('"Rising" heads them', 'Rising' in p.eval("document.querySelector('#hmTicker .hm-tk-run').textContent"))
    label = p.eval("document.querySelector('#hmTicker .hm-tk-k').textContent")
    want = '24 h' if p.eval("TK.s.day.from_day === TK.s.day.change.compare_day") else 'Since ' + p.eval("hmDay(TK.s.day.from_day).slice(4)")
    chk('the label: "24 h", or the day it compares with when there is no price yesterday', label == want, (label, want))

    p.eval("window.__oh = openHistory; openHistory = n => { window.__ohName = n; }; "
           "document.querySelector('#hmTicker .hm-tk-run .hm-tk-i:not(.hm-tk-tot)').click(); openHistory = window.__oh; 1")
    chk('an item opens its price history', p.eval("window.__ohName") == p.eval("TK.s.day.up[0].market_hash_name"),
        p.eval("window.__ohName"))

    print('falls, and "24 h" (a summary with both, drawn the same way)')
    p.eval("""hmTkPaint({...TK.s, worth: 1000, day: {from_day: '2026-10-30', change: {amount: -12.5, pct: -1.2, compare_day: '2026-10-30'},
      up: [{market_hash_name: 'Fever Case', name: 'Fever Case', quantity: 3, worth: 2.1, amount: 0.3, pct: 16.7}],
      down: [{market_hash_name: 'AK-47 | Redline (Field-Tested)', name: 'AK-47 | Redline (Field-Tested)', quantity: 1, worth: 20, amount: -2.5, pct: -11.1}]}}); 1""")
    run = p.eval("document.querySelector('#hmTicker .hm-tk-run').innerText.replace(/\\s+/g, ' ')") or ''
    chk('the total falls in red with −, then Rising, then Falling',
        p.eval("document.querySelector('#hmTicker .hm-tk-tot .hm-tk-v').className").endswith('neg')
        and '▼ −£12.50 (−1.2%)' in run and run.index('RISING') < run.index('FALLING'), run)
    chk('a fall: ▼ −£ (−%) in red', '▼ −£2.50 (−11.1%)' in run
        and p.eval("getComputedStyle(document.querySelector('#hmTicker .hm-tk-v.neg')).color") == 'rgb(158, 11, 16)')
    chk('a holding of several says how many', 'Fever Case ×3' in run, run)
    chk('"24 h" when it compares with yesterday', p.eval("document.querySelector('#hmTicker .hm-tk-k').textContent") == '24 h')
    print('a short row (no item moved) still moves: copies fill the band')
    p.eval("""hmTkPaint({...TK.s, worth: 1000, day: {from_day: '2026-10-30', change: {amount: 4, pct: 0.4, compare_day: '2026-10-30'},
      up: [], down: []}}); 1""")
    settle("TK.run")
    chk('No item moved', 'No item moved' in p.eval("document.querySelector('#hmTicker .hm-tk-run').textContent"))
    FILL = ("(() => { const v = document.querySelector('#hmTicker .hm-tk-view');"
            " return [v.firstElementChild.scrollWidth >= v.clientWidth + TK.run, document.querySelectorAll('#hmTicker .hm-tk-copy').length,"
            " v.clientWidth, TK.run]; })()")
    chk('copies at least fill the band', p.eval(FILL)[0], p.eval(FILL))
    p.eval("document.getElementById('hmTicker').style.width = '1300px'; hmTkLayout(); 1")
    got = p.eval(FILL)
    chk('... a band over twice the row: three copies', got[0] and got[1] == 3 and got[2] > 2 * got[3], got)
    p.eval("document.getElementById('hmTicker').style.width = ''; hmTkLayout(); 1")
    p.eval("TK.paused = false; TK.hold = 0; 1")
    chk('... and it moves', moved(1.0) > 10)
    p.eval("TK.sig = ''; renderPfHome(); 1")
    settle("TK.s && TK.s.worth !== 1000 && TK.run")

    print('it moves')
    p.eval("TK.paused = false; TK.hold = 0; 1")
    p.send('Input.dispatchMouseEvent', {'type': 'mouseMoved', 'x': 5, 'y': 880})
    a = p.eval(SL)
    p.pump(1.2)
    b = p.eval(SL)
    chk('on its own', b != a, (a, b))
    chk('seamless: a second copy, hidden from screen readers and not tabbable', p.eval(
        "(() => { const c = document.querySelector('#hmTicker .hm-tk-copy'); return !!c && c.getAttribute('aria-hidden') === 'true'"
        " && [...c.querySelectorAll('button')].every(b => b.tabIndex === -1); })()") and p.eval("TK.run") > 0)
    r = p.eval("(() => { const e = document.querySelector('#hmTicker .hm-tk-view').getBoundingClientRect(); return [e.left + e.width / 2, e.top + e.height / 2]; })()")
    p.send('Input.dispatchMouseEvent', {'type': 'mouseMoved', 'x': r[0], 'y': r[1]})
    p.pump(0.3)
    chk('keeps moving with the mouse over it', moved(1.0) > 10)
    p.send('Input.dispatchMouseEvent', {'type': 'mouseMoved', 'x': 5, 'y': 880})

    print('its speed')
    SP = "document.querySelector('#hmTicker .hm-tk-sp')"
    chk('a small chip beside Pause says 1×', p.eval(f"{SP}.textContent") == '1×'
        and p.eval(f"{SP}.previousElementSibling.classList.contains('hm-tk-pause')")
        and p.eval(f"{SP}.getAttribute('aria-label')") == 'Speed 1×' and p.eval(f"{SP}.getAttribute('aria-pressed')") == 'false',
        p.eval(f"{SP}.outerHTML"))
    w = p.eval(f"(() => {{ const r = {SP}.firstElementChild.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; }})()")
    chk('... very small: the chip itself under 30 × 22 px', w[0] < 30 and w[1] < 22, w)
    one = moved(2.0)
    chk('1×: slow, about 30 px a second', 35 <= one <= 75, one)
    p.eval(f"{SP}.click(); 1")
    chk('pressed: 2×, filled', p.eval(f"{SP}.textContent") == '2×' and p.eval(f"{SP}.getAttribute('aria-pressed')") == 'true'
        and p.eval(f"getComputedStyle({SP}.firstElementChild).backgroundColor") == 'rgb(26, 20, 0)')
    two = moved(2.0)
    chk('2×: twice as fast', 1.5 <= two / max(one, 1) <= 2.5, (one, two))
    open_home()
    chk('2× kept in this browser after a reload', p.eval(f"{SP}.textContent") == '2×' and p.eval("TK.speed") == 2)
    p.eval(f"{SP}.click(); 1")
    chk('pressed again: back to 1×', p.eval(f"{SP}.textContent") == '1×' and p.eval("localStorage.getItem('cs2t_tk_speed')") == '1')
    p.eval("document.querySelector('#hmTicker .hm-tk-pause').click(); 1")
    a = p.eval(SL)
    p.pump(1.0)
    chk('Pause stops it, and says so', p.eval(SL) == a and p.eval(
        "document.querySelector('#hmTicker .hm-tk-pause').getAttribute('aria-pressed')") == 'true')
    p.eval("document.querySelector('#hmTicker .hm-tk-pause').click(); document.activeElement.blur(); 1")
    a = p.eval(SL)
    p.pump(1.0)
    chk('Play: on it goes', p.eval(SL) != a)
    p.eval(f"(() => {{ const v = document.querySelector('#hmTicker .hm-tk-view'); v.scrollLeft = TK.run + 40; }})()")
    p.pump(0.3)
    chk('scrolled by hand past the end: back to the same place in the first copy',
        0 <= p.eval(SL) < p.eval("TK.run") and p.eval("TK.hold") > p.eval("Date.now()"), (p.eval(SL), p.eval("TK.run")))

    print('Customise Home')
    p.eval("openHomeCustom(); 1")
    TICK = "document.querySelector('#hmCustom input[onchange*=hmTicker]')"
    chk('its own tick, under "Your portfolio"', settle(f"!!{TICK}") and 'Moves ticker' in p.eval(
        f"{TICK}.closest('li').previousElementSibling.textContent + {TICK}.closest('li').textContent"))
    p.eval(f"{TICK}.click(); 1")
    chk('ticked off: the band goes, the card stays', settle("document.getElementById('hmTicker').hidden")
        and not p.eval("document.getElementById('pfHome').classList.contains('hm-off')"))
    open_home()
    p.pump(2)
    chk('still off after a reload (saved on the Pi)', p.eval("document.getElementById('hmTicker').hidden")
        and p.eval("HM_LAYOUT.off.includes('hmTicker')"))
    p.eval("openHomeCustom(); 1")
    settle(f"!!{TICK}")
    p.eval(f"{TICK}.click(); 1")
    chk('ticked on: back', settle("!document.getElementById('hmTicker').hidden && TK.laid"))
    p.eval("document.querySelector('#hmCustom input[onchange*=\"hmToggle(\\'pfHome\\'\"]').click(); 1")
    chk('the Portfolio card ticked off takes it away too', settle("document.getElementById('pfHome').classList.contains('hm-off')")
        and not p.eval("document.getElementById('pfHome').offsetParent") and p.eval(f"{TICK}.disabled"))
    p.eval("document.querySelector('#hmCustom input[onchange*=\"hmToggle(\\'pfHome\\'\"]').click(); 1")
    settle("!document.getElementById('pfHome').classList.contains('hm-off')")
    p.eval("openHomeCustom(); 1")

    print('reduce motion')
    p.send('Emulation.setEmulatedMedia', {'features': [{'name': 'prefers-reduced-motion', 'value': 'reduce'}]})
    open_home()
    p.eval("TK.paused = false; TK.hold = 0; 1")
    chk('it still moves (owner: "all the time"), with Pause and the speed there to stop or slow it',
        moved(1.2) > 10 and not p.eval("document.querySelector('#hmTicker .hm-tk-pause').hidden")
        and not p.eval("document.querySelector('#hmTicker .hm-tk-sp').hidden"))
    p.send('Emulation.setEmulatedMedia', {'features': []})

    print('390 px')
    p.size(390, 844, mobile=True)
    p.send('Emulation.setEmulatedMedia', {'features': [{'name': 'hover', 'value': 'none'}, {'name': 'pointer', 'value': 'coarse'}]})
    open_home()
    chk('it moves on a phone too', p.eval("document.getElementById('hmTicker').classList.contains('hm-tk-moving')"))
    chk('nothing scrolls sideways', p.eval("document.documentElement.scrollWidth <= window.innerWidth"))
    hs = p.eval("[...document.querySelectorAll('#hmTicker button')].filter(b => b.offsetParent).map(b => Math.round(b.getBoundingClientRect().height))")
    chk('Pause, the speed and each item are 44 px tall', hs and min(hs) >= 44, sorted(hs or [])[:3])
    ws = p.eval("['.hm-tk-pause', '.hm-tk-sp'].map(c => Math.round(document.querySelector('#hmTicker ' + c).getBoundingClientRect().width))")
    chk('... and 44 px wide for a finger', ws and min(ws) >= 44, ws)
    small = p.eval("[...document.querySelectorAll('#hmTicker *')].filter(e => [...e.childNodes].some(t => t.nodeType === 3 && t.textContent.trim())"
                   " && parseFloat(getComputedStyle(e).fontSize) < 13).map(e => e.className)")
    chk('no text under 13 px', not small, small[:3])
    p.eval("(() => { const v = document.querySelector('#hmTicker .hm-tk-view'); v.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true})); })()")
    a = p.eval(SL)
    p.pump(1.0)
    chk('a finger on it stops it', p.eval(SL) == a)
    p.eval("document.dispatchEvent(new PointerEvent('pointerup')); 1")

    errs = [e for e in p.events if e[0] == 'exception']
    chk('no script errors', not errs, errs[:3])
finally:
    p.close()
print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
