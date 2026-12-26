#!/usr/bin/env python3
"""Build a FULL backup zip — code, archive, and the live database.

This is deliberately a SEPARATE artifact from the shareable zip.

  cs2tracker-merged.zip          code + pattern archive, no data at all.
  cs2tracker-backup-<date>.zip   everything, including holdings.  PRIVATE.
  cs2tracker-share-<date>.zip    --share: code + the recorded PRICE history,
                                 with third-party research and anything of
                                 yours stripped out.  Safe to send.

The database is private not because of personal data — the holdings tables are
empty — but because it contains other people's work in bulk:

  * csroi_containers — csroi.com's research. Their robots.txt signals
    `use=reference` and `ai-train=no`. Fine to consult, not ours to hand on.
  * skinport_history / _items / _sales — ~168k rows of Skinport market data.

Restore is a file copy: put cs2tracker.db back beside app/ and the app picks
up every recorded price, so a move between machines loses no history.

The copy is taken through SQLite's own backup API rather than by copying the
file. The app runs in WAL mode, so a plain copy taken while it is running can
land mid-transaction and produce a database that opens but is missing the most
recent writes.

Run:  python tools/make_backup.py
"""
import datetime
import os
import sqlite3
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'cs2tracker.db')
OUT_DIR = os.path.dirname(ROOT)

# Directories whose contents belong in a backup, mirroring the shareable zip.
# portfolio/ is the Portfolio app's code (merged 2026-10); its DATA lives in
# data/portfolio/ and is handled below.
INCLUDE_DIRS = ('app', 'web', 'tools', 'data', 'docs', 'portfolio', 'deploy')
# Never carried, in either artifact. Substring matches, because an exact-name
# list once let 4 MB of real database backups through into the shareable zip.
#   secret          the encrypted key store (data/secrets) and the Portfolio
#                   app's old secrets folder: API keys, Steam sign-ins
#   steam_auth      raw Steam sign-in replies the Portfolio app can capture
#   portfolio.db    copied raw it can land mid-write: a backup takes a proper
#                   snapshot instead (below), a shared copy never has one
EXCLUDE_SUBSTR = ('.env', 'secret', 'private', 'backups/', 'backups\\',
                  '__pycache__', '.pyc', '.git', 'node_modules', '.venv', '.pytest_cache',
                  '.db-wal', '.db-shm', 'skinport_sample', 'steam_auth', 'portfolio.db',
                  '.dpapi', 'request_speed.json')
# A shared copy carries nothing of the Portfolio app's data: holdings, costs,
# your Steam accounts and their history are yours (each person signs in with
# their own account).
SHARE_EXCLUDE_SUBSTR = ('data/portfolio/',)
PF_DB = os.path.join(ROOT, 'data', 'portfolio', 'portfolio.db')


def _excluded(rel, share=False):
    low = rel.replace('\\', '/').lower()
    rules = EXCLUDE_SUBSTR + (SHARE_EXCLUDE_SUBSTR if share else ())
    return any(x.replace('\\', '/') in low for x in rules)


def _leaks(names, share):
    """The post-build check, written separately from _excluded on purpose: a
    check built from the filter's own list cannot see the filter's blind spot."""
    bad = []
    for n in names:
        low = n.lower().replace('\\', '/')
        base = low.rsplit('/', 1)[-1]
        if (base == '.env' or base.startswith('.env.') or '/secrets/' in '/' + low
                or low.endswith('.dpapi') or 'steam_auth' in low or 'steam_sessions' in low
                or 'marketplace_keys' in low or 'steam_web_api_key' in low or 'env-before-keystore' in low
                or (share and low.startswith('data/portfolio/'))
                or (low.endswith(('.db', '.sqlite')) and low not in ('cs2tracker.db', 'data/portfolio/portfolio.db'))):
            bad.append(n)
    return bad


# ── what a SHARED copy must not carry ────────────────────────────────
# Emptied, not dropped: the app expects these tables to exist and refills
# them by itself. The recipient still gets every recorded price.
SHARE_CLEAR = (
    # somebody else's research. csroi.com signals use=reference / ai-train=no,
    # and the app re-syncs it in the background within a day anyway.
    'csroi_containers', 'csroi_meta',
    # your holdings, cost basis and valuations — never travels to anyone
    'assets', 'asset_float', 'asset_pattern', 'asset_pattern_audit',
    'asset_attachments', 'inv_snapshots', 'inv_price_cache', 'inv_app_sales',
    'valuation_snapshots', 'market_snapshots', 'price_snapshots',
    'csfloat_jobs', 'integrity_log',
    # cached API responses — can include a Steam inventory fetch
    'cache',
)
# app_meta holds settings AND your digest position and recent look-ups.
SHARE_KEEP_META = ('sp_seeded',)


