"""
steam/market_backfill.py -- a one-time, paced read of the older Market
history, so older purchases can become price corrections.

ADAPTED from Track2 steam/market_backfill.py (R33) @ 977c688 (see
VENDORED.md). The walk, the ledger, the overlap check, the final
verification, completeness() and the spare-budget allowance are Track2's,
unchanged. Changed for this app:
  * IT STARTS BY ITSELF after a sign-in (owner, 2026-10-01: "full autonomy"),
    with a Settings switch to turn it off (AUTO_KEY). Stop holds it until
    Continue; a restart carries on (the run state is stored). Track2's
    "button only, a restart stops it" condition (R33) does not apply here.
  * No thread of its own: core/scheduler.py calls tick() every TICK_S.
  * Tables are this app's (market_backfill, market_backfill_events,
    market_sales, market_purchases; migration 7); pages come through
    steam/authfetch.py, so Steam-off, the family wait, the hourly budget and
    the request log apply to each one; a held page is not counted as sent.
  * The reserve is one daily Market history pass (PAGE_LIMIT, 8 pages).
  * Corrections: portfolio/corrections.from_purchases(), keyed on holding_id.

The rest is Track2's text.

PAGES SHIFT. Steam's history is newest-first and paged by offset (`start`),
so every new event pushes the older ones one offset further. An event's
offset moves; its position counted from the OLDEST end doesn't:

    idx = total_count - 1 - (start + j)     (j: its place on the page)

The oldest event is idx 0, whatever arrives later. Every event read is kept
in a ledger (steam_market_backfill_events) under that idx with its key:
event type, listing id, purchase id, time and fraction, which together name
one Steam event. The cursor is the lowest idx read. The next page is asked
from the offset the cursor has by the last total_count, OVERLAP events early,
so every page repeats the last events read. Those must carry the same keys at
the same idx, or the page doesn't join and the walk stops (below). New events
at the head only raise total_count, which the idx of each page takes from its
own reply, so they never cost a skipped or a doubled event.

"RELIABLY GOOD": it never guesses. If Steam's pages ever stop lining up --
an event added or removed below the head, a reply whose `start` isn't the one
asked for, an overlap that doesn't match -- the account's walk stops with the
reason, nothing past it is read, and it never reads as complete. "Start over"
empties that account's ledger (never a stored sale or purchase) and reads it
all again.

COMPLETENESS is proven, not assumed. When the walk reaches idx 0, one more
page is read around the walk's first event (the anchor, idx T0 - 1, where T0
is total_count when the walk began): it must still sit at idx T0 - 1, with
the events below it unchanged, so nothing was added or removed inside the
range while it was read. Then completeness() checks, from local data only,
that the ledger holds every idx from 0 to T0 - 1 exactly once and that every
event parsed as a sale or a purchase has its stored row. It says what is
missing otherwise: the idx ranges not read, and the rows not stored. Events
newer than the anchor are the daily sync's, as always.

SPARE BUDGET ONLY. It reads only in Normal (held in Steam-off and in
Conserve), only in the second half of a clock hour (by then most of the
hour's jobs have asked the budget), at most PAGES_PER_HOUR pages an hour, and
only what leaves the hour's budget above Conserve's line
(fetch_mode.LOW_BUDGET_SHARE) plus the next Market history pass
(STEAM_COST['history']). So it never pushes the mode into Conserve and never
holds a scheduled pass back. Its pages go through fetch_with_cookie, so R11's
waits and R12's log apply to every one: a 429 ends the read, the cursor stays
where it was, and Conserve holds it until Steam lets up.
"""
import json
import math
import sqlite3
import threading
import time

from core import budget as _budget, clock as _clock, db as _db, fetch_mode as _fmode
from core import redact as _redact, request_log as _rlog
from steam import accounts as _acc, market_account as _smarket, sessions as _sessions

