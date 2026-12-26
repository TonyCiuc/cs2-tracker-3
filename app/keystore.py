"""keystore.py -- ONE encrypted key store for the whole app (spec
.scratch/portfolio-merge Q22, Q31).

Every secret the app holds lives here, in data/secrets/ (CS2T_SECRETS_DIR
overrides it; tests and the offline server point it at a temp folder):

  marketplace_keys.json   CSFloat, DMarket, Waxpeer, Skinport, SteamApis keys
                          (the Portfolio app's keys; CSFloat is the tracker's too)
  steam_web_api_key.json  the Steam Web API key (both halves)
  steam_auth.json         the Steam sign-in refresh tokens (QR sign-in)
  steam_sessions.json     the web cookies minted from them

ENCRYPTION. On Windows each file is encrypted with DPAPI for the current
Windows user (CryptProtectData), stored as <name>.dpapi: a copy of the folder
on another PC or under another Windows user cannot be read -- restoring a
backup elsewhere means signing in again and re-entering keys (accepted, Q22).
Elsewhere (the Pi) DPAPI does not exist; files stay plain JSON, owner-only
(chmod 0600), which is what the Portfolio app did before. The folder itself is
owner-only on both (core/secure_file.py).

API: the Portfolio app's old core/secrets module, which this replaces:
ensure(), private(), read_json(name) -> dict ({} when missing),
write_json(name, data). Plus migrate_env() and the two key getters the
tracker reads.

MIGRATION, automatic and verified (never blind):
  * a plain file the Portfolio app left in its old folder
    (data/portfolio/secrets/<name>) is encrypted here on first read, read
    back, and only then deleted;
  * keys in .env (CSFLOAT_API_KEY, STEAM_API_KEY) are moved in once and blanked
    in .env; the old .env is kept INSIDE this owner-only folder until the user
    rotates the keys.
Nothing here ever prints or logs a value.
"""
import json
import os
import re
import sys
import time

from paths import ROOT, rooted

ENTROPY = b'cs2tracker-keystore-v1'
_NAME = re.compile(r'^[A-Za-z0-9_.-]{1,64}$')
_IS_WIN = os.name == 'nt'
LEGACY_DIRS = (os.path.join('data', 'portfolio', 'secrets'),)
ENV_MOVES = {   # .env name -> (store file, how to put it in)
    'CSFLOAT_API_KEY': 'marketplace_keys.json',
    'STEAM_API_KEY': 'steam_web_api_key.json',
}


