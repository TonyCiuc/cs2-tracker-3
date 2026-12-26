"""portfolio/dupes.py -- possible duplicates (v1.3.0, the owner's decision 2).

"No duplicate data, ever." The database already allows one link per row
(venue_trades.matched is one column; one origin per copy is one column; one
applied purchase suggestion per copy is a unique index). What it cannot stop
is the same money arriving twice from different places. This module finds it,
from stored rows only (no request), and makes sure it is NOT counted:

  copy_two_costs           one copy with a cost from more than one record (a
                           Steam Market purchase, a marketplace purchase, a
                           token redemption, or the same purchase read twice)
  purchase_two_copies      one marketplace purchase linked to one copy and
                           applied to another
  suggested_and_unmatched  a purchase you applied to a copy that still matches
                           no copy
  sale_twice               one copy sold twice on a marketplace, or one Steam
                           Market sale answered for two copies

In each group ONE record is counted: the first one stored (it was already
counted before the others turned up), so totals never change because a
duplicate arrived. The others are left out of cost proposals, sales, the
Unboxings parts and the exports until you answer:

  Keep <one>   that record is counted, the others are not
  Merge        they are the same thing: the first stays counted, the rest not
  Dismiss      not duplicates: every record is counted
  Undo         back to open (the first counted, the rest not)

Answers live in `dupe_answers` (migration 19), keyed by the group, so a
re-read never re-opens a group you answered.

v1.3.1 (owner, 2026-10-02): CONFIRMED DUPLICATES. Each extra record (one not
counted) can be marked a duplicate on its own, per group ("Mark all as
duplicates") or for the whole list, with Undo. A confirmed record leaves its
group (a group left with one record is no longer a possible duplicate), is
stored in `dupe_confirmed` (migration 20) with what was detected, why, when
and who confirmed it, is listed read-only under "Confirmed duplicates", and is
never counted anywhere (it is in excluded()). Exports list it in its own CSV
("duplicates"), flagged "duplicate, not counted". The record counted in a
group cannot be confirmed as a duplicate.
"""
import json

from core import clock, db

KINDS = {'copy_two_costs': 'Same copy, cost from more than one record',
         'purchase_two_copies': 'Same purchase linked to two copies',
         'suggested_and_unmatched': 'Applied, yet still matching no copy',
         'sale_twice': 'Same sale counted twice'}
ACTIONS = ('keep', 'merge', 'dismiss')
_ORDER = {'market_purchase': 0, 'venue_trade': 1, 'token': 2, 'change': 3}


def _now():
    return int(clock.now())


def _money(v, cur):
    return '' if v is None else f'{v:,.2f} {cur}'


def _day(ts):
    import time
    return time.strftime('%Y-%m-%d', time.gmtime(ts)) if ts else '?'


def _title(src):
    from marketplaces import registry
    return registry.title(src)


def _cost_records(conn):
    from steam import market_account
    recs = {}
    for r in conn.execute('SELECT * FROM market_purchases WHERE asset_id IS NOT NULL'):
        recs.setdefault((r['steamid'], r['asset_id']), []).append(
            {'ref': f"market_purchase:{r['id']}", 'name': r['market_hash_name'], 'stored': r['fetched_ts'],
             'what': f"Steam Market purchase {_day(r['bought_ts'])}, "
                     f"{_money(r['paid_amount'] / 100.0, market_account.iso_currency(r['paid_currency']))}"})
    for r in conn.execute("SELECT * FROM venue_trades WHERE kind='buy' AND matched IS NOT NULL"):
        recs.setdefault((r['steamid'], r['matched']), []).append(
            {'ref': f"venue_trade:{r['id']}", 'name': r['name'], 'stored': r['fetched_at'],
             'what': f"{_title(r['source'])} purchase {_day(r['at'])}, {_money(r['price'], r['currency'])}"})
    for r in conn.execute('SELECT * FROM token_redemptions'):
        recs.setdefault((r['steamid'], r['asset_id']), []).append(
            {'ref': f"token:{r['id']}", 'name': r['item_description'], 'stored': r['recorded_at'],
             'what': f"Token redemption {_day(r['transaction_date'])}, {abs(r['tokens'])} tokens"})
    return recs