PAGE_SIZE = _smarket.PAGE_SIZE      # 50, as the daily sync asks (measured on the real account)
OVERLAP = 2                         # events each page repeats from the one before
PAGES_PER_HOUR = 10                 # at most, and only from the hour's spare budget
SPEND_FROM_S = 30 * 60              # reads only in the second half of a clock hour
TICK_S = 10 * 60                    # how often a started run looks again
PAGE_GAP_S = 5                      # between two pages of one read

READING, READ, COMPLETE, STOPPED = 'reading', 'read', 'complete', 'stopped'
RUNNING, IDLE, FINISHED, HALTED = 'running', 'idle', 'finished', 'stopped'
_RUN = '*'                          # the run's own row in the state table

_TICK_LOCK = threading.Lock()

REASONS = {
    'session_expired': 'Steam refused the sign-in: sign in again in Settings (Steam accounts); it carries on by itself',
    'no_session': 'not signed in to Steam here (Settings, Steam accounts)',
    'held': 'held: nothing was sent',
    'http_error': 'Steam answered with an error',
    'network_error': 'Steam could not be reached',
    'unexpected_reply': 'Steam sent something unexpected',
    'rate_limited': 'Steam asked us to wait',
}


def _now():
    return _clock.now()


def _sleep(seconds):
    time.sleep(seconds)


def _conn(create=True):
    return _db.connect()        # the tables come from migration 7


def _accounts():
    """The signed-in accounts whose history is read: [{steam_id64, profile_label}]."""
    signed = _sessions.load_sessions()
    return [{'steam_id64': a['steamid'], 'profile_label': a['account_name']}
            for a in _acc.list_accounts() if a['steamid'] in signed]


def _reserve():
    """What each hour keeps back for the jobs above Conserve's line: one
    daily Market history pass (its page limit)."""
    return int(_smarket.PAGE_LIMIT)


def event_key(e):
    """One Steam event's name: its type, listing, purchase and time."""
    return '|'.join(str(e.get(k, '')) for k in
                    ('event_type', 'listingid', 'purchaseid', 'time_event', 'time_event_fraction'))


# ── stored state ─────────────────────────────────────────────────────────

def _get(conn, key):
    r = conn.execute('SELECT state FROM market_backfill WHERE steamid=?', (key,)).fetchone()
    try:
        return json.loads(r['state']) if r else {}
    except ValueError:
        return {}


def _put(conn, key, state):
    conn.execute('INSERT INTO market_backfill (steamid, state) VALUES (?, ?) '
                 'ON CONFLICT(steamid) DO UPDATE SET state=excluded.state',
                 (key, json.dumps(state, separators=(',', ':'))))


def _cursor(conn, steamid):
    r = conn.execute('SELECT MIN(idx) AS lo FROM market_backfill_events WHERE steamid=?',
                     (steamid,)).fetchone()
    return r['lo'] if r and r['lo'] is not None else None


def _ledger(conn, steamid, lo, hi):
    rows = conn.execute('SELECT idx, event_key FROM market_backfill_events '
                        'WHERE steamid=? AND idx BETWEEN ? AND ?', (steamid, lo, hi)).fetchall()
    return {r['idx']: r['event_key'] for r in rows}


def account_state(steamid, create=True):
    """The account's walk, as stored: {} when it has never been started.
    create=False (Settings' status) never makes the tables: {} without them."""
    try:
        conn = _conn(create)
        try:
            return _get(conn, steamid)
        finally:
            conn.close()
    except sqlite3.OperationalError:
        if create:
            raise
        return {}


def _store_rows(conn, steamid, sales, bought):
    """The daily read's own statements (market_account.store_rows): a row
    already stored is ignored, never changed. -> (new sales, new purchases)."""
    return _smarket.store_rows(conn, steamid, sales, bought)


# ── one page ─────────────────────────────────────────────────────────────

def _stop_walk(conn, steamid, st, problem):
    st.update(status=STOPPED, problem=problem, stopped_at=int(_now()))
    _put(conn, steamid, st)
    conn.commit()
    return {'ok': False, 'problem': problem, 'new_events': 0, 'sales_stored': 0, 'purchases_stored': 0}


