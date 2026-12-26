"""portfolio/timeline.py -- your trade history, one list (the Changes rework,
20 Oct 2026; plan: Trade History Plan).

Everything already stored about what came in and went out, as one table
(timeline, migration 27), newest first:

  source             kinds                                money
  market_purchases   buy (Steam Market)                   paid, minor units
  market_sales       sell (Steam Market)                  received, minor units
  inv_events         trade, unbox, trade_up, drop, used,  none (Steam's history
                     store, storage, other                  never shows a price)
  steam_trades       trade (Web API GetTradeHistory),     none
                     only where the inventory history
                     has no trade then (names from the
                     copies' asset ids)
  venue_trades       buy / sell (Skinport, DMarket,       price and fee
                     Waxpeer: the documented histories)
  token_purchases    token (tokens bought)                paid
  token_redemptions  token (an item redeemed)             none (tokens)
  storage_reads      read (a Storage Units read applied)  none
  inventory_changes  left (gone, nothing explains it)     none
  trade_offers       offer (a trade offer and its state)  none (platform step 4)

Platform step 4 (20 Oct 2026, the owner's Q5/Q11/Q13): each event also carries
the categories of its items (filter by them, by an offer's state, by in or
out, by a known price); one event's window adds each copy's details (float,
Pattern, stickers, cost; the holding it is in), the answer given about it
("Answered automatically", with Undo; the answers to choose after one), and
each item's price on the event's day (the marketplace and the day named, or
"not recorded") beside today's, an estimate.

The inventory history's own Market rows are left out: the Market tables
carry the same purchases with their price. Each row keeps a key back to
its source row (`key`), so nothing here is a guess. Amounts are signed in
the row's own currency: money in positive, money out negative.

The table is rebuilt from those tables when any of them changed (a cheap
fingerprint), on the next read: local data only, nothing is sent. Read-only
views (page, item, trade, graphs) never write anything else.
"""
import html
import json
import threading
import time

from core import clock, db

KINDS = ('buy', 'sell', 'trade', 'unbox', 'trade_up', 'drop', 'used', 'store', 'token', 'storage', 'read', 'left',
         'offer', 'other')
LABELS = {'buy': 'Bought', 'sell': 'Sold', 'trade': 'Traded', 'unbox': 'Opened', 'trade_up': 'Trade-up',
          'drop': 'Drop', 'used': 'Used', 'store': 'Store purchase', 'token': 'Tokens', 'storage': 'Storage Unit',
          'read': 'Storage Units read', 'left': 'Left, reason unknown', 'offer': 'Trade offer', 'other': 'Other'}
CATEGORIES = ('Knives & Gloves', 'Skins', 'Stickers', 'Charms', 'Cases & Capsules', 'Other')
OFFER_STATES = ('active', 'accepted', 'declined', 'canceled', 'countered', 'expired', 'in escrow', 'invalid',
                'invalid items', 'waiting for confirmation', 'canceled by Steam Guard')   # steam/trade_offers.STATES
DAY_WITHIN = 7 * 86400        # a price this many days before the event still counts as "that day's" (its day named)
INV_KINDS = {'trade': 'trade', 'container_opened': 'unbox', 'trade_up': 'trade_up', 'game_drop': 'drop',
             'used': 'used', 'sticker_change': 'used', 'store_purchase': 'store', 'storage_unit': 'storage',
             'storage_return': 'storage', 'other': 'other'}
SKIP_INV = ('market_purchase', 'market_sale', 'market_listing')
TRADE_NEAR_S = 600            # a Web API trade within 10 min of a history trade is that trade
PAGE = 50
_LOCK = threading.Lock()


def _now():
    return int(clock.now())


# ── building ─────────────────────────────────────────────────────────────

_SOURCES = ('market_purchases', 'market_sales', 'inv_events', 'steam_trades', 'venue_trades', 'token_purchases',
            'token_redemptions', 'storage_reads', 'inventory_changes', 'trade_offers')


def _fingerprint(conn):
    parts = []
    for t in _SOURCES:
        parts.append(conn.execute(f'SELECT COUNT(*), MAX(rowid) FROM {t}').fetchone()[:])
    parts.append(conn.execute("SELECT COUNT(*), MAX(decided_at) FROM inventory_changes WHERE change='gone' "
                              "AND (cls='unexplained' OR decision='ignore')").fetchone()[:])
    parts.append(conn.execute("SELECT COUNT(*) FROM storage_reads WHERE status='applied'").fetchone()[:])
    parts.append(conn.execute('SELECT COUNT(*), MAX(last_seen_at), SUM(state) FROM trade_offers').fetchone()[:])
    return json.dumps(parts)


