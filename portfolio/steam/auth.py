"""
steam/auth.py -- sign in to Steam with a QR code (Track2 S1).

VENDORED from Track2 steam/auth.py @ 977c688 (see VENDORED.md). Changes
from Track2, and nothing else:
  * storage: the refresh tokens live in <data>/secrets/steam_auth.json via
    core/secrets.py, and the cookies in steam/sessions.py (Track2: the repo
    root's steam_auth.json, and steam_tokens.save_session);
  * every request goes through core/http.py (backoff, request log; sign-in
    is counted but not budgeted) instead of Track2's urllib + R11/R12 calls;
  * begin_qr() refuses while the secrets folder is not owner-only;
  * connect() also records the account in steam/accounts.py and starts the
    older Market history read (steam/market_backfill.on_sign_in);
  * renew_due() (the scheduled renewal) reads steam/sessions.py's cookies
    and this app's own "cookie refused" mark (mark_cookie_refused(), set by
    steam/authfetch.py) instead of Track2's Tokens-tab reconnect flags, and
    renew() clears that mark;
  * sign_out() takes missing_ok;
  * log lines go through core/redact.log (imported as _logsafe: Track2's own _redact() is the capture redactor); capture goes to <data>/steam_auth_capture.

The rest of this docstring is Track2's.

owner approves the sign-in in the Steam mobile app, so this app never sees a
password. The flow is Steam's own web sign-in (IAuthenticationService), the
one steamcommunity.com's QR login uses:

  1. BeginAuthSessionViaQR  -> a challenge URL (https://s.team/q/...) that the
                               page draws as a QR code, plus ids to poll with
  2. PollAuthSessionStatus  -> every `interval` seconds until the Steam app
                               approves; then a refresh token
  3. login.steampowered.com/jwt/finalizelogin (nonce = the refresh token)
                            -> one transfer URL per Steam domain
  4. POST each transfer URL -> each answers with that domain's
                               steamLoginSecure cookie

The store cookie goes to steam_tokens.save_session() -- exactly what the Tokens
tab's cookie paste does -- so every existing sync keeps working unchanged. The
refresh token is kept in steam_auth.json (0600, gitignored, never in the DB,
never in any reply or log line), so fresh cookies can be minted later without
another scan.

Confirmed live before this was written (2026-09-15): plain form fields work for
steps 1-2, and the replies are JSON {"response": {...}} with X-eresult: 1.
Steps 3-4 follow DoctorMcKay's node-steam-session (getWebCookies). With
STEAM_AUTH_CAPTURE=1 every reply is recorded, redacted, so the first real
sign-in pins their exact shape for the tests.

Read-only by construction: these sign-in calls are the only requests made
here. Nothing in this module trades, lists or buys.
"""
import base64
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from core import clock as _clock, config as _config, http as _http, redact as _logsafe
from core import vault as _secrets, secure_file as _secure
from steam import accounts as _accounts, sessions as _sessions

AUTH_FILE = 'steam_auth.json'
# Full build (19 Oct 2026): a second sign-in per account, as a Steam CLIENT,
# for reading Storage Units through CS2's Game Coordinator
# (steam/storage_read.py). Its refresh token lives in its own file, is never
# turned into cookies, and only ever goes to the helper on its stdin.
CLIENT_AUTH_FILE = 'steam_client_auth.json'
SOURCE, FAMILY = 'steam', 'sign_in'


def _capture_dir():
    return os.path.join(_config.data_dir(), 'steam_auth_capture')

API_URL = 'https://api.steampowered.com/IAuthenticationService/{}/v1/'
FINALIZE_URL = 'https://login.steampowered.com/jwt/finalizelogin'
FINALIZE_REDIR = 'https://steamcommunity.com/login/home/?goto='
CHALLENGE_PREFIX = 'https://s.team/'
PLATFORM_WEB_BROWSER = 2               # EAuthTokenPlatformType_WebBrowser
PLATFORM_STEAM_CLIENT = 1              # EAuthTokenPlatformType_SteamClient: steam-user logs on with it
# Which Steam website the sign-in is for. Steam's proto defaults it to
# "Unknown"; node-steam-session sends "Community" for browser sign-ins. The
# first real sign-in went without it, and finalizelogin -- which mints the
# community/store cookies from the token -- answered HTTP 500 after its token
# check passed (a fake token gets a normal JSON refusal at that check).
WEBSITE_ID = 'Community'
DEVICE_NAME = 'Track2-Portfolio'
PENDING_MAX_AGE = 10 * 60              # a QR sign-in left this long is dropped
# Same browser identity steam_tokens uses for its authenticated page reads.
USER_AGENT = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36')
WEB_HEADERS = {'Origin': 'https://steamcommunity.com', 'Referer': 'https://steamcommunity.com/'}

