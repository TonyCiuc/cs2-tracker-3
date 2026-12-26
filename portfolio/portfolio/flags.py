"""portfolio/flags.py -- data that may be wrong is flagged, never dropped.

the owner's rule (2026-10-01): "All data should be used, no matter if it's false
or negative; each kind has its own logic, rules and established protocols.
If some data can be false, it can be flagged, reported and changed."

So a figure that looks wrong stays IN USE (valued, summed, listed) and gets a
flag with a plain-English reason. The user can type a fix (a price or a
cost) or dismiss the flag; both can be undone. One `flags` row per (kind,
subject), migration 11:

  kind             what is flagged                          fix
  price            a marketplace price that looks wrong:    type the right price
                   zero or less, or 10x / a tenth of the    (used instead of that read
                   same marketplace's other figures (3x /    while it is the latest)
                   a third when a median is from 1-2 sales)
  zero_cost        a holding costed at £0 (its P/L is the   type the cost
                   whole value, and there is no return %)
  partial_cost     some copies bought on the Steam Market,  type the cost
                   others not, so no cost was proposed
  tradeup_no_cost  a trade-up output whose inputs are not   type the output's cost
                   all costed (portfolio/tradeups.py)
  unboxing_part    a case, key or terminal opened with no   type that part's cost (used
                   recorded cost (portfolio/unboxings.py)    for the proposal only)
  orphan_sale      a Steam Market sale after the first      dismiss
                   inventory read that no copy matched
  unmatched_event  Steam's inventory history says items     dismiss
                   left that no inventory read saw leave     (cleared once an opening's
                                                             parts are all costed)
  fee              a marketplace lists a reduced fee for a  dismiss
                   held item that the app can't apply (DMarket:
                   the price range's units aren't documented),
                   so the default fee is used
  fx_stale         an exchange rate older than 4 days is    dismiss (Update prices
                   converting a marketplace's values         asks for a newer one)

scan() works the flags out again from local data (nothing is sent): new
ones open, open ones whose data is fine now are 'cleared'; a dismissed or
corrected flag is never re-opened by itself.
"""
import json
import threading
import time

from core import clock, db, scheduler

RATIO = 10
# Slice 9c (owner): a sale median from only 1-2 sales is "thin": flagged at 3x
# (or a third) instead of 10x. Only sale medians carry a sale count (Skinport's
# `volume`); a lowest ask (DMarket, Waxpeer, Skinport's fallback) has none, so
# whether it is thin can't be told and the 10x rule stays.
THIN_RATIO = 3
THIN_SALES = 2
KINDS = {
    'price': {'title': 'Prices that look wrong', 'fix': 'price'},
    'zero_cost': {'title': 'Costs of £0', 'fix': 'cost'},
    'partial_cost': {'title': 'Some copies have no known cost', 'fix': 'cost'},
    'tradeup_no_cost': {'title': 'Trade-ups without a full cost', 'fix': 'cost'},
    'orphan_sale': {'title': 'Sales with no matching holding', 'fix': None},
    'unmatched_event': {'title': "Steam's history that no read saw", 'fix': None},
    'unboxing_part': {'title': 'Unboxings with a part not costed', 'fix': 'part'},
    'average_cost': {'title': 'New copies whose average cost needs the others', 'fix': 'cost'},
    'fee': {'title': 'Fees that may be wrong', 'fix': None},
    'fx_stale': {'title': 'Old exchange rates', 'fix': None},
    'venue_unmatched': {'title': 'Marketplace trades that match no copy', 'fix': None},
    'venue_inferred': {'title': 'Marketplace trades read by inference', 'fix': None},
    'item_id_contradicted': {'title': 'Marketplace item IDs that Steam contradicts', 'fix': None},
    'copy_twice': {'title': 'Copies that may be counted twice', 'fix': None},     # portfolio/copy_guard.py
}
ORDER = tuple(KINDS)


def _now():
    return int(clock.now())


def _money(v, cur='GBP'):
    from portfolio import pricing
    return pricing.money(v, cur)


def _when(ts):
    import time
    return time.strftime('%d %b %Y', time.localtime(ts)) if ts else '?'


# ── detection (pure reads of local data) ─────────────────────────────────

def _held(conn):
    return [dict(r) for r in conn.execute('SELECT * FROM holdings WHERE quantity>0')]