def _total_of(data):
    try:
        return int(data.get('total_count'))
    except (TypeError, ValueError):
        return None


def _start_of(data, asked):
    raw = data.get('start')
    if raw in (None, ''):
        return asked
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def next_start(steamid):
    """The offset the next page is asked from: 0 for a new walk, else the
    cursor's offset by the last total_count, OVERLAP events early."""
    conn = _conn()
    try:
        st = _get(conn, steamid)
        cursor = _cursor(conn, steamid)
    finally:
        conn.close()
    if cursor is None:
        return 0
    return max(0, int(st.get('last_total') or 0) - cursor - OVERLAP)


def take_page(steamid, start, data):
    """Take one Market-history page asked from offset `start`: check that it
    joins what was read, add its new events to the ledger, and store its
    sales and purchases, all in one transaction. Never raises for what Steam
    sent: a page that doesn't line up stops the walk, with the reason.
    -> {ok, problem, new_events, sales_stored, purchases_stored}"""
    events = [e for e in (data.get('events') or []) if isinstance(e, dict)]
    total = _total_of(data)
    conn = _conn()
    try:
        st = _get(conn, steamid)
        if total is None:
            return _stop_walk(conn, steamid, st, "Steam's reply had no total_count, so the pages can't be placed")
        if _start_of(data, start) != start:
            return _stop_walk(conn, steamid, st, f"Steam answered from offset {data.get('start')}, "
                                                 f'not the {start} asked for')
        if st.get('total_at_start') is None:
            if start != 0:
                return _stop_walk(conn, steamid, st, 'a new walk must begin at the newest page')
            st.update(status=READING, total_at_start=total, walk_started_at=int(_now()),
                      anchor=event_key(events[0]) if events else None, pages=0,
                      sales_stored=0, purchases_stored=0, problem=None)
        t0 = st['total_at_start']
        cursor = _cursor(conn, steamid)
        cursor = t0 if cursor is None else cursor
        from steam import icons
        icons.harvest(data.get('assets'))            # the pictures phase (1.5.0): this page's pictures
        sales = _smarket.parse_sales(data, steamid)
        bought = _smarket.parse_purchases(data, steamid)
        kinds = {(s['listingid'], s['purchaseid']): 'sale' for s in sales}
        kinds.update({(p['listingid'], p['purchaseid']): 'purchase' for p in bought})
        lo_idx, hi_idx = total - start - len(events), total - 1 - start
        known = _ledger(conn, steamid, lo_idx, hi_idx)
        matched, new = 0, []
        for j, e in enumerate(events):
            idx = total - 1 - (start + j)
            if idx < 0:
                return _stop_walk(conn, steamid, st, f'Steam sent more events than its total_count ({total})')
            if idx >= t0:
                continue                        # newer than the walk's start: the daily sync's
            key = event_key(e)
            if idx >= cursor:
                if known.get(idx) != key:
                    return _stop_walk(conn, steamid, st, (
                        f"Steam's history no longer lines up with what was read (event {idx + 1} "
                        f'counted from the oldest has changed), so an event was added or removed '
                        f'below the newest page. Start over to read it again.'))
                matched += 1
                continue
            pair = (str(e.get('listingid')), str(e.get('purchaseid')))
            new.append((steamid, idx, key, kinds.get(pair, 'other'), pair[0], pair[1],
                        int(e.get('time_event') or 0) or None))
        if new:
            if cursor < t0 and matched == 0:
                return _stop_walk(conn, steamid, st, (
                    "a page didn't repeat any event already read, so it can't be joined to "
                    'the rest. Start over to read it again.'))
            if new[0][1] != cursor - 1:
                return _stop_walk(conn, steamid, st, f'a page began at event {new[0][1] + 1}, '
                                                     f'not {cursor} as asked')
        if not events and cursor > 0:
            return _stop_walk(conn, steamid, st, (
                f'Steam sent an empty page before the oldest event ({cursor} not read)'))
        conn.executemany('INSERT INTO market_backfill_events '
                         '(steamid, idx, event_key, kind, listingid, purchaseid, time_event) '
                         'VALUES (?,?,?,?,?,?,?)', new)
        new_s, new_p = _store_rows(conn, steamid, sales, bought)
        lowest = new[-1][1] if new else cursor
        st.update(last_total=total, pages=int(st.get('pages') or 0) + 1,
                  sales_stored=int(st.get('sales_stored') or 0) + new_s,
                  purchases_stored=int(st.get('purchases_stored') or 0) + new_p,
                  last_read_at=int(_now()))
        if lowest == 0:
            st['status'] = READ if t0 else COMPLETE
            if not t0:
                st.update(verified_at=int(_now()), total_at_verify=total)
        _put(conn, steamid, st)
        conn.commit()
        return {'ok': True, 'problem': None, 'new_events': len(new),
                'sales_stored': new_s, 'purchases_stored': new_p}
    finally:
        conn.close()