# handle -> {client_id, request_id, challenge_url, interval, started}. The ids
# Steam polls with stay here; the page only ever holds the random handle.
_PENDING = {}
_LOCK = threading.Lock()


class AuthError(Exception):
    """Steam refused, or answered in a shape this module doesn't know. The
    message is safe to show: it never contains a token or a cookie."""


class SecretsNotPrivate(AuthError):
    """The secrets folder can be read by someone else: no sign-in until fixed."""


class TokenRejected(AuthError):
    """Steam no longer accepts the refresh token itself -- only a new QR
    sign-in fixes that. Anything else (a 500, a network error) may pass."""


class _Resp:
    __slots__ = ('status', 'eresult', 'cookies', 'body')

    def __init__(self, status, eresult, cookies, body):
        self.status, self.eresult, self.cookies, self.body = status, eresult, cookies, body


def _multipart(fields):
    boundary = '----Track2' + secrets.token_hex(12)
    body = ''.join(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                   for k, v in fields.items()) + f'--{boundary}--\r\n'
    return body.encode('utf-8'), f'multipart/form-data; boundary={boundary}'


def _post(url, fields, headers=None, timeout=20, multipart=False):
    """POST form fields -- URL-encoded, or multipart/form-data where Steam
    requires it. Returns a _Resp; a network failure raises AuthError.

    Through core/http.py as (steam, sign_in): while a wait runs nothing is
    sent and AuthError says until when; a 429 starts the wait and still comes
    back as a _Resp; every request that goes out is counted. Sign-in is a
    person scanning a QR code, so it is not held back by the hourly budget."""
    if multipart:
        data, ctype = _multipart(fields)
    else:
        data, ctype = urllib.parse.urlencode(fields).encode('utf-8'), 'application/x-www-form-urlencoded'
    r = _http.request(SOURCE, FAMILY, 'POST', url, data=data, timeout=timeout, budgeted=False,
                      headers={'User-Agent': USER_AGENT, 'Content-Type': ctype, **(headers or {})})
    if r.status == _http.SKIPPED:
        raise AuthError(r.reason or 'Steam asked us to wait')
    if r.status == 0:
        raise AuthError(r.error or "couldn't reach Steam")
    return _Resp(r.status, r.header('X-eresult'), r.get_all('Set-Cookie'), r.body)


