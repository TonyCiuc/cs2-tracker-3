"""core/scheduler.py -- the background jobs: one thread, one look a minute.

Each job is (name, every_s, fn). A job runs when `every_s` has passed since
its last run (kept in app_settings, so a restart doesn't run everything at
once again). A job never raises out of here. Started by app.main() only:
the tests call the jobs directly, and nothing runs behind a test's back.
"""
import threading

from core import clock, db, redact

JOBS = []
LOOK_S = 60
_thread = {'t': None, 'stop': threading.Event()}
_ctx = threading.local()


def in_job():
    """The name of the background job this thread is running, or None (a
    button, a page load, a test). Merged app: signed-in Steam pages read by a
    job, not a person, can be switched off (steam/authfetch.background_held)."""
    return getattr(_ctx, 'job', None)


def register(name, every_s, fn):
    JOBS.append((name, every_s, fn))


def _key(name):
    return f'sched.{name}.last'


def due(now=None):
    now = clock.now() if now is None else now
    return [(name, fn) for name, every, fn in JOBS if now - float(db.get_setting(_key(name)) or 0) >= every]


def run_due(now=None):
    """Run every due job once. -> {name: result or {'error'}}"""
    now = clock.now() if now is None else now
    results = {}
    for name, fn in due(now):
        db.set_setting(_key(name), int(now))
        _ctx.job = name
        try:
            results[name] = fn()
        except Exception as e:                   # one job's bug must not stop the others
            results[name] = {'error': type(e).__name__}
            redact.log('SCHED', f'{name} failed: {type(e).__name__}: {e}')
        finally:
            _ctx.job = None
    return results


def _loop(stop):
    while not stop.is_set():
        run_due()
        stop.wait(LOOK_S)


def start():
    if _thread['t'] and _thread['t'].is_alive():
        return
    _thread['stop'] = threading.Event()
    _thread['t'] = threading.Thread(target=_loop, args=(_thread['stop'],), name='scheduler', daemon=True)
    _thread['t'].start()


def stop():
    _thread['stop'].set()
