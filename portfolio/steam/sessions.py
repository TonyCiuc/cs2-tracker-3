"""steam/sessions.py -- each signed-in account's Steam web cookies.

Stands in for the parts of Track2's steam_tokens.py that steam/auth.py
calls (save_session, remove_session, load_sessions,
is_plausible_steam_session), until the Tokens area is vendored (slice 8).

Kept in <data>/secrets/steam_sessions.json (owner-only), keyed by steamid:
{steamLoginSecure, communityLoginSecure, sessionid, saved_at}. Never in the
DB, never in a reply or a log line.
"""
import re
import urllib.parse

from core import clock, vault as secrets

FILE = 'steam_sessions.json'
_JWT = re.compile(r'^[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}$')


def is_plausible_steam_session(lss, sessionid):
    """'<steamid64>||<jwt>' (URL-encoded or not) and a non-empty sessionid."""
    raw = urllib.parse.unquote(lss or '')
    sid, sep, token = raw.partition('||')
    return bool(sep and re.fullmatch(r'7656\d{13}', sid) and _JWT.match(token) and sessionid)


def load_sessions():
    return secrets.read_json(FILE)


def save_session(lss, sessionid, community=None):
    steamid = urllib.parse.unquote(lss).partition('||')[0]
    data = load_sessions()
    data[steamid] = {'steamLoginSecure': lss, 'communityLoginSecure': community,
                     'sessionid': sessionid, 'saved_at': int(clock.now())}
    secrets.write_json(FILE, data)
    return steamid


def remove_session(steamid):
    data = load_sessions()
    if data.pop(steamid, None) is not None:
        secrets.write_json(FILE, data)
