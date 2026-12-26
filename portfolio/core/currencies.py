"""core/currencies.py -- the merged app's one currency table, app/currencies.py
(what Steam can price in AND Frankfurter can convert). Re-exported here the
way core/vault.py re-exports the key store."""
import os
import sys

_APP = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'app')
if _APP not in sys.path:
    sys.path.append(_APP)

from currencies import CURRENCIES, DEFAULT, STEAM_CODES, options, valid  # noqa: E402,F401

DISPLAY_KEY = 'display.currency'     # what every page shows money in; stored money stays GBP


def display():
    from core import db
    cur = (db.get_setting(DISPLAY_KEY) or '').upper()
    return cur if valid(cur) else None


def set_display(code):
    from core import db
    code = str(code or '').upper()
    if not valid(code):
        raise ValueError('Pick a currency from the list.')
    db.set_setting(DISPLAY_KEY, code)
    return code
