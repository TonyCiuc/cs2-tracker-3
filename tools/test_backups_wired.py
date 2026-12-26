#!/usr/bin/env python3
"""The main server's start hands cs2tracker.db to the Portfolio's daily backup.

app/server.py wire_portfolio() (run at every start) registers the market
database with portfolio/core/backup.py, so "Back up now" and the daily job
copy it into a `backups` folder beside it (/opt/cs2tracker/backups on the
Pi, which the installer never touches). Throwaway databases, no network.

    python -X utf8 tools/test_backups_wired.py
"""
import atexit
import os
import shutil
import sys
import tempfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _no_net(req, *a, **k):
    raise OSError('network blocked in test_backups_wired')


urllib.request.urlopen = _no_net
TMP = tempfile.mkdtemp(prefix='backups-wired-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets'),
                   'CS2T_SPEED_DIR': TMP, 'TRACK2P_FAKE_STEAM': '1'})
sys.path.insert(0, os.path.join(ROOT, 'app'))
import server  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


server.DB_PATH = os.path.join(TMP, 'cs2tracker.db')
server.init_db()
server.pf_bridge.load()
server.wire_portfolio()
from core import backup  # noqa: E402  (the Portfolio's, loaded above)

r = backup.make_all()
beside = os.path.join(TMP, 'backups')
copies = sorted(os.listdir(beside)) if os.path.isdir(beside) else []
chk('Back up now copies cs2tracker.db into the backups folder beside it, gzipped (Phase D)',
    len(copies) == 1 and copies[0].startswith('cs2tracker-backup-') and copies[0].endswith('.sqlite3.gz'), copies)
chk('both databases report a passed check', [d.get('check') for d in r['databases']] == ['ok', 'ok'], r)

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