def verify_page(steamid, start, data):
    """The last page of a walk, read around the walk's first event (the
    anchor, idx T0 - 1): it must still be there, with the events below it as
    read, so nothing was added or removed inside the range while it was
    read. Writes nothing but the walk's state. -> 'complete', 'stopped', or
    'again' (the head moved more than a page since: ask again)."""
    events = [e for e in (data.get('events') or []) if isinstance(e, dict)]
    total = _total_of(data)
    conn = _conn()
    try:
        st = _get(conn, steamid)
        t0 = st['total_at_start']
        if total is None or _start_of(data, start) != start:
            _stop_walk(conn, steamid, st, "Steam's last page couldn't be placed")
            return STOPPED
        known = _ledger(conn, steamid, total - start - len(events), total - 1 - start)
        anchor = False
        for j, e in enumerate(events):
            idx = total - 1 - (start + j)
            if not 0 <= idx < t0:
                continue
            if known.get(idx) != event_key(e):
                _stop_walk(conn, steamid, st, (
                    f"Steam's history changed inside the part already read ({total - t0:+d} events "
                    f'since the walk began, but not all at the newest end). Start over to read it again.'))
                return STOPPED
            anchor = anchor or idx == t0 - 1
        st['last_total'] = total
        if not anchor:
            _put(conn, steamid, st)
            conn.commit()
            return 'again'
        st.update(status=COMPLETE, verified_at=int(_now()), total_at_verify=total, problem=None)
        _put(conn, steamid, st)
        conn.commit()
        return COMPLETE
    finally:
        conn.close()


# ── completeness, from local data only ───────────────────────────────────

def _ranges(present, t0):
    """The idx ranges in 0..t0-1 not in `present`, as 1-based positions
    counted from the oldest event."""
    out, run = [], None
    for i in range(t0):
        if i in present:
            if run:
                out.append(run)
                run = None
        elif run:
            run['to'] = i + 1
        else:
            run = {'from': i + 1, 'to': i + 1}
    if run:
        out.append(run)
    for r in out:
        r['events'] = r['to'] - r['from'] + 1
    return out


