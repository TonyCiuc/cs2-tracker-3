#!/usr/bin/env python3
"""Phase 7, step 4: bring the 5 Aug workbook into the Portfolio DB.

Run it with the app stopped, as the user that owns the data, with the plan
made by tools/workbook_plan.py:

    sudo -u cs2tracker env TRACK2P_DATA=/opt/cs2tracker/data/portfolio \\
        python3 -X utf8 /opt/cs2tracker/portfolio/tools/import_workbook.py --apply plan.json
    ... --undo

--apply (once; refused while workbook copies are there):
  1. per plan item, copies to add = workbook copies - copies held now (both
     accounts), never below 0: where Steam counts more, Steam's count stays.
     Each is a stored copy (present=0, in_storage=1, origin='workbook', asset
     id 'wb0805:<holding id>:<n>', never a Steam id) on the item's account,
     with the charm's pattern where the workbook named one. A complete Steam
     read leaves stored copies alone (portfolio/holdings.py apply_inventory).
  2. every workbook cost becomes an 'import' proposal (portfolio/csvio.py,
     one line per account holding the item) and is applied: each has the
     app's own Undo under Import costs.
  3. a holding already at the workbook cost, but marked estimated or left
     blank, loses the mark (no proposal is made for an unchanged cost).
  4. what was done goes to <data>/workbook-import.json, for --undo.
--undo: reverts this run's applied proposals and marks, removes the workbook
  copies (a copy taken out of storage that stood for one is a plain arrival
  again), recounts. Holdings it made stay, empty and hidden.

--replace (2026-10-09, owner: "for now" the Portfolio is exactly the workbook):
  1. snapshot of the whole DB to <data>/backups/portfolio-before-workbook-
     <stamp>.sqlite3 (SQLite backup API; never rotated by core/backup.py);
  2. deletes every item and the account history (WIPE) and the per-account
     Steam read markers (READ_MARKS), so a later read starts a new baseline;
     sign-ins, Settings, keys and market prices stay;
  3. sets the fetch mode to Steam-off: the daily inventory read would
     otherwise add Steam's copies on top. In the merged app the setting that
     lasts is Settings -> Request speed (data/request_speed.json, re-applied
     on every start), so set Steam-off there too (POST /api/speed);
  4. --apply as above, onto the empty book.
--restore SNAPSHOT: copies a snapshot back over the DB (the app stopped).
  Then set Settings -> Request speed -> fetch mode back to automatic.

--set-aside (2026-10-09, owner: instead of deleting, the old items wait in
  Changes and the Portfolio shows the workbook):
  1. snapshot to <data>/backups/portfolio-before-set-aside-<stamp>.sqlite3;
  2. every held copy (in the inventory or in a Storage Unit) stops counting
     and becomes an open "gone" change: Changes, "Left with no explanation"
     (In storage keeps it, Ignore lets it go). user_undone=1, so a Storage
     move in Steam's history never puts one back by itself; history, costs
     and past answers stay;
  3. --apply as above: nothing is held now, so every workbook item gets its
     full workbook count and cost.
  Steam must stay off (Settings -> Request speed): a read would see the old
  copies again and count them on top. Undo: --restore the snapshot.

--link-steam PLAN_JSON [--before SNAPSHOT] (Phase 7c, after --set-aside; owner: the
  Portfolio is the 5 Aug workbook, new unregistered items are flagged from
  tomorrow):
  1. snapshot to <data>/backups/portfolio-before-link-steam-<stamp>.sqlite3;
  2. deletes the "gone" entries --set-aside made (Changes is as before it);
  3. the old copies that were in the inventory are present again (from the
     pre-set-aside snapshot, the log's by default); old stored copies stay
     uncounted: the workbook copies stand for the Storage Units;
  4. sets the cut-off (holdings.BASELINE_KEY) and runs holdings.reconcile():
     each Steam copy takes the place of a workbook copy of its name; the
     rest is 'baseline' (hidden); from now on new ones are asked in Changes;
  5. each account's daily inventory read is due in a day (tomorrow);
  6. every held holding of a workbook item, on either account, gets the
     workbook's cost (the matching may have filled the other account's).
  Then Steam can be on again (Settings -> Request speed -> automatic).
"""
import argparse
import json
import os
import re
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import clock, config, db, fetch_mode  # noqa: E402
from portfolio import corrections, csvio, holdings  # noqa: E402

