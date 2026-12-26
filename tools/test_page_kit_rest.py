#!/usr/bin/env python3
"""22 Oct 2026 (owner): UI redesign 2, step 6 -- the last pages on the shared
parts, and the tidy-up (.scratch/ui-redesign-2/plan.md).

In a real browser (headless Chromium through tools/cdp.py, the offline app
with a small made-up Portfolio):
  * Historic Purchases (in the Portfolio's frame): the shared title bar with
    Read inventories now, four number cards (Events, Bought, Sold, To match),
    then one list with Timeline | Graphs | To match as tabs. The Timeline's
    filter bar is the shared one (search, menus, kinds as chips); Graphs'
    totals are number cards; To match is the matching (its count on the tab
    and the card, which opens it). An event opens as a panel from the right,
    and Escape closes it;
  * Tokens: four number cards and one line of the rest, then one list whose
    tabs are the item kinds and Purchases;
  * Price History: four number cards (what is stored), the filter bar, the
    recent look-ups as chips, one list; a row opens the item panel;
  * Patterns: four number cards that set the Data filter, the filter bar
    (search, categories as chips, menus, Cards | Showcase), one list;
  * none of the old parts is left: the three segmented-switch versions, the
    old page titles, the Portfolio's .modal, the old summary boxes;
  * every switch says which one is on (aria-pressed / aria-selected);
  * Underpriced on Skinport no longer says "no trade hold"; the Steam
    accounts card says how sign-ins are kept on this computer (not Windows);
  * the Portfolio on its own (/pf/, not framed) has the shared parts too;
  * 360 px: nothing scrolls sideways on the four pages; no script errors.

    python -X utf8 tools/test_page_kit_rest.py
"""
import atexit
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

TMP = tempfile.mkdtemp(prefix='kitrest-')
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

# two accounts; Steam Market buys and sales, a trade and an opening (the
# Timeline); one Token purchase and four Redemptions (Tokens)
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
    for i in range(12):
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
    c.execute("INSERT INTO token_purchases (steamid, purchased_at, description, amount, currency, quantity, tournament, "
              "dedup_key, recorded_at) VALUES (?, ?, 'Counter-Strike 2 1,000 Cologne 2026 Tokens', 7.53, 'GBP', 1000, "
              "'Cologne 2026', 'p1', 1)", (A, now - 40 * DAY))
    for k, name in enumerate(('Sticker | Vitality (Holo) | Cologne 2026', 'Sticker | Vitality (Holo) | Cologne 2026',
                              'Sticker | FaZe Clan | Cologne 2026', 'Sticker | FaZe Clan | Cologne 2026')):
        c.execute("INSERT INTO token_redemptions (steamid, asset_id, transaction_date, item_description, tokens, "
                  "action, balance_after, tournament, recorded_at) VALUES (?,?,?,?,-4,'Purchased',?, 'Cologne 2026', 1)",
                  (A, f'tk{k}', now - (30 - k) * DAY, name, 1000 - 4 * (k + 1)))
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


