#!/usr/bin/env python3
"""The Portfolio's scripts (portfolio/web/js/*.js) share one page, so a
top-level function or variable declared in two of them is one name: the
script loaded last wins and the other file's callers get the wrong one. This
happened once (Full build, 19 Oct 2026: accounts.js's storageLine replaced
model.js's, and Changes drew a broken card). Checks no top-level name is
declared twice.

    python -X utf8 tools/test_js_globals.py
"""
import collections
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(ROOT, 'portfolio', 'web', 'js')
DECL = re.compile(r'^(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)|^(?:let|const|var|class)\s+([A-Za-z_$][\w$]*)', re.M)

where = collections.defaultdict(list)
for fn in sorted(os.listdir(JS)):
    if fn.endswith('.js'):
        for m in DECL.finditer(open(os.path.join(JS, fn), encoding='utf-8').read()):
            where[m.group(1) or m.group(2)].append(fn)
dups = {k: v for k, v in where.items() if len(v) > 1}
n = sum(len(v) for v in where.values())
print(('  ok   ' if not dups else '  FAIL ') + f'no top-level name declared twice across {len(set(sum(where.values(), [])))} '
      f'scripts ({n} names)' + (f'  {dups}' if dups else ''))
print('all ok' if not dups else '1 FAILED')
sys.exit(1 if dups else 0)