def _prices(conn):
    from portfolio import pricing
    from marketplaces import markets
    names = sorted({h['market_hash_name'] for h in _held(conn)})
    out = []
    for src in markets.shown(pricing.price_sources()):     # an unticked marketplace raises no flags
        vals = pricing.value_of(names, src['id'], corrected=False)
        for n in names:
            v = vals.get(n)
            if not v:
                continue
            reason = None
            if v['price'] <= 0:
                reason = f"Price looks wrong: {v['basis']} is {_money(v['price'], v['currency'])}."
            else:
                ref = _reference(pricing, n, src, v)
                if ref:
                    r = v['price'] / ref['price']
                    thin = _thin(pricing, n, src, v, ref)
                    ratio = THIN_RATIO if thin else RATIO
                    if r >= ratio:
                        how = f'{r:.0f}× the'
                    elif r <= 1 / ratio:
                        how = f'1/{1 / r:.0f} of the'
                    else:
                        how = None
                    if how:
                        why = ''
                        if thin and not (r >= RATIO or r <= 1 / RATIO):
                            sales = f"{thin['volume']} sale{'' if thin['volume'] == 1 else 's'}"
                            why = (f" ({'that median is' if thin is ref else 'it is'} from only {sales}, so "
                                   f'{THIN_RATIO}× is flagged rather than {RATIO}×)')
                        reason = (f"Price looks wrong: {v['basis']} {_money(v['price'], v['currency'])} is {how} "
                                  f"{ref['basis']} {_money(ref['price'], ref['currency'])}{why}.")
            if reason:
                out.append({'kind': 'price', 'subject': f"{src['id']}|{n}|{v['ts']}", 'name': n, 'reason': reason,
                            'detail': {'source': src['id'], 'ts': v['ts'], 'price': v['price'],
                                       'currency': v['currency'], 'basis': v['basis']}})
    return out


def _thin(pricing, name, src, chosen, ref):
    """The compared median with only 1-2 sales (the reference first), or None."""
    if ref['kind'] == 'sale_agg' and ref.get('volume') and ref['volume'] <= THIN_SALES:
        return ref
    if chosen.get('kind') == 'sale_agg':
        p = next((p for p in pricing.points(name, src['id'])
                  if (p['kind'], p['window']) == (chosen['kind'], chosen['window'])), None)
        if p and p['volume'] and p['volume'] <= THIN_SALES:
            return {**chosen, 'volume': p['volume']}
    return None


def _reference(pricing, name, src, chosen):
    """The same marketplace's other figure to compare with: the 30-day sale
    median, then 90-day, then 7-day, then the lowest ask."""
    latest = {(p['kind'], p['window']): p for p in pricing.points(name, src['id'])}
    labels = {(k, w): b.format(title=src['title']) for k, w, b in pricing.LADDER}
    for key in (('sale_agg', '30d'), ('sale_agg', '90d'), ('sale_agg', '7d'), ('ask', None)):
        if key == (chosen['kind'], chosen['window']):
            continue
        p = latest.get(key)
        if p and p['price'] > 0 and (key[0] != 'sale_agg' or p['volume']):
            return {**p, 'basis': labels[key]}
    return None


def _zero_costs(conn):
    return [{'kind': 'zero_cost', 'subject': f"holding:{h['id']}", 'steamid': h['steamid'], 'holding_id': h['id'],
             'name': h['market_hash_name'],
             'reason': 'Cost is £0: its P/L is its whole value, and it has no return %. Right if it was free '
                       '(a drop); otherwise type what it cost.', 'detail': {}}
            for h in _held(conn) if h['buy_price'] is not None and h['buy_price'] == 0]


def _tradeups(conn):
    from portfolio import tradeups
    costless = {h['id'] for h in _held(conn) if h['buy_price'] is None}
    return [{'kind': 'tradeup_no_cost', 'subject': f"tradeup:{t['steamid']}:{t['asset_id']}", 'steamid': t['steamid'],
             'holding_id': t['holding_id'], 'name': t['name'], 'reason': t['reason'],
             'detail': {'at': t['at'], 'missing': t['missing'], 'inputs': t['inputs']}}
            for t in tradeups.outputs() if t['total'] is None and t['holding_id'] in costless]


