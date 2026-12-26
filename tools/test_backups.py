#!/usr/bin/env python3
"""Backups every 2 weeks, the newest 6 kept (portfolio/core/backup.py; owner,
22 Oct 2026: they were daily, 7 daily + 4 weekly + 12 monthly kept).

This fills a throwaway backups folder with one copy a day from 1 Sep 2025 to
9 Oct 2026 (the daily copies a Pi has when it updates), plus files that are
not the app's backups, and checks rotation keeps the 6 newest: 4..9 Oct 2026.
The job copies once the newest copy is 14 UTC days old, in the first hour of
that day; "Back up now" moves the next one to 14 days after it; a copy is
late (red) after 16 days.

Phase D (2026-10-13, the SD card): copies are gzipped (.sqlite3.gz) and the
old uncompressed ones rotate with them by date; a copy needs free space
(the database x 1.2 + 1 GB) or nothing is written; a failure leaves no
.part file, shows in Settings -> Backups, and the daily job waits for the
next day rather than retry a large copy every hour.

    python -X utf8 tools/test_backups.py
"""
import atexit
import collections
import datetime
import gzip
import os
import shutil
import sqlite3
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='backups-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ['TRACK2P_DATA'] = TMP
os.environ['CS2T_SECRETS_DIR'] = os.path.join(TMP, 'secrets')
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import backup, clock, db  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
os.makedirs(backup.folder(), exist_ok=True)
day = datetime.date(2025, 9, 1)
while day <= datetime.date(2026, 10, 9):     # uncompressed until 30 Sep 2026, gzipped from 1 Oct
    ext = '.sqlite3.gz' if day >= datetime.date(2026, 10, 1) else '.sqlite3'
    open(os.path.join(backup.folder(), f'portfolio-backup-{day:%Y%m%d}-001500{ext}'), 'w').close()
    day += datetime.timedelta(days=1)
OTHERS = ['portfolio-before-workbook-20261009-085057.sqlite3', 'portfolio-before-workbook-20261009-085057.sqlite3.gz',
          'notes.txt']
for n in OTHERS:
    open(os.path.join(backup.folder(), n), 'w').close()

print('rotation')
backup.rotate()
kept = sorted(n[len('portfolio-backup-'):len('portfolio-backup-') + 8] for n in os.listdir(backup.folder())
              if n.startswith('portfolio-backup-'))
EXPECTED = ['20261004', '20261005', '20261006', '20261007', '20261008', '20261009']
chk('the 6 newest copies kept, the daily ones before them deleted',
    kept == EXPECTED, {'missing': sorted(set(EXPECTED) - set(kept)), 'extra': sorted(set(kept) - set(EXPECTED))})
for n in ('portfolio-backup-20260930-001500.sqlite3', 'portfolio-backup-20261009-001500.sqlite3.gz'):
    open(os.path.join(backup.folder(), n), 'w').close()
backup.rotate()
chk('by the time in the name, gzipped and older uncompressed ones alike',
    not os.path.exists(os.path.join(backup.folder(), 'portfolio-backup-20260930-001500.sqlite3'))
    and os.path.exists(os.path.join(backup.folder(), 'portfolio-backup-20261009-001500.sqlite3.gz')))
chk('files that are not the app\'s backups are left alone',
    all(os.path.exists(os.path.join(backup.folder(), n)) for n in OTHERS))



def unpacked(path):
    """gunzip a copy into a throwaway file, as a restore would. -> its path"""
    out = os.path.join(TMP, 'unpacked-' + os.path.basename(path)[:-3])
    with gzip.open(path, 'rb') as g, open(out, 'wb') as f:
        shutil.copyfileobj(g, f)
    return out


print('a backup is gzipped and checked')
db.set_setting('test.marker', 'kept in the copy')
r = backup.make()
copy = os.path.join(backup.folder(), r['name'] or 'none')
chk('make() writes a gzipped copy', (r['name'] or '').endswith('.sqlite3.gz') and os.path.exists(copy), r)
marker = None
if os.path.exists(copy) and copy.endswith('.gz'):
    c = sqlite3.connect(unpacked(copy))
    marker = c.execute("SELECT value FROM app_settings WHERE key='test.marker'").fetchone()
    qc = c.execute('PRAGMA quick_check').fetchone()
    c.close()
    chk('it unpacks to a database that passes quick_check', qc == ('ok',), qc)
