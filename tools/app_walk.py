#!/usr/bin/env python3
"""The app walk (26 Oct 2026; architecture review, candidate 6; owner: "long
tests of every page, tab and item"): every page, every tab inside it and the
item windows, on a copy of real data, timed.

The offline app (tools/serve_offline.py: network blocked, the data copied
first) in headless Chromium, at 1400 px and at 390 px (a phone). Each step
(a page opened, a tab clicked, an item window opened) is timed from the
click until no request has been running for half a second; every request
the step made is timed too (the browser's own network events, the
Portfolio's frame included). A step fails on:

  * a script error;
  * the page (or the Portfolio's frame) scrolling sideways;
  * a picture kept on the Pi that does not load (Steam's own pictures are
    skipped: the network is blocked);
  * taking longer than FAIL_S (SLOW_S and over is reported, not failed).

The looks (text size, contrast, touch sizes, every colour scheme) are
tools/check_looks.py's; this one is about time and errors.

    python -X utf8 tools/app_walk.py                      # ~/cs2tracker-ops/live-copy
    python -X utf8 tools/app_walk.py --data <folder with cs2tracker.db and portfolio/>
    python -X utf8 tools/app_walk.py --json report.json   # every step and request, for a report
    python -X utf8 tools/app_walk.py --no-time-limit      # times reported, never failed (a deploy:
                                                          # the Pi is busy with the live app; the trial
                                                          # compares old and new code's times)
"""
import atexit
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import cdp  # noqa: E402

SLOW_S, FAIL_S = 2.0, 6.0
QUIET_S, MAX_S = 0.5, 90.0
WIDTHS = ((1400, 1000, False), (390, 844, True))


def arg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


DATA = arg('--data', os.path.expanduser('~/cs2tracker-ops/live-copy'))
OUT = arg('--json')
TIME_LIMIT = '--no-time-limit' not in sys.argv
ONLY = [x for x in (arg('--only') or '').split(',') if x]
if not cdp.available():
    print('  skip: no chromium')
    sys.exit(0)
if not os.path.isfile(os.path.join(DATA, 'portfolio', 'portfolio.db')):
    print(f'  skip: no data copy in {DATA}')
    sys.exit(0)

TMP = tempfile.mkdtemp(prefix='walk-')
atexit.register(shutil.rmtree, TMP, True)
with socket.socket() as s:
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
block = 'http://127.0.0.1:9'
log = open(os.path.join(TMP, 'server.log'), 'w')
proc = subprocess.Popen([sys.executable, '-X', 'utf8', '-B', os.path.join(ROOT, 'tools', 'serve_offline.py')], cwd=ROOT,
                        env=dict(os.environ, OFFLINE_PORT=str(port), OFFLINE_PF_DATA=DATA, TMPDIR=TMP,
                                 OFFLINE_SECRETS_DIR=os.path.join(TMP, 'secrets'), HTTP_PROXY=block, HTTPS_PROXY=block,
                                 http_proxy=block, https_proxy=block),
                        stdout=log, stderr=subprocess.STDOUT)
atexit.register(lambda: (proc.terminate(), proc.wait(10)))
BASE = f'http://127.0.0.1:{port}'
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))
# The offline server copies the whole data folder first: 17 Nov 2026 that was 2.8 GB on the SD card, ~290 s.
# So wait on time, not tries (WALK_START_S, default 15 min), stop at once if it exits, and say how long it took.
START_S = float(os.environ.get('WALK_START_S', '900'))
t0 = time.monotonic()
while True:
    try:
        DIRECT.open(BASE + '/api/status', timeout=2).read()
        print(f'  the offline copy started in {time.monotonic() - t0:.0f} s', flush=True)
        break
    except Exception:
        if proc.poll() is not None:
            log.flush()
            sys.exit(f'FAIL: the offline copy stopped before it answered (exit {proc.returncode}):\n'
                     + open(os.path.join(TMP, 'server.log')).read()[-2000:])
        if time.monotonic() - t0 > START_S:
            sys.exit(f'FAIL: the offline copy did not answer within {START_S:.0f} s')
        time.sleep(0.5)


class Walker(cdp.Page):
    """A page that also follows the browser's network events: every request
    with when it started and finished (the frames' too)."""

    def __init__(self, *a, **k):
        self.reqs = {}
        super().__init__(*a, **k)
        self.send('Network.enable')

    def _event(self, m):
        meth, p = m.get('method'), m.get('params') or {}
        if meth == 'Network.requestWillBeSent':
            u = p['request']['url']
            if u.startswith(BASE):
                self.reqs[p['requestId']] = {'url': u[len(BASE):], 'start': p['timestamp'], 'end': None,
                                             'wall': time.time()}
        elif meth in ('Network.loadingFinished', 'Network.loadingFailed'):
            r = self.reqs.get(p['requestId'])
            if r:
                r['end'] = p['timestamp']
                r['failed'] = meth == 'Network.loadingFailed'
        else:
            super()._event(m)

    def inflight(self, since=0):
        # a request of a page navigated away from never reports its end: only this step's count
        return [r for r in self.reqs.values() if r['end'] is None and r['wall'] >= since]


