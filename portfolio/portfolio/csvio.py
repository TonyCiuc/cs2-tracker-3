"""portfolio/csvio.py -- CSV export and the CSV import of costs.

EXPORT (export(kind)): holdings (costs, values, after fees, P/L, flags, by
the chosen marketplace: the Portfolio's own numbers, portfolio/dashboard.py),
price history (one row per item and day, portfolio/price_history.py),
Changes answers (every copy that left or arrived, with the answer), and
unboxings. UTF-8 with a BOM so Excel reads the £ sign, CRLF rows. A text cell
that starts with = + - @ (or a tab / carriage return) gets a leading
apostrophe so a spreadsheet never runs it as a formula (OWASP's "CSV
injection" advice); numbers stay numbers.

IMPORT (preview(text), propose(text)): costs per copy, one row per holding:
item name, account (name or steamid; may be blank when only one account
holds it), cost per copy, currency (blank = GBP, or a £ / $ / € sign on the
cost). preview() changes nothing and returns EVERY row with a status:
  ok       matches one holding: will be proposed
  check    matches, but looks wrong (a £0 cost; 10x / a tenth of today's
           value): proposed too, the reason shown and kept in the note
  same     the holding already has that cost: nothing to do
  problem  doesn't match or can't be read: the reason says why (a near
           name is suggested); nothing is proposed for it
propose() turns ok and check rows into proposals (portfolio/corrections.py,
source 'import'): never applied by itself; Apply / Dismiss / Undo as for
every proposal. Our own holdings export reads back as an import.

SALES IMPORT (v1.2 step 7; preview_sales(text), propose_sales(text)): your
CSFloat sales, one row per copy sold: item name, account (may be blank with
one account), sale price, currency, and the Steam asset id when you have it.
Each row is matched to a copy waiting in Changes -> "Sold on CSFloat?" (by
asset id, else the oldest unclaimed copy of that name on that account).
preview_sales() changes nothing and lists EVERY row (ok / problem, with why);
propose_sales() only writes each ok row's price onto its copy as a proposal:
one tap in Changes confirms it (CSFloat's fee taken off), never by itself.
"""
import csv
import difflib
import io
import time

from core import db

IMPORT = 'import'
DANGER = ('=', '+', '-', '@', '\t', '\r')
SIGNS = {'£': 'GBP', '$': 'USD', '€': 'EUR'}
RATIO = 10
KINDS = ('holdings', 'history', 'changes', 'unboxings', 'duplicates', 'copies')


def safe(v):
    if v is None:
        return ''
    if isinstance(v, bool):
        return 'yes' if v else 'no'
    if isinstance(v, (int, float)):
        return v
    s = str(v)
    return "'" + s if s.startswith(DANGER) else s


def _csv(header, rows):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator='\r\n')
    w.writerow(header)
    for r in rows:
        w.writerow([safe(x) for x in r])
    return ('﻿' + buf.getvalue()).encode('utf-8')


def _when(ts):
    return time.strftime('%Y-%m-%d %H:%M', time.localtime(ts)) if ts else ''


def _accounts():
    conn = db.connect()
    try:
        return {r['steamid']: (r['account_name'] or r['steamid']) for r in conn.execute(
            'SELECT steamid, account_name FROM accounts')}
    finally:
        conn.close()


def export(kind, source='skinport', steamid=None, rng='all'):
    if kind not in KINDS:
        raise KeyError(kind)
    return globals()['_export_' + kind](source, steamid, rng)


def _export_holdings(source, steamid, rng):
    from portfolio import dashboard
    d = dashboard.view(steamid, source)
    names = _accounts()
    cur = d['hero']['currency']
    head = ['Item', 'Account', 'Category', 'Exterior', 'Quantity', 'In storage', 'Value each', 'Value total',
            'After fees each', 'After fees total', 'Currency', 'Value basis', 'Exchange rate', 'Cost each',
            'Cost currency', 'Cost state', 'Invested', 'P/L after fees', 'P/L %', 'Fee', 'Flags', 'Bought on', 'Bought at',
            'Came from']
    rows = []
    for h in d['holdings']:
        v = h['value'] or {}
        rows.append([h['market_hash_name'], names.get(h['steamid'], h['steamid']), h.get('type'), h.get('exterior'),
                     h['quantity'], h.get('in_storage') or 0, v.get('price'), h['value_total'], h['net_each'],
                     h['net_total'], cur if h['value'] else None, v.get('basis'),
                     (v.get('fx') or {}).get('label'), h['buy_price'],
                     (h.get('buy_currency') or 'GBP') if h['buy_price'] is not None else None,
                     h.get('cost_state'), h['invested'], h['pl'], h['pct'], (h['fee'] or {}).get('basis'),
                     ' | '.join(f['reason'] for f in h['flags']),
                     ' | '.join(b['title'] for b in h.get('bought') or []) or None,
                     ' | '.join(_when(b['at']) for b in h.get('bought') or []) or None,
                     ' | '.join(f"{t['label']} x{t['n']}" for t in h.get('came_from') or []) or None])
    return _csv(head, rows)


