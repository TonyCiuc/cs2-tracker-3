#!/usr/bin/env python3
"""Trending's "buy on Steam, sell on Skinport" note uses the real Skinport fee.

skinport_attach() priced the Skinport sale with config.SKINPORT_FEE_PERCENT
(12%), while Skinport's fee is 8% (marketplaces/fees.py) and Settings can
change it. This puts one Skinport item in a throwaway cs2tracker.db and
checks the row's edge (`arb.feePercent`):
  * with the Portfolio not loaded, the fallback is 8%;
  * with the Portfolio loaded and Skinport's fee set to 5% in Settings, 5%.

    python -X utf8 tools/test_skinport_fee.py
"""
import os
import shutil
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _no_net(req, *a, **k):
    raise OSError('network blocked in test_skinport_fee')


urllib.request.urlopen = _no_net
TMP = tempfile.mkdtemp(prefix='skinport-fee-')
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets'),
                   'CS2T_SPEED_DIR': TMP, 'TRACK2P_FAKE_STEAM': '1'})
sys.path.insert(0, os.path.join(ROOT, 'app'))
import server  # noqa: E402

fails = []
NAME = 'AK-47 | Redline (Field-Tested)'


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


def edge_fee():
    """The fee the Trending row's Steam -> Skinport edge was worked out with."""
    rows = server.skinport_attach([{'hashName': NAME, 'sellPrice': 10.0, 'volume24h': 50, 'volumeKnown': True}])
    return (rows[0].get('arb') or {}).get('feePercent')


server.DB_PATH = os.path.join(TMP, 'cs2tracker.db')
server.init_db()
conn = server.get_db()
server._skinport.ensure_tables(conn)
now = int(time.time())
with conn:
    conn.execute('INSERT INTO skinport_items (market_hash, currency, min_price, quantity, variants, updated_at) '
                 "VALUES (?, 'GBP', 11.0, 20, 1, ?)", (NAME, now))
    conn.execute('INSERT INTO skinport_sales (market_hash, currency, v24_volume, v24_median, variants) '
                 "VALUES (?, 'GBP', 5, 12.0, 1)", (NAME,))
conn.close()

chk('without the Portfolio the edge uses Skinport\'s 8%', edge_fee() == 8.0, edge_fee())
server.pf_bridge.load()
from marketplaces import markets  # noqa: E402  (the Portfolio's, loaded above)
markets.set_fee('skinport', 5)
chk('with Skinport set to 5% in Settings the edge uses 5%', edge_fee() == 5.0, edge_fee())

print()
shutil.rmtree(TMP, ignore_errors=True)
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
