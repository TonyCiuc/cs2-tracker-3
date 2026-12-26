#!/usr/bin/env python3
"""22 Oct 2026 (owner): UI redesign 2, step 5 -- the market pages on the
shared parts (.scratch/ui-redesign-2/plan.md).

In a real browser (headless Chromium through tools/cdp.py, the offline app):
  * Compare, Most Traded, Movers, Signals, Price Gaps, Unboxing Value and
    Snipes each open with the shared title bar (page name, its actions), a
    filter bar, number cards (Compare: none until you search) and one list;
    none of the old parts (page-head, vol-controls, vol-summary, the two
    Movers cards, stat cards) is left on them;
  * Movers: Gainers | Losers are tabs over one table, each with its count;
  * Price Gaps: Real cash, Steam credit only, Every marketplace, Underpriced
    on Skinport and Check the data are tabs over one table; until you pick
    one, it opens on the first list with something to act on (Movers too);
  * Snipes: number cards, the check-every setting in the filter bar, and
    All | Good buys now | Paused tabs over the list;
  * a row opens the item panel (price history), which carries the Steam
    Market and CSFloat links a row click used to open; Escape closes it;
  * the period and view switches are the shared segmented switch, and
    say which one is on;
  * 360 px: nothing scrolls sideways on any of them; no script errors.

Movers starts from Steam's trending list, which the offline app cannot
fetch, so the test hands the page a small made-up list and history (one
item rising, one falling) through its own api() call.

    python -X utf8 tools/test_page_kit_market.py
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

TMP = tempfile.mkdtemp(prefix='kitmarket-')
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

p = cdp.Page(1400, 1000)
atexit.register(p.close)


def wait(expr, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        if p.eval(expr) is True:
            return True
        p.pump(0.25)
    return False


# Movers' made-up trending list and history: one item up ~20%, one down ~20%,
# each with a little daily wobble, 12 days back
FAKE = """(() => {
  const now = Date.now() / 1000, day = 86400;
  const series = (from, to) => Array.from({length: 12}, (_, i) => ({ ts: now - (11 - i) * day,
    median: from + (to - from) * i / 11 + (i % 2 ? 0.01 : -0.01), price: from, currency: 'GBP' }));
  const H = { 'Kilowatt Case': series(1.00, 1.20), 'Revolution Case': series(2.00, 1.60), 'Fracture Case': series(0.50, 0.50) };
  const TOP = Object.keys(H).map((n, i) => ({ name: n, hashName: n, sellPrice: 1 + i, sellCount: 100 - i }));
  const real = window.api;
  window.api = async function(url, ...rest) {
    if (url.startsWith('/api/steam/top')) return TOP;
    if (url.startsWith('/api/history/db')) {
      const n = decodeURIComponent((url.match(/name=([^&]+)/) || [])[1] || '');
      if (H[n]) return H[n];
    }
    return real(url, ...rest);
  };
  return true;
})()"""

PAGES = [('compare', 'Compare'), ('volume', 'Most Traded'), ('gl', 'Movers'), ('pulse', 'Signals'),
         ('arb', 'Price Gaps'), ('roi', 'Unboxing Value'), ('snipes', 'Snipes')]
OLD = '.page-head, .vol-controls, .vol-summary, .gl-grid, .stat-card, .price-search-area'

p.goto(BASE + '/', 3)
p.eval("sessionStorage.setItem('cs2t_fr_closed', '1'); localStorage.setItem('cs2t_keys_setup_seen', '1'); 1")
p.goto(BASE + '/', 5)
p.eval("typeof frClose === 'function' && frClose(true); 1")
p.eval(FAKE)

print('every market page: title bar, filter bar, number cards, one list')
for tab, title in PAGES:
    p.eval(f"showTab('{tab}'); 1")
    P = f"document.getElementById('panel-{tab}')"
    wait(f"{P}.classList.contains('active')", 10)
    if tab == 'snipes':
        wait(f"!!{P}.querySelector('.k-cards')", 20)
    chk(f'{title}: the title bar names it', p.eval(f"({P}.querySelector(':scope > header.k-title h1') || {{}}).textContent") == title,
        p.eval(f"({P}.querySelector('h1') || {{}}).textContent"))
    chk(f'{title}: a filter bar', p.eval(f"!!{P}.querySelector('.k-filters')"))
    if tab == 'volume':          # a listings snapshot (no recorded sales, as offline) has no period figures
        chk(f'{title}: the number cards\' place', p.eval("!!document.querySelector('#volSummary.k-cards')"))
    elif tab != 'compare':
        chk(f'{title}: number cards', wait(f"{P}.querySelectorAll('.k-cards .k-card').length >= 3", 30),
            p.eval(f"{P}.querySelectorAll('.k-card').length"))
    chk(f'{title}: no old parts left', p.eval(f"{P}.querySelectorAll('{OLD}').length") == 0,
        p.eval(f"[...{P}.querySelectorAll('{OLD}')].map(e => e.className)"))
    if tab not in ('compare', 'snipes'):
        chk(f'{title}: one list', p.eval(f"{P}.querySelectorAll('.k-list').length") == 1,
            p.eval(f"{P}.querySelectorAll('.k-list').length"))

print('Movers: Gainers | Losers over one table')
p.eval("showTab('gl'); 1")
chk('two tabs, Gainers on', p.eval("[...document.querySelectorAll('#panel-gl .k-tab')].map(b => b.getAttribute('aria-selected')).join()") == 'true,false')
p.eval("document.querySelectorAll('#glToggle button')[1].click(); 1")      # 7 days: the made-up history is 12
chk('the period switch says which is on', wait("[...document.querySelectorAll('#glToggle button')].map(b => b.getAttribute('aria-pressed')).join() === 'false,true,false'", 5))
chk('the rising item is listed under Gainers', wait("/Kilowatt Case/.test(document.getElementById('glList').innerText)", 30),
    p.eval("document.getElementById('glList').innerText.slice(0, 200)"))
chk('... and each tab counts its list', p.eval("document.getElementById('glCountUp').textContent") == '1'
    and p.eval("document.getElementById('glCountDown').textContent") == '1',
    (p.eval("document.getElementById('glCountUp').textContent"), p.eval("document.getElementById('glCountDown').textContent")))
p.eval("document.querySelector('#panel-gl .k-tab[data-gl=down]').click(); 1")
chk('Losers shows the falling one instead, in the same table',
    p.eval("/Revolution Case/.test(document.getElementById('glList').innerText) && !/Kilowatt Case/.test(document.getElementById('glList').innerText)")
    and p.eval("document.querySelectorAll('#glList table').length") == 1)
chk('... marked as the tab that is on', p.eval("document.querySelector('#panel-gl .k-tab[data-gl=down]').getAttribute('aria-selected')") == 'true')

print('a row opens the item panel')
p.eval("document.querySelector('#glList tr[data-k-open]').click(); 1")
chk('the item panel opens on that item', wait("document.getElementById('hpOverlay').classList.contains('show')"
                                               " && document.getElementById('hpTitle').textContent === 'Revolution Case'", 10))
links = p.eval("[...document.querySelectorAll('#hpLinks a')].map(a => a.textContent.trim() + ' ' + a.href)")
chk('... with the Steam Market and CSFloat links a row used to open',
    len(links or []) == 2 and 'steamcommunity.com/market/listings/730/Revolution%20Case' in links[0] and 'csfloat.com' in links[1], links)
p.eval("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); 1")
chk('Escape closes it', wait("!document.getElementById('hpOverlay').classList.contains('show')", 5))

print('Price Gaps: five lists as tabs')
p.eval("showTab('arb'); 1")
NAMES = ['Real cash', 'Steam credit only', 'Every marketplace', 'Underpriced on Skinport', 'Check the data']
chk('five tabs', wait("document.querySelectorAll('#arbTabs .k-tab').length === 5", 10)
    and [x.split(' ')[0] for x in p.eval("[...document.querySelectorAll('#arbTabs .k-tab')].map(b => b.textContent.trim())")]
    == [n.split(' ')[0] for n in NAMES], p.eval("[...document.querySelectorAll('#arbTabs .k-tab')].map(b => b.textContent.trim())"))
chk('every list answers, each tab with its count', wait("document.querySelectorAll('#arbTabs .k-tab .k-n').length === 5", 60),
    p.eval("[...document.querySelectorAll('#arbTabs .k-tab')].map(b => b.textContent.trim())"))
counts = {b: int(n) for b, n in p.eval("[...document.querySelectorAll('#arbTabs .k-tab')].map(b => [b.dataset.arb, b.querySelector('.k-n').textContent])")}
first = next((k for k in ('cash', 'credit', 'all', 'under') if counts[k]), 'cash')
chk('until you pick one, it opens on the first list that has something to act on',
    p.eval("document.querySelector('#arbTabs .k-tab[aria-selected=true]').dataset.arb") == first, (counts, first))
seen = []
for k in ('credit', 'all', 'under', 'suspect', 'cash'):
    p.eval(f"document.querySelector('#arbTabs .k-tab[data-arb={k}]').click(); 1")
    wait("!document.querySelector('#arbResults .loading')", 30)
    seen.append((p.eval("document.querySelector('#arbTabs .k-tab[aria-selected=true]').dataset.arb"),
                 p.eval("document.getElementById('arbResults').innerText.slice(0, 60)")))
chk('each tab shows its own list in the one table', [a for a, _ in seen] == ['credit', 'all', 'under', 'suspect', 'cash']
    and len({b for _, b in seen}) == 5, seen)

print('Signals, Unboxing Value, Snipes, Compare')
p.eval("showTab('pulse'); 1")
chk('Signals: what the scan rests on, in four cards', wait("document.querySelectorAll('#pulseCards .k-card').length === 4", 30)
    and 'Items tracked' in p.eval("document.getElementById('pulseCards').innerText"),
    p.eval("document.getElementById('pulseCards').innerText"))
p.eval("showTab('roi'); 1")
p.eval("setRoiView('grid'); 1")
chk('Unboxing Value: the view switch says which is on',
    p.eval("[...document.querySelectorAll('.roi-view button')].map(b => b.getAttribute('aria-pressed')).join()") == 'false,true,false')
p.eval("setRoiView('table'); 1")
p.eval("showTab('snipes'); 1")
chk('Snipes: Add a Snipe is the title bar\'s action', p.eval("/Add a Snipe/.test(document.querySelector('#panel-snipes > header.k-title .k-btn').textContent)"))
chk('... the check-every setting sits in the filter bar', wait("!!document.querySelector('#snBody .k-filters select')", 10))
p.eval("showTab('compare'); { const i = document.getElementById('compareSearch'); i.value = 'kilowatt case'; doCompareSearch(); } 1")
chk('Compare: a search shows each match in the list box', wait("document.querySelectorAll('#compareResults .k-list.cmp-card').length >= 1", 30),
    p.eval("document.getElementById('compareResults').innerText.slice(0, 200)"))

print('360 px')
p.size(360, 800, 2, True)
wide = []
for tab, title in PAGES:
    p.eval(f"showTab('{tab}'); 1")
    p.pump(1.5)
    w = p.eval("document.documentElement.scrollWidth - document.documentElement.clientWidth")
    if w:
        wide.append((title, w))
chk('nothing scrolls sideways on any of them', not wide, wide)
p.size(1400, 1000)

errs = [e for e in p.events if e[0] in ('exception', 'console.error')]
chk('no script errors', not errs, errs[:3])
print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
