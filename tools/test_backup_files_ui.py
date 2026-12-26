#!/usr/bin/env python3
"""Settings -> Backups & checks, in the page (1 Nov 2026, owner: "I wish to have an
option ... I can delete or download the backups"; the 872 beside the section were
data checks, so each group has Dismiss all). In a real browser (the offline app of
the phone check; tools/test_backup_files.py checks the server's side):
  * Backups lists each database's copies with Download and Delete; the newest has
    no Delete; Download is the file itself, over HTTP, its length said first;
  * Delete asks first: No leaves it; Yes deletes it and says what was freed;
  * Data checks: Dismiss all on each group sends that kind; a group dismissed all
    at once is one line with Undo all; Settings counts the checks again after;
  * 390 px: nothing sideways, 44 px targets, no text under 13 px; no script errors.

    python -X utf8 tools/test_backup_files_ui.py
"""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
sys.argv = sys.argv[:1]
import cdp  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


if not cdp.available():
    print('  skip: no chromium')
    sys.exit(0)

import check_mobile  # noqa: E402

BASE = check_mobile.start_server()
DIRECT = check_mobile.DIRECT
sets = {s['set']: s for s in json.loads(DIRECT.open(BASE + '/pf/api/backups', timeout=60).read())['data']['files']}
PF, MK = sets['portfolio-backup']['folder'], sets['cs2tracker-backup']['folder']
BIG = os.urandom(2 * (1 << 20) + 7)
NEWEST, OLDER = 'portfolio-backup-20261022-004259.sqlite3.gz', 'portfolio-backup-20261016-000024.sqlite3.gz'
for d, n, data in ((PF, NEWEST, BIG), (PF, OLDER, b'a' * 4096), (MK, 'cs2tracker-backup-20261022-004310.sqlite3.gz', b'd' * 60),
                   (MK, 'cs2tracker-backup-20261008-001500.sqlite3.gz', b'c' * 50)):
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, n), 'wb') as f:
        f.write(data)

p = cdp.Page(1400, 900)
FW = "(() => { const f = document.getElementById('setFrame'); return f && f.contentDocument; })()"
FWIN = "document.getElementById('setFrame').contentWindow"
BK = f"{FW}.getElementById('bkCard')"
DC = f"{FW}.getElementById('dcCard')"