def _unboxings(conn):
    from portfolio import unboxings
    costless = {h['id'] for h in _held(conn) if h['buy_price'] is None or h['cost_state'] == 'estimate'}
    out = []
    for o in unboxings.openings():
        hid = (o['output'] or {}).get('holding_id')
        if hid and hid not in costless:
            continue                      # the unboxed item already has a cost: nothing to ask
        got = (o['output'] or {}).get('name') or 'nothing Steam named'
        for m, subject in zip(o['missing'], o['missing_subjects']):
            others = [x['name'] for x in o['parts'] + o['missing'] if x['name'] != m['name']]
            what = f"used to open {', '.join(others)}" if (m['role'] == 'key' and others) else 'opened'
            reason = (f"{m['name']} {what} on {_when(o['at'])} (it gave {got}) has no recorded cost: {m['why']}. "
                      f"Type what it cost and the unboxed item's cost will be proposed.")
            out.append({'kind': 'unboxing_part', 'subject': subject, 'steamid': o['steamid'], 'name': m['name'],
                        'reason': reason, 'detail': {'at': o['at'], 'role': m['role'], 'output': got,
                                                     'parts': o['parts']}})
    return out


def _read_windows(conn):
    """{steamid: (first complete read, latest complete read)}: only what
    happened between them can be matched against inventory reads."""
    from portfolio import holdings
    out = {}
    for r in conn.execute('SELECT steamid, MIN(first_seen_at) AS first FROM holding_assets WHERE origin IS NULL '
                          'GROUP BY steamid'):
        last = db.get_setting(holdings.COMPLETE_KEY % r['steamid'])
        if last and r['first']:
            out[r['steamid']] = (r['first'], int(last))
    return out


def _orphan_sales(conn, windows):
    from steam import market_account
    claimed = set()
    for r in conn.execute("SELECT evidence FROM inventory_changes WHERE change='gone' AND cls='sold' "
                          "AND status!='returned'"):
        claimed.add(json.loads(r['evidence'] or '{}').get('purchaseid'))
    out = []
    for s in conn.execute('SELECT * FROM market_sales ORDER BY sold_ts'):
        w = windows.get(s['steamid'])
        if not w or not (w[0] < s['sold_ts'] <= w[1]) or s['purchaseid'] in claimed:
            continue
        cur = market_account.iso_currency(s['received_currency'])
        paid = _money(s['received_amount'] / 100.0, cur)
        out.append({'kind': 'orphan_sale', 'subject': f"sale:{s['steamid']}:{s['purchaseid']}", 'steamid': s['steamid'],
                    'name': s['market_hash_name'],
                    'reason': (f"Sale with no matching holding: Steam paid you {paid} on {_when(s['sold_ts'])} for "
                               f"{s['market_hash_name']}, but no inventory read saw a copy of it leave (bought and "
                               'sold between two reads, or never in a read).'),
                    'detail': {'purchaseid': s['purchaseid'], 'at': s['sold_ts'],
                               'payout': round(s['received_amount'] / 100.0, 2), 'currency': cur}})
    return out


def _unmatched_events(conn, windows):
    from steam import inv_history
    used = {}
    for r in conn.execute("SELECT steamid, name, evidence FROM inventory_changes WHERE change='gone' "
                          "AND status!='returned'"):
        ev = json.loads(r['evidence'] or '{}')
        if ev.get('source') == 'inventory_history':
            k = (r['steamid'], ev.get('at'), ev.get('kind'), r['name'])
            used[k] = used.get(k, 0) + 1
    # Slice 12b: an opening whose every part has a recorded cost (Unboxings)
    # is explained; its flag clears like any other, and comes back if a
    # typed part cost is undone.
    from portfolio import unboxings
    costed = {(o['steamid'], o['at']) for o in unboxings.openings() if o['parts'] and not o['missing']}
    out = []
    nth_in_minute = {}
    for e in inv_history.events():
        # Steam's times are to the minute: a second event of the same kind in
        # the same minute gets #2 (the first keeps the subject it always had).
        base = f"event:{e['steamid']}:{e['event_ts']}:{e['kind']}"
        nth = nth_in_minute[base] = nth_in_minute.get(base, 0) + 1
        subject = base if nth == 1 else f'{base}#{nth}'
        w = windows.get(e['steamid'])
        if not w or not e['items_out'] or not (w[0] < e['event_ts'] <= w[1]):
            continue
        if e['kind'] == unboxings.KIND and (e['steamid'], e['event_ts']) in costed:
            continue
        left = []
        for n in e['items_out']:
            k = (e['steamid'], e['event_ts'], e['kind'], n)
            if used.get(k):
                used[k] -= 1
            else:
                left.append(n)
        if not left:
            continue
        names = ', '.join(f'{left.count(n)}× {n}' if left.count(n) > 1 else n for n in dict.fromkeys(left))
        it, they = ('it', 'it') if len(left) == 1 else ('them', 'they')
        out.append({'kind': 'unmatched_event', 'subject': subject,
                    'steamid': e['steamid'], 'name': names,
                    'reason': (f"Steam’s history says “{e['description']}” for {names}, but no inventory read saw "
                               f'{it} leave ({they} may have arrived and left between two reads).'),
                    'detail': {'at': e['event_ts'], 'kind': e['kind'], 'items': left}})
    return out