def _try_json(body):
    try:
        return json.loads(body.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        return None


def _api(method, fields):
    resp = _post(API_URL.format(method), fields, WEB_HEADERS)
    j = _try_json(resp.body)
    _capture(method, resp, j)
    if resp.status != 200 or str(resp.eresult or '1') != '1':
        raise AuthError(f'{method}: Steam refused (HTTP {resp.status}, EResult {resp.eresult})')
    r = j.get('response') if isinstance(j, dict) else None
    if not isinstance(r, dict):
        raise AuthError(f'{method}: Steam answered without a "response" object')
    return r


# ── Steps 1-2: the QR sign-in ─────────────────────────────────────────────

def _prune():
    cutoff = time.time() - PENDING_MAX_AGE
    for h in [h for h, p in _PENDING.items() if p['started'] < cutoff]:
        del _PENDING[h]


def begin_qr(platform_type=PLATFORM_WEB_BROWSER):
    """Start a sign-in. Returns {handle, challenge_url, interval} for the page.
    platform_type PLATFORM_STEAM_CLIENT (full build): the sign-in for Storage
    Unit reads, kept apart from the web one (connect_client())."""
    if platform_type not in (PLATFORM_WEB_BROWSER, PLATFORM_STEAM_CLIENT):
        raise AuthError('unknown sign-in type')
    if not _secrets.private():
        raise SecretsNotPrivate('The secrets folder is readable by other users of this computer, '
                                'so Steam sign-in is off until that is fixed.')
    fields = {'device_friendly_name': DEVICE_NAME, 'platform_type': platform_type}
    if platform_type == PLATFORM_WEB_BROWSER:
        fields['website_id'] = WEBSITE_ID
    else:
        fields['device_friendly_name'] = DEVICE_NAME + ' (Storage Units)'
    r = _api('BeginAuthSessionViaQR', fields)
    url = str(r.get('challenge_url') or '')
    if not r.get('client_id') or not r.get('request_id') or not url.startswith(CHALLENGE_PREFIX):
        raise AuthError('BeginAuthSessionViaQR: no challenge in Steam\'s reply')
    interval = r.get('interval') if isinstance(r.get('interval'), (int, float)) and r.get('interval') > 0 else 5
    handle = secrets.token_urlsafe(16)
    with _LOCK:
        _prune()
        _PENDING[handle] = {'client_id': str(r['client_id']), 'request_id': str(r['request_id']),
                            'challenge_url': url, 'interval': interval, 'started': time.time(),
                            'platform_type': platform_type}
    return {'handle': handle, 'challenge_url': url, 'interval': interval}


def poll(handle):
    """One poll. {state: waiting|scanned, challenge_url, interval} until the
    Steam app approves; then {state: done, steamid}. {state: expired} for an
    unknown or stale handle, {state: failed, error} when Steam refuses --
    either way the sign-in is over and the page offers a new one."""
    with _LOCK:
        _prune()
        p = _PENDING.get(handle)
    if not p:
        return {'state': 'expired'}
    try:
        r = _api('PollAuthSessionStatus', {'client_id': p['client_id'], 'request_id': p['request_id']})
    except AuthError as e:
        with _LOCK:
            _PENDING.pop(handle, None)
        return {'state': 'failed', 'error': str(e)}
    # Steam can rotate the challenge (and the client id with it) mid-sign-in.
    if str(r.get('new_challenge_url') or '').startswith(CHALLENGE_PREFIX):
        p['challenge_url'] = r['new_challenge_url']
    if r.get('new_client_id'):
        p['client_id'] = str(r['new_client_id'])
    if not r.get('refresh_token'):
        return {'state': 'scanned' if r.get('had_remote_interaction') else 'waiting',
                'challenge_url': p['challenge_url'], 'interval': p['interval']}
    with _LOCK:
        _PENDING.pop(handle, None)
    try:
        if p.get('platform_type') == PLATFORM_STEAM_CLIENT:
            steamid = connect_client(r['refresh_token'], r.get('account_name'))
        else:
            steamid = connect(r['refresh_token'], r.get('account_name'))
    except AuthError as e:
        return {'state': 'failed', 'error': str(e)}
    return {'state': 'done', 'steamid': steamid,
            'for': 'storage' if p.get('platform_type') == PLATFORM_STEAM_CLIENT else 'web'}


# ── Steps 3-4: the refresh token -> each domain's cookie ─────────────────

def _steam_host(url):
    parts = urllib.parse.urlsplit(url or '')
    host = parts.hostname or ''
    return host if parts.scheme == 'https' and (
        host == 'steamcommunity.com' or host.endswith('.steamcommunity.com')
        or host.endswith('.steampowered.com') or host == 'steam.tv' or host.endswith('.steam.tv')) else None


def _cookie_value(set_cookies, name):
    value = None
    for sc in set_cookies:
        k, _, rest = sc.partition('=')
        if k.strip() == name:
            v = rest.split(';', 1)[0].strip()
            if v and v.lower() != 'deleted':
                value = v
    return value


def _mint(refresh_token):
    """finalizelogin + the transfers: a refresh token -> (steamid, the store
    steamLoginSecure, the community one, its sessionid, the domains that set a
    cookie). Saves nothing. TokenRejected when Steam refuses the token itself.

    Both cookies are kept because Steam issues one per site and they are not
    interchangeable: steamcommunity.com/inventoryhistory refuses the store
    cookie (H2, measured 2026-09-16)."""
    sessionid = secrets.token_hex(12)
    # finalizelogin and the transfers go as multipart/form-data, the way Steam's
    # own login page (FormData) and node-steam-session send them. (Not the cause
    # of the first real sign-in's HTTP 500: a probe showed both encodings reach
    # the same token check.)
    resp = _post(FINALIZE_URL, {'nonce': refresh_token, 'sessionid': sessionid, 'redir': FINALIZE_REDIR},
                 WEB_HEADERS, multipart=True)
    j = _try_json(resp.body)
    _capture('finalizelogin', resp, j)
    if resp.status != 200 or not isinstance(j, dict):
        raise AuthError(f'finalizelogin: HTTP {resp.status}')
    if j.get('error') or j.get('success') is False:
        # e.g. {"success": false, "step": "jwt lookup", "error": 8} for a token
        # Steam doesn't accept (seen with a fake one, 2026-09-15).
        raise TokenRejected(f"finalizelogin: Steam refused the sign-in token "
                            f"(step {str(j.get('step'))[:40]!r}, error {str(j.get('error'))[:40]!r})")
    steamid = str(j.get('steamID') or '')
    transfers = j.get('transfer_info') if isinstance(j.get('transfer_info'), list) else []
    if not steamid.isdigit() or not transfers:
        raise AuthError("finalizelogin: no account id or transfer list in Steam's reply")

    cookies = {}   # host -> steamLoginSecure, as Steam set it (URL-encoded)
    for t in transfers:
        url = (t or {}).get('url') if isinstance(t, dict) else None
        host = _steam_host(url)
        if not host:
            _capture('transfer-skipped', _Resp(0, None, [], b''), None, url=str(url)[:120])
            continue   # only Steam's own domains ever receive the sign-in
        params = t.get('params') if isinstance(t.get('params'), dict) else {}
        tr = _post(url, {**params, 'steamID': steamid}, WEB_HEADERS, multipart=True)
        _capture('transfer', tr, _try_json(tr.body), url=url)
        value = _cookie_value(tr.cookies, 'steamLoginSecure')
        if value:
            cookies[host] = value

    lss = cookies.get('store.steampowered.com') or cookies.get('steamcommunity.com')
    if not lss:
        raise AuthError('Steam signed you in but set no steamLoginSecure cookie -- nothing was saved')
    if urllib.parse.unquote(lss).partition('||')[0] != steamid:
        raise AuthError("the cookie Steam set names a different account than the sign-in -- nothing was saved")
    if not _sessions.is_plausible_steam_session(lss, sessionid):
        raise AuthError("the cookie Steam set isn't in the expected shape -- nothing was saved")
    return steamid, lss, cookies.get('steamcommunity.com'), sessionid, sorted(cookies)


def connect(refresh_token, account_name=None):
    """A finished QR sign-in: mint cookies, give the store one to Tokens, and
    keep the refresh token. Returns the steamid. Saves nothing unless every
    check passes."""
    steamid, lss, community, sessionid, domains = _mint(refresh_token)
    try:                                   # merged app: at most 5 accounts, checked before anything is saved
        _accounts.check_room(steamid)
    except _accounts.AccountError as e:
        raise AuthError(str(e))
    _sessions.save_session(lss, sessionid, community)
    now = int(_clock.now())
    _save_auth(steamid, {'refresh_token': refresh_token, 'account_name': account_name,
                         'signed_in_at': now, 'last_renewed_at': now, 'cookie_domains': domains})
    _accounts.upsert_signed_in(steamid, account_name)
    try:                                   # this app: the older-history read starts by itself
        from steam import market_backfill
        market_backfill.on_sign_in(steamid)
    except Exception as e:
        _logsafe.log('STEAM_AUTH', f'could not start the Market history read: {type(e).__name__}')
    return steamid


# ── Full build: the Steam-client sign-in for Storage Unit reads ──────────

def _token_owner(token):
    """(steamid, audiences, exp) from a refresh token's own claims. Kept in
    this module: the steamid (`sub`) is never written to a log or a capture."""
    try:
        payload = token.split('.')[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))
    except Exception:
        return None, [], None
    aud = claims.get('aud')
    aud = [aud] if isinstance(aud, str) else (aud if isinstance(aud, list) else [])
    return str(claims.get('sub') or ''), [str(a) for a in aud], claims.get('exp')


