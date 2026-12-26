"""portfolio/older_sales.py -- Steam Market sales from before an account's
first inventory read that no copy matched (slice 9c, owner 2026-10-01).

No read saw those copies, so nothing can match them; they are history, not
something wrong. the owner's data rule still holds (never silently dropped), so
they are LISTED: one collapsed "Older sales" list with the count in its
header, paged, never one flag each (there can be hundreds).

Worked out from `market_sales` already read (the daily read and the paced
older-history read); this module sends nothing anywhere. A sale after the
first read that no copy matched is still a flag (`orphan_sale`,
portfolio/flags.py). An account with no inventory read yet has no "first
read" to be older than, so it lists nothing until its first read.
"""
import json

from core import db
from steam import market_account

PAGE = 50
MAX_PAGE = 200


def _windows(conn):
    from portfolio import flags
    return flags._read_windows(conn)


def _all(conn):
    windows = _windows(conn)
    claimed = {json.loads(r['evidence'] or '{}').get('purchaseid') for r in conn.execute(
        "SELECT evidence FROM inventory_changes WHERE change='gone' AND cls='sold' AND status!='returned'")}
    out = []
    for s in conn.execute('SELECT * FROM market_sales ORDER BY sold_ts DESC, id DESC'):
        w = windows.get(s['steamid'])
        if not w or s['sold_ts'] > w[0] or s['purchaseid'] in claimed:
            continue
        out.append({'steamid': s['steamid'], 'purchaseid': s['purchaseid'], 'name': s['market_hash_name'],
                    'at': s['sold_ts'], 'payout': round(s['received_amount'] / 100.0, 2),
                    'currency': market_account.iso_currency(s['received_currency'])})
    return out


def listing(offset=0, limit=PAGE):
    """{count, totals: [{currency, amount}], items (one page, newest first),
    offset, limit, next_offset (None on the last page)}."""
    offset = max(0, int(offset or 0))
    limit = max(1, min(MAX_PAGE, int(limit or PAGE)))
    conn = db.connect()
    try:
        rows = _all(conn)
    finally:
        conn.close()
    sums = {}
    for r in rows:
        sums[r['currency']] = sums.get(r['currency'], 0) + round(r['payout'] * 100)
    nxt = offset + limit
    return {'count': len(rows), 'totals': [{'currency': c, 'amount': round(v / 100.0, 2)} for c, v in sorted(sums.items())],
            'items': rows[offset:nxt], 'offset': offset, 'limit': limit,
            'next_offset': nxt if nxt < len(rows) else None}