ORIGIN = 'workbook'
PREFIX = 'wb0805:'
LOG = 'workbook-import.json'
# children before parents (holdings, venue_trades are referenced)
WIPE = ('holding_assets', 'price_corrections', 'inventory_changes', 'flags', 'dupe_answers', 'dupe_confirmed',
        'venue_suggestions', 'steam_trades', 'venue_trades', 'market_sales', 'market_purchases',
        'market_backfill_events', 'market_backfill', 'token_redemptions', 'token_purchases', 'token_meta',
        'inv_events', 'holdings')
READ_MARKS = ('inventory.complete.%', 'inventory.daily.%', 'market.daily.%', 'tokens.daily.%')
WEAR_RE = re.compile(r'\((Factory New|Minimal Wear|Field-Tested|Well-Worn|Battle-Scarred)\)\s*$')


def _log_path():
    return os.path.join(config.data_dir(), LOG)


def _csv(lines):
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator='\n')
    w.writerow(['Item', 'Account', 'Cost per copy', 'Currency'])
    w.writerows(lines)
    return buf.getvalue()


def apply(plan):
    db.init()
    now = int(clock.now())
    conn = db.connect()
    try:
        if conn.execute('SELECT 1 FROM holding_assets WHERE origin=? LIMIT 1', (ORIGIN,)).fetchone():
            return {'ok': False, 'error': 'The workbook copies are already there: run --undo first.'}
        before = {r['id'] for r in conn.execute('SELECT id FROM holdings')}
        added, made, per_account = 0, [], {}
        with conn:
            for it in plan['items']:
                held = conn.execute('SELECT COALESCE(SUM(quantity), 0) AS n FROM holdings WHERE market_hash_name=?',
                                    (it['name'],)).fetchone()['n']
                add = max(0, it['workbook_qty'] - held)
                if not add:
                    continue
                m = WEAR_RE.search(it['name'])
                hid = holdings.holding_for(conn, it['account'], it['name'], now, exterior=m.group(1) if m else None)
                if hid not in before:
                    made.append(hid)
                patterns = list(it.get('patterns_added') or []) + list(it.get('patterns_not_placed') or [])
                conn.executemany(
                    'INSERT INTO holding_assets (steamid, asset_id, holding_id, paint_seed, present, in_storage, '
                    'origin, first_seen_at, last_seen_at) VALUES (?,?,?,?,0,1,?,?,?)',
                    [(it['account'], f'{PREFIX}{hid}:{n}', hid, patterns[n] if n < len(patterns) else None,
                      ORIGIN, now, now) for n in range(add)])
                added += add
                per_account[it['account']] = per_account.get(it['account'], 0) + add
            for sid in {r['steamid'] for r in conn.execute('SELECT DISTINCT steamid FROM holdings')}:
                holdings.recount(conn, sid, now)
    finally:
        conn.close()
    costs = _apply_costs(plan, now)
    log = {'at': now, 'workbook_sha256': plan.get('workbook_sha256'), 'copies_added': added,
           'copies_by_account': per_account, 'holdings_made': made, **costs}
    with open(_log_path(), 'w', encoding='utf-8') as f:
        json.dump(log, f, indent=1, ensure_ascii=False)
    return {'ok': True, **{k: v for k, v in log.items() if k not in ('applied', 'holdings_made')},
            'applied': len(costs['applied']), 'holdings_made': len(made)}


