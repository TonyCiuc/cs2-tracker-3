#!/usr/bin/env python3
"""22 Oct 2026 (owner): UI redesign 2, step 6 -- the final look audit, like
the 11 Oct mobile audit but across every colour scheme.

Every page (and the Portfolio's frames) at 360 and 390 px (a phone: touch,
no hover) and 1400 px, in all four colour schemes (Original, Graphite & Teal,
Midnight & Amber, Slate & Indigo), dark and light. A page fails if:

  * it scrolls sideways (the page, or the Portfolio's frame inside it);
  * any text is under 13 px;
  * text is too faint on what is behind it: under 4.5:1, or 3:1 for large
    text (24 px, or 18.7 px bold) -- WCAG AA. Text over a picture or a
    gradient is skipped (its background can't be read), and so is faded text
    (opacity under 1: a sold or gone item, on purpose);
  * on a phone, a shared part you tap is too small: a button, chip, tab,
    menu or search box under 44 px tall, a segmented switch under 40 px.

The offline app (tools/serve_offline.py: network blocked) with a small
made-up Portfolio. The schemes are switched the way Settings -> Colours does
(the page's data-palette and data-theme; the frames follow), so each page is
loaded once per width.

    python -X utf8 tools/check_looks.py                 # exit 1 on any failure
    python -X utf8 tools/check_looks.py --only history,archive
"""
import atexit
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

ONLY = (sys.argv[sys.argv.index('--only') + 1] if '--only' in sys.argv else '').split(',')
PAGES = ['overview', 'inventory', 'pf_portfolio', 'pf_unboxings', 'pf_changes', 'pf_tokens', 'settings',
         'compare', 'volume', 'gl', 'pulse', 'arb', 'roi', 'snipes', 'history', 'archive', 'combos']
PAGES = [x for x in PAGES if not ONLY[0] or x in ONLY]
WIDTHS = ((360, 800, True), (390, 844, True), (1400, 1000, False))
LOOKS = [(pal, theme) for pal in ('classic', 'teal', 'amber', 'indigo') for theme in ('dark', 'light')]

if not cdp.available():
    print('  skip: no chromium')
    sys.exit(0)