def _export_copies(source, steamid, rng):
    """Platform step 1: every Copy with its own cost and where it came from."""
    from portfolio import copy_costs, holdings
    names = _accounts()
    conn = db.connect()
    try:
        q = ('SELECT h.market_hash_name, a.steamid, a.asset_id, a.in_storage, a.cost, a.cost_currency, a.cost_source, '
             'a.cost_ref, a.found_cost, a.found_currency, a.found_source, a.float, a.paint_seed, a.first_seen_at '
             'FROM holding_assets a JOIN holdings h ON h.id=a.holding_id WHERE ' + holdings.HELD)
        args = []
        if steamid:
            q += ' AND a.steamid=?'
            args.append(steamid)
        rows = conn.execute(q + ' ORDER BY h.market_hash_name, a.steamid, a.first_seen_at, a.asset_id', args).fetchall()
    finally:
        conn.close()
    head = ['Item', 'Account', 'Asset id', 'Where', 'Cost', 'Cost currency', 'Cost from', 'Cost note',
            'Recorded cost beside yours', 'Its currency', 'Its source', 'Float', 'Pattern', 'First seen']
    return _csv(head, [[r['market_hash_name'], names.get(r['steamid'], r['steamid']), r['asset_id'],
                        'Storage Unit' if r['in_storage'] else 'Inventory', r['cost'],
                        r['cost_currency'] if r['cost'] is not None else None,
                        copy_costs.label(r['cost_source']) if r['cost'] is not None else 'No cost yet', r['cost_ref'],
                        r['found_cost'], r['found_currency'],
                        copy_costs.label(r['found_source']) if r['found_cost'] is not None else None,
                        r['float'], r['paint_seed'], _when(r['first_seen_at'])] for r in rows])


def _export_history(source, steamid, rng):
    from portfolio import price_history
    price_history.rollup()
    conn = db.connect()
    try:
        names = [r[0] for r in conn.execute('SELECT DISTINCT market_hash_name FROM price_daily WHERE source=? '
                                            'ORDER BY market_hash_name', (source,))]
    finally:
        conn.close()
    head = ['Item', 'Day', 'Price', 'Currency', 'Low that day', 'High that day', 'Reads that day', 'Basis',
            'Flagged', 'Flag reason', 'Original price', 'Original currency', 'Exchange rate']
    rows = []
    for n in names:
        s = price_history.series(n, source, rng)
        for p in s['points']:
            o = p.get('original') or {}
            rows.append([n, p['day'], p['price'], s['currency'], p['min'], p['max'], p['count'], p['basis'],
                         p['flagged'], p['flag_reason'], o.get('price'), o.get('currency'),
                         (s['fx'] or {}).get('label')])
    return _csv(head, rows)


def _export_changes(source, steamid, rng):
    names = _accounts()
    conn = db.connect()
    try:
        q = 'SELECT * FROM inventory_changes'
        args = []
        if steamid:
            q += ' WHERE steamid=?'
            args.append(steamid)
        got = [dict(r) for r in conn.execute(q + ' ORDER BY noticed_at, id', args)]
    finally:
        conn.close()
    from portfolio import dupes
    skip = dupes.ids('change')                     # v1.3.0: a sale answered twice counts once
    sure = {int(c['ref'].split(':')[1]) for c in dupes.confirmed() if c['ref'].startswith('change:')}
    head = ['Account', 'Item', 'Change', 'Noticed', 'Explained as', 'Status', 'Answer', 'Amount', 'Currency',
            'Answered', 'Asset id', 'Counted in totals']
    rows = [[names.get(r['steamid'], r['steamid']), r['name'], r['change'], _when(r['noticed_at']), r['cls'],
             r['status'], r['decision'], r['amount'], r['currency'], _when(r['decided_at']), r['asset_id'],
             'no: duplicate, not counted' if r['id'] in sure else
             'no: possible duplicate (Settings, Data checks)' if r['id'] in skip else 'yes']
            for r in got]
    return _csv(head, rows)