def _apply_costs(plan, now):
    """Every held holding of a workbook item, on any account, gets the
    workbook's cost: an 'import' proposal (portfolio/csvio.py) that is
    applied, or, when the cost is already right, only its estimated / left
    blank mark goes. -> what was done, for the log."""
    lines, wanted = [], {}
    conn = db.connect()
    try:
        for it in plan['items']:
            if it.get('cost_each') is None:
                continue
            for r in conn.execute('SELECT id, steamid FROM holdings WHERE market_hash_name=? AND quantity>0',
                                  (it['name'],)):
                lines.append([it['name'], r['steamid'], f"{it['cost_each']:.2f}", 'GBP'])
                wanted[r['id']] = it['cost_each']
    finally:
        conn.close()

    applied_before = {c['id'] for c in corrections.listing(csvio.IMPORT, 'applied')}
    proposed = csvio.propose(_csv(lines))
    done = corrections.apply_all(csvio.IMPORT)
    applied = sorted({c['id'] for c in corrections.listing(csvio.IMPORT, 'applied')} - applied_before)

    marks = []
    conn = db.connect()
    try:
        with conn:
            for hid, cost in wanted.items():
                h = conn.execute('SELECT buy_price, buy_currency, cost_state FROM holdings WHERE id=?',
                                 (hid,)).fetchone()
                if (h and h['cost_state'] in ('estimate', 'blank') and h['buy_price'] is not None
                        and abs(h['buy_price'] - cost) < 0.005 and (h['buy_currency'] or 'GBP') == 'GBP'):
                    conn.execute('UPDATE holdings SET cost_state=NULL, updated_at=? WHERE id=?', (now, hid))
                    marks.append([hid, h['cost_state']])
    finally:
        conn.close()

    problems = [r for r in proposed.get('rows', []) if r['status'] == 'problem']
    return {'cost_lines': len(lines), 'proposed': proposed.get('proposed'), 'applied': applied,
            'apply_failed': done['failed'], 'marks_cleared': marks,
            'problems': [{'line': r['line'], 'name': r['name'], 'reason': r['reason']} for r in problems]}


def _copy_db(src_path, dst_path):
    src = sqlite3.connect(src_path)
    try:
        dst = sqlite3.connect(dst_path)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def _snapshot(prefix):
    folder = os.path.join(config.data_dir(), 'backups')
    os.makedirs(folder, exist_ok=True)
    snapshot = os.path.join(folder, time.strftime(prefix + '-%Y%m%d-%H%M%S.sqlite3', time.gmtime(clock.now())))
    _copy_db(config.db_path(), snapshot + '.part')
    os.replace(snapshot + '.part', snapshot)
    return snapshot


def replace(plan):
    db.init()
    snapshot = _snapshot('portfolio-before-workbook')
    conn = db.connect()
    try:
        with conn:
            deleted = {t: conn.execute(f'DELETE FROM {t}').rowcount for t in WIPE}
            marks = sum(conn.execute('DELETE FROM app_settings WHERE key LIKE ?', (k,)).rowcount for k in READ_MARKS)
    finally:
        conn.close()
    fetch_mode.set_override(fetch_mode.STEAM_OFF)
    res = apply(plan)
    with open(_log_path(), encoding='utf-8') as f:
        log = json.load(f)
    log.update(replaced=True, snapshot=snapshot, deleted=deleted, read_marks_deleted=marks)
    with open(_log_path(), 'w', encoding='utf-8') as f:
        json.dump(log, f, indent=1, ensure_ascii=False)
    return {**res, 'snapshot': snapshot, 'deleted': deleted, 'read_marks_deleted': marks,
            'fetch_mode': fetch_mode.mode()}


