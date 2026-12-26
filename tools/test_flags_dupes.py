#!/usr/bin/env python3
"""The Portfolio's "Internal error (IntegrityError)" (2026-10-08).

flags.scan() writes every flag it detects into `flags`, which is
UNIQUE (kind, subject). Steam's inventory history only gives times to the
minute, so two case openings in the same minute produced two flags with the
same subject, the second INSERT failed, and every page that runs scan()
(Portfolio, Unboxings, Confirmations) returned 500 from then on.

This builds a throwaway Portfolio DB with two same-minute openings and checks:
  * scan() runs, twice, without an error;
  * both openings get their own flags, the first keeping the subject it had
    before the fix (so a flag already dismissed stays dismissed);
  * the same flag detected twice is stored once, two different ones twice.

    python -X utf8 tools/test_flags_dupes.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='flags-dupes-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ['TRACK2P_DATA'] = TMP
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import db  # noqa: E402
from portfolio import flags, unboxings  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


SID = '76561198000000001'
TS = 1_760_000_000            # one minute: both openings share it
KIND = unboxings.KIND
OLD_EVENT_SUBJECT = f'event:{SID}:{TS}:{KIND}'
OLD_PART_SUBJECT = unboxings.part_subject(SID, TS, 0, 'Kilowatt Case')

db.init()
conn = db.connect()
with conn:
    for n in (1, 2):
        conn.execute('INSERT INTO inv_events (steamid, event_ts, kind, description, items_out, items_in, '
                     'dedup_key, fetched_ts) VALUES (?,?,?,?,?,?,?,?)',
                     (SID, TS, KIND, 'Unlocked a container',
                      json.dumps(['Kilowatt Case', 'Kilowatt Case Key']),
                      json.dumps([f'Item number {n}']), f'dedup-{n}', TS))
    # A flag the user dismissed before the fix, under the old subject.
    conn.execute("INSERT INTO flags (kind, subject, steamid, name, reason, detail, status, created_at, updated_at) "
                 "VALUES ('unmatched_event', ?, ?, 'x', 'x', '{}', 'dismissed', ?, ?)",
                 (OLD_EVENT_SUBJECT, SID, TS, TS))
conn.close()

# Both events fall inside the account's read window.
flags._read_windows = lambda conn: {SID: (TS - 3600, TS + 3600)}

print('scan() with two openings in the same minute')
for attempt in (1, 2):
    try:
        flags.scan()
        chk(f'scan #{attempt} runs', True)
    except Exception as e:  # the bug: sqlite3.IntegrityError
        chk(f'scan #{attempt} runs', False, f'{type(e).__name__}: {e}')

conn = db.connect()
rows = [dict(r) for r in conn.execute('SELECT kind, subject, status FROM flags ORDER BY id')]
conn.close()
events = [r for r in rows if r['kind'] == 'unmatched_event']
parts = [r for r in rows if r['kind'] == 'unboxing_part']
chk('one unmatched_event flag per opening', len(events) == 2, [r['subject'] for r in events])
chk('the first keeps its old subject and stays dismissed',
    any(r['subject'] == OLD_EVENT_SUBJECT and r['status'] == 'dismissed' for r in events), events)
chk('the second is a new open flag', any(r['subject'] != OLD_EVENT_SUBJECT and r['status'] == 'open'
                                         for r in events), events)
chk('unboxing parts: case + key for each opening', len(parts) == 4, [r['subject'] for r in parts])
chk('the first opening keeps its old part subjects', any(r['subject'] == OLD_PART_SUBJECT for r in parts))
chk('every part subject is distinct', len({r['subject'] for r in parts}) == len(parts))

print('openings() and the flags agree on the part subjects')
subs = [s for o in unboxings.openings() for s in o['missing_subjects']]
chk('the subjects openings() uses are the ones flagged', sorted(subs) == sorted(r['subject'] for r in parts),
    (sorted(subs), sorted(r['subject'] for r in parts)))

print('a detector returning the same key twice')
same = {'kind': 'fee', 'subject': 'dup', 'reason': 'r', 'detail': {'a': 1}}
other = {'kind': 'fee', 'subject': 'dup', 'reason': 'r2', 'detail': {'a': 2}}
real_detect = flags._detect
flags._detect = lambda conn: real_detect(conn) + [same, dict(same), other]
try:
    flags.scan()
    chk('scan runs', True)
except Exception as e:
    chk('scan runs', False, f'{type(e).__name__}: {e}')
conn = db.connect()
dup = [r['subject'] for r in conn.execute("SELECT subject FROM flags WHERE kind='fee' ORDER BY id")]
conn.close()
chk('an identical repeat is stored once, a different one under #2', dup == ['dup', 'dup#2'], dup)

print('\nFLAGS DUPLICATES VERIFIED' if not fails else f'\n*** {len(fails)} FAILED ***')
sys.exit(1 if fails else 0)
