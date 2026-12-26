"""steam/jobs.py -- the scheduled Steam work (core/scheduler.py):

  steam.renew     every 30 min: steam/auth.renew_due() -- fresh cookies
                  before they run out or after a page refused them;
  steam.market    looks every 10 min; each signed-in account's newest Market
                  history is read once a day (market_account.sync_sales),
                  then the purchase-based price corrections are proposed;
  steam.backfill  every 10 min: the older-history read's tick (spare budget
                  only, held in Conserve and Steam-off);
  steam.tokens    looks every 10 min; each account's token purchases and
                  redemptions are read once a day (steam/tokens.py), then
                  the token-based price corrections are proposed.

A held read (Steam-off, a wait, the budget) is tried again at the next look,
not a day later.
"""
from core import clock, db, fetch_mode, scheduler
from portfolio import corrections
from steam import accounts, auth, market_account, market_backfill, sessions

DAY = 86400


def _last(steamid):
    return float(db.get_setting(f'market.daily.{steamid}') or 0)


def _auto_off():
    """A job (not a button) while signed-in background reads are switched off."""
    from steam import authfetch
    return authfetch.background_held()


def renew():
    if _auto_off():                      # nothing reads signed-in pages by itself: no renewal needed
        from steam import authfetch
        return {'held': authfetch.AUTO_OFF_TEXT}
    return auth.renew_due()


def market_daily(now=None, force=False):
    now = clock.now() if now is None else now
    if _auto_off():
        from steam import authfetch
        return {'held': authfetch.AUTO_OFF_TEXT, 'accounts': []}
    if fetch_mode.steam_off():
        return {'held': fetch_mode.off_message(), 'accounts': []}
    signed = sessions.load_sessions()
    out, stored = [], 0
    for sid in accounts.active_steamids():
        if sid not in signed or (not force and now - _last(sid) < DAY):
            continue
        auth.renew_due()
        r = market_account.sync_sales(sid)
        if r['reason'] != 'held':
            db.set_setting(f'market.daily.{sid}', int(now))
        stored += r['purchases_stored'] + r['stored']
        out.append({'steamid': sid, **r})
    if stored:
        corrections.from_purchases()
        from portfolio import confirmations
        confirmations.refresh()          # a sale or purchase may explain an inventory change
    return {'accounts': out}


def backfill():
    if _auto_off():
        from steam import authfetch
        return {'held': authfetch.AUTO_OFF_TEXT}
    return market_backfill.tick()


def tokens_daily(now=None, force=False):
    from portfolio import tokens as ptokens
    from steam import tokens as stokens
    now = clock.now() if now is None else now
    if _auto_off():
        from steam import authfetch
        return {'held': authfetch.AUTO_OFF_TEXT, 'accounts': []}
    if fetch_mode.steam_off():
        return {'held': fetch_mode.off_message(), 'accounts': []}
    signed = sessions.load_sessions()
    out = []
    for sid in accounts.active_steamids():
        last = float(db.get_setting(f'tokens.daily.{sid}') or 0)
        if sid not in signed or (not force and now - last < DAY):
            continue
        auth.renew_due()
        r = stokens.sync_account(sid)
        if 'held' not in (r['purchases']['reason'], r['redemptions']['reason']):
            db.set_setting(f'tokens.daily.{sid}', int(now))
        out.append(r)
    proposed = ptokens.propose() if out else None
    return {'accounts': out, 'proposed': proposed}


scheduler.register('steam.renew', 30 * 60, renew)
scheduler.register('steam.market', 10 * 60, market_daily)
scheduler.register('steam.backfill', market_backfill.TICK_S, backfill)
scheduler.register('steam.tokens', 10 * 60, tokens_daily)


INVENTORY_HEADROOM = 0.5     # the daily read waits for at least half of the hour's Steam budget


