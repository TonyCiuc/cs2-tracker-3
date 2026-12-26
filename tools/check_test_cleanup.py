#!/usr/bin/env python3
"""Every test script removes what it puts in the temp folder.

On the Pi /tmp is RAM. Three scripts copy the 165 MB cs2tracker.db there and
most left their folders behind: one day of test runs held 2.2 GB. This runs
each tools/test_*.py with its own empty TMPDIR (the network blocked) and
lists anything still there when it ends. A test's own pass or fail is not
judged here; only what it leaves behind.

    python -X utf8 tools/check_test_cleanup.py [test_name ...]
"""
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, 'tools')
BLOCK = 'http://127.0.0.1:9'

wanted = set(sys.argv[1:])
scripts = sorted(f for f in os.listdir(TOOLS) if f.startswith('test_') and f.endswith('.py')
                 and (not wanted or f[:-3] in wanted))
leaky = []
for fn in scripts:
    tmp = tempfile.mkdtemp(prefix='cleanup-check-')
    env = {**os.environ, 'TMPDIR': tmp, 'HTTP_PROXY': BLOCK, 'HTTPS_PROXY': BLOCK,
           'http_proxy': BLOCK, 'https_proxy': BLOCK}
    try:
        subprocess.run([sys.executable, '-X', 'utf8', os.path.join(TOOLS, fn)], cwd=ROOT, env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600)
    except subprocess.TimeoutExpired:
        pass
    left = sorted(os.listdir(tmp))
    shutil.rmtree(tmp, ignore_errors=True)
    print(('  ok   ' if not left else '  FAIL ') + fn + (f'  left: {", ".join(left)}' if left else ''))
    if left:
        leaky.append(fn)

print()
if leaky:
    print(f'{len(leaky)} FAILED')
    sys.exit(1)
print('all passed')
