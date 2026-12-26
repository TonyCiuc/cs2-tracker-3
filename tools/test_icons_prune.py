#!/usr/bin/env python3
"""Picture copies nothing points to are removed (26 Oct 2026: the item list
gave most items Steam's picture, leaving their Waxpeer copies unused).

On a throwaway Portfolio (portfolio/steam/icons.py prune): a copy is kept
while a known picture (item_icons) or a held item's (holdings) is it, by its
address or its source address; one nothing points to is removed once over
PRUNE_AGE_S old; a newer one and any other file are left alone.

    python -X utf8 tools/test_icons_prune.py
"""
import atexit
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='prune-')
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'app'))
import pf_bridge  # noqa: E402

if pf_bridge.load() is None:
    sys.exit(f'FAIL: the Portfolio did not load: {pf_bridge.error()}')
from core import db  # noqa: E402
from steam import icons  # noqa: E402

fails = []
IMG = icons.STEAM_IMG
WAX = 'https://images.waxpeer.com/i/730-'


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


os.makedirs(icons.folder(), exist_ok=True)
OLD = time.time() - icons.PRUNE_AGE_S - 60


def copy(url, old=True):
    path = os.path.join(icons.folder(), icons._key(url))
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + b'0' * 1000)
    if old:
        os.utime(path, (OLD, OLD))
    return os.path.basename(path)


icons.remember([('Known Wax', WAX + 'known.webp'), ('Known Steam', IMG + 'knownSTEAMhash00000000')], replace=True)
c = db.connect()
with c:
    c.execute("INSERT INTO holdings (steamid, market_hash_name, quantity, icon, created_at, updated_at) "
              "VALUES ('1', 'Held', 1, ?, 1, 1)", (IMG + 'heldSTEAMhash000000000/96fx72f',))
    c.execute("INSERT INTO holdings (steamid, market_hash_name, quantity, icon, created_at, updated_at) "
              "VALUES ('1', 'Held Copy', 1, ?, 1, 1)", ('icons/' + icons._key(WAX + 'storedform.webp'),))
c.close()
keep = [copy(WAX + 'known.webp'), copy(IMG + 'knownSTEAMhash00000000'),
        copy(icons.picture_source(IMG + 'heldSTEAMhash000000000/96fx72f')), copy(WAX + 'storedform.webp')]
gone = [copy(WAX + 'replaced-by-steam.webp'), copy(WAX + 'nobody.webp')]
young = copy(WAX + 'being-saved.webp', old=False)
other = os.path.join(icons.folder(), 'notes.txt')
open(other, 'w').write('x')

got = icons.prune()
left = set(os.listdir(icons.folder()))
chk('copies a known or held picture is: kept (address, source address, stored as the copy)',
    all(k in left for k in keep), [k for k in keep if k not in left])
chk('copies nothing points to: removed', not any(g in left for g in gone), [g for g in gone if g in left])
chk('a copy younger than PRUNE_AGE_S: kept (it may be being saved)', young in left)
chk('a file that is not a copy: left alone', 'notes.txt' in left)
chk('counted', got['removed'] == 2 and got['freed'] == 2 * 1008 and got['kept'] == 5, got)
chk('a second run removes nothing', icons.prune()['removed'] == 0)
chk('the job is registered', any(n == 'icons.prune' for n, _, _ in __import__('core.scheduler', fromlist=['JOBS']).JOBS))

if fails:
    sys.exit(f'FAIL: {len(fails)} check(s): {fails}')
print('ICONS PRUNE VERIFIED')