TMP = tempfile.mkdtemp(prefix='looks-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
A, B = '76561190000000001', '76561190000000002'
SECRETS = os.path.join(TMP, 'secrets')
data = os.path.join(TMP, 'data')
os.makedirs(os.path.join(data, 'portfolio'))
src = sqlite3.connect(f'file:{os.path.join(ROOT, "cs2tracker.db")}?mode=ro', uri=True)
dst = sqlite3.connect(os.path.join(data, 'cs2tracker.db'))
src.backup(dst)
src.close()
dst.close()

# two accounts, a few holdings with prices, Steam Market buys and sales, a
# trade, Tokens: every page has rows to draw
SEED = r'''
import json, sys, time
sys.path.insert(0, sys.argv[1])
from core import db, vault
from marketplaces import markets
A, B = sys.argv[2], sys.argv[3]
db.init()
vault.ensure()
markets.set_fee('waxpeer', 6)
now = int(time.time()) // 60 * 60
DAY = 86400
c = db.connect()
with c:
    for sid, name, cur in ((A, 'main account', 1), (B, 'second account', 0)):
        c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                  "VALUES (?, ?, 'active', ?, 1, 1)", (sid, name, cur))
    for i, (sid, name, typ, qty, cost, price) in enumerate((
            (A, 'AK-47 | Redline (Field-Tested)', 'Classified Rifle', 1, 18.50, 25.96),
            (A, 'Revolution Case', 'Base Grade Container', 40, 0.21, 0.62),
            (B, 'Sticker | Vitality (Holo) | Cologne 2026', 'High Grade Sticker', 2, None, 1.10))):
        hid = c.execute("INSERT INTO holdings (steamid, market_hash_name, name, type, quantity, status, buy_price, "
                        "buy_currency, created_at, updated_at) VALUES (?,?,?,?,?,'draft',?,'GBP',1,1)",
                        (sid, name, name, typ, qty, cost)).lastrowid
        for k in range(min(qty, 5)):
            c.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, in_storage, first_seen_at, "
                      "last_seen_at) VALUES (?,?,?,1,0,1,1)", (sid, f'{i}{k:03d}', hid))
        for days, p in ((0, price), (8, round(price * 0.93, 2)), (31, round(price * 1.08, 2))):
            c.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                      "VALUES (?, 'waxpeer', 'ask', NULL, ?, ?, 'GBP', 5)", (name, now - days * DAY, p))
    for i in range(12):
        c.execute("INSERT INTO market_purchases (steamid, purchaseid, asset_id, bought_ts, market_hash_name, paid_amount, "
                  "paid_currency, fetched_ts) VALUES (?, ?, ?, ?, 'Revolution Case', 88, 'GBP', 1)",
                  (A if i % 3 else B, f'p{i}', f'a{i}', now - DAY - i * 3 * DAY))
    for i, (name, pence) in enumerate((('AK-47 | Redline (Field-Tested)', 1200), ('Fracture Case', 40))):
        c.execute("INSERT INTO market_sales (steamid, purchaseid, listingid, sold_ts, market_hash_name, received_amount, "
                  "received_currency, buyer_paid, buyer_currency, fetched_ts) VALUES (?, ?, ?, ?, ?, ?, 'GBP', ?, 'GBP', 1)",
                  (A, f's{i}', f'l{i}', now - 2 * DAY - i * 40 * DAY, name, pence, pence + 10))
    c.execute("INSERT INTO inv_events (steamid, event_ts, kind, description, items_out, items_in, dedup_key, fetched_ts) "
              "VALUES (?, ?, 'trade', 'You traded with Bob', ?, ?, 'k1', 1)",
              (A, now - 3600, json.dumps(['Revolution Case']), json.dumps(['Glock-18 | Fade (Factory New)'])))
    c.execute("INSERT INTO token_purchases (steamid, purchased_at, description, amount, currency, quantity, tournament, "
              "dedup_key, recorded_at) VALUES (?, ?, 'Counter-Strike 2 1,000 Cologne 2026 Tokens', 7.53, 'GBP', 1000, "
              "'Cologne 2026', 'p1', 1)", (A, now - 40 * DAY))
    for k in range(3):
        c.execute("INSERT INTO token_redemptions (steamid, asset_id, transaction_date, item_description, tokens, "
                  "action, balance_after, tournament, recorded_at) VALUES (?,?,?,?,-4,'Purchased',?, 'Cologne 2026', 1)",
                  (B, f'2{k:03d}', now - (30 - k) * DAY, 'Sticker | Vitality (Holo) | Cologne 2026', 1000 - 4 * (k + 1)))
c.close()
db.set_setting('prices.waxpeer.prices.last', now)
'''
r = subprocess.run([sys.executable, '-X', 'utf8', '-I', '-c', SEED, os.path.join(ROOT, 'portfolio'), A, B],
                   env=dict(os.environ, TRACK2P_DATA=os.path.join(data, 'portfolio'), CS2T_SECRETS_DIR=SECRETS),
                   capture_output=True, text=True, timeout=120)
if r.returncode:
    sys.exit('FAIL: could not make the test Portfolio:\n' + r.stderr[-2000:])

with socket.socket() as s:
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
block = 'http://127.0.0.1:9'
log = open(os.path.join(TMP, 'server.log'), 'w')
proc = subprocess.Popen([sys.executable, '-X', 'utf8', '-B', os.path.join(ROOT, 'tools', 'serve_offline.py')], cwd=ROOT,
                        env=dict(os.environ, OFFLINE_PORT=str(port), OFFLINE_PF_DATA=data, TMPDIR=TMP, HTTP_PROXY=block,
                                 OFFLINE_SECRETS_DIR=SECRETS, HTTPS_PROXY=block, http_proxy=block, https_proxy=block),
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
    sys.exit('FAIL: the offline copy did not start')

# what is measured in one document (the page, or a frame's): run in that window
MEASURE = r'''(function (phone, outerBg) {
  // colours are read at rest: no transition half-way from the previous scheme
  if (!document.getElementById('looks-still')) document.head.insertAdjacentHTML('beforeend',
    '<style id="looks-still">*, *::before, *::after { transition: none !important; animation: none !important; }</style>');
  const out = {small: [], faint: [], tiny: [], wide: document.documentElement.scrollWidth - document.documentElement.clientWidth};
  const vis = e => { const r = e.getBoundingClientRect(); if (r.width <= 1 || r.height <= 1) return false;   // 1 px: for screen readers only
    return e.checkVisibility({opacityProperty: true, visibilityProperty: true}); };
  const desc = e => { let s = e.tagName.toLowerCase(); if (e.id) s += '#' + e.id;
    const c = (typeof e.className === 'string' ? e.className : '').trim().split(/\s+/).filter(Boolean).slice(0, 2);
    if (c.length) s += '.' + c.join('.');
    const p = e.closest('[id]'); if (p && p !== e) s = '#' + p.id + ' ' + s; return s; };
  const rgb = c => {                                // computed colour -> [r, g, b, a], 0..255
    let m = c.match(/^rgba?\(([^)]+)\)/);
    if (m) { const v = m[1].split(/[\s,\/]+/).filter(Boolean).map(Number); return [v[0], v[1], v[2], v[3] == null ? 1 : v[3]]; }
    m = c.match(/^color\(srgb ([^)]+)\)/);
    if (m) { const v = m[1].split(/[\s\/]+/).filter(Boolean).map(Number); return [v[0] * 255, v[1] * 255, v[2] * 255, v[3] == null ? 1 : v[3]]; }
    return null; };
  const over = (top, bot) => { const a = top[3]; return [0, 1, 2].map(i => top[i] * a + bot[i] * (1 - a)).concat(1); };
  const lum = c => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const bgOf = e => {                               // the solid colour behind e, or null (a picture, a gradient)
    const layers = [];
    for (let p = e; p; p = p.parentElement) {
      const s = getComputedStyle(p);
      if (s.backgroundImage && s.backgroundImage !== 'none') return null;
      const c = rgb(s.backgroundColor);
      if (c && c[3] > 0) { layers.push(c); if (c[3] >= 1) break; }
    }
    let base = layers.length && layers[layers.length - 1][3] >= 1 ? layers.pop() : rgb(outerBg);
    while (layers.length) base = over(layers.pop(), base);
    return base; };
  const faded = e => { for (let p = e; p; p = p.parentElement) if (+getComputedStyle(p).opacity < 1) return true; return false; };
  for (const e of document.body.querySelectorAll('*')) {
    if (e.closest('svg, [aria-hidden="true"], script, style, option')) continue;
    const own = [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
    if (!own || !vis(e)) continue;
    const s = getComputedStyle(e), fs = parseFloat(s.fontSize), d = desc(e), t = e.textContent.trim().slice(0, 30);
    if (fs < 1) continue;                           // text hidden on purpose (an icon-only button on a phone)
    if (fs < 13) out.small.push([d, fs, t]);
    if (e.disabled || e.closest(':disabled') || faded(e)) continue;
    const bg = bgOf(e), fg = rgb(s.color);
    if (!bg || !fg) continue;
    const r = ratio(fg[3] < 1 ? over(fg, bg) : fg, bg);
    const big = fs >= 24 || (fs >= 18.66 && +s.fontWeight >= 700);
    if (r < (big ? 3 : 4.5)) out.faint.push([d, Math.round(r * 100) / 100, t]);
  }
  if (phone) for (const e of document.querySelectorAll('.k-btn, .k-chip, .k-tab, .k-select, .k-find, .k-icon, .k-seg button')) {
    if (!vis(e)) continue;
    const h = e.getBoundingClientRect().height, need = e.matches('.k-seg button') ? 40 : 44;
    if (h < need - 0.5) out.tiny.push([desc(e), Math.round(h), (e.textContent || '').trim().slice(0, 20)]);
  }
  return JSON.stringify(out);
})'''

p = cdp.Page(1400, 1000)
atexit.register(p.close)


def frames_ready():
    return p.eval("(() => { const f = document.getElementById('pfFrame'); return !f || !f.contentDocument || f.contentDocument.readyState === 'complete'; })()")


found = {}        # (rule, page, element) -> {looks}, worst value, text


def note(rule, page, where, val, text, look):
    k = (rule, page, where)
    v = found.setdefault(k, {'looks': set(), 'val': val, 'text': text})
    v['looks'].add(look)
    if (rule == 'faint' and val < v['val']) or (rule != 'faint' and val > v['val']):
        v['val'] = val


p.goto(BASE + '/', 3)
p.eval("sessionStorage.setItem('cs2t_fr_closed', '1'); localStorage.setItem('cs2t_keys_setup_seen', '1'); 1")
for w, h, phone in WIDTHS:
    p.size(w, h, 2 if phone else 1, phone)
    p.goto(BASE + '/', 5)
    p.eval("typeof frClose === 'function' && frClose(true); 1")
    for page in PAGES:
        p.eval(f"showTab('{page}'); 1")
        p.pump(4 if page.startswith('pf_') or page == 'settings' else 2.5)
        for _ in range(20):
            if frames_ready():
                break
            p.pump(0.5)
        for pal, theme in LOOKS:
            look = f'{pal}/{theme}@{w}'
            p.eval(f"setPalette('{pal}'); document.documentElement.setAttribute('data-theme', '{theme}'); 1")
            p.pump(0.4)
            outer = p.eval("getComputedStyle(document.body).backgroundColor")
            res = [('', json.loads(p.eval(f"{MEASURE}({json.dumps(phone)}, {json.dumps(outer)})")))]
            for fid in ('pfFrame', 'setFrame'):
                fw = f"(document.getElementById('{fid}') && document.getElementById('{fid}').offsetParent && document.getElementById('{fid}').contentWindow)"
                if p.eval(f"!!{fw}"):
                    r = p.eval(f"{fw}.eval({json.dumps(MEASURE)})({json.dumps(phone)}, {json.dumps(outer)})")
                    if r:
                        res.append((fid + ' ', json.loads(r)))
            for pre, m in res:
                if m['wide'] > 0:
                    note('wide', page, pre + 'page', m['wide'], '', look)
                for d, fs, t in m['small']:
                    note('small', page, pre + d, -fs, t, look)
                for d, ra, t in m['faint']:
                    note('faint', page, pre + d, ra, t, look)
                for d, hh, t in m['tiny']:
                    note('tiny', page, pre + d, -hh, t, look)
    print(f'  measured at {w} px')

p.size(1400, 1000)
errs = [e for e in p.events if e[0] in ('exception', 'console.error')]
WHAT = {'wide': 'scrolls sideways by {}px', 'small': 'text at {}px', 'faint': 'contrast {}:1', 'tiny': '{}px tall'}
for (rule, page, where), v in sorted(found.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2])):
    looks = sorted(v['looks'])
    val = abs(v['val']) if rule != 'faint' else v['val']
    print(f"  FAIL {page}: {where} {WHAT[rule].format(val)} \"{v['text']}\" in {len(looks)} of {len(LOOKS) * len(WIDTHS)} looks"
          f" (e.g. {', '.join(looks[:3])})")
for e in errs[:5]:
    print('  FAIL script error:', str(e)[:200])
n = len(found) + len(errs)
print()
print('every page reads well in every look' if not n else f'{n} FAILED')
sys.exit(1 if n else 0)
