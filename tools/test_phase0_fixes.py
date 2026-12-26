#!/usr/bin/env python3
"""Phase 0 of the UI redesign: the eight frontend bugs found by the UI audit.

Static checks on web/index.html plus the pure helpers evaluated under node.
The runtime behaviour (the page actually rendering) is verified separately in
a browser; this file guards against any of the eight coming back.

    python -X utf8 tools/test_phase0_fixes.py
"""
import atexit
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# index.html is only the UI loader now. The interface must keep every fix:
# with no argument this script runs itself once per UI file.
UI_FILES = [os.path.join(ROOT, 'web', 'vendor', 'ui-new.html')]
if len(sys.argv) < 2:
    worst = 0
    for f in UI_FILES:
        print(f'===== {os.path.basename(f)} =====')
        worst = max(worst, subprocess.run([sys.executable, '-X', 'utf8', __file__, f]).returncode)
    print('\nPHASE 0 VERIFIED' if not worst else '\n*** A UI FAILED ***')
    sys.exit(worst)
IDX = open(sys.argv[1], encoding='utf-8').read()
fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


def code_only(src):
    """Strip // line comments and /* */ blocks so a word in a comment can't
    satisfy or break an assertion about code."""
    src = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
    return re.sub(r'(?m)(^|[^:\'"`])//[^\n]*', r'\1', src)


JS = '\n'.join(re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", IDX, re.S))
CODE = code_only(JS)

print('#1 undefined fmt')
chk('no code references the deleted fmt()', not re.search(r'(?<![\w.$])fmt(?![\w$])', CODE),
    re.findall(r'.{0,30}(?<![\w.$])fmt(?![\w$]).{0,20}', CODE)[:3])

print('\n#2 wear-edge popup')
chk('the loader is called when the wear-edge card opens',
    "trig.classList.contains('inv-edge')) fillWearEdgeCliff(trig)" in IDX)
chk('it never asks for a Steam fetch (no fetch=1)',
    'fetch=1' not in code_only(IDX.split('async function fillWearEdgeCliff')[1].split('\nfunction ')[0]))
chk('a failed read says it failed, not "no price"',
    'Couldn’t check this boundary’s value' in IDX)

print('\n#3 fee settings')
chk("no reads of the non-existent FEES['Steam Market'] / FEES['Skinport']",
    "FEES['Steam Market']" not in IDX and "FEES['Skinport']" not in IDX)
# Checked per caller rather than counted: the new interface's quick price
# lookup (Ctrl+G) reads cash-out too and rightly sends the same settings.
# Skinport's default is 8% since the shared fee table (Phase 2026-10-07, marketplaces/fees.py).
_FEEQ = 'steamFee=${FEES.steam ?? 15}&spFee=${FEES.skinport ?? 8}'
chk('arbitrage and cash-out both send the real settings',
    _FEEQ in IDX.split('async function renderArbitrage')[1].split('\nasync function ')[0].split('\nfunction ')[0]
    and _FEEQ in IDX.split('async function loadCashout')[1].split('\nfunction ')[0])
# One fee input per ticked marketplace now (Settings -> Marketplaces), each
# writing FEES[<its id>] through saveFee and the shared fee table.
chk('the settings inputs still write those same keys',
    "saveFee('${escQ(m.id)}', this.value)" in IDX and 'FEES[mp] =' in IDX)

print('\n#4 volume market dropdown')
chk('the dead #volMarket dropdown is gone', 'id="volMarket"' not in IDX)
chk('Steam is labelled as the source, Skinport alongside', 'Steam, with Skinport alongside' in IDX)
chk('both volume tables carry the per-row market links', IDX.count('${volMarketLinks(') == 2)

print('\n#5 render errors reach the screen')
m = re.search(r'const TAB_CONTAINERS = \{(.*?)\};', IDX, re.S)
ids = re.findall(r"'([A-Za-z]+)'", m.group(1)) if m else []
missing = [i for i in ids if f'id="{i}"' not in IDX]
chk('every container the error handler targets exists', m and not missing, missing)
chk('the old Portfolio / Holding Trends tabs are gone from it (portfolio/ replaces them)',
    m is not None and 'investments' not in m.group(1) and 'analysis' not in m.group(1))
chk('the card says what, why, and offers a safe retry',
    'Couldn’t display' in IDX and 'Why: ' in IDX and "onclick=\"showTab('${tab}')\"" in IDX)

print('\n#6 icons')
r = subprocess.run([sys.executable, '-X', 'utf8', os.path.join(ROOT, 'tools', 'check_icons.py')],
                   capture_output=True, text=True, encoding='utf-8')
chk('every icon the page uses exists in the font (incl. ones chosen in code)', r.returncode == 0,
    r.stdout.strip().splitlines()[-1] if r.stdout else r.stderr[-200:])

print('\n#7 API base')
chk('API follows the page origin', "location.origin : 'http://localhost:5000'" in IDX)
chk('no other hard-coded :5000 API base in code',
    len(re.findall(r"http://localhost:5000", CODE)) == 1)

print('\n#8 charts without internet')
chk('a stand-in Chart is installed only when the real one is missing',
    "if (typeof window.Chart === 'undefined')" in IDX and 'class ChartUnavailable' in IDX)
chk('the stand-in explains itself in the chart area', 'This chart couldn’t load.' in IDX)
chk('it is defined before any chart can be drawn',
    IDX.index('class ChartUnavailable') < IDX.index('function freshChart'))

print('\nPURE HELPERS, EVALUATED')
helpers = []
for name in ('volSkinportWindow',):
    mm = re.search(r'\nfunction ' + name + r'\(.*?\n\}\n', IDX, re.S)
    helpers.append(mm.group(0) if mm else '')
chk('helpers found', all(helpers))
drv = '\n'.join(helpers) + r'''
const out = [0.5, 1, 7, 30].map(d => volSkinportWindow(d));
console.log(JSON.stringify(out));
'''
tf = os.path.join(tempfile.mkdtemp(), 'p0.js')
atexit.register(shutil.rmtree, os.path.dirname(tf), True)   # /tmp is RAM on the Pi
open(tf, 'w', encoding='utf-8').write(drv)
res = subprocess.run(['node', tf], capture_output=True, text=True)
if res.returncode:
    chk('helpers run', False, res.stderr[:200])
else:
    import json
    w = json.loads(res.stdout)
    chk('12h -> Skinport 24h, with a note saying so', w[0]['key'] == 'spVol24' and w[0]['note'])
    chk('24h -> Skinport 24h, no note', w[1]['key'] == 'spVol24' and not w[1]['note'])
    chk('7 days -> Skinport 7d', w[2]['key'] == 'spVol7')
    chk('1 month -> Skinport 30d', w[3]['key'] == 'spVol30')

print('\nTHE WHOLE PAGE')
tf2 = os.path.join(tempfile.mkdtemp(), 'page.js')
atexit.register(shutil.rmtree, os.path.dirname(tf2), True)   # /tmp is RAM on the Pi
open(tf2, 'w', encoding='utf-8').write(JS)
r = subprocess.run(['node', '--check', tf2], capture_output=True, text=True)
chk('the page JavaScript parses', r.returncode == 0, r.stderr[-200:] if r.returncode else '')

print('\nPHASE 0 VERIFIED' if not fails else f'\n*** {len(fails)} FAILURES ***')
for f in fails:
    print('  -', f)
sys.exit(1 if fails else 0)
