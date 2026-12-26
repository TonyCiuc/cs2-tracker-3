#!/usr/bin/env python3
"""Platform redesign, step 1 (owner, 20 Oct 2026): Tokens never make
duplicates, and a token item shows its token cost. A throwaway Portfolio,
local data only (the Credits Audit read is replaced by fixed rows).

Checks (the plan's scenarios):
  29  the Credits Audit read twice: every Redemption kept once, by Steam's
      own (account, asset id);
  37  two Redemptions of the same item in the same minute: both kept;
  17  a Redemption whose item left before any inventory read: listed in
      Tokens as not seen, and no holding or Copy is made for it;
  and: the inventory read that shows a redeemed copy counts it once (one
  asset id, one Copy), however often it runs, with its exact token cost on
  that Copy and on no other; a refund lowers that cost (30).

    python -X utf8 tools/test_token_no_dupes.py
"""
import atexit
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='tokendupes-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import clock, db  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


NOW = 1792483200
clock.now = lambda: NOW
SID = '76561190000000001'
db.init()
c = db.connect()
with c:
    c.execute("INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) "
              "VALUES (?, 'a', 'active', 1, 1, 1)", (SID,))
    c.execute("INSERT INTO token_purchases (steamid, purchased_at, description, amount, currency, quantity, tournament, "
              "dedup_key, recorded_at) VALUES (?,?,?,7.5,'GBP',1000,'Cologne 2026','tp1',1)",
              (SID, NOW - 90 * 86400, 'Counter-Strike 2 1,000 Cologne 2026 Tokens'))
    c.execute("INSERT INTO app_settings (key, value, updated_at) VALUES ('changes.auto', '0', 1) "
              "ON CONFLICT(key) DO UPDATE SET value='0'")
c.close()

from steam import tokens as stokens  # noqa: E402
from portfolio import corrections, holdings, tokens  # noqa: E402

AT = NOW - 10 * 86400
ROWS = [
    {'asset_id': '5001', 'transaction_date': AT, 'item_description': 'Sticker | INS | Cologne 2026', 'tokens': -2,
     'action': 'Purchased', 'balance_after': 998, 'tournament': 'Cologne 2026'},
    {'asset_id': '5002', 'transaction_date': AT, 'item_description': 'Sticker | INS | Cologne 2026', 'tokens': -2,
     'action': 'Purchased', 'balance_after': 996, 'tournament': 'Cologne 2026'},     # the same minute (37)
    {'asset_id': '5003', 'transaction_date': AT, 'item_description': 'Charm | Left Before Any Read', 'tokens': -4,
     'action': 'Purchased', 'balance_after': 992, 'tournament': 'Cologne 2026'},     # never seen (17)
]
stokens.read_credits_audit_history = lambda sid, known=frozenset(), complete=False: {
    'ok': True, 'reason': None, 'rows': [dict(r) for r in ROWS], 'first_page_rows': len(ROWS), 'reached_end': True}

r1 = stokens.sync_redemptions(SID)
r2 = stokens.sync_redemptions(SID)
c = db.connect()
n = c.execute('SELECT COUNT(*) FROM token_redemptions').fetchone()[0]
c.close()
chk('29: read twice, every Redemption once', n == 3 and r1['stored'] == 3 and r2['stored'] == 0, (n, r1, r2))
chk('37: two in the same minute, both kept', {r['asset_id'] for r in stokens.get_redemptions(SID)} >= {'5001', '5002'})

item = {'market_hash_name': 'Sticker | INS | Cologne 2026', 'name': 'Sticker | INS | Cologne 2026'}
for _ in range(3):
    holdings.apply_inventory(SID, [{**item, 'asset_id': '5001'}, {**item, 'asset_id': '5002'}], complete=True)
c = db.connect()
copies = c.execute('SELECT COUNT(*) FROM holding_assets').fetchone()[0]
hs = [dict(r) for r in c.execute('SELECT market_hash_name, quantity FROM holdings')]
c.close()
chk('one asset id, one Copy, however often it is read', copies == 2 and hs == [
    {'market_hash_name': 'Sticker | INS | Cologne 2026', 'quantity': 2}], (copies, hs))

L = tokens.ledger(SID, details=False)
unseen = [r for r in L['redemptions'] if r['asset_id'] == '5003']
chk('17: the item that left first: listed as not seen', unseen and unseen[0]['where']['state'] == 'unseen')
chk('17: ... and no holding was made for it', not any('Left Before' in h['market_hash_name'] for h in hs))

corrections.from_token_names()
corrections.from_token_names()
c = db.connect()
costs = {r['asset_id']: (r['cost'], r['cost_source']) for r in c.execute('SELECT asset_id, cost, cost_source '
                                                                        'FROM holding_assets')}
logged = c.execute('SELECT COUNT(*) FROM copy_cost_log').fetchone()[0]
h = c.execute('SELECT buy_price, cost_known, quantity FROM holdings').fetchone()
c.close()
chk('each redeemed Copy shows its exact token cost (2 tokens at £0.0075)', costs == {'5001': (0.015, 'token'),
                                                                                      '5002': (0.015, 'token')}, costs)
chk('costed once, not again on the next run', logged == 2, logged)
chk('the holding: 2 copies at £0.015', tuple(h) == (0.015, 2, 2), tuple(h))

c = db.connect()
with c:
    c.execute("UPDATE token_redemptions SET refunded_at=?, refunded_tokens=1 WHERE asset_id='5001'", (NOW,))
c.close()
corrections.from_token_names()
c = db.connect()
r = c.execute("SELECT cost FROM holding_assets WHERE asset_id='5001'").fetchone()
c.close()
chk('30: a partial refund lowers that Copy\'s token cost', r['cost'] == 0.0075, r['cost'])

print()
print('FAILED: ' + ', '.join(fails) if fails else 'all ok')
sys.exit(1 if fails else 0)