def _export_duplicates(source, steamid, rng):
    """v1.3.1: the records you confirmed as duplicates, kept for the record and
    never counted in any total."""
    from portfolio import dupes
    head = ['Item', 'Record', 'What', 'Detected as', 'Why', 'Detected', 'Confirmed', 'Confirmed by',
            'Counted in totals']
    rows = [[c['name'] or c['title'], c['ref'], c['what'], dupes.KINDS.get(c['kind'], c['kind']), c['why'],
             _when(c['detected_at']), _when(c['confirmed_at']), c['by'], 'no: duplicate, not counted']
            for c in dupes.confirmed()]
    return _csv(head, rows)


def _export_unboxings(source, steamid, rng):
    from portfolio import pricing, unboxings
    names = _accounts()
    head = ['Account', 'Opened', 'What Steam says', 'Container', 'Container type', 'Parts with a cost',
            'Parts with no cost', 'Spent on parts', 'Unboxed item', 'Cost', 'Cost from', 'Value each',
            'After fees each', 'P/L after fees', 'Currency', 'Priced by', 'Still held']
    rows = []
    for tab in unboxings.TABS:
        v = unboxings.view(source, steamid, tab)
        for o in v['rows']:
            parts = '; '.join(f"{p['name']} {pricing.money(p['cost'], 'GBP')} ({p['from']})" for p in o['parts'])
            missing = '; '.join(m['name'] for m in o['missing'])
            rows.append((o['at'], [names.get(o['steamid'], o['steamid']), _when(o['at']), o['description'], o['container'],
                         o['container_kind'], parts, missing, o['spent'], (o['output'] or {}).get('name'), o['cost'],
                         o['cost_basis'], o['value_each'], o['net_each'], o['pl'], v['currency'],
                         o.get('priced_by') or v['source_label'], o['held']]))
    rows.sort(key=lambda r: r[0], reverse=True)
    return _csv(head, [r for _, r in rows])


# ── import ───────────────────────────────────────────────────────────────

COLS = {
    'item': ('item', 'name', 'market_hash_name', 'market hash name', 'item name'),
    'account': ('account', 'steamid', 'steam id', 'account name'),
    'cost': ('cost per copy', 'cost each', 'cost_per_copy', 'cost', 'price', 'paid'),
    'currency': ('cost currency', 'currency'),
}


def _unescape(s):
    s = (s or '').strip()
    return s[1:] if len(s) > 1 and s[0] == "'" and s[1] in '=+-@\t\r' else s


def _parse_cost(raw):
    """-> (amount, currency_from_sign, error)"""
    s = _unescape(raw).replace(' ', '').replace(' ', '')
    if not s:
        return None, None, 'No cost on this row.'
    sign = None
    for k, cur in SIGNS.items():
        if k in s:
            sign = cur
            s = s.replace(k, '')
    if s.count(',') and s.count('.'):
        s = s.replace(',', '')
    elif s.count(',') == 1 and len(s.split(',')[1]) <= 2:
        s = s.replace(',', '.')
    else:
        s = s.replace(',', '')
    try:
        x = float(s)
    except ValueError:
        return None, sign, f'The cost “{raw.strip()}” is not a number.'
    if x != x or x in (float('inf'), float('-inf')):
        return None, sign, f'The cost “{raw.strip()}” is not a number.'
    if x < 0:
        return None, sign, 'The cost is negative.'
    return round(x, 2), sign, None


def _read(text, cols=None):
    text = (text or '').lstrip('﻿')
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=',;\t')
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    if not rows:
        return None, []
    head = [h.strip().lower() for h in rows[0]]
    idx = {}
    for key, names in (cols or COLS).items():
        for n in names:
            if n in head:
                idx[key] = head.index(n)
                break
    return idx, rows[1:]


