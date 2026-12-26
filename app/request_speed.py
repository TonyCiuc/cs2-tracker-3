"""request_speed.py -- Settings -> Request speed (merged app, spec Q7/Q14).

How hard the whole app (tracker + Portfolio) may lean on Steam, as one of
three presets or custom numbers, saved to data/request_speed.json and applied
at once (no restart) by server.apply_request_speed():

  per_min     Steam price lookups a minute (the tracker's own pace)
  per_hour    Steam price lookups an hour (the tracker's own hourly cap)
  budget_cap  ceiling on the learned hourly Steam budget for EVERY Steam
              request (Portfolio app's core/budget.py, shared by both halves)
  mode        fetch mode override: '' = automatic, or normal / conserve /
              steam_off (Portfolio app's core/fetch_mode.py)

Every number has a hard floor and ceiling: nothing here can be set to a
value that has been seen to get the IP blocked. Pure: no DB, no network.
"""
import json
import os

PRESETS = {
    'gentle': {'per_min': 6, 'per_hour': 40, 'budget_cap': 60},
    'normal': {'per_min': 10, 'per_hour': 60, 'budget_cap': 100},
    'fast':   {'per_min': 15, 'per_hour': 90, 'budget_cap': 120},
}
DEFAULT = 'normal'
BOUNDS = {'per_min': (2, 20), 'per_hour': (10, 120), 'budget_cap': (30, 150)}
MODES = ('', 'normal', 'conserve', 'steam_off')
LABELS = {'gentle': 'Gentle', 'normal': 'Normal', 'fast': 'Fast', 'custom': 'Custom'}
WARNINGS = {
    'gentle': ('The safest pace. Use it for a day after Steam has blocked you, or if you keep the app '
               'open all day. Lists confirm their prices more slowly.'),
    'normal': ('The default. Measured to stay well inside what Steam tolerates from one connection, '
               'with room for both the tracker and the Portfolio.'),
    'fast': ('Higher chance Steam blocks this connection for hours. A block re-arms every time it is '
             'hit, so one busy evening can cost a whole day of prices. Only for short sessions.'),
    'custom': ('Your own numbers, each kept inside the safe range. Above Normal carries the same risk '
               'as Fast.'),
}


def path(data_dir):
    return os.path.join(data_dir, 'request_speed.json')


def defaults():
    return {'preset': DEFAULT, **PRESETS[DEFAULT], 'mode': ''}


def load(data_dir):
    """The saved settings, or the defaults (a missing or broken file is
    never an error: Normal applies)."""
    try:
        with open(path(data_dir), encoding='utf-8') as f:
            got = json.load(f)
        ok, out = validate(got)
        return out if ok else defaults()
    except (OSError, ValueError):
        return defaults()


def save(data_dir, settings):
    os.makedirs(data_dir, exist_ok=True)
    tmp = path(data_dir) + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(settings, f, indent=1)
    os.replace(tmp, path(data_dir))


def validate(body):
    """(True, settings) or (False, error message). A preset name fills its
    numbers; 'custom' takes each number, clamped to BOUNDS."""
    if not isinstance(body, dict):
        return False, 'Expected an object.'
    preset = str(body.get('preset') or DEFAULT).lower()
    mode = str(body.get('mode') or '').lower().replace('-', '_')
    if mode in ('auto', 'automatic'):
        mode = ''
    if mode not in MODES:
        return False, 'Fetch mode must be automatic, normal, conserve or steam_off.'
    if preset in PRESETS:
        return True, {'preset': preset, **PRESETS[preset], 'mode': mode}
    if preset != 'custom':
        return False, f'Unknown preset {preset!r}.'
    out = {'preset': 'custom', 'mode': mode}
    for k, (lo, hi) in BOUNDS.items():
        try:
            v = int(float(body.get(k)))
        except (TypeError, ValueError):
            return False, f'{k} must be a whole number from {lo} to {hi}.'
        out[k] = max(lo, min(hi, v))
    return True, out


def public(settings):
    """What the Settings card needs besides the live usage."""
    return {'settings': settings, 'presets': PRESETS, 'bounds': BOUNDS, 'labels': LABELS,
            'warnings': WARNINGS, 'default': DEFAULT}