p = Walker(1400, 1000)
atexit.register(p.close)


def settle(since=None):
    """Pump until no request (made since `since`) has run for QUIET_S (MAX_S at most). -> seconds"""
    t0 = time.time()
    since = t0 - 0.05 if since is None else since
    quiet_since = None
    while time.time() - t0 < MAX_S:
        p.pump(0.1)
        busy = p.inflight(since)
        if busy:
            quiet_since = None
        elif quiet_since is None:
            quiet_since = time.time()
        elif time.time() - quiet_since >= QUIET_S and time.time() - t0 >= 0.3:
            return quiet_since - t0
    print('     still running after %d s: %s' % (MAX_S, ', '.join(r['url'][:80] for r in p.inflight(since))), flush=True)
    return MAX_S


FRAME = "(() => { const f = document.getElementById('pfFrame'); return f && f.offsetParent && f.contentWindow ? f.contentWindow : null; })()"
CHECK = r'''(w => {
  const doc = w.document, el = doc.documentElement;
  const broken = [...doc.images].filter(i => i.complete && i.naturalWidth === 0 && i.src
    && i.src.startsWith(w.location.origin) && !i.src.startsWith('data:')).map(i => i.src.replace(w.location.origin, ''));
  return {wide: el.scrollWidth - el.clientWidth, broken: broken.slice(0, 5), nbroken: broken.length};
})'''
TABS = r'''(w => [...w.document.querySelectorAll('.k-tab, [role=tab]')].filter(e => e.offsetParent && !e.disabled)
  .map(e => e.textContent.trim().replace(/\s+/g, ' ').slice(0, 30)))'''

steps = []


def step(label, action, where='main', timed_only=False):
    """Run `action` (JS), time it until quiet, check the page. -> the step"""
    p.events.clear()
    mark = time.time()
    got = p.eval(action)
    took = settle(mark - 0.05)
    reqs = sorted(({'url': r['url'], 'ms': round(((r['end'] or r['start']) - r['start']) * 1000),
                    'failed': r.get('failed', False)} for r in p.reqs.values() if r['wall'] >= mark - 0.05),
                  key=lambda r: -r['ms'])
    checks = [('page', json.loads(p.eval(f"JSON.stringify(({CHECK})(window))") or '{}'))]
    if p.eval(f"!!{FRAME}"):
        checks.append(('frame', json.loads(p.eval(f"JSON.stringify(({CHECK})({FRAME}))") or '{}')))
    errs = [e[1][:200] for e in p.events if e[0] in ('exception', 'console.error')]
    s = {'label': label, 'took': round(took, 2), 'requests': reqs[:12], 'nreq': len(reqs), 'errors': errs,
         'wide': {k: c.get('wide', 0) for k, c in checks if c.get('wide', 0) > 0},
         'broken': [b for _, c in checks for b in c.get('broken', [])], 'missing': isinstance(got, dict) and got.get('__error__')}
    s['fail'] = bool(errs or s['wide'] or s['broken'] or s['missing'] or (took >= FAIL_S and TIME_LIMIT and not timed_only))
    steps.append(s)
    slow = reqs[0] if reqs else None
    mark_ = 'FAIL' if s['fail'] else ('slow' if took >= SLOW_S else 'ok  ')
    print(f"  {mark_} {took:5.2f}s  {label}" + (f"   slowest: {slow['url'][:60]} {slow['ms']} ms" if slow and slow['ms'] > 300 else '')
          + (f"   ERRORS: {errs[:2]}" if errs else '') + (f"   sideways: {s['wide']}" if s['wide'] else '')
          + (f"   broken pictures: {s['broken'][:3]}" if s['broken'] else '')
          + (f"   could not: {s['missing']}" if s['missing'] else ''), flush=True)
    return s


def tabs(where):
    w = 'window' if where == 'main' else FRAME
    return json.loads(p.eval(f"JSON.stringify(({TABS})({w}) || [])") or '[]') if p.eval(f"!!{w}") else []


def click_tab(where, i):
    w = 'window' if where == 'main' else FRAME
    return (f"(() => {{ const t = [...{w}.document.querySelectorAll('.k-tab, [role=tab]')].filter(e => e.offsetParent && !e.disabled)[{i}];"
            " if (!t) throw new Error('no tab ' + " + str(i) + "); t.click(); return 1; })()")


HOLDING_JS = ("(() => { const h = ((typeof pfData !== 'undefined' && pfData) ? pfData.holdings : [])[0]; "
              "if (!h || typeof chOpenHolding !== 'function') throw new Error('no holding'); "
              "chOpenHolding(h, pfData.hero.source); return 1; })()")