def snapshot_db(dest, share=False, source=DB):
    """Consistent copy of a live WAL database, then compacted.

    A plain file copy of a WAL database taken while the app is running can land
    mid-transaction; SQLite's backup API is atomic with respect to writers.
    """
    src = sqlite3.connect(f'file:{source}?mode=ro', uri=True)
    dst = sqlite3.connect(dest)
    try:
        src.backup(dst)             # atomic w.r.t. concurrent writers
        if share:
            existing = {r[0] for r in dst.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            for t in SHARE_CLEAR:
                if t in existing:
                    dst.execute(f'DELETE FROM {t}')
            if 'app_meta' in existing:
                keep = ','.join('?' * len(SHARE_KEEP_META))
                dst.execute(f'DELETE FROM app_meta WHERE key NOT IN ({keep})',
                            SHARE_KEEP_META)
            dst.commit()
        dst.execute('VACUUM')       # drop free pages; the copy is ours to compact
        dst.commit()
        # The backup API copies the source's header, so the snapshot inherits
        # WAL mode and leaves .db-wal / .db-shm beside it. Switch it back so
        # the finished file is a single self-contained .db.
        dst.execute('PRAGMA journal_mode=DELETE')
        dst.commit()
    finally:
        src.close()
        dst.close()


def describe(path):
    """What actually survived, so the claim is checked rather than asserted."""
    con = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    out = {}
    for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
        try:
            out[t] = con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]
        except sqlite3.Error:
            out[t] = -1
    con.close()
    return out


def main():
    if not os.path.exists(DB):
        print(f'  no database at {DB} — nothing to back up')
        return 1
    share = '--share' in sys.argv
    stamp = datetime.datetime.now().strftime('%Y-%m-%d-%H%M')
    kind = 'share' if share else 'backup'
    out = os.path.join(OUT_DIR, f'cs2tracker-{kind}-{stamp}.zip')
    tmp = os.path.join(OUT_DIR, f'.dbsnapshot-{stamp}.db')

    print(f'  mode          : {"SHARE (safe to send)" if share else "BACKUP (private, everything)"}')
    print(f'  live database : {os.path.getsize(DB) / 1024 / 1024:.1f} MB')
    snapshot_db(tmp, share=share)
    print(f'  snapshot      : {os.path.getsize(tmp) / 1024 / 1024:.1f} MB after VACUUM')
    counts = describe(tmp)
    kept = {k: v for k, v in counts.items() if v > 0}
    print(f'  carries       : ' + ', '.join(f'{k} {v:,}' for k, v in sorted(
        kept.items(), key=lambda kv: -kv[1])[:6]))
    if share:
        bad = {t: counts.get(t, 0) for t in SHARE_CLEAR if counts.get(t, 0) > 0}
        if bad:
            os.remove(tmp)
            print(f'  ABORTED — share copy still holds: {bad}')
            return 1
        print(f'  stripped      : {len(SHARE_CLEAR)} tables emptied, app_meta reduced')

    files, skipped = [], 0
    for d in INCLUDE_DIRS:
        base = os.path.join(ROOT, d)
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [x for x in dirnames
                           if not _excluded(os.path.relpath(os.path.join(dirpath, x), ROOT) + '/', share)]
            for fn in filenames:
                full = os.path.join(dirpath, fn)
                rel = os.path.relpath(full, ROOT)
                if _excluded(rel, share):
                    skipped += 1
                    continue
                files.append((full, rel))
    for fn in ('README.md', 'requirements.txt', 'run.py', 'start.bat', 'config.py', 'install-pi.sh'):
        p = os.path.join(ROOT, fn)
        if os.path.exists(p) and not _excluded(fn, share):
            files.append((p, fn))
    # The Portfolio app's database: a proper snapshot in a PRIVATE backup only.
    pf_tmp = os.path.join(OUT_DIR, f'.pfsnapshot-{stamp}.db')
    pf_in = not share and os.path.exists(PF_DB)
    if pf_in:
        snapshot_db(pf_tmp, source=PF_DB)

    try:
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for full, rel in files:
                z.write(full, rel)
            z.write(tmp, 'cs2tracker.db')
            if pf_in:
                z.write(pf_tmp, 'data/portfolio/portfolio.db')
            z.writestr('RESTORE.txt', RESTORE_NOTE)
    finally:
        # remove the sidecars too, or they litter the folder next to the zips
        for t in (tmp, pf_tmp):
            for suffix in ('', '-wal', '-shm', '-journal'):
                p = t + suffix
                if os.path.exists(p):
                    os.remove(p)

    # ── verify independently, never trust the writer ──
    with zipfile.ZipFile(out) as z:
        names = z.namelist()
        leaked = _leaks(names, share)
        has_db = 'cs2tracker.db' in names
        db_size = z.getinfo('cs2tracker.db').file_size if has_db else 0
    if leaked:
        os.remove(out)
        print(f'  LEAK — deleted the archive: {leaked[:5]}')
        return 1

    guide = os.path.join(OUT_DIR, 'ADD-DB.txt')
    with open(guide, 'w', encoding='utf-8') as fh:
        fh.write(RESTORE_NOTE)
    print(f'  written       : {out}')
    print(f'  instructions  : {guide}')
    print(f'  {len(names)} entries, {os.path.getsize(out) / 1024 / 1024:.1f} MB compressed')
    print(f'  database inside: {"yes" if has_db else "NO"} ({db_size / 1024 / 1024:.1f} MB uncompressed)')
    print(f'  Portfolio data : {"yes (snapshot)" if pf_in else "no"} · keys, sign-ins: never')
    print(f'  excluded by rule: {skipped} file(s)')
    print()
    if share:
        print('  SAFE TO SEND. Carries the recorded Steam and Skinport price')
        print('  history so your friend has charts from his first launch.')
        print('  His app rebuilds Case ROI by itself within a day.')
    else:
        print('  PRIVATE — csroi.com research, bulk Skinport data, and any')
        print('  holdings you have loaded. For your own machines.')
        print('  Use  python tools/make_backup.py --share  to send it on.')
    return 0