def inventory_daily(now=None):
    """Merged app (owner, Q16): each signed-in account's inventory is read once a
    day by itself. Registered LAST (app/pf_bridge.py), so it runs after every
    other job; only in Normal mode and only while at least INVENTORY_HEADROOM of
    this hour's Steam budget is left, so it never competes with the page's own
    reads. A held read is tried again at the next look."""
    from core import budget
    from portfolio import holdings
    now = clock.now() if now is None else now
    if fetch_mode.mode(now) != fetch_mode.NORMAL:
        return {'held': f'fetch mode is {fetch_mode.LABELS[fetch_mode.mode(now)]}, not Normal', 'accounts': []}
    out = []
    # every account, signed in or public-only (merged app, Q21): a read it may
    # not make signed in uses the tracker's recent public read instead, when
    # there is one (steam/inventory.SHARED_READ), so it often costs nothing
    for sid in accounts.active_steamids():
        if now - float(db.get_setting(f'inventory.daily.{sid}') or 0) < DAY:
            continue
        b = budget.status('steam', now)
        if b and b['left'] < b['budget'] * INVENTORY_HEADROOM:
            return {'held': f"waiting for budget headroom: {b['left']} of {b['budget']} Steam requests left "
                            f"this hour", 'accounts': out}
        r = holdings.sync_account(sid)
        if r.get('ok'):
            db.set_setting(f'inventory.daily.{sid}', int(now))
        out.append({'steamid': sid, 'ok': r.get('ok'), 'count': r.get('count'), 'message': r.get('message')})
    return {'accounts': out}


def prices():
    """Steam as a price source (v1.2): a few held items an hour, spare budget only."""
    from steam import prices as sprices
    return sprices.tick()


scheduler.register('steam.prices', 10 * 60, prices)


# ── a read soon after a trade (2 Nov 2026, the trade-detection round) ────
# The inventory is read once a day (inventory_daily), so a trade showed up to
# a day late (and, before the trade-protected context was read, 7 days). An
# offer seen ACCEPTED (steam/trade_offers.py, every 2 minutes) or a gift
# accepted by itself asks for that account's trade history and inventory soon
# (and the other account's, when the trade was between your own two). At most
# once per AFTER_TRADE_GAP_S per account, only in Normal mode and with
# AFTER_TRADE_HEADROOM of this hour's Steam budget left; a held read waits
# for the next look, for up to AFTER_TRADE_GIVE_UP_S, then the daily read
# takes over.
AFTER_TRADE_DELAY_S = 60          # Steam takes a moment to put the items in place
AFTER_TRADE_GAP_S = 10 * 60
AFTER_TRADE_HEADROOM = 0.2
# 5 Nov 2026 (D17 second pass): one account's read costs about 3 budgeted
# Steam requests (inventory + trade-protected part, one page each up to 2,000
# items; one inventory-history page) and a sign-in renewal may add one. The
# read goes once that much is left (it used to need 20% of the hour, 6 of 30,
# and the 4 Nov restart's sign-in renewals took the reserve below that, so the
# read waited 35 minutes for the next hour anyway).
READ_COST = 4
AFTER_TRADE_GIVE_UP_S = 2 * 3600
SOON_KEY = 'inventory.soon.%s'
DONE_KEY = 'inventory.after_trade.%s'


def read_soon(steamids, now=None, why='trade'):
    """Ask for a read of these accounts (yours only) after a trade."""
    import json
    now = int(clock.now() if now is None else now)
    own = set(accounts.active_steamids())
    for sid in {s for s in steamids if s in own}:
        if not db.get_setting(SOON_KEY % sid):
            db.set_setting(SOON_KEY % sid, json.dumps({'asked': now, 'why': why}))


START_FRESH_S = 30 * 60


def on_start(now=None):
    """3 Nov 2026: right after the app starts (an update, a restart) every
    account not read in the last START_FRESH_S is read again soon, through the
    same path as after a trade (budget, Normal mode, gap). Before, an update
    waited for the daily timer: on 2 Nov the first read with the
    trade-protected items came 2 hours after the update. -> the steamids asked."""
    from portfolio import holdings
    now = int(clock.now() if now is None else now)
    ask = []
    for sid in accounts.active_steamids():
        inv = holdings.last_read(sid) or {}
        if now - float(inv.get('at') or 0) >= START_FRESH_S:
            ask.append(sid)
    if ask:
        read_soon(ask, now=now, why='start')
    return ask


def next_read(steamid, now=None):
    """When this account's inventory is read next by itself: the epoch, or None
    (not in Normal mode, so no read is due by itself)."""
    import json
    now = int(clock.now() if now is None else now)
    raw = db.get_setting(SOON_KEY % steamid)
    if raw:
        try:
            ask = json.loads(raw)
            return max(now, int(ask['asked']) + AFTER_TRADE_DELAY_S)
        except (ValueError, KeyError, TypeError):
            pass
    last = float(db.get_setting(f'inventory.daily.{steamid}') or 0)
    return max(now, int(last + DAY)) if last else now