def preview(text):
    """Every row with its status and reason. Changes nothing."""
    from core import fx
    from portfolio import holdings, pricing
    idx, body = _read(text)
    if idx is None:
        return {'ok': False, 'error': 'The file is empty.', 'rows': []}
    missing = [k for k in ('item', 'cost') if k not in idx]
    if missing:
        return {'ok': False, 'rows': [], 'error': (
            'The first row must name the columns: Item, Account, Cost per copy, Currency '
            f"(missing: {', '.join('Item' if k == 'item' else 'Cost per copy' for k in missing)}).")}
    names = _accounts()
    held = holdings.list_holdings(None)
    by_name = {}
    for h in held:
        by_name.setdefault(h['market_hash_name'].lower(), []).append(h)
    all_names = sorted({h['market_hash_name'] for h in held})
    vals = {}
    for src in pricing.price_sources()[:1]:              # today's value by the first marketplace (Skinport)
        vals = pricing.value_of(all_names, src['id'])
    conn = db.connect()
    try:
        applied = {r['holding_id']: r['suggested_buy_price'] for r in conn.execute(
            "SELECT holding_id, suggested_buy_price FROM price_corrections WHERE source=? AND status='applied'",
            (IMPORT,))}
        # platform step 1: Copies with a recorded cost keep it; an import sets the others
        from portfolio import copy_costs
        recorded = {}
        for r in conn.execute('SELECT a.holding_id, a.cost_source FROM holding_assets a WHERE '
                              + holdings.HELD + " AND a.cost_source IN ('token', 'trade', 'market', 'unbox', 'trade_up')"):
            recorded.setdefault(r['holding_id'], {})
            lb = copy_costs.label(r['cost_source'])
            recorded[r['holding_id']][lb] = recorded[r['holding_id']].get(lb, 0) + 1
    finally:
        conn.close()
    out, taken = [], {}

    def cell(r, k):
        i = idx.get(k)
        return _unescape(r[i]) if (i is not None and i < len(r)) else ''

    for n, r in enumerate(body, start=2):
        if not any((c or '').strip() for c in r):
            continue                                     # a blank line is not a row
        name, acct, raw_cost, cur = cell(r, 'item'), cell(r, 'account'), cell(r, 'cost'), cell(r, 'currency')
        row = {'line': n, 'name': name, 'account': acct, 'raw_cost': raw_cost, 'currency': None, 'cost': None,
               'cost_gbp': None, 'holding_id': None, 'steamid': None, 'quantity': None, 'current': None,
               'status': 'problem', 'reason': None}
        out.append(row)
        if not name:
            row['reason'] = 'No item name on this row.'
            continue
        amount, sign, err = _parse_cost(raw_cost)
        cur = (cur or sign or 'GBP').strip().upper()
        row['currency'] = cur
        if err:
            row['reason'] = err
            continue
        row['cost'] = amount
        if len(cur) != 3 or not cur.isalpha():
            row['reason'] = f'“{cur}” is not a currency code (GBP, USD, EUR ...).'
            continue
        if sign and sign != cur:
            row['reason'] = f'The cost has a {sign} sign but the currency column says {cur}.'
            continue
        cands = by_name.get(name.lower(), [])
        if not cands:
            near = difflib.get_close_matches(name, all_names, n=1, cutoff=0.8)
            row['reason'] = 'No holding with this name.' + (f' Did you mean “{near[0]}”?' if near else '')
            continue
        if acct:
            a = acct.strip().lower()
            sids = {sid for sid, nm in names.items() if a in (sid.lower(), str(nm).lower())}
            if not sids:
                row['reason'] = f'No account called “{acct}” is signed in here.'
                continue
            cands = [h for h in cands if h['steamid'] in sids]
            if not cands:
                row['reason'] = f'“{name}” is not held in {acct}.'
                continue
        if len(cands) > 1:
            who = ', '.join(names.get(h['steamid'], h['steamid']) for h in sorted(cands, key=lambda h: h['steamid']))
            row['reason'] = f'Held in more than one account ({who}): say which in the Account column.'
            continue
        h = cands[0]
        row.update(holding_id=h['id'], steamid=h['steamid'], name=h['market_hash_name'], quantity=h['quantity'],
                   current=h['buy_price'])
        if h['id'] in taken:
            row['reason'] = f"The same holding as line {taken[h['id']]}: only the first is used."
            continue
        gbp = amount
        if cur != 'GBP':
            rate = fx.rate(cur, 'GBP')
            if not rate:
                row['reason'] = f'No {cur} to GBP exchange rate is stored yet, so this cost can’t be converted.'
                continue
            gbp = round(amount * rate['rate'], 2)
        row['cost_gbp'] = gbp
        taken[h['id']] = n
        if h['buy_price'] is not None and abs(h['buy_price'] - gbp) < 0.005 and (h.get('buy_currency') or 'GBP') == 'GBP':
            row['status'], row['reason'] = 'same', 'Already this cost: nothing to do.'
            continue
        if h['id'] in applied and abs(applied[h['id']] - gbp) >= 0.005:
            row['reason'] = ('An imported cost was already applied to this holding: undo it in the import list '
                             'first to propose another.')
            continue
        warn = []
        rec = recorded.get(h['id'])
        if rec:
            n_rec = sum(rec.values())
            if n_rec >= (h['quantity'] or 0):
                row['status'] = 'same'
                row['reason'] = ('Every copy has a recorded cost (' + ', '.join(f'{k} {v}' for k, v in rec.items())
                                 + '), which an import never overwrites: nothing to do.')
                continue
            warn.append(f"{n_rec} of {h['quantity']} copies have a recorded cost ("
                        + ', '.join(f'{k} {v}' for k, v in rec.items()) + '): they keep it, and this cost goes on the others.')
        if gbp == 0:
            warn.append('Cost is £0: right only if it was free.')
        v = vals.get(h['market_hash_name'])
        if v and v['price'] > 0 and gbp > 0 and (v.get('currency') or 'GBP') == 'GBP':
            ratio = gbp / v['price']
            if ratio >= RATIO:
                warn.append(f"The cost is {ratio:.0f}× today’s value ({pricing.money(v['price'], 'GBP')}).")
            elif ratio <= 1 / RATIO:
                warn.append(f"The cost is 1/{1 / ratio:.0f} of today’s value ({pricing.money(v['price'], 'GBP')}).")
        row['status'] = 'check' if warn else 'ok'
        row['reason'] = ' '.join(warn) or None
    counts = {s: sum(1 for r in out if r['status'] == s) for s in ('ok', 'check', 'same', 'problem')}
    return {'ok': True, 'rows': out, 'counts': counts}


