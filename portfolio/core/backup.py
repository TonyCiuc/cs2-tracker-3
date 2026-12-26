"""core/backup.py -- automatic backups of the database (v1.1, owner
2026-10-01: "keep only 5"; every 2 weeks since 22 Oct 2026).

  * SQLite's online backup API (sqlite3.Connection.backup), so the copy is
    consistent while the app is running and writing.
  * Into data/backups/. Only the database is copied: never secrets/ (the
    Steam sign-ins live there as separate files and are not in the DB).
  * Rotation (owner, 22 Oct 2026: a copy every 2 weeks, keep the newest 6,
    about 3 months) keeps the KEEP_COPIES newest copies, by the UTC stamp in
    the name, made by the job or by "Back up now" alike, and deletes the
    rest, but only files in that folder whose name matches PATTERN (the
    app's own backups). Anything else in the folder is left alone.
  * job() runs hourly from the scheduler; it backs up once a database's
    newest copy is EVERY_DAYS UTC days old (or it has none), so "Back up now"
    moves the next automatic copy to 2 weeks after it.
  * Phase D (2026-10-13, the SD card): each checked copy is gzipped
    (<prefix><stamp>.sqlite3.gz, 4.6-5.2x smaller on the Pi's data); older
    uncompressed .sqlite3 copies rotate with them by date. A copy needs free
    space (the database x 1.2 + 1 GB, for the uncompressed copy it gzips) or
    nothing is written. A failure leaves no .part file, is saved for
    Settings -> Backups and Home, and the daily job does not retry it until
    the next day ("Back up now" does at once).
Restore: stop the app, unpack the copy over its database
(gunzip -c <copy> > data/portfolio.db; README).
"""
import calendar
import datetime
import gzip
import json
import os
import re
import shutil
import sqlite3
import threading
import time

from core import clock, config, db, scheduler

EVERY_DAYS = 14                # the job's copy, this many UTC days after the newest one
KEEP_COPIES = 6
KEEP = f'the newest {KEEP_COPIES} copies'
PREFIX = 'portfolio-backup-'
PATTERN = re.compile(r'^portfolio-backup-\d{8}-\d{6}\.sqlite3(\.gz)?$')
_LAST_DAY = 'backup.last_day'
STALE_DAYS = EVERY_DAYS + 2    # Settings -> Backups turns red when the newest copy is older
STALE_S = STALE_DAYS * 86400
GB = 1024 ** 3
LOW_FREE = 5 * GB              # Phase D: Home and Settings warn below this much free space
# Phase 9: other databases backed up with this one, by the same job:
# [(label, source path, backups folder, name prefix)] (app/server.py adds
# cs2tracker.db through pf_bridge). Each folder is rotated on its own prefix.
EXTRA = []
_lock = threading.Lock()     # Back up now and the daily job never copy at once (each sweeps .part files)


def add_database(label, src, dest, prefix):
    """Back up `src` into `dest` as <prefix><stamp>.sqlite3 with this database."""
    EXTRA[:] = [e for e in EXTRA if e[0] != label] + [(label, src, dest, prefix)]


def _pattern(prefix):
    return PATTERN if prefix == PREFIX else re.compile('^' + re.escape(prefix) + r'\d{8}-\d{6}\.sqlite3(\.gz)?$')


class LowSpace(Exception):
    """Not enough free space for a copy. The message is safe to show."""


def folder():
    return os.path.join(config.data_dir(), 'backups')


def _day(t):
    return time.strftime('%Y-%m-%d', time.gmtime(t))


def check(path):
    """SQLite's quick_check of a backup: 'ok', or what it found."""
    try:
        c = sqlite3.connect(path)
        try:
            rows = [r[0] for r in c.execute('PRAGMA quick_check')]
        finally:
            c.close()
    except sqlite3.Error as e:
        return f'{type(e).__name__}: {e}'
    return 'ok' if rows == ['ok'] else '; '.join(rows[:5])


