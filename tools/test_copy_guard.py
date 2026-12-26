#!/usr/bin/env python3
"""One Copy, counted once (portfolio/copy_guard.py; owner, 20 Oct 2026), on a
throwaway Portfolio, local data only.

Checks:
  * an item taken out of a Storage Unit (a new asset id in the inventory)
    replaces its stored Copy: by Steam's history ("Retrieved from Storage
    Unit") or by the same float and Pattern; its cost follows it; counted
    once; Undo counts the stored one again and it is never settled again by
    itself; its event's window lists it, with Undo;
  * a new copy with no proof is not settled but flagged (Data checks); one
    bought on the Steam Market is a second Copy, not flagged;
  * the standing check: the same float and Pattern counted twice, a Storage
    Unit holding more counted copies than Steam says;
  * nothing is hidden any more: a copy first seen before the 9 Oct cut-off
    is asked (and answered Keep by itself), not hidden; the copies hidden
    on 9 Oct count once (the marketable ones), each an answered Keep, and
    their whole Undo hides them again.

    python -X utf8 tools/test_copy_guard.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='copyguard-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import clock, db  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


NOW = int(time.time()) // 60 * 60
clock.now = lambda: NOW
DAY = 86400
db.init()
from portfolio import auto_answers, confirmations, copy_guard, flags, holdings, timeline  # noqa: E402

A = '76561190000000001'
READ = NOW - 3 * DAY                          # the last Storage Units read
c = db.connect()
with c:
    c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
              "VALUES (?, 'a', 'active', 1, 1, 1)", (A,))
    c.execute("INSERT INTO storage_reads (steamid, at, status, detail_json) VALUES (?, ?, 'applied', '{}')", (A, READ))
    c.execute("INSERT INTO storage_units (steamid, unit_id, name, item_count, loaded_count, read_at) "
              "VALUES (?, 'U1', 'Cases', 4, 4, ?)", (A, READ))

    def copy(aid, name, present=0, stored=1, **kw):
        hid = holdings.holding_for(c, A, name, NOW)
        cols = {'steamid': A, 'asset_id': aid, 'holding_id': hid, 'present': present, 'in_storage': stored,
                'storage_unit_id': 'U1' if stored else None, 'first_seen_at': READ - DAY, 'last_seen_at': READ, **kw}
        c.execute(f"INSERT INTO holding_assets ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                  list(cols.values()))
        return hid

    def arrive(aid, name, at, **kw):
        hid = copy(aid, name, present=1, stored=0, first_seen_at=at, last_seen_at=NOW, **kw)
        c.execute("INSERT INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, "
                  "last_seen_at, status) VALUES (?, ?, ?, ?, 'arrived', ?, ?, 'open')", (A, aid, hid, name, at, at - 600))
        return hid

    def history(ts, kind, desc, ins, key):
        c.execute('INSERT INTO inv_events (steamid, event_ts, kind, description, items_out, items_in, dedup_key, '
                  "fetched_ts) VALUES (?, ?, ?, ?, '[]', ?, ?, 1)", (A, ts, kind, desc, json.dumps(ins), key))

    # 1: a case taken out (Steam's history says so); its stored copy cost £0.40
    copy('S1', 'Kilowatt Case', cost=0.40, cost_currency='GBP', cost_source='market')
    arrive('N1', 'Kilowatt Case', NOW - 3600)
    history(NOW - 3700, 'storage_return', 'Retrieved from Storage Unit', ['Kilowatt Case'], 'h1')
    # 2: a skin taken out: same float and Pattern (no history line)
    copy('S2', 'AK-47 | Redline (Field-Tested)', float=0.2512345678, paint_seed=661)
    arrive('N2', 'AK-47 | Redline (Field-Tested)', NOW - 3600, float=0.2512345678, paint_seed=661)
    # 3: a capsule arrived, nothing says from where, two stored ones count: flagged, not settled
    copy('S3', 'Budapest Capsule')
    copy('S3b', 'Budapest Capsule')
    arrive('N3', 'Budapest Capsule', NOW - 3600)
    # 4: a case bought on the Steam Market (a second Copy): neither settled nor flagged
    copy('S4', 'Fracture Case')
    arrive('N4', 'Fracture Case', NOW - 3600)
    c.execute("INSERT INTO market_purchases (steamid, purchaseid, asset_id, bought_ts, market_hash_name, paid_amount, "
              "paid_currency, fetched_ts) VALUES (?, 'p4', 'N4', ?, 'Fracture Case', 30, 'GBP', 1)", (A, NOW - 4000))
    # 5: the same float and Pattern counted twice (two stored copies)
    copy('T1', 'M4A4 | Temukau (Field-Tested)', float=0.31, paint_seed=5)
    copy('T2', 'M4A4 | Temukau (Field-Tested)', float=0.31, paint_seed=5)
    holdings.recount(c, A, NOW)
c.close()


def qty(name):
    c = db.connect()
    try:
        return c.execute('SELECT quantity FROM holdings WHERE market_hash_name=?', (name,)).fetchone()[0]
    finally:
        c.close()


def row(aid):
    c = db.connect()
    try:
        return dict(c.execute('SELECT * FROM holding_assets WHERE asset_id=?', (aid,)).fetchone())
    finally:
        c.close()


print('before: the items taken out count twice')
chk('the case: 2 (stored + taken out)', qty('Kilowatt Case') == 2, qty('Kilowatt Case'))

print('taken out of a Storage Unit: counted once')
confirmations.refresh()
chk("Steam's history: the case counts once", qty('Kilowatt Case') == 1, qty('Kilowatt Case'))
s1, n1 = row('S1'), row('N1')
chk('... its stored copy retired by the new one', s1['in_storage'] == 0 and s1['storage_retired_by'] == 'N1', s1)
chk('... and its cost followed it', n1['cost'] == 0.40 and n1['cost_source'] == 'market', (n1['cost'], n1['cost_source']))
chk('the same float and Pattern: the skin counts once', qty('AK-47 | Redline (Field-Tested)') == 1
    and row('S2')['storage_retired_by'] == 'N2')
chk('no proof: the capsule is not settled (3 count)', qty('Budapest Capsule') == 3 and row('S3')['in_storage'] == 1)
chk('bought: the second case is a second Copy', qty('Fracture Case') == 2 and row('S4')['in_storage'] == 1)

print('the standing check (Data checks)')
c = db.connect()
found = {f['subject'].split(':')[0]: f for f in copy_guard.check(c)}
subjects = [f['subject'] for f in copy_guard.check(c)]
c.close()
chk('the capsule with no proof is flagged', any(s == f'maybe:{A}:N3' for s in subjects), subjects)
chk('the bought case is not', not any('N4' in s for s in subjects))
chk('the same float and Pattern counted twice is flagged', any(s.startswith('twin:M4A4') for s in subjects))
chk('the unit counts 5 where Steam says 4: flagged', any(s == f'unit:{A}:U1' for s in subjects), subjects)
flags.scan()
chk('... shown as flags', sum(1 for f in flags.view()['flags'] if f['kind'] == 'copy_twice' and f['status'] == 'open') == 3,
    [f['subject'] for f in flags.view()['flags'] if f['kind'] == 'copy_twice'])

print("the event's window and Undo")
timeline.rebuild(force=True)
ev = next(e for e in timeline.page(kind='storage')['events'])
w = timeline.event(ev['id'])
ra = [a for a in w['answers'] if a['change'] == 'retrieved']
chk('the "Retrieved from Storage Unit" event lists it, answered automatically, with Undo', ra and ra[0]['auto']
    and ra[0]['can_undo'], w['answers'])
r = confirmations.undo(ra[0]['id'])
chk('Undo: the stored copy counts again, the cost goes back', r['ok'] and qty('Kilowatt Case') == 2
    and row('S1')['in_storage'] == 1 and row('N1')['cost'] is None, (r, qty('Kilowatt Case'), row('N1')['cost']))
confirmations.refresh()
chk('... and it is never settled again by itself', qty('Kilowatt Case') == 2)

print('nothing hidden any more')
c = db.connect()
with c:
    c.execute("INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, 1)", (holdings.BASELINE_KEY, str(NOW)))
    hid = holdings.holding_for(c, A, 'Revolution Case', NOW)
    c.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, first_seen_at, last_seen_at) "
              "VALUES (?, 'old1', ?, 1, ?, ?)", (A, hid, NOW - 10 * DAY, NOW))
    holdings.reconcile(c, NOW)
c.close()
chk('a copy first seen before the cut-off is asked, not hidden', row('old1')['review'] == 'pending', row('old1')['review'])
auto_answers.apply_open()
chk('... and counted by itself', row('old1')['review'] == 'kept' and qty('Revolution Case') == 1)

c = db.connect()
with c:
    for aid, name, marketable in (('b1', 'Dreams & Nightmares Case', 1), ('b2', 'Dreams & Nightmares Case', 1),
                                  ('b3', '2025 Service Medal', 0)):
        hid = holdings.holding_for(c, A, name, NOW)
        c.execute('UPDATE holdings SET marketable=? WHERE id=?', (marketable, hid))
        c.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, in_storage, first_seen_at, "
                  "last_seen_at, review) VALUES (?, ?, ?, ?, ?, ?, ?, 'baseline')",
                  (A, aid, hid, 1 if aid != 'b2' else 0, 1 if aid == 'b2' else 0, NOW - 20 * DAY, NOW))
    holdings.recount(c, A, NOW)
c.close()
chk('the hidden copies do not count', qty('Dreams & Nightmares Case') == 0)
r = copy_guard.count_hidden()
chk('counted once: the 2 marketable ones (inventory and Storage Unit)', r['counted'] == 2
    and qty('Dreams & Nightmares Case') == 2 and qty('2025 Service Medal') == 0, (r, qty('Dreams & Nightmares Case')))
c = db.connect()
keep = c.execute("SELECT COUNT(*) FROM inventory_changes WHERE change='unregistered' AND decision='keep' "
                 "AND json_extract(evidence, '$.source')='hidden_9oct' AND json_extract(evidence, '$.auto')=1").fetchone()[0]
c.close()
chk('... each an answered Keep, answered automatically', keep == 2, keep)
chk('... once only', copy_guard.count_hidden() is None)
chk('the whole Undo hides them again', copy_guard.uncount_hidden() == 2 and qty('Dreams & Nightmares Case') == 0
    and row('b1')['review'] == 'baseline')

print()
print('FAILED: ' + ', '.join(fails) if fails else 'all ok')
sys.exit(1 if fails else 0)
