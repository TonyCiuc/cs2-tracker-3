#!/usr/bin/env python3
"""One display currency for the whole app (app/currencies.py, core/currencies.py).

  * only currencies Steam can price in AND Frankfurter can convert;
  * the choice is stored server-side and refuses anything else;
  * the book (what costs are recorded in) is not touched by it;
  * Steam's price strings in those currencies parse.

    python -X utf8 tools/test_currency.py
"""
import atexit
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['TRACK2P_DATA'] = tempfile.mkdtemp(prefix='currency-')
atexit.register(shutil.rmtree, os.environ['TRACK2P_DATA'], True)   # /tmp is RAM on the Pi
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))
sys.path.insert(0, os.path.join(ROOT, 'app'))

import currencies  # noqa: E402
from core import currencies as core_cur, db, fx  # noqa: E402
from portfolio import pricing  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
print('the list')
codes = list(currencies.CURRENCIES)
chk('24 currencies, GBP EUR USD first', len(codes) == 24 and codes[:3] == ['GBP', 'EUR', 'USD'], codes)
chk('Steam numbers are unique', len(set(currencies.STEAM_CODES.values())) == len(codes))
chk('Frankfurter is asked for every one', set(fx.FX_QUOTES) == set(codes))
chk('no currency Frankfurter lacks (RUB, UAH, ARS...)', not ({'RUB', 'UAH', 'ARS', 'VND', 'CLP'} & set(codes)))

print('the setting')
chk('unset at first', core_cur.display() is None)
core_cur.set_display('eur')
chk('saved, upper-cased', core_cur.display() == 'EUR')
try:
    core_cur.set_display('RUB')
    chk('a currency outside the list is refused', False)
except ValueError:
    chk('a currency outside the list is refused', True)
chk('the refused one did not change it', core_cur.display() == 'EUR')
chk('the book currency is untouched', pricing.currency() == 'GBP')

print("Steam's price strings")
sys.path.insert(0, os.path.join(ROOT, 'app'))
import server  # noqa: E402
for s, want in [('¥ 1,234', 1234.0), ('₩ 12,345', 12345.0), ('Rp 12 345', 12345.0), ('R$ 12,34', 12.34),
                ('12,34 zł', 12.34), ('CHF 1.234,50', 1234.5), ('₺1.234,56', 1234.56), ('A$ 0.04', 0.04)]:
    got = server._parse_price(s)
    chk(f'{s!r} -> {want}', got is not None and abs(got - want) < 1e-9, got)

print('\nCURRENCY VERIFIED' if not fails else f'\n*** {len(fails)} FAILED ***')
sys.exit(1 if fails else 0)
