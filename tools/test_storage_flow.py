#!/usr/bin/env python3
"""Full build, Step 3 (19 Oct 2026): a Storage Units read from the button to
the Undo, on a real read (scrubbed and trimmed: portfolio/tests/fixtures/gc)
replayed by the fake helper, with Steam's own list from the same day.

Builds a throwaway Portfolio holding one account with 5 Aug workbook
stand-ins, a Market purchase answered "in my Storage Units" that the workbook
import set aside, and a copy in the main inventory. Checks:
  * POST /api/storage/read (dry_run false) reads, checks the names against
    Steam's list and applies: every copy in a unit is counted in its unit with
    its float and pattern, the stand-ins stop counting (each one a real copy
    replaces is linked to it), the set-aside purchase counts again, an item
    never held gets a holding, the main inventory is untouched;
  * Settings (/api/accounts) gets the last read in brief, without the undo
    record; Changes (/api/confirmations) lists the read with one Undo and
    keeps it out of Answered;
  * a second read of the same units changes nothing; the first read's Undo is
    refused while the second is applied; undoing both, newest first, leaves
    the tables exactly as before;
  * the daily web read after a read marks no stored copy as gone;
  * a read whose names don't check out changes nothing and says why.

    python -X utf8 tools/test_storage_flow.py
"""
import atexit
import base64
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, 'portfolio', 'tests', 'fixtures', 'gc')
TMP = tempfile.mkdtemp(prefix='storflow-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets'),
                   'TRACK2P_FAKE_GC': os.path.join(FIX, 'read_sample.jsonl')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import clock, db, vault  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


NOW = 1792396800                     # 19 Oct 2026, the day of the read: its trade holds still run
clock.now = lambda: NOW              # core/clock.py: the one place the time is read
db.init()
vault.ensure()
import app as pfapp  # noqa: E402
from portfolio import holdings, storage_apply  # noqa: E402
from steam import auth, inventory, item_schema, storage_read  # noqa: E402

A = '76561190000000001'
with open(os.path.join(FIX, 'names_sample.json'), encoding='utf-8') as f:
    item_schema.set_table(json.load(f))
with open(os.path.join(FIX, 'web_sample.json'), encoding='utf-8') as f:
    WEB = json.load(f)
WEB_READ = [WEB]
inventory.steam_inventory = lambda sid: WEB_READ[0]     # Steam's own list, as read that day (fake)


def jwt(claims):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip('=')
    return f"{enc({'typ': 'JWT', 'alg': 'EdDSA'})}.{enc(claims)}.c2lnbmF0dXJlLWZha2U"


TOKEN = jwt({'iss': 'steam', 'sub': A, 'aud': ['client', 'web', 'renew', 'derive'], 'exp': 1808000000})
auth.connect_client(TOKEN, 'fake1')


def call(method, path, body=None):
    raw = json.dumps(body).encode() if body is not None else b''
    st, hdrs, out = pfapp.dispatch(method, path, raw, {'Content-Type': 'application/json'})
    return st, json.loads(out)


# what the read will find, named
lines = [json.loads(x) for x in open(os.environ['TRACK2P_FAKE_GC'], encoding='utf-8')]
units = [x for x in lines if x['type'] == 'unit']
named = storage_apply.name_read({'inventory': next(x for x in lines if x['type'] == 'inventory')['items'],
                                 'units': units})
copies = [dict(c, unit_id=u['unit_id']) for u in named['units'] for c in u['copies']]
by_name = {}
for c in copies:
    by_name.setdefault(c['name'], []).append(c)
DUP = max(by_name, key=lambda n: len(by_name[n]))       # the name with the most stored copies
ONE = next(n for n in by_name if n != DUP)                # one more item, held as a set-aside purchase
SET_ASIDE = by_name[ONE][0]['asset_id']
MAIN = WEB['items'][0]

conn = db.connect()
with conn:
    conn.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
                 "VALUES (?, 'fake1', 'active', 1, 1, 1)", (A,))

    def holding(name, price):
        return conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, buy_price, "
                            "buy_currency, created_at, updated_at) VALUES (?,?,?,0,'draft',?,'GBP',1,1)",
                            (A, name, name, price)).lastrowid
    h_dup = holding(DUP, 0.50)
    for i in range(len(by_name[DUP]) + 2):               # two more stand-ins than the units hold
        conn.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, in_storage, origin, "
                     "first_seen_at, last_seen_at) VALUES (?,?,?,0,1,'workbook',1,1)", (A, f'wb0805-{i}', h_dup))
    h_one = holding(ONE, 1.25)
    conn.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, in_storage, origin, "
                 "first_seen_at, last_seen_at) VALUES (?,?,?,0,0,'never_seen',1,1)", (A, SET_ASIDE, h_one))
    conn.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, cls, "
                 "status, decision, decided_at) VALUES (?,?,?,?,'never_seen',1,'storage','done','storage',1)",
                 (A, SET_ASIDE, h_one, ONE))
    h_main = holding(MAIN['market_hash_name'], 2.00)
    conn.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, in_storage, first_seen_at, "
                 "last_seen_at) VALUES (?,?,?,1,0,1,1)", (A, MAIN['asset_id'], h_main))
    holdings.recount(conn, A, NOW)
