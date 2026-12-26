#!/usr/bin/env python3
"""21 Oct 2026 (owner): the marketplace logos on every item and the
one-marketplace item chart, in a real browser (headless Chromium through
tools/cdp.py) against the offline app (tools/serve_offline.py: network
blocked, fake Steam), signed in and read through the fakes, with Skinport and
Waxpeer prices written into its throwaway Portfolio.

  * Portfolio: the big number says "on Skinport" (the primary); each row has
    the logos, the primary first and ringed; tapping Waxpeer on one row shows
    Waxpeer's figures on that row only; tapping it again goes back; the switch
    turns the logos off and on; the hero's logos make Waxpeer the primary in
    two taps, and every figure follows;
  * the item window: ONE marketplace's line (never several), its name, the
    change, high and low; its logos switch it, still one line; a missing day
    is a gap, not a point; the range buttons;
  * Home: the card says which marketplace, its logos show one other one and
    offer "Make it my primary";
  * Inventory: each tile's price carries its marketplace's logo; the inspect
    window has the chart; the price history window has it first;
  * 360 and 390 px: no sideways scroll, 44 px logo buttons; no script errors.

    python -X utf8 tools/test_mkstrip_ui.py [--shots DIR]
"""
import atexit
import glob
import json
import os
import shutil
import socket
import sqlite3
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

TMP = tempfile.mkdtemp(prefix='mkstripui-')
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


def api(path, body=None):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={'Content-Type': 'application/json'}, method='POST' if body is not None else 'GET')
    return json.loads(DIRECT.open(req, timeout=120).read())['data']


print('signed in and read (fakes), prices written')
h = api('/pf/api/steam/qr/start', {})['handle']
for _ in range(20):
    d = api('/pf/api/steam/qr/poll?handle=' + h)
    if d.get('state') == 'done':
        break
    time.sleep(0.5)
r = api('/pf/api/inventory/sync', {})
chk('signed in and the inventory read', d.get('state') == 'done' and all(x['ok'] for x in r['results']), r)
api('/pf/api/markets/selected', {'ids': ['steam', 'skinport', 'waxpeer']})
api('/pf/api/markets/fee', {'id': 'waxpeer', 'pct': 6})
DBF = glob.glob(os.path.join(TMP, 'cs2offline-*', 'portfolio-data', 'portfolio.db'))[0]
DAY, NOW = 86400, int(time.time())
c = sqlite3.connect(DBF, timeout=30)
names = [n for (n,) in c.execute('SELECT DISTINCT market_hash_name FROM holdings')]
with c:
    for i, n in enumerate(names):
        base = 1.0 + i * 0.37
        for k in (20, 19, 18, 12, 11, 10, 6, 3, 2, 1, 0):       # 13-17 and 7-9 days ago: no price (gaps)
            c.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                      "VALUES (?, 'skinport', 'ask', NULL, ?, ?, 'GBP', 5)", (n, NOW - k * DAY - 60, round(base * (1 + k / 50), 2)))
        if i % 3:                                                # Waxpeer prices two items in three
            for k in (6, 2, 0):
                c.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                          "VALUES (?, 'waxpeer', 'ask', NULL, ?, ?, 'GBP', 5)", (n, NOW - k * DAY - 60, round(base * 1.1, 2)))
    c.execute("UPDATE holdings SET buy_price=0.9, buy_currency='GBP', cost_known=quantity WHERE buy_price IS NULL")
STACK = c.execute("SELECT h.id, COUNT(*) FROM holdings h JOIN holding_assets a ON a.holding_id=h.id AND a.present=1 "
                  "GROUP BY h.id HAVING COUNT(*) >= 2 AND h.quantity >= 2 ORDER BY COUNT(*) DESC").fetchone()
c.close()
api('/pf/api/markets/primary', {'id': 'skinport'})
chk(f'{len(names)} items priced on Skinport, two in three on Waxpeer', len(names) >= 3, len(names))

p = cdp.Page(1400, 1000)
atexit.register(p.close)


