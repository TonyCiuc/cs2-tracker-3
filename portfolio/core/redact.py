"""core/redact.py -- the one helper everything logged goes through.

Nothing secret is ever meant to reach a log line, but URLs can carry keys
(`?key=`, `?access_token=`), headers carry Authorization and Cookie, and a
careless f-string can carry a token. So:

  redact_url(url)          query values of secret-named params -> REDACTED,
                           and any SteamID64 -> {steamid}
  redact_headers(headers)  Authorization, Cookie, Set-Cookie and API-key
                           headers -> REDACTED (a copy; the input is untouched)
  redact_text(text)        JWT-shaped strings and steamLoginSecure values
                           masked, then every URL in it redacted
  log(tag, message)        print '[tag] message' after redact_text()

Track2 redacts in several places (steam/ratelimit._safe_url, the backoff's
_endpoint, the auth capture); here it is one module, tested on its own.
"""
import re
import urllib.parse

SECRET_PARAMS = frozenset({
    'key', 'api_key', 'apikey', 'access_token', 'refresh_token', 'token', 'nonce', 'sessionid',
    'password', 'secret', 'client_secret', 'webapi_token', 'auth',
    'api'})                      # Waxpeer's key: GET /v1/user?api=<key>
SECRET_HEADERS = frozenset({
    'authorization', 'cookie', 'set-cookie', 'x-api-key', 'x-request-sign', 'proxy-authorization'})

_STEAMID = re.compile(r'7656\d{13}')
_JWT = re.compile(r'[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}')
_LOGIN_COOKIE = re.compile(r'(steamLoginSecure|communityLoginSecure|sessionid)=[^;\s]+', re.I)
_URL = re.compile(r'https?://[^\s"\'<>]+')


def redact_url(url):
    try:
        parts = urllib.parse.urlsplit(url or '')
    except ValueError:
        return '<unparseable url>'
    query = parts.query
    if query:
        pairs = urllib.parse.parse_qsl(query, keep_blank_values=True)
        query = '&'.join(
            f'{urllib.parse.quote(k)}=' + ('REDACTED' if k.lower() in SECRET_PARAMS else urllib.parse.quote(v, safe=''))
            for k, v in pairs)
    out = urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, query, ''))
    return _STEAMID.sub('{steamid}', out)


def redact_headers(headers):
    items = headers.items() if hasattr(headers, 'items') else headers
    return {k: ('REDACTED' if str(k).lower() in SECRET_HEADERS else v) for k, v in items}


def redact_text(text):
    text = str(text)
    text = _LOGIN_COOKIE.sub(lambda m: m.group(1) + '=REDACTED', text)
    text = _URL.sub(lambda m: redact_url(m.group(0)), text)
    text = _JWT.sub('<jwt>', text)
    return text


def log(tag, message):
    print(f'[{tag}] {redact_text(message)}', flush=True)
