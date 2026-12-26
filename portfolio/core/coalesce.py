"""core/coalesce.py -- identical requests arriving together share one answer.

A page that is slow to build (the Portfolio totals, its history, flags) was
built once per request: ten tabs or a burst of refreshes built it ten times
at once, each holding a database connection, until they timed out or locked
each other out. together(key, build) lets the first caller build it and the
rest wait for that same answer. Nothing is kept afterwards: the next request
builds afresh, so nothing is ever served stale.
"""
import threading

WAIT_S = 120

_inflight = {}
_lock = threading.Lock()


def together(key, build):
    with _lock:
        job = _inflight.get(key)
        lead = job is None
        if lead:
            job = _inflight[key] = {'done': threading.Event(), 'out': None, 'err': None}
    if not lead:
        if job['done'].wait(WAIT_S):
            if job['err'] is not None:
                raise job['err']
            return job['out']
        return build()                       # the first one is stuck: don't be stuck with it
    try:
        job['out'] = build()
        return job['out']
    except BaseException as e:
        job['err'] = e
        raise
    finally:
        with _lock:
            _inflight.pop(key, None)
        job['done'].set()
