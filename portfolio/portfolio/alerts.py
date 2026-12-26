"""portfolio/alerts.py -- the alerts the shared pop-up shows (full build,
19 Oct 2026): a trade offer that arrived or changed, an item that became
tradable, a Snipe that found a good buy, and (2 Nov 2026) an account whose
Steam syncing needs you (a sign-in, a part Steam would not show).

Background jobs add() them (one per (kind, ref), so a job running again never
repeats one); the page reads pending() from the DB only, shows each once as a
pop-up with an "Open on ..." button, and marks it seen. Unseen alerts are one
line in "Needs you" (confirmations.needs()).

Nothing here sends a request.
"""
import json

from core import clock, db

KINDS = {
    'trade_offer': 'Trade offers',
    'trade_state': 'Trade offers',
    'trade_gift': 'Trade offers',            # 1 Nov 2026: a gift accepted by itself, or why not
    'tradable': 'Now tradable',
    'snipe': 'Snipes: good buys',
    'sync': 'Steam syncing',                 # 2 Nov 2026: an account's syncing needs you (steam/jobs.health)
}
KEEP_SEEN_S = 30 * 86400          # seen alerts are kept this long, then dropped
MAX_PENDING = 200


def add(kind, ref, title, body=None, url=None, url_label=None, steamid=None, detail=None):
    """Record one alert, once per (kind, ref). -> its id, or None if it was
    already there."""
    if kind not in KINDS:
        raise ValueError(f'unknown alert kind {kind!r}')
    conn = db.connect()
    try:
        with conn:
            cur = conn.execute(
                'INSERT OR IGNORE INTO alerts (kind, ref, steamid, title, body, url, url_label, detail, created_at) '
                'VALUES (?,?,?,?,?,?,?,?,?)',
                (kind, str(ref), steamid, str(title)[:200], None if body is None else str(body)[:600],
                 _safe_url(url), None if url_label is None else str(url_label)[:60],
                 None if detail is None else json.dumps(detail), int(clock.now())))
            return cur.lastrowid if cur.rowcount else None
    finally:
        conn.close()


def _safe_url(url):
    """Only https links go to the page's "Open on ..." button."""
    url = str(url or '').strip()
    return url if url.startswith('https://') and len(url) < 2000 else None


def _row(r):
    d = dict(r)
    d['detail'] = json.loads(d['detail']) if d['detail'] else None
    d['group'] = KINDS.get(d['kind'], d['kind'])
    return d


def pending(limit=MAX_PENDING):
    """Unseen alerts, newest first. Reads only."""
    conn = db.connect()
    try:
        return [_row(r) for r in conn.execute(
            'SELECT * FROM alerts WHERE seen_at IS NULL ORDER BY created_at DESC, id DESC LIMIT ?', (int(limit),))]
    finally:
        conn.close()


def recent(limit=50):
    """The latest alerts, seen or not, for the list the pop-up opens."""
    conn = db.connect()
    try:
        return [_row(r) for r in conn.execute(
            'SELECT * FROM alerts ORDER BY created_at DESC, id DESC LIMIT ?', (int(limit),))]
    finally:
        conn.close()


def count():
    conn = db.connect()
    try:
        return conn.execute('SELECT COUNT(*) FROM alerts WHERE seen_at IS NULL').fetchone()[0]
    finally:
        conn.close()


def seen(ids=None, all_=False):
    """Mark alerts seen (the pop-up was dismissed or opened). -> how many."""
    now = int(clock.now())
    conn = db.connect()
    try:
        with conn:
            if all_:
                n = conn.execute('UPDATE alerts SET seen_at=? WHERE seen_at IS NULL', (now,)).rowcount
            else:
                try:
                    ids = [int(i) for i in (ids or [])][:500]
                except (TypeError, ValueError):
                    return 0
                if not ids:
                    return 0
                n = conn.execute('UPDATE alerts SET seen_at=? WHERE seen_at IS NULL AND id IN (%s)'
                                 % ','.join('?' * len(ids)), (now, *ids)).rowcount
            conn.execute('DELETE FROM alerts WHERE seen_at IS NOT NULL AND seen_at < ?', (now - KEEP_SEEN_S,))
            return n
    finally:
        conn.close()