RESTORE_NOTE = r"""HOW TO ADD THE DATABASE TO THE APP
==================================

WHAT THE FILES ARE
------------------
cs2tracker-merged.zip          The app only. No history at all - it starts
                               collecting from the moment you first run it.

cs2tracker-backup-<date>.zip   The app PLUS cs2tracker.db, which holds every
                               price this app has recorded. Keep this one to
                               yourself: it also carries Case-ROI data from
                               csroi.com and anything you have loaded.

cs2tracker-share-<date>.zip    The app PLUS a cleaned cs2tracker.db: the Steam
                               and Skinport price history only. Safe to send.

cs2tracker.db                  The database itself. One file. Everything the
                               app has ever recorded lives in it.

.dbsnapshot-*.db-wal / -shm    Nothing. Leftovers from an older build of the
                               backup tool. Safe to delete.


MOVING TO YOUR OWN LAPTOP  (you want everything)
------------------------------------------------
1. Close the app on BOTH machines.
2. Unzip cs2tracker-backup-<date>.zip on the laptop.
3. Done. cs2tracker.db is already in the right place - the same folder as
   app/ and web/. Start the app; all your history is there.

If you already have the app on the laptop and only want the data:
   Close the app, then copy cs2tracker.db from the zip into the app folder,
   replacing the one already there.
   !! That REPLACES the laptop's history. If it has recordings you want to
      keep, use the merge below instead.


GIVING IT TO A FRIEND  (he keeps his history and gains yours)
-------------------------------------------------------------
Send him cs2tracker-share-<date>.zip.

If he has NO app yet:
   Unzip it. Run it. He has your history from his first launch.

If he ALREADY has the app and his own recordings:
   1. Close the app.
   2. Take cs2tracker.db out of the zip and put it somewhere temporary, e.g.
      his Desktop. Do NOT overwrite his own file.
   3. From inside the app folder, run:

         python tools/import_db.py "C:\Users\him\Desktop\cs2tracker.db"

   4. It prints how many rows it added. Nothing of his is deleted or
      overwritten - rows he already has are skipped, and running it a second
      time adds nothing.
   5. Start the app.

   Tested: a database with half the history gained 104,165 rows and kept
   every one of its own.


WHERE DOES cs2tracker.db GO?
----------------------------
Beside the app folders, not inside them:

    cs2tracker\
        app\
        web\
        tools\
        data\
        cs2tracker.db      <-- here

If it is in the wrong place the app quietly makes a new empty one, so you
will notice straight away: the History tab will be blank.


CHECKING IT WORKED
------------------
Open the History tab and search for any case. If you see a chart with weeks
of points, it worked. If it says no data, the file is in the wrong folder or
the app was open while you copied it.


A FEW THINGS WORTH KNOWING
--------------------------
* Always close the app before copying or merging. SQLite can be read by
  several programs at once, but a copy taken mid-write can be incomplete.
* The database in these zips was taken with SQLite's own backup API, so it is
  consistent even though the app was running when it was made.
* Case ROI is NOT in the shared copy. That is csroi.com's research, not ours
  to pass on. The app re-fetches it in the background within a day.
* The shared copy also has no holdings, no cached inventory and no settings -
  prices only.
* The Portfolio's own data (data/portfolio/portfolio.db: your holdings, costs,
  accounts) is in the private backup and never in the shared copy.
* API keys and Steam sign-ins are in NEITHER. They live in the app's key
  store (on Windows encrypted for this Windows user; on a Pi or Linux a
  private folder only the app's own user can read). On a new machine, add the
  keys again and sign in to Steam again: Settings -> Marketplaces and
  Settings -> Steam accounts.
"""

if __name__ == '__main__':
    sys.exit(main())
