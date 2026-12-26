"""core/request_log.py -- a real log of every request this app sends out.

Generalised from Track2's steam/request_log.py (R12):
  * keyed per clock hour x SOURCE x family (Track2 logged only Steam, by label);
  * no machine column: this DB never travels between machines;
  * latency per request (sum, count, max) and the last status, the last
    answer time and the last refusal time, for the Fetch status panel.

Outcomes: ok (2xx), refused (429, or a soft limit such as the inventory's
200-with-`null`), other (anything else, or no answer). sent = ok+refused+other.

Only core/http.py calls record(), once per request that actually went out.
A request a wait or the budget held back is never counted.
"""
from core import clock, db

HOUR = 3600
RETENTION_DAYS = 30
OK, REFUSED, OTHER = 'ok', 'refused', 'other'


def hour_of(ts):
    return int(ts // HOUR) * HOUR


def outcome_of(status, soft_limited=False):
    try:
        status = int(status or 0)
    except (TypeError, ValueError):
        status = 0
    if status == 429:
        return REFUSED
    if 200 <= status < 300:
        return REFUSED if soft_limited else OK
    return OTHER


def record(source, family, status, *, soft_limited=False, latency_ms=None, other=False):
    """Count one request that went out. Never raises. `other` counts a reply
    that wasn't the page asked for (Steam's sign-in page) as other."""
    outcome = OTHER if other else outcome_of(status, soft_limited)
    now = clock.now()
    lat = None if latency_ms is None else max(0, int(latency_ms))
    try:
        conn = db.connect()
        try:
            with conn:
                conn.execute(
                    'INSERT INTO request_log (hour_ts, source, family, sent, ok, refused, other, '
                    'latency_ms_sum, latency_n, latency_ms_max, last_status, last_at, last_refused_at) '
                    'VALUES (?,?,?,1,?,?,?,?,?,?,?,?,?) '
                    'ON CONFLICT(hour_ts, source, family) DO UPDATE SET '
                    'sent=sent+1, ok=ok+excluded.ok, refused=refused+excluded.refused, other=other+excluded.other, '
                    'latency_ms_sum=latency_ms_sum+excluded.latency_ms_sum, latency_n=latency_n+excluded.latency_n, '
                    'latency_ms_max=MAX(latency_ms_max, excluded.latency_ms_max), '
                    'last_status=excluded.last_status, last_at=excluded.last_at, '
                    'last_refused_at=COALESCE(excluded.last_refused_at, last_refused_at)',
                    (hour_of(now), source, family,
                     int(outcome == OK), int(outcome == REFUSED), int(outcome == OTHER),
                     lat or 0, 0 if lat is None else 1, lat or 0,
                     None if status is None else int(status), int(now),
                     int(now) if outcome == REFUSED else None))
        finally:
            conn.close()
    except Exception:
        return None
    return outcome


def rows(source, since_hour, until_hour=None):
    until_hour = hour_of(clock.now()) if until_hour is None else until_hour
    conn = db.connect()
    try:
        found = conn.execute('SELECT * FROM request_log WHERE source=? AND hour_ts>=? AND hour_ts<=? '
                             'ORDER BY hour_ts', (source, int(since_hour), int(until_hour))).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in found]


def hour_totals(source, since_hour, until_hour=None):
    """{hour_ts: {'sent', 'refused'}} for `source`, every family summed."""
    out = {}
    for r in rows(source, since_hour, until_hour):
        t = out.setdefault(r['hour_ts'], {'sent': 0, 'refused': 0})
        t['sent'] += r['sent']
        t['refused'] += r['refused']
    return out


def used(source, now=None):
    """Requests sent to `source` since the top of the hour."""
    h = hour_of(clock.now() if now is None else now)
    return hour_totals(source, h, h).get(h, {'sent': 0})['sent']


def _blank():
    return {'sent': 0, 'ok': 0, 'refused': 0, 'other': 0}


def summary(source=None, hours=24):
    """Per (source, family): this hour and the last `hours` hours, latency,
    the last status and the last refusal; plus totals."""
    now = clock.now()
    this_hour = hour_of(now)
    since = this_hour - (hours - 1) * HOUR
    conn = db.connect()
    try:
        q = 'SELECT * FROM request_log WHERE hour_ts>=?'
        args = [since]
        if source:
            q += ' AND source=?'
            args.append(source)
        found = [dict(r) for r in conn.execute(q + ' ORDER BY hour_ts', args).fetchall()]
    finally:
        conn.close()
    per, total = {}, {'hour': _blank(), 'day': _blank()}
    for r in found:
        e = per.setdefault((r['source'], r['family']), {
            'source': r['source'], 'family': r['family'], 'hour': _blank(), 'day': _blank(),
            '_lat_sum': 0, '_lat_n': 0, 'latency_ms_max': 0, 'last_status': None, 'last_at': None,
            'last_refused_at': None})
        for k in ('sent', 'ok', 'refused', 'other'):
            e['day'][k] += r[k]
            total['day'][k] += r[k]
            if r['hour_ts'] == this_hour:
                e['hour'][k] += r[k]
                total['hour'][k] += r[k]
        e['_lat_sum'] += r['latency_ms_sum']
        e['_lat_n'] += r['latency_n']
        e['latency_ms_max'] = max(e['latency_ms_max'], r['latency_ms_max'] or 0)
        if r['last_at'] and (e['last_at'] is None or r['last_at'] >= e['last_at']):
            e['last_at'], e['last_status'] = r['last_at'], r['last_status']
        if r['last_refused_at']:
            e['last_refused_at'] = max(e['last_refused_at'] or 0, r['last_refused_at'])
    out_rows = []
    for e in per.values():
        n = e.pop('_lat_n')
        s = e.pop('_lat_sum')
        e['latency_ms_avg'] = round(s / n) if n else None
        out_rows.append(e)
    out_rows.sort(key=lambda e: (e['source'], e['family']))
    return {'windowStart': this_hour, 'hours': hours, 'rows': out_rows, 'total': total}


def prune(retention_days=RETENTION_DAYS):
    cutoff = hour_of(clock.now()) - int(retention_days) * 86400
    conn = db.connect()
    try:
        with conn:
            return conn.execute('DELETE FROM request_log WHERE hour_ts<?', (cutoff,)).rowcount
    finally:
        conn.close()
