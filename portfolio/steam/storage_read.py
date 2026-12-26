"""steam/storage_read.py -- read every Storage Unit of an account through CS2's
Game Coordinator (full build, 19 Oct 2026).

Steam's web inventory never lists what is inside a Storage Unit. The Pi can't
run CS2, so a small Node helper (portfolio/gc/read_storage.js: steam-user +
globaloffensive) signs in as a Steam client with the account's Steam-client
refresh token (steam/auth.connect_client), "plays" app 730 without any game
files, and asks the GC for each unit's contents. No game client runs, so VAC
is not involved; a running CS2 on the PC is never kicked (the helper stops
with "close CS2 and try again").

Here:
  * run_helper()  starts the helper (or, with TRACK2P_FAKE_GC=<fixture>,
                  portfolio/gc/fake_read.py) with the token on its stdin --
                  never argv, env, the DB, a reply or a log -- and parses its
                  JSON lines into one result;
  * start()       a button press: the read runs in a background thread, one at
                  a time; status() is what the page polls;
  * every read is one storage_reads row (its summary) plus the raw reply,
    gzipped, in <data>/storage_reads/<id>.json.gz (the newest KEEP_RAW kept)
    for the report, the preview and Undo. The unit list goes to storage_units.

The helper talks to Steam's CM servers over its own connection, not HTTP, so
it is outside core/http's request log; one read is one sign-in and a few GC
messages, from a button only.
"""
import gzip
import json
import os
import shutil
import subprocess
import sys
import threading
import time

from core import clock, config, db, redact
from steam import accounts, auth

HELPER_DIR = os.path.join(config.ROOT, 'gc')
HELPER = os.path.join(HELPER_DIR, 'read_storage.js')
FAKE = os.path.join(HELPER_DIR, 'fake_read.py')
FAKE_ENV = 'TRACK2P_FAKE_GC'
TIMEOUT_S = 200                 # the helper stops itself at 170 s
KEEP_RAW = 12

MESSAGES = {
    'node_missing': "Node.js isn't installed on the Pi, so Storage Units can't be read yet.",
    'helper_missing': "The Storage Units helper isn't installed (npm ci in portfolio/gc).",
    'not_signed_in': 'Sign in for Storage Units first (Settings → Steam accounts).',
    'in_game': 'This account is playing a game on another computer. Close CS2 and try again.',
    'token_rejected': 'Steam refused the Storage Units sign-in. Sign in for Storage Units again.',
    'timeout': 'The read took too long and was stopped. Try again in a minute.',
    'no_gc': "CS2's Game Coordinator didn't answer. Try again later.",
    'busy': 'A Storage Units read is already running.',
}

_LOCK = threading.Lock()                # one helper at a time, whatever the account
_STATE = {}                             # steamid -> {state, stage, started, read_id, message}


class ReadError(Exception):
    def __init__(self, code, message=None):
        super().__init__(message or MESSAGES.get(code, code))
        self.code = code


def _now():
    return int(clock.now())


def node_path():
    return shutil.which('node') or shutil.which('nodejs')


def available():
    """Can a real read run here? -> (True, None) or (False, code)."""
    if os.environ.get(FAKE_ENV):
        return True, None
    if not node_path():
        return False, 'node_missing'
    if not os.path.isdir(os.path.join(HELPER_DIR, 'node_modules', 'steam-user')):
        return False, 'helper_missing'
    return True, None


def _command():
    fixture = os.environ.get(FAKE_ENV, '').strip()
    if fixture:
        return [sys.executable, '-I', FAKE, fixture]
    ok, code = available()
    if not ok:
        raise ReadError(code)
    return [node_path(), HELPER]


def _env():
    """The helper's environment: a path to find node, a home, nothing else
    (and never the token)."""
    env = {'PATH': os.environ.get('PATH') or '/usr/bin:/bin', 'NODE_ENV': 'production'}
    if os.environ.get('HOME'):
        env['HOME'] = os.environ['HOME']
    return env


