#!/usr/bin/env python3
"""A garbled number in a request is refused with a plain 400, never a 500.

Five routes read numbers with a bare int(): `days=abc` raised ValueError and
the handler answered 500 with Python's message. This starts the real
handler on a throwaway database (network blocked) and checks each answers
400 with a message naming the parameter, and that a sane request still
works, with an over-large limit trimmed.

    python -X utf8 tools/test_bad_params.py
"""
import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _no_net(req, *a, **k):
    raise OSError('network blocked in test_bad_params')


urllib.request.urlopen = _no_net
TMP = tempfile.mkdtemp(prefix='bad-params-')
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets'),
                   'CS2T_SPEED_DIR': TMP})
sys.path.insert(0, os.path.join(ROOT, 'app'))
import server  # noqa: E402

server.DB_PATH = os.path.join(TMP, 'cs2tracker.db')
server.init_db()
srv = server.http.server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


def get(path):
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=20)
    c.request('GET', path, headers={'Host': f'localhost:{PORT}'})
    r = c.getresponse()
    body = r.read()
    c.close()
    try:
        return r.status, json.loads(body)
    except ValueError:
        return r.status, body


print('a garbled number')
for path, param in (('/api/history/db?name=x&days=abc', 'days'),
                    ('/api/search/fuzzy?q=ak&limit=abc', 'limit'),
                    ('/api/steam/history?name=x&days=abc', 'days'),
                    ('/api/history/search?q=a&limit=abc', 'limit'),
                    ('/api/steam/top?count=abc', 'count')):
    st, j = get(path)
    err = j.get('error', '') if isinstance(j, dict) else ''
    chk(f'{path.split("?")[0]} {param}=abc -> 400 naming {param}',
        st == 400 and j.get('ok') is False and param in err and 'invalid literal' not in err, (st, err))

print('a sane request')
st, j = get('/api/search/fuzzy?q=a&limit=100000')     # 'a' matches 82 skins
chk('an over-large limit is trimmed, not refused', st == 200 and 0 < len(j.get('data') or []) <= 50,
    (st, len(j.get('data') or []) if isinstance(j, dict) else j))

srv.shutdown()
print()
shutil.rmtree(TMP, ignore_errors=True)
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