def category(name):
    """An item's category from its name (as the Portfolio's list sorts them)."""
    n = name or ''
    if n.startswith('★'):
        return 'Knives & Gloves'
    if n.startswith(('Sticker |', 'Sticker Slab |')):
        return 'Stickers'
    if n.startswith(('Charm |', 'Souvenir Charm |')):
        return 'Charms'
    if '|' in n:                         # a skin ("AK-47 | Case Hardened" too); patches, music kits, graffiti are Other
        return 'Other' if n.startswith(('Patch |', 'Music Kit |', 'Graffiti |', 'Sealed Graffiti |')) else 'Skins'
    low = n.lower()
    if low.endswith((' case', ' terminal', ' package')) or 'capsule' in low or ' case ' in low:
        return 'Cases & Capsules'
    return 'Other'


def _names(raw):
    try:
        return [html.unescape(n) for n in json.loads(raw or '[]')]
    except ValueError:
        return []


def _rows(conn):
    """Every event, from the stored tables. -> [dict]"""
    from steam import market_account
    out = []

    def add(key, sid, ts, kind, source, title, items_in=(), items_out=(), amount=None, currency=None, detail=None):
        if not ts:
            return
        ins, outs = [n for n in items_in if n], [n for n in items_out if n]
        cats = sorted({category(n) for n in ins + outs})
        detail = {**(detail or {}), **({'cats': cats} if cats else {})}
        out.append({'key': key, 'steamid': sid, 'ts': int(ts), 'kind': kind, 'source': source, 'title': title,
                    'items_in': json.dumps(ins), 'items_out': json.dumps(outs),
                    'amount': amount, 'currency': currency, 'detail': json.dumps(detail) if detail else None})

    for r in conn.execute('SELECT * FROM market_purchases'):
        cur = market_account.iso_currency(r['paid_currency'])
        add(f"mp:{r['id']}", r['steamid'], r['bought_ts'], 'buy', 'steam_market', 'Bought on the Steam Market',
            items_in=[r['market_hash_name']],
            amount=-round((r['paid_amount'] or 0) / 100.0, 2) if r['paid_amount'] is not None else None, currency=cur,
            detail={'asset_id': r['asset_id']})
    for r in conn.execute('SELECT * FROM market_sales'):
        cur = market_account.iso_currency(r['received_currency'])
        add(f"ms:{r['id']}", r['steamid'], r['sold_ts'], 'sell', 'steam_market', 'Sold on the Steam Market',
            items_out=[r['market_hash_name']],
            amount=round((r['received_amount'] or 0) / 100.0, 2) if r['received_amount'] is not None else None,
            currency=cur, detail={'buyer_paid': r['buyer_paid'], 'buyer_currency': r['buyer_currency']})
    trades = {}
    for r in conn.execute('SELECT * FROM inv_events'):
        if r['kind'] in SKIP_INV:
            continue
        kind = INV_KINDS.get(r['kind'], 'other')
        desc = html.unescape(r['description'] or '')
        add(f"ie:{r['id']}", r['steamid'], r['event_ts'], kind, 'steam_history', desc or LABELS[kind],
            items_in=_names(r['items_in']), items_out=_names(r['items_out']))
        if kind == 'trade':
            trades.setdefault(r['steamid'], []).append(r['event_ts'])
    # Web API trades: names and account from the copies' asset ids
    owners = {r['asset_id']: (r['steamid'], r['name']) for r in conn.execute(
        'SELECT a.asset_id, a.steamid, h.market_hash_name AS name FROM holding_assets a '
        'JOIN holdings h ON h.id=a.holding_id')}
    by_trade = {}
    for r in conn.execute('SELECT * FROM steam_trades'):
        t = by_trade.setdefault(r['tradeid'], {'ts': r['time_init'], 'in': [], 'out': [], 'ain': [], 'aout': [],
                                               'sid': None})
        aid = r['new_asset_id'] if r['direction'] == 'received' else r['asset_id']
        sid, name = owners.get(aid) or owners.get(r['asset_id']) or (None, None)
        t['sid'] = t['sid'] or sid
        (t['in'] if r['direction'] == 'received' else t['out']).append(name or 'an item no longer listed')
        (t['ain'] if r['direction'] == 'received' else t['aout']).append(aid)
    for tid, t in by_trade.items():
        if not t['sid'] or any(abs((t['ts'] or 0) - x) <= TRADE_NEAR_S for x in trades.get(t['sid'], [])):
            continue
        add(f'st:{tid}', t['sid'], t['ts'], 'trade', 'steam_webapi', 'Traded', items_in=t['in'], items_out=t['out'],
            detail={'trade_id': tid, 'assets_in': t['ain'], 'assets_out': t['aout']})
    from marketplaces import registry
    for r in conn.execute("SELECT * FROM venue_trades WHERE COALESCE(status, 'done') NOT IN ('cancelled', 'failed')"):
        title = registry.title(r['source'])
        if r['kind'] == 'buy':
            add(f"vt:{r['id']}", r['steamid'], r['at'], 'buy', r['source'], f'Bought on {title}', items_in=[r['name']],
                amount=-r['price'] if r['price'] is not None else None, currency=r['currency'],
                detail={'asset_id': r['asset_id']})
        elif r['kind'] == 'sell':
            net = round(r['price'] - (r['fee'] or 0), 2) if r['price'] is not None else None
            add(f"vt:{r['id']}", r['steamid'], r['at'], 'sell', r['source'], f'Sold on {title}', items_out=[r['name']],
                amount=net, currency=r['currency'], detail={'price': r['price'], 'fee': r['fee']})
    for r in conn.execute('SELECT * FROM token_purchases'):
        add(f"tp:{r['id']}", r['steamid'], r['purchased_at'], 'token', 'steam_store', r['description'] or 'Tokens bought',
            amount=-r['amount'] if r['amount'] is not None else None, currency=r['currency'],
            detail={'tokens': r['quantity'], 'tournament': r['tournament']})
    for r in conn.execute("SELECT * FROM token_redemptions WHERE refunded_at IS NULL"):
        add(f"tr:{r['id']}", r['steamid'], r['transaction_date'], 'token', 'steam_store',
            f"Redeemed for {abs(r['tokens'] or 0)} tokens", items_in=[r['item_description']] if r['item_description'] else [],
            detail={'tokens': r['tokens'], 'tournament': r['tournament'], 'asset_id': r['asset_id']})
    for r in conn.execute("SELECT * FROM storage_reads WHERE status='applied'"):
        d = json.loads(r['detail_json'] or '{}')
        rep = d.get('report') or {}
        add(f"sr:{r['id']}", r['steamid'], r['at'], 'read', 'storage_read', 'Storage Units read',
            detail={'before': rep.get('before'), 'after': rep.get('after'), 'added': rep.get('added'),
                    'units': d.get('units')})
    for r in conn.execute("SELECT * FROM inventory_changes WHERE change='gone' AND (cls='unexplained' "
                          "OR decision='ignore')"):
        add(f"ic:{r['id']}", r['steamid'], r['last_seen_at'] or r['noticed_at'], 'left', 'inventory',
            'Left your inventory, reason unknown', items_out=[r['name']], detail={'asset_id': r['asset_id'],
                                                                                 'change_id': r['id']})
    from steam import trade_offers as toff         # platform step 4: offers and what became of them
    for r in conn.execute('SELECT * FROM trade_offers'):
        give, get = json.loads(r['items_give'] or '[]'), json.loads(r['items_get'] or '[]')
        st = toff.STATES.get(r['state'], str(r['state']))
        who = f"…{r['partner'][-4:]}" if r['partner'] else 'someone'
        names = lambda lst: [i.get('name') or 'an item' for i in lst for _ in range(max(1, int(i.get('amount') or 1)))]  # noqa: E731
        add(f"to:{r['steamid']}:{r['offer_id']}", r['steamid'], r['time_updated'] or r['time_created'] or r['first_seen_at'],
            'offer', 'steam_offers', f"Trade offer {'from' if r['incoming'] else 'to'} {who}: {st}",
            items_in=names(get), items_out=names(give),
            detail={'state': st, 'incoming': bool(r['incoming']), 'offer_id': r['offer_id'], 'partner': r['partner'],
                    'assets_in': [i.get('assetid') for i in get], 'assets_out': [i.get('assetid') for i in give]})
    return out