chk('with the data in it', marker == ('kept in the copy',), marker)
chk('and make() says the copy passed SQLite\'s quick_check', r.get('check') == 'ok', r)
chk('no -wal, -shm or .part files are left beside the copies',
    not [n for n in os.listdir(backup.folder()) if n.endswith(('-wal', '-shm', '.part'))], os.listdir(backup.folder())[-4:])

print('the market database is backed up with it')
TRACKER = os.path.join(TMP, 'cs2tracker.db')
t = sqlite3.connect(TRACKER)
t.execute('CREATE TABLE price_history (market_hash TEXT, price REAL)')
t.execute("INSERT INTO price_history VALUES ('Kilowatt Case', 0.61)")
t.commit()
t.close()
TRACKER_BACKUPS = os.path.join(TMP, 'tracker-backups')
backup.add_database('Market data', TRACKER, TRACKER_BACKUPS, 'cs2tracker-backup-')
tomorrow = clock.now() + 86400
clock.now = lambda: tomorrow          # core/clock.py: the one place the time is read
before = sorted(os.listdir(backup.folder()))
r = backup.job()
copies = sorted(os.listdir(TRACKER_BACKUPS)) if os.path.isdir(TRACKER_BACKUPS) else []
chk('the job makes a gzipped copy of cs2tracker.db in its own folder at once (it has none yet)',
    len(copies) == 1 and copies[0].startswith('cs2tracker-backup-') and copies[0].endswith('.sqlite3.gz'), copies)
if copies and copies[0].endswith('.gz'):
    c = sqlite3.connect(unpacked(os.path.join(TRACKER_BACKUPS, copies[0])))
    chk('with the market data in it', c.execute('SELECT price FROM price_history').fetchone() == (0.61,))
    c.close()
chk('both copies were checked', [d.get('check') for d in r.get('databases', [])] == ['ok', 'ok'], r)
chk('and the Portfolio\'s own copy was made too (the oldest of the 6 goes)',
    r.get('name') in os.listdir(backup.folder()) and r['name'] not in before
    and 'portfolio-backup-20261005-001500.sqlite3.gz' not in os.listdir(backup.folder()), r.get('name'))

print('what Settings -> Backups shows')
sets = {x['label']: x for x in backup.sets()}
chk('one line per database, each with its newest copy and its check',
    set(sets) == {'Portfolio', 'Market data'}
    and sets['Portfolio']['newest']['name'] == r['name'] and sets['Portfolio']['check'] == 'ok'
    and sets['Market data']['newest']['name'] == copies[0] and sets['Market data']['check'] == 'ok', sets)
chk('neither is stale on the day it was made, and neither has an error',
    not sets['Portfolio']['stale'] and not sets['Market data']['stale']
    and sets['Portfolio'].get('error') is None and sets['Market data'].get('error') is None, sets)

