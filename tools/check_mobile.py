#!/usr/bin/env python3
"""Every page at phone size (final audit, 2026-10-11; one look since Phase U).

Starts the offline copy (tools/serve_offline.py: network blocked, a copy of
cs2tracker.db) with a small made-up Portfolio, opens it in headless Chromium
set up like a phone (touch, no hover), and measures every tab, and the
Portfolio on its own at /pf/, at 320 and 390 px wide. A page fails if:

  * it is wider than the screen (you would scroll sideways or zoom out);
  * anything sticks out of the screen with nothing to scroll it into view;
  * the Portfolio's frame is wider inside than its box, or narrower than the
    screen less 32 px (the new look's icon rail used to take 66 px);
  * a text box or menu has text under 16 px (iPhones zoom in when tapped);
  * a button, menu or "More details" is under 32 px tall, or anything you
    can tap is under 24 px either way (inline text links, and what a finger
    can't tap at all, excepted);
  * a money or % figure, or any text down to a letter or two, is cut short
    with "…";
  * text is drawn over other text (a screen at a time);
  * a script error is thrown (blocked internet requests are expected);
  * a Tokens total or P/L is shown to 4 places (only a single Token cost is).

Phase U (2026-10-12) adds: Home and the Portfolio draw no text under 13 px;
the Portfolio's big number is at least 40 px on a phone; tapping Home's
market chart shows a reading's date and level (2026-10-14: its value in
pounds, from the Skinport history in the copy of cs2tracker.db).

Then, at 390 px: the New look opens whatever this browser remembers from
the classic days; a Steam + CSFloat row offers both links
(a phone blocks a second tab); held sideways, the Portfolio is no taller than
the screen; the new look's search box is usable, the converter opens on
screen, the sections menu opens with names; the price-history window passes
the same rules; the Portfolio item window fits and shows a price on Best
price.

    python -X utf8 tools/check_mobile.py            # checks; exit 1 on any failure
    python -X utf8 tools/check_mobile.py --shots D  # also screenshots into folder D
    python -X utf8 tools/check_mobile.py --only new/pf_tokens,/pf/   # some ('new/', '/pf/', 'interactions'...)
"""
import atexit
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cdp  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='check-mobile-')
atexit.register(shutil.rmtree, TMP, True)      # /tmp is RAM on the Pi
SHOTS = sys.argv[sys.argv.index('--shots') + 1] if '--shots' in sys.argv else None
ONLY = (sys.argv[sys.argv.index('--only') + 1] if '--only' in sys.argv else '').split(',')   # 'new/', 'new/pf_tokens,/pf/'...


def wanted(name):
    return any(name.startswith(o) or (o and o.startswith(name)) for o in ONLY)
WIDTHS = ((320, 640), (390, 844))
NEW = ['overview', 'gl', 'volume', 'pulse', 'compare', 'arb', 'roi', 'snipes', 'history', 'archive', 'inventory',
       'pf_portfolio', 'pf_changes', 'pf_unboxings', 'pf_tokens', 'settings', 'combos']
PF = ['portfolio', 'changes', 'unboxings', 'tokens', 'settings']
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))
fails = []


def fail(where, what):
    fails.append(f'{where}: {what}')
    print(f'  FAIL {where}: {what}')