def rebuild(force=False):
    """Rebuild the table when a source changed. -> number of rows, or None
    when nothing changed. One thread at a time."""
    with _LOCK:
        conn = db.connect()
        try:
            fp = _fingerprint(conn)
            if not force and db.get_setting('timeline.fp') == fp:
                return None
            rows = _rows(conn)
            keep = {r['key'] for r in rows}
            with conn:          # in place by key, so an event keeps its id (links to it keep working)
                gone = [k for (k,) in conn.execute('SELECT key FROM timeline') if k not in keep]
                for i in range(0, len(gone), 500):
                    part = gone[i:i + 500]
                    conn.execute(f"DELETE FROM timeline WHERE key IN ({','.join('?' * len(part))})", part)
                conn.executemany(
                    'INSERT INTO timeline (key, steamid, ts, kind, source, title, items_in, items_out, amount, currency, '
                    'detail) VALUES (:key, :steamid, :ts, :kind, :source, :title, :items_in, :items_out, :amount, '
                    ':currency, :detail) ON CONFLICT(key) DO UPDATE SET steamid=excluded.steamid, ts=excluded.ts, '
                    'kind=excluded.kind, source=excluded.source, title=excluded.title, items_in=excluded.items_in, '
                    'items_out=excluded.items_out, amount=excluded.amount, currency=excluded.currency, '
                    'detail=excluded.detail', rows)
        finally:
            conn.close()
        db.set_setting('timeline.fp', fp)
        return len(rows)