def settle(expr, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        v = p.eval(expr)
        if v and not (isinstance(v, dict) and '__error__' in v):
            return v
        p.pump(0.3)
    return p.eval(expr)


try:
    print('download, over HTTP')
    r = DIRECT.open(BASE + f'/pf/api/backups/download?set=portfolio-backup&name={NEWEST}', timeout=60)
    body = r.read()
    chk('the file itself, its length said first, saved under its name', body == BIG and r.headers['Content-Length'] == str(len(BIG))
        and r.headers['Content-Disposition'] == f'attachment; filename="{NEWEST}"', (len(body), dict(r.headers)))

    p.goto(BASE + '/', 2)
    p.eval("localStorage.setItem('cs2t_keys_setup_seen', '1'); sessionStorage.setItem('cs2t_fr_closed', '1'); 1")
    p.goto(BASE + '/', 4)
    p.eval("typeof closeKeySetup === 'function' && closeKeySetup(); showTab('settings'); setShow('safety'); 1")
    print('Backups')
    chk('each database with its copies', settle(f"(c => !!c && c.querySelectorAll('.bk-file').length === 4)({BK})"),
        p.eval(f"(c => c && c.innerText.slice(0, 400))({BK})"))
    heads = p.eval(f"[...{BK}.querySelectorAll('h3')].map(h => h.innerText)")
    chk('... a heading each, how many and their size', heads == ['Portfolio copies 2 · 2.0 MB', 'Market data (cs2tracker.db) copies 2 · 1 KB'], heads)
    rows = p.eval(f"""[...{BK}.querySelectorAll('.bk-file')].map(li => [li.querySelector('.mono').textContent,
      !!li.querySelector('a[download]'), !!li.querySelector('[data-bk-del]'), /the newest, always kept/.test(li.innerText)])""")
    chk('Download on every copy; Delete on all but the newest', rows == [[NEWEST, True, False, True], [OLDER, True, True, False],
        ['cs2tracker-backup-20261022-004310.sqlite3.gz', True, False, True], ['cs2tracker-backup-20261008-001500.sqlite3.gz', True, True, False]], rows)
    href = p.eval(f"{BK}.querySelector('a[download]').href")
    chk('... Download is this app\'s link to that file', href == f'{BASE}/pf/api/backups/download?set=portfolio-backup&name={NEWEST}', href)
    DEL = f"{BK}.querySelector('[data-bk-name=\"{OLDER}\"]')"
    p.eval(f"{FWIN}.confirm = () => false; {DEL}.click(); 1")
    p.pump(1)
    chk('Delete asks first: No leaves it', os.path.exists(os.path.join(PF, OLDER)) and p.eval(f"!!{DEL}"))
    p.eval(f"{FWIN}.__asked = ''; {FWIN}.confirm = m => ({FWIN}.__asked = m, true); {DEL}.click(); 1")
    chk('Yes deletes it and says what was freed', settle(f"/Deleted {OLDER}: 4 KB freed/.test({BK}.innerText)")
        and not os.path.exists(os.path.join(PF, OLDER)), p.eval(f"{BK}.innerText.slice(0, 300)"))
    chk('... it asked with the name and size, and that it can\'t be undone',
        p.eval(f"{FWIN}.__asked") == f"Delete {OLDER} (4 KB) from the Pi? This can't be undone.", p.eval(f"{FWIN}.__asked"))
    chk('... the list without it', p.eval(f"{BK}.querySelectorAll('.bk-file').length") == 3)

    print('Data checks')
    VIEW = {'counts': {'open': 4, 'dismissed': 742, 'corrected': 0},
            'kinds': [{'kind': 'unmatched_event', 'title': "Steam's history that no read saw", 'open': 3},
                      {'kind': 'price', 'title': 'Prices that look wrong', 'open': 1}],
            'flags': [{'id': i, 'kind': 'unmatched_event', 'name': 'Kilowatt Case', 'reason': 'r', 'status': 'open', 'fix': None,
                       'batch': False} for i in range(3)]
            + [{'id': 9, 'kind': 'price', 'name': 'AK-47 | Redline (Field-Tested)', 'reason': 'r', 'status': 'open', 'fix': 'price', 'batch': False}]
            + [{'id': 100 + i, 'kind': 'unboxing_part', 'name': 'Revolution Case', 'reason': 'r', 'status': 'dismissed', 'fix': 'part',
                'batch': True} for i in range(742)],
            'batches': [{'kind': 'unboxing_part', 'title': 'Unboxings with a part not costed', 'n': 742, 'at': 1}]}
    STUB = f"""(() => {{ const w = {FWIN}; w.__sent = []; w.__api = w.__api || w.api; w.__told = 0;
      const told = parent.__told0 || (parent.__told0 = parent.setStatusLoad);
      parent.setStatusLoad = () => {{ w.__told++; return told(); }};
      w.api = (path, o) => {{
        if (path === '/api/flags') return Promise.resolve({{ok: true, data: {json.dumps(VIEW)}}});
        if (path.startsWith('/api/flags/')) {{ w.__sent.push([path, o.body]); return Promise.resolve({{ok: true, data: {{ok: true}}}}); }}
        return w.__api(path, o);
      }}; return 1; }})()"""
    p.eval(STUB)
    p.eval(f"{FWIN}.renderDataChecks().then(() => {DC}.querySelector('[data-dc-tab=prices]').click()); 1")
    chk('Dismiss all on each group, with how many', settle(f"[...{DC}.querySelectorAll('[data-fl-dismiss-all]')].map(b => b.textContent).join('|')")
        == 'Dismiss all 3|Dismiss all 1')
    p.eval(f"{DC}.querySelector('[data-fl-dismiss-all=unmatched_event]').click(); 1")
    chk('... it sends that kind', settle(f"{FWIN}.__sent.length === 1") and p.eval(f"{FWIN}.__sent[0]")
        == ['/api/flags/dismiss_all', {'kind': 'unmatched_event'}], p.eval(f"{FWIN}.__sent"))
    chk('... and Settings counts the checks again', settle(f"{FWIN}.__told >= 1"))
    p.eval(f"{DC}.querySelector('details.card:not(.fl-kind)').open = true; 1")
    line = p.eval(f"[...{DC}.querySelectorAll('details.card:not(.fl-kind) .fl-row')].map(r => r.innerText.replace(/\\s+/g, ' ').trim())")
    chk('a group dismissed all at once: one line with Undo all, not 742 rows',
        line == ['Unboxings with a part not costed 742 dismissed all at once Undo all'], line[:3])
    chk('... counted in Corrected or dismissed', '(742)' in p.eval(f"{DC}.querySelector('details.card:not(.fl-kind) summary').innerText"))
    p.eval(f"{DC}.querySelector('[data-fl-undo-all=unboxing_part]').click(); 1")
    chk('Undo all sends that kind', settle(f"{FWIN}.__sent.length === 2") and p.eval(f"{FWIN}.__sent[1]")
        == ['/api/flags/undo_all', {'kind': 'unboxing_part'}])

    print('390 px')
    p.size(390, 844, mobile=True)
    p.send('Emulation.setEmulatedMedia', {'features': [{'name': 'pointer', 'value': 'coarse'}, {'name': 'hover', 'value': 'none'}]})
    p.pump(1)
    p.eval("setShow('safety'); 1")
    settle(f"(c => !!c && c.querySelectorAll('.bk-file').length === 3)({BK})")
    p.eval(STUB)
    p.eval(f"{FWIN}.renderBackupsCard(); {FWIN}.renderDataChecks().then(() => {DC}.querySelector('[data-dc-tab=prices]').click()); 1")
    settle(f"!!{DC}.querySelector('[data-fl-dismiss-all]') && {BK}.querySelectorAll('.bk-file').length === 3")
    p.eval(f"{DC}.querySelectorAll('details.fl-kind').forEach(d => d.open = true); {DC}.querySelector('details.card:not(.fl-kind)').open = true; 1")
    p.pump(0.6)
    chk('nothing sideways', p.eval(f"document.documentElement.scrollWidth <= document.documentElement.clientWidth && {FW}.documentElement.scrollWidth <= {FW}.documentElement.clientWidth"),
        p.eval(f"[document.documentElement.scrollWidth, document.documentElement.clientWidth, {FW}.documentElement.scrollWidth, {FW}.documentElement.clientWidth]"))
    hs = p.eval(f"""[...{BK}.querySelectorAll('.bk-acts .btn'), ...{DC}.querySelectorAll('[data-fl-dismiss-all], [data-fl-undo-all]')]
      .map(b => Math.round(b.getBoundingClientRect().height))""")
    chk('44 px targets', hs and min(hs) >= 44, hs)
    small = p.eval(f"""[...{BK}.querySelectorAll('*'), ...{DC}.querySelectorAll('.fl-all *, .fl-row *')].filter(e => e.offsetParent && [...e.childNodes].some(t =>
      t.nodeType === 3 && t.textContent.trim()) && parseFloat(getComputedStyle(e).fontSize) < 13).map(e => e.className || e.tagName)""")
    chk('no text under 13 px', not small, small[:4])
    errs = [e for e in p.events if e[0] == 'exception']
    chk('no script errors', not errs, errs[:3])
finally:
    p.close()

print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
