"""core/eta.py -- how long a paced job has left, and that time in words.

  seconds(remaining, per_hour, wait_until=None, now=None)
      remaining / per_hour hours, plus whatever is left of a running wait
      (nothing moves during one). None when the rate is 0: no ETA.
  text(seconds)  'done', 'under a minute', 'about 25 min', 'about 10 h',
                 'about 3 days'.

The worked numbers (research note §6): 96 pages at 10 an hour is 9.6 h,
"about 10 h". web/js/model.js's etaText() says the same, checked by node.
"""


def seconds(remaining, per_hour, wait_until=None, now=None):
    if remaining is None:
        return None
    if remaining <= 0:
        return 0.0
    if not per_hour or per_hour <= 0:
        return None
    held = 0.0
    if wait_until is not None and now is not None and wait_until > now:
        held = wait_until - now
    return held + remaining / float(per_hour) * 3600.0


def text(secs):
    if secs is None:
        return 'unknown'
    if secs <= 0:
        return 'done'
    if secs < 60:
        return 'under a minute'
    if secs < 3600:
        return f'about {round(secs / 60)} min'
    if secs < 48 * 3600:
        return f'about {round(secs / 3600)} h'
    return f'about {round(secs / 86400)} days'
