#!/usr/bin/env python3
"""The learned Steam budget ignores near-empty refused hours (core/budget.py).

On the Pi one refused hour had sent a single request (a leftover wait, not
Steam's limit), and it pinned the hourly budget at the floor of 30 for 14
days. Only a refused hour that sent at least MIN_SENT requests teaches it.

    python -X utf8 tools/test_budget_learning.py
"""
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='budget-learning-')
os.environ['TRACK2P_DATA'] = TMP
os.environ['CS2T_SECRETS_DIR'] = os.path.join(TMP, 'secrets')
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import budget, clock, db, request_log as rlog  # noqa: E402

fails = []
NOW = [1_791_500_000.0]
clock.now = lambda: NOW[0]      # core/clock.py: the one place the time is read, so a test can move it


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


def refused_hour(hours_ago, sent):
    """An hour `hours_ago` back that sent `sent` Steam requests, the last refused."""
    NOW[0] = 1_791_500_000.0 - hours_ago * 3600
    for i in range(sent):
        rlog.record('steam', 'price', 429 if i == sent - 1 else 200)
    NOW[0] = 1_791_500_000.0


db.init()
print('a near-empty refused hour')
refused_hour(5, 1)
b = budget.status('steam')
chk('a refused hour that sent 1 request does not lower the budget', b['budget'] == 150, b['automatic'])

print('a busy refused hour')
refused_hour(3, 40)
b = budget.status('steam')
chk('a refused hour that sent 40 requests still teaches it (80% = 32)', b['budget'] == 32, b['automatic'])

print()
shutil.rmtree(TMP, ignore_errors=True)
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
