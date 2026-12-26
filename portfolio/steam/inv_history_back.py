"""steam/inv_history_back.py -- Steam's inventory history read further back,
slowly (the Changes rework, step 6, 20 Oct 2026).

The Timeline shows what Steam's inventory history says (trades, openings,
trade-ups, drops). The everyday read (steam/inv_history.sync_history) takes
the newest pages only, so the history starts when this app first read it.
This job walks each signed-in account's history back from the newest page to
the first, a page or two at a time, keeping its place (Steam's own cursor)
in app_settings, until Steam says there is no older page.

Polite by construction: it reads only what the hour's spare Steam budget
allows, by the same allowance as the older Market history read
(steam/market_backfill.allowance: the second half of each hour, past
Conserve's line and a Market history pass), never in Conserve or Steam-off,
at most PAGES_PER_RUN pages a run, and through steam/authfetch.py like every
signed-in read (so it waits while "Read my signed-in Steam pages by
themselves" is off, and on any wait Steam asks for). Pages it already has
are stored again harmlessly (inv_history.store_events skips known events).
"""
import json

from core import clock, db, scheduler
from steam import accounts, inv_history

EVERY_S = 15 * 60
PAGES_PER_RUN = 2
KEY = 'invhistory.back.{sid}'
RUN_KEY = 'invhistory.back.run'


def _now():
    return int(clock.now())


def state(steamid):
    """{cursor, done, pages, stored, oldest, reason}"""
    return json.loads(db.get_setting(KEY.format(sid=steamid)) or '{}')


def _save(steamid, st):
    db.set_setting(KEY.format(sid=steamid), json.dumps(st))


def _oldest(steamid):
    conn = db.connect()
    try:
        return conn.execute('SELECT MIN(event_ts) FROM inv_events WHERE steamid=?', (steamid,)).fetchone()[0]
    finally:
        conn.close()


def run_once(now=None):
    """One look. -> {read, held, accounts: {sid: state}}"""
    from steam import market_backfill as mb
    now = int(now or _now())
    todo = [sid for sid in accounts.active_steamids() if not state(sid).get('done')]
    if not todo:
        return {'read': 0, 'held': None, 'accounts': {}}
    held = mb._held_by_mode()
    pages = 0
    run = json.loads(db.get_setting(RUN_KEY) or '{}')
    if not held:
        pages, held = mb.allowance(now, run)
    if held:
        return {'read': 0, 'held': held, 'accounts': {}}
    pages = min(pages, PAGES_PER_RUN)
    read, out = 0, {}
    for sid in todo:
        st = state(sid)
        while read < pages and not st.get('done'):
            ok, data, reason, message = inv_history.fetch_page(sid, st.get('cursor'))
            if not ok:
                st['reason'] = reason
                break
            read += 1
            evs = inv_history.parse_page(data.get('html') or '')
            st['stored'] = int(st.get('stored') or 0) + inv_history.store_events(sid, evs)
            st['pages'] = int(st.get('pages') or 0) + 1
            st['cursor'] = data.get('cursor')
            st['reason'] = None
            if not st['cursor']:
                st['done'] = True
        st['oldest'] = _oldest(sid)
        st['at'] = now
        _save(sid, st)
        out[sid] = st
        if read >= pages or st.get('reason'):
            break
    hour = now - now % 3600
    used = int(run.get('pages_in_hour') or 0) if run.get('hour') == hour else 0
    db.set_setting(RUN_KEY, json.dumps({'hour': hour, 'pages_in_hour': used + read}))
    return {'read': read, 'held': None, 'accounts': out}


def overview():
    """For the Timeline: per account, how far back the history is read."""
    out = {}
    for sid in accounts.active_steamids():
        st = state(sid)
        out[sid] = {'done': bool(st.get('done')), 'oldest': st.get('oldest') or _oldest(sid), 'pages': st.get('pages') or 0}
    return out


def job():
    return run_once()


scheduler.register('steam.invhistory_back', EVERY_S, job)