def run_helper(steamid, mode='storage', link=None, token=None, on_stage=None, timeout=TIMEOUT_S):
    """Run the helper once and gather its JSON lines.
    -> {ok, code, message, steamid, inventory, units, inspect, complete}.
    Never raises for a Steam-side failure: ok False with a code."""
    token = token or auth.client_token(steamid)
    if not token:
        raise ReadError('not_signed_in')
    cmd = _command()
    payload = json.dumps({'refresh_token': token, 'steamid': steamid, 'mode': mode,
                          **({'link': link} if link else {})}) + '\n'
    del token
    proc = subprocess.Popen(cmd, cwd=HELPER_DIR, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, env=_env(), text=True, encoding='utf-8')
    res = {'ok': False, 'code': None, 'message': None, 'steamid': None, 'inventory': None, 'units': [],
           'inspect': None, 'done': False}
    timed_out = []

    def _kill():
        timed_out.append(True)
        proc.kill()
    killer = threading.Timer(timeout, _kill)
    killer.start()
    errs = []
    drain = threading.Thread(target=lambda: errs.append(proc.stderr.read()), daemon=True)
    drain.start()
    try:
        proc.stdin.write(payload)
        proc.stdin.close()
        payload = None
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue                # not ours: ignored, never logged (it could hold anything)
            t = obj.get('type')
            if t == 'stage':
                if on_stage:
                    on_stage(str(obj.get('stage')))
            elif t == 'account':
                res['steamid'] = str(obj.get('steamid') or '')
            elif t == 'inventory':
                res['inventory'] = obj.get('items') or []
            elif t == 'unit':
                res['units'].append({'unit_id': str(obj.get('unit_id')), 'name': obj.get('name'),
                                     'item_count': obj.get('item_count'), 'loaded': obj.get('loaded'),
                                     'items': obj.get('items') or [], 'error': obj.get('error')})
            elif t == 'inspect':
                res['inspect'] = obj.get('item')
            elif t == 'error' and not res['code']:
                res['code'] = str(obj.get('code') or 'steam')
                res['message'] = MESSAGES.get(res['code']) or str(obj.get('message') or '')[:300]
            elif t == 'done':
                res['done'] = True
        proc.wait(10)
        drain.join(5)
    finally:
        killer.cancel()
        if proc.poll() is None:
            proc.kill()
    err = errs[0] if errs else ''
    if timed_out and not res['code'] and not res['done']:
        res['code'], res['message'] = 'timeout', MESSAGES['timeout']
    if not res['code'] and not res['done']:
        res['code'] = 'steam'
        res['message'] = 'The helper stopped without an answer.'
        if err:
            redact.log('STORAGE', 'helper stderr: ' + err.strip().splitlines()[-1][:200])
    if res['code'] == 'token_rejected':
        auth.mark_client_rejected(steamid, res['message'])
    if res['steamid'] and res['steamid'] != steamid:
        res['code'], res['message'] = 'wrong_account', 'Steam signed in a different account than this one.'
    res['ok'] = not res['code'] and res['done']
    res['complete'] = bool(res['ok'] and res['inventory'] is not None and all(
        u['error'] is None and u['loaded'] == u['item_count'] for u in res['units']))
    return res


# ── the raw replies, kept for the report, the preview and Undo ───────────

def _raw_dir():
    return os.path.join(config.data_dir(), 'storage_reads')


def save_raw(read_id, res):
    d = _raw_dir()
    os.makedirs(d, mode=0o700, exist_ok=True)
    keep = {k: res.get(k) for k in ('steamid', 'inventory', 'units', 'complete', 'code')}
    with gzip.open(os.path.join(d, f'{int(read_id)}.json.gz'), 'wt', encoding='utf-8') as f:
        json.dump(keep, f, separators=(',', ':'))
    files = sorted((int(n.split('.')[0]) for n in os.listdir(d) if n.endswith('.json.gz') and n.split('.')[0].isdigit()),
                   reverse=True)
    for old in files[KEEP_RAW:]:
        try:
            os.remove(os.path.join(d, f'{old}.json.gz'))
        except OSError:
            pass