def after_trade(now=None):
    import json
    from core import budget
    from portfolio import holdings
    from steam import trade_history
    now = int(clock.now() if now is None else now)
    out = []
    for sid in accounts.active_steamids():
        raw = db.get_setting(SOON_KEY % sid)
        if not raw:
            continue
        try:
            ask = json.loads(raw)
        except ValueError:
            ask = {'asked': now}
        if now - ask['asked'] > AFTER_TRADE_GIVE_UP_S:
            db.set_setting(SOON_KEY % sid, '')
            out.append({'steamid': sid, 'gave_up': True})
            continue
        if now - ask['asked'] < AFTER_TRADE_DELAY_S or \
                now - float(db.get_setting(DONE_KEY % sid) or 0) < AFTER_TRADE_GAP_S:
            continue
        if fetch_mode.mode(now) != fetch_mode.NORMAL:
            out.append({'steamid': sid, 'held': 'fetch mode'})
            continue
        b = budget.status('steam', now)
        if b and b['left'] < READ_COST:
            out.append({'steamid': sid, 'held': 'budget'})
            continue
        th = trade_history.sync_account(sid, now=now)      # first, so the refresh has the trade's asset ids
        r = holdings.sync_account(sid)
        hist = _history_if_due(sid, now) if r.get('ok') else None
        db.set_setting(DONE_KEY % sid, now)
        if r.get('ok'):
            db.set_setting(SOON_KEY % sid, '')
            db.set_setting(f'inventory.daily.{sid}', now)    # it counts as that day's read
        out.append({'steamid': sid, 'ok': r.get('ok'), 'count': r.get('count'), 'trades': th.get('stored'),
                    'message': r.get('message'), 'history': (hist or {}).get('stored')})
    return {'accounts': out}


HISTORY_DUE_S = 6 * 3600


def _history_if_due(sid, now):
    """3 Nov 2026: after a start-up or after-trade read, Steam's inventory
    history too when it was not read (by this code: it keeps the newest row)
    in the last HISTORY_DUE_S. Before, it was read only when the inventory read
    found changes, so after an update the history check had nothing new to go
    on. Usually one page (it stops at a page it already has)."""
    from steam import inv_history
    h = inv_history.last_read(sid) or {}
    if 'newest' in h and now - float(h.get('at') or 0) < HISTORY_DUE_S:
        return None
    return inv_history.sync_history(sid)


scheduler.register('steam.after_trade', 60, after_trade)

# 4 Nov 2026 (D17): while an account read waits (after a start or a trade),
# the last AFTER_TRADE_HEADROOM of the hour's Steam budget is kept for it, so
# price lookups can no longer spend the hour first and push the read into the
# next one. The read's own requests (inventory, inventory history, sign-in)
# may still use it; trade history goes to the Web API, which has no budget.
READ_FAMILIES = ('inventory', 'invhistory', 'sign_in')


def _waiting(now=None):
    """The active accounts whose read after a start or a trade still waits."""
    import json
    now = int(clock.now() if now is None else now)
    out = []
    for sid in accounts.active_steamids():
        raw = db.get_setting(SOON_KEY % sid)
        if not raw:
            continue
        try:
            asked = int(json.loads(raw).get('asked') or now)
        except (ValueError, AttributeError, TypeError):
            asked = now
        if now - asked <= AFTER_TRADE_GIVE_UP_S:
            out.append(sid)
    return out


def read_reserve():
    import math
    from core import budget
    if not _waiting():
        return 0
    b = budget.status('steam')
    n = len(_waiting())
    return max(math.ceil(b['budget'] * AFTER_TRADE_HEADROOM), (READ_COST + 1) * n) if b else 0


def _register_reserve():
    from core import budget
    budget.reserve_for('steam', READ_FAMILIES, read_reserve)


_register_reserve()


# ── what each account's syncing last did, in plain words (2 Nov 2026) ────
STALE_S = 26 * 3600
_REASONS = {'session_expired': 'Steam asked for this account to be signed in again',
            'held': 'it was held back', 'rate_limited': 'Steam asked the app to wait',
            'network_error': "Steam couldn't be reached", 'http_error': 'Steam answered with an error',
            'unexpected_reply': 'Steam answered something unexpected', 'no_session': 'this account is not signed in',
            'unavailable': 'Steam answered with an error', 'private': 'the inventory is private',
            'network': "Steam couldn't be reached"}


