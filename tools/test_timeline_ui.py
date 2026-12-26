#!/usr/bin/env python3
"""The Changes rework (20 Oct 2026): the Timeline and Graphs tabs in a real
browser (headless Chromium through tools/cdp.py) against the offline copy
(tools/serve_offline.py: network blocked, throwaway data).

The copy holds two accounts with 60 Steam Market purchases, 3 sales, a trade,
a case opened and a copy that left unexplained (answered by itself). Checks:
  * Changes opens on the Timeline: days, newest first, item lines, money in
    green and out in red;
  * the kind chips, the search and the account filter narrow the list;
    "Show more" loads the next 50;
  * tapping a trade shows both sides valued now and on the day, with the
    verdict; tapping an item there shows its price chart (buy and sell marks),
    its history and its copies; Escape closes it;
  * Graphs: the totals, money in and out and profit per month as bars, the
    portfolio's value, most traded;
  * platform step 4 (20 Oct 2026): Changes has only Timeline and Graphs, no
    badge (nor Home's "Needs you" card); the category, in or out and "with a
    price only" filters narrow the list; an event's window says each item's
    price that day (the marketplace named) apart from today's, an estimate;
    a copy's answer made by itself says "Answered automatically", Undo
    brings its answers back, and the one you pick is yours;
  * the price flags are in Settings -> Data checks;
  * in the new look (the Portfolio framed) Changes opens on the Timeline too;
  * at 360 and 390 px: no sideways scroll, 44 px chips, rows and buttons, the
    item window fits the screen;
  * no script errors.

    python -X utf8 tools/test_timeline_ui.py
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

TMP = tempfile.mkdtemp(prefix='tlui-')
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

SEED = r'''
import json, sys, time
sys.path.insert(0, sys.argv[1])
from core import db, vault
A, B = sys.argv[2], sys.argv[3]
db.init()
vault.ensure()
now = int(time.time()) // 60 * 60
DAY = 86400
c = db.connect()
with c:
    for sid, name, cur in ((A, 'main account', 1), (B, 'second account', 0)):
        c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                  "VALUES (?, ?, 'active', ?, 1, 1)", (sid, name, cur))
    for i in range(60):
        c.execute("INSERT INTO market_purchases (steamid, purchaseid, asset_id, bought_ts, market_hash_name, paid_amount, "
                  "paid_currency, fetched_ts) VALUES (?, ?, ?, ?, 'Revolution Case', 88, 'GBP', 1)",
                  (A if i % 3 else B, f'p{i}', f'a{i}', now - DAY - i * 3 * DAY))
    for i, (name, pence) in enumerate((('AK-47 | Redline (Field-Tested)', 1200), ('Fracture Case', 40),
                                      ('Revolution Case', 95))):
        c.execute("INSERT INTO market_sales (steamid, purchaseid, listingid, sold_ts, market_hash_name, received_amount, "
                  "received_currency, buyer_paid, buyer_currency, fetched_ts) VALUES (?, ?, ?, ?, ?, ?, 'GBP', ?, 'GBP', 1)",
                  (A, f's{i}', f'l{i}', now - 2 * DAY - i * 40 * DAY, name, pence, pence + 10))
    c.execute("INSERT INTO inv_events (steamid, event_ts, kind, description, items_out, items_in, dedup_key, fetched_ts) "
              "VALUES (?, ?, 'trade', 'You traded with Bob', ?, ?, 'k1', 1)",
              (A, now - 3600, json.dumps(['Revolution Case', 'Revolution Case']), json.dumps(['Glock-18 | Fade (Factory New)'])))
    c.execute("INSERT INTO inv_events (steamid, event_ts, kind, description, items_out, items_in, dedup_key, fetched_ts) "
              "VALUES (?, ?, 'container_opened', 'Unlocked a container', ?, ?, 'k2', 1)",
              (B, now - 7200, json.dumps(['Revolution Case', 'Revolution Case Key']), json.dumps(['SCAR-20 | Fragments (Field-Tested)'])))
    hid = c.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, buy_price, buy_currency, "
                    "created_at, updated_at) VALUES (?, 'Revolution Case', 'Revolution Case', 0, 'draft', 0.5, 'GBP', 1, 1)",
                    (A,)).lastrowid
    for i in range(3):
        c.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, float, first_seen_at, last_seen_at) "
                  "VALUES (?, ?, ?, 1, NULL, ?, ?)", (A, f'rc{i}', hid, now - 10 * DAY, now))
    for d in range(30):
        day = time.strftime('%Y-%m-%d', time.gmtime(now - d * DAY))
        for name, p in (('Revolution Case', 0.6 + d * 0.01), ('Glock-18 | Fade (Factory New)', 900 - d)):
            c.execute("INSERT INTO price_daily (market_hash_name, source, kind, win, day, open, close, min, max, median, "
                      "count, currency, volume, first_ts, last_ts) VALUES (?, 'skinport', 'sale_agg', '7d', ?, ?, ?, ?, ?, ?, "
                      "1, 'GBP', 5, ?, ?)", (name, day, p, p, p, p, p, now - d * DAY, now - d * DAY))
    c.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, last_seen_at) "
              "VALUES (?, 'lost1', ?, 0, ?, ?)", (A, hid, now - 9000, now - 9000))
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, last_seen_at, cls, "
              "status) VALUES (?, 'lost1', ?, 'Revolution Case', 'gone', ?, ?, 'unexplained', 'open')",
              (A, hid, now - 5000, now - 9000))
    # one of the two cases the trade gave away (Steam's history explains it)
    c.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, float, paint_seed, first_seen_at, "
              "last_seen_at, cost, cost_currency, cost_source) VALUES (?, 'given1', ?, 0, NULL, NULL, ?, ?, 0.5, 'GBP', "
              "'market')", (A, hid, now - 20 * DAY, now - 4000))
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, last_seen_at, cls, "
              "evidence, status) VALUES (?, 'given1', ?, 'Revolution Case', 'gone', ?, ?, 'traded', ?, 'open')",
              (A, hid, now - 3000, now - 4000, json.dumps({'source': 'inventory_history', 'kind': 'trade',
                                                           'at': now - 3600, 'steam_says': 'You traded with Bob'})))
from portfolio import auto_answers, holdings
c = db.connect()
with c:
    holdings.recount(c, A)
c.close()
auto_answers.apply_open()              # on for good: what was open is answered by itself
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

p = cdp.Page(1400, 1000)
atexit.register(p.close)


def wait(expr, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if p.eval(expr):
            return True
        p.pump(0.25)
    return False


def text(sel):
    return p.eval(f"(document.querySelector({json.dumps(sel)}) || {{}}).innerText || ''")


p.goto(BASE + '/pf/#changes', 2)
p.eval("localStorage.clear(); 1")
p.goto(BASE + '/pf/#changes', 4)

print('the Timeline')
chk('Changes opens on the Timeline', wait("document.querySelectorAll('.tl-ev').length > 0", 30)
    and p.eval("document.querySelector('#chTabs [data-ch-tab=\"timeline\"]').getAttribute('aria-selected') === 'true'"))
heads = p.eval("[...document.querySelectorAll('.tl-dayhead')].map(h => h.innerText)")
chk('days, newest first', heads and len(heads) >= 2, heads[:3] if heads else heads)
first = text('.tl-ev')
chk("the newest is the trade: what went out and what came in", 'Revolution Case ×2 → Glock-18 | Fade (Factory New)' in first, first)
chk('money out is red, money in green', p.eval("!!document.querySelector('.tl-amt.down') && !!document.querySelector('.tl-amt.up')"))
chk('50 at a time, with Show more', p.eval("document.querySelectorAll('.tl-ev').length") == 50 and '(50 of 66)' in text('#tlMore'),
    text('#tlMore'))
p.eval("document.getElementById('tlMore').click()")
chk('... which loads the rest', wait("document.querySelectorAll('.tl-ev').length === 66 && !document.getElementById('tlMore')"))
p.eval("document.querySelector('[data-tl-kind=\"sell\"]').click()")
chk('the Sold chip shows only sales', wait("document.querySelectorAll('.tl-ev').length === 3")
    and p.eval("[...document.querySelectorAll('.tl-amt')].every(a => a.classList.contains('up'))"))
p.eval("document.querySelector('[data-tl-kind=\"\"]').click()")
wait("document.querySelectorAll('.tl-ev').length === 50")
p.eval("{ const q = document.getElementById('tlQ'); q.value = 'fracture'; q.dispatchEvent(new Event('input')); } 1")
chk('search by item name', wait("document.querySelectorAll('.tl-ev').length === 1 && /Fracture Case/.test(document.querySelector('.tl-ev').innerText)"))
p.eval("{ const q = document.getElementById('tlQ'); q.value = ''; q.dispatchEvent(new Event('input')); } 1")
wait("document.querySelectorAll('.tl-ev').length === 50")
p.eval(f"{{ const s = document.getElementById('tlAcct'); s.value = '{B}'; s.dispatchEvent(new Event('change')); }} 1")
chk('the account filter', wait("document.querySelectorAll('.tl-ev').length === 21"), p.eval("document.querySelectorAll('.tl-ev').length"))
p.eval("{ const s = document.getElementById('tlAcct'); s.value = ''; s.dispatchEvent(new Event('change')); } 1")
wait("document.querySelectorAll('.tl-ev').length === 50")

print('a trade, an item')
p.eval("document.querySelector('.tl-ev').click()")
chk('the trade: both sides with their values', wait("!document.getElementById('tlModal').hidden && /You gave/.test(document.getElementById('tlBody').innerText)"
                                                    " && /You got/.test(document.getElementById('tlBody').innerText)"))
v = text('.tl-verdict')
chk('... and the verdict at today\'s prices and on the day', "at today's prices" in v and 'On the day' in v, v)
p.eval("[...document.querySelectorAll('#tlBody [data-tl-item]')].find(b => /Revolution Case/.test(b.innerText)).click()")
chk('an item: its price chart', wait("/Revolution Case/.test(document.getElementById('tlTitle').innerText) && !!document.querySelector('#tlChart svg')"))
chk('... with marks where copies came in and went out', p.eval("document.querySelectorAll('#tlChart .ch-mark-in').length > 0"
                                                            " && document.querySelectorAll('#tlChart .ch-mark-out').length > 0"))
body = text('#tlBody')
chk('... its history and its copies', 'History' in body and 'Copies (5)' in body and '3 held' in body, body[:300])
p.eval("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'})); 1")
chk('Escape closes it', p.eval("document.getElementById('tlModal').hidden"))

print('Graphs')
p.eval("document.querySelector('[data-ch-tab=\"graphs\"]').click()")
chk('the totals', wait("document.querySelectorAll('.tl-tot').length === 4", 20) and 'Money in' in text('.tl-totals'), text('.tl-totals'))
chk('money in and out, and profit, as bars', p.eval("document.querySelectorAll('svg.tl-bars').length") == 2
    and p.eval("document.querySelectorAll('.tl-bar-in').length > 0 && document.querySelectorAll('.tl-bar-out').length > 0"))
chk("the portfolio's value", p.eval("!!document.querySelector('#tlValue svg')"))
chk('most traded', 'Revolution Case' in text('.tl-top'), text('.tl-top')[:200])

print('only your history (platform step 4)')
chk('three tabs, Timeline, Graphs and To match (UI redesign 2, step 6), and no badge',
    p.eval("[...document.querySelectorAll('#chTabs [data-ch-tab]')].map(b => b.dataset.chTab).join()")
    == 'timeline,graphs,match' and not p.eval("!!document.getElementById('chBadge')"), text('.ch-tabs'))
p.eval("document.querySelector('[data-ch-tab=\"timeline\"]').click()")
wait("document.querySelectorAll('#tlList .tl-ev').length === 50")
p.eval("{ const s = document.getElementById('tlCat'); s.value = 'Skins'; s.dispatchEvent(new Event('change')); } 1")
chk('the category filter: the trade, the opening, the AK sale', wait("document.querySelectorAll('#tlList .tl-ev').length === 3"),
    p.eval("[...document.querySelectorAll('#tlList .tl-ev .tl-line')].map(e => e.innerText)"))
p.eval("{ const s = document.getElementById('tlDir'); s.value = 'out'; s.dispatchEvent(new Event('change')); } 1")
chk('... and went out only', wait("document.querySelectorAll('#tlList .tl-ev').length === 3"))
p.eval("{ const s = document.getElementById('tlCat'); s.value = ''; s.dispatchEvent(new Event('change')); } 1")
p.eval("{ const s = document.getElementById('tlDir'); s.value = ''; s.dispatchEvent(new Event('change')); } 1")
p.eval("{ const s = document.getElementById('tlPriced'); s.checked = true; s.dispatchEvent(new Event('change')); } 1")
chk('with a price only: the purchases and sales', wait("document.querySelectorAll('#tlList .tl-ev').length === 50 && "
                                                       "!/Traded|Unlocked|Left/.test(document.getElementById('tlList').innerText)"))
p.eval("{ const s = document.getElementById('tlPriced'); s.checked = false; s.dispatchEvent(new Event('change')); } 1")
wait("/You traded with Bob/.test(document.querySelector('#tlList .tl-ev').innerText)")
p.eval("document.querySelector('#tlList .tl-ev').click()")
chk("the trade's window: each item's price that day, the marketplace named, and today's, an estimate",
    wait("/Price that day \\(Skinport\\)/.test(document.getElementById('tlBody').innerText)")
    and 'Today · estimate' in text('#tlBody'), text('#tlBody')[:400])
ans = text('#tlAnswers')
chk('the copy it gave away: "Answered automatically", traded, with Undo', 'Answered automatically' in ans
    and 'Traded' in ans and p.eval("!!document.querySelector('#tlAnswers [data-tl-undo]')"), ans)
chk('... and the copy itself: its cost, gone', 'Each copy' in text('#tlBody') and 'no longer held' in text('#tlBody'))
p.eval("document.querySelector('#tlAnswers [data-tl-undo]').click()")
chk('Undo: the answers to choose', wait("/Not answered/.test(document.getElementById('tlAnswers').innerText) && "
                                        "!!document.querySelector('#tlAnswers [data-tl-action=\"used\"]')"), text('#tlAnswers'))
p.eval("document.querySelector('#tlAnswers [data-tl-action=\"traded\"]').click()")
chk('... the one picked is yours', wait("/Your answer/.test(document.getElementById('tlAnswers').innerText)"), text('#tlAnswers'))
p.eval("document.querySelector('[data-tl-close]').click()")

print('the price flags, in Settings')
p.goto(BASE + '/pf/#settings', 3)
chk('Data checks has a Prices to check tab', wait("!!document.querySelector('[data-dc-tab=\"prices\"]')", 20))
p.eval("document.querySelector('[data-dc-tab=\"prices\"]').click()")
chk('... listing the flags (or saying none are open)', wait("/open/.test(document.getElementById('dcCard').innerText) && "
                                                            "!!document.querySelector('#dcCard .fl-sum')"), text('#dcCard')[:200])
p.goto(BASE + '/pf/#changes', 3)
wait("document.querySelectorAll('.tl-ev').length > 0", 20)

print('phone sizes')
for w in (360, 390):
    p.size(w, 800, 2, True)
    p.eval("document.querySelector('[data-ch-tab=\"timeline\"]').click()")
    wait("document.querySelectorAll('#tlBox .tl-ev').length > 0")
    m = p.eval("[document.documentElement.scrollWidth, document.documentElement.clientWidth,"
               " Math.min(...[...document.querySelectorAll('#tlBox [data-tl-kind], #tlBox .tl-ev, #tlMore')].map(b => b.getBoundingClientRect().height))]")
    chk(f'at {w} px the Timeline has no sideways scroll, 44 px chips and rows', m and m[0] <= m[1] and m[2] >= 44, m)
    p.eval("document.querySelector('#tlBox .tl-ev').click()")
    wait("!document.getElementById('tlModal').hidden && !!document.querySelector('#tlBody [data-tl-item]')")
    p.eval("document.querySelector('#tlBody [data-tl-item]').click()")
    wait("!!document.querySelector('#tlChart svg')")
    m = p.eval("(() => { const b = document.querySelector('.tl-box').getBoundingClientRect();"
               " return [b.left >= 0 && b.right <= innerWidth, document.querySelector('.tl-box').scrollWidth <= document.querySelector('.tl-box').clientWidth,"
               " document.querySelector('[data-tl-close]').getBoundingClientRect().height]; })()")
    chk(f'at {w} px the item window fits, a 44 px Close', m and m[0] and m[1] and m[2] >= 44, m)
    p.eval("document.querySelector('[data-tl-close]').click(); document.querySelector('[data-ch-tab=\"graphs\"]').click()")
    wait("document.querySelectorAll('svg.tl-bars').length === 2")
    m = p.eval("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
    chk(f'at {w} px Graphs has no sideways scroll', m and m[0] <= m[1], m)
p.size(1400, 1000)

print('the new look')
p.goto(BASE + '/', 2)
p.eval("localStorage.setItem('cs2t_keys_setup_seen', '1'); localStorage.setItem('ch.tab2', 'timeline'); 1")
p.goto(BASE + '/', 4)
p.eval("showTab('pf_changes'); 1")
chk('Changes in the new look opens on the Timeline', wait(
    "(() => { const f = document.getElementById('pfFrame'); const d = f && f.contentDocument;"
    " return !!(d && d.querySelectorAll('.tl-ev').length); })()", 30))
chk('... the sidebar shows no count on Changes, and Home has no "Needs you" card',
    not p.eval("!!document.getElementById('pfChBadge') || !!document.getElementById('hmNeeds')"))

SHOTS = sys.argv[sys.argv.index('--shots') + 1] if '--shots' in sys.argv else None
if SHOTS:                                   # for a look: the Timeline and an event's window (platform step 4)
    os.makedirs(SHOTS, exist_ok=True)
    for theme in ('dark', 'light'):
        for w, h, mob in ((1400, 1000, False), (390, 844, True)):
            p.size(w, h, 2 if mob else 1, mob)
            p.goto(BASE + '/pf/#changes', 3)
            p.eval(f"document.documentElement.setAttribute('data-theme', '{theme}'); 1")
            wait("document.querySelectorAll('#tlList .tl-ev').length > 0", 20)
            p.pump(1)
            p.screenshot(os.path.join(SHOTS, f'timeline-{theme}-{w}.png'))
            p.eval("[...document.querySelectorAll('#tlList .tl-ev')].find(e => /traded with Bob/.test(e.innerText)).click()")
            wait("!!document.getElementById('tlAnswers')")
            p.pump(1)
            p.screenshot(os.path.join(SHOTS, f'event-{theme}-{w}.png'))
            p.eval("document.getElementById('tlAnswers').scrollIntoView(); 1")
            p.pump(1)
            p.screenshot(os.path.join(SHOTS, f'event-answers-{theme}-{w}.png'))
            p.eval("document.querySelector('[data-tl-close]').click(); 1")
    p.size(1400, 1000)

errs = [e for e in p.events if e[0] == 'exception']
chk('no script errors', not errs, json.dumps(errs)[:600])

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
