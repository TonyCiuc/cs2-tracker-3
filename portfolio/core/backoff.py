"""core/backoff.py -- when a source says "slow down", wait as long as it
asked, remember the wait across restarts, and send nothing to that
(source, family) while it lasts.

Generalised from Track2's steam/backoff.py (R11): there a wait was keyed
('steam', family); here every source -- Steam now, marketplaces later --
uses the same rule, keyed (source, family), in the `provider_backoff` table.

HOW LONG (unchanged from Track2):
  * A Retry-After (seconds or an HTTP date) is honoured, at least MIN_WAIT
    and at most MAX_RETRY_AFTER.
  * Without one, the first refusal waits BASE_WAIT and each repeat doubles
    it, up to MAX_WAIT. "Repeat" means refused again within MAX_WAIT of the
    last wait ending, with no success in between.
  * A refusal for a request that was already on its way while a wait runs
    is logged but does not lengthen the wait.
  * A success deletes the row (ending the escalation), unless the wait was
    set after that request started.

The reason is stored with the wait ("Steam sent Retry-After 3600s", "our
default backoff, 2nd refusal") for the Fetch status panel. Nothing is held
in memory, so a restart changes nothing.
"""
import math
import threading
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from core import clock, db, redact

MIN_WAIT = 60
BASE_WAIT = 5 * 60
FACTOR = 2
MAX_WAIT = 2 * 3600
MAX_RETRY_AFTER = 24 * 3600

SOURCE_NAMES = {'steam': 'Steam', 'frankfurter': 'Frankfurter', 'steam_webapi': 'Steam Web API',
                'steamimg': "Steam's image server", 'waxpeerimg': "Waxpeer's image server",
                'itemlist': 'the public CS2 item list (GitHub)'}

_lock = threading.Lock()


def source_name(source):
    if source in SOURCE_NAMES:
        return SOURCE_NAMES[source]
    from marketplaces import registry          # a marketplace's own title ("DMarket")
    m = registry.get(source)
    return m['title'] if m else source.capitalize()


def _row(conn, source, family):
    return conn.execute('SELECT until_ts, set_at, refusals, reason FROM provider_backoff '
                        'WHERE source=? AND family=?', (source, family)).fetchone()


def until(source, *families):
    """When the latest-ending running wait among `families` ends (epoch
    seconds), or None when none is waiting."""
    now = clock.now()
    ends = []
    try:
        conn = db.connect()
        try:
            for f in families:
                r = _row(conn, source, f)
                if r and r['until_ts'] > now:
                    ends.append(r['until_ts'])
        finally:
            conn.close()
    except Exception:
        return None
    return max(ends) if ends else None


def waits(source=None):
    """Every running wait: [{source, family, until, set_at, refusals, reason}]."""
    now = clock.now()
    conn = db.connect()
    try:
        q = 'SELECT * FROM provider_backoff WHERE until_ts > ?'
        args = [now]
        if source:
            q += ' AND source=?'
            args.append(source)
        rows = conn.execute(q + ' ORDER BY until_ts DESC', args).fetchall()
    finally:
        conn.close()
    return [{'source': r['source'], 'family': r['family'], 'until': r['until_ts'], 'set_at': r['set_at'],
             'refusals': r['refusals'], 'reason': r['reason']} for r in rows]


def clock_time(end, now=None):
    """'14:05', rounded UP to the minute; '01:30 tomorrow'; '09:00 on 3 Oct'."""
    now = clock.now() if now is None else now
    end = math.ceil(end / 60.0) * 60
    end_day = datetime.fromtimestamp(end).date()
    days = (end_day - datetime.fromtimestamp(now).date()).days
    text = datetime.fromtimestamp(end).strftime('%H:%M')
    if days == 1:
        text += ' tomorrow'
    elif days > 1:
        text += f' on {end_day.strftime("%d %b").lstrip("0")}'
    return text


def format_wait(source, end, now=None):
    return f'{source_name(source)} asked us to wait until {clock_time(end, now)}'


def wait_message(source, *families, then=''):
    end = until(source, *families)
    return format_wait(source, end) + then if end else None


def skip(source, family):
    """True when nothing may be sent to (source, family) right now."""
    return until(source, family) is not None


def parse_retry_after(value, now=None):
    """Seconds from a Retry-After value (delta-seconds or an HTTP date), or None."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        seconds = float(text)
    except ValueError:
        seconds = None
    if seconds is not None:
        return seconds if math.isfinite(seconds) and seconds >= 0 else None
    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, when.timestamp() - (clock.now() if now is None else now))


def _ordinal(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def rate_limited(source, family, retry_after=None, *, status=429, detail=None):
    """(source, family) refused a request: start (or keep) the wait. Returns
    when the wait ends. Never raises."""
    now = clock.now()
    try:
        with _lock:
            conn = db.connect()
            try:
                prev = _row(conn, source, family)
                wait, refusals = None, 1
                if retry_after is not None:
                    wait = min(max(float(retry_after), MIN_WAIT), MAX_RETRY_AFTER)
                    reason = f'{source_name(source)} sent Retry-After {float(retry_after):g}s'
                    refusals = (prev['refusals'] + 1) if prev else 1
                elif prev and prev['until_ts'] > now:
                    reason = None      # already waiting; this request was on its way
                elif prev and now - prev['until_ts'] <= MAX_WAIT:
                    refusals = prev['refusals'] + 1
                    wait = min(MAX_WAIT, max(BASE_WAIT, (prev['until_ts'] - prev['set_at']) * FACTOR))
                    reason = f'our default backoff, {_ordinal(refusals)} refusal'
                else:
                    wait = BASE_WAIT
                    reason = 'our default backoff, 1st refusal'
                if wait is not None:
                    end = now + wait
                    if prev and prev['until_ts'] > end:
                        end = prev['until_ts']          # never shorten a running wait
                    why = f'HTTP {status}: {reason}' + (f' ({detail})' if detail else '')
                    with conn:
                        conn.execute(
                            'INSERT INTO provider_backoff (source, family, until_ts, set_at, refusals, reason) '
                            'VALUES (?,?,?,?,?,?) ON CONFLICT(source, family) DO UPDATE SET '
                            'until_ts=excluded.until_ts, set_at=excluded.set_at, '
                            'refusals=excluded.refusals, reason=excluded.reason',
                            (source, family, end, now, refusals, why))
                else:
                    end = prev['until_ts']
            finally:
                conn.close()
    except Exception as e:
        redact.log('BACKOFF', f'{source}/{family}: could not record a wait ({type(e).__name__})')
        return None
    redact.log('BACKOFF', f'{source}/{family}: HTTP {status} -- {format_wait(source, end, now)}'
               + (f' ({reason})' if reason else ''))
    return end


def succeeded(source, family, started_at):
    """A request to (source, family) that began at `started_at` was answered:
    its wait and escalation are over, unless the wait began after it."""
    try:
        with _lock:
            conn = db.connect()
            try:
                r = _row(conn, source, family)
                if r is None or r['set_at'] > started_at:
                    return
                with conn:
                    conn.execute('DELETE FROM provider_backoff WHERE source=? AND family=?', (source, family))
            finally:
                conn.close()
    except Exception:
        pass
