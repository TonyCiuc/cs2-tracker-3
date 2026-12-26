#!/usr/bin/env python3
"""Full build (19 Oct 2026): the new screens in a real browser (headless
Chromium through tools/cdp.py) against the offline copy
(tools/serve_offline.py: network blocked, throwaway data, fake Steam).

The copy holds one Portfolio account and two waiting alerts. Checks:
  * the alert pop-up shows each waiting alert once, with its "Open on ..."
    link (https, new tab) and Dismiss; dismissing marks it seen on the Pi;
    Home's "Needs you" lists the alerts and opens the list; the list shows
    seen ones too;
  * Settings -> Steam accounts shows "Storage Units: not signed in" and
    "Sign in for Storage Units", whose QR window says what the sign-in is for;
    the fake Steam's web-only token is refused with a plain reason;
  * Step 3 (platform step 2: in the Inventory tab, beside the account): a
    second account, signed in for Storage Units with one read applied (the
    real-read fixture), shows "Read Storage Units", the last read and its
    units; pressing it reads through the fake helper and the status follows
    the read to its end (blocked here: the fake Steam's web list is another
    inventory); its past reads list it with Undo, which takes it back;
  * Step 5: Settings -> Steam accounts lists trade offer alerts per account
    (what each needs to be checked) with Check now;
  * Step 6: looking up another player (Inventory -> Watch or look up -> Just look) reads
    again after 10 min and links to their Steam profile and inventory;
  * Step 8: Home says a read account's stored copies were read (no "as
    recorded");
  * Step 7: Snipes: a target's card (its good buy, "Open listing", its tier
    chip), the editor sheet (catalog search, a wear, a preset, Save), Home's
    "Snipes: good buys now"; at 360/390 px the sheet fills the screen, the tab
    has no sideways scroll and its buttons are 44 px;
  * Step 4: a marketplace purchase filling a blank cost by itself shows in
    Changes under "Costs from your marketplace trades", marked, with Undo;
  * at 360 and 390 px the pop-up fits the screen with 44 px buttons, and the
    accounts card and the reads card have no horizontal scroll;
  * no script errors.

    python -X utf8 tools/test_full_ui.py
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

TMP = tempfile.mkdtemp(prefix='fullui-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
A = '76561190000000001'
B = '76561190000000002'                     # signed in for Storage Units, one read applied
FIX = os.path.join(ROOT, 'portfolio', 'tests', 'fixtures', 'gc')
SECRETS = os.path.join(TMP, 'secrets')
data = os.path.join(TMP, 'data')
os.makedirs(os.path.join(data, 'portfolio'))
src = sqlite3.connect(f'file:{os.path.join(ROOT, "cs2tracker.db")}?mode=ro', uri=True)
dst = sqlite3.connect(os.path.join(data, 'cs2tracker.db'))
src.backup(dst)
src.close()
dst.close()

SEED = r'''
import base64, json, os, shutil, sys, time
sys.path.insert(0, sys.argv[1])
from core import db, vault
from portfolio import alerts, storage_apply
from steam import auth, storage_read
A, B, FIX = sys.argv[2], sys.argv[3], sys.argv[4]
db.init()
vault.ensure()
c = db.connect()
with c:
    c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
              "VALUES (?, 'main account', 'active', 1, 1, 1)", (A,))
    c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
              "VALUES (?, 'storage account', 'active', 0, 2, 2)", (B,))
c.close()
enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip('=')
auth.connect_client(enc({'typ': 'JWT'}) + '.' + enc({'iss': 'steam', 'sub': B, 'aud': ['client', 'web'],
                                                      'exp': 1808000000}) + '.c2ln', 'storage account')
shutil.copy(os.path.join(FIX, 'names_sample.json'), os.path.join(os.environ['TRACK2P_DATA'], 'item_schema.json'))
lines = [json.loads(x) for x in open(os.path.join(FIX, 'read_sample.jsonl'), encoding='utf-8')]
res = {'ok': True, 'complete': True, 'steamid': B, 'inventory': [x for x in lines if x['type'] == 'inventory'][0]['items'],
       'units': [x for x in lines if x['type'] == 'unit']}
rid = storage_read.record(B, res, 'read')
storage_apply.apply(B, rid, storage_apply.name_read(res))
from portfolio import holdings, trade_costs, venues
c = db.connect()
with c:
    hid = c.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, created_at, updated_at) "
                    "VALUES (?, 'Seeded Case', 'Seeded Case', 0, 'draft', 1, 1)", (A,)).lastrowid
    c.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, last_seen_at) "
              "VALUES (?, 'sc1', ?, 1, 1, 1)", (A, hid))
    c.execute("INSERT INTO venue_trades (source, kind, asset_id, name, price, currency, at, status, raw_id, fetched_at) "
              "VALUES ('skinport', 'buy', 'sc1', 'Seeded Case', 0.4, 'GBP', 1790000000, 'done', 't1', 1)")
    holdings.recount(c, A)
c.close()
venues.match()
trade_costs.propose()
from portfolio import snipes
t = snipes.create({'name': 'AK-47 | Case Hardened (Field-Tested)', 'def_index': 7, 'paint_index': 44,
                   'float_min': 0.15, 'float_max': 0.3, 'tiers': ['1'], 'good_price': 700, 'currency': 'GBP'})
now = int(time.time())
c = db.connect()
with c:
    c.execute("INSERT INTO snipe_hits (target_id, market, listing_id, name, price, currency, float, paint_seed, tier, url, "
              "good, first_seen_at, last_seen_at) VALUES (?, 'csfloat', '777', ?, 650.0, 'GBP', 0.2012, 661, ?, "
              "'https://csfloat.com/item/777', 1, ?, ?)", (t['id'], t['name'], json.dumps([1, 'Tier 1 (Blue Top)']), now, now))
    c.execute('UPDATE snipe_targets SET checked_at=? WHERE id=?', (now - 5, t['id']))
c.close()
alerts.add('trade_offer', 'o-1', 'New trade offer from Bob', 'You give 1 item (£4.10), you get 2 items (£6.25)',
           'https://steamcommunity.com/tradeoffer/111/', 'Open trade on Steam', steamid=A)
alerts.add('tradable', 'a-9', 'AK-47 | Redline (Field-Tested) is tradable now', 'Trade protection ended',
           'https://steamcommunity.com/profiles/' + A + '/inventory/', 'Open inventory on Steam', steamid=A)
'''
r = subprocess.run([sys.executable, '-X', 'utf8', '-I', '-c', SEED, os.path.join(ROOT, 'portfolio'), A, B, FIX],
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
                                 OFFLINE_SECRETS_DIR=SECRETS, TRACK2P_FAKE_GC=os.path.join(FIX, 'read_sample.jsonl'),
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


def api(path):
    return json.loads(DIRECT.open(BASE + path, timeout=20).read())['data']


p = cdp.Page(1400, 1000)
atexit.register(p.close)


def wait(expr, seconds=15, page=None):
    page = page or p
    end = time.time() + seconds
    while time.time() < end:
        if page.eval(expr):
            return True
        page.pump(0.25)
    return False


FRAME = 'pfFrame'      # the Portfolio's pages; the Settings page shows its cards in 'setFrame'


def frame_eval(expr):
    """Evaluate inside the framed Portfolio app (same origin)."""
    return p.eval(f"(() => {{ const f = document.getElementById('{FRAME}'); const w = f && f.contentWindow;"
                  f" if (!w || !w.document) return null; return w.eval({json.dumps('(' + expr + ')')}); }})()")


p.goto(BASE + '/', 2)
p.eval("localStorage.setItem('cs2t_keys_setup_seen', '1'); 1")
p.goto(BASE + '/', 4)

print('the alert pop-up')
chk('both waiting alerts pop up', wait("document.querySelectorAll('#altStack .alt-card').length === 2"))
link = json.loads(p.eval("JSON.stringify([...document.querySelectorAll('#altStack .alt-open')].map(a => "
                         "[a.textContent.trim(), a.href, a.target, a.rel]))"))
chk('each has its "Open on ..." link, in a new tab', sorted(x[0] for x in link) == ['Open inventory on Steam',
                                                                                  'Open trade on Steam']
    and all(x[1].startswith('https://steamcommunity.com/') and x[2] == '_blank' and 'noopener' in x[3] for x in link),
    link)
chk('Home has no "Needs you" card any more (platform step 4): the pop-ups are the alerts',
    not p.eval("!!document.getElementById('hmNeeds')"))
p.eval("[...document.querySelectorAll('#altStack .alt-card')].find(c => /tradable/.test(c.innerText))"
       ".querySelector('.alt-acts .btn:not(.alt-open)').click(); 1")
chk('Dismiss takes it away', wait("document.querySelectorAll('#altStack .alt-card').length === 1"))
p.pump(1)
chk('... and marks it seen on the Pi', len(api('/pf/api/alerts')['pending']) == 1)
p.goto(BASE + '/', 4)
chk('a seen alert does not come back', wait("document.querySelectorAll('#altStack .alt-card').length === 1")
    and 'trade offer' in p.eval("document.getElementById('altStack').innerText"))
p.eval("altOpenList(); 1")
chk('the list shows both, the seen one dimmed', wait("document.querySelectorAll('#altListBody .alt-row').length === 2")
    and p.eval("document.querySelectorAll('#altListBody .alt-row.seen').length") == 1)
p.eval("altCloseList(); 1")

print('phone sizes')
for w in (360, 390):
    p.size(w, 800, 2, True)
    p.pump(1)
    m = json.loads(p.eval("(() => { const s = document.getElementById('altStack').getBoundingClientRect();"
                          " const b = [...document.querySelectorAll('#altStack button, #altStack a.btn')].map(x => x.getBoundingClientRect().height);"
                          " return JSON.stringify([s.left, s.right, Math.min(...b), document.documentElement.scrollWidth]); })()"))
    chk(f'at {w} px the pop-up fits the screen, buttons 44 px or more', m[0] >= 15 and m[1] <= w - 15 and m[2] >= 44
        and m[3] <= w, m)
p.size(1400, 1000)

print('Home: where the stored copies come from (Step 8)')
p.size(1400, 1000)
p.eval("showTab('overview'); 1")
# offline the holdings have no price, so Home stops before its accounts card: paint it from the Pi's summary
p.eval("fetch('/pf/api/summary').then(r => r.json()).then(j => hmAccountsPaint(j.data)); 1")
chk('the read account says its Storage Units were read', wait(
    "/storage account[\\s\\S]*In Storage Units[^\\n]*\\(48 copies, read /.test((document.getElementById('hmAccounts') || {}).innerText || '')", 20),
    p.eval("(document.getElementById('hmAccounts') || {}).innerText"))
chk('... and "as recorded" is gone', 'as recorded' not in (p.eval("(document.getElementById('hmAccounts') || {}).innerText") or ''))

print('Settings: the Storage Units sign-in')
p.eval("openSettings('accounts'); 1")
FRAME = 'setFrame'    # UI redesign 2, step 3: the one Settings page shows the Portfolio's cards in its own frame
chk('the Portfolio settings load', wait("(() => { const f = document.getElementById('setFrame'); return !!(f && f.contentDocument "
                                        "&& f.contentDocument.querySelector('#acctCard .acct')); })()", 30))
t = frame_eval("document.getElementById('acctCard').innerText")
chk('the account says Storage Units: not signed in', 'Storage Units: not signed in' in (t or ''), t)
chk('... with a Sign in for Storage Units button', frame_eval(f"!!document.querySelector('[data-qr-storage=\"{A}\"]')"))

IN_FRAME = "(() => { const d = document.getElementById('setFrame').contentDocument; %s })()"
print('Inventory: reading Storage Units, beside the account (platform step 2)')
chk('Settings points there for the read', frame_eval("!!document.querySelector('[data-to-inventory]')"))
p.eval("showTab('inventory'); 1")
wait("INV_ACCTS.own.length === 2", 20)
p.eval(f"invPick('{B}'); 1")
chk("the storage account's Storage Units, beside it", wait("invSid === '" + B + "' && !!document.querySelector('#invStore .inv-store-head')", 20))


def status_b():
    return p.eval("(document.getElementById('invSrStatus') || {}).textContent")


def read_btn():
    return "[...document.querySelectorAll('#invStore button')].find(b => /Read Storage Units|Reading/.test(b.textContent))"


chk('it offers Read Storage Units', p.eval(f"(b => !!b && !b.disabled)({read_btn()})"))
t = status_b()
chk('... says what the last read counted', t == 'Read just now: 48 copies in 2 units counted.', t)
t = p.eval("document.querySelector('#invStore .inv-store-sum').textContent")
chk('... and how many units and copies', t == '2 units · 48 copies counted', t)
chk('the stored copies are in the grid, each with its unit (same ones stacked)',
    p.eval("INVENTORY.filter(i => i.where === 'storage').reduce((n, i) => n + (i.count || 1), 0)") == 48
    and p.eval("INVENTORY.filter(i => i.where === 'storage').every(i => i.storage_unit && i.storage_unit.name)"))
p.eval(f"{read_btn()}.click(); 1")
chk('pressing it starts the read', wait(f"(b => !!b && b.disabled)({read_btn()})", 10))
chk('the status follows it to its end', wait("/nothing was changed|failed|could not be read/.test("
                                             "(document.getElementById('invSrStatus') || {}).textContent)", 40), status_b())
t = status_b()
chk("... blocked: the fake Steam's list is another inventory", "didn't check out" in (t or '') or 'could not be read' in (t or ''), t)
chk('the button is back', p.eval(f"(b => !!b && !b.disabled)({read_btn()})"))

p.eval("openSettings('accounts'); 1")
wait(IN_FRAME % "return !!(d && d.querySelector('#acctCard .acct'));", 30)
print('Settings: trade offer alerts')
t = frame_eval("(document.querySelector('.trade-alerts') || {}).innerText") or ''
chk('the accounts card lists trade offer alerts, per account, and what each needs',
    'Trade offer alerts' in t and 'needs its sign-in, or your Steam Web API key' in t and 'Nothing here declines or sends an offer' in t, t)
g = frame_eval("[...document.querySelectorAll('[data-to-auto]')].map(x => [x.checked, x.disabled])")
chk('1 Nov 2026: Accept gifts by themselves, per account, off; it waits for "read by themselves"',
    g and all(x == [False, True] for x in g) and 'It needs Read my signed-in Steam pages by themselves on' in t
    and 'never accepted' in t and 'trade ban' in t, (g, t[-400:]))
frame_eval("document.querySelector('[data-to-check]').click()")
chk('Check now says why nothing can be checked here (no sign-in, no key)',
    wait(IN_FRAME % "return /No account can be checked/.test((d.getElementById('toMsg') || {}).innerText || '');", 10))
p.size(390, 800, 2, True)
p.pump(1.5)
sw = frame_eval("[document.documentElement.scrollWidth, document.documentElement.clientWidth, "
                "document.querySelector('[data-to-check]').getBoundingClientRect().height, "
                "Math.min(...[...document.querySelectorAll('.to-auto')].map(x => x.getBoundingClientRect().height))]")
chk('at 390 px the trade alerts fit, a 44 px Check now and gift switch', sw and sw[0] <= sw[1] and sw[2] >= 44 and sw[3] >= 44, sw)
p.size(1400, 1000)
p.pump(1)
frame_eval("document.querySelector('[data-qr-storage]').click()")
p.pump(1)
chk('the QR window says what the sign-in is for', frame_eval("document.getElementById('qrTitle').textContent") ==
    'Sign in for Storage Units' and not frame_eval("document.getElementById('qrNote').hidden"))
ok = False
for _ in range(80):
    s = frame_eval("document.getElementById('qrStatus').textContent") or ''
    if 'web only' in s:
        ok = True
        break
    p.pump(0.5)
chk("the fake Steam's web-only token is refused with a plain reason", ok, s)
frame_eval("document.querySelector('[data-qr-close]').click()")
chk('the web sign-in window is unchanged', (frame_eval("qrOpen(), document.getElementById('qrTitle').textContent") ==
                                           'Sign in with Steam') and frame_eval("document.getElementById('qrNote').hidden"))
frame_eval("qrClose()")
for w in (360, 390):
    p.size(w, 800, 2, True)
    p.pump(1.5)
    sw = frame_eval("[document.documentElement.scrollWidth, document.documentElement.clientWidth, "
                    "Math.min(...[...document.querySelectorAll('.acct-storage .btn')].map(b => b.getBoundingClientRect().height))]")
    chk(f'at {w} px the accounts card has no sideways scroll, 44 px buttons', sw and sw[0] <= sw[1] and sw[2] >= 44, sw)
p.size(1400, 1000)

print('Inventory: the read, with Undo')
p.eval(f"showTab('inventory'); invPick('{B}'); 1")
wait("invSid === '" + B + "' && !!document.querySelector('#invStoreReadsBody .inv-sr-row')", 20)
p.eval("document.getElementById('invStoreReads').open = true; 1")
chk('the past reads list it', wait("/48 copies counted \\(was 0\\)/.test((document.getElementById('invStoreReadsBody') || {}).innerText)", 15),
    p.eval("(document.getElementById('invStoreReadsBody') || {}).innerText"))
chk('... with what it counted', wait("/48 copies newly counted/.test(document.getElementById('invStoreReadsBody').innerText)", 15),
    p.eval("document.getElementById('invStoreReadsBody').innerText"))
for w in (360, 390):
    p.size(w, 800, 2, True)
    p.pump(1.5)
    sw = p.eval("[document.documentElement.scrollWidth, document.documentElement.clientWidth, "
                "document.querySelector('#invStoreReadsBody button').getBoundingClientRect().height]")
    chk(f'at {w} px the reads have no sideways scroll, a 44 px Undo', sw and sw[0] <= sw[1] and sw[2] >= 44, sw)
p.size(1400, 1000)
p.pump(1)
p.eval("document.querySelector('#invStoreReadsBody button').click(); 1")
chk('Undo asks first, here', wait("/Undo this read\\?/.test(document.getElementById('invStoreReadsBody').innerText)"))
p.eval("[...document.querySelectorAll('#invStoreReadsBody button')].find(b => /Undo it/.test(b.textContent)).click(); 1")
chk('Undo takes the read back', wait("/The Storage Unit read was undone/.test(document.getElementById('invBanner').innerText)", 20))
chk('... and the Pi says so', api('/pf/api/confirmations')['storage_reads'][0]['status'] == 'undone')

print('Costs from your marketplace trades: on the copy itself (platform step 1)')
hs = [h for h in api('/pf/api/holdings')['holdings'] if h['market_hash_name'] == 'Seeded Case']
cp = api(f"/pf/api/holding/copies?id={hs[0]['id']}") if hs else {}
c0 = (cp.get('copies') or [{}])[0]
chk('the purchase filled the copy\'s cost by itself, marked where it came from',
    c0.get('cost') == 0.4 and c0.get('source') == 'trade' and c0.get('label') == 'Marketplace', c0)
chk('... and the holding shows it', hs and hs[0]['buy_price'] == 0.4 and hs[0]['cost_known'] == 1, hs[:1])

print('Player lookup')
p.eval("showTab('inventory'); 1")
p.pump(2)
p.eval("""(() => { window.__invUrls = []; const real = window.fetch;
  window.fetch = (u, o) => { if (String(u).includes('/api/inventory?')) { window.__invUrls.push(String(u));
      return Promise.resolve(new Response(JSON.stringify({ok: true, steamid: '76561190000005555', data: {items: [], count: 0}}),
        {headers: {'Content-Type': 'application/json'}})); }
    return real(u, o); };
  document.getElementById('invSwitch').style.display = 'none'; invToggleSwitch();
  document.getElementById('invSwitchInput').value = 'someplayer';
  invLookOnce(); return 1; })()""")
chk('a lookup links to the player\'s Steam profile and inventory',
    wait("(() => { const a = [...document.querySelectorAll('#invWho .inv-who-links a')].map(x => x.href);"
         " return a.length === 2 && a[0] === 'https://steamcommunity.com/profiles/76561190000005555'"
         " && a[1] === 'https://steamcommunity.com/profiles/76561190000005555/inventory/#730'; })()", 10),
    p.eval("(document.getElementById('invWho') || {}).innerHTML"))
u = p.eval("window.__invUrls[0] || ''")
chk('... and is read again after 10 minutes, not a day', 'id=someplayer' in u and '&ttl=600' in u, u)
p.size(390, 800, 2, True)
p.pump(1)
m = p.eval("[document.documentElement.scrollWidth, innerWidth, Math.min(...[...document.querySelectorAll('#invWho .inv-who-links a')]"
           ".map(x => x.getBoundingClientRect().height))]")
chk('at 390 px the links fit, 44 px', m and m[0] <= 390 and m[1] == 390 and m[2] >= 44, m)
p.size(1400, 1000)
p.eval("window.location.reload(); 1")
p.pump(4)

print('Snipes')
p.eval("showTab('snipes'); 1")
chk('the tab shows the target with its good buy', wait("(() => { const c = document.querySelector('.sn-card');"
                                                      " return !!c && /Good buy/.test(c.innerText) && /Case Hardened/.test(c.innerText); })()", 20),
    p.eval("(document.getElementById('snBody') || {}).innerText"))
link = p.eval("(a => a && [a.href, a.target, a.rel])(document.querySelector('.sn-card .sn-open'))")
chk('... "Open listing" goes straight to the listing, in a new tab', link == ['https://csfloat.com/item/777', '_blank',
                                                                            'noopener noreferrer'], link)
chk('... with its Tier 1 chip (intense red, its name written)', p.eval(
    "(c => !!c && /Tier 1/.test(c.textContent) && getComputedStyle(c).backgroundColor === 'rgb(185, 28, 28)')"
    "(document.querySelector('.sn-card .sn-live .sn-t1'))"))
p.eval("snOpenEditor(); 1")
chk('Add a Snipe opens the editor', wait("document.getElementById('snSheet').classList.contains('open') && !!document.querySelector('.sn-search')", 10))
p.eval("(i => { i.value = 'redline'; i.dispatchEvent(new Event('input')); })(document.querySelector('.sn-search')); 1")
chk('the catalog search answers in the page', wait("[...document.querySelectorAll('.sn-res')].some(b => /AK-47 \\| Redline/.test(b.textContent))", 10))
p.eval("[...document.querySelectorAll('.sn-res')].find(b => b.textContent.trim().startsWith('AK-47 | Redline')).click(); 1")
chk('picking a skin offers its wears, clipped to its float caps', wait("document.querySelectorAll('.sn-wear').length >= 5", 5))
p.eval("[...document.querySelectorAll('.sn-wear')].find(b => b.textContent === 'FT').click(); 1")
p.eval("[...document.querySelectorAll('#snSheetBody .btn')].find(b => b.textContent === 'Low float in this wear').click(); 1")
d = p.eval("JSON.stringify([SN.draft.name, SN.draft.float_min, SN.draft.float_max])")
chk('a wear and "low float in this wear" set the name and the range', json.loads(d) == ['AK-47 | Redline (Field-Tested)', 0.15, 0.196], d)
m = p.eval("""(() => { const box = document.getElementById('snDual'), [lo, hi] = box.querySelectorAll('input');
  hi.value = 0.25; hi.dispatchEvent(new Event('input'));
  lo.value = 0.30; lo.dispatchEvent(new Event('input'));          // past the other handle: stops at it
  return JSON.stringify([document.getElementById('snDual') === box, SN.draft.float_min, SN.draft.float_max,
    document.querySelector('[data-sn-num="max"]').value, box.style.getPropertyValue('--hi')]); })()""")
chk('one slider, two handles: dragging updates in place, and a handle never passes the other', json.loads(m)[:4]
    == [True, 0.25, 0.25, '0.25'], m)
p.eval("[...document.querySelectorAll('#snPriceCtx .btn')].find(b => /CSFloat near this float/.test(b.textContent)).click(); 1")
chk('"CSFloat near this float" asks the app\'s CSFloat look-up and says why when it can\'t',
    wait("/CSFloat near this float: .*key/i.test((document.getElementById('snPriceCtx') || {}).innerText || '')", 15),
    p.eval("(document.getElementById('snPriceCtx') || {}).innerText"))
for w in (360, 390):
    p.size(w, 800, 2, True)
    p.pump(1)
    m = p.eval("(() => { const r = document.querySelector('.sn-sheet').getBoundingClientRect();"
               " const b = [...document.querySelectorAll('#snSheetBody button, #snSheetFoot .btn')].filter(x => x.offsetParent)"
               ".map(x => x.getBoundingClientRect().height);"
               " return [r.left, r.width, innerWidth, Math.min(...b), document.querySelector('.sn-sheet-body').scrollWidth"
               " <= document.querySelector('.sn-sheet-body').clientWidth]; })()")
    chk(f'at {w} px the editor fills the screen, 44 px controls, no sideways scroll', m and m[0] == 0 and m[1] == m[2] == w
        and m[3] >= 44 and m[4], m)
p.size(1400, 1000)
p.pump(1)
p.eval("[...document.querySelectorAll('#snSheetFoot .btn')].find(b => /Add Snipe/.test(b.textContent)).click(); 1")
chk('Save adds it to the tab', wait("!document.getElementById('snSheet').classList.contains('open')"
                                    " && [...document.querySelectorAll('.sn-card .sn-name')].some(n => /Redline/.test(n.textContent))", 10))
for w in (360, 390):
    p.size(w, 800, 2, True)
    p.pump(1.5)
    m = p.eval("[document.documentElement.scrollWidth, innerWidth, Math.min(...[...document.querySelectorAll("
               "'.sn-acts .btn, .sn-open, .sn-every select, .sn-head-acts .btn')].filter(x => x.offsetParent).map(x => x.getBoundingClientRect().height))]")
    chk(f'at {w} px the Snipes tab has no sideways scroll, 44 px buttons', m and m[0] <= w and m[1] == w and m[2] >= 44, m)
p.size(1400, 1000)
p.pump(1)
p.eval("showTab('overview'); 1")
chk('Home: "Snipes: good buys now" lists it', wait("/Snipes: good buys now · 1/i.test((document.getElementById('hmSnipes') || {}).innerText || '')"
                                                  " && !document.getElementById('hmSnipes').hidden", 15),
    p.eval("(document.getElementById('hmSnipes') || {}).innerText"))

errs = [e for e in p.events if e[0] == 'exception']
chk('no script errors', not errs, json.dumps(errs)[:600])

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