def connect_client(refresh_token, account_name=None):
    """A finished Steam-client QR sign-in: keep its refresh token, nothing
    else. Refused unless Steam issued it for the client ('client' audience),
    which is what a Game Coordinator logon needs. Returns the steamid."""
    steamid, aud, _ = _token_owner(refresh_token)
    if not (steamid.isdigit() and len(steamid) == 17):
        raise AuthError("Steam's sign-in token names no account -- nothing was saved")
    if 'client' not in aud:
        raise AuthError('Steam signed you in for the web only, not as a Steam client, so Storage Units '
                        "can't be read with this sign-in -- nothing was saved")
    data = _secrets.read_json(CLIENT_AUTH_FILE)
    data[steamid] = {'refresh_token': refresh_token, 'account_name': account_name,
                     'signed_in_at': int(_clock.now())}
    _secrets.write_json(CLIENT_AUTH_FILE, data)
    return steamid


def client_token(steamid):
    """The Steam-client refresh token for one account, or None. For
    steam/storage_read.py only, which hands it to the helper on stdin."""
    e = _secrets.read_json(CLIENT_AUTH_FILE).get(steamid)
    if not isinstance(e, dict) or e.get('needs_signin'):
        return None
    return e.get('refresh_token') or None


def mark_client_rejected(steamid, why):
    """Steam refused the client sign-in: the account needs a new QR sign-in."""
    data = _secrets.read_json(CLIENT_AUTH_FILE)
    if isinstance(data.get(steamid), dict):
        data[steamid].update(needs_signin=True, error=str(why)[:200])
        _secrets.write_json(CLIENT_AUTH_FILE, data)


