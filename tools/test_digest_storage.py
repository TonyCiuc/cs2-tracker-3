#!/usr/bin/env python3
"""Home warns when the SD card is nearly full or a backup failed (Phase D,
2026-10-13).

pf_bridge.storage() reads the card's free space and the backups'
state (portfolio/core/backup.py); the Home digest's health section carries
it, and either problem takes the headline. Nothing new shows while all is
well. Throwaway databases, faked free space, no network.

    python -X utf8 tools/test_digest_storage.py
"""
import atexit
import collections
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _no_net(req, *a, **k):
    raise OSError('network blocked in test_digest_storage')


urllib.request.urlopen = _no_net
TMP = tempfile.mkdtemp(prefix='digest-storage-')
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
chk('without the Portfolio, storage() says nothing', server.pf_bridge.storage() is None)
server.pf_bridge.load()
server.wire_portfolio()
from core import backup, db  # noqa: E402  (the Portfolio's, loaded above)

GB = 1024 ** 3
Usage = collections.namedtuple('Usage', 'total used free')


def card(free_gb):
    backup.shutil.disk_usage = lambda p: Usage(int(116.6 * GB), int((116.6 - free_gb) * GB), int(free_gb * GB))


def digest():
    d = server.daily_digest()
    return d['headline'], d['sections'].get('health') or {}


print('all well')
card(97.0)
s = server.pf_bridge.storage()
chk('storage(): free and total space in GB, not low, no backup problem',
    s == {'diskFreeGb': 97.0, 'diskTotalGb': 116.6, 'diskLow': False, 'backupProblem': None}, s)
head, health = digest()
chk('Home: the health section says so', health.get('diskLow') is False and health.get('backupProblem') is None
    and health.get('diskFreeGb') == 97.0, health)
chk('and the headline is not about storage', 'SD card' not in head and 'backup' not in head.lower(), head)
chk('no copy yet (a new install, the first hour) is not a problem', s['backupProblem'] is None)

print('the card nearly full')
card(3.2)
head, health = digest()
chk('the headline says so, with the free space', head == 'SD card nearly full: 3.2 GB free', head)
chk('and the health section', health.get('diskLow') is True and health.get('diskFreeGb') == 3.2, health)

print('a backup problem')
card(97.0)
r = backup.make_all()
chk('a good copy of each database: still no problem', r['ok'] and server.pf_bridge.storage()['backupProblem'] is None,
    r)
db.set_setting('backup.error.cs2tracker-backup-',
               json.dumps({'at': int(time.time()), 'error': 'Not enough free space on the SD card'}))
head, health = digest()
chk('a failed copy takes the headline', head == 'The last backup failed: see Portfolio → Settings → Backups', head)
chk('and shows in the health section', health.get('backupProblem') == head, health)
backup.make_all()
old = os.path.join(backup.folder(), 'portfolio-backup-20200101-001500.sqlite3.gz')
for n in os.listdir(backup.folder()):
    os.remove(os.path.join(backup.folder(), n))
open(old, 'w').close()
head, _ = digest()
chk('no copy for over 16 days (they are every 2 weeks) takes the headline',
    head == 'No backup for over 16 days: see Portfolio → Settings → Backups',
    head)
card(3.2)
head, _ = digest()
chk('a nearly full card comes first (it is why backups stop)', head == 'SD card nearly full: 3.2 GB free', head)

print('the page')
html = open(os.path.join(ROOT, 'web', 'vendor', 'ui-new.html'), encoding='utf-8').read()
foot = html[html.index('const healthBits = ['):html.index('].filter(Boolean);', html.index('const healthBits = ['))]
chk("Home's health line shows both, in red", 'h.diskLow' in foot and 'h.backupProblem' in foot
    and foot.count('class="neg"') >= 3, foot[-400:])

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