def load_raw(read_id):
    try:
        with gzip.open(os.path.join(_raw_dir(), f'{int(read_id)}.json.gz'), 'rt', encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def summary(res):
    units = res.get('units') or []
    return {'units': len(units), 'stored': sum(u.get('loaded') or 0 for u in units),
            'expected': sum(u.get('item_count') or 0 for u in units),
            'inventory': len(res.get('inventory') or []), 'complete': bool(res.get('complete')),
            'incomplete_units': [u['unit_id'] for u in units if u.get('error') or u.get('loaded') != u.get('item_count')],
            'code': res.get('code'), 'message': res.get('message')}


def record(steamid, res, status, extra=None):
    """One storage_reads row + the raw reply + the unit list. -> read id."""
    now = _now()
    detail = {**summary(res), **(extra or {})}
    conn = db.connect()
    try:
        with conn:
            rid = conn.execute('INSERT INTO storage_reads (steamid, at, status, detail_json) VALUES (?,?,?,?)',
                               (steamid, now, status, json.dumps(detail))).lastrowid
            if res.get('ok'):
                conn.execute('DELETE FROM storage_units WHERE steamid=?', (steamid,))
                conn.executemany('INSERT INTO storage_units (steamid, unit_id, name, item_count, loaded_count, read_at) '
                                 'VALUES (?,?,?,?,?,?)',
                                 [(steamid, u['unit_id'], u.get('name'), u.get('item_count'), u.get('loaded'), now)
                                  for u in res.get('units') or []])
    finally:
        conn.close()
    if res.get('ok'):
        save_raw(rid, res)
    return rid


def set_detail(read_id, status=None, **fields):
    conn = db.connect()
    try:
        r = conn.execute('SELECT detail_json FROM storage_reads WHERE id=?', (read_id,)).fetchone()
        if not r:
            return
        d = {**json.loads(r['detail_json'] or '{}'), **fields}
        with conn:
            if status:
                conn.execute('UPDATE storage_reads SET detail_json=?, status=? WHERE id=?', (json.dumps(d), status, read_id))
            else:
                conn.execute('UPDATE storage_reads SET detail_json=? WHERE id=?', (json.dumps(d), read_id))
    finally:
        conn.close()


# ── a button press: the read in the background ───────────────────────────

def start(steamid, dry_run=True):
    """Start one account's read in the background. -> status(steamid), or
    {state: refused, code, message}."""
    if steamid not in accounts.active_steamids():
        return {'state': 'refused', 'code': 'not_account', 'message': 'That account is not in your Portfolio.'}
    ok, code = available()
    if not ok:
        return {'state': 'refused', 'code': code, 'message': MESSAGES[code]}
    if not auth.client_token(steamid):
        return {'state': 'refused', 'code': 'not_signed_in', 'message': MESSAGES['not_signed_in']}
    if not _LOCK.acquire(blocking=False):
        return {'state': 'refused', 'code': 'busy', 'message': MESSAGES['busy']}
    _STATE[steamid] = {'state': 'running', 'stage': 'starting', 'started': _now(), 'dry_run': bool(dry_run)}
    threading.Thread(target=_run, args=(steamid, bool(dry_run)), name=f'storage-read-{steamid[-4:]}',
                     daemon=True).start()
    return status(steamid)


def _run(steamid, dry_run):
    try:
        def stage(s):
            _STATE[steamid]['stage'] = s
        try:
            res = run_helper(steamid, on_stage=stage)
        except ReadError as e:
            res = {'ok': False, 'code': e.code, 'message': str(e), 'units': [], 'inventory': None}
        except Exception as e:
            redact.log('STORAGE', f'read failed: {type(e).__name__}')
            res = {'ok': False, 'code': 'error', 'message': f'The read failed ({type(e).__name__}).',
                   'units': [], 'inventory': None}
        try:
            rid = record(steamid, res, 'failed' if not res.get('ok') else 'read')
        except Exception as e:
            redact.log('STORAGE', f'record failed: {type(e).__name__}')
            _STATE[steamid] = {**_STATE.get(steamid, {}), 'state': 'failed', 'finished': _now(),
                               'message': f'The read could not be saved ({type(e).__name__}). Nothing was changed.'}
            return
        out = {'state': 'done' if res.get('ok') else 'failed', 'read_id': rid, 'code': res.get('code'),
               'message': res.get('message'), 'finished': _now()}
        if res.get('ok'):
            stage('checking')
            try:
                out.update(process(steamid, rid, res, dry_run))
            except Exception as e:
                redact.log('STORAGE', f'apply failed: {type(e).__name__}')
                set_detail(rid, status='not_applied', apply_error=type(e).__name__)
                out.update(state='failed', message=f'The read worked but applying it failed ({type(e).__name__}). '
                                                   'Nothing was changed.')
        _STATE[steamid] = {**_STATE.get(steamid, {}), **out}
    finally:
        _LOCK.release()


def process(steamid, rid, res, dry_run=True):
    """After a read: name every copy, check the main inventory against Steam's
    web inventory (one signed-in read: a button press), work out what the read
    would change, and -- unless dry_run -- apply it when the read is complete
    and the self-test passed. -> {applied, blocked, report}"""
    from portfolio import storage_apply
    from steam import inventory
    named = storage_apply.name_read(res)
    web = inventory.steam_inventory(steamid)
    st = storage_apply.self_test(named['inventory'], web)
    report = storage_apply.apply(steamid, rid, named, dry_run=True)
    blocked = None
    if not res.get('complete'):
        blocked = 'Not every Storage Unit loaded completely, so nothing was changed. Try again.'
    elif not st['ok']:
        blocked = "The names didn't check out against Steam's own list, so nothing was changed: " + str(st['reason'])
    elif named['table_error'] and not named['units']:
        blocked = f"{named['table_error']}, so nothing was changed."
    applied = False
    if not dry_run and not blocked:
        report = storage_apply.apply(steamid, rid, named)
        applied = True
        from steam import trade_offers
        trade_offers.watch_read(steamid, named)      # Step 5: "tradable now" when its protection ends
    set_detail(rid, status=None if applied else ('blocked' if blocked else 'dry_run'), blocked=blocked,
               unknown=named['unknown'], self_test={k: (v[:20] if isinstance(v, list) else v) for k, v in st.items()},
               **({} if applied else {'report': report}))
    return {'applied': applied, 'blocked': blocked, 'report': {k: v for k, v in report.items() if k != 'items'}}


def status(steamid):
    s = dict(_STATE.get(steamid) or {'state': 'idle'})
    if s.get('state') == 'running':
        s['seconds'] = _now() - s.get('started', _now())
    return s


def brief(detail):
    """A read's detail_json as the screens need it: the figures, never the
    undo record or the copy lists."""
    rep = detail.get('report') or {}
    st = detail.get('self_test') or {}
    return {'units': detail.get('units'), 'stored': detail.get('stored'), 'complete': detail.get('complete'),
            'code': detail.get('code'), 'message': detail.get('message'), 'blocked': detail.get('blocked'),
            'apply_error': detail.get('apply_error'), 'change_id': detail.get('change_id'),
            'unknown': (detail.get('unknown') or [])[:10],
            'self_test': {k: st.get(k) for k in ('ok', 'matched', 'skipped', 'reason')} if st else None,
            'report': {k: v for k, v in rep.items() if k not in ('items', 'new_holdings')} if rep else None,
            'new_holdings': len(rep.get('new_holdings') or []) if rep else None}


def overview():
    """For Settings → Steam accounts: per account, the Steam-client sign-in,
    the latest read and its units. Reads only."""
    signed = auth.client_signed_in()
    ok, code = available()
    conn = db.connect()
    try:
        last = {}
        for r in conn.execute('SELECT s.* FROM storage_reads s JOIN (SELECT steamid, MAX(id) AS id FROM storage_reads '
                              'GROUP BY steamid) m ON m.id=s.id'):
            last[r['steamid']] = {'id': r['id'], 'at': r['at'], 'status': r['status'],
                                  'detail': brief(json.loads(r['detail_json'] or '{}'))}
        units = {}
        for r in conn.execute('SELECT * FROM storage_units ORDER BY steamid, name COLLATE NOCASE, unit_id'):
            units.setdefault(r['steamid'], []).append({'unit_id': r['unit_id'], 'name': r['name'],
                                                       'item_count': r['item_count'], 'loaded': r['loaded_count'],
                                                       'read_at': r['read_at']})
    finally:
        conn.close()
    per = {}
    for sid in set(signed) | set(last) | set(units):
        per[sid] = {'client': signed.get(sid), 'last_read': last.get(sid), 'units': units.get(sid, []),
                    'running': status(sid)}
    return {'available': ok, 'unavailable': None if ok else MESSAGES[code], 'accounts': per}
