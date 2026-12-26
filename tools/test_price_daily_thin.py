#!/usr/bin/env python3
"""The Portfolio's daily prices thin to one day a week after 90 days
(portfolio/portfolio/price_history.thin; Phase 9 "thin after a year",
Phase D 2026-10-12: 90 days, for the SD card).

price_daily grows by every item the whole-market reads see (DMarket,
Waxpeer: about 5 MB a day on the Pi). Worked out by hand: "now" is 7 Jan
2026 12:00 UTC, so days before 2025-10-09 are over 90 days old. DMarket rows run daily from Mon 15 Sep to
20 Oct 2025; Waxpeer rows only 15-17 Sep.
  * an unheld item's DMarket line keeps 21 Sep, 28 Sep, 5 Oct, 8 Oct (the
    newest old day of the week 6-12 Oct) and every day from 9 Oct: 16 rows;
  * its Waxpeer line is thinned on its own and keeps 17 Sep;
  * an item you hold keeps every day;
  * a second run the same day changes nothing.
The switch from a year to 90 days: a run with the old setting, then one
with the new, thins the whole gap between the two cut-offs exactly once.

    python -X utf8 tools/test_price_daily_thin.py
"""
import atexit
import calendar
import datetime
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='price-daily-thin-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import db  # noqa: E402
from portfolio import price_history  # noqa: E402

fails = []
NOW = calendar.timegm((2026, 1, 7, 12, 0, 0))


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


def add_days(conn, name, source, first, n):
    for i in range(n):
        d = (first + datetime.timedelta(days=i)).isoformat()
        conn.execute("INSERT INTO price_daily (market_hash_name, source, kind, win, day, open, close, min, max, median, "
                     "count, currency, first_ts, last_ts) VALUES (?,?,'ask','',?,1,1,1,1,1,1,'USD',0,0)", (name, source, d))


def days_of(name, source):
    conn = db.connect()
    try:
        return [r[0][5:] for r in conn.execute('SELECT day FROM price_daily WHERE market_hash_name=? AND source=? '
                                               'ORDER BY day', (name, source))]
    finally:
        conn.close()


db.init()
conn = db.connect()
with conn:
    add_days(conn, 'Unheld Knife', 'dmarket', datetime.date(2025, 9, 15), 36)
    add_days(conn, 'Unheld Knife', 'waxpeer', datetime.date(2025, 9, 15), 3)
    add_days(conn, 'Held Knife', 'dmarket', datetime.date(2025, 9, 15), 36)
    conn.execute("INSERT INTO holdings (steamid, market_hash_name, quantity, created_at, updated_at) "
                 "VALUES ('76561190000000001', 'Held Knife', 1, 1, 1)")
conn.close()

chk('the cut-off is 90 days', price_history.THIN_AFTER_DAYS == 90, price_history.THIN_AFTER_DAYS)
r = price_history.thin(now=NOW)
chk("an unheld item's line keeps one day a week before the cut-off, every day after it",
    days_of('Unheld Knife', 'dmarket') == ['09-21', '09-28', '10-05', '10-08'] + [f'10-{d:02d}' for d in range(9, 21)],
    days_of('Unheld Knife', 'dmarket'))
chk('each marketplace\'s line is thinned on its own', days_of('Unheld Knife', 'waxpeer') == ['09-17'],
    days_of('Unheld Knife', 'waxpeer'))
chk('an item you hold keeps every day', len(days_of('Held Knife', 'dmarket')) == 36, len(days_of('Held Knife', 'dmarket')))
chk('it says how many rows went (20 + 2)', r.get('deleted') == 22, r)
chk('a second run the same day changes nothing', price_history.thin(now=NOW).get('deleted') == 0)

print('the switch from a year to 90 days')
conn = db.connect()
with conn:
    conn.execute('DELETE FROM price_daily')
    add_days(conn, 'Unheld Knife', 'dmarket', datetime.date(2024, 11, 4), 430)    # Mon 4 Nov 2024 .. 7 Jan 2026
    add_days(conn, 'Held Knife', 'dmarket', datetime.date(2024, 11, 4), 430)
conn.close()
db.set_setting(price_history.THIN_KEY, '')
NEW = price_history.THIN_AFTER_DAYS
price_history.THIN_AFTER_DAYS = 365
price_history.thin(now=NOW)                      # what the Pi ran until now
price_history.THIN_AFTER_DAYS = NEW
r = price_history.thin(now=NOW + 86400)          # the first run after the update: cut-off 2025-10-10
cut = datetime.date(2025, 10, 10)
want = {}
for i in range(430):
    d = datetime.date(2024, 11, 4) + datetime.timedelta(days=i)
    want[d if d >= cut else tuple(d.isocalendar())[:2]] = d.isoformat()    # newest day before the cut-off per week
conn = db.connect()
got = [r[0] for r in conn.execute("SELECT day FROM price_daily WHERE market_hash_name='Unheld Knife' ORDER BY day")]
conn.close()
chk('every week before the new cut-off keeps one day, its newest; every day after it stays',
    got == sorted(want.values()), [x for x in got if x not in want.values()][:4] or sorted(set(want.values()) - set(got))[:4])
chk('the weeks the year-long cut-off had already thinned are left as they were (Sun 29 Dec 2024 kept)',
    '2024-12-29' in got and '2024-12-28' not in got)
chk('the week the new cut-off splits keeps its newest old day (Thu 9 Oct 2025) and every day from Fri 10 Oct',
    [x for x in got if '2025-10-06' <= x <= '2025-10-12'] == ['2025-10-09', '2025-10-10', '2025-10-11', '2025-10-12'],
    [x for x in got if '2025-10-06' <= x <= '2025-10-12'])
chk('the held item keeps all 430 days', len(days_of('Held Knife', 'dmarket')) == 430)
chk('a second run changes nothing', price_history.thin(now=NOW + 86400).get('deleted') == 0)

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