def ensure():
    try:
        rebuild()
    except Exception as e:                   # a page still answers with what is stored
        from core import redact
        redact.log('TIMELINE', f'rebuild failed: {type(e).__name__}: {e}')


# ── reading ──────────────────────────────────────────────────────────────

def _out(r, icons):
    ins, outs = json.loads(r['items_in'] or '[]'), json.loads(r['items_out'] or '[]')
    return {'id': r['id'], 'steamid': r['steamid'], 'ts': r['ts'], 'kind': r['kind'], 'label': LABELS.get(r['kind']),
            'source': r['source'], 'title': r['title'], 'amount': r['amount'], 'currency': r['currency'],
            'items_in': [{'name': n, 'icon': icons.get(n)} for n in ins],
            'items_out': [{'name': n, 'icon': icons.get(n)} for n in outs],
            'detail': json.loads(r['detail']) if r['detail'] else None}


def _icon_rows(names):
    names = sorted({n for n in names if n})
    out = {}
    if not names:
        return out
    conn = db.connect()
    try:
        for i in range(0, len(names), 500):
            part = names[i:i + 500]
            q = ','.join('?' * len(part))
            for r in conn.execute(f'SELECT market_hash_name, icon FROM item_icons WHERE market_hash_name IN ({q})', part):
                out[r['market_hash_name']] = r['icon']
            for r in conn.execute(f'SELECT market_hash_name, icon FROM holdings WHERE icon IS NOT NULL '
                                  f'AND market_hash_name IN ({q})', part):
                out.setdefault(r['market_hash_name'], r['icon'])
    finally:
        conn.close()
    from steam import icons                     # what a page can show (25 Oct 2026): never a Waxpeer address
    return {k: icons.shown(v) for k, v in out.items()}


def _like(name):
    return '%' + json.dumps(name)[1:-1].replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'


def _where(steamid=None, kind=None, source=None, q=None, since=None, until=None, item=None, cat=None, status=None,
           direction=None, priced=False):
    sql, args = ['1=1'], []
    if cat:
        if cat not in CATEGORIES:
            raise ValueError('Unknown category.')
        sql.append("json_extract(detail, '$.cats') LIKE ?")
        args.append(f'%{json.dumps(cat)}%')
    if status:
        if status not in OFFER_STATES:
            raise ValueError('Unknown offer state.')
        sql.append("kind='offer' AND json_extract(detail, '$.state')=?")
        args.append(status)
    if direction == 'in':
        sql.append("items_in != '[]'")
    elif direction == 'out':
        sql.append("items_out != '[]'")
    elif direction:
        raise ValueError('dir must be in or out.')
    if priced:
        sql.append('amount IS NOT NULL')
    if steamid:
        sql.append('steamid=?')
        args.append(steamid)
    if kind:
        kinds = [k for k in str(kind).split(',') if k in KINDS]
        if kinds:
            sql.append(f"kind IN ({','.join('?' * len(kinds))})")
            args += kinds
    if source:
        sql.append('source=?')
        args.append(source)
    if since:
        sql.append('ts>=?')
        args.append(int(since))
    if until:
        sql.append('ts<?')
        args.append(int(until))
    if q:
        like = _like(str(q).strip())
        sql.append("(items_in LIKE ? ESCAPE '\\' OR items_out LIKE ? ESCAPE '\\' OR title LIKE ? ESCAPE '\\')")
        args += [like, like, like]
    if item:
        exact = '%' + json.dumps(item) + '%'
        sql.append('(items_in LIKE ? OR items_out LIKE ?)')
        args += [exact, exact]
    return ' AND '.join(sql), args


def page(steamid=None, kind=None, source=None, q=None, since=None, until=None, before=None, limit=PAGE, cat=None,
         status=None, direction=None, priced=False):
    """A page of events, newest first. `before` = the last row's (ts, id) as
    "ts:id" for the next page. -> {events, next, total, facets}"""
    ensure()
    where, args = _where(steamid, kind, source, q, since, until, cat=cat, status=status, direction=direction,
                         priced=priced)
    limit = max(1, min(int(limit or PAGE), 200))
    page_sql, page_args = where, list(args)
    if before:
        try:
            bts, bid = (int(x) for x in str(before).split(':'))
        except ValueError:
            raise ValueError('before must be "ts:id".')
        page_sql += ' AND (ts<? OR (ts=? AND id<?))'
        page_args += [bts, bts, bid]
    conn = db.connect()
    try:
        rows = conn.execute(f'SELECT * FROM timeline WHERE {page_sql} ORDER BY ts DESC, id DESC LIMIT ?',
                            page_args + [limit + 1]).fetchall()
        total = conn.execute(f'SELECT COUNT(*) FROM timeline WHERE {where}', args).fetchone()[0]
        kinds = {r[0]: r[1] for r in conn.execute('SELECT kind, COUNT(*) FROM timeline GROUP BY kind')}
        sources = {r[0]: r[1] for r in conn.execute('SELECT source, COUNT(*) FROM timeline GROUP BY source')}
        span = conn.execute('SELECT MIN(ts), MAX(ts) FROM timeline').fetchone()[:]
    finally:
        conn.close()
    more = len(rows) > limit
    rows = rows[:limit]
    names = {n for r in rows for n in json.loads(r['items_in'] or '[]') + json.loads(r['items_out'] or '[]')}
    icons = _icon_rows(names)
    from steam import inv_history_back
    return {'events': [_out(r, icons) for r in rows], 'total': total,
            'next': f"{rows[-1]['ts']}:{rows[-1]['id']}" if more and rows else None,
            'facets': {'kinds': kinds, 'sources': sources, 'labels': LABELS, 'first': span[0], 'last': span[1],
                       'categories': list(CATEGORIES), 'offer_states': list(OFFER_STATES)},
            'history_back': inv_history_back.overview()}