def completeness(steamid):
    """Does the store hold the whole history up to the walk's start? From
    local data, no Steam request: every idx from 0 to T0 - 1 read exactly
    once, and every event read as a sale or a purchase stored. `missing`
    lists the ranges not read (positions counted from the oldest event),
    `missing_rows` the sales and purchases read but not stored."""
    try:
        conn = _conn(create=False)
        try:
            st = _get(conn, steamid)
            rows = conn.execute('SELECT idx, kind, purchaseid, time_event FROM market_backfill_events '
                                'WHERE steamid=? ORDER BY idx', (steamid,)).fetchall()
            sold = {r['purchaseid'] for r in conn.execute(
                'SELECT purchaseid FROM market_sales WHERE steamid=?', (steamid,))}
            bought = {r['purchaseid'] for r in conn.execute(
                'SELECT purchaseid FROM market_purchases WHERE steamid=?', (steamid,))}
        finally:
            conn.close()
    except sqlite3.OperationalError:
        st, rows, sold, bought = {}, [], set(), set()
    t0 = st.get('total_at_start')
    kinds = {'sale': 0, 'purchase': 0, 'other': 0}
    missing_rows = []
    for r in rows:
        kinds[r['kind']] = kinds.get(r['kind'], 0) + 1
        if (r['kind'] == 'sale' and r['purchaseid'] not in sold) or (
                r['kind'] == 'purchase' and r['purchaseid'] not in bought):
            missing_rows.append({'event': r['idx'] + 1, 'kind': r['kind'], 'purchaseid': r['purchaseid'],
                                 'time_event': r['time_event']})
    present = {r['idx'] for r in rows}
    missing = _ranges(present, t0) if t0 is not None else []
    times = [r['time_event'] for r in rows if r['time_event']]
    whole = (t0 is not None and st.get('status') == COMPLETE and len(rows) == t0
             and not missing and not missing_rows)
    newer = (st['total_at_verify'] - t0) if whole and st.get('total_at_verify') is not None else None
    return {'steam_total_at_start': t0, 'read': len(rows), 'sales': kinds['sale'],
            'purchases': kinds['purchase'], 'other': kinds['other'],
            'missing': missing, 'missing_events': sum(m['events'] for m in missing),
            'missing_rows': missing_rows[:50], 'missing_rows_count': len(missing_rows),
            'oldest_ts': min(times) if times else None, 'newest_ts': max(times) if times else None,
            'steam_total_at_check': st.get('total_at_verify'), 'newer_since_start': newer,
            'complete': whole}


# ── reading, within the spare budget ─────────────────────────────────────

def _held_by_mode():
    """Why the mode holds it (Steam-off or Conserve), or None in Normal."""
    current = _fmode.mode()
    if current == _fmode.NORMAL:
        return None
    if current == _fmode.STEAM_OFF:
        return _fmode.off_message() or 'Steam-off: nothing is sent to Steam.'
    own = _fmode.override()
    why = ('Conserve, set by you' if own else
           'Conserve: ' + ' '.join(r['text'] for r in _fmode.automatic()['reasons']))
    return f'{why.rstrip(".")}. The older-history read waits for Normal.'


def allowance(now, run=None):
    """(pages it may read now, why none) -- the hour's spare budget only."""
    hour = _rlog.hour_of(now)
    if now - hour < SPEND_FROM_S:
        return 0, (f'it reads only in the second half of each clock hour, from '
                   f'{time.strftime("%H:%M", time.localtime(hour + SPEND_FROM_S))}')
    run = run or {}
    used_here = int(run.get('pages_in_hour') or 0) if run.get('hour') == hour else 0
    cap = PAGES_PER_HOUR - used_here
    if cap <= 0:
        return 0, f"this hour's {PAGES_PER_HOUR} pages are read"
    b = _budget.status('steam', now)
    line = int(math.ceil(b['budget'] * _fmode.LOW_BUDGET_SHARE))
    reserve = _reserve()
    spare = b['left'] - line - reserve
    if spare <= 0:
        return 0, (f"no spare Steam budget this hour: {b['used']} of {b['budget']} used, and it leaves "
                   f"{line} (Conserve's line) plus {reserve} (a Market history pass) for the jobs")
    return min(cap, spare), None