def propose(text):
    """Proposals (source 'import') for the ok and check rows. Never applied
    by itself. A dismissed import proposal for a holding is asked again (the
    user imported it again on purpose)."""
    from portfolio import corrections
    p = preview(text)
    if not p['ok']:
        return {**p, 'proposed': 0, 'updated': 0}
    good = [r for r in p['rows'] if r['status'] in ('ok', 'check')]
    conn = db.connect()
    try:
        assets = corrections._present_assets(conn)
        with conn:
            for r in good:
                conn.execute("UPDATE price_corrections SET status='pending' WHERE source=? AND holding_id=? "
                             "AND status='dismissed'", (IMPORT, r['holding_id']))
    finally:
        conn.close()
    costs, note_of = {}, {}
    for r in good:
        for k in assets.get(r['holding_id'], []):
            costs[k] = (round(r['cost'] * 100), r['currency'])
            note_of[k] = (f"CSV line {r['line']}: {r['raw_cost'] or r['cost']} {r['currency']} per copy"
                          + (f" · check: {r['reason']}" if r['status'] == 'check' else ''))
    got = corrections.from_costs(IMPORT, costs, note=lambda keys: note_of.get(keys[0]))
    return {'ok': True, 'rows': p['rows'], 'counts': p['counts'], 'proposed': got['proposed'],
            'updated': got['updated'], 'waiting_fx': got['waiting_fx'], 'partial': got['partial']}


def listing():
    from portfolio import corrections
    return {'pending': corrections.listing(IMPORT), 'applied': corrections.listing(IMPORT, 'applied'),
            'withdrawn': corrections.listing(IMPORT, 'withdrawn')}


# ── v1.2 step 7: the "sales" import (CSFloat sales) ─────────────────────

SALES_COLS = {
    'item': COLS['item'],
    'account': COLS['account'],
    'price': ('sale price', 'price', 'sold for', 'amount'),
    'currency': ('currency',),
    'asset': ('asset id', 'asset_id', 'assetid'),
}


