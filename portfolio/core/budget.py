"""core/budget.py -- an hourly request budget per source.

Ported from Track2's steam/budget.py (R12), keyed by source. Only Steam has
one today: its community endpoints document no limit, so the budget is
worked out from this machine's own refusals. Marketplaces will take theirs
from their manifests (slice 6).

THE WINDOW is the clock hour. "Used" is everything sent to the source since
the top of the hour (core/request_log.py), sign-in included.

THE BUDGET is the Settings value when one is set. Otherwise:
  1. A refused hour is a clock hour in the last LOOKBACK_DAYS with at least
     one refusal (a 429 or a soft limit) in the request log, and at least
     MIN_SENT requests sent: an hour that sent only a few says nothing about
     Steam's limit (it was a leftover wait), and one such hour pinned the Pi
     at the floor for 14 days (Phase 8, 2026-10-09).
  2. The budget is FACTOR (80%) of the fewest requests sent in any refused
     hour, never below FLOOR (30) nor above FALLBACK (150).
  3. With no refused hour, it is FALLBACK.

core/http.py holds back a budgeted request once nothing is left this hour.
Sign-in is not budgeted (it is a person scanning a QR code, a few dozen
polls at most), but it is counted, so it leaves less for everything else.
"""
from core import clock, db, request_log as rlog

LOOKBACK_DAYS = 14
FACTOR = 0.8
MIN_SENT = 10
# source -> (floor, fallback)
BUDGETED = {'steam': (30, 150),
            # Frankfurter: "rate-limited to prevent abuse", no figure given; one
            # request a base every 6 h is all core/fx.py needs.
            'frankfurter': (12, 12)}
SETTING_MIN, SETTING_MAX = 0, 1000


def _key(source):
    return f'budget.{source}.hourly'


def automatic(source, now=None):
    floor, fallback = BUDGETED[source]
    now = clock.now() if now is None else now
    this_hour = rlog.hour_of(now)
    totals = rlog.hour_totals(source, this_hour - LOOKBACK_DAYS * 86400, this_hour)
    refused = {h: t for h, t in totals.items() if t['refused'] > 0 and t['sent'] >= MIN_SENT}
    out = {'lookbackDays': LOOKBACK_DAYS, 'factor': FACTOR, 'minSent': MIN_SENT, 'floor': floor, 'fallback': fallback,
           'refusedHours': len(refused), 'lowest': None}
    if not refused:
        out['value'] = fallback
        return out
    h = min(refused, key=lambda k: (refused[k]['sent'], k))
    out['lowest'] = {'at': h, 'sent': refused[h]['sent']}
    out['value'] = max(floor, min(fallback, int(refused[h]['sent'] * FACTOR)))
    return out


def setting(source):
    try:
        raw = db.get_setting(_key(source))
    except Exception:
        return None
    if raw in (None, ''):
        return None
    try:
        return max(SETTING_MIN, min(SETTING_MAX, int(float(raw))))
    except (TypeError, ValueError):
        return None


def set_setting(source, value):
    """Save the Settings value; None, '' or 'auto' goes back to automatic."""
    text = '' if value is None else str(value).strip().lower()
    if text in ('', 'auto'):
        stored = ''
    else:
        try:
            n = float(text)
        except ValueError:
            return {'ok': False, 'error': 'The hourly budget must be a whole number.'}
        if n != int(n) or not SETTING_MIN <= n <= SETTING_MAX:
            return {'ok': False, 'error': f'The hourly budget must be a whole number from '
                                          f'{SETTING_MIN} to {SETTING_MAX}.'}
        stored = str(int(n))
    db.set_setting(_key(source), stored)
    return {'ok': True, 'budget': status(source)}


def _cap_key(source):
    return f'budget.{source}.cap'


def cap(source):
    """The Request speed preset's ceiling on the AUTOMATIC budget, or None."""
    try:
        raw = db.get_setting(_cap_key(source))
        return max(SETTING_MIN, min(SETTING_MAX, int(float(raw)))) if raw not in (None, '') else None
    except (TypeError, ValueError):
        return None
    except Exception:
        return None


def set_cap(source, value):
    """Merged app: Settings -> Request speed. None clears the ceiling."""
    db.set_setting(_cap_key(source), '' if value in (None, '') else str(int(value)))


def status(source, now=None):
    if source not in BUDGETED:
        return None
    now = clock.now() if now is None else now
    auto = automatic(source, now)
    own = setting(source)
    ceiling = cap(source)
    if ceiling is not None:
        auto = {**auto, 'learned': auto['value'], 'cap': ceiling, 'value': min(auto['value'], ceiling)}
    b = auto['value'] if own is None else own
    spent = rlog.used(source, now)
    start = rlog.hour_of(now)
    return {'source': source, 'budget': b, 'from': 'automatic' if own is None else 'setting',
            'automatic': auto, 'used': spent, 'left': max(0, b - spent),
            'windowStart': start, 'resetsAt': start + rlog.HOUR}


def left(source, now=None):
    """Requests left this hour, or None for a source with no budget."""
    s = status(source, now)
    return None if s is None else s['left']


# 4 Nov 2026 (D17): a part of the hour kept back for a waiting read. After a
# restart the app asks for an account read (steam/jobs.py on_start), but the
# start-up price lookups spent the whole hour first, so the read waited for
# the next hour (45 min on 3 and 4 Nov, not "about 15"). A source's reserver
# says how many requests to keep back while something waits for them; the
# families it names (the read itself) may still spend them.
_reserves = {}


def reserve_for(source, families, how_many):
    """Keep how_many() requests of this hour back from every family of
    `source` except `families`. how_many() -> int (0 when nothing waits)."""
    _reserves[source] = (frozenset(families), how_many)


def reserved(source, family):
    """Requests of this hour kept back from (source, family): 0 when none."""
    r = _reserves.get(source)
    if not r or family in r[0]:
        return 0
    try:
        return max(0, int(r[1]() or 0))
    except Exception as e:
        print(f'[BUDGET] reserve for {source} failed ({type(e).__name__}: {e}); nothing kept back', flush=True)
        return 0


def admit(source, cost, what='this pass', now=None):
    """None when `cost` requests fit what is left; otherwise why not."""
    if not cost or cost <= 0:
        return None
    s = status(source, now)
    if s is None or cost <= s['left']:
        return None
    return (f"not enough of the hourly {source} budget left: {s['used']} of {s['budget']} used this hour, "
            f"and {what} needs about {int(cost)}")
