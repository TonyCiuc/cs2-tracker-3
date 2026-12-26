#!/usr/bin/env python3
"""2026-10-14: one count of what waits for you (portfolio/confirmations.needs,
GET /api/needs), read by both Changes badges and Home's "Needs you" card.

Before, the main app's badge added the Changes groups up itself from the
whole Changes view, and the frame's badge from its tabs. This builds a
throwaway Portfolio DB with copies waiting in several groups and checks:
  * needs().total is exactly the badge's old sum (every group except No cost
    yet, plus trade-up costs and Where from? answers waiting);
  * each kind names its Changes tab; No cost yet is not listed (platform step 3);
  * open flags are counted as checks, never in the total;
  * an account's own count is only its copies;
  * nothing is priced to count it (pricing is never called);
  * the route answers the same.

    python -X utf8 tools/test_needs.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='needs-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import db  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
db.set_setting('changes.auto', '0')    # platform step 1: answers are automatic; off here to see the questions
import app as pfapp  # noqa: E402
from portfolio import confirmations as cf, pricing  # noqa: E402

A, B = '76561198000000001', '76561198000000002'
TS = 1_700_000_000
conn = db.connect()
with conn:
    for sid in (A, B):
        conn.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                     "VALUES (?,?,'active',0,1,1)", (sid, sid[-1]))
    n = 0
    # (account, change, cls, how many)
    for sid, change, cls, k in ((A, 'gone', 'sold', 2), (A, 'gone', 'used', 3), (A, 'gone', 'trade_up', 4),
                                (B, 'gone', 'unexplained', 1), (B, 'unregistered', None, 2), (B, 'gone', 'traded', 1)):
        for _ in range(k):
            n += 1
            conn.execute("INSERT INTO inventory_changes (steamid, asset_id, name, change, noticed_at, cls, evidence, status) "
                         "VALUES (?,?,?,?,?,?,?,'open')", (sid, f'a{n}', f'Item {n}', change, TS + n, cls,
                                                           json.dumps({'source': 'test'})))
    # one holding with no cost (listed, not counted) and one answered change (not waiting)
    conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, created_at, updated_at) "
                 "VALUES (?, 'No Cost Skin', 'No Cost Skin', 1, 'draft', 1, 1)", (A,))
    conn.execute("INSERT INTO inventory_changes (steamid, asset_id, name, change, noticed_at, cls, status, decision) "
                 "VALUES (?, 'done1', 'Done', 'gone', ?, 'sold', 'done', 'sold')", (A, TS))
    for k in range(3):
        conn.execute("INSERT INTO flags (kind, subject, status, steamid, name, reason, detail, created_at, updated_at) "
                     "VALUES ('price', ?, 'open', ?, 'X', 'test', '{}', 1, 1)", (f'f{k}', A))
conn.close()


def old_badge(v):
    """The main app's badge until 14 Oct (web/vendor/ui-new.html pfBadgeLoad)."""
    g = v['groups']
    return (sum(x['count'] for x in g if x['key'] != 'no_cost') + len((v.get('tradeups') or {}).get('pending') or [])
            + ((v.get('origins') or {}).get('waiting') or 0))


# The flag check itself (flags.scanned) re-prices holdings at most every few
# minutes, as the Changes view always has; here it has just run.
from portfolio import flags  # noqa: E402
import time  # noqa: E402
flags._scanned_at[0] = time.time()
real_value_of = pricing.value_of
pricing.value_of = lambda *a, **k: (_ for _ in ()).throw(AssertionError('needs() must not price anything'))
try:
    nd = cf.needs()
    priced = False
except AssertionError:
    nd, priced = None, True
pricing.value_of = real_value_of
chk('nothing is priced to count it (beyond the shared flag check)', not priced)
nd = nd or cf.needs()
v = cf.view()
chk('the total is exactly the old badge', nd['total'] == old_badge(v) == 13, (nd['total'], old_badge(v)))
kinds = {k['key']: k for k in nd['kinds']}
chk('each kind with its count', {k: kinds[k]['count'] for k in kinds if kinds[k]['counted']}
    == {'unregistered': 2, 'sold': 2, 'traded': 1, 'used': 3, 'trade_up': 4, 'unexplained': 1}, kinds)
chk('Used items open their own tab, the rest Needs you', kinds['used']['tab'] == 'used'
    and kinds['sold']['tab'] == 'needs', (kinds['used']['tab'], kinds['sold']['tab']))
chk('No cost yet is not listed (platform step 3: counted nowhere until opened in the Portfolio)',
    'no_cost' not in kinds, kinds.get('no_cost'))
chk('open flags are checks, outside the total', nd['checks'] == 3, nd['checks'])
chk('the order is the Changes order', [k['key'] for k in nd['kinds'] if k['counted']]
    == [k for k in cf.ORDER if k in kinds and kinds[k]['counted']], [k['key'] for k in nd['kinds']])
na = cf.needs(A)
chk("an account's own count is only its copies", na['total'] == 9 and cf.needs(B)['total'] == 4, (na['total'],))

st, _, raw = pfapp.dispatch('GET', '/api/needs', b'', {'Content-Type': 'application/json'})
j = json.loads(raw)
after = cf.needs()      # the route first brings Changes up to date, as /api/confirmations does
chk('GET /api/needs answers the same', st == 200 and j['data']['total'] == after['total'] == old_badge(cf.view())
    and j['data']['checks'] == after['checks'], (st, j.get('data', {}).get('total'), after['total']))

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