def preview_sales(text):
    """Every row with its status and reason, and the copy it would go to. Changes nothing."""
    from portfolio import confirmations
    idx, body = _read(text, SALES_COLS)
    if idx is None:
        return {'ok': False, 'error': 'The file is empty.', 'rows': []}
    if 'item' not in idx or 'price' not in idx:
        return {'ok': False, 'rows': [], 'error': 'The first row must name the columns: Item, Account, Price, '
                                                  'Currency, Asset id (Item and Price are needed).'}
    names = _accounts()
    waiting = [g for g in confirmations.view()['groups'] if g['key'] == 'csfloat'][0]['items'] + _answered_traded()
    claimed, out = set(), []

    def cell(r, k):
        i = idx.get(k)
        return _unescape(r[i]) if (i is not None and i < len(r)) else ''

    for n, r in enumerate(body, start=2):
        if not any((c or '').strip() for c in r):
            continue
        item, acct, aid = cell(r, 'item'), cell(r, 'account'), cell(r, 'asset')
        row = {'line': n, 'item': item, 'account': acct, 'asset_id': aid or None, 'raw_price': cell(r, 'price'),
               'status': 'problem', 'reason': None, 'change_id': None}
        out.append(row)
        price, sign, err = _parse_cost(cell(r, 'price'))
        if err:
            row['reason'] = err.replace('cost', 'price')
            continue
        if price <= 0:
            row['reason'] = 'The price must be more than zero.'
            continue
        cur = (cell(r, 'currency') or sign or 'GBP').upper()
        row.update(price=price, currency=cur)
        sid = None
        if acct:
            sid = acct if (acct in names or (acct.isdigit() and len(acct) == 17)) else next((k for k, v in names.items() if v.lower() == acct.lower()), None)
            if sid is None:
                row['reason'] = f'No signed-in account is called “{acct}”.'
                continue
        cands = [w for w in waiting if w['id'] not in claimed and (sid is None or w['steamid'] == sid)
                 and (w['asset_id'] == aid if aid else w['name'].lower() == item.lower())]
        if not aid:
            cands.sort(key=lambda w: (w['noticed_at'], w['id']))
        if not cands:
            row['reason'] = (f'No copy of {item} {"(asset id " + aid + ") " if aid else ""}was traded away from an '
                             'account marked as trading on CSFloat (or its sale is already recorded).')
            continue
        claimed.add(cands[0]['id'])
        row.update(status='ok', change_id=cands[0]['id'], steamid=cands[0]['steamid'])
    counts = {k: sum(1 for r in out if r['status'] == k) for k in ('ok', 'problem')}
    return {'ok': True, 'rows': out, 'counts': counts}


def _answered_traded():
    """Platform step 4: questions are answered by themselves, so a copy traded
    away from a CSFloat account is already answered "traded" (no price). A
    sales CSV turns that answer into the sale. -> [{id, steamid, asset_id,
    name, noticed_at}]"""
    from portfolio import venues
    conn = db.connect()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT id, steamid, asset_id, name, noticed_at FROM inventory_changes WHERE change='gone' "
            "AND status='done' AND decision='traded' AND json_valid(evidence) "
            "AND json_extract(evidence, '$.auto') IS NOT NULL AND json_extract(evidence, '$.sold_on') IS NULL")]
    finally:
        conn.close()
    return [r for r in rows if venues.trades_on('csfloat', r['steamid'])]


def propose_sales(text):
    """Each ok row's sale recorded on its copy (platform step 4: there is no
    question to wait in any more): the CSV's price, CSFloat's fee taken off.
    A copy answered "traded" by itself is answered again; each sale is undone
    in its event (Changes -> Timeline). -> {ok, rows, counts, proposed}"""
    import json
    from portfolio import confirmations
    p = preview_sales(text)
    if not p['ok']:
        return {**p, 'proposed': 0}
    n = 0
    for r in p['rows']:
        if r['status'] != 'ok':
            continue
        conn = db.connect()
        try:
            st = conn.execute('SELECT status FROM inventory_changes WHERE id=?', (r['change_id'],)).fetchone()
        finally:
            conn.close()
        if st and st['status'] == 'done' and not confirmations.undo(r['change_id'])['ok']:
            r.update(status='problem', reason='Its answer could not be taken back.')
            continue
        conn = db.connect()
        try:
            with conn:
                ev = json.loads(conn.execute('SELECT evidence FROM inventory_changes WHERE id=?',
                                             (r['change_id'],)).fetchone()[0] or '{}')
                ev['proposal'] = {'venue': 'csfloat', 'price': r['price'], 'currency': r['currency'],
                                  'from': f"sales CSV line {r['line']}"}
                conn.execute("UPDATE inventory_changes SET evidence=? WHERE id=? AND status='open'",
                             (json.dumps(ev), r['change_id']))
        finally:
            conn.close()
        res = confirmations.act(r['change_id'], 'sold', None, 'csfloat')
        if res['ok']:
            n += 1
        else:                       # never left open with no screen to answer it: traded, as before
            confirmations.act(r['change_id'], 'traded')
            r.update(status='problem', reason=res['error'])
    p['counts'] = {k: sum(1 for r in p['rows'] if r['status'] == k) for k in ('ok', 'problem')}
    return {'ok': True, 'rows': p['rows'], 'counts': p['counts'], 'proposed': n}