def _fees(conn):
    """A reduced fee a marketplace lists for a held item, which the app does
    not apply (the default is used): flagged with both figures."""
    from portfolio import pricing
    from marketplaces import markets, registry
    names = {h['market_hash_name'] for h in _held(conn)}
    now = _now()
    out = []
    for src in markets.shown(pricing.price_sources()):
        f = pricing.fees_for(src['id'])
        if not f or f.get('default_pct') is None:
            continue
        title = (registry.get(src['id']) or {}).get('title', src['id'])
        for x in f.get('reduced') or []:
            if x.get('title') not in names or x.get('pct') is None or (x.get('expires_at') or 0) <= now:
                continue
            out.append({'kind': 'fee', 'subject': f"{src['id']}|{x['title']}|{x.get('expires_at')}", 'name': x['title'],
                        'reason': (f"{title} lists a reduced fee of {x['pct']:g}% for this item until "
                                   f"{_when(x.get('expires_at'))}, for prices from {x.get('min_price')} to "
                                   f"{x.get('max_price')}, but its docs don't give the units of that range, so the "
                                   f"default fee ({f['default_pct']:g}%) is used: after fees may be understated."),
                        'detail': {'source': src['id'], 'pct': x['pct'], 'default_pct': f['default_pct'],
                                   'min_price': x.get('min_price'), 'max_price': x.get('max_price'),
                                   'expires_at': x.get('expires_at')}})
    return out


def _stale_rates(conn):
    """An old exchange rate converting a marketplace's prices."""
    from core import fx
    from portfolio import pricing
    home = pricing.currency()
    out = []
    curs = {r[0] for r in conn.execute('SELECT DISTINCT p.currency FROM price_points p JOIN holdings h '
                                       'ON h.market_hash_name=p.market_hash_name WHERE h.quantity>0') if r[0]}
    for cur in sorted(curs - {home}):
        r = fx.rate(cur, home)
        if r and r['stale']:
            out.append({'kind': 'fx_stale', 'subject': f"fx:{cur}:{home}:{r['date']}",
                        'reason': r['stale_reason'] + ' Values converted with it are still shown, with its date.',
                        'detail': {'base': cur, 'to': home, 'rate': r['rate'], 'date': r['date']}})
    return out


def _detect(conn):
    windows = _read_windows(conn)
    # platform step 1: costs are per copy, so "some copies have no known cost" and "the new average needs the
    # others" no longer stop anything (each Copy has its own cost, or "No cost yet"): not detected any more
    return (_prices(conn) + _zero_costs(conn) + _tradeups(conn) + _unboxings(conn)
            + _orphan_sales(conn, windows) + _unmatched_events(conn, windows) + _fees(conn) + _stale_rates(conn)
            + _venue_trades(conn) + _item_id_trust(conn) + _copies_twice(conn))


def _copies_twice(conn):
    from portfolio import copy_guard
    return copy_guard.check(conn)


def _item_id_trust(conn):
    """v1.3.2 (portfolio/link_trust.py): a purchase whose asset id Steam's
    trade history says became a DIFFERENT copy than the one it is matched to.
    Its marketplace's item ID is no longer verified."""
    from marketplaces import registry
    out = []
    for r in conn.execute("SELECT key, value FROM app_settings WHERE key LIKE 'venues.%.item_id'"):
        try:
            st = json.loads(r['value'] or '{}') or {}
        except ValueError:
            continue
        c = st.get('contradiction')
        if st.get('state') != 'contradicted' or not c:
            continue
        mid = r['key'].split('.')[1]
        out.append({'kind': 'item_id_contradicted', 'subject': f"item_id:{mid}:{c.get('trade_id')}",
                    'name': c.get('name'),
                    'reason': f"{registry.title(mid)} purchase ({c.get('name') or 'unnamed'}, item id "
                              f"{c.get('asset_id')}) is matched to copy {c.get('copy')}, but Steam's trade history "
                              f"says that id arrived as copy {c.get('lineage_copy')} (trade {c.get('steam_trade')}). "
                              f"{registry.title(mid)}'s item ID is no longer verified: its item-ID links wait for "
                              'your tap one by one. Nothing was changed.',
                    'detail': {'source': mid, **c}})
    return out