def _read_account(steamid, pages):
    """Read up to `pages` pages of one account's walk. -> {sent, reason,
    purchases_stored, sales_stored, new_events}"""
    out = {'sent': 0, 'reason': None, 'purchases_stored': 0, 'sales_stored': 0, 'new_events': 0}
    while out['sent'] < pages and not _STOP.is_set():
        st = account_state(steamid)
        status = st.get('status')
        if status in (COMPLETE, STOPPED):
            break
        if status == READ:
            start = max(0, int(st.get('last_total') or 0) - int(st['total_at_start']) - OVERLAP)
        else:
            start = next_start(steamid)
        if out['sent']:
            _sleep(PAGE_GAP_S)
        ok, data, reason = _smarket.fetch_sales_page(steamid, start=start)
        if reason not in ('no_session', 'held'):     # nothing was sent for these
            out['sent'] += 1
        if not ok:
            out['reason'] = reason
            break
        if status == READ:
            if verify_page(steamid, start, data) != 'again':
                break
            continue
        got = take_page(steamid, start, data)
        for k in ('purchases_stored', 'sales_stored', 'new_events'):
            out[k] += got[k]
        if not got['ok']:
            break
    return out


def _corrections():
    """The purchase-based price corrections, once, across every account,
    after storing. -> an error, or None."""
    try:
        from portfolio import corrections as _corr
        _corr.from_purchases()
    except Exception as e:
        err = f'{type(e).__name__}'
        _redact.log('MARKET-BACKFILL', f'purchase price-correction matching skipped: {err}')
        return err
    return None


def _save_run(**changes):
    conn = _conn()
    try:
        run = _get(conn, _RUN)
        run.update(changes)
        _put(conn, _RUN, run)
        conn.commit()
        return run
    finally:
        conn.close()


def run_state(create=True):
    try:
        conn = _conn(create)
        try:
            return _get(conn, _RUN)
        finally:
            conn.close()
    except sqlite3.OperationalError:
        if create:
            raise
        return {}


def run_once(now=None):
    """One look: read what the hour's spare budget allows, if the run may.
    Only a started run calls this (start()'s thread, or a test).
    -> {'finished': bool, 'held': why or None, 'read': pages, 'reason': ...}"""
    with _TICK_LOCK:
        now = _now() if now is None else now
        run = run_state()
        accounts = _accounts()
        if not accounts:
            why = ('No Steam account is signed in here, so there is nothing to read. '
                   'Sign in in Settings (Steam accounts).')
            _save_run(last={'at': int(now), 'held': why})
            return {'finished': True, 'held': why, 'read': 0, 'reason': None}
        todo = [a for a in accounts if account_state(a['steam_id64']).get('status') not in (COMPLETE, STOPPED)]
        if not todo:
            _save_run(state=FINISHED, finished_at=int(now), last={'at': int(now), 'read': 0})
            return {'finished': True, 'held': None, 'read': 0, 'reason': None}
        held = _held_by_mode()
        pages = 0
        if not held:
            pages, held = allowance(now, run)
        if held:
            _save_run(last={'at': int(now), 'held': held})
            return {'finished': False, 'held': held, 'read': 0, 'reason': None}
        hour = _rlog.hour_of(now)
        sent = purchases = 0
        reason = None
        for a in todo:
            got = _read_account(a['steam_id64'], pages - sent)
            sent += got['sent']
            purchases += got['purchases_stored']
            if got['reason']:
                reason = got['reason']
                break
            if sent >= pages:
                break
        before = int(run.get('pages_in_hour') or 0) if run.get('hour') == hour else 0
        changes = {'hour': hour, 'pages_in_hour': before + sent,
                   'last': {'at': int(now), 'read': sent, 'reason': reason,
                            'message': REASONS.get(reason) if reason else None}}
        if purchases:
            changes['corrections_error'] = _corrections()
        if reason == 'session_expired':
            changes.update(state=HALTED, stopped_at=int(now), stopped_by='session')
        left = [a for a in accounts if account_state(a['steam_id64']).get('status') not in (COMPLETE, STOPPED)]
        if not left and reason != 'session_expired':
            changes.update(state=FINISHED, finished_at=int(now))
        _save_run(**changes)
        return {'finished': not left or reason == 'session_expired', 'held': None,
                'read': sent, 'reason': reason}


# ── started automatically (this app), or by the Settings buttons ──────────

