"""portfolio/saved.py -- the last figures, shown at once after a restart (20 Nov 2026, stage 6).

owner ("yes"): after a restart the Portfolio, Home's card and Moves show the
last saved figures at once, marked "updating", and the fresh ones replace
them when they are worked out (about a minute; it took minutes before).

  save(name, out)   keep `out` (a page's answer, JSON) in the data folder,
                    at most every SAVE_EVERY_S per name (the SD card)
  load(name)        the saved answer with 'updating': {saved_at}, or None:
                    none saved, older than MAX_AGE_S, or a change you made
                    since the start (stale(): your change must show, so that
                    read waits for the new figures)
  stale()           a change you made (every POST)

Only your whole portfolio on your primary is saved (no account picked, no
marketplace picked): what the pages open on.
"""
import json
import os
import threading
import time

from core import config

SAVE_EVERY_S = 600
MAX_AGE_S = 2 * 86400
_saved_at = {}            # name -> when this process last saved it
_changed = [False]        # a change you made since the start
_lock = threading.Lock()


def _path(name):
    return os.path.join(config.data_dir(), 'saved', f'{name}.json')


def save(name, out, now=None):
    now = time.time() if now is None else now
    with _lock:
        if now - _saved_at.get(name, 0) < SAVE_EVERY_S:
            return False
        _saved_at[name] = now
    p = _path(name)
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'saved_at': int(now), 'out': out}, f, separators=(',', ':'))
        os.replace(tmp, p)
        return True
    except (OSError, TypeError, ValueError) as e:
        print(f'[PF] saving the {name} figures failed: {type(e).__name__}: {e}', flush=True)
        return False


def load(name, now=None):
    if _changed[0]:
        return None
    now = time.time() if now is None else now
    try:
        with open(_path(name), encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or not isinstance(d.get('out'), dict) or now - (d.get('saved_at') or 0) > MAX_AGE_S:
        return None
    return {**d['out'], 'updating': {'saved_at': d['saved_at']}}


def stale():
    _changed[0] = True
