#!/usr/bin/env python3
"""link_trust.refresh() on a busy database (24 Oct 2026): right after a
restart a background read held the Portfolio's database, refresh()'s write
of a value it works out again every time waited 5 s and /pf/api/needs
answered 500. Now that write is skipped; a setting owner saves still fails
loudly.

    python -X utf8 tools/test_link_trust_busy.py
"""
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))
from portfolio import link_trust as lt  # noqa: E402

fails = []


def chk(label, ok):
    print(('  ok   ' if ok else '  FAIL ') + label)
    if not ok:
        fails.append(label)


def busy(key, value):
    raise sqlite3.OperationalError('database is locked')


lt.db.set_setting = busy
try:
    lt._set_derived('venues.x.item_id', {'state': 'none'})
    chk('a worked-out value on a busy database: skipped, no error', True)
except sqlite3.OperationalError:
    chk('a worked-out value on a busy database: skipped, no error', False)
try:
    lt._set('venues.x.hint_window_override', {'lo_s': 0})
    chk('a setting owner saves on a busy database: still an error', False)
except sqlite3.OperationalError:
    chk('a setting owner saves on a busy database: still an error', True)
lt.db.set_setting = lambda k, v: (_ for _ in ()).throw(sqlite3.OperationalError('no such table: app_settings'))
try:
    lt._set_derived('venues.x.item_id', {})
    chk('any other database error: still an error', False)
except sqlite3.OperationalError:
    chk('any other database error: still an error', True)
src = open(lt.__file__, encoding='utf-8').read()
chk('refresh() writes only through _set_derived',
    src.count("_set_derived(f'venues.{mid}.item_id'") == 1 and src.count("_set_derived(f'venues.{mid}.hint_window'") == 1)

print('\nLINK TRUST BUSY VERIFIED' if not fails else f'\n*** {len(fails)} FAILED ***')
sys.exit(1 if fails else 0)
