"""core/fetch_status.py -- what the Fetch status panel shows, per source:
requests (this hour / 24 h), 429s, "waiting until" and why, budget left,
ETA, latency, and the last error with a plain-English fix.

Everything comes from state already stored (core/request_log.py,
core/backoff.py, core/budget.py, core/ratelimit.py, `fetch_errors`), plus
the paced jobs that register an ETA provider (register_job). Nothing here
sends a request.
"""
import math

from core import backoff, budget, clock, db, eta, fetch_mode, ratelimit, request_log as rlog, troubleshoot

# (source, family) -> label, in panel order. Marketplaces add theirs.
SOURCES = {
    ('steam', 'inventory'): 'Steam inventory',
    ('steam', 'market'): 'Steam Market history',
    ('steam', 'tokens'): 'Steam Tokens pages',
    ('steam', 'sign_in'): 'Steam sign-in',
}
JOBS = []       # callables -> {source, family, label, remaining, per_hour} or None


def register_source(source, family, label):
    SOURCES[(source, family)] = label


def register_job(fn):
    JOBS.append(fn)


# ── the last error per (source, family) ──────────────────────────────────

def note_error(source, family, code, status=None, detail=None):
    """Remember the latest failure. Never raises."""
    try:
        conn = db.connect()
        try:
            with conn:
                conn.execute('INSERT INTO fetch_errors (source, family, at, status, code, detail) '
                             'VALUES (?,?,?,?,?,?) ON CONFLICT(source, family) DO UPDATE SET '
                             'at=excluded.at, status=excluded.status, code=excluded.code, detail=excluded.detail',
                             (source, family, int(clock.now()), status, code, detail))
        finally:
            conn.close()
    except Exception:
        pass


def last_errors():
    """{(source, family): {code, status, at, title, fix, detail}}."""
    conn = db.connect()
    try:
        rows = conn.execute('SELECT * FROM fetch_errors').fetchall()
    finally:
        conn.close()
    waits = {(w['source'], w['family']): w for w in backoff.waits()}
    out = {}
    for r in rows:
        w = waits.get((r['source'], r['family']))
        e = troubleshoot.explain(r['code'], source=r['source'], until=w['until'] if w else None,
                                 name=r['detail'] if r['code'] == 'session_expired' else None)
        out[(r['source'], r['family'])] = {**e, 'status': r['status'], 'at': r['at'], 'detail': r['detail']}
    return out


# ── the panel ────────────────────────────────────────────────────────────

def _budget(source, now):
    b = budget.status(source, now)
    if b:
        return {'kind': 'hour', 'left': b['left'], 'of': b['budget'], 'used': b['used'],
                'resets_at': b['resetsAt'], 'from': b['from'],
                'text': f"{b['left']} of {b['budget']} left this hour"}
    w = ratelimit.status(source, now)
    if w:
        return {'kind': 'window', 'left': w['left'], 'of': w['requests'], 'used': w['used'],
                'resets_at': w['next_at'], 'from': 'documented',
                'text': f"{w['left']} of {w['text']} left"}
    return None


def _jobs():
    out = {}
    for fn in list(JOBS):
        try:
            j = fn()
        except Exception:
            j = None
        if j:
            out[(j['source'], j['family'])] = j
    return out


def chip(waits, mode):
    steam = [w for w in waits if w['source'] == 'steam']
    now = clock.now()
    if mode['mode'] == fetch_mode.STEAM_OFF:
        text, level = 'Steam-off', 'bad'
    elif steam:
        mins = max(1, math.ceil((max(w['until'] for w in steam) - now) / 60))
        span = f'{mins} min' if mins < 60 else f'{mins // 60} h {mins % 60} min'
        text, level = f'Steam: waiting {span}', 'warn'
    elif mode['mode'] == fetch_mode.CONSERVE:
        text, level = 'Steam: Conserve', 'warn'
    else:
        text, level = 'Steam: OK', 'ok'
    return {'text': text, 'level': level}


def panel():
    now = clock.now()
    summary = rlog.summary()
    by_key = {(r['source'], r['family']): r for r in summary['rows']}
    waits = backoff.waits()
    wait_by = {(w['source'], w['family']): w for w in waits}
    errors = last_errors()
    jobs = _jobs()
    keys = list(SOURCES) + sorted(k for k in set(by_key) | set(wait_by) | set(errors) | set(jobs)
                                  if k not in SOURCES)
    rows = []
    for key in keys:
        source, family = key
        r = by_key.get(key) or {}
        w = wait_by.get(key)
        j = jobs.get(key)
        err = errors.get(key)
        blank = {'sent': 0, 'ok': 0, 'refused': 0, 'other': 0}
        row = {'source': source, 'family': family, 'label': SOURCES.get(key, f'{source} {family}'),
               'hour': r.get('hour', blank), 'day': r.get('day', blank),
               'refused_24h': r.get('day', blank)['refused'], 'last_refused_at': r.get('last_refused_at'),
               'last_at': r.get('last_at'), 'last_status': r.get('last_status'),
               'latency_ms_avg': r.get('latency_ms_avg'), 'latency_ms_max': r.get('latency_ms_max'),
               'waiting': ({'until': w['until'], 'clock': backoff.clock_time(w['until'], now), 'why': w['reason'],
                            'refusals': w['refusals']} if w else None),
               'budget': _budget(source, now), 'eta': None, 'last_error': None}
        if j:
            secs = eta.seconds(j['remaining'], j['per_hour'], w['until'] if w else None, now)
            row['eta'] = {'label': j.get('label'), 'remaining': j['remaining'], 'per_hour': j['per_hour'],
                          'seconds': secs, 'text': eta.text(secs), 'held': j.get('held')}
        if err:
            row['last_error'] = {**err, 'resolved': bool(r.get('last_at') and r.get('last_status')
                                                          and 200 <= r['last_status'] < 300
                                                          and r['last_at'] > err['at'])}
        rows.append(row)
    mode = fetch_mode.status(now)
    return {'now': now, 'sources': rows, 'mode': mode, 'chip': chip(waits, mode),
            'budgets': [budget.status(s, now) for s in sorted(budget.BUDGETED, key=lambda s: (s != 'steam', s))],
            'troubleshooting': troubleshoot.table(), 'total': summary['total']}
