#!/usr/bin/env python3
"""Settings -> Backups & checks, 1 Nov 2026. owner: "So far there are 803 backups,
which are far to many ... I wish to have an option ... I can delete or download
the backups". The 803 (872 by then) beside "Backups & checks" was the open data
checks, 742 of one kind, so he chose "Dismiss all" for each group too.
portfolio/core/backup.py and portfolio/flags.py, throwaway folders and database,
no network:
  * every file in each database's backups folder is listed, newest first, the
    app's own copies marked; SQLite's -wal / -shm beside a copy go with it; a
    copy being made (.part) is not listed;
  * Download sends the file as it is, from disk a megabyte at a time (a 1 GB
    database never sits in memory), with its name; a name not listed: 404;
  * Delete removes one listed file and its side files; the newest scheduled
    copy of each database can't be; a name not listed or a path: refused;
    the pages don't work their figures out again after it;
  * Dismiss all: every open check of one kind, nothing else; one line for the
    batch, not a row each; Undo all opens that batch again, not the ones
    dismissed one by one.

    python -X utf8 tools/test_backup_files.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='backup-files-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))


def _no_net(req, *a, **k):
    raise OSError('network blocked in test_backup_files')


urllib.request.urlopen = _no_net
from core import backup, clock, db  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


NOW = [1793500000]
clock.now = lambda: NOW[0]
db.init()
import app as pfapp  # noqa: E402
from portfolio import flags  # noqa: E402

PF, MK = backup.folder(), os.path.join(TMP, 'tracker-backups')
backup.add_database('Market data (cs2tracker.db)', os.path.join(TMP, 'cs2tracker.db'), MK, 'cs2tracker-backup-')
os.makedirs(PF)
os.makedirs(MK)


def put(d, n, data):
    with open(os.path.join(d, n), 'wb') as f:
        f.write(data)


BIG = os.urandom(3 * (1 << 20) + 123)          # over three megabytes: more than one piece
NEWEST, OLDER, SNAP = ('portfolio-backup-20261022-004259.sqlite3.gz', 'portfolio-backup-20261016-000024.sqlite3.gz',
                       'portfolio-before-workbook-20261009-085057.sqlite3')
MK_NEWEST, MK_OLDER = 'cs2tracker-backup-20261022-004310.sqlite3.gz', 'cs2tracker-backup-20261008-001500.sqlite3.gz'
put(PF, NEWEST, BIG)
put(PF, OLDER, b'a' * 100)
put(PF, SNAP, b'b' * 1000)
put(PF, SNAP + '-wal', b'w' * 10)
put(PF, 'portfolio-backup-20261101-000000.sqlite3.gz.part', b'p')     # a copy being made
put(MK, MK_NEWEST, b'd' * 60)
put(MK, MK_OLDER, b'c' * 50)
os.utime(os.path.join(PF, SNAP), (1791536000, 1791536000))           # 9 Oct 2026


def get(path):
    st, h, body = pfapp.dispatch('GET', path, b'', {})
    return st, h, body


def post(path, body):
    st, h, b = pfapp.dispatch('POST', path, json.dumps(body).encode(), {'Content-Type': 'application/json'})
    return st, json.loads(b)


print('every file listed')
fs = {s['set']: s for s in backup.files()}
chk('one list per database', list(fs) == ['portfolio-backup', 'cs2tracker-backup']
    and [s['label'] for s in fs.values()] == ['Portfolio', 'Market data (cs2tracker.db)'], list(fs))
names = [f['name'] for f in fs['portfolio-backup']['files']]
chk('newest first, a copy made another way too; one being made is not', names == [NEWEST, OLDER, SNAP], names)
snap = fs['portfolio-backup']['files'][2]
chk("... SQLite's side file goes with its copy (size counted, not listed alone)",
    snap['with'] == [SNAP + '-wal'] and snap['size'] == 1010 and not snap['auto'], snap)
chk('the newest scheduled copy of each database marked', [f['name'] for s in fs.values() for f in s['files'] if f['newest']]
    == [NEWEST, MK_NEWEST])
chk("each folder's total", fs['portfolio-backup']['size'] == len(BIG) + 100 + 1010 and fs['cs2tracker-backup']['size'] == 110)
st, h, body = get('/api/backups')
chk('/api/backups carries them', st == 200 and [s['set'] for s in json.loads(body)['data']['files']]
    == ['portfolio-backup', 'cs2tracker-backup'])

print('download')
st, h, body = get('/api/backups/download?' + urllib.parse.urlencode({'set': 'portfolio-backup', 'name': NEWEST}))


class Out:
    def __init__(self):
        self.parts = []

    def write(self, b):
        self.parts.append(bytes(b))


out = Out()
pfapp.write_body(out, body)
chk('the file as it is, saved under its name', st == 200 and b''.join(out.parts) == BIG and len(body) == len(BIG)
    and h['Content-Disposition'] == f'attachment; filename="{NEWEST}"', (st, h))
chk('... sent from disk a megabyte at a time, never all in memory', isinstance(body, pfapp.FileBody)
    and max(len(x) for x in out.parts) <= 1 << 20 and len(out.parts) == 4, [len(x) for x in out.parts])
bad = [get('/api/backups/download?' + urllib.parse.urlencode(q))[0] for q in (
    {'set': 'portfolio-backup', 'name': '../portfolio.db'}, {'set': 'portfolio-backup', 'name': 'portfolio.db'},
    {'set': 'portfolio-backup', 'name': 'portfolio-backup-20261101-000000.sqlite3.gz.part'},
    {'set': 'portfolio-backup', 'name': MK_OLDER}, {'set': 'nope', 'name': NEWEST}, {})]
chk("a path, a file not listed, one being made, another database's, no set: 404", bad == [404] * 6, bad)

print('delete')
hooks = []
pfapp._WRITE_HOOKS.append(lambda: hooks.append(1))
st, j = post('/api/backups/delete', {'set': 'portfolio-backup', 'name': SNAP})
chk('one listed file deleted, its side file with it, the space freed said', st == 200 and j['data']['freed'] == 1010
    and not [n for n in os.listdir(PF) if n.startswith('portfolio-before')], (st, j, os.listdir(PF)))
chk("... the pages don't work their figures out again for it", not hooks)
st, j = post('/api/backups/delete', {'set': 'portfolio-backup', 'name': NEWEST})
chk('the newest scheduled copy stays', st == 409 and 'newest copy stays' in j['error'] and os.path.exists(os.path.join(PF, NEWEST)), j)
before = sorted(os.listdir(PF)) + sorted(os.listdir(MK))
res = [post('/api/backups/delete', b)[0] for b in ({'set': 'portfolio-backup', 'name': '../portfolio.db'},
                                                   {'set': 'portfolio-backup', 'name': MK_OLDER}, {'set': 'nope', 'name': OLDER}, {})]
chk('a path, another database\'s file, an unknown folder, nothing: refused, nothing gone',
    res == [409] * 4 and sorted(os.listdir(PF)) + sorted(os.listdir(MK)) == before, res)
st, j = post('/api/backups/delete', {'set': 'cs2tracker-backup', 'name': MK_OLDER})
chk("the market database's older copy", st == 200 and os.listdir(MK) == [MK_NEWEST], os.listdir(MK))
st, j = post('/api/backups/delete', {'set': 'cs2tracker-backup', 'name': MK_OLDER})
chk('... asked again: already gone', st == 409 and 'not there' in j['error'], j)

print('Dismiss all')
flags.scanned = lambda *a, **k: None        # these checks are put in by hand, not worked out from data
c = db.connect()
with c:
    ins = ('INSERT INTO flags (kind, subject, name, reason, detail, status, created_at, updated_at, resolved_at) '
           "VALUES (?, ?, 'Revolution Case', 'x', '{}', ?, 1, 1, ?)")
    for i in range(5):
        c.execute(ins, ('unboxing_part', f'u{i}', 'open', None))
    for i in range(3):
        c.execute(ins, ('unmatched_event', f'e{i}', 'open', None))
    c.execute(ins, ('unboxing_part', 'u-old', 'dismissed', NOW[0] - 1000))   # dismissed one by one before
c.close()
NOW[0] += 60
st, j = post('/api/flags/dismiss_all', {'kind': 'unboxing_part'})
chk('every open check of that kind dismissed', st == 200 and j['data']['dismissed'] == 5, j)
v = flags.view()
open_by = {k['kind']: k['open'] for k in v['kinds']}
chk('the other kinds stay open', v['counts']['open'] == 3 and open_by['unmatched_event'] == 3 and open_by['unboxing_part'] == 0,
    v['counts'])
chk('one line for the batch, not a row each', v['batches'] == [{'kind': 'unboxing_part', 'title': 'Unboxings with a part not costed',
                                                               'n': 5, 'at': NOW[0]}] and sum(r['batch'] for r in v['flags']) == 5, v['batches'])
chk('... the one dismissed before is still a row of its own',
    [r['subject'] for r in v['flags'] if r['status'] == 'dismissed' and not r['batch']] == ['u-old'])
st, j = post('/api/flags/dismiss_all', {'kind': 'unboxing_part'})
chk('again: nothing of that kind is open', st == 400 and 'Nothing' in j['error'], (st, j))
st, j = post('/api/flags/dismiss_all', {'kind': 'nope'})
chk('a kind not known: refused', st == 409, (st, j))

print('Undo all')
NOW[0] += 60
st, j = post('/api/flags/undo_all', {'kind': 'unboxing_part'})
v = flags.view()
chk('that batch open again', st == 200 and j['data']['opened'] == 5 and v['counts']['open'] == 8, (j, v['counts']))
chk('the one dismissed one by one stays dismissed', [r['subject'] for r in v['flags'] if r['status'] == 'dismissed'] == ['u-old'])
chk('no batch line left', v['batches'] == [])
st, j = post('/api/flags/undo_all', {'kind': 'unboxing_part'})
chk('Undo all again: nothing to undo', st == 400 and 'Nothing' in j['error'], (st, j))

print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