def _sort(entries):
    return sorted(entries, key=lambda e: (e['stored'] or 0, _ORDER[e['ref'].split(':')[0]],
                                          int(e['ref'].split(':')[1])))


def _detect(conn):
    """-> [{key, kind, title, why, entries}] (entries in counting order)."""
    out = []
    for (sid, aid), es in sorted(_cost_records(conn).items()):
        if len(es) > 1:
            es = _sort(es)
            name = next((e['name'] for e in es if e['name']), aid)
            out.append({'key': f'cost:{sid}:{aid}', 'kind': 'copy_two_costs', 'steamid': sid, 'name': name,
                        'title': f'{name} (copy {aid})',
                        'why': f'{len(es)} records give this one copy a cost. A copy has one cost, so only the '
                               'first stored is counted until you say which is right.',
                        'entries': es})
    sugg = conn.execute("SELECT s.trade_id, s.steamid, s.asset_id, s.at, t.matched, t.steamid AS msid, t.name, "
                        "t.source, t.price, t.currency, t.at AS bought, t.fetched_at FROM venue_suggestions s "
                        "JOIN venue_trades t ON t.id = s.trade_id WHERE s.status='applied'").fetchall()
    for r in sugg:
        what = f"{_title(r['source'])} purchase {_day(r['bought'])}, {_money(r['price'], r['currency'])}"
        if r['matched'] is None:
            out.append({'key': f"unmatched:{r['trade_id']}", 'kind': 'suggested_and_unmatched', 'steamid': r['steamid'],
                        'name': r['name'], 'title': f"{r['name']} ({_title(r['source'])})",
                        'why': f"You applied this purchase to copy {r['asset_id']}, yet it is also listed as matching "
                               'no copy. Its cost is not counted until you answer.',
                        'entries': [{'ref': f"venue_trade:{r['trade_id']}", 'name': r['name'], 'stored': r['fetched_at'],
                                     'what': what}]})
        elif (r['matched'], r['msid']) != (r['asset_id'], r['steamid']):
            out.append({'key': f"twocopies:{r['trade_id']}", 'kind': 'purchase_two_copies', 'steamid': r['steamid'],
                        'name': r['name'], 'title': f"{r['name']} ({_title(r['source'])})",
                        'why': f"This purchase matches copy {r['matched']} by asset id and was also applied to copy "
                               f"{r['asset_id']}. One purchase is one copy: it counts for the asset id match only.",
                        'entries': [{'ref': f"venue_trade:{r['trade_id']}", 'name': r['name'], 'stored': r['fetched_at'],
                                     'what': what + f" -> copy {r['matched']}"},
                                    {'ref': f"suggestion:{r['trade_id']}", 'name': r['name'], 'stored': r['at'],
                                     'what': what + f" -> copy {r['asset_id']} (your pick)"}]})
    sells = {}
    for r in conn.execute("SELECT * FROM venue_trades WHERE kind='sell' AND matched IS NOT NULL"):
        sells.setdefault((r['steamid'], r['matched']), []).append(
            {'ref': f"venue_trade:{r['id']}", 'name': r['name'], 'stored': r['fetched_at'],
             'what': f"{_title(r['source'])} sale {_day(r['at'])}, {_money(r['price'], r['currency'])}"})
    for (sid, aid), es in sorted(sells.items()):
        if len(es) > 1:
            es = _sort(es)
            out.append({'key': f'sell:{sid}:{aid}', 'kind': 'sale_twice', 'steamid': sid, 'name': es[0]['name'],
                        'title': f"{es[0]['name']} (copy {aid})",
                        'why': f'{len(es)} marketplace sales for one copy. A copy is sold once: only the first '
                               'stored is counted.', 'entries': es})
    used = {}
    for r in conn.execute("SELECT id, name, asset_id, steamid, evidence, amount, currency, decided_at FROM "
                          "inventory_changes WHERE status='done' AND decision='sold'"):
        ev = json.loads(r['evidence'] or '{}')
        if ev.get('purchaseid'):
            used.setdefault((r['steamid'], ev['purchaseid']), []).append(
                {'ref': f"change:{r['id']}", 'name': r['name'], 'stored': r['decided_at'],
                 'what': f"copy {r['asset_id']} answered sold, {_money(r['amount'], r['currency'] or 'GBP')}"})
    for (sid, pid), es in sorted(used.items()):
        if len(es) > 1:
            es = _sort(es)
            out.append({'key': f'msale:{sid}:{pid}', 'kind': 'sale_twice', 'steamid': sid, 'name': es[0]['name'],
                        'title': f"{es[0]['name']} (Steam Market sale {pid})",
                        'why': f'One Steam Market sale is the answer for {len(es)} copies. One sale is one copy: '
                               'only the first answer is counted.', 'entries': es})
    return out