def set_aside(plan):
    db.init()
    conn = db.connect()
    try:
        if conn.execute('SELECT 1 FROM holding_assets WHERE origin=? LIMIT 1', (ORIGIN,)).fetchone():
            return {'ok': False, 'error': 'The workbook copies are already there: --restore a snapshot first.'}
    finally:
        conn.close()
    snapshot = _snapshot('portfolio-before-set-aside')
    now = int(clock.now())
    conn = db.connect()
    try:
        held = conn.execute('SELECT a.steamid, a.asset_id, a.holding_id, h.market_hash_name FROM holding_assets a '
                            'JOIN holdings h ON h.id=a.holding_id WHERE a.present=1 OR a.in_storage=1').fetchall()
        ev = json.dumps({'source': 'workbook_reset', 'at': now})
        with conn:
            conn.executemany(
                'INSERT OR IGNORE INTO inventory_changes (steamid, asset_id, holding_id, name, change, last_seen_at, '
                "noticed_at, cls, evidence, status, user_undone) VALUES (?,?,?,?,'gone',?,?,'unexplained',?,'open',1)",
                [(r['steamid'], r['asset_id'], r['holding_id'], r['market_hash_name'], now, now, ev) for r in held])
            conn.execute('UPDATE holding_assets SET present=0, in_storage=0 WHERE present=1 OR in_storage=1')
            for sid in {r['steamid'] for r in conn.execute('SELECT DISTINCT steamid FROM holdings')}:
                holdings.recount(conn, sid, now)
    finally:
        conn.close()
    res = apply(plan)
    with open(_log_path(), encoding='utf-8') as f:
        log = json.load(f)
    log.update(replaced=True, set_aside=len(held), snapshot=snapshot)
    with open(_log_path(), 'w', encoding='utf-8') as f:
        json.dump(log, f, indent=1, ensure_ascii=False)
    return {**res, 'set_aside': len(held), 'snapshot': snapshot, 'fetch_mode': fetch_mode.mode()}


def link_steam(plan, before=None):
    db.init()
    if not os.path.exists(_log_path()):
        return {'ok': False, 'error': f'No {LOG} in {config.data_dir()}: run --set-aside first.'}
    with open(_log_path(), encoding='utf-8') as f:
        log = json.load(f)
    if not log.get('set_aside') or log.get('linked_at'):
        return {'ok': False, 'error': 'Only once, right after --set-aside.'}
    before = before or log['snapshot']
    if not os.path.isfile(before):
        return {'ok': False, 'error': f'No pre-set-aside snapshot at {before}.'}
    snapshot = _snapshot('portfolio-before-link-steam')
    now = int(clock.now())
    conn = db.connect()
    try:
        conn.execute('ATTACH DATABASE ? AS before_db', (before,))
        aside = "change='gone' AND user_undone=1 AND last_seen_at=noticed_at AND noticed_at BETWEEN ? AND ?"
        span = (log['at'] - 3600, log['at'])
        with conn:
            keys = conn.execute(f'SELECT steamid, asset_id FROM inventory_changes WHERE {aside}', span).fetchall()
            conn.executemany(
                'UPDATE holding_assets SET in_storage=0, present=COALESCE((SELECT b.present FROM '
                'before_db.holding_assets b WHERE b.steamid=holding_assets.steamid AND '
                "b.asset_id=holding_assets.asset_id), 0) WHERE steamid=? AND asset_id=? AND COALESCE(origin, '') "
                "!= 'workbook'", [(k['steamid'], k['asset_id']) for k in keys])
            removed = conn.execute(f'DELETE FROM inventory_changes WHERE {aside}', span).rowcount
            present = conn.execute("SELECT COUNT(*) FROM holding_assets WHERE present=1 "
                                   "AND COALESCE(origin, '') != 'workbook'").fetchone()[0]
            conn.execute('INSERT INTO app_settings (key, value, updated_at) VALUES (?,?,?) ON CONFLICT(key) '
                         'DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at',
                         (holdings.BASELINE_KEY, str(now), now))
            matched = holdings.reconcile(conn, now)
            sids = {r['steamid'] for r in conn.execute('SELECT steamid FROM accounts')}
            for sid in sids:
                conn.execute('INSERT INTO app_settings (key, value, updated_at) VALUES (?,?,?) ON CONFLICT(key) '
                             'DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at',
                             (f'inventory.daily.{sid}', str(now), now))
            for sid in sids | {r['steamid'] for r in conn.execute('SELECT DISTINCT steamid FROM holdings')}:
                holdings.recount(conn, sid, now)
        conn.execute('DETACH DATABASE before_db')
    finally:
        conn.close()
    costs = _apply_costs(plan, now)
    log['applied'] = log.get('applied', []) + costs['applied']
    log['marks_cleared'] = log.get('marks_cleared', []) + costs['marks_cleared']
    log.update(linked_at=now, link_snapshot=snapshot)
    with open(_log_path(), 'w', encoding='utf-8') as f:
        json.dump(log, f, indent=1, ensure_ascii=False)
    return {'ok': True, 'aside_entries_removed': removed, 'copies_set_aside': len(keys),
            'steam_copies_present': present, 'matched': matched, 'cost_lines': costs['cost_lines'],
            'applied': len(costs['applied']), 'apply_failed': costs['apply_failed'],
            'marks_cleared': len(costs['marks_cleared']), 'problems': costs['problems'], 'snapshot': snapshot}


