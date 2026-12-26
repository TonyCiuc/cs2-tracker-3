"""steam/authfetch.py -- the one seam for signed-in Steam pages.

Adapted from Track2 steam/authenticated_fetch.py (see VENDORED.md):
cookie_for() is verbatim; get()/post() keep its (ok, body, reason) contract
but send through core/http.py as (steam, <family>), so Steam-off, the
family's wait, the hourly budget and the request log apply to every page.

reason: 'no_session' (nothing sent), 'held' (Steam-off, a wait or the
budget: nothing sent; `message` says why), 'rate_limited' (a 429),
'session_expired' (Steam bounced the page to its sign-in), 'http_error',
'network_error'. A session_expired also marks the account's cookies as
refused, so steam/auth.renew_due() renews them first.
"""
import urllib.parse

from core import http
from steam import sessions

USER_AGENT = http.USER_AGENT


def cookie_for(session, needs='community'):
    """Which login-secure value to send, given needs='community' or 'store'
    (verbatim from Track2: steamcommunity.com refuses the store cookie for
    some pages; store pages want the store one)."""
    session = session or {}
    if needs == 'store':
        return session.get('steamLoginSecure')
    return session.get('communityLoginSecure') or session.get('steamLoginSecure')


class Result(tuple):
    """(ok, body, reason) with .message for a held request."""
    message = None


def _result(ok, body, reason, message=None):
    r = Result((ok, body, reason))
    r.message = message
    return r


AUTO_KEY = 'steam.signed_in_auto'
AUTO_OFF_TEXT = ('Reading your signed-in Steam pages by itself is switched off (Settings -> '
                 'Steam accounts). The buttons still read them when you press one.')


def signed_in_auto():
    """Merged app (security review, spec Q13): may background jobs read the
    signed-in Steam pages (Market history, inventory history, tokens, price
    history)? OFF until the user switches it on: Steam's Subscriber Agreement
    (4.C) bans non-human-controlled interaction, and a job is exactly that.
    A button press is a person, so buttons always work."""
    from core import db
    return (db.get_setting(AUTO_KEY) or '') == '1'


def set_signed_in_auto(on):
    from core import db
    db.set_setting(AUTO_KEY, '1' if on else '0')
    return signed_in_auto()


def background_held():
    """True when THIS thread is a background job and the switch is off."""
    from core import scheduler
    return bool(scheduler.in_job()) and not signed_in_auto()


def fetch(steamid, url, family, *, needs='community', data=None, timeout=30, budgeted=True, referer=None):
    if background_held():
        return _result(False, None, 'held', AUTO_OFF_TEXT)
    session = sessions.load_sessions().get(steamid)
    if not session:
        return _result(False, None, 'no_session')
    headers = {'User-Agent': USER_AGENT, 'Accept': 'application/json, text/html, */*',
               'Cookie': f"steamLoginSecure={cookie_for(session, needs)}; sessionid={session.get('sessionid')}"}
    body = None
    if data is not None:
        form = dict(data)
        form.setdefault('sessionid', session.get('sessionid'))
        body = urllib.parse.urlencode(form).encode('utf-8')
        headers['Content-Type'] = 'application/x-www-form-urlencoded'
        headers['X-Requested-With'] = 'XMLHttpRequest'
    if referer:                            # 1 Nov 2026: a trade offer's Accept is refused without its page
        headers['Referer'] = referer
    r = http.request('steam', family, 'POST' if data is not None else 'GET', url, headers=headers,
                     data=body, timeout=timeout, budgeted=budgeted)
    if r.status == http.SKIPPED:
        return _result(False, None, 'held', r.reason)
    if r.status == 0:
        return _result(False, None, 'network_error', r.error)
    if r.login_redirect:
        from steam import auth
        auth.mark_cookie_refused(steamid)
        return _result(False, None, 'session_expired')
    if r.status == 429:
        return _result(False, None, 'rate_limited')
    if not r.ok:
        return _result(False, None, 'http_error', f'HTTP {r.status}')
    return _result(True, r.body, None)


def get(steamid, url, family, *, needs='community', timeout=30):
    return fetch(steamid, url, family, needs=needs, timeout=timeout)


def post(steamid, url, data, family, *, needs='community', timeout=30, referer=None):
    return fetch(steamid, url, family, needs=needs, data=data, timeout=timeout, referer=referer)
