"""core/fetch_mode.py -- three fetch modes for Steam: Normal, Conserve and
Steam-off.

Adapted from Track2's steam/fetch_mode.py (R13), see VENDORED.md. The app
moves itself into a gentler mode when Steam pushes back, and back again when
it recovers; the user can override it in Settings.

WHAT EACH MODE DOES HERE
  Normal     the schedules: the daily Market history read, the paced
             backfill, the daily Tokens read, inventory reads on request.
  Conserve   background jobs that only use spare budget (the Market history
             backfill) are held; daily reads and buttons still fetch.
  Steam-off  nothing is sent to Steam, by a job or a button: core/http.py
             answers SKIPPED with off_message(). Marketplaces carry on.

THE AUTOMATIC MODE is decided on every ask from state already persisted
(core/backoff.py's waits, core/budget.py's hour), so a restart changes
nothing:
  Steam-off  while Steam has asked for a wait of STEAM_OFF_WAIT_S or more,
             until it ends.
  Conserve   while a Steam wait is running or ended less than
             CONSERVE_AFTER_WAIT_S ago (a success deletes the wait), or while
             LOW_BUDGET_SHARE or less of this hour's Steam budget is left.
  Normal     otherwise.

Dropped from Track2: the BACKGROUND_NETWORK development marker (a friend's
fresh install fetches; this PC runs with TRACK2P_FAKE_STEAM instead), the
price breaker (no Steam price lookups here), the per-machine override (this
DB never travels), and the Trending/scan-interval knobs.
"""
import json

from core import backoff, budget, clock, db

NORMAL, CONSERVE, STEAM_OFF = 'normal', 'conserve', 'steam_off'
MODES = (NORMAL, CONSERVE, STEAM_OFF)
LABELS = {NORMAL: 'Normal', CONSERVE: 'Conserve', STEAM_OFF: 'Steam-off'}

STEAM_OFF_WAIT_S = 3600
CONSERVE_AFTER_WAIT_S = 2 * 3600
LOW_BUDGET_SHARE = 0.25

OVERRIDE_KEY = 'fetch_mode.override'
SOURCE = 'steam'
FAMILY_NAMES = {'inventory': 'Steam inventory', 'sign_in': 'Steam sign-in', 'market': 'Steam Market history',
                'tokens': 'Steam Tokens pages', 'renew': 'Steam sign-in renewal', 'price': 'Steam Market prices',
                'price_history': 'Steam Market price history',
                # merged app: the tracker's own Steam traffic, through the same seam
                'search': 'Steam Market search (trending lists)', 'resolve': 'Steam profile lookup',
                'other': 'Steam (other)', 'invhistory': 'Steam inventory history'}


def _span(seconds):
    s = int(seconds)
    return f'{s // 3600} h' if s % 3600 == 0 else f'{s // 60} min'


def _names(families):
    return ', '.join(FAMILY_NAMES.get(f, f) for f in sorted(set(families)))


def _waits():
    """Steam's rows, running or ended: [(family, until_ts, set_at)]."""
    try:
        conn = db.connect()
        try:
            rows = conn.execute('SELECT family, until_ts, set_at FROM provider_backoff WHERE source=?',
                                (SOURCE,)).fetchall()
        finally:
            conn.close()
    except Exception:
        return []
    return [(r['family'], float(r['until_ts']), float(r['set_at'])) for r in rows]


def _long_waits(now, waits=None):
    return [(f, u) for f, u, s in (_waits() if waits is None else waits)
            if u > now and u - s >= STEAM_OFF_WAIT_S]


def _decided(mode, reasons):
    ends = [r['until'] for r in reasons if r.get('until')]
    return {'mode': mode, 'label': LABELS[mode], 'reasons': reasons,
            'until': max(ends) if ends and len(ends) == len(reasons) else None}


