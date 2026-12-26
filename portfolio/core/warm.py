"""core/warm.py -- warm answers: a page never waits for a kept answer to be
worked out again (25 Oct 2026; architecture review, candidate 3).

A slow answer kept for a minute made the first page after that minute wait
for all of it again: the Portfolio's markets strip 7.6 s on the Pi. Here the
kept answer is given at once and, once older than fresh_s, worked out again
in the background (one rebuild per key at a time). After a change you made
(drop(), on every successful POST) the next read works it out before
answering, so your own change always shows.

  answer(key, build, fresh_s)  the kept answer, or build() when there is none
                               (or a change since): -> build()'s result
  drop(prefix=None)            a change: answers (of keys starting with
                               prefix, a tuple's first item) are built again
                               on their next read
"""
import threading
import time

_kept = {}               # key -> (generation, monotonic time built, answer)
_gen = {}                # prefix -> generation: drop() bumps it
_building = set()
_first = {}             # key -> the lock a first build holds (one at a time)
_lock = threading.Lock()


def _prefix(key):
    return key[0] if isinstance(key, tuple) else key


def _now():
    return time.monotonic()


def answer(key, build, fresh_s, max_s=None):
    """max_s (20 Nov 2026): a kept answer older than this is worked out again
    while the read waits, as if there were none (a page after hours away, the
    background jobs paused, never shows figures that old)."""
    with _lock:
        gen = _gen.get(_prefix(key), 0)
        kept = _kept.get(key)
    if kept and kept[0] == gen and (max_s is None or _now() - kept[1] < max_s):
        if _now() - kept[1] >= fresh_s:
            _rebuild(key, build, gen)
        return kept[2]
    # 20 Nov 2026 (stage 6): one build at a time per key. After a restart the warm-up and the first page
    # each worked the same view out on the SD card at once; now the page waits for the build under way.
    with _lock:
        klock = _first.setdefault(key, threading.Lock())
    with klock:
        with _lock:
            gen = _gen.get(_prefix(key), 0)
            kept = _kept.get(key)
        if kept and kept[0] == gen and (max_s is None or _now() - kept[1] < max_s):
            return kept[2]                       # built while this read waited
        out = build()
        with _lock:
            if _gen.get(_prefix(key), 0) == gen:
                _kept[key] = (gen, _now(), out)
        return out


def kept_keys(prefix):
    """The keys kept for prefix (no change since)."""
    with _lock:
        g = _gen.get(prefix, 0)
        return [k for k, v in _kept.items() if _prefix(k) == prefix and v[0] == g]


def peek(key):
    """The kept answer for key (no change since), or None: never builds."""
    with _lock:
        kept = _kept.get(key)
        return kept[2] if kept and kept[0] == _gen.get(_prefix(key), 0) else None


def _rebuild(key, build, gen):
    with _lock:
        if key in _building:
            return
        _building.add(key)

    def run():
        try:
            out = build()
            with _lock:
                if _gen.get(_prefix(key), 0) == gen:     # a change since: its next read builds it
                    _kept[key] = (gen, _now(), out)
        except Exception as e:                           # the kept answer stays; the next read tries again
            print(f'[WARM] {_prefix(key)}: rebuild failed: {type(e).__name__}: {e}', flush=True)
        finally:
            with _lock:
                _building.discard(key)
    threading.Thread(target=run, daemon=True, name=f'warm.{_prefix(key)}').start()


def drop(prefix=None):
    with _lock:
        if prefix is None:
            for p in {_prefix(k) for k in _kept} | set(_gen):
                _gen[p] = _gen.get(p, 0) + 1
            _kept.clear()
        else:
            _gen[prefix] = _gen.get(prefix, 0) + 1
            for k in [k for k in _kept if _prefix(k) == prefix]:
                del _kept[k]