def sync_status(steamid, signed_in, needs_signin, now=None):
    """-> {state, lines, protected, soon}: state is ok | syncing | delayed |
    attention | sign_in; each line {level: ok|warn|bad, text}. Local data only."""
    import json
    import time
    from portfolio import holdings
    from steam import inv_history, trade_history
    now = int(clock.now() if now is None else now)
    lines, state = [], 'ok'

    def say(level, text):
        lines.append({'level': level, 'text': text})

    inv = holdings.last_read(steamid)
    if needs_signin and signed_in:
        state = 'sign_in'
        say('bad', "Sign in again: until then the app can't see new trades on this account, or items "
                   'received in a trade in the last 7 days. What it already has stays as it is.')
    if not inv:
        if not db.get_setting(SOON_KEY % steamid):
            nxt = next_read(steamid, now)
            say('warn', 'Not read since this update. The next read is ' + (
                'within minutes.' if nxt - now < 3600 else time.strftime('at %H:%M on %a %-d %b.', time.localtime(nxt))))
    else:
        age = now - inv['at']
        if age > STALE_S:
            state = 'delayed' if state == 'ok' else state
            say('warn', f"Last read {age // 3600} hours ago: Steam hasn't been read since. Figures are from then.")
        if inv.get('protected_read'):
            n = inv.get('protected') or 0
            say('ok', f"Read {inv.get('count')} items, {n} of them received in a trade and still trade-protected"
                      if n else f"Read {inv.get('count')} items (none trade-protected)")
        elif inv.get('protected_reason') == 'not_signed_in':
            state = 'attention' if state == 'ok' else state
            say('warn', 'Items received in a trade in the last 7 days are not seen: Steam shows them only to '
                        "the account's owner, and this read was not signed in" + (
                            ' (turn on "Read my signed-in Steam pages by themselves", or press Refresh).'
                            if signed_in else '. Sign this account in to see them.'))
        else:
            state = 'attention' if state == 'ok' else state
            say('warn', "Steam wouldn't show the trade-protected items this time "
                        f"({_REASONS.get(inv.get('protected_reason'), inv.get('protected_reason') or 'no answer')}). "
                        'The ones already seen are kept as they were; the next read tries again.')
    h = inv_history.last_read(steamid)
    if h and not h.get('ok'):
        state = 'attention' if state == 'ok' else state
        say('warn', "Steam's own inventory history wasn't read: "
                    f"{_REASONS.get(h.get('reason'), h.get('reason') or 'no answer')}. Reasons for changes may be missing.")
    elif h and h.get('pages') and not h.get('seen'):
        state = 'attention' if state == 'ok' else state
        say('warn', "Steam's inventory history came back with nothing the app could read. Reasons for changes "
                    'may be missing.')
    elif h and h.get('undated'):
        say('warn', f"{h['undated']} of Steam's history rows had a date the app couldn't read.")
    if h and h.get('ok') and 'newest' in h:          # 3 Nov: a read saved by older code has no newest row: unknown, not "nothing"
        latest = _latest_trade(steamid)
        newest = h.get('newest')
        if latest and h.get('at', 0) > latest + 600 and (not newest or latest > newest + 3600):
            # 3 Nov 2026: Steam answered, but its history ends before a trade
            # this account accepted (reddead70000: nothing after 26 Oct, trades
            # accepted 28 Oct-1 Nov; Steam's side, the app's request is the
            # same for both accounts). Trades themselves come from Steam's
            # trade history, so the gap only matters while a change since
            # that row still waits for an answer.
            waiting = _open_changes_since(steamid, newest or 0)
            if waiting:
                state = 'attention' if state == 'ok' else state
                say('warn', "Steam's inventory history shows nothing after "
                            f"{_day(newest) if newest else 'any date'}, though a trade was accepted on "
                            f"{_day(latest)}: {waiting} change{'s' if waiting != 1 else ''} since then "
                            f"{'are' if waiting != 1 else 'is'} waiting for an answer in Changes.")
            else:
                say('ok', "Inventory history read: Steam's list stops at "
                          f"{_day(newest) if newest else 'no date'} (later trades come from Steam's trade "
                          'history; nothing is waiting for an answer)')
        elif newest:
            say('ok', f"Inventory history read (newest row {_day(newest)})")
    t = trade_history.last_read(steamid)
    if t and not t.get('ok') and not t.get('held'):
        state = 'attention' if state == 'ok' else state
        say('warn', f"Steam's trade history wasn't read: {t.get('message')}.")
    elif t and t.get('ok'):
        say('ok', f"Trade history read ({t.get('total') if t.get('total') is not None else t.get('trades')} trades "
                  'on Steam)')
    soon = None
    raw = db.get_setting(SOON_KEY % steamid)
    if raw:
        try:
            soon = json.loads(raw).get('asked')
        except ValueError:
            soon = None
        if soon:
            state = 'syncing' if state == 'ok' else state
            why = (json.loads(raw).get('why') if raw.startswith('{') else None)
            say('ok', 'The app was just started or updated: this account is read again within about 15 minutes.'
                if why == 'start' else 'A trade was accepted: this account is read again within minutes.')
            held = _held_for_budget()
            if held:
                say('ok', held)
    return {'state': state, 'lines': lines, 'protected': (inv or {}).get('protected') or 0, 'soon': soon}