def automatic(now=None):
    """{'mode', 'label', 'reasons': [{'code', 'text', 'until'}], 'until'}."""
    now = clock.now() if now is None else now
    waits = _waits()
    long_ = _long_waits(now, waits)
    if long_:
        end = max(u for _, u in long_)
        return _decided(STEAM_OFF, [{'code': 'long_wait', 'until': end, 'text': (
            f'Steam asked us to wait until {backoff.clock_time(end, now)} '
            f'({_names(f for f, _ in long_)}). A wait of {_span(STEAM_OFF_WAIT_S)} or more '
            f'turns Steam-off on until it ends.')}])
    reasons = []
    recent = [(f, u) for f, u, _ in waits if u > now - CONSERVE_AFTER_WAIT_S]
    if recent:
        end = max(u for _, u in recent)
        back = end + CONSERVE_AFTER_WAIT_S
        asked = (f'Steam asked us to wait until {backoff.clock_time(end, now)}' if end > now
                 else 'Steam asked us to wait')
        reasons.append({'code': 'wait', 'until': back, 'text': (
            f'{asked} ({_names(f for f, _ in recent)}). Conserve lasts until '
            f'{_span(CONSERVE_AFTER_WAIT_S)} after a wait ends ({backoff.clock_time(back, now)}), '
            f'or until Steam answers again.')})
    try:
        b = budget.status(SOURCE, now)
    except Exception:
        b = None
    if b and b['left'] <= b['budget'] * LOW_BUDGET_SHARE:
        share = f'{int(LOW_BUDGET_SHARE * 100)}%'
        text = (f'The hourly Steam budget is set to 0 in Settings: Conserve while {share} or less is left.'
                if b['budget'] <= 0 else
                f"{b['used']} of this hour's {b['budget']} Steam requests are used, {b['left']} left. "
                f"Conserve while {share} or less is left, until the budget resets at "
                f"{backoff.clock_time(b['resetsAt'], now)}.")
        reasons.append({'code': 'budget', 'until': b['resetsAt'], 'text': text})
    if reasons:
        return _decided(CONSERVE, reasons)
    left = f", and {b['left']} of this hour's {b['budget']} Steam requests are left" if b else ''
    return _decided(NORMAL, [{'code': 'clear', 'until': None, 'text': (
        f'Steam is not pushing back: no Steam wait now or in the last {_span(CONSERVE_AFTER_WAIT_S)}{left}.')}])


def override():
    try:
        raw = db.get_setting(OVERRIDE_KEY)
    except Exception:
        return None
    if not raw:
        return None
    try:
        o = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(o, dict) or o.get('mode') not in MODES:
        return None
    return {'mode': o['mode'], 'setAt': o.get('setAt')}


def set_override(mode):
    """'normal' | 'conserve' | 'steam_off' (or 'steam-off'); '', 'auto' or
    'automatic' clears it."""
    text = str(mode or '').strip().lower().replace('-', '_')
    if text in ('', 'auto', 'automatic'):
        stored = ''
    elif text in MODES:
        stored = json.dumps({'mode': text, 'setAt': int(clock.now())}, separators=(',', ':'))
    else:
        return {'ok': False, 'error': 'The fetch mode must be automatic, normal, conserve or steam_off.'}
    db.set_setting(OVERRIDE_KEY, stored)
    return {'ok': True, 'fetchMode': status()}


def mode(now=None):
    own = override()
    return own['mode'] if own else automatic(now)['mode']


OVERRIDE_OFF_TEXT = ('Steam-off, set by you: nothing is sent to Steam. Set the fetch mode back to '
                     'automatic in Settings to fetch again.')


def off_message(now=None):
    """What a held button or job says while Steam-off is on, or None. Cheap:
    never reads the budget."""
    own = override()
    if own:
        return OVERRIDE_OFF_TEXT if own['mode'] == STEAM_OFF else None
    now = clock.now() if now is None else now
    long_ = _long_waits(now)
    if not long_:
        return None
    end = max(u for _, u in long_)
    return (f'Steam-off until {backoff.clock_time(end, now)}: Steam asked us to wait '
            f'{_span(STEAM_OFF_WAIT_S)} or more ({_names(f for f, _ in long_)}), so nothing '
            f'is sent to Steam until then.')


def steam_off(now=None):
    return off_message(now) is not None


DOES = {
    NORMAL: ['The daily Market history and Tokens reads run.',
             'The older Market history is read from spare budget, at most 10 pages an hour.',
             'Inventory reads run when you ask.'],
    CONSERVE: ['The older Market history read waits for Normal.',
               'Daily reads and buttons still fetch.'],
    STEAM_OFF: ['Nothing is sent to Steam, by the background jobs or by buttons. Buttons say why.',
                'Stored data keeps showing.',
                'Marketplaces (Skinport) carry on.'],
}


def rules():
    share = f'{int(LOW_BUDGET_SHARE * 100)}%'
    return [f'Steam-off while Steam asks for a wait of {_span(STEAM_OFF_WAIT_S)} or more, until it ends.',
            f'Conserve while a Steam wait is running or ended less than {_span(CONSERVE_AFTER_WAIT_S)} ago, '
            f"or while {share} or less of this hour's Steam budget is left.",
            'Normal otherwise.']


def status(now=None):
    own = override()
    auto = automatic(now)
    current = own['mode'] if own else auto['mode']
    return {'mode': current, 'label': LABELS[current], 'source': 'override' if own else 'automatic',
            'override': own, 'automatic': auto,
            'message': off_message(now) if current == STEAM_OFF else None,
            'does': DOES[current], 'rules': rules()}