# ── DPAPI (Windows), stdlib ctypes only ──────────────────────────────────
if _IS_WIN:
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.WinDLL('crypt32', use_last_error=True)
    _kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    _crypt32.CryptProtectData.argtypes = [ctypes.POINTER(_Blob), wintypes.LPCWSTR, ctypes.POINTER(_Blob),
                                          ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    _crypt32.CryptProtectData.restype = wintypes.BOOL
    _crypt32.CryptUnprotectData.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.POINTER(_Blob),
                                            ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    _crypt32.CryptUnprotectData.restype = wintypes.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _UI_FORBIDDEN = 0x1

    def _in(b):
        buf = ctypes.create_string_buffer(b, len(b))
        return _Blob(len(b), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    def _out(blob):
        try:
            return ctypes.string_at(blob.pbData, blob.cbData)
        finally:
            _kernel32.LocalFree(ctypes.cast(blob.pbData, ctypes.c_void_p))

    def protect(data):
        src, _k1 = _in(data)
        ent, _k2 = _in(ENTROPY)
        out = _Blob()
        if not _crypt32.CryptProtectData(ctypes.byref(src), 'cs2tracker', ctypes.byref(ent), None, None,
                                         _UI_FORBIDDEN, ctypes.byref(out)):
            raise OSError(ctypes.get_last_error(), 'CryptProtectData failed')
        return _out(out)

    def unprotect(data):
        src, _k1 = _in(data)
        ent, _k2 = _in(ENTROPY)
        out = _Blob()
        if not _crypt32.CryptUnprotectData(ctypes.byref(src), None, ctypes.byref(ent), None, None,
                                           _UI_FORBIDDEN, ctypes.byref(out)):
            raise OSError(ctypes.get_last_error(), 'CryptUnprotectData failed (another Windows user or PC?)')
        return _out(out)
else:
    protect = unprotect = None


def encrypted():
    """True when files are DPAPI-encrypted (Windows)."""
    return protect is not None


def folder():
    return os.environ.get('CS2T_SECRETS_DIR') or rooted('data', 'secrets')


def _secure_file():
    """The Portfolio app's owner-only helper (icacls on Windows, chmod elsewhere)."""
    pf = rooted('portfolio')
    if pf not in sys.path:
        sys.path.insert(0, pf)
    from core import secure_file
    return secure_file


def ensure():
    """Create the folder, owner-only. Returns private()."""
    d = folder()
    os.makedirs(d, exist_ok=True)
    try:
        _secure_file().harden(d, directory=True)
    except Exception:
        pass
    return private()


def private():
    """True when the folder exists and nobody but this user can read it."""
    d = folder()
    try:
        return os.path.isdir(d) and _secure_file().is_private(d, directory=True)
    except Exception:
        return False


def _check(name):
    if not _NAME.match(str(name or '')):
        raise ValueError('bad secret file name')
    return name


def _path(name):
    return os.path.join(folder(), _check(name) + ('.dpapi' if encrypted() else ''))


def _write_raw(name, data):
    d = folder()
    os.makedirs(d, exist_ok=True)
    blob = json.dumps(data, separators=(',', ':')).encode('utf-8')
    if encrypted():
        blob = protect(blob)
    p = _path(name)
    tmp = p + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(blob)
    os.replace(tmp, p)
    try:
        _secure_file().harden(p)
    except Exception:
        pass


def _read_raw(name):
    p = _path(name)
    if not os.path.exists(p):
        return None
    with open(p, 'rb') as f:
        blob = f.read()
    if encrypted():
        blob = unprotect(blob)
    v = json.loads(blob.decode('utf-8'))
    return v if isinstance(v, dict) else {}


def _migrate_legacy(name):
    """A plain file the Portfolio app left in its old folder: encrypt it here,
    read it back, and only when it reads back identical delete the plain one."""
    for rel in LEGACY_DIRS:
        old = os.path.join(ROOT, rel, _check(name))
        if not os.path.isfile(old):
            continue
        try:
            with open(old, encoding='utf-8') as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        _write_raw(name, data)
        if _read_raw(name) == data:
            try:
                os.remove(old)
            except OSError:
                pass
        return data
    return None


def read_json(name):
    """The secret file's dict ({} when there is none). Never raises for a
    missing or unreadable file: an unreadable one (copied from another PC) is
    treated as absent, so the user is asked to sign in / re-enter the key."""
    try:
        v = _read_raw(name)
        if v is None:
            v = _migrate_legacy(name)
        return v or {}
    except Exception:
        return {}


def write_json(name, data):
    if not isinstance(data, dict):
        raise ValueError('a secret file holds an object')
    _write_raw(name, data)


# ── the tracker's two keys ───────────────────────────────────────────────
def csfloat_key():
    k = read_json('marketplace_keys.json').get('csfloat')
    return (k.get('api_key') or '').strip() if isinstance(k, dict) else ''


def steam_web_key():
    return str(read_json('steam_web_api_key.json').get('key') or '').strip()


def migrate_env(env_path=None):
    """Move CSFLOAT_API_KEY / STEAM_API_KEY from .env into the store (once),
    blank them in .env, and keep the old .env inside this owner-only folder.
    -> list of key NAMES moved (never values). Only when the store can be
    encrypted, so a key never moves from .env into a weaker place."""
    if not encrypted():
        return []
    env_path = env_path or os.path.join(ROOT, '.env')
    try:
        with open(env_path, encoding='utf-8') as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    found = {}
    for line in lines:
        s = line.strip()
        if s.startswith('#') or '=' not in s:
            continue
        k, v = s.split('=', 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k in ENV_MOVES and v:
            found[k] = v
    if not found:
        return []
    ensure()
    for k, v in found.items():
        if k == 'CSFLOAT_API_KEY':
            data = read_json('marketplace_keys.json')
            if not (isinstance(data.get('csfloat'), dict) and data['csfloat'].get('api_key')):
                data['csfloat'] = {'api_key': v}
                write_json('marketplace_keys.json', data)
        elif k == 'STEAM_API_KEY':
            if not steam_web_key():
                write_json('steam_web_api_key.json', {'key': v})
    # verify before touching .env: the store must hold every moved key
    if found.get('CSFLOAT_API_KEY') and not csfloat_key():
        return []
    if found.get('STEAM_API_KEY') and not steam_web_key():
        return []
    stamp = time.strftime('%Y%m%d-%H%M%S')
    keep = os.path.join(folder(), f'env-before-keystore-{stamp}.txt')
    with open(keep, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    try:
        _secure_file().harden(keep)
    except Exception:
        pass
    out = []
    for line in lines:
        s = line.strip()
        k = s.split('=', 1)[0].strip() if ('=' in s and not s.startswith('#')) else None
        if k in found:
            out.append(f'# {k} moved to the encrypted key store on {time.strftime("%Y-%m-%d")} '
                       f'(Settings -> Keys to change it)')
            out.append(f'{k}=')
        else:
            out.append(line)
    tmp = env_path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write('\n'.join(out) + '\n')
    os.replace(tmp, env_path)
    return sorted(found)
