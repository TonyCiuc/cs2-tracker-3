#!/usr/bin/env python3
"""app.py -- Track2-Portfolio: the Portfolio dashboard and the Tokens area,
on its own, for owner and his friends.

A stdlib http.server bound to 127.0.0.1 by default. `dispatch()` is the
whole router: a pure (method, path, body, headers) -> (status, headers,
body) function, so tests call it directly and the HTTP handler is a thin
shell around it.

Run:  python app.py            (port from TRACK2P_PORT, default 5070)
"""
import json
import mimetypes
import os
import sys
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from core import coalesce, config, db, redact


def _read_version():
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'VERSION'), encoding='utf-8') as f:
            return f.read().strip() or '0.0.0'
    except OSError:
        return '0.0.0'


VERSION = _read_version()
WEB = os.path.join(config.ROOT, 'web')
STATIC_PREFIXES = ('/css/', '/js/', '/vendor/')
STATIC_HANDLERS = []   # (prefix, fn(path) -> response or None), from feature modules

# (method, path) -> handler(req) -> (status, payload) | (status, headers, bytes)
ROUTES = {}
_STARTED = time.time()


class HttpError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Request:
    __slots__ = ('method', 'path', 'query', 'body', 'headers')

    def __init__(self, method, path, query, body, headers):
        self.method, self.path, self.query, self.body, self.headers = method, path, query, body, headers

    def json(self):
        if not self.body:
            return {}
        try:
            j = json.loads(self.body.decode('utf-8'))
        except (UnicodeDecodeError, ValueError):
            raise HttpError(400, 'The request body is not valid JSON.')
        if not isinstance(j, dict):
            raise HttpError(400, 'The request body must be a JSON object.')
        return j

    def arg(self, name, default=None):
        v = self.query.get(name)
        return v[0] if v else default


def route(method, path):
    def deco(fn):
        ROUTES[(method, path)] = fn
        return fn
    return deco


def _json(status, payload):
    body = json.dumps(payload, separators=(',', ':')).encode('utf-8')
    return status, {'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store'}, body


def ok(data=None):
    return 200, {'ok': True, 'data': data}


class FileBody:
    """A response body sent from its file as it is read (1 Nov 2026: a backup to
    download can be a 1 GB database). Each request opens the file itself, so one
    shared by coalesce.together is still safe. len() is the Content-Length."""

    def __init__(self, path):
        self.path = path
        self.size = os.path.getsize(path)

    def __len__(self):
        return self.size

    def write_to(self, out):
        with open(self.path, 'rb') as f:
            left = self.size             # the size sent in the headers, even if the file grows
            while left > 0:
                chunk = f.read(min(1 << 20, left))
                if not chunk:
                    break
                out.write(chunk)
                left -= len(chunk)


def write_body(out, body):
    """The servers' last step: bytes as they are, a FileBody from its file."""
    if isinstance(body, FileBody):
        body.write_to(out)
    else:
        out.write(body)


def _static(path):
    rel = 'index.html' if path in ('/', '/index.html') else path.lstrip('/')
    full = os.path.realpath(os.path.join(WEB, rel))
    if not full.startswith(os.path.realpath(WEB) + os.sep) or not os.path.isfile(full):
        return None
    ctype = mimetypes.guess_type(full)[0] or 'application/octet-stream'
    if ctype.startswith('text/') or ctype in ('application/javascript', 'image/svg+xml'):
        ctype += '; charset=utf-8'
    with open(full, 'rb') as f:
        return 200, {'Content-Type': ctype, 'Cache-Control': 'no-cache'}, f.read()


def _same_origin(headers):
    """POSTs must be JSON and, when the browser says where they came from,
    come from this app. Stops a web page elsewhere from driving it."""
    ctype = (headers.get('Content-Type') or '').split(';')[0].strip().lower()
    if ctype != 'application/json':
        return False
    origin = headers.get('Origin')
    if not origin:
        return True
    return urllib.parse.urlsplit(origin).netloc == (headers.get('Host') or '')


def dispatch(method, raw_path, body, headers):
    parts = urllib.parse.urlsplit(raw_path)
    path = parts.path or '/'
    query = urllib.parse.parse_qs(parts.query)
    handler = ROUTES.get((method, path))
    if handler is None:
        if method == 'GET' and (path in ('/', '/index.html') or path.startswith(STATIC_PREFIXES)):
            got = _static(path)
            if got:
                return got
        if method == 'GET':
            for prefix, fn in STATIC_HANDLERS:
                if path.startswith(prefix):
                    got = fn(path)
                    if got:
                        return got
        if any(p == path for (_, p) in ROUTES):
            return _json(405, {'ok': False, 'error': 'Method not allowed.'})
        return _json(404, {'ok': False, 'error': 'Not found.'})
    if method == 'POST' and not _same_origin(headers):
        return _json(403, {'ok': False, 'error': 'Refused: not a same-origin JSON request.'})
    try:
        if method == 'GET':                  # reads: a burst of the same one is built once
            out = coalesce.together((path, parts.query), lambda: handler(Request(method, path, query, body, headers)))
        else:
            out = handler(Request(method, path, query, body, headers))
    except HttpError as e:
        return _json(e.status, {'ok': False, 'error': str(e)})
    except Exception as e:   # never leak a traceback (or anything in it) to the page
        # The log gets the whole traceback, redacted: the class name alone left
        # the 2026-10-08 IntegrityError untraceable from the journal.
        print(f'[APP] {method} {path} failed: {type(e).__name__}', flush=True)
        print(redact.redact_text(traceback.format_exc()), flush=True)
        return _json(500, {'ok': False, 'error': f'Internal error ({type(e).__name__}).'})
    if method == 'POST' and path not in NOT_CHANGES:   # a change: pages work their flags and changes out again
        for fn in _WRITE_HOOKS:
            fn()
    if len(out) == 3:
        return out
    return _json(*out)