def _venue_trades(conn):
    """v1.2 step 6 (portfolio/venues.py): a bought or sold row that matches no
    copy by asset id, or can't be read; and one that rests on an inference."""
    from marketplaces import registry
    out = []
    for r in conn.execute("SELECT * FROM venue_trades WHERE kind IN ('buy','sell') ORDER BY at, id"):
        title = registry.title(r['source'])
        what = 'Bought' if r['kind'] == 'buy' else 'Sold'
        money = _money(r['price'], r['currency']) if r['price'] is not None else 'no price'
        subject = f"venue:{r['source']}:{r['kind']}:{r['raw_id']}:{r['asset_id']}"
        detail = {'source': r['source'], 'kind': r['kind'], 'asset_id': r['asset_id'], 'at': r['at'],
                  'price': r['price'], 'currency': r['currency']}
        if not r['matched']:
            why = r['problem'] or ('no held copy has that asset id' if r['kind'] == 'buy'
                                   else 'no copy with that asset id was seen leaving')
            out.append({'kind': 'venue_unmatched', 'subject': subject, 'steamid': r['steamid'], 'name': r['name'],
                        'reason': f"{what} on {title} ({r['name'] or 'unnamed'}, {money}, {_when(r['at'])}) matches "
                                  f'no copy: {why}. It is kept and listed in Settings -> Marketplaces.',
                        'detail': detail})
        if r['inferred']:
            out.append({'kind': 'venue_inferred', 'subject': subject, 'steamid': r['steamid'], 'name': r['name'],
                        'reason': f"{what} on {title} ({r['name'] or 'unnamed'}, {money}): {r['inferred']}",
                        'detail': detail})
    return out


def counts():
    conn = db.connect()
    try:
        got = {r['status']: r['n'] for r in conn.execute(
            "SELECT status, COUNT(*) AS n FROM flags WHERE status!='cleared' GROUP BY status")}
    finally:
        conn.close()
    return {'open': got.get('open', 0), 'dismissed': got.get('dismissed', 0), 'corrected': got.get('corrected', 0)}


def _unique(found):
    """flags is UNIQUE (kind, subject), and one duplicate INSERT fails the whole
    scan on every page that runs it. A repeat identical to the first is the
    same flag found twice: kept once. A repeat that differs is a different
    thing that happened to share a subject: kept under #2, #3."""
    out, contents_seen, nth = [], {}, {}
    taken = {(f['kind'], f['subject']) for f in found}
    for f in found:
        k = (f['kind'], f['subject'])
        contents = (f.get('steamid'), f.get('holding_id'), f.get('name'), f['reason'],
                    json.dumps(f.get('detail') or {}, sort_keys=True))
        if k not in contents_seen:
            contents_seen[k] = {contents}
            out.append(f)
            continue
        if contents in contents_seen[k]:
            continue
        contents_seen[k].add(contents)
        while True:                       # never land on a subject a detector already used
            nth[k] = nth.get(k, 1) + 1
            sub = f"{f['subject']}#{nth[k]}"
            if (f['kind'], sub) not in taken:
                break
        taken.add((f['kind'], sub))
        out.append({**f, 'subject': sub})
    return out


# a page reading flags older than this starts a scan in the background: 30 s
# made a 9 s scan (the live data, 26 Oct 2026) run about every half minute
# while you browse, slowing every page; prices are read every few minutes and
# flags.warm rescans every WARM_EVERY_S anyway (a change you make: at once)
SCAN_EVERY_S = 300
WARM_EVERY_S = 300
_scan_lock = threading.RLock()
_scanned_at = [0.0]
_changes = [0]


