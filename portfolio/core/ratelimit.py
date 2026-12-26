"""core/ratelimit.py -- a marketplace's documented request window, honoured
across restarts ("8 requests per 5 minutes" for Skinport).

A source registers its window (from its manifest). core/http.py asks
admit() before sending and calls sent() for every request that went out;
the sends are kept in `window_sends`, so a restart cannot reset the count.
Steam has no documented window: it uses core/budget.py instead.
"""
import math

from core import backoff, clock, db

LIMITS = {}     # source -> (requests, per_s)


def register(source, requests, per_s):
    LIMITS[source] = (int(requests), float(per_s))


def _span(seconds):
    s = int(seconds)
    if s == 1:
        return 'second'
    if s % 3600 == 0:
        return f'{s // 3600} h'
    if s % 60 == 0:
        return f'{s // 60} min'
    return f'{s} s'


def status(source, now=None):
    """{'requests', 'per_s', 'used', 'left', 'next_at'} or None."""
    if source not in LIMITS:
        return None
    n, per = LIMITS[source]
    now = clock.now() if now is None else now
    conn = db.connect()
    try:
        times = [r[0] for r in conn.execute('SELECT ts FROM window_sends WHERE source=? AND ts>? ORDER BY ts',
                                            (source, now - per))]
    finally:
        conn.close()
    left = max(0, n - len(times))
    next_at = None if left else times[len(times) - n] + per
    return {'requests': n, 'per_s': per, 'used': len(times), 'left': left, 'next_at': next_at,
            'text': f"{n} request{'' if n == 1 else 's'} per {_span(per)}"}


def admit(source, now=None):
    """None when a request may go now; otherwise why not."""
    s = status(source, now)
    if s is None or s['left'] > 0:
        return None
    return (f"{backoff.source_name(source)} allows {s['text']}; the next one can go at "
            f"{backoff.clock_time(math.ceil(s['next_at']), now)}")


def sent(source, now=None):
    if source not in LIMITS:
        return
    now = clock.now() if now is None else now
    per = LIMITS[source][1]
    conn = db.connect()
    try:
        with conn:
            conn.execute('INSERT INTO window_sends (source, ts) VALUES (?,?)', (source, now))
            conn.execute('DELETE FROM window_sends WHERE source=? AND ts<?', (source, now - 2 * per))
    finally:
        conn.close()
