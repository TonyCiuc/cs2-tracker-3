#!/usr/bin/env python3
"""The daily data check audits each day once (app/server.py integrity_check).

It ran at every start, so seven restarts on 9 Oct printed the same finding
for 8 Oct seven times and rewrote its rows. This builds a throwaway
cs2tracker.db with one bad price recorded yesterday and checks:
  * the first check of yesterday finds it;
  * a second check of the same day is skipped and leaves the stored
    findings exactly as they were;
  * force=True audits it again.

    python -X utf8 tools/test_integrity_once.py
"""
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='integrity-once-')
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'app'))
import server  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


server.DB_PATH = os.path.join(TMP, 'cs2tracker.db')
server.init_db()
yesterday_noon = int((time.time() // 86400 - 1) * 86400 + 12 * 3600)
conn = server.get_db()
with conn:
    conn.execute("INSERT INTO price_history (market_hash, source, price, volume, recorded, currency) "
                 "VALUES ('Kilowatt Case', 'steam', 0, 10, ?, 'GBP')", (yesterday_noon,))
conn.close()

first = server.integrity_check(day_offset=1, quiet=True)
chk('the first check finds the bad price', [f['kind'] for f in first['findings']] == ['bad_price'], first)
stored = server.integrity_recent()
time.sleep(1.1)                    # a re-audit would stamp a new `checked` second
second = server.integrity_check(day_offset=1, quiet=True)
chk('a second check of the same day is skipped', second.get('skipped') == 'already audited', second)
chk('and leaves the stored findings as they were', server.integrity_recent() == stored)
again = server.integrity_check(day_offset=1, quiet=True, force=True)
chk('force=True audits it again', not again.get('skipped') and len(again['findings']) == 1, again)

print()
shutil.rmtree(TMP, ignore_errors=True)
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