def wait(expr, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        if p.eval(expr) is True:
            return True
        p.pump(0.25)
    return False


FD = "document.getElementById('pfFrame').contentDocument"
# the old parts step 6 removes: the three segmented-switch versions, the old
# page titles and summary boxes, the Portfolio's .modal and tab strips
OLD = ('.seg-toggle, .vol-toggle, .vol-btn, .seg, .pu-seg, .page-head, .panel-head, .modal, .modal-box, '
       '.ub-tabs-wrap, .tl-row2, .tl-chips, .stat, .pf-summary, .hs-card, .archive-filters, .pcat')

p.goto(BASE + '/', 3)
p.eval("sessionStorage.setItem('cs2t_fr_closed', '1'); localStorage.setItem('cs2t_keys_setup_seen', '1');"
       " localStorage.removeItem('ch.tab2'); localStorage.removeItem('tk.kind'); 1")
p.goto(BASE + '/', 5)
p.eval("typeof frClose === 'function' && frClose(true); 1")

print('Historic Purchases: title bar, number cards, one list with three tabs')
p.eval("showTab('pf_changes'); 1")
chk('the title bar names it, with Read inventories now', wait(f"!!({FD} && {FD}.querySelector('#tab-changes > header.k-title #chSync.k-btn'))", 30)
    and p.eval(f"{FD}.querySelector('#tab-changes > header.k-title h1').textContent") == 'Historic Purchases')
chk('four number cards: Events, Bought, Sold, To match',
    wait(f"[...{FD}.querySelectorAll('#chCards .k-card .k-k')].map(e => e.textContent).join() === 'Events,Bought,Sold,To match'", 20)
    and wait(f"!/…/.test({FD}.getElementById('chCards').innerText)", 20), p.eval(f"{FD}.getElementById('chCards').innerText"))
chk('... counting the history: 3 sold', p.eval(f"{FD}.querySelectorAll('#chCards .k-card .k-v')[2].textContent") == '3',
    p.eval(f"{FD}.getElementById('chCards').innerText"))
chk('Timeline | Graphs | To match are tabs, Timeline on',
    p.eval(f"[...{FD}.querySelectorAll('#chTabs .k-tab')].map(b => b.dataset.chTab + ':' + b.getAttribute('aria-selected')).join()")
    == 'timeline:true,graphs:false,match:false')
chk('the Timeline is in the one list', wait(f"{FD}.querySelectorAll('#chList #tlList .tl-ev').length > 0", 30))
chk('... under the shared filter bar: search, menus, the kinds as chips',
    p.eval(f"!!{FD}.querySelector('#tlBox .k-filters .k-find #tlQ') && {FD}.querySelectorAll('#tlBox .k-filters .k-select').length >= 4"
           f" && {FD}.querySelectorAll('#tlBox .tl-kinds .k-chip[data-tl-kind]').length >= 7"))
p.eval(f"{FD}.querySelector('#tlBox [data-tl-kind=\"sell\"]').click(); 1")
chk('a kind chip narrows the list and says it is on', wait(f"{FD}.querySelectorAll('#tlList .tl-ev').length === 3", 20)
    and p.eval(f"{FD}.querySelector('#tlBox [data-tl-kind=\"sell\"]').getAttribute('aria-pressed')") == 'true',
    p.eval(f"{FD}.querySelectorAll('#tlList .tl-ev').length"))
p.eval(f"{FD}.querySelector('#tlBox [data-tl-kind=\"\"]').click(); 1")
wait(f"{FD}.querySelectorAll('#tlList .tl-ev').length > 3", 20)
p.eval(f"{FD}.querySelector('#tlList .tl-ev').click(); 1")
chk('an event opens as a panel from the right (the shared dialog part)',
    wait(f"!{FD}.getElementById('tlModal').hidden", 10)
    and p.eval(f"{FD}.getElementById('tlModal').classList.contains('k-dialog') && {FD}.getElementById('tlModal').classList.contains('k-side')")
    and wait(f"(() => {{ const r = {FD}.querySelector('#tlModal .k-dialog-box').getBoundingClientRect();"   # once it has slid in
             f" return Math.abs(r.right - {FD}.documentElement.clientWidth) < 2 && r.top < 2; }})()", 5),
    p.eval(f"(() => {{ const r = {FD}.querySelector('#tlModal .k-dialog-box').getBoundingClientRect();"
           f" return [Math.round(r.left), Math.round(r.right), Math.round(r.top), {FD}.documentElement.clientWidth]; }})()"))
p.eval(f"{FD}.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Escape', bubbles: true}})); 1")
chk('Escape closes it', wait(f"{FD}.getElementById('tlModal').hidden", 5))
p.eval(f"{FD}.querySelector('#chTabs [data-ch-tab=\"graphs\"]').click(); 1")
chk('Graphs: the totals are number cards, then the graphs', wait(f"{FD}.querySelectorAll('#tlBox .tl-totals.k-cards .k-card').length === 4", 20)
    and p.eval(f"{FD}.querySelectorAll('#tlBox .tl-graph').length") == 4)
chk('... and the range is the shared switch, saying which is on',
    p.eval(f"{FD}.querySelectorAll('#tlBox .k-seg [aria-pressed=\"true\"]').length") == 1)
p.eval(f"{FD}.querySelector('#chCards [data-ch-tab=\"match\"]').click(); 1")
chk('the To match card opens the To match tab', wait(f"{FD}.querySelector('#chTabs [data-ch-tab=\"match\"]').getAttribute('aria-selected') === 'true'", 10))
chk('... the matching, with its count on the tab', wait(f"/Nothing to match/.test(({FD}.getElementById('matchCard') || {{}}).innerText || '')", 20)
    and p.eval(f"{FD}.querySelector('#chTabs [data-ch-tab=\"match\"] .k-n').textContent") == '0',
    p.eval(f"({FD}.getElementById('matchCard') || {{}}).innerText"))
p.eval(f"{FD}.querySelector('#chTabs [data-ch-tab=\"timeline\"]').click(); 1")
chk('no old parts in Historic Purchases', p.eval(f"{FD}.querySelectorAll('#tab-changes :is({OLD})').length") == 0,
    p.eval(f"[...{FD}.querySelectorAll('#tab-changes :is({OLD})')].map(e => e.className)"))

print('Tokens: number cards, one line of the rest, one list with tabs')
p.eval("showTab('pf_tokens'); 1")
chk('the title bar, with Read token history now', wait(f"!!{FD}.querySelector('#tab-tokens > header.k-title #tkSync.k-btn')", 30))
chk('four number cards', wait(f"{FD}.querySelectorAll('#tkBody .tk-summary.k-cards .k-card').length === 4", 20)
    and p.eval(f"{FD}.querySelector('#tkBody .tk-summary').innerText.includes('Paid for Tokens')"))
chk('... and one line with the rest (Tokens left, unpaid, what is held, the marketplace)',
    'Tokens left' in (p.eval(f"({FD}.querySelector('#tkBody .tk-facts') || {{}}).innerText") or ''))
tabs = p.eval(f"[...{FD}.querySelectorAll('#tkBody .tk-tabs .k-tab')].map(b => b.dataset.tkKind + ':' + b.getAttribute('aria-selected'))")
chk('the item kinds and Purchases are tabs, the first kind on', tabs and tabs[0].endswith(':true') and 'purchases:false' in tabs, tabs)
chk('... over one list of the tournament groups', p.eval(f"{FD}.querySelectorAll('#tkBody .tk-list .tk-group').length") >= 1)
p.eval(f"{FD}.querySelector('#tkBody [data-tk-kind=\"purchases\"]').click(); 1")
chk('Purchases: the rate you paid, then each purchase',
    wait(f"/The rate you paid/.test({FD}.querySelector('#tkBody .tk-list').innerText) && /Cologne 2026/.test({FD}.querySelector('#tkBody .tk-list').innerText)", 10))
p.eval(f"{FD}.querySelector('#tkBody .tk-tabs .k-tab').click(); 1")
chk('no old parts in Tokens', p.eval(f"{FD}.querySelectorAll('#tab-tokens :is({OLD})').length") == 0,
    p.eval(f"[...{FD}.querySelectorAll('#tab-tokens :is({OLD})')].map(e => e.className)"))

print('Price History')
p.eval("showTab('history'); 1")
P = "document.getElementById('panel-history')"
chk('the title bar names it', p.eval(f"{P}.querySelector(':scope > header.k-title h1').textContent") == 'Price History')
chk('four number cards from what is stored', wait("document.querySelectorAll('#hsCards .k-card').length === 4", 20)
    and 'Items with Steam history' in p.eval("document.getElementById('hsCards').innerText"), p.eval("document.getElementById('hsCards').innerText"))
chk('the filter bar with the search', p.eval(f"!!{P}.querySelector('.k-filters .k-find #hsSearch')"))
chk('one list, a shared table', wait(f"{P}.querySelectorAll('.k-list .k-table tr[data-k-open]').length > 0", 20)
    and p.eval(f"{P}.querySelectorAll('.k-list').length") == 1)
name = p.eval(f"{P}.querySelector('.k-list tr[data-k-open] .hs-name').textContent")
p.eval(f"{P}.querySelector('.k-list tr[data-k-open]').click(); 1")
chk('a row opens the item panel', wait(f"document.getElementById('hpOverlay').classList.contains('show') && document.getElementById('hpTitle').textContent === {name!r}", 10), name)
p.eval("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); 1")
wait("!document.getElementById('hpOverlay').classList.contains('show')", 5)
p.eval("renderHistory(); 1")
chk('... and it then shows under Recent, as a chip', wait(f"!!document.querySelector('#hsRecent .k-filters .k-chip')", 10))
p.eval("{ const i = document.getElementById('hsSearch'); i.value = 'case'; renderHistory(); } 1")
chk('a search names its results in the list heading', wait(f"/Results for/.test({P}.querySelector('.k-list-head').innerText)", 10))
chk('no old parts in Price History', p.eval(f"{P}.querySelectorAll('{OLD}').length") == 0)

print('Patterns')
p.eval("showTab('archive'); 1")
P = "document.getElementById('panel-archive')"
chk('the title bar names it, with How to read this', p.eval(f"{P}.querySelector(':scope > header.k-title h1').textContent") == 'Patterns'
    and p.eval(f"!!{P}.querySelector(':scope > header.k-title .arch-help')"))
chk('four number cards', wait("document.querySelectorAll('#archCards .k-card').length === 4", 30), p.eval("document.getElementById('archCards').innerText"))
total = p.eval("document.getElementById('archiveCount').textContent")
p.eval("document.querySelectorAll('#archCards .k-card')[1].click(); 1")
chk('a card sets the Data filter and says it is on', p.eval("document.getElementById('filterData').value") == 'seeded'
    and p.eval("document.querySelectorAll('#archCards .k-card')[1].getAttribute('aria-pressed')") == 'true'
    and p.eval("document.getElementById('archiveCount').textContent") != total,
    (total, p.eval("document.getElementById('archiveCount').textContent")))
p.eval("document.querySelector('#patternCats [data-cat=\"knife\"]').click(); 1")
chk('the categories are chips that say which is on',
    p.eval("[...document.querySelectorAll('#patternCats [data-cat]')].filter(b => b.getAttribute('aria-pressed') === 'true').map(b => b.dataset.cat).join()") == 'knife')
p.eval("document.querySelector('.arch-view [data-view=\"showcase\"]').click(); 1")
chk('Cards | Showcase is the shared switch', p.eval("document.querySelector('.arch-view [data-view=\"showcase\"]').getAttribute('aria-pressed')") == 'true'
    and p.eval("document.getElementById('patternGrid').classList.contains('is-showcase')"))
p.eval("document.querySelector('.arch-view [data-view=\"cards\"]').click(); clearArchiveFilters(); setArchiveCat('all', document.querySelector('#patternCats [data-cat=\"all\"]')); 1")
chk('Clear filters goes back to every entry', p.eval("document.getElementById('archiveCount').textContent") == total)
chk('one list; no old parts in Patterns', p.eval(f"{P}.querySelectorAll('.k-list').length") == 1 and p.eval(f"{P}.querySelectorAll('{OLD}').length") == 0)

print('the tidy-up: one switch, one way to say which is on')
chk('no old segmented switch or chip anywhere in the app',
    p.eval("document.querySelectorAll('.vol-toggle, .vol-btn, .seg, .trend-cat-btn:not(.k-chip), .dg-wbtn').length") == 0)
p.eval("showTab('settings'); setShow('look'); 1")
chk('the theme switch is the shared one and says which is on',
    p.eval("document.getElementById('themeSeg').classList.contains('k-seg') && document.querySelectorAll('#themeSeg [aria-pressed=\"true\"]').length === 1"))
page = DIRECT.open(BASE + '/vendor/ui-new.html', timeout=20).read().decode()
chk('Underpriced on Skinport no longer says "no trade hold"', 'no trade hold' not in page and 'Steam holds it for' in page)
p.eval("setShow('accounts'); 1")
SF = "document.getElementById('setFrame').contentDocument"
chk('the Steam accounts card says how sign-ins are kept here, not "Windows user"',
    wait(f"/key store/.test(({SF} && {SF}.getElementById('acctCard') || {{}}).innerText || '')", 30)
    and 'Windows user' not in p.eval(f"{SF}.getElementById('acctCard').innerText")
    and 'only the app’s own user can read' in p.eval(f"{SF}.getElementById('acctCard').innerText"),
    p.eval(f"({SF} && {SF}.getElementById('acctCard') || {{}}).innerText"))

print('the Portfolio on its own (/pf/, not framed)')
p.goto(BASE + '/pf/#changes', 4)
chk('it has the shared parts too', wait("document.querySelectorAll('#chTabs .k-tab').length === 3", 20)
    and p.eval("getComputedStyle(document.querySelector('#chTabs .k-tab')).minHeight") == '44px')
p.goto(BASE + '/', 4)
p.eval("typeof frClose === 'function' && frClose(true); 1")

print('360 px')
p.size(360, 800, 2, True)
wide = []
for tab in ('pf_changes', 'pf_tokens', 'history', 'archive'):
    p.eval(f"showTab('{tab}'); 1")
    p.pump(2.5)
    w = p.eval("document.documentElement.scrollWidth - document.documentElement.clientWidth")
    fw = p.eval(f"{FD} ? {FD}.documentElement.scrollWidth - {FD}.documentElement.clientWidth : 0") if tab.startswith('pf_') else 0
    if w or fw:
        wide.append((tab, w, fw))
chk('nothing scrolls sideways on any of them', not wide, wide)
p.size(1400, 1000)

errs = [e for e in p.events if e[0] in ('exception', 'console.error')]
chk('no script errors', not errs, errs[:3])
print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
