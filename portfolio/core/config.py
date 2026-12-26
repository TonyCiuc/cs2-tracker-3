"""core/config.py -- every setting this app reads, in one place.

Settings come from the environment (or a `.env` file next to app.py, read
once at start by app.py). Nothing here is a secret: keys and tokens live in
the secrets folder, never in config.

  TRACK2P_DATA        the data folder (default ./data next to app.py)
  TRACK2P_HOST        the address to bind (default 127.0.0.1: this machine only)
  TRACK2P_PORT        the port (default 5070). Track2's own ports are refused,
                      so both apps can run side by side on the owner's PC.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEFAULT_PORT = 5070
DEFAULT_HOST = '127.0.0.1'
# Track2 and its tools use these; this app must never take one of them.
RESERVED_PORTS = frozenset({5000, 5001, 5055, 5056, 5057, 5058})


class ConfigError(ValueError):
    """A setting that can't be used. The message is safe to show."""


def data_dir():
    """The data folder, read at call time so a test's env applies."""
    d = os.environ.get('TRACK2P_DATA', '').strip()
    return os.path.abspath(d) if d else os.path.join(ROOT, 'data')


def db_path():
    return os.path.join(data_dir(), 'portfolio.db')


def secrets_dir():
    return os.path.join(data_dir(), 'secrets')


def host():
    return os.environ.get('TRACK2P_HOST', '').strip() or DEFAULT_HOST


def port(value=None):
    raw = value if value is not None else os.environ.get('TRACK2P_PORT', '').strip()
    if raw in (None, ''):
        return DEFAULT_PORT
    try:
        p = int(raw)
    except (TypeError, ValueError):
        raise ConfigError(f'TRACK2P_PORT must be a number, not {raw!r}')
    if not 1 <= p <= 65535:
        raise ConfigError(f'TRACK2P_PORT {p} is out of range')
    if p in RESERVED_PORTS:
        raise ConfigError(f'port {p} is used by Track2; pick another (default {DEFAULT_PORT})')
    return p


def load_env_file(path=None):
    """Read KEY=VALUE lines from .env into os.environ, never overriding
    anything already set. A missing file is fine."""
    path = path or os.path.join(ROOT, '.env')
    try:
        with open(path, encoding='utf-8') as f:
            lines = f.read().splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        k, _, v = line.partition('=')
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
