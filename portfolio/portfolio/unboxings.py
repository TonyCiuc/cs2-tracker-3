"""portfolio/unboxings.py -- opening a case, capsule or terminal (slice 9c,
owner 2026-10-01).

Steam's inventory history says "Unlocked a container" (or "Unsealed") and
lists what went in (the case, and the key when one was used) and what came
out. portfolio/history.py has already matched the departing copies a read
saw and the arrival to that event (by name and time). Here:

  * each part's cost comes ONLY from real recorded data, in this order:
      1. the cost on the part's holding (typed by the user or applied from a
         proposal); an "estimated" cost is today's market price, so it does
         NOT count;
      2. the Steam Market purchase of that very copy (by asset id), or, for a
         part no read ever saw (a key bought and used between two reads), an
         unused Market purchase of that name by that account from before the
         opening, whose copy no read saw (one purchase pays for one part);
      3. the token redemption of that copy;
      4. a cost the user typed for that part (the `unboxing_part` flag).
    Never a market price.
  * Steam's wording decides whether a key was used: a part is a key when its
    name ends in "Key"; a terminal or capsule opened with no key listed needs
    none, and the note says "Steam's history lists no key".
  * The unboxed item's cost = the sum of its parts, set on its Copy by itself
    (platform step 1, 20 Oct 2026: the owner's Q4 "all of it"; portfolio/
    copy_costs.py, with Undo), kept beside a cost you have. A part with no
    recorded cost: nothing is set, never a partial sum, and the part is
    flagged with a way to type its cost (portfolio/flags.py, `unboxing_part`).
"""
import json

from core import db
from portfolio import corrections, pricing
from steam import inv_history, market_account

SOURCE = 'unboxing'
BOOK = corrections.BOOK_CURRENCY
KIND = 'container_opened'


def is_key(name):
    return (name or '').rstrip().lower().endswith('key')


def part_subject(steamid, at, idx, name, nth=1):
    """nth: which opening of that account in that minute (Steam's times are to
    the minute). The first keeps the subject it always had, so a cost already
    typed for it is still found; a second opening in the same minute gets #2."""
    base = f'unbox:{steamid}:{at}:{idx}:{name}'
    return base if nth == 1 else f'{base}#{nth}'


def _typed(conn):
    return {r['subject']: r['user_value'] for r in conn.execute(
        "SELECT subject, user_value FROM flags WHERE kind='unboxing_part' AND status='corrected'")}


def _gbp(minor, cur):
    """(pounds, None) or (None, why) for an amount in minor units."""
    if cur == BOOK:
        return round(minor / 100.0, 2), None
    r = corrections.rate(cur)
    if r is None:
        return None, f'paid in {cur}, and there is no exchange rate for it yet'
    return round(minor * r['rate'] / 100.0, 2), None