def restore(snapshot):
    if not os.path.isfile(snapshot):
        return {'ok': False, 'error': f'No snapshot at {snapshot}.'}
    _copy_db(snapshot, config.db_path())
    if os.path.exists(_log_path()):
        os.replace(_log_path(), _log_path().replace('.json', f'.restored-{int(clock.now())}.json'))
    return {'ok': True, 'restored': snapshot, 'fetch_mode': fetch_mode.mode()}


def undo():
    db.init()
    path = _log_path()
    if not os.path.exists(path):
        return {'ok': False, 'error': f'No {LOG} in {config.data_dir()}: nothing to undo.'}
    with open(path, encoding='utf-8') as f:
        log = json.load(f)
    if log.get('replaced'):
        return {'ok': False, 'error': f"This import replaced the Portfolio: use --restore {log['snapshot']}."}
    reverted = sum(1 for cid in log['applied'] if corrections.revert(cid)['ok'])
    now = int(clock.now())
    conn = db.connect()
    try:
        with conn:
            for hid, state in log['marks_cleared']:
                conn.execute('UPDATE holdings SET cost_state=? WHERE id=? AND cost_state IS NULL', (state, hid))
            conn.execute("UPDATE inventory_changes SET status='info', decision=NULL, decided_at=NULL "
                         "WHERE change='arrived' AND decision='from_storage' "
                         "AND json_extract(evidence, '$.stands_for') LIKE ?", (PREFIX + '%',))
            removed = conn.execute('DELETE FROM holding_assets WHERE origin=?', (ORIGIN,)).rowcount
            for sid in {r['steamid'] for r in conn.execute('SELECT DISTINCT steamid FROM holdings')}:
                holdings.recount(conn, sid, now)
    finally:
        conn.close()
    os.replace(path, path.replace('.json', f'.undone-{now}.json'))
    return {'ok': True, 'reverted': reverted, 'of': len(log['applied']), 'copies_removed': removed,
            'marks_restored': len(log['marks_cleared'])}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--apply', metavar='PLAN_JSON')
    g.add_argument('--undo', action='store_true')
    g.add_argument('--replace', metavar='PLAN_JSON')
    g.add_argument('--restore', metavar='SNAPSHOT')
    g.add_argument('--set-aside', metavar='PLAN_JSON')
    g.add_argument('--link-steam', metavar='PLAN_JSON')
    ap.add_argument('--before', metavar='PRE_SET_ASIDE_SNAPSHOT', help='with --link-steam (default: the log\'s)')
    args = ap.parse_args()
    t = time.time()
    if args.apply or args.replace or args.set_aside:
        with open(args.apply or args.replace or args.set_aside, encoding='utf-8') as f:
            plan = json.load(f)
        res = apply(plan) if args.apply else replace(plan) if args.replace else set_aside(plan)
    elif args.restore:
        res = restore(args.restore)
    elif args.link_steam:
        with open(args.link_steam, encoding='utf-8') as f:
            res = link_steam(json.load(f), args.before)
    else:
        res = undo()
    res['seconds'] = round(time.time() - t, 1)
    print(json.dumps(res, indent=1, ensure_ascii=False))
    sys.exit(0 if res.get('ok') else 1)


if __name__ == '__main__':
    main()
