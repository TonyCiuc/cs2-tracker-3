#!/usr/bin/env python3
"""Price moves on the page (5 Nov 2026; 22 Nov 2026: the Moves tab redesigned, js/moves-list.js,
css/moves-list.css; Home's card js/moves.js, css/moves.css), on a copy of real data in the offline app
(tools/serve_offline.py: network blocked, the data copied first), headless Chromium:

  * the Portfolio's Moves tab: every item you hold as a Market-Search card, 24 at a time and Show more;
    First seen (the default) / 24 h / 7 days / 30 days; All / Rising / Falling with their counts; the
    search box, Sort, Filters (a type chip narrows the cards, its chip above them, Clear all); each card
    its price, its move and first seen; the span, direction, sort and filters kept on reload (not the words);
  * a mouse over a card shows the bigger graph; it goes when the mouse leaves; a click opens its chart;
  * Home's Biggest moves card (switched on in the COPY's layout): the first 5 of each and "See all ...
    moves", which opens the Moves tab;
  * at 360 px: no sideways scroll, no text under 13 px, touch targets 44 px (the filters open too);
  * no script errors.

    python -X utf8 tools/test_moves_ui.py [--data <folder>] [--shots <dir>]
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


def arg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


DATA = arg('--data', os.path.expanduser('~/cs2tracker-ops/live-copy'))
SHOTS = arg('--shots')
if not cdp.available():
    print('  skip: no chromium')
    sys.exit(0)
if not os.path.isfile(os.path.join(DATA, 'portfolio', 'portfolio.db')):
    print(f'  skip: no data copy in {DATA}')
    sys.exit(0)
fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


TMP = tempfile.mkdtemp(prefix='moves-ui-', dir='/var/tmp' if os.path.isdir('/var/tmp') else None)   # the copy is GBs
atexit.register(shutil.rmtree, TMP, True)
with socket.socket() as s:
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
block = 'http://127.0.0.1:9'
log = open(os.path.join(TMP, 'server.log'), 'w')
proc = subprocess.Popen([sys.executable, '-X', 'utf8', '-B', os.path.join(ROOT, 'tools', 'serve_offline.py')], cwd=ROOT,
                        env=dict(os.environ, OFFLINE_PORT=str(port), OFFLINE_PF_DATA=DATA, TMPDIR=TMP,
                                 OFFLINE_SECRETS_DIR=os.path.join(TMP, 'secrets'), HTTP_PROXY=block, HTTPS_PROXY=block,
                                 http_proxy=block, https_proxy=block),
                        stdout=log, stderr=subprocess.STDOUT)
atexit.register(lambda: (proc.terminate(), proc.wait(10)))
BASE = f'http://127.0.0.1:{port}'
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))
for _ in range(3600):          # 13 Dec 2026: the copy of a 3.4 GB database takes over 5 minutes on the Pi
    try:
        DIRECT.open(BASE + '/api/status', timeout=2).read()
        break
    except Exception:
        if proc.poll() is not None:
            break
        time.sleep(0.5)
else:
    sys.exit('FAIL: the offline copy did not start')
# the first read after a start is the app's cold one: done here, not timed by a page
t = time.time()
first = json.loads(DIRECT.open(BASE + '/pf/api/price_moves', timeout=600).read())['data']
print(f'  (first /pf/api/price_moves after the start: {time.time() - t:.1f} s; '
      f'{first["up"]["total"]} rising, {first["down"]["total"]} falling on {first["market"]})')
t = time.time()
ml = json.loads(DIRECT.open(BASE + '/pf/api/moves_list?read=0', timeout=600).read())['data']
print(f'  (first /pf/api/moves_list: {time.time() - t:.1f} s; {ml["held"]} items, {ml["counts"]})')
# Home's card is off in the owner's layout: switched on in THIS COPY only
home = json.loads(DIRECT.open(BASE + '/pf/api/view', timeout=30).read())['data']['home']
home['off'] = [x for x in home['off'] if x != 'hmMovers']
req = urllib.request.Request(BASE + '/pf/api/view', data=json.dumps({'home': home}).encode(),
                             headers={'Content-Type': 'application/json'}, method='POST')
DIRECT.open(req, timeout=30).read()


class P(cdp.Page):
    def __init__(self, *a, **k):
        self.errors = []
        super().__init__(*a, **k)
        self.send('Runtime.enable')

    def _event(self, m):
        if m.get('method') == 'Runtime.exceptionThrown':
            d = m['params']['exceptionDetails']
            self.errors.append((d.get('exception') or {}).get('description') or d.get('text'))
        return super()._event(m)

    def wait(self, expr, s=30):
        end = time.time() + s
        while time.time() < end:
            v = self.eval(expr)
            if v and not (isinstance(v, dict) and '__error__' in v):
                return v
            self.pump(0.25)
        return None

    def mouse(self, x, y):
        self.send('Input.dispatchMouseEvent', {'type': 'mouseMoved', 'x': x, 'y': y, 'pointerType': 'mouse'})
        self.pump(0.3)


LOOKS = r'''(() => {
  const d = document, small = [], tiny = [];
  d.querySelectorAll('.pm *').forEach(e => {
    if (!e.offsetParent || !e.childNodes.length) return;
    const own = [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
    if (own && parseFloat(getComputedStyle(e).fontSize) < 13) small.push(e.className + ':' + e.textContent.trim().slice(0, 20));
  });
  d.querySelectorAll('.pm button').forEach(b => {
    if (!b.offsetParent) return;
    const r = b.getBoundingClientRect();
    if (r.height < 44 || r.width < 44) tiny.push(b.className + ' ' + Math.round(r.width) + 'x' + Math.round(r.height));
  });
  return {sideways: d.documentElement.scrollWidth > d.documentElement.clientWidth + 1, small, tiny: tiny.slice(0, 5)};
})()'''

LOOKS_MVL = r'''(() => {
  const d = document, small = [], tiny = [];
  d.querySelectorAll('.mvl *').forEach(e => {
    if (!e.offsetParent || !e.childNodes.length) return;
    const own = [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
    if (own && parseFloat(getComputedStyle(e).fontSize) < 13) small.push(e.className + ':' + e.textContent.trim().slice(0, 20));
  });
  d.querySelectorAll('.mvl button, .mvl input:not(.k-find input), .mvl select, .mvl label.k-find').forEach(b => {   // the search box: its frame
    if (!b.offsetParent) return;
    const r = b.getBoundingClientRect();
    if (r.height < 44) tiny.push((b.className || b.tagName) + ' ' + Math.round(r.width) + 'x' + Math.round(r.height));
  });
  return {sideways: d.documentElement.scrollWidth > d.documentElement.clientWidth + 1, small, tiny: tiny.slice(0, 5)};
})()'''
MV = "document.querySelector('.pf-moves').mvl"

page = P(1400, 1000)
try:
    # ── the Portfolio's Moves tab ──────────────────────────────────────
    page.goto(BASE + '/pf/#portfolio', settle=2)
    page.eval("localStorage.removeItem('mvl.state')")
    chk('the Portfolio has a Moves tab', page.wait("!!document.querySelector('[data-pf-view=moves]')", 600))   # the layout change above: worked out again
    page.eval("document.querySelector('.pf-views [data-pf-view=moves]').click()")
    n = page.wait("document.querySelectorAll('.pf-moves .mvl-card').length", 120)
    tabs = page.eval("[...document.querySelectorAll('.pf-views .k-tab')].map(t => [t.textContent, t.getAttribute('aria-selected'), "
                     "getComputedStyle(t).color, getComputedStyle(t).opacity])")
    sel = [t for t in tabs or [] if t[1] == 'true']
    chk('the Moves tab is the selected one, drawn as a selected tab (not faded)',
        len(sel) == 1 and sel[0][0] == 'Moves' and sel[0][3] == '1' and sel[0][2] != next(t[2] for t in tabs if t[1] != 'true'), tabs)
    d = page.wait(MV + " && " + MV + ".data", 120) or {}
    chk('every item you hold as a card: 24, then Show more', n == min(24, d.get('total', -1)) and d.get('total') == d.get('held'),
        (n, d.get('total'), d.get('held')))
    chk('First seen is the default span', page.eval("document.querySelector('.pf-moves [data-mvl-span=first]').getAttribute('aria-pressed')") == 'true'
        and d.get('span') == 'first')
    dirs = page.eval("[...document.querySelectorAll('.pf-moves [data-mvl-dir]')].map(b => b.textContent.trim())")
    chk('All / Rising / Falling with their counts', len(dirs) == 3 and dirs[0].startswith('All') and any(ch.isdigit() for ch in dirs[1]), dirs)
    card = page.eval("(c => c && c.textContent.replace(/\\s+/g, ' '))(document.querySelector('.pf-moves .mvl-card'))") or ''
    chk('a card: its price on a marketplace, its move, copies and worth, first seen',
        ' on ' in card and '×' in card and 'worth' in card and 'First seen' in card and '→' in card, card[:200])
    chk('the biggest move in money first', (lambda a: a == sorted(a, reverse=True))(
        [abs((i['move'] or {}).get('amount') or 0) for i in page.eval(MV + ".items") if i['move'] and i['move']['amount']]))
    page.eval("document.querySelector('.pf-moves [data-mvl=more]').click()")
    chk('Show more: 24 more', page.wait("document.querySelectorAll('.pf-moves .mvl-card').length > 24", 60))
    # Rising
    page.eval("document.querySelector('.pf-moves [data-mvl-dir=up]').click()")
    page.wait(MV + ".data.dir === 'up' && !" + MV + ".busy", 60)
    ups = page.eval(MV + ".items.map(i => i.move && i.move.amount)")
    chk('Rising: only items that rose', ups and all(a and a > 0 for a in ups), (ups or [])[:5])
    page.eval("document.querySelector('.pf-moves [data-mvl-dir=all]').click()")
    page.wait(MV + ".data.dir === 'all' && !" + MV + ".busy", 60)
    # the words
    page.eval("(i => { i.value = 'case'; i.dispatchEvent(new Event('input', {bubbles: true})); })(document.querySelector('.pf-moves [data-mvl=q]'))")
    page.wait(MV + ".data && " + MV + ".items.every(i => /case/i.test(i.name)) && !" + MV + ".busy", 60)
    words = page.eval(MV + ".items.map(i => i.name)")
    chk('the search box: only your items with those words', words and all('case' in w.lower() for w in words), (words or [])[:4])
    page.eval("(i => { i.value = ''; i.dispatchEvent(new Event('input', {bubbles: true})); })(document.querySelector('.pf-moves [data-mvl=q]'))")
    page.wait(MV + ".items.length >= 24 && !" + MV + ".busy", 60)
    # Filters: a type
    page.eval("document.querySelector('.pf-moves [data-mvl=filters]').click()")
    chk('Filters opens the column', page.wait("!document.querySelector('.pf-moves .mvl-filters').hidden && "
                                             "document.querySelectorAll('.pf-moves .mvl-filters [data-mvl-set]').length", 10))
    typ = page.eval("(b => { b.click(); return b.dataset.v; })(document.querySelector('.pf-moves [data-mvl-set=types]'))")
    page.wait(MV + ".data && " + MV + ".items.every(i => i.type === '" + str(typ) + "') && !" + MV + ".busy", 60)
    types = page.eval(MV + ".items.map(i => i.type)")
    chk(f'a type chip: only that type ({typ})', types and set(types) == {typ}, set(types or []))
    chk('its chip above the cards, and Clear all', page.eval("document.querySelectorAll('.pf-moves .mvl-active [data-mvl-off]').length") == 1
        and page.eval("!!document.querySelector('.pf-moves .mvl-active [data-mvl=clear]')"))
    # sort by %, 7 days; kept on reload
    page.eval("(s => { s.value = 'pct'; s.dispatchEvent(new Event('change', {bubbles: true})); })(document.querySelector('.pf-moves [data-mvl=sort]'))")
    page.eval("document.querySelector('.pf-moves [data-mvl-span=\"7d\"]').click()")
    chk('7 days read', page.wait(MV + ".data.span === '7d' && " + MV + ".data.sort === 'pct' && !" + MV + ".busy", 120))
    pcts = [abs(i['move']['pct']) for i in page.eval(MV + ".items") if i['move'] and i['move']['amount']]
    chk('by %: biggest % first', pcts == sorted(pcts, reverse=True), pcts[:6])
    page.goto(BASE + '/pf/#portfolio', settle=2)
    page.wait("!!document.querySelector('[data-pf-view=moves]')", 120)
    page.eval("document.querySelector('.pf-views [data-pf-view=moves]').click()")
    page.wait("document.querySelectorAll('.pf-moves .mvl-card').length", 120)
    kept = page.eval(MV + " && {span: " + MV + ".span, sort: " + MV + ".sort, types: [..." + MV + ".f.types], q: " + MV + ".q}")
    chk('the span, sort and filters kept on this device (not the words)', kept and kept['span'] == '7d' and kept['sort'] == 'pct'
        and kept['types'] == [typ] and kept['q'] == '', kept)
    page.eval("document.querySelector('.pf-moves .mvl-active [data-mvl=clear]').click()")
    page.eval("document.querySelector('.pf-moves [data-mvl-span=first]').click()")
    page.eval("(s => { s.value = 'money'; s.dispatchEvent(new Event('change', {bubbles: true})); })(document.querySelector('.pf-moves [data-mvl=sort]'))")
    page.wait(MV + ".data.span === 'first' && " + MV + ".data.sort === 'money' && !" + MV + ".busy && !" + MV + ".data.items.some(() => false)", 60)
    # the hover graph, then a click
    page.eval("document.querySelector('.pf-moves .mvl-open').scrollIntoView({block: 'center'})")
    page.pump(0.5)
    box = page.eval("(r => ({x: r.left + r.width / 2, y: r.top + r.height / 2}))(document.querySelector('.pf-moves .mvl-open').getBoundingClientRect())")
    page.mouse(box['x'], box['y'])
    pop = page.eval("(p => p && !p.hidden && {text: p.textContent, svg: !!p.querySelector('svg.pm-g-big'), "
                    "r: p.getBoundingClientRect().toJSON()})(document.querySelector('.pm-pop'))")
    chk('a mouse over a card: the bigger graph', pop and pop['svg'] and 'Price' in pop['text'], (pop or {}).get('text', '')[:160])
    chk('the pop-up is inside the window', pop and pop['r']['left'] >= 0 and pop['r']['right'] <= 1400
        and pop['r']['top'] >= 0 and pop['r']['bottom'] <= 1000, (pop or {}).get('r'))
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        page.screenshot(os.path.join(SHOTS, 'moves-portfolio-hover.png'))
    page.mouse(5, 5)
    chk('it goes when the mouse leaves', page.eval("document.querySelector('.pm-pop').hidden") is True)
    page.eval("document.querySelector('.pf-moves .mvl-open').click()")
    chk("a click opens the item's chart", page.wait("(m => m && !m.hidden)(document.getElementById('chModal'))", 30))
    page.eval("(b => b && b.click())(document.querySelector('#chModal [data-ch-close]'))")

    # ── Home's card ─────────────────────────────────────────────────────
    page.goto(BASE + '/', settle=3)
    n = page.wait("document.querySelectorAll('#hmMovers .pm-row').length", 120)
    cols = page.eval("[...document.querySelectorAll('#hmMovers .pm-col')].map(c => c.querySelectorAll('.pm-row').length)")
    if first['up']['total'] + first['down']['total']:
        chk("Home's Biggest moves: the first 5 of each", n and all(c <= 5 for c in cols), cols)
    else:
        print("  (Home's Biggest moves: nothing moved in 24 h on this copy (its prices are older): rows not checked)")
    chk('and "See all ... moves"', 'See all' in (page.eval("(document.querySelector('#hmMovers .pm-all') || {}).textContent || ''")))
    if SHOTS:
        page.eval("document.getElementById('hmMovers').scrollIntoView({block: 'start'})")
        page.pump(0.5)
        page.screenshot(os.path.join(SHOTS, 'moves-home.png'))
    page.eval("document.querySelector('#hmMovers .pm-all').click()")
    ok = page.wait("(f => f && f.contentWindow.document.querySelector('.pf-views [data-pf-view=moves][aria-selected=true]') "
                   "&& f.contentWindow.document.querySelectorAll('.pf-moves .mvl-card').length)(document.getElementById('pfFrame'))", 120)
    chk('See all opens the Portfolio on Moves', bool(ok), ok)

    # ── a phone ─────────────────────────────────────────────────────────
    page.size(360, 780, mobile=True)
    page.goto(BASE + '/pf/#portfolio', settle=2)
    page.eval("document.querySelector('.pf-views [data-pf-view=moves]') && document.querySelector('.pf-views [data-pf-view=moves]').click()")
    page.wait("document.querySelectorAll('.pf-moves .mvl-card').length", 120)
    page.pump(1)
    lk = page.eval(LOOKS_MVL)
    chk('360 px: no sideways scroll, no text under 13 px, touch targets 44 px',
        lk and not lk['sideways'] and not lk['small'] and not lk['tiny'], lk)
    page.eval("document.querySelector('.pf-moves [data-mvl=filters]').click()")
    page.pump(0.5)
    lk = page.eval(LOOKS_MVL)
    chk('360 px, the filters open: the same', lk and not lk['sideways'] and not lk['small'] and not lk['tiny'], lk)
    page.eval("document.querySelector('.pf-moves [data-mvl=filters]').click()")
    if SHOTS:
        page.eval("document.querySelector('.pf-moves').scrollIntoView({block: 'start'})")
        page.pump(0.5)
        page.screenshot(os.path.join(SHOTS, 'moves-phone.png'))
    chk('no script errors', not page.errors, page.errors[:3])
finally:
    page.close()

print('\nall ok' if not fails else f'\n{len(fails)} FAILED')
sys.exit(1 if fails else 0)