def _answers(conn):
    return {r['group_key']: dict(r) for r in conn.execute('SELECT * FROM dupe_answers')}


def _apply(groups, answers):
    for g in groups:
        a = answers.get(g['key'])
        g['status'] = {'keep': 'kept', 'merge': 'merged', 'dismiss': 'dismissed'}[a['status']] if a else 'open'
        refs = [e['ref'] for e in g['entries']]
        keep = a['keep'] if a and a['status'] == 'keep' and a['keep'] in refs else None
        if g['kind'] == 'purchase_two_copies' and not keep:
            keep = refs[0]
        for i, e in enumerate(g['entries']):
            if a and a['status'] == 'dismiss':
                e['counted'] = True
            elif g['kind'] == 'suggested_and_unmatched':
                e['counted'] = False
            else:
                e['counted'] = (e['ref'] == keep) if keep else i == 0
        g['answered_at'] = a['at'] if a else None
    return groups


def _confirmed(conn):
    return [dict(r) for r in conn.execute('SELECT * FROM dupe_confirmed ORDER BY confirmed_at, ref')]


def _without(groups, refs):
    """Take confirmed records out of their groups; a group left with one record
    (or none) is no longer a possible duplicate."""
    out = []
    for g in groups:
        g['detected_at'] = max((e['stored'] or 0) for e in g['entries']) or None
        es = [e for e in g['entries'] if e['ref'] not in refs]
        if len(es) == len(g['entries']) or len(es) > 1 or (es and g['kind'] == 'suggested_and_unmatched'):
            g['entries'] = es
            out.append(g)
    return out


def _state(conn):
    conf = _confirmed(conn)
    return _apply(_without(_detect(conn), {c['ref'] for c in conf}), _answers(conn)), conf


def groups():
    conn = db.connect()
    try:
        return _state(conn)[0]
    finally:
        conn.close()


def _shown(c):
    return {'ref': c['ref'], 'key': c['group_key'], 'kind': c['kind'], 'name': c['name'], 'title': c['title'],
            'what': c['what'], 'why': c['why'], 'detected_at': c['detected_at'], 'confirmed_at': c['confirmed_at'],
            'by': c['confirmed_by']}


def confirmed():
    conn = db.connect()
    try:
        return [_shown(c) for c in _confirmed(conn)]
    finally:
        conn.close()


def excluded():
    """Every record left out of totals right now: {'venue_trade:12', ...}
    (possible duplicates not counted, and every confirmed duplicate)."""
    conn = db.connect()
    try:
        gs, conf = _state(conn)
    finally:
        conn.close()
    return {e['ref'] for g in gs for e in g['entries'] if not e['counted']} | {c['ref'] for c in conf}


def ids(prefix, ex=None):
    """The ids of one record type left out: excluded-set -> {int}."""
    ex = excluded() if ex is None else ex
    return {int(r.split(':', 1)[1]) for r in ex if r.startswith(prefix + ':')}