def scanned(max_age=SCAN_EVERY_S):
    """For page reads. After a start or a change made through the app
    (stale()), the next read scans before answering, so the change shows.
    Otherwise a page reads the stored flags at once and, when they are older
    than max_age, they are scanned again in the background: a scan re-checks
    every holding and price, 15 s on the live Home (25 Oct 2026), and every
    page after half a minute away used to wait for it (core/warm, the same
    rule for answers)."""
    at = _scanned_at[0]
    if at and time.time() - at < max_age:
        return
    if not at:
        with _scan_lock:
            if not _scanned_at[0]:
                scan()
        return
    scan_soon()


def scan_soon():
    """A scan on its own thread, unless one is running. -> started"""
    if not _scan_lock.acquire(blocking=False):
        return False
    _scan_lock.release()

    def run():
        if not _scan_lock.acquire(blocking=False):
            return
        try:
            scan()
        except Exception as e:           # the stored flags stay; the next read tries again
            print(f'[FLAGS] scan failed: {type(e).__name__}: {e}', flush=True)
        finally:
            _scan_lock.release()
    threading.Thread(target=run, daemon=True, name='flags.scan').start()
    return True


def warm_up(rescan=True):
    """The app just started (the merged app's warm-up, app/pf_bridge.py): the
    flags stored before the restart are read as they are while this scans
    them again. The first page after a start waited for the whole scan
    (26 Oct 2026: about 13 s on the Pi with the rest). rescan=False (20 Nov
    2026): only that, so the Portfolio can be worked out before the scan."""
    with _scan_lock:
        if not _scanned_at[0]:
            _scanned_at[0] = 1.0               # an old scan: pages read the stored flags, not wait
        if rescan:
            scan()


def stale():
    """Something changed: the next page read scans again."""
    _changes[0] += 1
    _scanned_at[0] = 0.0


def scan():
    """Work every flag out again. Local data only. One thread at a time."""
    with _scan_lock:
        seen = _changes[0]
        out = _scan()
        # a change made while it ran: the next read scans again
        _scanned_at[0] = time.time() if _changes[0] == seen else 0.0
        return out


def _scan():
    now = _now()
    conn = db.connect()
    try:
        found = _unique(_detect(conn))
        with conn:
            have = {(r['kind'], r['subject']): dict(r) for r in conn.execute('SELECT * FROM flags')}
            seen = set()
            for f in found:
                k = (f['kind'], f['subject'])
                seen.add(k)
                row = have.get(k)
                vals = (f.get('steamid'), f.get('holding_id'), f.get('name'), f['reason'],
                        json.dumps(f.get('detail') or {}))
                if row is None:
                    conn.execute('INSERT INTO flags (kind, subject, steamid, holding_id, name, reason, detail, status, '
                                 "created_at, updated_at) VALUES (?,?,?,?,?,?,?,'open',?,?)", (*k, *vals, now, now))
                    have[k] = {'status': 'open', 'id': None}     # never INSERTed twice in one scan
                elif row['status'] in ('open', 'cleared'):
                    detail = {**json.loads(row['detail'] or '{}'), **(f.get('detail') or {})}
                    conn.execute("UPDATE flags SET steamid=?, holding_id=?, name=?, reason=?, detail=?, status='open', "
                                 'updated_at=?, resolved_at=NULL WHERE id=?',
                                 (*vals[:4], json.dumps(detail), now, row['id']))
            for k, row in have.items():
                if row['status'] == 'open' and k not in seen:
                    conn.execute("UPDATE flags SET status='cleared', updated_at=?, resolved_at=? WHERE id=?",
                                 (now, now, row['id']))
    finally:
        conn.close()


# ── the view and the answers ─────────────────────────────────────────────

def _row(r):
    d = dict(r)
    d['detail'] = json.loads(d['detail'] or '{}')
    d['title'] = KINDS.get(d['kind'], {}).get('title', d['kind'])
    d['fix'] = KINDS.get(d['kind'], {}).get('fix')
    return d


