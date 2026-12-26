"""portfolio/auto_answers.py -- the questions answered by themselves (the
Changes rework, 20 Oct 2026; owner: rely on Storage Unit reads, drop the
question queue).

Each kind of question gets the answer you would have tapped, applied by
portfolio/confirmations.py's own answer code, so each one keeps its Undo:

  question                      answer                 fallback (no price)
  Not in your 5 Aug workbook    keep (it counts)       -
  Sold on the Steam Market /    sold, at the payout    traded
    a marketplace
  Sold on CSFloat?              traded (CSFloat        -
                                  publishes no price)
  Traded away                   traded                 -
  Used in a trade-up            trade_up (leaves at    -
                                  its own cost)
  Used items                    used (leaves at its    -
                                  own cost)
  Left with no explanation      ignore ("left, reason  -
                                  unknown" in the
                                  timeline)

Off until you turn it on in Changes, after a preview (what each rule
answers, and each account's copies before -> after). Turning it on answers
every open question and keeps their ids (the first run), so turning it off
can take that whole run back. While on, a question that appears later is
answered after the refresh that found it (confirmations.refresh), and the
Changes badge counts nothing.

On for good since the platform redesign (step 1, 20 Oct 2026; the owner's Q5/Q11):
migration 28 turns it on, and the screen has no off switch. The first run
after that is kept as the first run (its Undo). An answer you undid is never
answered again by itself.

Since step 4 there is no question screen at all: each answer made here is
marked (evidence.auto), and the event it explains in Changes -> Timeline
says "Answered automatically", with its Undo and, once undone, the answers
to choose from.
"""
import json

from core import clock, db

ON_KEY, BATCH_KEY = 'changes.auto', 'changes.auto.batch'
RULES = (('unregistered', 'keep', None), ('venue_sold', 'sold', 'traded'), ('sold', 'sold', 'traded'),
         ('csfloat', 'traded', None), ('traded', 'traded', None), ('trade_up', 'trade_up', None),
         ('used', 'used', None), ('unexplained', 'ignore', None))
TITLES = {'unregistered': 'Not in your 5 Aug workbook: counted', 'venue_sold': 'Sold on a marketplace: recorded',
          'sold': 'Sold on the Steam Market: recorded at the payout', 'csfloat': 'Traded from a CSFloat account: traded',
          'traded': 'Traded away: traded', 'trade_up': 'Used in a trade-up: leaves at its own cost',
          'used': 'Used: leaves at its own cost', 'unexplained': 'Left with no explanation: "left, reason unknown"'}


def on():
    return db.get_setting(ON_KEY) == '1'


def _open_by_rule():
    """{group key: [open change rows]} for every rule."""
    from portfolio import confirmations as cf, history as ph
    rows = ph.changes(None)
    return {key: cf._in_group(key, rows) for key, _, _ in RULES}


def _copies(conn):
    from portfolio import holdings
    return {r[0]: r[1] for r in conn.execute(
        'SELECT a.steamid, COUNT(*) FROM holding_assets a WHERE ' + holdings.HELD + ' GROUP BY a.steamid')}


def _run(dry, skip_undone=False):
    """Answer every open question by its rule, in one transaction (rolled
    back when dry). -> {rules: [{key, title, count, answered, fallback}],
    before, after, ids, skipped}"""
    from portfolio import confirmations as cf, holdings
    groups = _open_by_rule()
    out = {'rules': [], 'ids': [], 'skipped': 0}
    if not dry and not any(groups.values()):
        return {**out, 'before': {}, 'after': {}}       # nothing open: no write lock taken
    conn = db.connect()
    try:
        conn.execute('BEGIN IMMEDIATE')
        out['before'] = _copies(conn)
        sids = set()
        for key, action, fallback in RULES:
            rows = groups.get(key) or []
            done = fell = 0
            for r in rows:
                row = conn.execute(cf._OPEN_ROW + ' AND id=?', (r['id'],)).fetchone()
                if not row or (skip_undone and row['user_undone']):
                    continue                  # after a refresh: an answer you undid stays yours to give
                row = dict(row)
                err = cf._answer(conn, row, action, None, None)
                if err and fallback:
                    err = cf._answer(conn, row, fallback, None, None)
                    fell += not err
                if err:
                    out['skipped'] += 1
                    continue
                # platform step 4: marked, so its event says "Answered automatically" (Undo there)
                conn.execute("UPDATE inventory_changes SET evidence=json_set(CASE WHEN json_valid(evidence) "
                             "THEN evidence ELSE '{}' END, '$.auto', 1) WHERE id=?", (row['id'],))
                done += 1
                out['ids'].append(row['id'])
                sids.add(row['steamid'])
            if rows:
                out['rules'].append({'key': key, 'title': TITLES[key], 'count': len(rows), 'answered': done,
                                     'fallback': fell})
        for sid in sids:
            holdings.recount(conn, sid)
        out['after'] = _copies(conn)
        if dry:
            conn.rollback()
        else:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return out


def _names():
    conn = db.connect()
    try:
        return {r[0]: r[1] or r[0] for r in conn.execute('SELECT steamid, account_name FROM accounts')}
    finally:
        conn.close()


def preview():
    """What turning it on would answer, and each account's copies before ->
    after. Writes nothing."""
    r = _run(dry=True)
    names = _names()
    return {'on': on(), 'rules': r['rules'], 'total': len(r['ids']), 'skipped': r['skipped'],
            'accounts': [{'steamid': sid, 'name': names.get(sid, sid), 'before': r['before'].get(sid, 0),
                          'after': r['after'].get(sid, 0)} for sid in sorted(set(r['before']) | set(r['after']))]}


def status():
    b = json.loads(db.get_setting(BATCH_KEY) or 'null') or {}
    return {'on': on(), 'since': b.get('at'), 'first_run': len(b.get('ids') or []),
            'can_undo_first_run': bool(b.get('ids'))}


def turn_on():
    """Answer every open question now, keep the run for its Undo, and keep
    answering new ones. -> the run's report"""
    from portfolio import confirmations as cf
    if on():
        return {'ok': False, 'error': 'Already answering by themselves.'}
    r = _run(dry=False)
    db.set_setting(BATCH_KEY, json.dumps({'at': int(clock.now()), 'ids': r['ids']}))
    db.set_setting(ON_KEY, '1')
    cf.stale()
    return {'ok': True, 'answered': len(r['ids']), 'skipped': r['skipped'], 'rules': r['rules']}


def turn_off(undo_first_run=False):
    """Stop answering by themselves; optionally take the first run back
    (each of its answers, newest first, through confirmations.undo)."""
    from portfolio import confirmations as cf
    undone = failed = 0
    if undo_first_run:
        b = json.loads(db.get_setting(BATCH_KEY) or 'null') or {}
        for cid in reversed(b.get('ids') or []):
            if cf.undo(cid)['ok']:
                undone += 1
            else:
                failed += 1                   # already undone by hand, or settled by a later read
        db.set_setting(BATCH_KEY, json.dumps({'at': b.get('at'), 'ids': []}))
    db.set_setting(ON_KEY, '0')
    cf.stale()
    return {'ok': True, 'undone': undone, 'not_undone': failed}


def apply_open():
    """While on: answer what a refresh found open. The first run since it
    was turned on by migration 28 is kept as the first run. -> count answered"""
    if not on():
        return 0
    r = _run(dry=False, skip_undone=True)
    if r['ids'] and db.get_setting(BATCH_KEY) is None:
        db.set_setting(BATCH_KEY, json.dumps({'at': int(clock.now()), 'ids': r['ids']}))
    return len(r['ids'])