conn.close()


def dump():
    """The book, minus the read's own rows and times that move."""
    c = db.connect()
    out = {}
    for t in ('holdings', 'holding_assets', 'inventory_changes'):
        cols = [r[1] for r in c.execute(f'PRAGMA table_info({t})') if r[1] not in ('updated_at', 'last_seen_at')]
        q = f"SELECT {', '.join(cols)} FROM {t}" + (" WHERE change != 'storage_read'" if t == 'inventory_changes' else '')
        out[t] = sorted(json.dumps(dict(zip(cols, r)), sort_keys=True, default=str) for r in c.execute(q))
    c.close()
    return out


def qty(name):
    return next((h['quantity'] for h in holdings.list_holdings(A) if h['market_hash_name'] == name), 0)


def read(dry_run=False):
    st, j = call('POST', '/api/storage/read', {'steamid': A, 'dry_run': dry_run})
    if st != 200 or j['data']['state'] != 'running':
        return j['data']
    for _ in range(300):
        st, j = call('GET', '/api/storage/status?steamid=' + A)
        if j['data']['state'] != 'running':
            break
        time.sleep(0.1)
    return j['data']


START = dump()
q_dup = qty(DUP)


def read_at():
    from portfolio import summary
    return next(x for x in summary.first_screen()['accounts'] if x['steamid'] == A).get('storage_read_at')


chk('Home: not read yet (its stored copies are the 5 Aug workbook\'s)', read_at() is None)

print('a read, applied')
s = read()
rep = s.get('report') or {}
chk('it reads, checks out and is applied', s['state'] == 'done' and s.get('applied') and not s.get('blocked'), s)
chk('every copy in a unit is counted: the set-aside purchase again, the rest added',
    rep.get('moved') == 1 and rep.get('added') == len(copies) - 1, rep)
chk('every stand-in stops counting', rep.get('retired') == len(by_name[DUP]) + 2, rep)
c = db.connect()
rows = {r['asset_id']: dict(r) for r in c.execute('SELECT * FROM holding_assets WHERE steamid=?', (A,))}
c.close()
ok = all(rows.get(x['asset_id'], {}).get('in_storage') == 1 and rows[x['asset_id']]['storage_unit_id'] == x['unit_id']
         and rows[x['asset_id']]['float'] == x['float'] and rows[x['asset_id']]['paint_seed'] == x['paint_seed']
         for x in copies)
chk('... each in its own unit, with its float and pattern', ok)
linked = [r for r in rows.values() if r['origin'] == 'workbook' and r['storage_retired_by']]
chk('each stand-in a real copy replaces is linked to it, the 2 left over to the read',
    sum(1 for r in linked if not r['storage_retired_by'].startswith('read:')) == len(by_name[DUP])
    and sum(1 for r in linked if r['storage_retired_by'].startswith('read:')) == 2, len(linked))
chk(f'{DUP}: the real copies replace the stand-ins', q_dup == len(by_name[DUP]) + 2 and qty(DUP) == len(by_name[DUP]),
    (q_dup, qty(DUP)))
chk('the set-aside purchase counts again, at its price', qty(ONE) == len(by_name[ONE]))
chk('the main inventory copy is untouched', rows[MAIN['asset_id']]['present'] == 1 and qty(MAIN['market_hash_name']) == 1)
chk('items never held get a holding', rep.get('new_holdings') and all(qty(n) for n in by_name), rep.get('new_holdings'))
chk('Home: the account says when its Storage Units were read', read_at() == NOW, read_at())

print('what the screens get')
st, j = call('GET', '/api/accounts')
lr = j['data']['storage']['accounts'][A]['last_read']
chk('Settings: the last read, applied, in brief', lr['status'] == 'applied' and lr['detail']['units'] == len(units)
    and lr['detail']['report']['after']['stored'] == len(copies), lr)
chk('... with no undo record and no copy list in it', 'undo' not in json.dumps(lr) and 'items' not in lr['detail']['report'])
chk('... and the units', sorted((u['unit_id'], u['item_count'], u['loaded'])
                                for u in j['data']['storage']['accounts'][A]['units'])
    == sorted((u['unit_id'], u['item_count'], u['loaded']) for u in units))
chk('no token anywhere in the reply', TOKEN not in json.dumps(j) and TOKEN.split('.')[1] not in json.dumps(j))
st, j = call('GET', '/api/confirmations')
srs = j['data']['storage_reads']
chk('Changes lists the read with one Undo', len(srs) == 1 and srs[0]['can_undo'] and srs[0]['status'] == 'done'
    and srs[0]['report']['after']['stored'] == len(copies), srs)