def view():
    """Every flag that is not cleared, open first, with counts. Scans first
    (at most every SCAN_EVERY_S)."""
    scanned()
    conn = db.connect()
    try:
        rows = [_row(r) for r in conn.execute("SELECT * FROM flags WHERE status!='cleared' ORDER BY "
                                              "CASE status WHEN 'open' THEN 0 ELSE 1 END, kind, updated_at DESC, id")]
        at = {k: _batch(conn, k) for k in ORDER}
    finally:
        conn.close()
    counts = {'open': 0, 'dismissed': 0, 'corrected': 0}
    by_kind = {k: 0 for k in ORDER}
    in_batch = {k: 0 for k in ORDER}
    for r in rows:
        counts[r['status']] = counts.get(r['status'], 0) + 1
        if r['status'] == 'open':
            by_kind[r['kind']] = by_kind.get(r['kind'], 0) + 1
        # dismissed by a Dismiss all: one line with Undo all, not a row each
        r['batch'] = r['status'] == 'dismissed' and at.get(r['kind']) is not None and r['resolved_at'] == at[r['kind']]
        if r['batch']:
            in_batch[r['kind']] += 1
    kinds = [{'kind': k, 'title': KINDS[k]['title'], 'open': by_kind.get(k, 0)} for k in ORDER]
    batches = [{'kind': k, 'title': KINDS[k]['title'], 'n': in_batch[k], 'at': at[k]} for k in ORDER if in_batch[k]]
    return {'counts': counts, 'kinds': kinds, 'flags': rows, 'batches': batches}


def _get(conn, fid):
    r = conn.execute('SELECT * FROM flags WHERE id=?', (fid,)).fetchone()
    return _row(r) if r else None


def _value(v):
    if v in (None, ''):
        return None, 'Type a value.'
    try:
        x = round(float(v), 2)
    except (TypeError, ValueError):
        return None, 'The value must be a number.'
    if x != x or x < 0:
        return None, 'The value cannot be negative.'
    return x, None


def dismiss(fid):
    conn = db.connect()
    try:
        with conn:
            n = conn.execute("UPDATE flags SET status='dismissed', updated_at=?, resolved_at=? WHERE id=? "
                             "AND status='open'", (_now(), _now(), fid)).rowcount
    finally:
        conn.close()
    return {'ok': True} if n else {'ok': False, 'error': 'Only an open flag can be dismissed.'}


# 1 Nov 2026 (owner: 872 checks open, 742 of them unboxings with a part not costed,
# each dismissed one by one): "Dismiss all" for one kind, and "Undo all" for that
# batch. The batch is the kind's flags dismissed at the stamp saved under ALL_KEY.
ALL_KEY = 'flags.dismissed_all.'


def dismiss_all(kind):
    """Every open flag of one kind dismissed at once. -> {ok, dismissed}"""
    if kind not in KINDS:
        return {'ok': False, 'error': 'That kind of check is not known.'}
    now = _now()
    conn = db.connect()
    try:
        with conn:
            n = conn.execute("UPDATE flags SET status='dismissed', updated_at=?, resolved_at=? WHERE kind=? "
                             "AND status='open'", (now, now, kind)).rowcount
            if n:
                conn.execute('INSERT INTO app_settings (key, value, updated_at) VALUES (?,?,?) ON CONFLICT(key) '
                             'DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at',
                             (ALL_KEY + kind, str(now), now))
    finally:
        conn.close()
    return {'ok': True, 'dismissed': n} if n else {'ok': False, 'error': 'Nothing of that kind is open.'}


def _batch(conn, kind):
    """When the kind's last Dismiss all was, or None."""
    r = conn.execute('SELECT value FROM app_settings WHERE key=?', (ALL_KEY + kind,)).fetchone()
    return int(r['value']) if r and (r['value'] or '').isdigit() else None


def undo_all(kind):
    """The kind's last Dismiss all, open again (flags dismissed one by one stay). -> {ok, opened}"""
    if kind not in KINDS:
        return {'ok': False, 'error': 'That kind of check is not known.'}
    now = _now()
    conn = db.connect()
    try:
        at = _batch(conn, kind)
        with conn:
            n = conn.execute("UPDATE flags SET status='open', updated_at=?, resolved_at=NULL WHERE kind=? "
                             "AND status='dismissed' AND resolved_at=?", (now, kind, at)).rowcount if at else 0
            conn.execute('DELETE FROM app_settings WHERE key=?', (ALL_KEY + kind,))
    finally:
        conn.close()
    return {'ok': True, 'opened': n} if n else {'ok': False, 'error': 'Nothing of that kind was dismissed all at once.'}