def _held_for_budget(now=None):
    """Why a waiting read cannot go yet for want of Steam budget, or None.
    The reserve keeps price lookups out of the last part of the hour, but an
    hour already spent before the start (or by sign-in) still makes it wait."""
    from core import budget, backoff
    b = budget.status('steam', now)
    if not b or b['left'] >= READ_COST:
        return None
    return (f"Waiting for Steam: this hour's requests are nearly used up, so the read goes after "
            f"{backoff.clock_time(b['resetsAt'])}.")


def _day(ts):
    import time
    return time.strftime('%-d %b %H:%M', time.localtime(ts))


def _open_changes_since(steamid, since):
    """How many changes noticed after `since` still wait for an answer (the
    rows Changes asks about: gone / never seen / unregistered, open or auto)."""
    conn = db.connect()
    try:
        return conn.execute("SELECT COUNT(*) FROM inventory_changes WHERE steamid=? AND noticed_at>? "
                            "AND change IN ('gone','never_seen','unregistered') AND status IN ('open','auto')",
                            (steamid, int(since))).fetchone()[0]
    finally:
        conn.close()


def _latest_trade(steamid):
    """When this account last accepted a trade, from the offers seen and
    Steam's trade history (local rows only), or None."""
    conn = db.connect()
    try:
        a = conn.execute('SELECT MAX(time_updated) FROM trade_offers WHERE steamid=? AND state=3',
                         (steamid,)).fetchone()[0]
        b = conn.execute('SELECT MAX(time_init) FROM steam_trades WHERE steamid=? AND status=3',
                         (steamid,)).fetchone()[0]
    finally:
        conn.close()
    return max(a or 0, b or 0) or None


# ── telling you when syncing needs you (2 Nov 2026) ──────────────────────
# Scenario D of the overhaul: an expired sign-in (or a part of Steam that
# keeps failing) must not wait to be noticed in Settings. Every HEALTH_EVERY_S
# each account's sync_status is looked at; the same problem twice in a row (a
# single network blip is not one) becomes one pop-up alert, at most once a
# week for the same words. Local data only; nothing is sent.
HEALTH_EVERY_S = 15 * 60
ISSUE_KEY = 'sync.issue.%s'


def health(now=None):
    import hashlib
    from portfolio import alerts
    now = int(clock.now() if now is None else now)
    out = []
    for a in accounts.list_accounts():
        s = a.get('sync') or {}
        bad = [ln['text'] for ln in s.get('lines') or [] if ln['level'] in ('warn', 'bad')]
        issue = (s.get('state') + ':' + ' | '.join(bad)) if s.get('state') in ('sign_in', 'attention') and bad else ''
        before = db.get_setting(ISSUE_KEY % a['steamid']) or ''
        db.set_setting(ISSUE_KEY % a['steamid'], issue)
        if not issue or issue != before:
            continue
        ref = f"{a['steamid']}:{hashlib.sha1(issue.encode()).hexdigest()[:12]}:{now // (7 * 86400)}"
        name = a.get('account_name') or a['steamid']
        title = (f'{name}: sign in again' if s['state'] == 'sign_in' else f"{name}: Steam syncing needs a look")
        if alerts.add('sync', ref, title, ' '.join(bad) + ' Settings -> Steam accounts has the details.',
                      steamid=a['steamid'], detail={'state': s['state']}):
            out.append(a['steamid'])
    return {'alerted': out}


scheduler.register('steam.health', HEALTH_EVERY_S, health)
