#!/usr/bin/env python3
"""Platform redesign, step 3 (20 Oct 2026): the Portfolio's "How you got
them", "No cost yet" and each copy's cost, in a real browser (headless
Chromium through tools/cdp.py) against the offline copy (tools/serve_offline.py:
network blocked, throwaway data).

Checks:
  * the Unboxings item is gone from the sidebar; a link or a saved tab to it
    (the tracker's pf_unboxings, the Portfolio's #unboxings) opens the
    Portfolio on How you got them, with Portfolio lit in the sidebar;
  * the Holdings / How you got them switch shows inside the tracker; the
    groups show their six ribbons and items; "Every opening, trade-up and
    token" loads the openings history when opened;
  * No cost yet: at the bottom of Holdings, folded, with no count anywhere
    (its title, the "needs you" line); opened, it lists what has no cost;
    a typed cost takes the item off the list;
  * a holding's row says what its copies cost, by where from ("1 Token @");
    the item window lists each copy with its cost; setting every copy asks
    first over a recorded cost (Cancel changes nothing); "Use exact costs"
    takes the recorded costs kept beside yours;
  * at 360 and 390 px: no sideways scroll, 44 px controls; no script errors.

    python -X utf8 tools/test_portfolio_howgot.py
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

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


if not cdp.available():
    print('  skip: no chromium')
    sys.exit(0)

TMP = tempfile.mkdtemp(prefix='howgot-ui-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
A = '76561198000000001'
data = os.path.join(TMP, 'data')
os.makedirs(os.path.join(data, 'portfolio'))
src = sqlite3.connect(f'file:{os.path.join(ROOT, "cs2tracker.db")}?mode=ro', uri=True)
dst = sqlite3.connect(os.path.join(data, 'cs2tracker.db'))
src.backup(dst)
src.close()
dst.close()

SEED = r'''
import sys, time
sys.path.insert(0, sys.argv[1])
from core import db
A = sys.argv[2]
db.init()
now = int(time.time()); c = db.connect()
with c:
    c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
              "VALUES (?, 'main account', 'active', 1, 1, 1)", (A,))
    from portfolio import holdings
    def H(name, price):
        hid = holdings.holding_for(c, A, name, now)
        c.execute("UPDATE holdings SET type='Base Grade Container' WHERE id=?", (hid,))
        c.execute("INSERT INTO price_points (market_hash_name, source, kind, win, ts, price, currency, quantity) "
                  "VALUES (?, 'skinport', 'ask', NULL, ?, ?, 'GBP', 5)", (name, now - 600, price))
        return hid
    tk, mk, nc = H('Token Sticker', 0.10), H('Market Case', 0.80), H('No Cost Case', 0.40)
    for aid, hid, cost, srcv, found in (('t1', tk, 0.0075, 'token', None), ('t2', tk, 0.01, 'workbook', 0.0075),
                                        ('t3', tk, 0.01, 'workbook', None), ('m1', mk, 0.5, 'market', None),
                                        ('n1', nc, None, None, None), ('n2', nc, None, None, None)):
        c.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, last_seen_at, cost, "
                  "cost_currency, cost_source, found_cost, found_currency, found_source) VALUES (?,?,?,1,1,1,?,?,?,?,?,?)",
                  (A, aid, hid, cost, 'GBP' if cost is not None else None, srcv, found, 'GBP' if found else None,
                   'token' if found else None))
    holdings.recount(c, A, now)
c.close()
db.set_setting('prices.skinport.prices.last', now)
'''
r = subprocess.run([sys.executable, '-X', 'utf8', '-I', '-c', SEED, os.path.join(ROOT, 'portfolio'), A],
                   env=dict(os.environ, TRACK2P_DATA=os.path.join(data, 'portfolio'),
                            CS2T_SECRETS_DIR=os.path.join(TMP, 'seed-secrets')),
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
                                 HTTPS_PROXY=block, http_proxy=block, https_proxy=block),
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

p = cdp.Page(1400, 1000)
atexit.register(p.close)


def wait(expr, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if p.eval(expr):
            return True
        p.pump(0.25)
    return False


def fe(expr):
    """Evaluate inside the framed Portfolio app (same origin)."""
    return p.eval("(() => { const f = document.getElementById('pfFrame'); const w = f && f.contentWindow;"
                  f" if (!w || !w.document) return null; return w.eval({json.dumps('(' + expr + ')')}); }})()")


def fwait(expr, seconds=20):
    return wait("(() => { const f = document.getElementById('pfFrame'); const w = f && f.contentWindow;"
                f" if (!w || !w.document) return false; try {{ return !!w.eval({json.dumps('(' + expr + ')')}); }}"
                " catch (e) { return false; } })()", seconds)


def ftext(sel):
    return fe(f"(document.querySelector({json.dumps(sel)}) || {{}}).innerText || ''")


p.goto(BASE + '/', 2)
p.eval("localStorage.setItem('cs2t_keys_setup_seen', '1'); 1")
p.goto(BASE + '/', 4)

print('the Unboxings item is gone; its links open How you got them')
chk('no Unboxings in the sidebar', not p.eval("!!document.querySelector('.tab[data-tab=\"pf_unboxings\"]')"))
p.eval("showTab('pf_unboxings'); 1")
chk('a saved tab or link to it: the Portfolio, on How you got them', fwait(
    "document.querySelector('[data-pf-view=\"howgot\"][aria-selected=\"true\"]') && !!document.querySelector('#hgBox .hg-group')", 30))
chk('... with Portfolio lit in the sidebar', p.eval("document.querySelector('.tab.active').dataset.tab") == 'pf_portfolio')
chk('the Holdings / How you got them switch shows inside the tracker', fe(
    "getComputedStyle(document.querySelector('.pf-views')).display !== 'none'"))

print('How you got them')
groups = fe("[...document.querySelectorAll('#hgBox .hg-group .hg-title')].map(e => e.textContent).join()")
chk('a group per Origin', groups == 'Steam Market,Tokens,Not recorded', groups)
fe("document.querySelector('.hg-group[data-hg=\"token\"]').open = true")
t = ftext('.hg-group[data-hg="token"]')
chk('... with its six ribbons and its items', 'Total spent' in t and 'Copies' in t and 'ROI' in t and 'Token Sticker' in t, t[:300])
fe("document.getElementById('hgHist').open = true")
chk('every opening, trade-up and token loads when opened', fwait("!!document.querySelector('#ubBox .ub-tabs')", 20))

print('No cost yet, at the bottom of Holdings')
fe("document.querySelector('[data-pf-view=\"holdings\"]').click()")
chk('there, folded', fwait("document.getElementById('pfNoCost') && !document.getElementById('pfNoCost').open"))
title = ftext('#pfNoCost > summary')
chk('no count in its title', title.strip() == 'No cost yet', title)
chk('... and no "needs you" line to count it in (platform step 4)', fe("!document.getElementById('pfNeeds')"))
fe("document.getElementById('pfNoCost').open = true")
chk('opened, it lists what has no cost', fwait("/No Cost Case/.test(document.getElementById('pfNoCostBody').innerText)"))
fe("document.querySelector('#pfNoCostBody [data-nc-input]').value = '0.35'")
fe("document.querySelector('#pfNoCostBody [data-nc-set]').click()")
chk('a typed cost takes it off the list', fwait("/Every copy you hold has a cost/.test((document.getElementById('pfNoCostBody') "
                                               "|| {}).innerText || '') || !document.getElementById('pfNoCost')"))

print('what each copy cost')
# 21 Oct 2026: priced on the primary (Skinport), these sub-£1 items sit in the small holdings' fold: open it
fe("document.querySelector('[data-pf-small][aria-expanded=\"false\"]') && document.querySelector('[data-pf-small]').click()")
fwait("[...document.querySelectorAll('.pu-row')].some(r => /Token Sticker/.test(r.innerText))")
row = fe("[...document.querySelectorAll('.pu-row')].find(r => /Token Sticker/.test(r.innerText)).innerText")
chk("the row says what its copies cost, by where from", '1 Token @ £0.0075' in (row or '') and '2 5 Aug workbook @ £0.01' in (row or '') and '£0.0100' not in (row or ''),
    row)
fe("[...document.querySelectorAll('.pu-row')].find(r => /Token Sticker/.test(r.innerText)).click()")
chk('the item window lists each copy with its cost', fwait("document.querySelectorAll('#chCopies .pf-cp-row').length === 3"))
t = ftext('#chCopies')
chk('... the recorded cost beside yours, with "Use exact costs"', 'Recorded: £0.0075 (Token)' in t and 'Use exact costs' in t, t[:400])
fe("document.getElementById('cpAll').value = '0.02', document.querySelector('[data-cp-allset]').click()")
chk('setting every copy asks first over a recorded cost', fwait("/have a recorded cost/.test(document.getElementById('chCopies').innerText)"))
fe("document.querySelector('[data-cp-no]').click()")
chk('... Cancel changes nothing', fwait("!/have a recorded cost/.test(document.getElementById('chCopies').innerText)")
    and '£0.0075' in ftext('#chCopies'))
fe("document.querySelector('[data-cp-found]').click()")
chk('"Use exact costs" takes the recorded one', fwait("!document.querySelector('[data-cp-found]') && "
                                                     "/2 Token @ £0.0075/.test(document.getElementById('chCopies').innerText)"),
    ftext('#chCopies')[:300])
cps = json.loads(DIRECT.open(BASE + '/pf/api/holdings').read())['data']['holdings']
tk = next(h for h in cps if h['market_hash_name'] == 'Token Sticker')
chk('... and the Portfolio follows', [(b['label'], b['n']) for b in tk['cost_breakdown']] == [('Token', 2), ('5 Aug workbook', 1)],
    tk['cost_breakdown'])

for w in (360, 390):
    p.size(w, 800, 2, True)
    fe("document.querySelector('[data-ch-close]') && document.querySelector('[data-ch-close]').click()")
    fe("document.querySelector('[data-pf-view=\"holdings\"]').click()")
    fwait("!!document.querySelector('.pu-row')")
    fe("[...document.querySelectorAll('.pu-row')].find(r => /Token Sticker/.test(r.innerText)).click()")
    fwait("document.querySelectorAll('#chCopies .pf-cp-row').length === 3")
    p.pump(1.5)
    m = fe("[document.documentElement.scrollWidth, document.documentElement.clientWidth, Math.min(...[...document."
           "querySelectorAll('#chCopies .btn')].map(b => b.getBoundingClientRect().height))]")
    chk(f'at {w} px the copies fit, 44 px buttons', m and m[0] <= m[1] and m[2] >= 44, m)
    fe("document.querySelector('[data-ch-close]').click()")
    fe("document.querySelector('[data-pf-view=\"howgot\"]').click()")
    fwait("!!document.querySelector('#hgBox .hg-group')")
    fe("document.querySelectorAll('.hg-group').forEach(d => d.open = true)")
    p.pump(1)
    m = fe("[document.documentElement.scrollWidth, document.documentElement.clientWidth, Math.min(...[...document."
           "querySelectorAll('.hg-group > summary, .pf-views button')].map(b => b.getBoundingClientRect().height))]")
    chk(f'at {w} px How you got them fits, 44 px targets', m and m[0] <= m[1] and m[2] >= 44, m)
p.size(1400, 1000)

print('the Portfolio on its own: #unboxings opens How you got them')
p.goto(BASE + '/pf/#unboxings', 3)
chk('How you got them, at #portfolio', wait("location.hash === '#portfolio' && !!document.querySelector('[data-pf-view=\"howgot\"][aria-selected=\"true\"]')", 20),
    p.eval("location.hash"))

SHOTS = sys.argv[sys.argv.index('--shots') + 1] if '--shots' in sys.argv else None
if SHOTS:                                   # for a look: How you got them, No cost yet, the copies
    os.makedirs(SHOTS, exist_ok=True)
    p.goto(BASE + '/', 3)
    for theme in ('dark', 'light'):
        p.eval(f"document.documentElement.setAttribute('data-theme', '{theme}'); typeof pfSyncTheme === 'function' && pfSyncTheme(); 1")
        for w, h, mob in ((1400, 1000, False), (390, 844, True)):
            p.size(w, h, 2 if mob else 1, mob)
            p.eval("showTab('pf_portfolio'); 1")
            fwait("!!document.querySelector('.pf-views')", 30)
            fe("document.querySelector('[data-pf-view=\"howgot\"]').click()")
            fwait("!!document.querySelector('#hgBox .hg-group')")
            fe("document.querySelector('.hg-group').open = true, document.getElementById('hgBox').scrollIntoView()")
            p.pump(1.5)
            p.screenshot(os.path.join(SHOTS, f'howgot-{theme}-{w}.png'))
            fe("document.querySelector('[data-pf-view=\"holdings\"]').click()")
            fwait("!!document.querySelector('.pu-row')")
            fe("[...document.querySelectorAll('.pu-row')].find(r => /Token Sticker/.test(r.innerText)).click()")
            fwait("document.querySelectorAll('#chCopies .pf-cp-row').length === 3")
            fe("document.getElementById('chCopies').scrollIntoView()")
            p.pump(1.5)
            p.screenshot(os.path.join(SHOTS, f'copies-{theme}-{w}.png'))
            fe("document.querySelector('[data-ch-close]').click()")
    p.size(1400, 1000)

errs = [e for e in p.events if e[0] == 'exception']
chk('no script errors', not errs, json.dumps(errs)[:600])

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
