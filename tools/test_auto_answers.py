#!/usr/bin/env python3
"""The Changes rework (20 Oct 2026): questions answered by themselves
(portfolio/auto_answers.py), on a throwaway Portfolio, local data only.

One of each question is open: a copy not in the 5 Aug workbook, a Steam
Market sale with its payout, one without (a price is never made up), a
trade, a trade-up, a used case, a copy that left with no explanation.
Checks (platform step 1: migration 28 turns it on for good and the screen has
no off switch; switched off here first, so the mechanism is still tested):
  * off: the preview says what each rule would answer and each
    account's copies before -> after, and writes nothing;
  * turned on, every question gets its rule's answer (the sale at Steam's
    payout, the one with no price as traded, the copy not in the workbook
    counted); the Changes badge counts nothing, the kinds are still listed;
  * a question that appears later is answered after the refresh that finds
    it, and is not part of the first run;
  * turned off with Undo, the first run goes back exactly (the later answer
    stays, with its own Undo); turned off without, the answers stay;
  * the routes: GET the status and preview, POST on / off, a bad body refused.

    python -X utf8 tools/test_auto_answers.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='autoans-')
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import clock, db  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


NOW = 1792400000
clock.now = lambda: NOW
db.init()
db.set_setting('changes.auto', '0')       # on from migration 28: off here, to test turning it on
import app as pfapp  # noqa: E402
from portfolio import auto_answers as aa, confirmations as cf, holdings  # noqa: E402

A = '76561190000000001'
c = db.connect()
with c:
    c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
              "VALUES (?, 'main', 'active', 1, 1, 1)", (A,))

    def hold(name, price=1.0):
        return c.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, buy_price, buy_currency, "
                         "created_at, updated_at) VALUES (?,?,?,0,'draft',?,'GBP',1,1)", (A, name, name, price)).lastrowid

    def copy(aid, hid, present=0, review=None):
        c.execute('INSERT INTO holding_assets (steamid, asset_id, holding_id, present, review, first_seen_at, last_seen_at) '
                  'VALUES (?,?,?,?,?,?,?)', (A, aid, hid, present, review, NOW - 9000, NOW - 9000))

    def gone(aid, hid, name, cls, evidence=None):
        c.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, last_seen_at, cls, "
                  "evidence, status) VALUES (?,?,?,?,'gone',?,?,?,?,'open')",
                  (A, aid, hid, name, NOW - 3000, NOW - 4000, cls, json.dumps(evidence) if evidence else None))
    h = hold('Revolution Case', 0.5)
    copy('keep1', h, present=1, review='pending')
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, cls, status) "
              "VALUES (?, 'keep1', ?, 'Revolution Case', 'unregistered', ?, 'unregistered', 'open')", (A, h, NOW - 2000))
    for aid in ('rc1', 'rc2'):
        copy(aid, h, present=1)
    copy('used1', h)
    gone('used1', h, 'Revolution Case', 'used', {'source': 'inventory_history', 'kind': 'container_opened', 'at': NOW - 4000})
    ak = hold('AK-47 | Redline (Field-Tested)', 6.0)
    copy('sold1', ak)
    gone('sold1', ak, 'AK-47 | Redline (Field-Tested)', 'sold', {'source': 'market_sale', 'payout': 9.5, 'currency': 'GBP'})
    copy('sold2', ak)
    gone('sold2', ak, 'AK-47 | Redline (Field-Tested)', 'sold', {'source': 'market_sale'})
    g = hold('Glock-18 | Fade (Factory New)', 200.0)
    copy('tr1', g)
    gone('tr1', g, 'Glock-18 | Fade (Factory New)', 'traded', {'source': 'inventory_history', 'kind': 'trade'})
    p = hold('P250 | Sand Dune (Field-Tested)', 0.03)
    copy('tu1', p)
    gone('tu1', p, 'P250 | Sand Dune (Field-Tested)', 'trade_up', {'source': 'inventory_history', 'kind': 'trade_up'})
    s = hold('Sticker | Gone', 0.2)
    copy('lost1', s)
    gone('lost1', s, 'Sticker | Gone', 'unexplained')
    holdings.recount(c, A)
c.close()


def dump():
    c = db.connect()
    try:
        out = {}
        for t in ('holdings', 'holding_assets', 'inventory_changes'):
            cols = [r[1] for r in c.execute(f'PRAGMA table_info({t})')
                    if r[1] not in ('updated_at', 'last_seen_at', 'decided_at', 'user_undone')]
            sel = ', '.join("COALESCE(evidence, '{}')" if k == 'evidence' else k for k in cols)   # Undo writes {} for none
            out[t] = sorted(tuple(r) for r in c.execute(f"SELECT {sel} FROM {t}"))
        return out
    finally:
        c.close()


def change(aid):
    c = db.connect()
    try:
        return dict(c.execute('SELECT * FROM inventory_changes WHERE asset_id=? ORDER BY id DESC', (aid,)).fetchone())
    finally:
        c.close()


print('off, with a preview')
snap = dump()
chk('off (as set here)', not aa.on() and cf.needs()['total'] == 7, cf.needs()['total'])
pv = aa.preview()
rules = {r['key']: (r['answered'], r['fallback']) for r in pv['rules']}
chk('the preview says what each rule answers', rules == {'unregistered': (1, 0), 'sold': (2, 1), 'traded': (1, 0),
                                                         'trade_up': (1, 0), 'used': (1, 0), 'unexplained': (1, 0)}, rules)
chk("... and each account's copies before -> after (the copy not in the workbook counts)",
    pv['total'] == 7 and pv['accounts'] == [{'steamid': A, 'name': 'main', 'before': 2, 'after': 3}], pv['accounts'])
chk('... and writes nothing', dump() == snap)

print('on')
r = aa.turn_on()
chk('every question is answered', r['ok'] and r['answered'] == 7 and r['skipped'] == 0, r)
chk('the sale at Steam\'s payout', change('sold1')['decision'] == 'sold' and change('sold1')['amount'] == 9.5)
chk('the sale with no price: traded, never a made-up price', change('sold2')['decision'] == 'traded'
    and change('sold2')['amount'] is None)
chk('the copy not in the workbook counts', change('keep1')['decision'] == 'keep' and holdings.list_holdings(A) and
    next(h for h in holdings.list_holdings(A) if h['market_hash_name'] == 'Revolution Case')['quantity'] == 3)
chk('trade, trade-up, used, left: each its answer', [change(a)['decision'] for a in ('tr1', 'tu1', 'used1', 'lost1')]
    == ['traded', 'trade_up', 'used', 'ignore'])
n = cf.needs()
chk('the Changes badge counts nothing', n['total'] == 0, n)
chk('the status says since when, and the first run', aa.status() == {'on': True, 'since': NOW, 'first_run': 7,
                                                                       'can_undo_first_run': True}, aa.status())
chk('turning it on twice is refused', not aa.turn_on()['ok'])

print('a question found later')
c = db.connect()
with c:
    copy_h = c.execute("SELECT id FROM holdings WHERE market_hash_name='Sticker | Gone'").fetchone()[0]
    c.execute('INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, last_seen_at) '
              "VALUES (?, 'lost2', ?, 0, ?, ?)", (A, copy_h, NOW - 900, NOW - 900))
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, last_seen_at, cls, "
              "status) VALUES (?, 'lost2', ?, 'Sticker | Gone', 'gone', ?, ?, 'unexplained', 'open')",
              (A, copy_h, NOW - 100, NOW - 900))
c.close()
cf.refresh()
chk('the refresh that finds it answers it', change('lost2')['status'] == 'done' and change('lost2')['decision'] == 'ignore')
chk('... not as part of the first run', aa.status()['first_run'] == 7)

print('off')
o = aa.turn_off(undo_first_run=True)
chk('turned off with Undo, the first run goes back', o == {'ok': True, 'undone': 7, 'not_undone': 0}, o)
after = dump()
later = [x for x in after['inventory_changes'] if 'lost2' in x]
diff = {t: sorted(set(x for x in after[t] if 'lost2' not in x) ^ set(x for x in snap[t] if 'lost2' not in x), key=str)
        for t in after}
chk('... exactly (the later answer stays)', not any(diff.values()) and later and 'ignore' in later[0],
    json.dumps({t: [list(x) for x in v][:4] for t, v in diff.items() if v}, default=str)[:900])
chk('... and the questions are open again', cf.needs()['total'] == 7 and not aa.on())
aa.turn_on()
aa.turn_off()
chk('turned off without Undo, the answers stay', cf.needs()['total'] == 0 and not aa.on() and
    change('sold1')['decision'] == 'sold')

print('the routes')


def call(method, path, body=None):
    raw = json.dumps(body).encode() if body is not None else b''
    st, _, out = pfapp.dispatch(method, path, raw, {'Content-Type': 'application/json'})
    return st, json.loads(out)


st, j = call('GET', '/api/changes/auto')
chk('GET: the status and a preview', st == 200 and j['data']['on'] is False and 'preview' in j['data'], st)
st, j = call('POST', '/api/changes/auto', {'on': True})
chk('POST on', st == 200 and aa.on(), j)
st, j = call('POST', '/api/changes/auto', {'on': False, 'undo': True})
chk('POST off, with Undo', st == 200 and not aa.on(), j)
chk('a bad body is refused', call('POST', '/api/changes/auto', {'on': 'yes'})[0] == 400)
st, j = call('GET', '/api/confirmations')
chk('/api/confirmations carries the status for the page', st == 200 and j['data']['auto']['on'] is False)

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all ok')