def event(eid):
    """One event: both sides valued today (best place to sell, an estimate)
    and on its day (the day and the marketplace named, or not recorded);
    each copy's details; the answer given about each copy. -> dict or None"""
    ensure()
    conn = db.connect()
    try:
        r = conn.execute('SELECT * FROM timeline WHERE id=?', (int(eid),)).fetchone()
        if not r:
            return None
        ins, outs = json.loads(r['items_in'] or '[]'), json.loads(r['items_out'] or '[]')
        detail = json.loads(r['detail']) if r['detail'] else {}
        copies, answers = _event_copies(conn, r, detail, set(ins + outs))
    finally:
        conn.close()
    names = sorted(set(ins + outs))
    now, then = _value_now(names), _value_on(names, r['ts'])
    icons = _icon_rows(names)
    ev = _out(r, icons)

    def side(lst):
        rows = []
        for n in lst:
            t = then.get(n) or {}
            rows.append({'name': n, 'icon': icons.get(n), 'category': category(n), 'now': now.get(n),
                         'then': t.get('price'), 'then_day': t.get('day'), 'then_source': t.get('source'),
                         'then_market': t.get('market')})
        total_now = round(sum(x['now'] or 0 for x in rows), 2)
        total_then = round(sum(x['then'] or 0 for x in rows), 2)
        return {'items': rows, 'now': total_now, 'then': total_then,
                'unpriced_now': sum(1 for x in rows if x['now'] is None),
                'unpriced_then': sum(1 for x in rows if x['then'] is None)}
    from portfolio import price_history
    return {**ev, 'in': side(ins), 'out': side(outs), 'currency_values': 'GBP', 'day': price_history.day_of(r['ts']),
            'copies': copies, 'answers': answers}


# ── one event's copies and the answers about them (platform step 4) ──────

WEARS = ('Factory New', 'Minimal Wear', 'Field-Tested', 'Well-Worn', 'Battle-Scarred')
_QUESTIONS = ('gone', 'never_seen', 'unregistered', 'retrieved')
DECIDED = {'keep': 'Counted (it was not in your 5 Aug workbook)', 'not_mine': 'Not yours: not counted',
           'sold': 'Sold', 'traded': 'Traded', 'used': 'Used: left at its own cost',
           'trade_up': 'Used in a trade-up: left at its own cost', 'ignore': 'Left, reason unknown',
           'storage': 'In a Storage Unit', 'from_storage': 'Taken out of a Storage Unit',
           'not_found': 'Settled by a Storage Units read',
           'retrieved': 'Taken out of a Storage Unit: its stored copy no longer counts (one item, counted once)',
           'moved': 'Moved: the same item, now on your other account or under a new Steam id (its cost went with it)'}
CHOICES = {'unregistered': (('keep', 'Keep: it counts'), ('not_mine', 'Not mine')),
           'gone': (('sold', 'Sold'), ('traded', 'Traded'), ('used', 'Used'), ('trade_up', 'Used in a trade-up'),
                    ('ignore', 'Left, reason unknown')),
           'never_seen': (('storage', 'In a Storage Unit'), ('ignore', 'Not counted'))}
_IN_EVENT_MAX = 200           # copies listed in one event's window (a Storage Units read moves thousands)


def wear(name):
    for w in WEARS:
        if f'({w})' in (name or ''):
            return w
    return None