def openings(steamid=None):
    """Every opening in Steam's history, oldest first: [{steamid, at,
    description, parts: [{name, role, cost, from, subject}], missing: [{name,
    role, why}], spent, total (None unless every part has a cost and one item
    came out), output: {name, asset_id, holding_id, seen} or None, reason}]."""
    conn = db.connect()
    try:
        q = "SELECT * FROM inventory_changes WHERE change IN ('arrived','gone') AND status!='returned'"
        args = []
        if steamid:
            q += ' AND steamid=?'
            args.append(steamid)
        rows = [dict(r) for r in conn.execute(q + ' ORDER BY noticed_at, id', args)]
        costs = {r['id']: dict(r) for r in conn.execute(
            'SELECT id, buy_price, buy_currency, cost_state FROM holdings')}
        own = {(r['steamid'], r['asset_id']): dict(r) for r in conn.execute(     # platform step 1: each part's own
            'SELECT steamid, asset_id, cost, cost_currency, cost_source FROM holding_assets WHERE cost IS NOT NULL')}
        from portfolio import dupes
        skip = dupes.ids('market_purchase')        # v1.3.0: a possible duplicate is not counted
        purchases = [dict(r) for r in conn.execute(
            'SELECT id, steamid, asset_id, market_hash_name AS name, bought_ts, paid_amount, paid_currency '
            'FROM market_purchases ORDER BY bought_ts DESC, id DESC') if r['id'] not in skip]
        seen = {(r['steamid'], r['asset_id']) for r in conn.execute('SELECT steamid, asset_id FROM holding_assets')}
        from steam import tokens as stokens
        tokens = {(r['steamid'], r['asset_id']): abs(r['tokens']) - (r['refunded_tokens'] or 0) for r in conn.execute(
            'SELECT steamid, asset_id, tokens, refunded_tokens FROM token_redemptions')}
        typed = _typed(conn)
    finally:
        conn.close()
    by_asset = {(p['steamid'], p['asset_id']): p for p in purchases if p['asset_id']}
    for r in rows:
        r['ev'] = json.loads(r['evidence'] or '{}')
    mine = [r for r in rows if r['ev'].get('source') == 'inventory_history' and r['ev'].get('kind') == KIND]
    used_purchases = set()
    out = []
    events = sorted((e for e in inv_history.events(steamid) if e['kind'] == KIND),
                    key=lambda e: (e['event_ts'], e['steamid']))
    nth_in_minute = {}
    for e in events:
        sid, ts = e['steamid'], e['event_ts']
        nth = nth_in_minute[(sid, ts)] = nth_in_minute.get((sid, ts), 0) + 1
        gone = [g for g in mine if g['change'] == 'gone' and g['steamid'] == sid and g['ev'].get('at') == ts]
        parts, missing = [], []
        for idx, name in enumerate(e['items_out']):
            role = 'key' if is_key(name) else 'container'
            subject = part_subject(sid, ts, idx, name, nth)
            cost = how = why = None
            g = next((g for g in gone if g['name'] == name), None)
            if g is not None:
                gone.remove(g)
                c = own.get((sid, g['asset_id']))
                h = ({'buy_price': c['cost'], 'buy_currency': c['cost_currency'],
                      'cost_state': 'estimate' if c['cost_source'] == 'estimate' else None} if c
                     else costs.get(g['holding_id']) or {})
                if h.get('buy_price') is not None and h.get('cost_state') == 'estimate':
                    why = "only an estimate from today's price, not a recorded cost"
                elif h.get('buy_price') is not None and (h.get('buy_currency') or BOOK).upper() == BOOK:
                    cost, how = round(h['buy_price'], 2), 'its cost' if c else 'your cost on the holding'
                p = by_asset.get((sid, g['asset_id']))
                if cost is None and p:
                    cost, cur_why = _gbp(p['paid_amount'], market_account.iso_currency(p['paid_currency']))
                    how, why = ('Steam Market purchase', None) if cost is not None else (None, cur_why)
                spent = tokens.get((sid, g['asset_id']))
                if cost is None and spent and spent > 0:
                    cost, how, why = round(spent * stokens.TOKEN_VALUE_GBP, 2), 'token redemption', None
            else:
                cands = [p for p in purchases if p['steamid'] == sid and p['name'] == name and p['bought_ts'] <= ts
                         and (sid, p['asset_id']) not in seen and id(p) not in used_purchases]
                if cands:
                    p = cands[0]                                   # the latest before the opening
                    used_purchases.add(id(p))
                    cost, cur_why = _gbp(p['paid_amount'], market_account.iso_currency(p['paid_currency']))
                    how, why = ('Steam Market purchase', None) if cost is not None else (None, cur_why)
            if cost is None and subject in typed:
                cost, how = round(typed[subject], 2), 'typed by you'
            if cost is None:
                why = why or ('no Steam Market purchase or token redemption of it was read (a key bought from the '
                              "Steam store isn't in Market history)" if role == 'key' else
                              'no cost on its holding, and no Steam Market purchase or token redemption of it was read')
                missing.append({'name': name, 'role': role, 'why': why, 'subject': subject})
            else:
                parts.append({'name': name, 'role': role, 'cost': cost, 'from': how, 'subject': subject})
        arrived = next((a for a in mine if a['change'] == 'arrived' and a['steamid'] == sid
                        and a['ev'].get('at') == ts and a['name'] in e['items_in']), None)
        output = None
        if arrived:
            output = {'name': arrived['name'], 'asset_id': arrived['asset_id'], 'holding_id': arrived['holding_id'],
                      'seen': True}
        elif e['items_in']:
            output = {'name': e['items_in'][0], 'asset_id': None, 'holding_id': None, 'seen': False}
        many = len(e['items_in']) > 1
        spent = round(sum(p['cost'] for p in parts), 2)
        total = None if (missing or many or not e['items_out']) else spent
        if missing:
            names = ', '.join(dict.fromkeys(m['name'] for m in missing))
            reason = (f"{len(missing)} of {len(e['items_out'])} parts have no recorded cost ({names}), so the unboxed "
                      "item's cost is not proposed: a partial sum would understate it. Type the missing cost.")
        elif many:
            reason = 'More than one item came out, so the cost cannot be split by itself. Type the cost.'
        else:
            def say(ps):
                return ' and '.join(f"{p['name']} ({pricing.money(p['cost'], BOOK)}, {p['from']})" for p in ps)
            cont = [p for p in parts if p['role'] == 'container']
            keys = [p for p in parts if p['role'] == 'key']
            reason = f'Opened {say(cont)}' + (f' with {say(keys)}.' if keys else "; Steam's history lists no key.")
        out.append({'steamid': sid, 'at': ts, 'description': e['description'], 'parts': parts,
                    'missing': [{k: m[k] for k in ('name', 'role', 'why')} for m in missing],
                    'missing_subjects': [m['subject'] for m in missing], 'spent': spent, 'total': total,
                    'output': output, 'reason': reason})
    return out