AUTO_KEY = 'backfill.auto'
_STOP = threading.Event()


def auto_enabled():
    """Settings' switch "Read the older Market history automatically": on
    unless turned off (the owner's decision for this app, 2026-10-01)."""
    return (_db.get_setting(AUTO_KEY) or '1') != '0'


def set_auto(on):
    _db.set_setting(AUTO_KEY, '1' if on else '0')
    if not on and run_state().get('state') == RUNNING:
        _save_run(state=HALTED, stopped_at=int(_now()), stopped_by='setting')
    elif on and not (run_state().get('state') == HALTED and run_state().get('stopped_by') == 'you'):
        start(by='setting')
    return status()


def on_sign_in(steamid=None):
    """A finished QR sign-in starts (or resumes) the read, unless the switch
    is off or the user pressed Stop."""
    if not auto_enabled():
        return None
    run = run_state()
    if run.get('state') == HALTED and run.get('stopped_by') == 'you':
        return None
    return start(by='sign_in')


def start(again=False, by='button'):
    """Start / Continue: the scheduler then reads until every account's walk
    is complete (or stopped), or until Stop. `again` starts the walks that
    stopped over from the newest page, forgetting only their ledger -- never
    a stored sale or purchase. -> status()"""
    if again:
        conn = _conn()
        try:
            for row in conn.execute('SELECT steamid, state FROM market_backfill WHERE steamid<>?',
                                    (_RUN,)).fetchall():
                if (json.loads(row['state'] or '{}') or {}).get('status') == STOPPED:
                    conn.execute('DELETE FROM market_backfill_events WHERE steamid=?', (row['steamid'],))
                    conn.execute('DELETE FROM market_backfill WHERE steamid=?', (row['steamid'],))
            conn.commit()
        finally:
            conn.close()
    _STOP.clear()
    if run_state().get('state') != RUNNING:
        _save_run(state=RUNNING, started_at=int(_now()), by=by, stopped_at=None, stopped_by=None,
                  finished_at=None)
    return status()


def stop():
    """Stop: the read ends after the page it is reading; the cursor stays.
    It does not start again by itself until Continue."""
    _STOP.set()
    if run_state().get('state') == RUNNING:
        _save_run(state=HALTED, stopped_at=int(_now()), stopped_by='you')
    return status()


def tick(now=None):
    """The scheduler's look (core/scheduler.py): a running read reads what
    the hour allows. -> run_once()'s answer, or None when not running."""
    if run_state().get('state') != RUNNING:
        return None
    return run_once(now)


def status():
    """Everything Settings and the progress card show, from local data only."""
    run = run_state(create=False)
    state = run.get('state') or IDLE
    labels = {a['steam_id64']: a.get('profile_label') for a in _accounts()}
    try:
        conn = _conn(create=False)
        try:
            stored = [r['steamid'] for r in conn.execute(
                'SELECT steamid FROM market_backfill WHERE steamid<>?', (_RUN,))]
        finally:
            conn.close()
    except sqlite3.OperationalError:
        stored = []
    out = []
    for sid in list(labels) + [s for s in stored if s not in labels]:
        st = account_state(sid, create=False)
        total = st.get('total_at_start')
        out.append({'steamid': sid, 'label': labels.get(sid), 'status': st.get('status') or 'not_started',
                    'problem': st.get('problem'), 'pages': st.get('pages') or 0,
                    'pages_total': (max(1, math.ceil(total / PAGE_SIZE)) if total is not None else None),
                    'sales_stored': st.get('sales_stored') or 0,
                    'purchases_stored': st.get('purchases_stored') or 0,
                    'completeness': completeness(sid)})
    return {'run': {**run, 'state': state}, 'accounts': out, 'auto': auto_enabled(),
            'rules': {'pagesPerHour': PAGES_PER_HOUR, 'pageSize': PAGE_SIZE,
                      'fromMinute': SPEND_FROM_S // 60, 'overlap': OVERLAP}}