def correct(fid, value):
    """Type the right figure: a price (used instead of the flagged read) or
    a cost (written to the holding; Undo puts the old one back)."""
    x, err = _value(value)
    if err:
        return {'ok': False, 'error': err}
    conn = db.connect()
    try:
        f = _get(conn, fid)
        if not f or f['status'] != 'open':
            return {'ok': False, 'error': 'Only an open flag can be corrected.'}
        if not f['fix']:
            return {'ok': False, 'error': 'This flag has nothing to type: dismiss it once you have looked.'}
        now = _now()
        with conn:
            prev = None
            if f['fix'] == 'cost':
                h = conn.execute('SELECT buy_price, buy_currency, cost_state FROM holdings WHERE id=?',
                                 (f['holding_id'],)).fetchone()
                if not h:
                    return {'ok': False, 'error': 'That holding was not found.'}
                prev = h['buy_price']
                from portfolio import copy_costs      # platform step 1: on every counted Copy
                r = copy_costs.set_holding(conn, f['holding_id'], x, 'GBP', 'typed', confirm=True,
                                           why=f"typed for a flag ({f['kind']})", now=now)
                detail = {**f['detail'], 'previous_currency': h['buy_currency'], 'previous_state': h['cost_state'],
                          'cost_batch': r['batch']}
                conn.execute('UPDATE flags SET detail=? WHERE id=?', (json.dumps(detail), fid))
            conn.execute("UPDATE flags SET status='corrected', user_value=?, previous_value=?, updated_at=?, "
                         'resolved_at=? WHERE id=?', (x, prev, now, now, fid))
    finally:
        conn.close()
    _after(f)
    return {'ok': True}


def _after(f):
    """A typed (or undone) unboxing part changes what is proposed."""
    if f['kind'] == 'unboxing_part':
        from portfolio import unboxings
        unboxings.propose()


def undo(fid):
    """Dismissed or corrected -> open again (a typed cost is put back)."""
    conn = db.connect()
    try:
        f = _get(conn, fid)
        if not f or f['status'] not in ('dismissed', 'corrected'):
            return {'ok': False, 'error': 'Only a dismissed or corrected flag can be undone.'}
        now = _now()
        with conn:
            if f['status'] == 'corrected' and f['fix'] == 'cost':
                d = f['detail']
                from portfolio import copy_costs
                if d.get('cost_batch'):               # platform step 1: each Copy back
                    copy_costs.undo(conn, d['cost_batch'], now)
                elif f['previous_value'] is None:
                    copy_costs.clear_holding(conn, f['holding_id'], why='flag undone', now=now)
                else:
                    copy_costs.set_holding(conn, f['holding_id'], f['previous_value'], d.get('previous_currency'),
                                           'estimate' if d.get('previous_state') == 'estimate' else 'typed',
                                           confirm=True, why='flag undone', now=now)
            conn.execute("UPDATE flags SET status='open', user_value=NULL, previous_value=NULL, updated_at=?, "
                         'resolved_at=NULL WHERE id=?', (now, fid))
    finally:
        conn.close()
    _after(f)
    return {'ok': True}


def price_fixes(source):
    """{name: {id, value, price, ts}}: the prices the user corrected for this
    marketplace (pricing.value_of uses them while that read is the latest)."""
    conn = db.connect()
    try:
        rows = conn.execute("SELECT id, name, user_value, detail FROM flags WHERE kind='price' AND "
                            "status='corrected'").fetchall()
    finally:
        conn.close()
    out = {}
    for r in rows:
        d = json.loads(r['detail'] or '{}')
        if d.get('source') == source:
            out[r['name']] = {'id': r['id'], 'value': r['user_value'], 'price': d.get('price'), 'ts': d.get('ts')}
    return out


def open_for(source):
    """The open flags a Portfolio row shows: {'holding': {id: [flag]},
    'name': {name: [flag]}} (prices by this marketplace only)."""
    conn = db.connect()
    try:
        rows = [_row(r) for r in conn.execute("SELECT * FROM flags WHERE status='open' ORDER BY id")]
    finally:
        conn.close()
    out = {'holding': {}, 'name': {}}
    for f in rows:
        brief = {'id': f['id'], 'kind': f['kind'], 'reason': f['reason']}
        if f['kind'] in ('price', 'fee'):
            if f['detail'].get('source') == source:
                out['name'].setdefault(f['name'], []).append(brief)
        elif f['holding_id']:
            out['holding'].setdefault(f['holding_id'], []).append(brief)
    return out


# kept warm: a first page after a while away reads flags at most 5 minutes old
scheduler.register('flags.warm', WARM_EVERY_S, scan_soon)
