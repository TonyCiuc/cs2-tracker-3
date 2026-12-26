"""marketplaces/keys.py -- marketplace API keys: pick the marketplace from
the list, then paste. Stored like the Steam refresh token: in
<data>/secrets/marketplace_keys.json (owner-only), never in the DB, never in
a reply or a log line. The DB keeps only `marketplace_keys_meta` (which
fields are saved, when, and the last check's result).

Detect (research note §1.2) is shape-first: guess() looks only at the
pasted text against each manifest's key_shape and sends nothing. A probe
goes to ONE marketplace, after the user confirms it (check()), on that
manifest's documented whoami capability. A key is never sent to a
marketplace other than its own.
"""
import re

from core import clock, db, vault as secrets
from marketplaces import client, ed25519, registry

FILE = 'marketplace_keys.json'


class KeyError_(ValueError):
    """Safe to show."""


def get(mid):
    k = secrets.read_json(FILE).get(mid)
    return k if isinstance(k, dict) else None


def save(mid, fields):
    m = registry.get(mid)
    if not m or not m.get('auth') or not (m['auth'].get('fields')):
        raise KeyError_('Pick a marketplace from the list that takes a key.')
    clean = {}
    for f in m['auth']['fields']:
        v = str((fields or {}).get(f['name']) or '').strip()
        if not v:
            raise KeyError_(f"{f['label']} is needed for {m['title']}.")
        if len(v) > 512 or re.search(r'\s', v):
            raise KeyError_(f"{f['label']} doesn't look like a key (spaces, or far too long).")
        clean[f['name']] = v
    _check_shape(m, clean)
    data = secrets.read_json(FILE)
    data[mid] = clean
    secrets.write_json(FILE, data)
    now = int(clock.now())
    conn = db.connect()
    try:
        with conn:
            conn.execute('INSERT INTO marketplace_keys_meta (id, fields, added_at, updated_at) VALUES (?,?,?,?) '
                         'ON CONFLICT(id) DO UPDATE SET fields=excluded.fields, updated_at=excluded.updated_at, '
                         'last_check_at=NULL, last_check_result=NULL',
                         (mid, ','.join(clean), now, now))
    finally:
        conn.close()
    _changed()


def _check_shape(m, fields):
    """Local checks only: the documented shape of each part, and for DMarket
    that the secret key (seed + public key) belongs with the public key."""
    auth = m['auth']
    patterns = (auth.get('key_shape') or {}).get('patterns') or {}
    labels = {f['name']: f['label'] for f in auth['fields']}
    for name, pat in patterns.items():
        if not re.fullmatch(pat, fields.get(name, '')):
            n = re.search(r'\{(\d+)\}', pat)
            raise KeyError_(f"{labels[name]} for {m['title']} is {n.group(1) if n else 'a fixed number of'} "
                            f"lowercase hex characters; this one isn't.")
    if auth.get('style') == 'dmarket_ed25519':
        secret = bytes.fromhex(fields['secret_key'])
        if secret[32:].hex() != fields['public_key'] or ed25519.public_key(secret[:32]).hex() != fields['public_key']:
            raise KeyError_("That public key and secret key don't belong together. Copy both from the same "
                            "DMarket key pair.")


def remove(mid):
    data = secrets.read_json(FILE)
    if data.pop(mid, None) is not None:
        secrets.write_json(FILE, data)
    conn = db.connect()
    try:
        with conn:
            conn.execute('DELETE FROM marketplace_keys_meta WHERE id=?', (mid,))
    finally:
        conn.close()
    _changed()


def _changed():
    from marketplaces import markets          # markets imports this module
    markets.invalidate()


def tail(mid):
    """The last 4 characters of a saved key's first part (an API key, a
    client id, a public key), worked out here so a page can say "key saved
    ··ab12" without ever being sent the key. None when nothing is saved or
    the part is too short to hide the rest."""
    k = get(mid)
    m = registry.get(mid) or {}
    names = [f['name'] for f in (m.get('auth') or {}).get('fields') or []]
    v = str((k or {}).get(names[0]) or '') if names else ''
    return v[-4:] if len(v) >= 12 else None


def status(mid):
    conn = db.connect()
    try:
        r = conn.execute('SELECT * FROM marketplace_keys_meta WHERE id=?', (mid,)).fetchone()
    finally:
        conn.close()
    saved = get(mid) is not None
    end = tail(mid) if saved else None
    if not r:
        return {'saved': saved, 'tail': end, 'fields': [], 'added_at': None, 'last_check_at': None,
                'last_check_result': None}
    return {'saved': saved, 'tail': end, 'fields': [f for f in (r['fields'] or '').split(',') if f],
            'added_at': r['added_at'], 'updated_at': r['updated_at'],
            'last_check_at': r['last_check_at'], 'last_check_result': r['last_check_result']}


def split(text):
    """The parts of a pasted key: 'id:secret', 'id secret', or two lines."""
    parts = [p for p in re.split(r'[\s:]+', str(text or '').strip()) if p]
    return parts


def guess(text):
    """Shape-only: which manifests a pasted key could belong to. Sends nothing.
    -> {'candidates': [{id, title, why}], 'fields': {...} when one fits}"""
    parts = split(text)
    specific, loose = [], []
    for m in registry.load_all().values():
        auth = m.get('auth') or {}
        shape = auth.get('key_shape') or {}
        if not m.get('documented') or not auth.get('fields') or not shape:
            continue
        if shape.get('parts') and len(parts) != shape['parts']:
            continue
        cand = {'id': m['id'], 'title': m['title'],
                'why': f"It has {len(parts)} part{'s' if len(parts) != 1 else ''}: "
                       f"{m['title']} keys are {shape.get('hint', 'that shape')}.",
                'can_check': bool((m.get('capabilities') or {}).get('whoami'))}
        if shape.get('patterns'):
            fields = _assign(shape['patterns'], parts)
            if fields is not None:
                specific.append((cand, fields))
        else:
            loose.append((cand, dict(zip([f['name'] for f in auth['fields']], parts))))
    # A documented exact shape (DMarket's hex lengths) beats a loose one (Skinport: any two parts).
    out = specific or loose
    return {'candidates': [c for c, _ in out], 'fields': out[0][1] if len(out) == 1 else None}


def _assign(patterns, parts):
    """Each part to the one field whose documented pattern it fits, in any order; None if not all fit."""
    out = {}
    for p in parts:
        hits = [n for n, pat in patterns.items() if n not in out and re.fullmatch(pat, p)]
        if len(hits) != 1:
            return None
        out[hits[0]] = p
    return out if len(out) == len(patterns) else None



def check(mid):
    """One documented account request to this marketplace with its own key."""
    key = get(mid)
    if not key:
        return {'ok': False, 'code': 'no_key', 'message': 'No key saved for that marketplace.'}
    r = client.fetch(mid, 'whoami', key=key)
    result = 'ok' if r['ok'] else r['code']
    conn = db.connect()
    try:
        with conn:
            conn.execute('UPDATE marketplace_keys_meta SET last_check_at=?, last_check_result=? WHERE id=?',
                         (int(clock.now()), result, mid))
    finally:
        conn.close()
    if r['ok']:
        from portfolio import pricing
        pricing.keep_account_fee(mid, r.get('data'))
        return {'ok': True, 'code': 'ok', 'message': f"{registry.get(mid)['title']} accepted the key."}
    return {'ok': False, 'code': r['code'], 'message': r['message']}