def client_signed_in():
    """{steamid: {signed_in_at, expires_at, needs_signin}} for every Steam-client
    sign-in. Never the token."""
    out = {}
    for sid, e in sorted(_secrets.read_json(CLIENT_AUTH_FILE).items()):
        if isinstance(e, dict) and e.get('refresh_token'):
            out[sid] = {'signed_in_at': e.get('signed_in_at'), 'expires_at': _token_owner(e['refresh_token'])[2],
                        'needs_signin': bool(e.get('needs_signin'))}
    return out


def client_sign_out(steamid):
    data = _secrets.read_json(CLIENT_AUTH_FILE)
    if data.pop(steamid, None) is not None:
        _secrets.write_json(CLIENT_AUTH_FILE, data)
        return True
    return False


# ── S2: keeping the sign-in alive ─────────────────────────────────────────
# Steam's web cookies last 24 hours and the refresh token ~210 days (both read
# off the first real sign-ins, 2026-09-15). Repeating finalizelogin with the
# stored refresh token mints fresh cookies -- confirmed live the same day. So
# before every Tokens sync (the tab's Refresh, and the scheduled tick once P7
# switches it on) any account whose cookie is missing, running out, or was just
# refused is renewed first. A re-seed, which copies alpha's old
# steam_session.json over Track2's, heals the same way.

RENEW_MARGIN = 6 * 60 * 60     # renew once the cookie has less than this left
RETRY_AFTER = 30 * 60          # after a failed renewal, wait this long to retry
AUTHORIZED_DEVICES_URL = 'https://store.steampowered.com/account/authorizeddevices'
_RENEW_LOCK = threading.Lock()


def _cookie_exp(lss):
    """When a steamLoginSecure cookie expires (its JWT's exp), or None."""
    token = urllib.parse.unquote(lss or '').partition('||')[2]
    return (_jwt_claims(token) or {}).get('exp') if token else None


def renew(steamid):
    """Fresh cookies for one signed-in account, from its refresh token.
    -> {steamid, result: renewed | rejected | failed | not_signed_in, [error]}.
    'rejected' means Steam no longer accepts the sign-in: the account is marked
    as needing a new QR sign-in and isn't tried again until then."""
    entry = _load_auth().get(steamid)
    if not isinstance(entry, dict) or not entry.get('refresh_token'):
        return {'steamid': steamid, 'result': 'not_signed_in'}
    now = int(_clock.now())
    try:
        sid, lss, community, sessionid, domains = _mint(entry['refresh_token'])
        if sid != steamid:
            raise TokenRejected("Steam's reply names a different account than this sign-in")
    except TokenRejected as e:
        _update_auth(steamid, needs_signin=True, renew_error=str(e), renew_failed_at=now)
        _logsafe.log('STEAM_AUTH', f'renewal refused for ...{steamid[-4:]} -- it needs a new QR sign-in')
        return {'steamid': steamid, 'result': 'rejected', 'error': str(e)}
    except AuthError as e:
        _update_auth(steamid, renew_error=str(e), renew_failed_at=now)
        _logsafe.log('STEAM_AUTH', f'renewal failed for ...{steamid[-4:]}: {e}')
        return {'steamid': steamid, 'result': 'failed', 'error': str(e)}
    _sessions.save_session(lss, sessionid, community)
    _update_auth(steamid, last_renewed_at=now, cookie_domains=domains, needs_signin=False,
                 renew_error=None, renew_failed_at=None, cookie_refused_at=None)
    return {'steamid': steamid, 'result': 'renewed'}