def _counts(gs, conf):
    return {'open': sum(1 for g in gs if g['status'] == 'open'), 'total': len(gs), 'confirmed': len(conf)}


def counts():
    conn = db.connect()
    try:
        return _counts(*_state(conn))
    finally:
        conn.close()


def view():
    conn = db.connect()
    try:
        gs, conf = _state(conn)
    finally:
        conn.close()
    return {'groups': gs, 'confirmed': [_shown(c) for c in conf], 'counts': _counts(gs, conf), 'kinds': KINDS}


BY_ONE, BY_GROUP, BY_ALL = 'you (this record)', 'you (Mark all in this group)', 'you (Mark all, whole list)'


def _store(pairs, by):
    """pairs: [(group, entry)] -> rows in dupe_confirmed."""
    if not pairs:
        return {'ok': False, 'error': 'Nothing to mark: every record left here is counted.'}
    now = _now()
    conn = db.connect()
    try:
        with conn:
            conn.executemany('INSERT OR IGNORE INTO dupe_confirmed (ref, group_key, kind, name, title, what, why, '
                             'detected_at, confirmed_at, confirmed_by) VALUES (?,?,?,?,?,?,?,?,?,?)',
                             [(e['ref'], g['key'], g['kind'], g.get('name'), g['title'], e['what'], g['why'],
                               g.get('detected_at'), now, by) for g, e in pairs])
    finally:
        conn.close()
    return {'ok': True, 'marked': len(pairs)}


def confirm(ref):
    """Mark one extra record (one not counted) as a duplicate."""
    for g in groups():
        for e in g['entries']:
            if e['ref'] == ref:
                if e['counted']:
                    return {'ok': False, 'error': 'That record is the one counted: keep another or dismiss instead.'}
                return _store([(g, e)], BY_ONE)
    return {'ok': False, 'error': 'That record is not a possible duplicate any more.'}


def confirm_group(key):
    g = next((g for g in groups() if g['key'] == key), None)
    if not g:
        return {'ok': False, 'error': 'That possible duplicate is no longer there.'}
    return _store([(g, e) for e in g['entries'] if not e['counted']], BY_GROUP)


def confirm_all():
    return _store([(g, e) for g in groups() for e in g['entries'] if not e['counted']], BY_ALL)


def _delete(q, args):
    conn = db.connect()
    try:
        with conn:
            n = conn.execute(q, args).rowcount
    finally:
        conn.close()
    return {'ok': True, 'restored': n} if n else {'ok': False, 'error': 'Only a confirmed duplicate can be undone.'}


def unconfirm(ref):
    return _delete('DELETE FROM dupe_confirmed WHERE ref=?', (ref,))


def unconfirm_group(key):
    return _delete('DELETE FROM dupe_confirmed WHERE group_key=?', (key,))


def unconfirm_all():
    return _delete('DELETE FROM dupe_confirmed', ())


def answer(key, action, keep=None):
    if action not in ACTIONS:
        return {'ok': False, 'error': 'Answer Keep, Merge or Dismiss.'}
    g = next((g for g in groups() if g['key'] == key), None)
    if not g:
        return {'ok': False, 'error': 'That possible duplicate is no longer there.'}
    if action == 'keep' and keep not in [e['ref'] for e in g['entries']]:
        return {'ok': False, 'error': 'Pick which record to keep.'}
    conn = db.connect()
    try:
        with conn:
            conn.execute('INSERT OR REPLACE INTO dupe_answers (group_key, status, keep, at) VALUES (?,?,?,?)',
                         (key, action, keep if action == 'keep' else None, _now()))
    finally:
        conn.close()
    return {'ok': True}


def undo(key):
    conn = db.connect()
    try:
        with conn:
            n = conn.execute('DELETE FROM dupe_answers WHERE group_key=?', (key,)).rowcount
    finally:
        conn.close()
    return {'ok': True} if n else {'ok': False, 'error': 'Only an answered possible duplicate can be undone.'}