chk('... and keeps it out of Answered', not any(a['change'] == 'storage_read' for a in j['data']['answered']))
FIRST = srs[0]['id']

print('a second read of the same units')
AFTER1 = dump()
s2 = read()
rep2 = s2.get('report') or {}
chk('changes nothing', s2.get('applied') and rep2.get('added') == 0 and rep2.get('moved') == 0
    and rep2.get('retired') == 0 and dump() == AFTER1, rep2)
st, j = call('GET', '/api/confirmations')
srs = j['data']['storage_reads']
chk('only the newest read can be undone', [r['can_undo'] for r in srs] == [True, False], srs)
st, j = call('POST', '/api/confirmations/undo', {'id': FIRST})
chk("the first read's Undo is refused while the second stands", st >= 400 and 'newer' in json.dumps(j), j)
st, j = call('POST', '/api/confirmations/undo', {'id': srs[0]['id']})
chk('the second read undone: the book as after the first', st == 200 and dump() == AFTER1, j)
st, j = call('POST', '/api/confirmations/undo', {'id': FIRST})
chk('the first read undone: the book exactly as before both', st == 200 and dump() == START, j)
st, j = call('GET', '/api/confirmations')
chk('Changes says both are undone', [r['status'] for r in j['data']['storage_reads']] == ['undone', 'undone'])
chk('the stand-ins count again', qty(DUP) == q_dup)

print('the daily web read after a read')
s3 = read()
chk('read again and applied', s3.get('applied'), s3)
stored_before = {a for a, r in rows.items() if r['in_storage'] == 1 and r['origin'] == storage_apply.ORIGIN}
web_items = [{'asset_id': x['asset_id'], 'market_hash_name': x['market_hash_name']} for x in WEB['items']]
holdings.apply_inventory(A, web_items, complete=True)        # the baseline
holdings.apply_inventory(A, web_items, complete=True)        # the next day: nothing in a unit is on it
c = db.connect()
still = {r['asset_id'] for r in c.execute("SELECT asset_id FROM holding_assets WHERE steamid=? AND in_storage=1 "
                                          "AND origin=?", (A, storage_apply.ORIGIN))}
gone = c.execute("SELECT COUNT(*) FROM inventory_changes WHERE steamid=? AND change='gone' AND asset_id IN (%s)"
                 % ','.join('?' * len(still)), (A, *still)).fetchone()[0]
c.close()
chk('no stored copy is marked gone, and all still count', stored_before <= still and gone == 0, (len(still), gone))

print('no storage guesses (Step 8)')
from portfolio import confirmations as cf  # noqa: E402
c = db.connect()
with c:
    c.execute("INSERT INTO market_purchases (steamid, purchaseid, asset_id, bought_ts, market_hash_name, paid_amount, "
              "paid_currency, fetched_ts) VALUES (?, 'p-unseen', 'unseen-1', ?, 'Recoil Case', 30, 'GBP', 1)", (A, NOW - 86400))
    c.execute("INSERT INTO inventory_changes (steamid, asset_id, name, change, noticed_at, cls, status) "
              "VALUES (?, 'old-open', 'Recoil Case', 'never_seen', 1, 'storage', 'open')", (A,))
c.close()
cf.refresh()
c = db.connect()
open_ns = c.execute("SELECT COUNT(*) FROM inventory_changes WHERE change='never_seen' AND status='open'").fetchone()[0]
done_ns = c.execute("SELECT COUNT(*) FROM inventory_changes WHERE change='never_seen' AND status='done'").fetchone()[0]
c.close()
chk('a Market purchase no read has seen is not asked about as "in a Storage Unit"; open questions go', open_ns == 0)
chk('... answered ones stay, with their Undo', done_ns == 1)
st, j = call('GET', '/api/confirmations')
chk('no "Never seen" group, no "All in Storage Units" answer', 'never_seen' not in [g['key'] for g in j['data']['groups']]
    and all(g['apply_label'] != 'All in Storage Units' for g in j['data']['groups']), [g['key'] for g in j['data']['groups']])

print("a read whose names don't check out")
WEB_READ[0] = {**WEB, 'items': [dict(x, market_hash_name='Something Else') if i == 0 else x
                                for i, x in enumerate(WEB['items'])]}
before = dump()
s4 = read()
chk('changes nothing and says why', not s4.get('applied') and "didn't check out" in (s4.get('blocked') or '')
    and dump() == before, s4)
st, j = call('GET', '/api/accounts')
chk('Settings shows it blocked', j['data']['storage']['accounts'][A]['last_read']['status'] == 'blocked')
WEB_READ[0] = WEB

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all ok')
