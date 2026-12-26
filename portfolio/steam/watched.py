"""steam/watched.py -- accounts you watch (the platform redesign, step 2,
20 Oct 2026; the owner's Q3/Q14): someone else's public inventory, kept on the
Pi by name and SteamID so the phone and the PC list the same ones.

Watch-only: a watched account is never one of your accounts. Nothing of it
is ever read into the Portfolio, so it is never in Worth, paid, Changes or
Tokens; the Inventory tab reads it through Steam's public endpoint (the
tracker's /api/inventory, cached as ever). At most MAX of them; one of your
own accounts is refused, and signing one in moves it to your accounts.
"""
import time

from core import db

MAX = 20
MAX_NAME = 60


class WatchError(ValueError):
    """Safe to show."""


def _now():
    return int(time.time())


def listing():
    conn = db.connect()
    try:
        return [dict(r) for r in conn.execute('SELECT steamid, name, added_at FROM watched_accounts '
                                              'ORDER BY added_at, steamid')]
    finally:
        conn.close()


def _name(text):
    n = ' '.join(str(text or '').split())[:MAX_NAME]
    return n or None


def add(steamid, name=None):
    from steam import accounts
    sid = str(steamid or '').strip()
    if not (sid.isdigit() and len(sid) == 17):
        raise WatchError("Couldn't find that account. Paste a SteamID64 or a steamcommunity.com profile link.")
    if sid in accounts.active_steamids():
        raise WatchError("That's already your account: it is in your Portfolio.")
    conn = db.connect()
    try:
        with conn:
            if conn.execute('SELECT 1 FROM watched_accounts WHERE steamid=?', (sid,)).fetchone():
                raise WatchError('You already watch that account.')
            n = conn.execute('SELECT COUNT(*) FROM watched_accounts').fetchone()[0]
            if n >= MAX:
                raise WatchError(f'You can watch at most {MAX} accounts. Stop watching one first.')
            conn.execute('INSERT INTO watched_accounts (steamid, name, added_at, updated_at) VALUES (?,?,?,?)',
                         (sid, _name(name), _now(), _now()))
    finally:
        conn.close()
    return listing()


def rename(steamid, name):
    conn = db.connect()
    try:
        with conn:
            n = conn.execute('UPDATE watched_accounts SET name=?, updated_at=? WHERE steamid=?',
                             (_name(name), _now(), str(steamid))).rowcount
    finally:
        conn.close()
    if not n:
        raise WatchError('You do not watch that account.')
    return listing()


def remove(steamid):
    conn = db.connect()
    try:
        with conn:
            n = conn.execute('DELETE FROM watched_accounts WHERE steamid=?', (str(steamid),)).rowcount
    finally:
        conn.close()
    if not n:
        raise WatchError('You do not watch that account.')
    return listing()


def promoted(conn, steamid):
    """Inside accounts' sign-in transaction: an account you watched is yours now."""
    conn.execute('DELETE FROM watched_accounts WHERE steamid=?', (str(steamid),))