# ── a small made-up Portfolio: every kind of row the pages draw ──────────
A, B = '76561190000000001', '76561190000000002'
HELD = [  # (account, name, type, quantity, cost each or None, Waxpeer price or None, in storage)
    (A, 'AK-47 | Redline (Field-Tested)', 'Classified Rifle', 1, 18.50, 25.96, 0),
    (A, '★ StatTrak™ Butterfly Knife | Case Hardened (Minimal Wear)', '★ Covert Knife', 1, 900.00, 1050.40, 0),
    (A, 'Sticker | susp (Foil, Ranked) | Cologne 2026', 'Sticker', 13, 0.03, 0.09, 1),
    (A, 'Sticker | Natus Vincere (Holo) | Cologne 2026', 'Sticker', 12, 0.75, 1.12, 1),
    (A, 'Souvenir Charm | Cologne 2026 Highlight | mezii Molotov Kill', 'Charm', 2, 0.06, 0.48, 0),
    (B, 'Fever Case', 'Base Grade Container', 500, 0.52, 0.61, 1),
    (B, 'Souvenir AK-47 | Slate (Factory New)', 'Souvenir Mil-Spec Grade Rifle', 1, 15.03, 21.70, 0),
    (B, 'Sticker | Natus Vincere (Gold) | 2020 RMR', 'Sticker', 1, None, None, 0),
    (B, 'Music Kit | Darude, Moments CS:GO', 'High Grade Music Kit', 1, 3.10, 2.45, 0),
    (B, 'Operation Riptide Case', 'Base Grade Container', 40, 0.21, None, 1),
]


def seed(pf_dir):
    """The Portfolio's own code makes the database; the rows are made up."""
    code = r'''
import sys, time
sys.path.insert(0, sys.argv[1])
from core import db
from marketplaces import markets
held, A, B = __import__('json').loads(sys.argv[2]), sys.argv[3], sys.argv[4]
db.init()
now = int(time.time())
markets.set_fee('waxpeer', 6)
c = db.connect()
with c:
    for sid, nm in ((A, 'main account'), (B, 'storage account')):
        c.execute("INSERT OR IGNORE INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                  "VALUES (?,?,'active',?,1,1)", (sid, nm, 1 if sid == A else 0))
    c.execute("INSERT INTO token_purchases (steamid, purchased_at, description, amount, currency, quantity, tournament, "
              "dedup_key, recorded_at) VALUES (?, ?, 'Counter-Strike 2 1,000 Cologne 2026 Tokens', 7.53, 'GBP', 1000, "
              "'Cologne 2026', 'p1', 1)", (A, now - 40 * 86400))
    for i, (sid, name, typ, qty, cost, price, storage) in enumerate(held):
        hid = c.execute("INSERT INTO holdings (steamid, market_hash_name, name, type, quantity, status, buy_price, "
                        "buy_currency, created_at, updated_at) VALUES (?,?,?,?,?,'draft',?,'GBP',1,1)",
                        (sid, name, name, typ, qty, cost)).lastrowid
        for k in range(min(qty, 15)):
            c.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, in_storage, first_seen_at, "
                      "last_seen_at, paint_seed, float) VALUES (?,?,?,?,?,1,1,?,?)",
                      (sid, f'{i}{k:03d}', hid, 0 if storage else 1, storage, 100 + k if 'AK' in name or '★' in name else None,
                       0.1258 + k / 1000 if 'AK' in name or '★' in name else None))
        if price is not None:
            for days, p in ((0, price), (8, round(price * 0.93, 2)), (31, round(price * 1.08, 2))):
                c.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                          "VALUES (?, 'waxpeer', 'ask', NULL, ?, ?, 'GBP', 5)", (name, now - days * 86400, p))
        if 'susp' in name:
            for k in range(min(qty, 15)):
                c.execute("INSERT INTO token_redemptions (steamid, asset_id, transaction_date, item_description, tokens, "
                          "action, balance_after, tournament, recorded_at) VALUES (?,?,?,?,-4,'Purchased',?, "
                          "'Cologne 2026', 1)", (sid, f'{i}{k:03d}', now - (30 - k) * 86400, name, 1000 - 4 * (k + 1)))
c.close()
db.set_setting('prices.waxpeer.prices.last', now)
'''
    env = dict(os.environ, TRACK2P_DATA=pf_dir, CS2T_SECRETS_DIR=os.path.join(TMP, 'seed-secrets'))
    r = subprocess.run([sys.executable, '-X', 'utf8', '-I', '-c', code, os.path.join(ROOT, 'portfolio'),
                        json.dumps(HELD), A, B], env=env, capture_output=True, text=True, timeout=120)
    if r.returncode:
        sys.exit(f'FAIL: could not make the test Portfolio:\n{r.stderr[-2000:]}')