def mark_cookie_refused(steamid):
    """A signed-in page bounced to Steam's sign-in: renew before the next read."""
    _update_auth(steamid, cookie_refused_at=int(_clock.now()))


def renew_due(margin=RENEW_MARGIN):
    """Renew every QR-signed-in account whose cookie is missing, incomplete
    (no community cookie), has less than `margin` seconds left, or was
    refused by a read. Never raises. Returns the results for the accounts it
    tried. (Track2 steam/auth.renew_due, scheduled by core/scheduler.py.)"""
    # R13: in Steam-off a renewal can't be sent, and trying would record a
    # renew_error on every account for a pause, not a failure.
    from core import fetch_mode as _fmode
    if _fmode.steam_off():
        return []
    out = []
    with _RENEW_LOCK:
        now = _clock.now()
        try:
            sessions = _sessions.load_sessions()
            entries = sorted(_load_auth().items())
        except Exception as e:
            _logsafe.log('STEAM_AUTH', f'renewal check skipped: {type(e).__name__}')
            return out
        for steamid, e in entries:
            if not isinstance(e, dict) or not e.get('refresh_token') or e.get('needs_signin'):
                continue
            if e.get('renew_failed_at') and now - e['renew_failed_at'] < RETRY_AFTER:
                continue
            session = sessions.get(steamid) or {}
            exp = _cookie_exp(session.get('steamLoginSecure'))
            complete = bool(session.get('communityLoginSecure'))
            if complete and exp and exp - now > margin and not e.get('cookie_refused_at'):
                continue
            try:
                out.append(renew(steamid))
            except Exception as err:   # a bug here must never break the sync that follows
                out.append({'steamid': steamid, 'result': 'failed', 'error': type(err).__name__})
    return out


def sign_out(steamid, missing_ok=False):
    """Forget one account's sign-in here: its refresh token and its Tokens
    cookies. Its synced history stays -- that is data, not a credential.
    Steam keeps listing the sign-in under Authorized devices until it is
    removed there (AUTHORIZED_DEVICES_URL); the page links to it."""
    with _RENEW_LOCK:
        data = _load_auth()
        if steamid not in data and not missing_ok:
            raise AuthError('that account is not signed in with Steam here')
        if data.pop(steamid, None) is not None:
            _write_auth(data)
        _sessions.remove_session(steamid)
    return {'signed_out': steamid}


# ── The refresh-token store (never the DB, never a reply) ────────────────

def _load_auth():
    return _secrets.read_json(AUTH_FILE)


def _write_auth(data):
    # core/secrets.write_json: os.open 0600, then secure_file.harden (an
    # explicit single-user ACL on Windows, where chmod cannot express a mode).
    _secrets.write_json(AUTH_FILE, data)


def _save_auth(steamid, entry):
    data = _load_auth()
    data[steamid] = entry
    _write_auth(data)


def _update_auth(steamid, **fields):
    data = _load_auth()
    if isinstance(data.get(steamid), dict):
        data[steamid].update(fields)
        _write_auth(data)


def signed_in_accounts():
    """For every account signed in by QR: when, how long the sign-in lasts
    (the refresh token's expiry), the last renewal, and whether Steam has
    stopped accepting it. Never the token, and not the login name either."""
    out = []
    for sid, e in sorted(_load_auth().items()):
        if not isinstance(e, dict):
            continue
        out.append({'steamid': sid, 'signed_in_at': e.get('signed_in_at'),
                    'expires_at': (_jwt_claims(e.get('refresh_token') or '') or {}).get('exp'),
                    'last_renewed_at': e.get('last_renewed_at'),
                    'needs_signin': bool(e.get('needs_signin')),
                    'renew_error': e.get('renew_error')})
    return out


# ── Discovery capture (STEAM_AUTH_CAPTURE=1): every reply, redacted ──────

