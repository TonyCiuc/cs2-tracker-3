#!/usr/bin/env python3
"""Market Search on Home (.scratch/market-search/spec.md, owner, 23 Oct 2026).

In a real browser (headless Chromium through tools/cdp.py, the offline app):
  * Home shows Market Search under the top cards: two rows of item cards, each
    with every marketplace's price underneath;
  * words search (Sort says Lowest price either way; Best match only with words), the Filters column
    filters (Knives), a price box keeps its focus while the cards change,
    Clear filters, Show more adds two rows, a card opens the item window, a
    knife's under its ★ name;
  * the item window shows the item's picture; Floats (30 Oct 2026) opens the side
    panel with the picture, the card's exterior range, one line a marketplace
    (offline: no keys, Steam blocked: each says why; Skinport gives no floats),
    and a Filters float range is what it opens on;
  * the float slider (31 Oct): two handles over that range, each float written above
    it (one label when they meet); dragging moves the boxes and narrows the list at
    once, letting go reads the range; typing moves a handle; Filters has one over 0-1
    (a handle at its end is no limit);
  * Check prices now answers (the network is blocked: it says so) and the cards stay;
  * Customise Home ticks it off and on, even when it was off as Home opened;
  * 360 px: two cards across, nothing sideways, 44 px targets, no text under
    13 px, an out-of-date price still says how old it is; no script errors.

    python -X utf8 tools/test_market_search_ui.py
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

TMP = tempfile.mkdtemp(prefix='ms-ui-')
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
CARDS = "document.querySelectorAll('#msGrid .ms-card').length"


def settle(expr, seconds=20):
    """Wait until expr is truthy (the search answers asynchronously)."""
    end = time.time() + seconds
    while time.time() < end:
        v = p.eval(expr)
        if v:
            return v
        p.pump(0.3)
    return p.eval(expr)


def search(words):
    p.eval(f"(() => {{ const q = document.getElementById('msQ'); q.value = {words!r}; "
           "q.dispatchEvent(new Event('input')); })()")
    p.pump(0.6)
    settle("!MS.busy")


p.goto(BASE + '/', 5)
p.eval("localStorage.setItem('cs2t_keys_setup_seen', '1'); sessionStorage.setItem('cs2t_fr_closed', '1'); "
       "typeof frClose === 'function' && frClose(true); 1")

print('on Home')
n = settle(CARDS)
chk('Market Search is on Home with two rows of cards', n and n % 2 == 0 and n >= 8, n)
chk('it sits right under the top cards', p.eval("document.querySelector('#hmRows').firstElementChild.id") == 'hmSearch')
lines = p.eval("[...document.querySelectorAll('#msGrid .ms-card')].map(c => c.querySelectorAll('.ms-prices li').length)")
chk('every card lists its prices underneath, one line per marketplace', lines and min(lines) >= 1, lines)
chk('the count says how many there are', 'of ' in (p.eval("document.getElementById('msCount').textContent") or ''))
chk('nothing typed: Sort says Lowest price', p.eval("document.getElementById('msSort').selectedOptions[0].textContent") == 'Lowest price')
chk('... and the cards are cheapest first', p.eval("(() => { const b = MS.items.map(c => c.cheapest && c.cheapest.price)"
    ".filter(x => x != null); return b.every((x, i) => !i || b[i - 1] <= x); })()"))
chk('... and each card\'s marketplaces cheapest on top', p.eval("MS.items.every(c => c.rows.filter(r => r.price != null)"
    ".every((r, i, a) => !i || a[i - 1].price <= r.price))"))
chk('... Best match is hidden with nothing typed', p.eval("document.querySelector('#msSort option[value=match]').hidden"))

print('searching')
search('redline')
names = p.eval("MS.items.map(c => c.name)")
chk('"redline": only Redlines', names and all('Redline' in x for x in names), names)
first = p.eval("document.querySelector('#msGrid .ms-card .ms-skin').textContent")
chk('the card names the skin', first == 'Redline', first)
chk('words typed: still Lowest price, and Best match can be picked', p.eval("document.getElementById('msSort').selectedOptions[0].textContent") == 'Lowest price'
    and not p.eval("document.querySelector('#msSort option[value=match]').hidden"))
search('zzzz no such item')
chk('nothing found says so', p.eval("!!document.querySelector('#msGrid .k-empty')") and p.eval(CARDS) == 0)
search('')

print('filters')
p.eval("document.getElementById('msFiltersBtn').click(); 1")
chk('Filters opens a column beside the cards', p.eval("!document.getElementById('msFilters').hidden")
    and p.eval("document.getElementById('msBody').classList.contains('ms-with-filters')"))
p.eval("[...document.querySelectorAll('#msFilters .k-chip')].find(b => b.textContent === 'Knives').click(); 1")
p.pump(0.4)
settle("!MS.busy")
types = p.eval("MS.items.map(c => c.type)")
chk('Knives: only knives', types and set(types) == {'knife'}, types)
chk('every knife card carries the star', p.eval("[...document.querySelectorAll('#msGrid .ms-card')].every(c => c.querySelector('.ms-star'))"))
chk('the Filters button counts what is on', p.eval("document.getElementById('msNf').textContent") == ' (1)')
p.eval("(() => { const lo = document.getElementById('msLo'); lo.focus(); lo.value = '1'; lo.dispatchEvent(new Event('input')); })()")
p.pump(0.6)
settle("!MS.busy")
chk('a price box keeps its focus while the cards change', p.eval("document.activeElement && document.activeElement.id") == 'msLo',
    p.eval("document.activeElement && document.activeElement.id"))
p.eval("document.querySelector('#msFilters .ms-reset').click(); 1")
p.pump(0.4)
settle("!MS.busy")
chk('Clear filters: no filter on, not only knives', p.eval("msFilterCount()") == 0
    and set(p.eval("MS.items.map(c => c.type)") or ['knife']) != {'knife'}, p.eval("MS.items.map(c => c.type)"))
p.eval("document.getElementById('msFiltersBtn').click(); 1")

print('show more')
before, rows2 = p.eval(CARDS), p.eval("msPageSize()")       # two rows at this width
p.eval("document.getElementById('msMore').click(); 1")
settle(f"{CARDS} > {before}")
chk('Show more adds two more rows', p.eval(CARDS) == before + rows2, (before, rows2, p.eval(CARDS)))

print('a card')
p.eval("document.querySelector('#msGrid .ms-open').click(); 1")
p.pump(1)
chk('opens the item window', p.eval("document.getElementById('itemModal').classList.contains('open')"))
chk("a knife is asked for under Steam's ★ name", p.eval(
    "imHashName(resolveItem('★ Karambit | Fade (Factory New)'), 0)") == '★ Karambit | Fade (Factory New)',
    p.eval("imHashName(resolveItem('★ Karambit | Fade (Factory New)'), 0)"))
chk("it shows the item's picture", p.eval("!!document.querySelector('#imPic img.im-big')"))
p.eval("closeItemModal && closeItemModal(); document.getElementById('itemModal').classList.remove('open'); 1")

print('Floats')
search('redline')
i = p.eval("MS.items.findIndex(c => c.wear === 'FT' && c.type === 'rifle')")
chk('a Redline FT card has Floats', i is not None and i >= 0 and p.eval(
    f"!!document.querySelectorAll('#msGrid .ms-card')[{i}].querySelector('.ms-fl-btn')"), i)
p.eval(f"document.querySelectorAll('#msGrid .ms-card')[{i}].querySelector('.ms-fl-btn').click(); 1")
chk('it opens the side panel with the picture', p.eval("document.getElementById('invInspect').classList.contains('show')")
    and p.eval("!!document.querySelector('#iiBody .fl-pic img')"))
chk("... on the card's exterior range (Field-Tested 0.15-0.38)",
    p.eval("[document.getElementById('flLo').value, document.getElementById('flHi').value].join()") == '0.15,0.38',
    p.eval("[document.getElementById('flLo').value, document.getElementById('flHi').value].join()"))
FLS = ("(() => { const s = document.getElementById('flSl'); return s && [s.dataset.min, s.dataset.max, s.querySelector('.fls-lo').value,"
       " s.querySelector('.fls-hi').value, s.classList.contains('fls-meet') ? s.querySelector('.fls-both').textContent"
       " : s.querySelector('.fls-blo').textContent + ' ' + s.querySelector('.fls-bhi').textContent].join(); })()")
chk('a float slider over that range (31 Oct), each handle\'s float written above it', p.eval(FLS) == '0.15,0.38,0.15,0.38,0.150 0.380',
    p.eval(FLS))
settle("FL.found && FL.steam && !FL.busy", 90)
summ = p.eval("document.getElementById('flSum').textContent") or ''
chk('one line a marketplace, each saying why it has none here (no keys, Steam blocked)',
    all(m in summ for m in ('CSFloat', 'DMarket', 'Waxpeer', 'Steam', 'Skinport')) and 'key in Settings' in summ
    and 'gives no floats' in summ, summ)
# three listings in range, as if read, then the low handle dragged (not let go yet)
p.eval("FL.found = {status: 'ok', markets: [{id: 'csfloat', label: 'CSFloat', status: 'ok', scanned: 50, ranged: true, count: 3}], looks: {},"
       " listings: [0.16, 0.25, 0.37].map((f, k) => ({market: 'csfloat', label: 'CSFloat', id: 'x' + k, gbp: 20 + k, price: 25 + k,"
       " float: f, url: 'https://csfloat.com/item/x' + k}))}; msFloatsPaint(); 1")
ROWS = "document.querySelectorAll('#flList .fl-row:not([hidden])').length"
chk('(three listings shown)', p.eval(ROWS) == 3, p.eval(ROWS))
MOVE = "(() => {{ const e = document.querySelector('#flSl .fls-{0}'); e.value = {1}; e.dispatchEvent(new Event('{2}', {{bubbles: true}})); }})()"
p.eval(MOVE.format('lo', 0.2, 'input'))
p.pump(0.4)
chk('dragging the low handle: the From box follows, the list narrows at once, nothing read yet',
    p.eval("document.getElementById('flLo').value") == '0.2' and p.eval(ROWS) == 2 and not p.eval("FL.busy")
    and '0.2' in (p.eval("document.querySelector('#flSum .fl-range-now').textContent") or ''),
    [p.eval("document.getElementById('flLo').value"), p.eval(ROWS), p.eval("FL.busy")])
p.eval(MOVE.format('lo', 0.2, 'change'))
chk('let go: that range is read', settle("FL.found && FL.found.markets && FL.found.markets[0].status === 'no_key' && FL.lo === 0.2"
                                         " && !FL.busy", 30), p.eval("[FL.lo, FL.busy, FL.found && FL.found.status]"))
p.eval(MOVE.format('lo', 0.25, 'input'))
p.eval(MOVE.format('hi', 0.252, 'input'))
chk('the handles meet: one label with both floats', p.eval(FLS) == '0.15,0.38,0.25,0.252,0.250 – 0.252', p.eval(FLS))
p.eval(MOVE.format('hi', 0.2, 'input'))
chk('the high handle stops at the low one', p.eval("document.querySelector('#flSl .fls-hi').value") == '0.25',
    p.eval("document.querySelector('#flSl .fls-hi').value"))
p.eval("(() => { for (const [id, v] of [['flHi', '0.35'], ['flLo', '0.3']]) { const e = document.getElementById(id); e.value = v;"
       " e.dispatchEvent(new Event('input')); } })()")
chk('typing a float moves its handle', p.eval(FLS).startswith('0.15,0.38,0.3,0.35'), p.eval(FLS))
p.eval("closeInvInspect(); 1")
p.eval("(() => { if (document.getElementById('msFilters').hidden) msToggleFilters(); const a = document.getElementById('msFlo'),"
       " b = document.getElementById('msFhi'); a.value = '0.15'; a.dispatchEvent(new Event('input'));"
       " b.value = '0.18'; b.dispatchEvent(new Event('input')); })()")
chk('Filters: its float slider follows the boxes', p.eval("[document.querySelector('#msFlSl .fls-lo').value,"
    " document.querySelector('#msFlSl .fls-hi').value].join()") == '0.15,0.18')
chk('a Filters float range shows on the Floats buttons', '0.15–0.18' in (p.eval(
    "document.querySelector('#msGrid .ms-fl-btn').textContent") or ''), p.eval("document.querySelector('#msGrid .ms-fl-btn').textContent"))
p.eval(f"msFloats({i}); 1")
chk('... and Floats opens on it', p.eval("[document.getElementById('flLo').value, document.getElementById('flHi').value].join()") == '0.15,0.18')
p.eval("closeInvInspect(); 1")
p.eval("(() => { const e = document.querySelector('#msFlSl .fls-hi'); e.value = 1; e.dispatchEvent(new Event('input', {bubbles: true})); })()")
chk('Filters: the high handle at 1 is no limit (its box empties)', p.eval("document.getElementById('msFhi').value") == ''
    and 'Floats 0.15–1' in (p.eval("document.querySelector('#msGrid .ms-fl-btn').textContent") or ''),
    [p.eval("document.getElementById('msFhi').value"), p.eval("document.querySelector('#msGrid .ms-fl-btn').textContent")])
p.eval(f"msFloats({i}); 1")
chk('... and Floats then opens from 0.15 to the top of Field-Tested', p.eval(FLS).startswith('0.15,0.38,0.15,0.38'), p.eval(FLS))
p.eval("closeInvInspect(); msReset(); msToggleFilters(); 1")
settle("!MS.busy")
search('')

print('Check prices now (the network is blocked here)')
p.eval("document.getElementById('msCheck').click(); 1")
settle("!document.getElementById('msCheck').disabled && !/Asking/.test(document.getElementById('msNote').textContent)", 60)
note = p.eval("document.getElementById('msNote').textContent")
chk('says who was asked and that Steam reads itself', 'Steam' in (note or ''), note)
chk('the cards are still there', p.eval(CARDS) > 0)

print('Customise Home')
p.eval("openHomeCustom(); 1")
settle("document.querySelector('#hmCustom input[onchange*=hmSearch]')")
chk('Market Search can be ticked off and moved', p.eval("!!document.querySelector('#hmCustom input[onchange*=hmSearch]')")
    and 'Market Search' in p.eval("document.getElementById('hmCustom').textContent"))
p.eval("document.querySelector('#hmCustom input[onchange*=hmSearch]').click(); 1")
settle("document.getElementById('hmSearch').classList.contains('hm-off')")
chk('ticked off: gone from Home', p.eval("document.getElementById('hmSearch').classList.contains('hm-off')"))
p.eval("document.querySelector('#hmCustom input[onchange*=hmSearch]').click(); 1")
settle("!document.getElementById('hmSearch').classList.contains('hm-off')")
chk('ticked on: back', not p.eval("document.getElementById('hmSearch').classList.contains('hm-off')"))
p.eval("document.querySelector('#hmCustom input[onchange*=hmSearch]').click(); 1")
settle("document.getElementById('hmSearch').classList.contains('hm-off')")
p.goto(BASE + '/', 5)                          # Home opens with it off: nothing searched
settle("HM_LAYOUT")
p.eval("openHomeCustom(); 1")
settle("document.querySelector('#hmCustom input[onchange*=hmSearch]')")
p.eval("document.querySelector('#hmCustom input[onchange*=hmSearch]').click(); 1")
n = settle(CARDS)
chk('off as Home opened, then ticked on: its cards come', n and n > 0, n)
p.eval("openHomeCustom(); 1")

print('360 px')
p.size(360, 780, mobile=True)
p.goto(BASE + '/', 5)
n = settle(CARDS)
chk('two cards across, two rows', p.eval("getComputedStyle(document.getElementById('msGrid')).gridTemplateColumns.split(' ').length") == 2
    and n == 4, n)
chk('nothing scrolls sideways', p.eval("document.documentElement.scrollWidth <= document.documentElement.clientWidth"),
    [p.eval("document.documentElement.scrollWidth"), p.eval("document.documentElement.clientWidth")])
p.eval("document.getElementById('msFiltersBtn').click(); 1")
hs = p.eval("[...document.querySelectorAll('#hmSearch button, #hmSearch a, #hmSearch input, #hmSearch select, #hmSearch .k-find')]"
            ".filter(e => e.offsetParent !== null && !(e.tagName === 'INPUT' && e.closest('.k-find')))"
            ".map(e => Math.round(e.getBoundingClientRect().height))")
chk('every button, link and box is 44 px or more (the search box: its whole frame)', hs and min(hs) >= 44, sorted(hs)[:5])
small = p.eval("[...document.querySelectorAll('#hmSearch *')].filter(e => e.offsetParent !== null && e.childNodes.length"
               " && [...e.childNodes].some(t => t.nodeType === 3 && t.textContent.trim())"
               " && parseFloat(getComputedStyle(e).fontSize) < 13).map(e => e.className + ':' + getComputedStyle(e).fontSize)")
chk('no text under 13 px', not small, small[:5])
ages = p.eval("[...document.querySelectorAll('#msGrid .ms-prices li.stale .a')].map(a => a.offsetParent !== null && a.textContent)")
chk('an out-of-date price still says how old it is', ages and all(ages), ages)
p.eval("document.getElementById('msFiltersBtn').click(); 1")
search('redline')
p.eval("msFloats(MS.items.findIndex(c => c.type === 'rifle')); 1")
settle("FL.found && FL.steam", 90)
chk('Floats on a phone: nothing sideways', p.eval("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    and p.eval("(() => { const b = document.getElementById('iiBody'); return b.scrollWidth <= b.clientWidth + 1; })()"))
hs = p.eval("[...document.querySelectorAll('#iiBody button, #iiBody a, #iiBody input')].filter(e => e.offsetParent !== null)"
            ".map(e => Math.round(e.getBoundingClientRect().height))")
chk('... its buttons and boxes are 44 px or more', hs and min(hs) >= 44, sorted(hs or [])[:5])
p.eval("closeInvInspect(); 1")

errs = [e for e in p.events if e[0] == 'exception']
chk('no script errors', not errs, errs[:3])
print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
