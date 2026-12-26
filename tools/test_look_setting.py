#!/usr/bin/env python3
"""One look (Phase U, 2026-10-12).

The classic look was removed, so /pf/api/look always answers "new". An old
page that still posts "classic" gets "new" back rather than an error;
anything but classic or new is still refused, and so is a POST from another
site. web/index.html always opens the New look (checked in a browser by
tools/check_mobile.py).

    python -X utf8 tools/test_look_setting.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='look-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import db  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
import app as pfapp  # noqa: E402   (the Portfolio's router)

HDR = {'Content-Type': 'application/json'}


def call(method, body=None):
    st, _, raw = pfapp.dispatch(method, '/api/look', json.dumps(body).encode() if body is not None else b'', HDR)
    return st, json.loads(raw)


st, j = call('GET')
chk('the one look is new', st == 200 and (j.get('data') or {}).get('look') == 'new', (st, j))
st, j = call('POST', {'look': 'new'})
chk('posting new answers new', st == 200 and (j.get('data') or {}).get('look') == 'new', (st, j))
st, j = call('POST', {'look': 'classic'})
chk('an old page posting classic gets new, not an error',
    st == 200 and (j.get('data') or {}).get('look') == 'new' and call('GET')[1]['data']['look'] == 'new', (st, j))
st, j = call('POST', {'look': '<script>'})
chk('anything else is refused', st == 400, (st, j))
st, _, raw = pfapp.dispatch('POST', '/api/look', b'{"look": "new"}', {'Content-Type': 'text/plain'})
chk('a POST from another site is refused', st == 403, st)

page = open(os.path.join(ROOT, 'web', 'index.html'), encoding='utf-8').read()
chk('the loader opens the New look only', "'/vendor/ui-new.html'" in page and 'ui-classic' not in page)
chk('the classic page is gone', not os.path.exists(os.path.join(ROOT, 'web', 'vendor', 'ui-classic.html')))

print()
if fails:
    print(f'FAILED: {len(fails)}')
    sys.exit(1)
print('look setting: all checks passed')