def wait(expr, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        if p.eval(expr) is True:
            return True
        p.pump(0.25)
    return False


SHOTS = sys.argv[sys.argv.index('--shots') + 1] if '--shots' in sys.argv else None
if SHOTS:
    os.makedirs(SHOTS, exist_ok=True)


def shot(name):
    if SHOTS:
        p.screenshot(os.path.join(SHOTS, name + '.png'))


def theme(t):
    p.eval(f"document.documentElement.setAttribute('data-theme', '{t}'); 1")


print('Portfolio')
p.goto(BASE + '/pf/#portfolio', 4)
chk('the big number says it is on Skinport', wait("/on Skinport/.test((document.querySelector('.pu-cap') || {}).innerText || '')"),
    p.eval("(document.querySelector('.pu-cap') || {}).innerText"))
chk('each row has the logos, the primary first and ringed', wait("document.querySelectorAll('.pu-mk .mks').length >= 3", 60)
    and p.eval("[...document.querySelectorAll('.pu-mk .mks')].every(m => m.querySelector('.mks-b').classList.contains('pri') && m.querySelector('.mks-b').dataset.mks === 'skinport')")
    and p.eval("!!document.querySelector('.pu-mk img.mk-logo[src*=\"logos/skinport.png\"]')"))
row = p.eval("(() => { const b = document.querySelector('.pu-mk .mks-b[data-mks=\"waxpeer\"]:not(.none)'); return b ? b.dataset.mksKey : null; })()")
p.eval(f"document.querySelector('.pu-mk[data-hid=\"{row}\"] .mks-b[data-mks=\"waxpeer\"]').click(); 1")
chk("tapping Waxpeer on one row shows Waxpeer's figures on that row only",
    wait(f"/Waxpeer/.test((document.querySelector('.pu-mk[data-hid=\"{row}\"] .mk-row-line') || {{}}).innerText || '')", 5)
    and p.eval("document.querySelectorAll('.pu-mk .mk-row-line').length === 1"),
    p.eval(f"(document.querySelector('.pu-mk[data-hid=\"{row}\"]') || {{}}).innerText"))
shot('pf-row-1400')
p.eval(f"document.querySelector('.pu-mk[data-hid=\"{row}\"] .mks-b[data-mks=\"waxpeer\"]').click(); 1")
chk('tapping it again goes back to the primary', wait("document.querySelectorAll('.pu-mk .mk-row-line').length === 0", 5))
chk('an item Waxpeer has no price for: its logo is dimmed', p.eval("!!document.querySelector('.pu-mk .mks-b.none[data-mks=\"waxpeer\"]')"))
p.eval("document.getElementById('pfMkOn').click(); 1")
chk('the switch turns the logos off', wait("!document.querySelector('.pu-mk')", 5))
p.eval("document.getElementById('pfMkOn').click(); 1")
chk('... and on again', wait("document.querySelectorAll('.pu-mk .mks').length >= 3", 30))

print('a stack: what one copy is worth, its identical copies as one row (21 Oct 2026)')
chk('the fake inventory has a stack', STACK is not None, STACK)
p.eval("(document.querySelector('[data-pf-small]') || {click() {}}).click(); 1")
chk("a stack's row says what one copy is worth, and paid each",
    wait(f"/each/.test((document.querySelector('.pu-row[data-pf-detail=\"{STACK[0]}\"] .pu-each') || {{}}).innerText || '')", 15),
    p.eval(f"(document.querySelector('.pu-row[data-pf-detail=\"{STACK[0]}\"]') || {{}}).innerText"))
p.eval(f"document.querySelector('.pu-row[data-pf-detail=\"{STACK[0]}\"]').click(); 1")
chk('its identical copies are ONE row, with the count', wait("!!document.querySelector('#chCopies .pf-cp-grp')", 30)
    and p.eval(f"/{STACK[1]} ×/.test(document.querySelector('#chCopies .pf-cp-grp').innerText)"),
    p.eval("(document.getElementById('chCopies') || {}).innerText"))
p.eval("document.querySelector('#chCopies .pf-cp-grp [data-cp-edit]').click(); 1")
wait("!!document.querySelector('#chCopies .pf-cp-grp [data-cp-input]')", 5)
p.eval("document.querySelector('#chCopies .pf-cp-grp [data-cp-input]').value = '0.40'; document.querySelector('#chCopies .pf-cp-grp [data-cp-save]').click(); 1")
wait("/0\\.40/.test((document.querySelector('#chCopies .pf-cp-grp') || {}).innerText || '')", 30)
got = api(f'/pf/api/holding/copies?id={STACK[0]}')
chk('"Change all": every copy in the row gets the cost, in one change',
    sum(1 for x in got['copies'] if x['counted'] and x['cost'] == 0.4) == STACK[1], [x['cost'] for x in got['copies']])
PAID = f"{0.4 * STACK[1]:.2f}"
wait(f"/Paid\\s*£{PAID}/.test((document.getElementById('chTop') || document.body).innerText)", 30)
wait("!/reading/.test((document.getElementById('chTop') || document.body).innerText)", 30)
worth = float((p.eval("(document.querySelector('#chTop .ph-worth') || {}).innerText") or '0').strip('£'))
want = f"+£{worth - 0.4 * STACK[1]:.2f}"
wait(f"(document.getElementById('chTop') || document.body).innerText.includes({json.dumps(want)})", 30)
top = p.eval("(document.getElementById('chTop') || {}).innerText") or ''
chk("... and the window follows: Paid, Profit and the chart's paid line",
    f'£{PAID}' in top and want in top
    and wait("/You paid £0\\.40/.test((document.querySelector('#chH .mkc-hl') || {}).innerText || '')", 30),
    [top, p.eval("(document.querySelector('#chH .mkc-hl') || {}).innerText")])
p.eval("document.getElementById('chCopies').scrollIntoView(); 1")
shot('copies-group-1400')
p.eval("document.querySelector('[data-ch-close]').click(); 1")

print("the chart's logos: a look at another marketplace, never a question")
wait("!!document.querySelector('#pfChartMk .mks-b[data-mks=\"waxpeer\"]')", 30)
p.eval("document.querySelector('#pfChartMk .mks-b[data-mks=\"waxpeer\"]').click(); 1")
chk("tapping Waxpeer shows the line and the worth on Waxpeer",
    wait("/On Waxpeer now/.test((document.getElementById('pfChartMk') || {}).innerText || '')", 30)
    and wait("/on Waxpeer/.test((document.querySelector('#pfTable th:last-child') || {}).textContent || '')", 10),
    [p.eval("(document.getElementById('pfChartMk') || {}).innerText"), p.eval("(document.getElementById('pfChart') || {}).innerText"),
     p.eval("(document.querySelector('#pfTable th:last-child') || {}).textContent")])
chk('... without asking to make it primary, the big number still on Skinport',
    not p.eval("!!document.querySelector('[data-pf-mkset]')") and p.eval("/on Skinport/.test(document.querySelector('.pu-cap').innerText)")
    and api('/pf/api/marketplaces')['primary'] == 'skinport')
shot('chart-waxpeer-1400')
p.eval("document.querySelector('#pfChartMk .mks-b[data-mks=\"skinport\"]').click(); 1")
chk('tapping the primary goes back', wait("/On Skinport now/.test(document.getElementById('pfChartMk').innerText)", 10))

print('the item window')
p.eval("document.querySelector('.pu-row[data-pf-detail]').click(); 1")
chk('ONE line, on Skinport, with the change, high and low', wait("!!document.querySelector('#chH .mkc-svg')", 30)
    and p.eval("document.querySelectorAll('#chH .mkc-line').length === 1")
    and p.eval("/Skinport/.test(document.querySelector('#chH .mkc-mk').innerText) && /High/.test(document.querySelector('#chH .mkc-hl').innerText) && /Low/.test(document.querySelector('#chH .mkc-hl').innerText)"),
    p.eval("(document.querySelector('#chH .mkc-head') || {}).innerText"))
p.eval("[...document.querySelectorAll('#chH [data-mkc-range]')].find(b => b.dataset.mkcRange === '30d').click(); 1")
wait("document.querySelector('#chH [data-mkc-range=\"30d\"]').getAttribute('aria-pressed') === 'true'", 15)
chk('what you paid each: a dashed line, and said', p.eval("!!document.querySelector('#chH .mkc-paid')")
    and 'You paid' in (p.eval("document.querySelector('#chH .mkc-hl').innerText") or ''))
chk('a missing day is a gap (a dotted bridge), not a point', wait("(document.querySelector('#chH .mkc-bridge') || {getAttribute: () => ''}).getAttribute('d').length > 0", 15))
p.eval("document.querySelector('#chH').mkcShow(0); 1")
tip = p.eval("document.querySelector('#chH .mkc-tip').innerText") or ''
chk('a day reads its price and after-fees figure', 'after fees' in tip, tip)
theme('dark')
shot('item-dark-1400')
theme('light')
shot('item-light-1400')
p.eval("document.querySelector('#chH .mkc-ctl .mks-b[data-mks=\"waxpeer\"]').click(); 1")
chk('its Waxpeer logo switches it: still ONE line, now Waxpeer',
    wait("/Waxpeer/.test((document.querySelector('#chH .mkc-mk') || {}).innerText || '')", 15)
    and p.eval("document.querySelectorAll('#chH .mkc-line').length <= 1"))
p.eval("document.querySelector('#chH [data-mkc-range=\"7d\"]').click(); 1")
chk('the range buttons', wait("document.querySelector('#chH [data-mkc-range=\"7d\"]').getAttribute('aria-pressed') === 'true'", 15))
p.eval("document.querySelector('[data-ch-close]').click(); 1")

print('the primary, from the hero')
p.eval("document.querySelector('#pfMkHero .mks-b[data-mks=\"waxpeer\"]').click(); 1")
chk('tapping Waxpeer in the hero asks first', wait("!!document.querySelector('[data-pf-mkset=\"waxpeer\"]')", 5))
p.eval("document.querySelector('[data-pf-mkset=\"waxpeer\"]').click(); 1")
chk('"Make Waxpeer primary": every figure follows', wait("/on Waxpeer/.test((document.querySelector('.pu-cap') || {}).innerText || '')", 30)
    and api('/pf/api/marketplaces')['primary'] == 'waxpeer')
api('/pf/api/markets/primary', {'id': 'skinport'})

print('Home')
p.goto(BASE + '/', 4)
p.eval("typeof closeKeySetup === 'function' && closeKeySetup(); typeof showTab === 'function' && showTab('overview'); 1")
chk('the card says which marketplace, with its logos', wait("/on Skinport/.test((document.getElementById('pfHome') || {}).innerText || '')"
                                                            " && document.querySelectorAll('#hmMk .mks-b').length >= 2", 60))
p.eval("document.querySelector('#hmMk .mks-b[data-mks=\"waxpeer\"]').click(); 1")
chk('a logo shows the card on that one marketplace, and offers to make it primary',
    wait("/Waxpeer/.test(document.getElementById('hmMk').innerText) && !!document.querySelector('#hmMk [data-hm-mkask]')", 60),
    p.eval("document.getElementById('hmMk').innerText"))
shot('home-1400')

chk('Changes is now called Historic Purchases', p.eval("document.querySelector('[data-tab=\"pf_changes\"]').innerText.trim()") == 'Historic Purchases')

print('Inventory')
api('/pf/api/markets/primary', {'id': 'waxpeer'})      # the offline tracker has no Skinport cash-out prices
p.goto(BASE + '/', 4)
p.eval("typeof closeKeySetup === 'function' && closeKeySetup(); showTab('inventory'); 1")
chk('one small column per marketplace, the primary first, Best of all last',
    # the columns are drawn first and filled in as the answers come (a check right after 3 appear raced them)
    wait("document.querySelectorAll('#invCashout .co-col').length >= 3"
         " && document.querySelector('#invCashout .co-col').dataset.coMk === 'waxpeer' && /Primary/.test(document.querySelector('#invCashout .co-col').innerText)"
         " && !!document.querySelector('#invCashout .co-col[data-co-mk=\"steam\"]') && document.querySelector('#invCashout .co-col:last-child').classList.contains('best')", 60),
    p.eval("[...document.querySelectorAll('#invCashout .co-col')].map(c => c.innerText.replace(/\\s+/g, ' '))"))
shot('inv-columns-1400')
api('/pf/api/markets/primary', {'id': 'skinport'})
chk("each tile's price carries its marketplace's logo", wait("document.querySelectorAll('.ig-tag.pr img.mk-logo').length >= 1", 60))
p.eval("document.querySelector('.ig-t').click(); 1")
chk('the inspect window has the chart', wait("!!document.querySelector('#iiChart .mkc')", 30))
p.eval("closeInvInspect(); 1")
p.eval(f"openHistory({json.dumps(names[0])}); 1")
chk('the price history window has it first', wait("!!document.querySelector('#hpMk .mkc')", 30))
p.eval("closeHistory(); 1")

print('phone width')
for w in (360, 390):
    p.size(w, 800, 2, True)
    p.goto(BASE + '/pf/#portfolio', 4)
    wait("document.querySelectorAll('.pu-mk .mks').length >= 3", 60)
    wide = p.eval("document.documentElement.scrollWidth - document.documentElement.clientWidth")
    small = p.eval("[...document.querySelectorAll('.mks-b, .mkc-rng button')].filter(b => b.offsetParent && b.getBoundingClientRect().height < 44).length")
    p.eval("document.querySelector('.pu-row[data-pf-detail]').click(); 1")
    wait("!!document.querySelector('#chH .mkc-svg')", 30)
    wide2 = p.eval("document.querySelector('#chH').scrollWidth - document.querySelector('#chH').clientWidth")
    small2 = p.eval("[...document.querySelectorAll('#chH .mks-b, #chH .mkc-rng button')].filter(b => b.offsetParent && b.getBoundingClientRect().height < 44).length")
    chk(f'{w} px: no sideways scroll, 44 px logo and range buttons', wide == 0 and wide2 <= 0 and not small and not small2,
        (wide, wide2, small, small2))
    if w == 390:
        shot('item-390')
    if w == 360:
        p.goto(BASE + '/', 4)
        p.eval("typeof closeKeySetup === 'function' && closeKeySetup(); showTab('inventory'); 1")
        wait("document.querySelectorAll('#invCashout .co-col').length >= 3", 60)
        colw = p.eval("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        chk('360 px: the marketplace columns fit', colw <= 0, colw)
        shot('inv-columns-360')
p.size(1400, 1000)

errs = [e for e in p.events if e[0] in ('exception', 'console.error')]
chk('no script errors', not errs, errs[:3])
print()
print('FAILED: ' + ', '.join(fails) if fails else 'all ok')
sys.exit(1 if fails else 0)