def _found():
    found = [o for o in openings() if o['output'] and o['output']['seen']]
    costs = {(o['steamid'], o['output']['asset_id']): (round(o['total'] * 100), BOOK)
             for o in found if o['total'] is not None}
    notes = {(o['steamid'], o['output']['asset_id']): o['reason'] for o in found}
    return found, costs, notes


def propose():
    """The unboxed item's cost on its Copy (platform step 1, per copy:
    portfolio/copy_costs.py) when every part of its opening has a recorded
    cost: set by itself on a Copy with no cost or an estimate, kept beside a
    cost you have. Never a partial sum. -> counts"""
    _, costs, notes = _found()
    return corrections.from_costs(SOURCE, costs, note=lambda keys: notes.get(keys[0]))


TABS = ('cases', 'terminals', 'souvenirs', 'other')


def view(source='skinport', steamid=None, tab='cases', kind=None):
    """One Unboxings tab (v1.1): the openings whose container is of that tab's
    kind (Cases & Capsules can be narrowed to `kind` case or capsule), newest
    first, each with its cost, value now and after the chosen marketplace's
    fees (the Portfolio's own numbers), P/L, and the six ribbons
    (portfolio/ribbons.py). An unknown cost is listed and counted.

      cost   this opening's recorded case + key total; else, for the only
             copy of the unboxed item, the holding's cost (typed or applied,
             not an estimate); else None ('unknown')
    """
    from portfolio import containers, ribbons
    if tab not in TABS:
        raise ValueError('Unknown tab.')
    if kind and kind not in containers.TABS[tab]:
        raise ValueError('Unknown filter for this tab.')
    d, by_id = ribbons.priced(source, steamid)
    conn = db.connect()
    try:
        fids = {r['subject']: r['id'] for r in conn.execute(
            "SELECT id, subject FROM flags WHERE kind='unboxing_part' AND status='open'")}
    finally:
        conn.close()
    every, counts = [], {t: 0 for t in TABS}
    for o in reversed(openings(steamid)):
        container = next((p['name'] for p in o['parts'] + o['missing'] if p['role'] == 'container'), '')
        o['container'] = container
        o['container_kind'] = containers.classify(container)
        counts[containers.tab_of(o['container_kind'])] += 1
        every.append(o)
    rows = []
    for o in every:
        if containers.tab_of(o['container_kind']) != tab or (kind and o['container_kind'] != kind):
            continue
        o['missing'] = [{**m, 'flag_id': fids.get(s)} for m, s in zip(o['missing'], o['missing_subjects'])]
        h = by_id.get((o['output'] or {}).get('holding_id'))
        own = (h and h['quantity'] == 1 and h['buy_price'] is not None and h.get('cost_state') != 'estimate'
               and (h.get('buy_currency') or BOOK).upper() == BOOK)
        if o['total'] is not None:
            cost, basis = o['total'], 'recorded'
        elif own:
            cost, basis = _r2(h['buy_price']), 'holding'
        else:
            cost, basis = None, 'unknown'
        rows.append(ribbons.value_row({**o, 'cost_basis': basis}, h, cost, d))
    from portfolio import corrections as corr
    mine = {(r['output'] or {}).get('holding_id') for r in rows} - {None}
    props = {s: [c for c in corr.listing(SOURCE, s) if c['holding_id'] in mine] for s in ('pending', 'applied', 'withdrawn')}
    return {'tab': tab, 'kind': kind, 'tabs': counts, 'rows': rows,
            'ribbons': ribbons.ribbons(rows, spent=_r2(sum(o['spent'] for o in rows))),
            'parts_unknown': sum(len(o['missing']) for o in rows), 'currency': d['hero']['currency'],
            'source': source, 'source_label': d['hero']['source_label'], 'market': ribbons.market(d),
            'fx': d['hero']['fx'], 'notes': d['hero']['notes'], 'sources': d['sources'],
            'proposals': props}


def _r2(v):
    from portfolio import ribbons
    return ribbons.r2(v)