print('every 2 weeks')
DAY = 86400
start = (tomorrow // DAY) * DAY       # 00:00 UTC on the day of the last copies
r = backup.job()
chk('the job waits: the next copy is 14 days after the newest',
    r.get('skipped') == f'next copy on {backup._day(start + 14 * DAY)}' and backup.next_at() == start + 14 * DAY,
    (r, backup.next_at() - start))
for days, due in ((3, False), (13.99, False), (14.02, True)):
    clock.now = lambda: start + days * DAY
    r = backup.job()
    chk(f'{days} days later: {"a copy (in the first hour of the day)" if due else "no copy"}',
        bool(r.get('databases')) == due and (not due or r['ok']), r)
made = start + 14.02 * DAY
chk('and none again that day', backup.job().get('skipped', '').startswith('next copy on'))
clock.now = lambda: made + 3 * DAY
r = backup.make_all()                 # "Back up now"
chk('Back up now makes one at any time, and the next automatic one is 14 days after it',
    r['ok'] and backup.next_at() == start + 17 * DAY + 14 * DAY, (r, (backup.next_at() - start) / DAY))
copies = sorted(n for n in os.listdir(backup.folder()) if backup.PATTERN.match(n))
chk('still the 6 newest kept', len(copies) == 6 and r['name'] == copies[-1], copies)
later = made + 3 * DAY + 15 * DAY
clock.now = lambda: later             # 15 days without a backup: one is due, not yet late
chk('15 days later neither is late yet', not any(x['stale'] for x in backup.sets()), backup.sets())
later += 2 * DAY
clock.now = lambda: later             # the job could not copy (e.g. the Pi was off)
chk('over 16 days old both are late (red)',
    all(x['stale'] for x in backup.sets()), [(x['label'], x['stale']) for x in backup.sets()])

print('not enough free space')
GB = 1024 ** 3
Usage = collections.namedtuple('Usage', 'total used free')
real_usage = backup.shutil.disk_usage
backup.shutil.disk_usage = lambda p: Usage(32 * GB, 31.5 * GB, int(0.5 * GB))
before = {f: sorted(os.listdir(f)) for f in (backup.folder(), TRACKER_BACKUPS)}
r = backup.job()
after = {f: sorted(os.listdir(f)) for f in before}
chk('the job writes nothing, and leaves no .part file', after == before,
    {f: sorted(set(after[f]) ^ set(before[f])) for f in before})
chk('both databases say why', [(d.get('ok'), 'Not enough free space on the SD card' in (d.get('check') or ''))
                               for d in r.get('databases', [])] == [(False, True), (False, True)], r)
msg = next((d['check'] for d in r.get('databases', [])), '')
chk('in GB: what is free, and what a copy needs', '0.5 GB free' in msg and 'a copy needs 1.' in msg, msg)
sets = {x['label']: x for x in backup.sets()}
chk('Settings -> Backups shows the error on both lines',
    all('Not enough free space' in (sets[k].get('error') or '') for k in ('Portfolio', 'Market data')), sets)
chk('the day counts as tried: the job waits for tomorrow rather than retry every hour',
    backup.job().get('skipped') == 'already backed up today')
later += DAY
clock.now = lambda: later
chk('and tries again the next day, not 2 weeks later', bool(backup.job().get('databases')))
d = backup.disk()
chk('disk() gives free and total space, and says it is low under 5 GB',
    d == {'free': int(0.5 * GB), 'total': 32 * GB, 'low': True}, d)
backup.shutil.disk_usage = lambda p: Usage(32 * GB, 20 * GB, 12 * GB)
chk('12 GB free is not low', backup.disk()['low'] is False, backup.disk())
r = backup.make_all()                 # "Back up now" tries again at once
sets = {x['label']: x for x in backup.sets()}
chk('Back up now retries at once, and a success clears the error',
    r.get('ok') and all(sets[k].get('error') is None for k in sets), (r, sets))
backup.shutil.disk_usage = real_usage

print('leftovers and failures')
for f, n in ((backup.folder(), 'portfolio-backup-20261011-001500.sqlite3.part'),
             (backup.folder(), 'portfolio-backup-20261011-001500.sqlite3.gz.part'),
             (backup.folder(), 'portfolio-backup-20261011-001500.sqlite3.part-journal'),
             (TRACKER_BACKUPS, 'cs2tracker-backup-20261011-001500.sqlite3.part')):
    open(os.path.join(f, n), 'w').close()
backup.make()
left = [n for n in os.listdir(backup.folder()) if '.part' in n]
chk("a copy sweeps its own database's stale .part files", left == [], left)
chk("and leaves the other database's alone (its own copy sweeps those)",
    os.path.exists(os.path.join(TRACKER_BACKUPS, 'cs2tracker-backup-20261011-001500.sqlite3.part')))
real_make = backup.make


def portfolio_breaks(src_path=None, dest=None, prefix=backup.PREFIX):
    if src_path is None:
        raise OSError('disk I/O error')
    return real_make(src_path, dest, prefix)


backup.make = portfolio_breaks
later += 86400
r = backup.make_all()
backup.make = real_make
chk("a failure of the Portfolio's copy doesn't stop the market data's",
    [(d['label'], d['ok']) for d in r['databases']] == [('Portfolio', False), ('Market data', True)]
    and 'disk I/O error' in r['databases'][0].get('check', ''), r)

print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
