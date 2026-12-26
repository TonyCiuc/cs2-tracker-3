"""steam/accounts.py -- the Steam accounts signed in to this app.

Simplified from Track2's steam_accounts.py: one `accounts` table in the
app's own DB (there is one book, so no profile links, pairing or backup,
and no separate DB file). A row exists for every account that ever signed
in here; removing one is a soft delete, and signing in again restores it.

The sign-in itself (refresh token, cookies) lives in the secrets folder
(steam/auth.py, steam/sessions.py). list_accounts() joins the two and adds
the expiry read from the refresh token's own `exp` claim -- never a
hard-coded lifetime (Track2 measured ~210 days; Valve documents none).
"""
from core import clock, db

WARN_DAYS = 14
SOON_DAYS = 3
DAY = 86400
# Merged app (.scratch/portfolio-merge Q12/Q21): at most this many accounts,
# signed in or public-only together.
MAX_ACCOUNTS = 5


class AccountError(Exception):
    """Safe to show."""


def check_room(steamid):
    """Raises AccountError when `steamid` would be a new account and
    MAX_ACCOUNTS are already here (an existing or removed one may come back)."""
    conn = db.connect()
    try:
        active = [r['steamid'] for r in conn.execute("SELECT steamid FROM accounts WHERE status='active'")]
    finally:
        conn.close()
    if steamid not in active and len(active) >= MAX_ACCOUNTS:
        raise AccountError(f'This app keeps at most {MAX_ACCOUNTS} Steam accounts. Remove one in '
                           f'Settings first.')


def upsert_signed_in(steamid, account_name=None):
    """A finished sign-in: add the account, or bring back a removed one.
    The first active account becomes the current one."""
    now = int(clock.now())
    conn = db.connect()
    try:
        with conn:
            conn.execute(
                'INSERT INTO accounts (steamid, account_name, status, is_current, added_at, updated_at) '
                "VALUES (?,?,'active',0,?,?) ON CONFLICT(steamid) DO UPDATE SET "
                "account_name=COALESCE(excluded.account_name, account_name), status='active', "
                'removed_at=NULL, updated_at=excluded.updated_at',
                (steamid, account_name, now, now))
            if not conn.execute("SELECT 1 FROM accounts WHERE is_current=1 AND status='active'").fetchone():
                conn.execute('UPDATE accounts SET is_current=(steamid=?)', (steamid,))
            from steam import watched              # platform step 2: an account you watched is yours now
            watched.promoted(conn, steamid)
    finally:
        conn.close()


def _active(conn, steamid):
    return conn.execute("SELECT * FROM accounts WHERE steamid=? AND status='active'", (steamid,)).fetchone()


def switch(steamid):
    conn = db.connect()
    try:
        if not _active(conn, steamid):
            raise AccountError('That account is not signed in here.')
        with conn:
            conn.execute('UPDATE accounts SET is_current=(steamid=?)', (steamid,))
    finally:
        conn.close()


def remove(steamid):
    """Sign the account out here (its tokens and cookies are deleted) and
    hide it. Its holdings stay: they are data, not a credential."""
    from steam import auth
    conn = db.connect()
    try:
        row = _active(conn, steamid)
        if not row:
            raise AccountError('That account is not signed in here.')
        with conn:
            conn.execute("UPDATE accounts SET status='removed', is_current=0, removed_at=?, updated_at=? "
                         'WHERE steamid=?', (int(clock.now()), int(clock.now()), steamid))
            if row['is_current']:
                nxt = conn.execute("SELECT steamid FROM accounts WHERE status='active' "
                                   'ORDER BY added_at, steamid LIMIT 1').fetchone()
                if nxt:
                    conn.execute('UPDATE accounts SET is_current=1 WHERE steamid=?', (nxt['steamid'],))
    finally:
        conn.close()
    auth.sign_out(steamid, missing_ok=True)


def current():
    conn = db.connect()
    try:
        r = conn.execute("SELECT steamid FROM accounts WHERE is_current=1 AND status='active'").fetchone()
    finally:
        conn.close()
    return r['steamid'] if r else None


def active_steamids():
    conn = db.connect()
    try:
        return [r['steamid'] for r in conn.execute(
            "SELECT steamid FROM accounts WHERE status='active' ORDER BY added_at, steamid")]
    finally:
        conn.close()


def expiry_state(expires_at, needs_signin, now=None):
    """ok | warn (<= 14 days) | soon (<= 3 days) | expired | needs_signin | unknown."""
    now = clock.now() if now is None else now
    if needs_signin:
        return 'needs_signin'
    if not expires_at:
        return 'unknown'
    left = expires_at - now
    if left <= 0:
        return 'expired'
    days = int(left // DAY)
    if days <= SOON_DAYS:
        return 'soon'
    if days <= WARN_DAYS:
        return 'warn'
    return 'ok'


def list_accounts():
    """Active accounts, oldest first, with sign-in state. Never a token."""
    from steam import auth
    signed = {a['steamid']: a for a in auth.signed_in_accounts()}
    now = clock.now()
    conn = db.connect()
    try:
        rows = conn.execute("SELECT * FROM accounts WHERE status='active' ORDER BY added_at, steamid").fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        s = signed.get(r['steamid'], {})
        exp = s.get('expires_at')
        needs = bool(s.get('needs_signin')) or not s
        out.append({
            'steamid': r['steamid'], 'account_name': r['account_name'], 'current': bool(r['is_current']),
            # merged app: never signed in here at all = read from its public inventory only
            'public_only': not s,
            'added_at': r['added_at'], 'signed_in': bool(s), 'signed_in_at': s.get('signed_in_at'),
            'expires_at': exp, 'days_left': None if not exp else max(0, int((exp - now) // DAY)),
            'needs_signin': needs, 'expiry_state': expiry_state(exp, needs, now),
            'last_scan_at': r['last_scan_at'], 'last_scan_status': r['last_scan_status'],
            'last_scan_error': r['last_scan_error'], 'last_scan_count': r['last_scan_count']})
    from steam import jobs                    # 2 Nov 2026: what syncing last did, said plainly
    for a in out:
        try:
            a['sync'] = jobs.sync_status(a['steamid'], a['signed_in'], a['needs_signin'], now)
        except Exception as e:                # the list still answers
            a['sync'] = {'state': 'attention', 'lines': [{'level': 'warn', 'text': f'Status unavailable ({type(e).__name__})'}]}
    return out


def mark_scan(steamid, status, error=None, count=None):
    conn = db.connect()
    try:
        with conn:
            conn.execute('UPDATE accounts SET last_scan_at=?, last_scan_status=?, last_scan_error=?, '
                         'last_scan_count=COALESCE(?, last_scan_count), updated_at=? WHERE steamid=?',
                         (int(clock.now()), status, error, count, int(clock.now()), steamid))
    finally:
        conn.close()