def _event_copies(conn, r, detail, names):
    """-> ([copy], [answer]): the copies this event moved, by asset id (its
    own record's, else Steam's history matched to the inventory reads), with
    their details; and each answer about them, its Undo, and the answers to
    choose from once undone."""
    sid = r['steamid']
    if r['kind'] == 'read':
        return [], []
    ain, aout = set(), set()
    if detail.get('asset_id'):
        (aout if r['kind'] in ('sell', 'left') else ain).add(str(detail['asset_id']))
    ain.update(str(a) for a in detail.get('assets_in') or [] if a)
    aout.update(str(a) for a in detail.get('assets_out') or [] if a)
    rows = {}
    if detail.get('change_id'):
        for c in conn.execute('SELECT * FROM inventory_changes WHERE id=?', (detail['change_id'],)):
            rows[c['id']] = dict(c)
    for c in conn.execute("SELECT * FROM inventory_changes WHERE steamid=? AND json_valid(evidence) "
                          "AND json_extract(evidence, '$.at')=? AND change IN ('gone', 'arrived', 'never_seen', "
                          "'unregistered', 'retrieved')", (sid, r['ts'])):
        if c['name'] in names:
            rows[c['id']] = dict(c)
    for c in rows.values():
        if c['asset_id']:
            (aout if c['change'] == 'gone' else ain).add(c['asset_id'])
    for want, aids in (("('unregistered', 'never_seen', 'retrieved')", ain), ("('gone')", aout)):
        aids = sorted(aids)
        for i in range(0, len(aids), 500):
            part = aids[i:i + 500]
            for c in conn.execute(f"SELECT * FROM inventory_changes WHERE steamid=? AND change IN {want} "
                                  f"AND asset_id IN ({','.join('?' * len(part))})", [sid] + part):
                rows[c['id']] = dict(c)
    copies = []
    keys = [(a, 'in') for a in sorted(ain)] + [(a, 'out') for a in sorted(aout - ain)]
    from portfolio import copy_costs, holdings
    for aid, side in keys[:_IN_EVENT_MAX]:
        c = conn.execute('SELECT a.*, h.market_hash_name AS name, s.name AS unit FROM holding_assets a '
                         'JOIN holdings h ON h.id=a.holding_id LEFT JOIN storage_units s '
                         'ON s.steamid=a.steamid AND s.unit_id=a.storage_unit_id '
                         'WHERE a.steamid=? AND a.asset_id=?', (sid, aid)).fetchone()
        if not c:
            continue
        counted = (c['review'] or '') not in holdings.UNCOUNTED
        state = ('in a Storage Unit' if c['in_storage'] else 'in your inventory') if (
            (c['present'] or c['in_storage']) and counted) else ('not counted' if (c['present'] or c['in_storage'])
                                                                 else 'no longer held')
        try:
            applied = json.loads(c['applied']) if c['applied'] else {}
        except ValueError:
            applied = {}
        copies.append({'asset_id': aid, 'side': side, 'name': c['name'], 'category': category(c['name']),
                       'wear': wear(c['name']), 'float': c['float'], 'pattern': c['paint_seed'],
                       'stickers': [x.get('name') for x in applied.get('stickers') or []],
                       'charms': [x.get('name') for x in applied.get('charms') or []],
                       'patches': [x.get('name') for x in applied.get('patches') or []],
                       'cost': c['cost'], 'cost_currency': c['cost_currency'] or ('GBP' if c['cost'] is not None else None),
                       'cost_source': c['cost_source'], 'cost_label': copy_costs.label(c['cost_source']),
                       'holding_id': c['holding_id'], 'state': state, 'unit': c['unit'],
                       'held': state in ('in a Storage Unit', 'in your inventory')})
    answers = [_answer_row(c) for c in sorted(rows.values(), key=lambda c: (c['name'] or '', c['id']))
               if c['change'] in _QUESTIONS and not (c['change'] == 'retrieved' and c['status'] == 'undone')]
    return copies, answers


def _answer_row(c):
    from portfolio import venues
    ev = json.loads(c['evidence'] or '{}') if c['evidence'] else {}
    answered = c['status'] in ('done', 'auto')
    by_read = c['decision'] == 'not_found' or (c['decision'] == 'storage' and 'storage_read' in ev)
    paid_out = ev.get('source') in ('market_sale', 'venue')
    csfloat = (not paid_out and c['change'] == 'gone' and c['cls'] in ('traded', 'csfloat')
               and venues.trades_on('csfloat', c['steamid']))
    out = {'id': c['id'], 'name': c['name'], 'asset_id': c['asset_id'], 'change': c['change'], 'cls': c['cls'],
           'answered': answered, 'decision': c['decision'], 'label': DECIDED.get(c['decision'], c['decision']),
           'amount': c['amount'], 'currency': c['currency'], 'decided_at': c['decided_at'],
           'auto': answered and bool(ev.get('auto')),     # auto_answers marks each (migration 29 the ones before)
           'can_undo': answered and not by_read, 'by_read': by_read, 'sold_on': ev.get('sold_on'),
           'choices': [], 'price_needed': not paid_out, 'venue': 'csfloat' if csfloat else None,
           'proposal': ev.get('proposal')}
    if not answered and c['status'] == 'open':
        out['choices'] = [{'action': a, 'label': 'Sold on CSFloat' if a == 'sold' and csfloat else lb}
                          for a, lb in CHOICES.get(c['change'], ())]
    return out


