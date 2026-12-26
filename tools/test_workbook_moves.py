#!/usr/bin/env python3
"""A Workbook cost follows its Copy to the account Steam sees it on
(portfolio/portfolio/holdings.reconcile).

Found live on 10 Oct: the Workbook lists AK-47 | Searing Rage (FT) at £4.56 on
one account, and that day's inventory read saw the Copy on the other. The
matching moved the Copy to the account Steam sees it on (right) but the cost
stayed behind on the emptied holding, so the item had no cost and the
Portfolio's money paid fell by £4.56. Throwaway DB, fake values.

    python -X utf8 tools/test_workbook_moves.py
"""
import atexit
import calendar
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='workbook-moves-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import db  # noqa: E402

fails = []
A, B = '76561190000000001', '76561190000000002'
AK, USP = 'AK-47 | Searing Rage (Field-Tested)', 'USP-S | Silent Shot (Battle-Scarred)'
T = lambda m, d: calendar.timegm((2026, m, d, 12, 0, 0))  # noqa: E731


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
db.set_setting('workbook.baseline_at', T(10, 9))
conn = db.connect()
with conn:     # the Workbook: both items on account A, one copy each, with their costs
    for name, cost in ((AK, 4.56), (USP, 0.89)):
        conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, buy_price, buy_currency, "
                     "created_at, updated_at) VALUES (?,?,?,1,'draft',?,'GBP',1,1)", (A, name, name, cost))
        hid = conn.execute('SELECT id FROM holdings WHERE steamid=? AND market_hash_name=?', (A, name)).fetchone()[0]
        conn.execute("INSERT INTO holding_assets (steamid, asset_id, holding_id, present, in_storage, first_seen_at, "
                     "last_seen_at, origin) VALUES (?,?,?,0,1,1,1,'workbook')", (A, f'wb0805:{hid}:1', hid))
    # B already holds the USP with a cost of its own: that cost is kept
    conn.execute("INSERT INTO holdings (steamid, market_hash_name, name, quantity, status, buy_price, buy_currency, "
                 "created_at, updated_at) VALUES (?,?,?,0,'draft',1.00,'GBP',1,1)", (B, USP, USP))
conn.close()

from portfolio import holdings  # noqa: E402


def row(sid, name):
    return next((h for h in holdings.list_holdings(include_empty=True)
                 if h['steamid'] == sid and h['market_hash_name'] == name), None)


def paid():
    return round(sum((h['buy_price'] or 0) * h['quantity'] for h in holdings.list_holdings()), 2)


# the next inventory read sees both Copies on account B
holdings.apply_inventory(B, [{'asset_id': 's1', 'market_hash_name': AK, 'name': AK},
                             {'asset_id': 's2', 'market_hash_name': USP, 'name': USP}], complete=True)
ak = row(B, AK)
chk('the AK is counted on the account Steam sees it on', ak and ak['quantity'] == 1 and row(A, AK)['quantity'] == 0,
    (ak and ak['quantity'], row(A, AK)['quantity']))
chk("and its Workbook cost (£4.56) goes with it", ak and ak['buy_price'] == 4.56, ak and ak['buy_price'])
chk("a holding that already has its own cost keeps it (the USP on B: £1.00)", row(B, USP)['buy_price'] == 1.00,
    row(B, USP)['buy_price'])

print('a Copy moved before this fix gets its cost back')
c = db.connect()
with c:
    c.execute('UPDATE holdings SET buy_price=NULL, buy_currency=NULL WHERE steamid=? AND market_hash_name=?', (B, AK))
c.close()
holdings.apply_inventory(B, [{'asset_id': 's1', 'market_hash_name': AK, 'name': AK},
                             {'asset_id': 's2', 'market_hash_name': USP, 'name': USP}], complete=True)
chk('the next read gives it back (£4.56)', row(B, AK)['buy_price'] == 4.56, row(B, AK)['buy_price'])
chk('money paid is £4.56 + £1.00: nothing lost in the move', paid() == 5.56, paid())

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