# ── Hooks the feature modules register into ───────────────────────────────

_BOOT_HOOKS = []      # run by boot(), after the DB exists
_WRITE_HOOKS = []     # run after every successful POST (flags/confirmations: read again)
# POSTs that change nothing those depend on: each one made the next page work
# everything out again while it waited (core/warm; 19 s live, 26 Oct 2026)
NOT_CHANGES = {'/api/market_strip/names',      # a read: the Inventory's names, too many for a GET
               '/api/alerts/seen',             # a pop-up dismissed: only the alert's seen time
               '/api/backups/delete',          # a backup file gone: nothing a page works out
               '/api/combos/save', '/api/combos/delete', '/api/combos/loadout'}   # Combos: 3D looks only
_HEALTH_EXTRAS = []   # each returns a dict merged into /health


def _health_extra():
    out = {}
    for fn in _HEALTH_EXTRAS:
        out.update(fn())
    return out


# ── Routes: system ─────────────────────────────────────────────────────────

@route('GET', '/health')
def health(req):
    return 200, {'ok': True, 'app': 'track2-portfolio', 'version': VERSION,
                 'schema_version': db.schema_version(), 'uptime_s': int(time.time() - _STARTED),
                 **_health_extra()}


ROUTES[('GET', '/api/health')] = health


@route('GET', '/api/fetch/status')
def fetch_status(req):
    """What is being fetched: per source and family, requests this hour and
    in 24 h, latency, last refusal, running waits and the budget."""
    from core import fetch_status
    return ok(fetch_status.panel())


@route('POST', '/api/fetch/mode')
def fetch_mode_set(req):
    from core import fetch_mode
    r = fetch_mode.set_override(req.json().get('mode'))
    if not r['ok']:
        raise HttpError(400, r['error'])
    return ok(r['fetchMode'])


@route('POST', '/api/fetch/budget')
def fetch_budget_set(req):
    from core import budget
    r = budget.set_setting('steam', req.json().get('steam'))
    if not r['ok']:
        raise HttpError(400, r['error'])
    return ok(r['budget'])


# ── Boot and serve ─────────────────────────────────────────────────────────

def boot():
    """Everything first run needs: the data folder and the DB schema."""
    db.init()
    for fn in _BOOT_HOOKS:
        fn()


class Handler(BaseHTTPRequestHandler):
    server_version = 'Track2-Portfolio'
    sys_version = ''

    def _handle(self, method):
        n = int(self.headers.get('Content-Length') or 0)
        if n > 1_000_000:
            status, hdrs, body = _json(413, {'ok': False, 'error': 'Request too large.'})
        else:
            raw = self.rfile.read(n) if n else b''
            status, hdrs, body = dispatch(method, self.path, raw, self.headers)
        self.send_response(status)
        for k, v in hdrs.items():
            self.send_header(k, v)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        write_body(self.wfile, body)

    def do_GET(self):
        self._handle('GET')

    def do_POST(self):
        self._handle('POST')

    def log_message(self, fmt, *args):
        # Quiet: only errors are printed, and only the path (never a query).
        if len(args) > 1 and str(args[1]).startswith(('4', '5')):
            sys.stderr.write('[HTTP] %s %s -> %s\n' % (self.command, self.path.split('?')[0], args[1]))


def make_server(host=None, port=None):
    boot()
    return ThreadingHTTPServer((host or config.host(), config.port() if port is None else port), Handler)


def main():
    config.load_env_file()
    try:
        port = config.port()
    except config.ConfigError as e:
        print(f'[APP] {e}', flush=True)
        return 2
    boot()
    try:
        srv = ThreadingHTTPServer((config.host(), port), Handler)
    except OSError as e:
        print(f'[APP] cannot listen on {config.host()}:{port} ({e.strerror or e}). '
              f'Is Track2-Portfolio already running?', flush=True)
        return 1
    print(f'[APP] Track2-Portfolio {VERSION} on http://{config.host()}:{port}/  data: {config.data_dir()}',
          flush=True)
    from core import scheduler
    scheduler.start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


# The feature modules register their routes and hooks on import. Run as a
# script, this module is __main__; alias it so `import app` in them finds
# this one rather than loading a second copy.
sys.modules.setdefault('app', sys.modules[__name__])
import steam.routes  # noqa: E402,F401
import portfolio.routes  # noqa: E402,F401
import marketplaces.routes  # noqa: E402,F401
from portfolio import confirmations as _confirmations, flags as _flags, how_got as _how_got  # noqa: E402
from portfolio import dashboard as _dashboard, market_strip as _market_strip, price_moves as _price_moves  # noqa: E402
from portfolio import moves_list as _moves_list  # noqa: E402
_WRITE_HOOKS.extend([_flags.stale, _confirmations.stale, _how_got.stale, _market_strip.stale, _price_moves.stale, _moves_list.stale,
                     _dashboard.stale])

if __name__ == '__main__':
    sys.exit(main())