# 19 Nov 2026: each item window waits for its list first (READY_S at most, the wait
# reported): on a busy Pi the phone-width Portfolio was still loading its list after
# the page's MAX_S, and "no holding" failed the walk on a time, not an error.
READY_S = 600.0
ITEMS = {
    'overview': ('the Market Search card window',
                 "(() => { try { return typeof msOpen === 'function' && (MS.items || []).length > 0; } catch (e) { return false; } })()",
                 "(() => { if (typeof msOpen !== 'function' || !(MS.items || []).length) throw new Error('no Market Search cards'); msOpen(0); return 1; })()"),
    'inventory': ('an item window (first tile)', "!!document.querySelector('.ig-t')",
                  "(() => { const t = document.querySelector('.ig-t'); if (!t) throw new Error('no tile'); t.click(); return 1; })()"),
    # the frame's own globals (let/const) are reached through its eval
    'pf_portfolio': ('a holding window (first holding)',
                     f"(() => {{ const w = {FRAME}; if (!w) return false; try {{ return w.eval(\"typeof pfData !== 'undefined' && !!pfData && (pfData.holdings || []).length > 0\"); }} catch (e) {{ return false; }} }})()",
                     f"(() => {{ const w = {FRAME}; if (!w) throw new Error('no Portfolio frame'); "
                     f"return w.eval({json.dumps(HOLDING_JS)}); }})()"),
}


def wait_ready(js):
    """Pump until `js` is true (READY_S at most). -> seconds waited"""
    t0 = time.time()
    while time.time() - t0 < READY_S:
        if p.eval(js) is True:
            return time.time() - t0
        p.pump(0.5)
    return time.time() - t0
CLOSE = ("(() => { for (const d of [document, (" + FRAME + " || {}).document].filter(Boolean)) "
         "d.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); return 1; })()")

p.goto(BASE + '/', 3)
p.eval("sessionStorage.setItem('cs2t_fr_closed', '1'); localStorage.setItem('cs2t_keys_setup_seen', '1'); 1")
# the first open after the app starts works everything out once (the flags
# check before answering): timed, never failed; every step after is a normal visit
step('the first open after the app starts (not failed on time)', f"location.href = '{BASE}/'; 1", timed_only=True)
t_start = time.time()
for w, h, phone in WIDTHS:
    p.size(w, h, 2 if phone else 1, phone)
    tag = f'@{w}'
    p.reqs.clear()
    step(f'the app opens {tag}', f"location.href = '{BASE}/'; 1")
    p.eval("typeof frClose === 'function' && frClose(true); 1")
    pages = json.loads(p.eval("JSON.stringify([...document.querySelectorAll('[data-tab]')].map(e => e.dataset.tab))") or '[]')
    pages = list(dict.fromkeys(x for x in pages if not ONLY or x in ONLY))
    for page in pages:
        step(f'{page} {tag}', f"showTab('{page}'); 1")
        for where in ('main', 'frame'):
            names = tabs(where)
            for i, name in enumerate(names[1:], 1):        # the first tab is what the page opened on
                step(f'{page} › {name} {tag}', click_tab(where, i), where)
            if len(names) > 1:
                p.eval(click_tab(where, 0))
                settle()
        if page in ITEMS:
            what, ready, js = ITEMS[page]
            waited = wait_ready(ready)
            if waited >= 1:
                print(f"     waited {waited:.0f} s for the list before {page} › {what} {tag}", flush=True)
            step(f'{page} › {what} {tag}', js)
            steps[-1]['waited'] = round(waited, 1)
            p.eval(CLOSE)
            settle()
total = time.time() - t_start

fails = [s for s in steps if s['fail']]
slow = sorted((s for s in steps if not s['fail'] and s['took'] >= SLOW_S), key=lambda s: -s['took'])
reqs = {}
for s in steps:
    for r in s['requests']:
        k = r['url'].split('?')[0]
        reqs[k] = max(reqs.get(k, 0), r['ms'])
print()
print(f'{len(steps)} steps in {total:.0f} s: {len(fails)} failed, {len(slow)} slow (over {SLOW_S:.0f} s)')
print('slowest requests: ' + ', '.join(f'{k} {v} ms' for k, v in sorted(reqs.items(), key=lambda kv: -kv[1])[:8]))
if OUT:
    with open(OUT, 'w') as f:
        json.dump({'when': int(time.time()), 'data': DATA, 'slow_s': SLOW_S, 'fail_s': FAIL_S, 'total_s': round(total),
                   'steps': steps, 'slowest_requests': sorted(reqs.items(), key=lambda kv: -kv[1])[:30]}, f, indent=1)
for s in fails:
    print(f"  FAIL {s['label']}: {s['took']} s" + (f", errors {s['errors'][:2]}" if s['errors'] else '')
          + (f", sideways {s['wide']}" if s['wide'] else '') + (f", broken pictures {s['broken'][:3]}" if s['broken'] else '')
          + (f", could not: {s['missing']}" if s['missing'] else ''))
print('every page, tab and item window opened without an error' if not fails else f'{len(fails)} FAILED')
sys.exit(1 if fails else 0)