def _need(src):
    """Free space a copy of `src` needs: the database and its WAL x 1.2 (the
    uncompressed copy before it is gzipped) + 1 GB to spare."""
    size = sum(os.path.getsize(p) for p in (src, src + '-wal') if os.path.exists(p))
    return int(size * 1.2) + GB


def _sweep(dest, prefix):
    """Delete .part files a copy of this prefix left behind (a crash, a full card),
    and SQLite's own -journal / -wal files beside them."""
    for n in os.listdir(dest):
        if n.startswith(prefix) and (n.endswith('.part') or '.part-' in n):
            try:
                os.remove(os.path.join(dest, n))
            except OSError:
                pass


def _save(key, value):
    """A setting that must not turn a failed backup into a crash (the card may be full)."""
    try:
        db.set_setting(key, value)
    except Exception as e:
        print(f'[BACKUP] could not save {key}: {type(e).__name__}: {e}', flush=True)


def make(src_path=None, dest=None, prefix=PREFIX):
    """Back up now (this database, or `src_path` into `dest`), check the copy,
    gzip it, then rotate. Never raises: a failure is returned and saved.
    -> {ok, name, size, check}"""
    with _lock:
        return _make(src_path, dest, prefix)


def _make(src_path, dest, prefix):
    dest = dest or folder()
    now = clock.now()
    name = f"{prefix}{time.strftime('%Y%m%d-%H%M%S', time.gmtime(now))}.sqlite3.gz"
    path = os.path.join(dest, name)
    tmp, gz_tmp = path[:-3] + '.part', path + '.part'
    try:
        os.makedirs(dest, exist_ok=True)
        _sweep(dest, prefix)
        free, need = shutil.disk_usage(dest).free, _need(src_path or config.db_path())
        if free < need:
            raise LowSpace(f'Not enough free space on the SD card: {free / GB:.1f} GB free, '
                           f'a copy needs {need / GB:.1f} GB')
        src = db.connect() if src_path is None else sqlite3.connect(src_path, timeout=10)
        try:
            dst = sqlite3.connect(tmp)
            try:
                src.backup(dst)
                # the copy carries the WAL flag; a plain journal leaves no -wal/-shm
                # files beside it when it is opened (the app sets WAL again on restore)
                dst.execute('PRAGMA journal_mode=DELETE')
            finally:
                dst.close()
        finally:
            src.close()
        result = check(tmp)
        with open(tmp, 'rb') as f, gzip.open(gz_tmp, 'wb', compresslevel=6) as g:
            shutil.copyfileobj(f, g, 1 << 20)
        os.replace(gz_tmp, path)
        os.remove(tmp)
    except Exception as e:
        for p in (tmp, gz_tmp):
            if os.path.exists(p):
                os.remove(p)
        msg = str(e) if isinstance(e, LowSpace) else f'{type(e).__name__}: {e}'
        _save(_error_key(prefix), json.dumps({'at': now, 'error': msg}))
        return {'ok': False, 'name': None, 'size': 0, 'check': msg}
    _save(_check_key(prefix), json.dumps({'name': name, 'check': result}))
    _save(_error_key(prefix), '')
    if src_path is None:
        _save(_LAST_DAY, _day(now))
    rotate(dest, prefix)
    return {'ok': result == 'ok', 'name': name, 'size': os.path.getsize(path), 'check': result}


def make_all():
    """This database, then every EXTRA one. A failure of one never stops the
    others. -> {ok, name (this one's), databases: [{label, ok, name, size, check}]}"""
    try:
        out = [{'label': 'Portfolio', **make()}]
    except Exception as e:                       # make() returns its failures; this is the unforeseen
        out = [{'label': 'Portfolio', 'ok': False, 'name': None, 'check': f'{type(e).__name__}: {e}'}]
    for label, src, dest, prefix in EXTRA:
        try:
            out.append({'label': label, **make(src, dest, prefix)})
        except Exception as e:                   # e.g. the disk is full: say so, keep going
            out.append({'label': label, 'ok': False, 'check': f'{type(e).__name__}: {e}'})
    return {'ok': all(d['ok'] for d in out), 'name': out[0]['name'], 'databases': out}


