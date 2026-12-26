"""core/flight.py -- one run at a time per key, and a caller who never waits
too long (2026-10-14).

A button that asks a marketplace for something ("Get CSFloat price now",
"Find listings near this float") must not send a second request when it is
tapped twice, and must not keep the page waiting when the marketplace is slow.
once() runs the work in its own thread: a second caller with the same key
joins the run already going, and every caller waits at most `cap_s`. The
work finishes (and stores what it read) even when nobody waits for it any
more. No lock is held while the work runs or sleeps.
"""
import threading

_runs = {}
_lock = threading.Lock()


def once(key, fn, cap_s):
    """-> (True, fn's result) or (False, None) when it is still running after
    cap_s. An exception in fn becomes {'ok': False, 'code': 'error', 'message'}."""
    with _lock:
        run = _runs.get(key)
        if run is None:
            run = _runs[key] = {'done': threading.Event(), 'result': None}

            def work():
                try:
                    run['result'] = fn()
                except Exception as e:
                    run['result'] = {'ok': False, 'code': 'error', 'message': f'{type(e).__name__}: {e}'}
                finally:
                    with _lock:
                        if _runs.get(key) is run:
                            del _runs[key]
                    run['done'].set()

            threading.Thread(target=work, name=f'flight:{key}'[:60], daemon=True).start()
    if run['done'].wait(cap_s):
        return True, run['result']
    return False, None


def running(key):
    with _lock:
        return key in _runs