def start_server():
    data = os.path.join(TMP, 'data')
    os.makedirs(os.path.join(data, 'portfolio'))
    seed(os.path.join(data, 'portfolio'))
    os.symlink(os.path.join(ROOT, 'cs2tracker.db'), os.path.join(data, 'cs2tracker.db'))
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    block = 'http://127.0.0.1:9'
    env = dict(os.environ, OFFLINE_PORT=str(port), OFFLINE_PF_DATA=data, TMPDIR=TMP, HTTP_PROXY=block,
               HTTPS_PROXY=block, http_proxy=block, https_proxy=block)
    log = open(os.path.join(TMP, 'server.log'), 'w')
    proc = subprocess.Popen([sys.executable, '-X', 'utf8', '-B', os.path.join(ROOT, 'tools', 'serve_offline.py')],
                            cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    atexit.register(lambda: (proc.terminate(), proc.wait(10)))
    base = f'http://127.0.0.1:{port}'
    for _ in range(240):
        try:
            DIRECT.open(base + '/api/status', timeout=2).read()
            return base
        except Exception:
            if proc.poll() is not None:
                break
            time.sleep(0.5)
    sys.exit('FAIL: the offline copy did not start:\n' + open(os.path.join(TMP, 'server.log')).read()[-2000:])


# ── what is measured on each page (and inside the Portfolio's frame) ─────
METRICS = r'''(function () {
  const vw = window.__phoneWidth || window.innerWidth;   // a phone widens its layout to fit a too-wide page
  const vis = e => { const r = e.getBoundingClientRect(); if (r.width < 1 || r.height < 1) return false;
    if (!e.checkVisibility({contentVisibilityAuto: true, opacityProperty: true, visibilityProperty: true})) return false;
    for (let p = e; p && p.nodeType === 1; p = p.parentElement) { const s = getComputedStyle(p);
      if (s.display === 'none' || s.visibility === 'hidden' || +s.opacity < 0.05) return false; } return true; };
  const desc = e => { let s = e.tagName.toLowerCase(); if (e.id) s += '#' + e.id;
    const c = (typeof e.className === 'string' ? e.className : '').trim().split(/\s+/).filter(Boolean).slice(0, 2);
    if (c.length) s += '.' + c.join('.');
    const t = (e.innerText || e.value || e.getAttribute('aria-label') || e.title || '').trim().replace(/\s+/g, ' ').slice(0, 30);
    return s + (t ? ` "${t}"` : ''); };
  // something off the screen is fine only inside a box you can scroll (or a fixed layer); a box that
  // hides its overflow just cuts it off
  const reachable = e => { for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) {
    const s = getComputedStyle(p); if (/(auto|scroll)/.test(s.overflowX) || s.position === 'fixed') return true; } return false; };
  const out = {vw, docW: document.documentElement.scrollWidth, out: [], zoom: [], small: [], cut: []};
  for (const e of document.body.querySelectorAll('*')) {
    if (!vis(e)) continue;
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    if ((r.right > vw + 1 || r.left < -1) && s.position !== 'fixed' && !reachable(e)) {
      const pr = e.parentElement && e.parentElement.getBoundingClientRect();
      if (!pr || !(pr.right > vw + 1 || pr.left < -1)) out.out.push(`${desc(e)} [${Math.round(r.left)}..${Math.round(r.right)}]`);
    }
    if (e.matches('input:not([type=checkbox]):not([type=radio]):not([type=range]):not([type=hidden]), select, textarea')
        && parseFloat(s.fontSize) < 16) out.zoom.push(`${desc(e)} ${s.fontSize}`);
    if (e.matches('button, a[href], input:not([type=hidden]), select, textarea, summary, [role=button], label:has(> input[type=checkbox], > input[type=radio])')
        && r.right > 0 && r.left < vw && !(e.matches('a[href]') && s.display === 'inline') && s.pointerEvents !== 'none') {
      const control = e.matches('button, select, input:not([type=checkbox]):not([type=radio]), textarea, summary, [role=button]');
      if (Math.min(r.width, r.height) < 24 || (control && r.height < 32))
        out.small.push(`${desc(e)} ${Math.round(r.width)}x${Math.round(r.height)}`);
    }
    if (s.textOverflow === 'ellipsis' && e.scrollWidth > e.clientWidth + 1
        && (/[£$€%]/.test(e.textContent) || e.clientWidth < 48))      // a figure, or a name down to a letter or two
      out.cut.push(`${desc(e)} ${e.clientWidth}/${e.scrollWidth}`);
  }
  return out;
})()'''

# text drawn over other text, on screen: where each piece of text really is,
# not its box (a cell's text can spill over the next cell while the cells
# don't touch), and only text you can see (not under a window or a menu)
OVERLAP = r'''(function () {
  // seen: nothing opaque (a window, a menu, a drawer) is drawn over it there; a
  // see-through neighbour on top is exactly the bug, so it doesn't hide it
  const seen = (el, x, y) => { for (const h of document.elementsFromPoint(x, y)) {
    if (h === el || h.contains(el) || el.contains(h)) return true;
    const st = getComputedStyle(h), m = st.backgroundColor.match(/rgba?\(([^)]+)\)/);
    const alpha = m ? (m[1].split(',')[3] === undefined ? 1 : parseFloat(m[1].split(',')[3])) : 0;
    if (st.backgroundImage !== 'none' || alpha > 0.05) return false;
  } return false; };
  // what of a box survives the boxes around it that cut their overflow (a name
  // ending in "…" still reports its full width)
  const clips = new Map();
  const clipOf = el => { if (clips.has(el)) return clips.get(el);
    let c = null;
    if (el && el !== document.body) {
      c = clipOf(el.parentElement);
      const st = getComputedStyle(el);
      if (st.overflowX !== 'visible' || st.overflowY !== 'visible') {
        const r = el.getBoundingClientRect();
        c = c ? {l: Math.max(c.l, r.left), r: Math.min(c.r, r.right), t: Math.max(c.t, r.top), b: Math.min(c.b, r.bottom)}
              : {l: r.left, r: r.right, t: r.top, b: r.bottom};
      }
    }
    clips.set(el, c); return c; };
  const boxes = [], over = [], walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = walker.nextNode());) {
    if (!n.textContent.trim()) continue;
    const el = n.parentElement;
    // closed "More details" content still reports a position: only what is drawn counts
    if (!el.checkVisibility({contentVisibilityAuto: true, opacityProperty: true, visibilityProperty: true})) continue;
    const rg = document.createRange();
    rg.selectNodeContents(n);
    const c = clipOf(el);
    for (const raw of rg.getClientRects()) {
      const r = c ? {left: Math.max(raw.left, c.l), right: Math.min(raw.right, c.r), top: Math.max(raw.top, c.t),
                     bottom: Math.min(raw.bottom, c.b)} : raw;
      r.width = r.right - r.left; r.height = r.bottom - r.top;
      const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      if (r.width <= 1 || r.height <= 1 || cx <= 0 || cx >= innerWidth || cy <= 0 || cy >= innerHeight) continue;
      if (seen(el, cx, cy)) boxes.push({r, n, t: n.textContent.trim().replace(/\s+/g, ' ').slice(0, 24)});
    }
  }
  boxes.sort((a, b) => a.r.top - b.r.top);
  for (let i = 0; i < boxes.length; i++)
    for (let j = i + 1; j < boxes.length && boxes[j].r.top < boxes[i].r.bottom; j++) {
      const a = boxes[i].r, b = boxes[j].r;
      if (boxes[i].n !== boxes[j].n && Math.min(a.right, b.right) - Math.max(a.left, b.left) > 2
          && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 3) over.push(`"${boxes[i].t}" / "${boxes[j].t}"`);
    }
  return over;
})()'''

# Phase U: visible text under 13px (Home and the Portfolio): where it is and its size
# (0px is text hidden on purpose, e.g. the Refresh button's label on a phone)
SMALL_TEXT = r'''(function () {
  const out = [], w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) {
    const t = n.textContent.trim(), el = n.parentElement;
    if (!t || !el.checkVisibility({contentVisibilityAuto: true, opacityProperty: true, visibilityProperty: true})) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) continue;
    const fs = parseFloat(getComputedStyle(el).fontSize);
    if (fs > 0 && fs < 12.95) out.push(`"${t.slice(0, 24)}" ${fs}px (${el.tagName.toLowerCase()}.${String(el.className && el.className.baseVal !== undefined ? el.className.baseVal : el.className).split(' ')[0]})`);
  }
  return out;
})()'''

FRAME = r'''(function () { const f = document.getElementById('pfFrame');
  if (!f || !f.contentWindow || !f.contentWindow.document.body) return null;
  const r = f.getBoundingClientRect(), m = f.contentWindow.eval(METRICS);
  m.frame = {w: Math.round(r.width), h: Math.round(r.height), bottom: Math.round(r.bottom), inner: f.contentWindow.innerWidth};
  return m; })()'''


class Phone:
    def __init__(self, base):
        self.base = base
        self.p = cdp.Page(width=390, height=844)
        self.p.send('Emulation.setEmulatedMedia', {'features': [{'name': 'hover', 'value': 'none'},
                                                                {'name': 'pointer', 'value': 'coarse'}]})
        self.size(390, 844)

    def size(self, w, h):
        self.w, self.h = w, h
        self.p.size(w, h, 1, True)
        self.p.pump(0.4)

    def open(self):
        self.p.goto(self.base + '/', 1.5)
        # the first-run Keys window (this copy has no keys) would cover every page
        self.p.eval("localStorage.setItem('cs2t_keys_setup_seen', '1'); 1")
        self.p.goto(self.base + '/', 6)

    def errors(self, where):
        for kind, text, url in self.p.events:
            if kind == 'exception' or (kind.startswith('console') and 'net::' not in text):
                fail(where, f'script error: {text[:160]} {url}')
        self.p.events.clear()

    def overlaps(self, where, win='window', screens=4):
        """Text over text, a screen at a time down the page (or the frame)."""
        found = []
        for k in range(screens):
            y = self.p.eval(f'(function () {{ const w = {win}; w.scrollTo(0, w.innerHeight * {k}); return w.scrollY; }})()')
            if k and not y:
                break
            self.p.pump(0.15)
            got = self.p.eval(f'{win}.eval({json.dumps(OVERLAP)})') or []
            found += [g for g in got if g not in found]
            if (self.p.eval(f'{win}.scrollY + {win}.innerHeight >= {win}.document.documentElement.scrollHeight - 2')):
                break
        self.p.eval(f'{win}.scrollTo(0, 0)')
        if found:
            fail(where, f'{len(found)} text over other text: ' + '; '.join(found[:4]))

    def measure(self, where, frame=False):
        self.p.eval(f'window.__phoneWidth = {self.w}')
        m = self.p.eval(METRICS)
        self.judge(where, m)
        self.overlaps(where)
        if frame:
            fm = self.p.eval(FRAME.replace('METRICS', json.dumps(METRICS)))
            if not fm:
                fail(where, 'the Portfolio frame did not load')
                return
            self.judge(where + ' (Portfolio frame)', fm)
            self.overlaps(where + ' (Portfolio frame)', "document.getElementById('pfFrame').contentWindow")
            f = fm['frame']
            if f['w'] < self.w - 32:
                fail(where, f"the Portfolio frame is {f['w']}px wide on a {self.w}px screen")

    def judge(self, where, m):
        if not isinstance(m, dict) or '__error__' in m:
            fail(where, f'could not measure: {m}')
            return
        if m['docW'] > m['vw'] + 1:
            fail(where, f"the page is {m['docW']}px wide on a {m['vw']}px screen")
        for k, what in (('out', 'sticks out of the screen'), ('zoom', 'text box under 16px (iPhone zooms)'),
                        ('small', 'too small to tap'), ('cut', 'cut short with "…"')):
            if m[k]:
                fail(where, f"{len(m[k])} {what}: " + '; '.join(m[k][:4]))

    def shot(self, name):
        if SHOTS:
            self.p.screenshot(os.path.join(SHOTS, f'{name}-{self.w}.png'))


def pages(ph):
    look = 'new'
    tabs = [t for t in NEW if wanted(f'{look}/{t}')]
    if tabs:
        ph.size(*WIDTHS[-1])
        ph.open()
        ph.errors(f'{look} start')
        for t in tabs:
            ph.p.eval('window.scrollTo(0, 0)')
            r = ph.p.eval(f"(function () {{ try {{ showTab('{t}'); return 'ok'; }} catch (e) {{ return 'THROW ' + e; }} }})()")
            if r != 'ok':
                fail(f'{look}/{t}', f'showTab: {r}')
            ph.p.pump(5 if t.startswith('pf') else 3)
            for w, h in WIDTHS:
                ph.size(w, h)
                ph.measure(f'{look}/{t} @{w}', frame=t.startswith('pf'))
                ph.shot(f'{look}-{t}')
                if t in ('overview', 'pf_portfolio'):
                    win = "document.getElementById('pfFrame').contentWindow" if t == 'pf_portfolio' else 'window'
                    small = ph.p.eval(f'{win}.eval({json.dumps(SMALL_TEXT)})')
                    if not isinstance(small, list):
                        fail(f'{look}/{t} @{w}', f'could not measure the text: {small}')
                    elif small:
                        fail(f'{look}/{t} @{w}', f'{len(small)} text under 13px: ' + '; '.join(small[:4]))
            ph.errors(f'{look}/{t}')
    for sec in (s for s in PF if wanted(f'/pf/#{s}')):
        ph.size(*WIDTHS[-1])
        ph.p.goto(f'{ph.base}/pf/#{sec}', 4)
        if sec == 'portfolio':
            for w, h in WIDTHS:
                ph.size(w, h)
                big = ph.p.eval("(function () { const e = document.querySelector('.pu-worth'); return e ? parseFloat(getComputedStyle(e).fontSize) : null; })()")
                if not isinstance(big, (int, float)) or big < 40:
                    fail(f'/pf/#portfolio @{w}', f'the big number is {big}px (at least 40px on a phone)')
            ph.size(*WIDTHS[-1])
        if sec == 'tokens':
            # totals and P/L in pounds and pence; only a single Token cost goes to 4 places
            odd = ph.p.eval(r"""[...document.querySelectorAll('.tk-summary .k-v, .tk-summary .k-s, .tk-facts, '
                + '.tk-group > summary, .ub-nums dd > span:not(.tk-each)')].map(e => e.textContent)
                .filter(t => /[£$€]-?[\d,]+\.\d{3,}(?!\d| each)/.test(t))""")
            if not isinstance(odd, list):
                fail('/pf/#tokens', f'could not read the totals: {odd}')
            elif odd:
                fail('/pf/#tokens', f'{len(odd)} totals to 4 places: ' + '; '.join(o.strip()[:60] for o in odd[:3]))
        for w, h in WIDTHS:
            ph.size(w, h)
            ph.measure(f'/pf/#{sec} @{w}')
            ph.shot(f'pf-{sec}')
        ph.errors(f'/pf/#{sec}')


def rect(p, js):
    """The element's box, or None (not there, or the page threw)."""
    got = p.eval(f'(function () {{ const e = {js}; if (!e) return null; const r = e.getBoundingClientRect(); '
                  'return {l: Math.round(r.left), r: Math.round(r.right), t: Math.round(r.top), '
                  'b: Math.round(r.bottom), w: Math.round(r.width), h: Math.round(r.height)}; })()')
    return got if isinstance(got, dict) and '__error__' not in got else None


def interactions(ph):
    p = ph.p
    ph.size(390, 844)
    # one look: a browser that still remembers the classic look opens the New one
    p.eval("localStorage.setItem('cs2t_ui', 'classic'); 1")
    p.goto(ph.base + '/', 5)
    got = p.eval("[!!document.querySelector('#menuBtn'), !!document.querySelector('.currency-bar')]")
    if got != [True, False]:
        fail('one look everywhere', f'a browser that remembers classic opened {got} (menu button, classic bar)')
    ph.open()
    # Phase U: tapping the market chart reads a day: its date and value (in pounds since 2026-10-14)
    p.eval("showTab('overview')")
    p.pump(3)
    got = p.eval("""(function () { const c = document.querySelector('#mvChart svg rect'); if (!c) return 'no chart';
      c.scrollIntoView({block: 'center'}); const r = c.getBoundingClientRect();
      c.dispatchEvent(new PointerEvent('pointerdown', {clientX: r.left + r.width * 0.6, clientY: r.top + r.height / 2, bubbles: true, pointerType: 'touch'}));
      const t = document.querySelector('#mvChart .hm-tip'); return t && !t.hidden ? t.innerText : 'no read-out'; })()""")
    if not isinstance(got, str) or not re.search(r'\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun) \d{1,2} \w{3} \d{4}\b', got) \
            or not re.search(r'[£$€]\d{1,3}(,\d{3})+\b', got):
        fail('market value', f'a tap on the chart should show a date and a value: {got!r}')
    ph.shot('i-index')
    # 2026-10-14: Home's left column; on a wide screen each card is as tall as what it says
    got = p.eval("['hmAccounts', 'hmMovers'].map(i => { const e = document.getElementById(i); "
                 "return !!e && !e.hidden && e.getBoundingClientRect().height > 40; })")
    if got != [True, True]:
        fail('home cards', f'By account and Biggest moves should show on Home: {got}')   # Needs you: gone (platform step 4)
    ph.size(1400, 900)
    p.pump(1)
    pf, acc, mv = (rect(p, f"document.getElementById('{i}')") for i in ('pfHome', 'hmAccounts', 'marketValue'))
    if not pf or pf['h'] > 420:
        fail('home @1400', f'the portfolio card should be as tall as what it says, not stretched: {pf}')
    if not (pf and acc and mv) or acc['t'] < pf['b'] or mv['l'] < pf['r']:
        fail('home @1400', f'the cards should stack under the portfolio card, beside the market card: {pf} {acc} {mv}')
    ph.size(390, 844)
    p.pump(1)
    s = rect(p, "document.getElementById('globalSearch')")
    if not s or s['w'] < 200:
        fail('new search', f'the search box is {s and s["w"]}px wide')
    # a row that opens Steam and CSFloat: a phone blocks the second tab, so both are offered
    got = p.eval("""(function () { openItemBoth('https://steamcommunity.com/market/', 'https://csfloat.com/');
      const b = document.getElementById('linkChooser'); if (!b) return null;
      const a = [...b.querySelectorAll('a')].map(e => { const r = e.getBoundingClientRect();
        return [e.textContent.trim(), Math.round(r.height), r.left >= 0 && r.right <= innerWidth]; });
      b.querySelector('button').click(); return [a, !!document.getElementById('linkChooser')]; })()""")
    if got != [[['Open on Steam Market', got and got[0][0][1], True], ['Open on CSFloat', got and got[0][1][1], True]], False] \
            or min(x[1] for x in got[0]) < 44:
        fail('Steam + CSFloat rows', f'a tap should offer both links, then close: {got}')
    p.eval("document.querySelector('.cx-chip').click()")
    p.pump(0.6)
    c = rect(p, "document.getElementById('cxPop')")
    if not c or c['l'] < 0 or c['r'] > 390 or c['w'] < 1:
        fail('new converter', f'the converter opens at {c}')
    ph.shot('i-converter')
    p.eval("document.body.click()")
    p.pump(0.4)
    m = rect(p, "document.querySelector('.sidebar')")
    if m and m['r'] > 0 and m['l'] < 390:
        fail('new menu', f'the sections menu covers the page until opened: {m}')
    opened = p.eval("(function () { const b = document.getElementById('menuBtn'); if (!b) return 'no menu button'; b.click(); return 'ok'; })()")
    p.pump(0.6)
    lbl = rect(p, "[...document.querySelectorAll('.sidebar .tab span')].find(e => e.textContent === 'Portfolio')")
    if opened != 'ok' or not lbl or lbl['w'] < 20 or lbl['l'] < 0 or lbl['r'] > 390:
        fail('new menu', f'the sections menu does not open with names: {opened}, {lbl}')
    ph.shot('i-menu')
    p.eval("(function () { const t = [...document.querySelectorAll('.sidebar .tab')].find(e => e.dataset.tab === 'history'); t && t.click(); })()")
    p.pump(1)
    m = rect(p, "document.querySelector('.sidebar')")
    if m and m['r'] > 0 and m['l'] < 390:
        fail('new menu', 'the menu stays open after picking a section')
    # the price-history window's wear ladder
    p.eval("openHistory('AK-47 | Redline (Field-Tested)')")
    p.pump(4)
    p.eval("(function () { const r = document.querySelector('.wl-rows'); r && r.scrollIntoView({block: 'center'}); })()")
    p.pump(0.5)
    ph.overlaps('price history window (wear ladder)', screens=1)
    # a card that opens on hover with a mouse opens on a tap, and a tap elsewhere closes it
    tapped = p.eval("""(function () { const h = document.querySelector('.hp-help'); if (!h) return 'no help button';
      h.scrollIntoView({block: 'center'}); h.click();
      const c = document.querySelector('.hover-pop.show'); if (!c) return 'no card';
      const r = c.getBoundingClientRect(); const inside = r.left >= 0 && r.right <= innerWidth && r.width > 0;
      document.querySelector('.hp-modal').click();
      return [inside, !document.querySelector('.hover-pop.show')]; })()""")
    if tapped != [True, True]:
        fail('tap cards', f'a tap should open the card on screen and a tap elsewhere close it: {tapped}')
    ph.measure('price history window @390')
    ph.shot('i-history')
    p.eval("typeof closeHistory === 'function' && closeHistory()")
    # the Portfolio item window, on Best price
    p.eval("showTab('pf_portfolio')")
    p.pump(6)
    w = "document.getElementById('pfFrame').contentWindow"
    p.eval(f"(function () {{ const d = {w}.document; const b = d.querySelector('#tab-portfolio [data-pf-detail]'); b.scrollIntoView(); b.click(); }})()")
    p.pump(3)
    box = rect(p, f"{w}.document.querySelector('#chModal .ch-modal-box')")
    fw = p.eval(f'{w}.innerWidth')
    if not box or box['l'] < 0 or box['r'] > (fw or 0) + 1:
        fail('item window', f'the item window is at {box} in a {fw}px frame')
    lead = p.eval(f"(function () {{ const m = {w}.document.querySelector('#chModal'); return m ? m.innerText.slice(0, 600) : ''; }})()") or ''
    if not isinstance(lead, str) or not lead:
        fail('item window', f'it did not open: {lead}')
    elif 'no price' in lead.split('More details')[0] or 'Figures on best' in lead:
        fail('item window', 'the header says "no price" on Best price')
    ph.shot('i-item')
    # a phone on its side: the Portfolio fits the screen's height (no scroll inside a scroll)
    ph.size(844, 390)
    ph.open()
    p.eval("showTab('pf_portfolio')")
    p.pump(5)
    f = rect(p, "document.getElementById('pfFrame')")
    if not f or f['h'] > 390:
        fail('on its side', f'the Portfolio frame is {f and f["h"]}px tall on a 390px-high screen')
    ph.shot('i-landscape')
    ph.errors('interactions')


def main():
    if not cdp.available():
        sys.exit('FAIL: Chromium is not installed')
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
    base = start_server()
    ph = Phone(base)
    try:
        pages(ph)
        if wanted('interactions'):
            interactions(ph)
    finally:
        ph.p.close()
    print()
    if fails:
        print(f'FAILED: {len(fails)}')
        sys.exit(1)
    print('phone check: every page fits, every control can be tapped')


if __name__ == '__main__':
    main()