def _kept(names):
    """The backups rotation keeps: the KEEP_COPIES newest, by the UTC stamp in the name."""
    return set(sorted(names, key=_stamp)[-KEEP_COPIES:])


def _stamp(name):
    return re.search(r'(\d{8}-\d{6})', name).group(1)


def rotate(dest=None, prefix=PREFIX):
    """Delete the backups _kept() does not keep. Only names with that prefix
    and the backup pattern; anything else in the folder is left alone."""
    dest, pat = dest or folder(), _pattern(prefix)
    mine = sorted(n for n in os.listdir(dest) if pat.match(n))
    kept = _kept(mine)
    gone = [n for n in mine if n not in kept]
    for n in gone:
        os.remove(os.path.join(dest, n))
    return gone


def _check_key(prefix):
    return f'backup.check.{prefix}'


def _error_key(prefix):
    return f'backup.error.{prefix}'


def _error(prefix):
    """The last copy's failure, until a copy succeeds: its message, or None."""
    try:
        return json.loads(db.get_setting(_error_key(prefix)) or '{}').get('error') or None
    except ValueError:
        return None


def disk(path=None):
    """Phase D: the data folder's card. -> {free, total, low} (bytes; low: under 5 GB free)"""
    u = shutil.disk_usage(path or config.data_dir())
    return {'free': u.free, 'total': u.total, 'low': u.free < LOW_FREE}


def _made_at(name):
    """When a backup was made: the UTC stamp in its name."""
    return calendar.timegm(time.strptime(_stamp(name), '%Y%m%d-%H%M%S'))


def _newest_at(dest, prefix):
    """When the newest copy in `dest` was made, or None."""
    pat = _pattern(prefix)
    names = [n for n in os.listdir(dest) if pat.match(n)] if os.path.isdir(dest) else []
    return _made_at(max(names, key=_stamp)) if names else None


def next_at(now=None):
    """When the job makes its next copy: the start of the UTC day EVERY_DAYS
    after the oldest of the databases' newest copies (it runs in the first
    hour after), or now when one has no copy."""
    now = clock.now() if now is None else now
    newest = [_newest_at(dest, prefix) for dest, prefix in [(folder(), PREFIX)] + [(d, p) for _, _, d, p in EXTRA]]
    if None in newest:
        return now
    day = datetime.datetime.fromtimestamp(min(newest), datetime.timezone.utc).date()
    return calendar.timegm((day + datetime.timedelta(days=EVERY_DAYS)).timetuple())


def sets(now=None):
    """Settings -> Backups, one line per database: [{label, folder, count,
    newest: {name, size, at} | None, check (the newest copy's, when known),
    stale (no copy, or the newest is over STALE_S old), error (the last
    copy's failure, until one succeeds)}]."""
    now = clock.now() if now is None else now
    out = []
    for label, dest, prefix in [('Portfolio', folder(), PREFIX)] + [(l, d, p) for l, _, d, p in EXTRA]:
        pat = _pattern(prefix)
        names = sorted((n for n in os.listdir(dest) if pat.match(n)), key=_stamp) if os.path.isdir(dest) else []
        newest = None
        if names:
            newest = {'name': names[-1], 'size': os.path.getsize(os.path.join(dest, names[-1])),
                      'at': _made_at(names[-1])}
        try:
            saved = json.loads(db.get_setting(_check_key(prefix)) or '{}')
        except ValueError:
            saved = {}
        out.append({'label': label, 'folder': dest, 'count': len(names), 'newest': newest,
                    'check': saved.get('check') if newest and saved.get('name') == newest['name'] else None,
                    'stale': newest is None or now - newest['at'] > STALE_S, 'error': _error(prefix)})
    return out


def listing():
    """The app's backups, newest first: [{name, size, at}]."""
    if not os.path.isdir(folder()):
        return []
    out = []
    for n in sorted((n for n in os.listdir(folder()) if PATTERN.match(n)), reverse=True):
        st = os.stat(os.path.join(folder(), n))
        out.append({'name': n, 'size': st.st_size, 'at': int(st.st_mtime)})
    return out