def _value_now(names):
    """{name: price at its best place to sell, GBP, or None}"""
    if not names:
        return {}
    from portfolio import trade_costs
    return trade_costs.price_best(names)


def _value_on(names, ts):
    """{name: {price (GBP), day, source, market}, or None}: the recorded daily
    price on the event's day, else the nearest earlier day within DAY_WITHIN
    (its day named); your primary marketplace's first, else another one's,
    named. Older than that, or none at all: not recorded (None)."""
    from core import fx
    from marketplaces import markets, registry
    from portfolio import price_history
    day = price_history.day_of(ts)
    oldest = price_history.day_of(int(ts) - DAY_WITHIN)
    primary = markets.primary()
    out = {}
    if not names:
        return out
    conn = db.connect()
    try:
        for n in names:
            r = conn.execute("SELECT close, median, currency, day, source FROM price_daily WHERE market_hash_name=? "
                             "AND day<=? AND day>=? AND kind IN ('sale_agg', 'sale_daily', 'ask') "
                             "ORDER BY day DESC, (source=?) DESC, (kind != 'ask') DESC, source LIMIT 1",
                             (n, day, oldest, primary)).fetchone()
            if not r:
                out[n] = None
                continue
            p = r['median'] if r['median'] is not None else r['close']
            rate = 1.0 if (r['currency'] or 'GBP') == 'GBP' else (fx.rate(r['currency'], 'GBP') or {}).get('rate')
            out[n] = {'price': round(p * rate, 2), 'day': r['day'], 'source': r['source'],
                      'market': registry.title(r['source'])} if p is not None and rate else None
    finally:
        conn.close()
    return out


def item(name):
    """Everything about one item: each copy you hold or held, the events that
    name it, its price per day. -> dict"""
    ensure()
    from portfolio import price_history
    conn = db.connect()
    try:
        copies = [dict(r) for r in conn.execute(
            'SELECT a.steamid, a.asset_id, a.present, a.in_storage, a.storage_unit_id, a.origin, a.float, a.paint_seed, '
            'a.first_seen_at, a.last_seen_at, a.review, a.bought_source, a.bought_at, a.came_from, '
            'h.buy_price, h.buy_currency, h.cost_state FROM holding_assets a JOIN holdings h ON h.id=a.holding_id '
            'WHERE h.market_hash_name=? ORDER BY a.first_seen_at', (name,))]
        exact = '%' + json.dumps(name) + '%'
        evs = conn.execute('SELECT * FROM timeline WHERE items_in LIKE ? OR items_out LIKE ? ORDER BY ts DESC, id DESC '
                           'LIMIT 500', (exact, exact)).fetchall()
    finally:
        conn.close()
    from portfolio import holdings
    held = [c for c in copies if (c['present'] or c['in_storage']) and (c['review'] or '') not in holdings.UNCOUNTED]
    for c in copies:
        c['state'] = ('in a Storage Unit' if c['in_storage'] else 'in your inventory') if c in held else (
            'not counted' if (c['present'] or c['in_storage']) else 'gone')
    icons = _icon_rows({name} | {n for r in evs for n in json.loads(r['items_in']) + json.loads(r['items_out'])})
    events = [_out(r, icons) for r in evs]
    marks = _marks_of(name, events)
    try:
        from portfolio import dashboard
        series = price_history.series(name, dashboard.chart_source(), 'all')
    except Exception:                        # no prices yet for this item
        series = {'points': [], 'currency': None, 'market': None}
    return {'name': name, 'icon': icons.get(name), 'held': len(held), 'copies': copies[:500], 'events': events,
            'marks': marks, 'now': _value_now([name]).get(name), 'series': series}


def _marks_of(name, events):
    return [{'ts': e['ts'], 'kind': e['kind'], 'label': e['label'], 'title': e['title'], 'amount': e['amount'],
             'currency': e['currency'], 'n': len(e['items_in']) + len(e['items_out']),
             'side': 'in' if any(x['name'] == name for x in e['items_in']) else 'out'} for e in events
            if e['kind'] in ('buy', 'sell', 'trade', 'unbox', 'trade_up', 'drop', 'store', 'token')]


def marks(name):
    """The events one item took part in, for the item chart's buy and sale
    marks (market_strip.chart): [{ts, kind, label, title, amount, currency, n
    (items in the event), side}], newest first."""
    ensure()
    exact = '%' + json.dumps(name) + '%'
    conn = db.connect()
    try:
        evs = conn.execute('SELECT * FROM timeline WHERE items_in LIKE ? OR items_out LIKE ? ORDER BY ts DESC, id DESC '
                           'LIMIT 500', (exact, exact)).fetchall()
    finally:
        conn.close()
    return _marks_of(name, [_out(r, {}) for r in evs])


# ── graphs ───────────────────────────────────────────────────────────────

