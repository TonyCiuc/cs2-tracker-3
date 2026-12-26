#!/usr/bin/env python3
"""Route-coverage audit (see memory "never slice across code"): a deleted
function must not hide behind a passing suite.

  1. every module in app/ compiles;
  2. no name is read in app/server.py that is bound nowhere (a function a
     patch deleted, a module import that was removed);
  3. with --live PORT: every GET /api/... route the handler knows is asked
     once on that local server (use the OFFLINE server, tools/serve_offline.py:
     it cannot reach Steam) and none answers 500 or a NameError.

    python -X utf8 tools/check_routes.py [--live 5077]
"""
import ast
import builtins
import json
import os
import py_compile
import re
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, 'app')
fails = []

for fn in sorted(os.listdir(APP)):
    if fn.endswith('.py'):
        try:
            py_compile.compile(os.path.join(APP, fn), doraise=True)
        except py_compile.PyCompileError as e:
            fails.append(f'{fn} does not compile: {e.msg}')

src = open(os.path.join(APP, 'server.py'), encoding='utf-8').read()
tree = ast.parse(src)
bound = set(dir(builtins)) | {'__file__', '__name__'}
for n in ast.walk(tree):
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        bound.add(n.name)
    elif isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
        bound.add(n.id)
    elif isinstance(n, ast.arg):
        bound.add(n.arg)
    elif isinstance(n, (ast.Import, ast.ImportFrom)):
        for a in n.names:
            bound.add((a.asname or a.name).split('.')[0])
    elif isinstance(n, ast.ExceptHandler) and n.name:
        bound.add(n.name)
    elif isinstance(n, (ast.Global, ast.Nonlocal)):
        bound.update(n.names)
missing = sorted({(n.id, n.lineno) for n in ast.walk(tree)
                  if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in bound})
for name, line in missing:
    fails.append(f'server.py:{line} reads {name!r}, which nothing defines')

routes = sorted(set(re.findall(r"path == '(/api/[^']+)'", src)))
print(f'{len(routes)} routes in the handler; {len(missing)} undefined names')

if '--live' in sys.argv:
    port = int(sys.argv[sys.argv.index('--live') + 1])
    for r in routes:
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}{r}', timeout=60) as resp:
                status, body = resp.status, resp.read().decode('utf-8', 'replace')
        except urllib.error.HTTPError as e:
            status, body = e.code, e.read().decode('utf-8', 'replace')
        except Exception as e:
            status, body = 0, str(e)
        bad = status in (0, 500) or 'NameError' in body or 'AttributeError' in body
        if bad:
            try:
                body = json.loads(body).get('error', body)
            except Exception:
                pass
            fails.append(f'GET {r} -> {status} {str(body)[:120]}')
    print(f'asked {len(routes)} GET routes on port {port}')

for f in fails:
    print('  FAIL', f)
if fails:
    print(f'{len(fails)} PROBLEM(S)')
    sys.exit(1)
print('every route resolves')
