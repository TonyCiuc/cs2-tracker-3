"""portfolio/view.py -- what you choose to see (Phase V, owner, 16 Oct 2026).

Kept on the Pi (app_settings), so the phone and the PC show the same:

  hidden_items           item names hidden from the Portfolio list (both
                         accounts); the Inventory tab always shows everything
  totals_include_hidden  whether worth, paid, profit, today's change and
                         By account still count hidden items (the chart is
                         always complete; movers never list hidden items)
  home                   Home's cards: the order in the top-left stack and in
                         the full-width rows, and which are switched off (a card,
                         or the Portfolio card's moves ticker: it goes with its card)

Hiding is view-only: nothing is removed from the book, and "Not mine" in
Changes stays the way to take a copy out for real.
"""
import json

from core import db

HIDDEN_KEY = 'view.hidden_items'
TOTALS_KEY = 'view.totals_include_hidden'
HOME_KEY = 'view.home'
MAX_HIDDEN = 5000
MAX_NAME = 300

# Home's cards (web/vendor/ui-new.html #panel-overview), in their default order
HOME_TOP = ('pfHome', 'hmAccounts', 'hmMovers', 'hmSnipes')      # the top-left stack (+ Snipes; hmNeeds gone in platform step 4)
HOME_SIDE = ('marketValue',)                                     # beside it: on or off only
HOME_ROWS = ('hmSearch', 'digestCard', 'overviewStats', 'trend', 'charts')   # the full-width rows (+ Market Search, 23 Oct)
HOME_ALL = HOME_TOP + HOME_SIDE + HOME_ROWS
HOME_PARTS = ('hmTicker',)     # part of a card, on or off only: the Portfolio card's moves ticker (30 Oct)


def _load(key, default):
    try:
        v = json.loads(db.get_setting(key) or 'null')
    except ValueError:
        return default
    return default if v is None else v


def hidden():
    """The hidden item names, as a set."""
    v = _load(HIDDEN_KEY, [])
    return {n for n in v if isinstance(n, str)} if isinstance(v, list) else set()


def totals_include_hidden():
    return _load(TOTALS_KEY, True) is not False


def _home(v):
    """Unknown ids dropped, missing ones appended in their default place."""
    v = v if isinstance(v, dict) else {}

    def order(got, ids):
        got = [x for x in (got if isinstance(got, list) else []) if x in ids]
        seen = list(dict.fromkeys(got))
        return seen + [x for x in ids if x not in seen]
    off = v.get('off') if isinstance(v.get('off'), list) else []
    return {'top': order(v.get('top'), HOME_TOP), 'rows': order(v.get('rows'), HOME_ROWS),
            'off': [x for x in HOME_ALL + HOME_PARTS if x in off]}


def get():
    return {'hidden_items': sorted(hidden()), 'totals_include_hidden': totals_include_hidden(),
            'home': _home(_load(HOME_KEY, {})), 'home_default': _home({})}


def _name(n):
    if not isinstance(n, str) or not n.strip() or len(n) > MAX_NAME:
        raise ValueError('An item name is required.')
    return n


def change(j):
    """Apply one change -> get(), or raises ValueError. j: {hide: name} |
    {unhide: name} | {totals_include_hidden: bool} | {home: {...}} |
    {home_reset: true}."""
    if not isinstance(j, dict):
        raise ValueError('Nothing to change.')
    done = False
    if 'hide' in j or 'unhide' in j:
        names = hidden()
        if 'hide' in j:
            names.add(_name(j['hide']))
        if 'unhide' in j:
            names.discard(_name(j['unhide']))
        if len(names) > MAX_HIDDEN:
            raise ValueError(f'At most {MAX_HIDDEN} hidden items.')
        db.set_setting(HIDDEN_KEY, json.dumps(sorted(names)))
        done = True
    if 'totals_include_hidden' in j:
        if not isinstance(j['totals_include_hidden'], bool):
            raise ValueError('totals_include_hidden must be true or false.')
        db.set_setting(TOTALS_KEY, json.dumps(j['totals_include_hidden']))
        done = True
    if j.get('home_reset') is True:
        db.set_setting(HOME_KEY, json.dumps(_home({})))
        done = True
    elif 'home' in j:
        if not isinstance(j['home'], dict):
            raise ValueError('home must be an object.')
        db.set_setting(HOME_KEY, json.dumps(_home(j['home'])))
        done = True
    if not done:
        raise ValueError('Nothing to change.')
    return get()