def _gbp(amount, cur, rates):
    if amount is None:
        return None
    cur = (cur or 'GBP').upper()
    if cur == 'GBP':
        return amount
    if cur not in rates:
        from core import fx
        rates[cur] = (fx.rate(cur, 'GBP') or {}).get('rate')
    return amount * rates[cur] if rates[cur] else None


def graphs(steamid=None, since=None):
    """Money in and out and realised profit per month, most traded items, and
    the portfolio's value per day. In GBP at today's stored rates.
    -> {months: [{month, in, out, sales, cost, profit, no_cost}], top: [...], value: series}"""
    ensure()
    from portfolio import price_history
    where, args = _where(steamid, since=since)
    conn = db.connect()
    try:
        rows = conn.execute(f'SELECT * FROM timeline WHERE {where} ORDER BY ts', args).fetchall()
        costs = {}
        for r in conn.execute('SELECT steamid, market_hash_name, buy_price, buy_currency FROM holdings '
                              'WHERE buy_price IS NOT NULL'):
            costs[(r['steamid'], r['market_hash_name'])] = (r['buy_price'], r['buy_currency'])
            costs.setdefault((None, r['market_hash_name']), (r['buy_price'], r['buy_currency']))
        # platform step 1 (Q24): a sale is set against the cost its copies left with (the average of
        # that item's departed copies' own costs on that account), else the holding's as before
        for r in conn.execute("SELECT a.steamid, h.market_hash_name, AVG(a.cost) AS cost, MIN(a.cost_currency) AS cur "
                              "FROM holding_assets a JOIN holdings h ON h.id=a.holding_id WHERE a.present=0 "
                              "AND a.in_storage=0 AND a.storage_retired_by IS NULL AND a.cost IS NOT NULL "
                              "AND a.cost_source != 'estimate' GROUP BY a.steamid, h.market_hash_name "
                              "HAVING COUNT(DISTINCT COALESCE(a.cost_currency, 'GBP')) = 1"):
            costs[(r['steamid'], r['market_hash_name'])] = (r['cost'], r['cur'])
    finally:
        conn.close()
    rates, months, counts = {}, {}, {}
    for r in rows:
        m = time.strftime('%Y-%m', time.gmtime(r['ts']))
        mo = months.setdefault(m, {'month': m, 'in': 0.0, 'out': 0.0, 'sales': 0.0, 'cost': 0.0, 'profit': 0.0,
                                   'no_cost': 0, 'events': 0})
        mo['events'] += 1
        v = _gbp(r['amount'], r['currency'], rates)
        if v is not None:
            if v >= 0:
                mo['in'] += v
            else:
                mo['out'] -= v
        if r['kind'] == 'sell' and v is not None:
            for n in json.loads(r['items_out'] or '[]'):
                c = costs.get((r['steamid'], n)) or costs.get((None, n))
                if c is None:
                    mo['no_cost'] += 1
                    continue
                cv = _gbp(c[0], c[1], rates) or 0.0
                mo['sales'] += v
                mo['cost'] += cv
                mo['profit'] += v - cv
        if r['kind'] in ('buy', 'sell', 'trade'):
            for n in json.loads(r['items_in'] or '[]') + json.loads(r['items_out'] or '[]'):
                counts[n] = counts.get(n, 0) + 1
    for mo in months.values():
        for k in ('in', 'out', 'sales', 'cost', 'profit'):
            mo[k] = round(mo[k], 2)
    top = sorted(counts.items(), key=lambda x: (-x[1], x[0]))[:12]
    icons = _icon_rows([n for n, _ in top])
    value = _value_series(steamid)
    return {'months': [months[k] for k in sorted(months)], 'top': [{'name': n, 'count': c, 'icon': icons.get(n)}
                                                                     for n, c in top],
            'value': value, 'currency': 'GBP',
            'basis': {'profit': "Each sale's proceeds less that item's recorded cost (your workbook's, a trade's or an "
                                'estimate). A sale whose item has no cost is counted in no_cost, not in profit.',
                      'money': 'Market and marketplace purchases, sales and tokens, at the price they were paid.'}}


_VALUE = {}                   # {steamid: (when, series)}: the value line changes once a day
VALUE_TTL_S = 600


def _value_series(steamid):
    """The portfolio's value per day (price_history.portfolio_series, the
    slow part of graphs()), kept for VALUE_TTL_S."""
    from portfolio import price_history
    hit = _VALUE.get(steamid)
    if hit and time.time() - hit[0] < VALUE_TTL_S:
        return hit[1]
    try:
        from portfolio import dashboard
        value = price_history.portfolio_series(dashboard.chart_source(), 'all', steamid)
    except Exception:
        value = {'points': [], 'currency': None}
    _VALUE[steamid] = (time.time(), value)
    return value


def job():
    return rebuild()


from core import scheduler  # noqa: E402

scheduler.register('portfolio.timeline', 600, job)
