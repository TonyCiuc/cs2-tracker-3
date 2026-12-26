"""core/http.py -- the one fetch seam. Every request this app sends to the
outside world goes through request(source, family, method, url, ...):

  1. backoff  -- while (source, family) is waiting, nothing is sent:
                 status SKIPPED, `reason` says until when;
  2. budget   -- a budgeted request is held back (SKIPPED) once the source's
                 hourly budget is spent;
  3. send     -- through the transport (injectable: tests and the offline
                 demo use ScriptedTransport; the default is urllib);
  4. log      -- every request that went out is counted with its outcome and
                 latency (core/request_log.py);
  5. react    -- a 429 or a soft limit starts or extends the wait, honouring
                 Retry-After; a 2xx ends a finished wait.

No retries here, on purpose: callers decide (Track2's rule too). A
network failure is status 0 with `error`, never an exception.
"""
import gzip
import json
import time
import urllib.error
import urllib.request

from core import backoff, budget, clock, fetch_mode, fetch_status, ratelimit, redact, request_log as rlog
from core import troubleshoot

SKIPPED = -1
# urllib follows redirects; the URL it ended on comes back as this pseudo
# header, so a Steam page that bounced to /login/ can be told apart.
FINAL_URL_HEADER = 'X-Track2P-Final-URL'


def has_brotli():
    try:
        import brotli  # noqa: F401
        return True
    except ImportError:
        return False

USER_AGENT = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36')


class Response:
    __slots__ = ('status', 'headers', 'body', 'error', 'reason', 'soft_limited', 'elapsed_ms', '_json')

    def __init__(self, status, headers=None, body=b'', error=None, reason=None):
        self.status = status
        self.headers = list(headers or [])     # [(name, value)], repeats kept (Set-Cookie)
        self.body = body or b''
        self.error = error
        self.reason = reason
        self.soft_limited = False
        self.elapsed_ms = None
        self._json = Ellipsis

    @property
    def login_redirect(self):
        """Steam sent a signed-in page's request to its login page."""
        where = self.header(FINAL_URL_HEADER) or ''
        if 300 <= (self.status or 0) < 400:
            where += ' ' + (self.header('Location') or '')
        return '/login' in where

    @property
    def ok(self):
        return 200 <= (self.status or 0) < 300

    def header(self, name):
        name = name.lower()
        for k, v in self.headers:
            if k.lower() == name:
                return v
        return None

    def get_all(self, name):
        name = name.lower()
        return [v for k, v in self.headers if k.lower() == name]

    def json(self):
        """The parsed body, or None when it isn't JSON (or is JSON `null`)."""
        if self._json is Ellipsis:
            try:
                self._json = json.loads(self.body.decode('utf-8'))
            except (UnicodeDecodeError, ValueError):
                self._json = None
        return self._json


class UrllibTransport:
    """The real network. send() returns (status, headers, body); a failure
    to get any answer raises. Brotli is read only when the optional
    `brotli` package is installed (decodes_brotli)."""

    def __init__(self):
        self.decodes_brotli = has_brotli()

    def send(self, method, url, headers, data, timeout):
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                status, hdrs, body, final = r.status, list(r.headers.items()), r.read(), r.geturl()
        except urllib.error.HTTPError as e:
            status, hdrs, body = e.code, list(e.headers.items()) if e.headers else [], e.read() or b''
            final = e.geturl()
        enc = next((v.lower() for k, v in hdrs if k.lower() == 'content-encoding'), '')
        if enc == 'gzip':
            body = gzip.decompress(body)
        elif enc == 'br':
            import brotli                      # only asked for when importable (has_brotli())
            body = brotli.decompress(body)
        if final and final != url:
            hdrs.append((FINAL_URL_HEADER, final))
        return status, hdrs, body


