"""portfolio/history.py -- inventory history and what explains each change.

Every COMPLETE inventory read after an account's first one is compared with
the copies already linked (portfolio/holdings.py): an asset id that is no
longer there is a copy that has GONE, a new asset id is a copy that has
ARRIVED. Each becomes one `inventory_changes` row, per account, by asset id.
The first complete read is the baseline: nothing in it is a change.

The classifier (pure functions, strongest evidence first; Track2's
`steam/history.py` explanations and the onboarding note's §4 table):

  gone copy
    sold         a Steam Market sale of that name, by that account, since
                 the copy was last seen (Steam's payout, already net of fee)
    traded       Steam's inventory history: "Traded" with the name leaving
    trade_up     Steam's inventory history: "Crafted" (a trade-up contract)
    storage      Steam's inventory history: "Moved to Storage Unit"
    used         Steam's inventory history: a case or capsule opened (and
                 the key used on it), a sticker applied or scraped, or an
                 item used up (slice 9b, owner 2026-10-01: its own group)
    unexplained  nothing above (Steam's own words kept when it said
                 something the app does not know)
  arrived copy
    purchase     its asset id is a Steam Market purchase (costed by
                 portfolio/corrections.py)
    token        its asset id is a token redemption (costed likewise)
    no_cost      anything else: a drop, an unboxing, a trade, ...
  never seen     a Market purchase whose copy no read has ever seen and that
                 was not sold since: defaults to Storage (one tap).

Departing items in Steam's inventory history carry no asset id (Track2
measured 0 of 227), so history events match by NAME and TIME: an event
counts for a copy when it falls between the copy's last sighting and the
read that noticed it (with MATCH_SLACK of clock/timezone skew either side),
the closest first, and each listed item explains one copy only.

Storage moves change no money, so a Storage explanation from Steam's own
history is acknowledged by itself, with Undo. Everything else waits for a
tap (portfolio/confirmations.py).
"""
MATCH_SLACK = 12 * 3600

GONE_CLASSES = ('sold', 'traded', 'trade_up', 'storage', 'used', 'unexplained')
ARRIVED_CLASSES = ('purchase', 'token', 'no_cost')
_EVENT_CLASS = {'trade': 'traded', 'trade_up': 'trade_up', 'storage_unit': 'storage',
                'container_opened': 'used', 'sticker_change': 'used', 'used': 'used'}


def _window(c):
    lo = (c.get('last_seen_at') or c['noticed_at']) - MATCH_SLACK
    return lo, c['noticed_at'] + MATCH_SLACK


def classify_departures(gone, sales, events):
    """gone: [{id, steamid, name, last_seen_at, noticed_at}]; sales: [{steamid,
    name, sold_ts, received_amount, received_currency, purchaseid}]; events:
    [{steamid, event_ts, kind, description, items_out, items_in}].
    -> {id: {'cls', 'evidence'}}"""
    out = {}
    used_sales = set()
    # slots: one per listed departing item of each event
    slots = [[e, list(e.get('items_out') or [])] for e in events]
    for c in sorted(gone, key=lambda c: (c['noticed_at'], c['id'])):
        lo, hi = _window(c)
        mid = c['noticed_at']
        cands = [(abs(s['sold_ts'] - mid), i) for i, s in enumerate(sales)
                 if i not in used_sales and s['steamid'] == c['steamid'] and s['name'] == c['name']
                 and lo <= s['sold_ts'] <= hi]
        if cands:
            i = min(cands)[1]
            used_sales.add(i)
            s = sales[i]
            out[c['id']] = {'cls': 'sold', 'evidence': {
                'source': 'market_sale', 'purchaseid': s['purchaseid'], 'at': s['sold_ts'],
                'payout': round(s['received_amount'] / 100.0, 2), 'currency': s['received_currency']}}
            continue
        hits = [(abs(e['event_ts'] - mid), n, slot) for n, slot in enumerate(slots)
                for e in [slot[0]] if e['steamid'] == c['steamid'] and lo <= e['event_ts'] <= hi
                and c['name'] in slot[1]]
        if not hits:
            out[c['id']] = {'cls': 'unexplained', 'evidence': {'source': None}}
            continue
        # a known class first, then the closest
        hits.sort(key=lambda h: (h[2][0]['kind'] not in _EVENT_CLASS, h[0], h[1]))
        e, names = hits[0][2]
        names.remove(c['name'])
        cls = _EVENT_CLASS.get(e['kind'], 'unexplained')
        out[c['id']] = {'cls': cls, 'evidence': {'source': 'inventory_history', 'kind': e['kind'],
                                                  'steam_says': e['description'], 'at': e['event_ts'],
                                                  'matched_by': 'name and time'}}
    return out


def classify_arrivals(arrived, purchases, tokens, events):
    """arrived: [{id, steamid, asset_id, name, last_seen_at, noticed_at}];
    purchases / tokens: {(steamid, asset_id)}. -> {id: {'cls', 'evidence'}}"""
    out = {}
    slots = [[e, list(e.get('items_in') or [])] for e in events]
    for c in sorted(arrived, key=lambda c: (c['noticed_at'], c['id'])):
        key = (c['steamid'], c['asset_id'])
        if key in purchases:
            out[c['id']] = {'cls': 'purchase', 'evidence': {'source': 'market_purchase'}}
            continue
        if key in tokens:
            out[c['id']] = {'cls': 'token', 'evidence': {'source': 'token_redemption'}}
            continue
        lo, hi = _window(c)
        hits = [(abs(s[0]['event_ts'] - c['noticed_at']), n, s) for n, s in enumerate(slots)
                if s[0]['steamid'] == c['steamid'] and lo <= s[0]['event_ts'] <= hi and c['name'] in s[1]]
        ev = {'source': None}
        if hits:
            e, names = min(hits, key=lambda h: (h[0], h[1]))[2]
            names.remove(c['name'])
            ev = {'source': 'inventory_history', 'kind': e['kind'], 'steam_says': e['description'],
                  'at': e['event_ts'], 'matched_by': 'name and time'}
        out[c['id']] = {'cls': 'no_cost', 'evidence': ev}
    return out


# ── Stored history ───────────────────────────────────────────────────────

def changes(steamid=None, status=None):
    """The recorded changes, newest first, evidence decoded."""
    import json
    from core import db
    conn = db.connect()
    try:
        q, args = 'SELECT * FROM inventory_changes WHERE 1=1', []
        if steamid:
            q += ' AND steamid=?'
            args.append(steamid)
        if status:
            q += ' AND status=?'
            args.append(status)
        rows = conn.execute(q + ' ORDER BY noticed_at DESC, id', args).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        d = dict(r)
        d['evidence'] = json.loads(d['evidence']) if d['evidence'] else None
        out.append(d)
    return out
