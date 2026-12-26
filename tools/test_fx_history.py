#!/usr/bin/env python3
"""Each day's exchange rate for the History charts (core/fx.backfill, day_rates).

  * the first run asks once for the whole range, later runs only for new days;
  * a weekend or holiday uses the last working day's rate, a long gap none;
  * a failed or held request stores nothing and is not marked done.

    python -X utf8 tools/test_fx_history.py
"""
import atexit
import os
import shutil
import sys
import tempfile
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['TRACK2P_DATA'] = tempfile.mkdtemp(prefix='fxhist-')
atexit.register(shutil.rmtree, os.environ['TRACK2P_DATA'], True)   # /tmp is RAM on the Pi
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import clock, db, fx  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


class R:
    def __init__(self, status, data):
        self.status, self.ok, self._d = status, status == 200, data

    def json(self):
        return self._d


asked, reply = [], {'status': 200}


def fake(source, family, method, url, **kw):
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    asked.append((q.get('from'), q.get('to')))
    if reply['status'] != 200:
        return R(reply['status'], None)
    days = ['2026-10-01', '2026-10-02', '2026-10-05', '2026-10-06', '2026-10-07', '2026-10-08']
    return R(200, [{'date': d, 'base': 'GBP', 'quote': 'EUR', 'rate': 1.15 + i / 100,
                    'providers': [{'key': 'ECB', 'date': d, 'rate': 1.15 + i / 100}]}
                   for i, d in enumerate(days) if q['from'] <= d <= q['to']])


fx.http.request = fake
db.init()
NOW = 1791460800                          # 2026-10-08 12:00 UTC
clock.now = lambda: NOW
print('backfill')
chk('first run fetches', fx.backfill('GBP', days=10) == 'fetched')
chk('one request for the whole range', len(asked) == 1 and asked[0] == ('2026-09-28', '2026-10-08'), asked)
chk('second run the same day asks nothing', fx.backfill('GBP', days=10) == 'stored' and len(asked) == 1)
clock.now = lambda: NOW + 86400
fx.backfill('GBP', days=10)
chk('next day: only the new days', asked[-1] == ('2026-10-08', '2026-10-09'), asked[-1])

print('day rates')
r = fx.day_rates('GBP', 'EUR', '2026-10-01')
chk("a day's own rate", r.get('2026-10-02') == 1.16, r.get('2026-10-02'))
chk("Saturday uses Friday's", r.get('2026-10-03') == 1.16 and r.get('2026-10-04') == 1.16)
chk('before any stored day: left out', '2026-09-30' not in fx.day_rates('GBP', 'EUR', '2026-09-25'))
chk('same currency: nothing to convert', fx.day_rates('GBP', 'GBP', '2026-10-01') == {})

print('failures')
db.set_setting(fx.HISTORY_KEY % 'GBP', None)
reply['status'] = 503
chk('a failed request says so', fx.backfill('GBP', days=10) == 'failed')
chk('and is not marked done', db.get_setting(fx.HISTORY_KEY % 'GBP') is None)
chk('a currency Frankfurter has no base for is not asked', fx.backfill('XXX') == 'unsupported')

print('\nFX HISTORY VERIFIED' if not fails else f'\n*** {len(fails)} FAILED ***')
sys.exit(1 if fails else 0)