class ScriptedTransport:
    """Replies from a script: add(method, url_prefix, ...) queues a reply for
    every URL starting with the prefix (the longest matching prefix wins).
    Queued replies are used in order and the last one repeats. An unscripted
    request fails loudly. `calls` records (method, url, headers, data)."""

    decodes_brotli = True

    def __init__(self):
        self.routes = {}
        self.calls = []

    def add(self, method, prefix, status=200, body=b'', headers=None, error=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode('utf-8')
        elif isinstance(body, str):
            body = body.encode('utf-8')
        if isinstance(headers, dict):
            headers = list(headers.items())
        self.routes.setdefault((method, prefix), []).append(
            {'status': status, 'body': body, 'headers': headers or [], 'error': error})
        return self

    def reset(self, method, prefix):
        self.routes.pop((method, prefix), None)

    def send(self, method, url, headers, data, timeout):
        self.calls.append((method, url, dict(headers or {}), data))
        match = [p for (m, p) in self.routes if m == method and url.startswith(p)]
        assert match, f'unscripted request: {method} {redact.redact_url(url)}'
        queue = self.routes[(method, max(match, key=len))]
        reply = queue.pop(0) if len(queue) > 1 else queue[0]
        if reply['error'] is not None:
            raise reply['error']
        return reply['status'], reply['headers'], reply['body']


_transport = None


def set_transport(t):
    global _transport
    _transport = t


_real = None


def transport():
    global _real
    if _transport is not None:
        return _transport
    if _real is None:
        _real = UrllibTransport()
    return _real


def admit(source, family, *, budgeted=True):
    """None when a request to (source, family) may go out now; otherwise why
    nothing may be sent (steps 1-2 of request(): Steam-off, a running wait,
    a documented window, the hourly budget). Sends nothing.

    Merged app (cs2tracker): the tracker's own fetchers ask this too, so the
    whole app shares ONE wait, ONE window and ONE budget per source."""
    if source == 'steam':
        off = fetch_mode.off_message()
        if off:
            return off
    end = backoff.until(source, family)
    if end is not None:
        return backoff.format_wait(source, end)
    held = ratelimit.admit(source)
    if held:
        return held
    if budgeted:
        left = budget.left(source)
        if left is not None and left <= 0:
            s = budget.status(source)
            return (f"this hour's {backoff.source_name(source)} budget "
                    f"({s['budget']} requests) is used up; it resets at "
                    f"{backoff.clock_time(s['resetsAt'])}")
        keep = budget.reserved(source, family) if left is not None else 0
        if keep and left <= keep:
            s = budget.status(source)
            return (f"the last {keep} of this hour's {backoff.source_name(source)} budget are kept for an "
                    f"account read that is waiting; it resets at {backoff.clock_time(s['resetsAt'])}")
    return None


def record(source, family, status, started, *, latency_ms=None, retry_after=None, soft_limited=False,
           login_redirect=False):
    """Account for one request that went out (steps 4-5 of request()): log it
    and react to it -- a 429 or a soft limit starts or extends the wait,
    honouring Retry-After; a 2xx ends a finished wait. `status` 0 / None means
    no answer at all. Used by request() and by the tracker's own fetchers."""
    if not status:
        rlog.record(source, family, None, latency_ms=latency_ms)
        fetch_status.note_error(source, family, 'offline', 0)
        return
    ratelimit.sent(source)
    rlog.record(source, family, status, soft_limited=soft_limited, latency_ms=latency_ms, other=login_redirect)
    if status == 429 or soft_limited:
        end = backoff.rate_limited(source, family, backoff.parse_retry_after(retry_after), status=status,
                                   detail='soft limit: an empty reply' if soft_limited else None)
        fetch_status.note_error(source, family, troubleshoot.classify(
            source, status, soft_limited=soft_limited,
            wait_s=(end - clock.now()) if end else None), status)
    elif 200 <= status < 300 and not login_redirect:
        backoff.succeeded(source, family, started)
    else:
        fetch_status.note_error(source, family, troubleshoot.classify(
            source, status, login_redirect=login_redirect), status)


def request(source, family, method, url, *, headers=None, data=None, timeout=20,
            budgeted=True, soft_limited=None):
    """Send one request through every seam. Returns a Response; never raises
    for a network failure (status 0, `error` set)."""
    held = admit(source, family, budgeted=budgeted)
    if held:
        return Response(SKIPPED, reason=held)
    hdrs = {'User-Agent': USER_AGENT, **(headers or {})}
    started = clock.now()
    t0 = time.perf_counter()
    try:
        status, rh, body = transport().send(method, url, hdrs, data, timeout)
        resp = Response(status, rh, body)
    except AssertionError:
        raise                                   # a test's unscripted request
    except Exception as e:
        resp = Response(0, error=f"couldn't reach {backoff.source_name(source)} ({type(e).__name__})")
    resp.elapsed_ms = int((time.perf_counter() - t0) * 1000)
    if resp.status == 0:
        record(source, family, 0, started, latency_ms=resp.elapsed_ms)
        return resp
    resp.soft_limited = bool(soft_limited and resp.ok and soft_limited(resp))
    record(source, family, resp.status, started, latency_ms=resp.elapsed_ms,
           retry_after=resp.header('Retry-After'), soft_limited=resp.soft_limited,
           login_redirect=resp.login_redirect)
    return resp