# 1 Nov 2026 (owner: "an option ... I can delete or download the backups"): Settings ->
# Backups lists every file in each database's backups folder, each with Download and
# Delete. Only a file listed there, by its bare name; SQLite's -wal / -shm / -journal
# files go with the copy beside them. The newest automatic copy of each database
# can't be deleted, so there is always one to go back to.
_SIDE = ('-wal', '-shm', '-journal')


def _folders():
    """[(id, label, folder, prefix)]: the Portfolio's, then each EXTRA database's."""
    return [(prefix.rstrip('-'), label, dest, prefix)
            for label, dest, prefix in [('Portfolio', folder(), PREFIX)] + [(l, d, p) for l, _, d, p in EXTRA]]


def files():
    """Every file in each backups folder, newest first: [{set, label, folder, size,
    files: [{name, size, at, auto, newest, with}]}]. auto: one of the app's own copies
    (rotated by date); newest: the newest of those (it can't be deleted); with: its
    SQLite side files, counted in its size and deleted with it."""
    fs = _folders()
    out = []
    for sid, label, dest, prefix in fs:
        pat = _pattern(prefix)
        others = [_pattern(p) for _, _, d, p in fs if p != prefix and d == dest]   # a folder two databases share
        names = set()
        if os.path.isdir(dest):
            for n in os.listdir(dest):
                p = os.path.join(dest, n)
                if (os.path.isfile(p) and not os.path.islink(p) and not (n.endswith('.part') or '.part-' in n)
                        and not any(o.match(n) for o in others)):
                    names.add(n)
        rows = {}
        for n in sorted(names):
            main = next((n[:-len(s)] for s in _SIDE if n.endswith(s) and n[:-len(s)] in names), None)
            if main:
                continue
            st = os.stat(os.path.join(dest, n))
            auto = bool(pat.match(n))
            rows[n] = {'name': n, 'size': st.st_size, 'at': _made_at(n) if auto else int(st.st_mtime),
                       'auto': auto, 'newest': False, 'with': []}
        for n in sorted(names - set(rows)):
            m = rows[next(n[:-len(s)] for s in _SIDE if n.endswith(s))]
            m['with'].append(n)
            m['size'] += os.path.getsize(os.path.join(dest, n))
        autos = [n for n, r in rows.items() if r['auto']]
        if autos:
            rows[max(autos, key=_stamp)]['newest'] = True
        got = sorted(rows.values(), key=lambda r: (-r['at'], r['name']))
        out.append({'set': sid, 'label': label, 'folder': dest, 'size': sum(r['size'] for r in got), 'files': got})
    return out


def find(set_id, name):
    """One listed file: (its folder, its row), or (None, None)."""
    s = next((x for x in files() if x['set'] == set_id), None)
    f = s and next((x for x in s['files'] if x['name'] == name), None)
    return (s['folder'], f) if f else (None, None)


def delete(set_id, name):
    """Delete one listed file (and its side files). -> {ok, freed} or {ok: False, error}"""
    with _lock:                      # never while a copy is being made or rotated
        dest, f = find(set_id, name)
        if not f:
            return {'ok': False, 'error': 'That backup is not there any more.'}
        if f['newest']:
            return {'ok': False, 'error': 'The newest copy stays, so there is always one to go back to.'}
        for n in [f['name']] + f['with']:
            try:
                os.remove(os.path.join(dest, n))
            except FileNotFoundError:
                pass
    return {'ok': True, 'freed': f['size']}


def job():
    """Hourly; copies once next_at() has come. Phase D: the day counts as tried
    whatever the result, so a failed (large) copy is not rewritten every hour,
    only once a day until one succeeds; Home and Settings say so."""
    now = clock.now()
    today = _day(now)
    if now < next_at(now):
        return {'ok': True, 'skipped': f'next copy on {_day(next_at(now))}'}
    if db.get_setting(_LAST_DAY) == today:
        return {'ok': True, 'skipped': 'already backed up today'}
    r = make_all()
    _save(_LAST_DAY, today)
    return r


scheduler.register('db.backup', 3600, job)