_SECRET_KEYS = frozenset({
    'refresh_token', 'access_token', 'nonce', 'auth', 'steamID', 'steamid', 'client_id', 'new_client_id',
    'request_id', 'challenge_url', 'new_challenge_url', 'account_name', 'new_guard_data', 'sessionid',
    'agreement_session_url'})
_JWT_CLAIMS_KEPT = ('iss', 'aud', 'exp', 'nbf', 'iat', 'per')   # never sub, jti or the ip_* claims
_LAST_CAPTURE = {}


def _jwt_claims(token):
    try:
        payload = token.split('.')[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))
        return {k: claims[k] for k in _JWT_CLAIMS_KEPT if k in claims}
    except Exception:
        return None


# A JWT by its shape: three base64url segments. Not by an "eyJ" prefix -- Steam's
# header is '{ "typ": "JWT", ... }' with spaces, so its tokens start "eyAi".
_JWT_SHAPE = re.compile(r'^[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}$')


def _looks_secret(s):
    raw = urllib.parse.unquote(s)
    sid, sep, rest = raw.partition('||')
    return bool(_JWT_SHAPE.match(raw) or (sep and sid.isdigit()) or (len(raw) == 17 and raw.isdigit()))


def _placeholder(v):
    if isinstance(v, str):
        raw = urllib.parse.unquote(v)
        sid, sep, rest = raw.partition('||')
        if sep and sid.isdigit():
            return {'redacted': 'steamid||jwt', 'claims': _jwt_claims(rest)}
        if _JWT_SHAPE.match(raw):
            return {'redacted': f'jwt[{len(raw)}]', 'claims': _jwt_claims(raw)}
        return f'<redacted str[{len(v)}]>'
    if v is None or isinstance(v, bool):
        return v
    return f'<redacted {type(v).__name__}>'


def _redact(v, key=None):
    if isinstance(v, dict):
        return {k: _redact(x, k) for k, x in v.items()}
    if isinstance(v, list):
        return [_redact(x, key) for x in v]
    if key in _SECRET_KEYS:
        return _placeholder(v)
    if isinstance(v, str) and _looks_secret(v):
        return _placeholder(v)
    return v


_LONG_TOKEN = re.compile(r'[A-Za-z0-9_\-.%]{40,}')


def _text_excerpt(body):
    """A short, readable excerpt of a non-JSON reply (an HTML error page), with
    tags dropped and anything token-like removed -- enough to say what went
    wrong, never a secret."""
    text = re.sub(r'<[^>]+>', ' ', body.decode('utf-8', 'replace'))
    text = _LONG_TOKEN.sub('<token-like>', re.sub(r'\s+', ' ', text)).strip()
    return text[:240]


def _cookie_shape(set_cookie):
    name, _, rest = set_cookie.partition('=')
    value, _, attrs = rest.partition(';')
    value = value.strip()
    return {'name': name.strip(), 'value': _placeholder(value) if value else '', 'attrs': attrs.strip()}


def _capture(label, resp, parsed, **extra):
    if os.environ.get('STEAM_AUTH_CAPTURE', '').strip() != '1':
        return
    try:
        rec = {'label': label, 'status': resp.status, 'eresult': resp.eresult,
               'cookies': [_cookie_shape(c) for c in resp.cookies],
               'body': (_redact(parsed) if parsed is not None
                        else {'not_json_bytes': len(resp.body), 'excerpt': _text_excerpt(resp.body)}),
               **{k: _redact(v, k) for k, v in extra.items()}}
        shape = json.dumps(rec, sort_keys=True)
        if _LAST_CAPTURE.get(label) == shape:
            return   # the same waiting poll every 5 seconds is one record, not dozens
        _LAST_CAPTURE[label] = shape
        os.makedirs(_capture_dir(), mode=0o700, exist_ok=True)
        _secure.harden(_capture_dir(), directory=True)
        path = os.path.join(_capture_dir(), f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}-{label}.json")
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as f:
            json.dump({'at': int(time.time()), **rec}, f, indent=2)
        # The directory grant already covers anything created inside it; this
        # is the belt to that braces, and the only protection if the directory
        # pre-dated the hardening above.
        _secure.harden(path)
    except Exception as e:   # a capture problem must never break a sign-in
        _logsafe.log('STEAM_AUTH', f'capture skipped: {type(e).__name__}')
