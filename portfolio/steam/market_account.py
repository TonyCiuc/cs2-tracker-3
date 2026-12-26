"""
steam/market_account.py -- your own Steam Market history, read with the QR
sign-in: what you SOLD (and what Steam paid you) and what you BOUGHT (the
cost of a holding). Read-only: nothing here lists, sells, buys or cancels.

VENDORED from Track2 steam/market_account.py @ 977c688 (see VENDORED.md).
Verbatim: EVENT_SOLD/EVENT_BOUGHT, PAGE_SIZE, PAGE_LIMIT, the currency table
(CURRENCIES, iso_currency), _currency, _name_of, parse_sales, parse_purchases.
Changed: fetch_sales_page() sends through steam/authfetch.py as (steam,
market) -- Steam-off, the wait, the hourly budget and the request log;
sync_sales() writes this app's market_sales / market_purchases tables.
Left behind: listings (X2), trade offers (X3), the wallet (X4).

Track2's measured notes, kept: `market/myhistory/?norender=1&count=&start=`
answers JSON {success, pagesize, total_count, start, assets, events,
purchases, listings}; event_type 3 = sold, 4 = bought, confirmed through
`steamid_purchaser`; a sale's payout is received_amount in
received_currencyid (minor units); paid_amount/currencyid is what the buyer
paid; the item name is in `assets` under the inventory context, looked up
across contexts; a purchase's inventory-context id is `asset.new_id`.
"""
import json
import time
import urllib.parse

from core import clock, db
from steam import authfetch

MYHISTORY_URL = 'https://steamcommunity.com/market/myhistory/'
FAMILY = 'market'

EVENT_SOLD = '3'
EVENT_BOUGHT = '4'
PAGE_SIZE = 50
# At most 8 pages (400 events) a read. Every read starts again at the newest
# page and stops at the first page it already knows; the older history is
# read once by steam/market_backfill.py.
PAGE_LIMIT = 8
# A Market currencyid is 2000 + Steam's own currency number (eCurrencyCode):
# 2001, 2002 and 2003 were seen for certain on the real account as USD, GBP
# and EUR, Steam's 1, 2 and 3. R22b: the rest come from Steam's own currency
# table (`currency_data`, strCode -> eCurrencyCode, in Steam's
# Scripts/BigPicture/base.js as mirrored verbatim by SteamDatabase/
# SteamTracking at commit 5f3d563, read 2026-09-30). Steam's 9000 (RMB) and
# 9001 (NXP) are not ISO codes and are left out, as is any id not listed:
# those are kept as Steam's own id ('steam:<id>') rather than guessed at, and
# market.fx never asks for a rate for one.
_STEAM_ECURRENCY = {
    'USD': 1, 'GBP': 2, 'EUR': 3, 'CHF': 4, 'RUB': 5, 'PLN': 6, 'BRL': 7, 'JPY': 8,
    'NOK': 9, 'IDR': 10, 'MYR': 11, 'PHP': 12, 'SGD': 13, 'THB': 14, 'VND': 15, 'KRW': 16,
    'TRY': 17, 'UAH': 18, 'MXN': 19, 'CAD': 20, 'AUD': 21, 'NZD': 22, 'CNY': 23, 'INR': 24,
    'CLP': 25, 'PEN': 26, 'COP': 27, 'ZAR': 28, 'HKD': 29, 'TWD': 30, 'SAR': 31, 'AED': 32,
    'ARS': 34, 'ILS': 35, 'BYN': 36, 'KZT': 37, 'KWD': 38, 'QAR': 39, 'CRC': 40, 'UYU': 41,
}
CURRENCIES = {str(2000 + n): code for code, n in _STEAM_ECURRENCY.items()}

def _currency(steam_id):
    return CURRENCIES.get(str(steam_id), f'steam:{steam_id}')


def iso_currency(stored):
    """A stored currency as an ISO code where Steam's table has one: a row
    stored before R22b as 'steam:2018' reads as 'UAH'. Anything else is
    returned as it is."""
    s = str(stored or '')
    if s.startswith('steam:'):
        return CURRENCIES.get(s[len('steam:'):], s)
    return s


def _name_of(assets, asset):
    """The item's market name. The purchase's own contextid is Steam's market
    context ("16"), not the one the assets map uses ("2"), so the id is looked
    up across the app's contexts."""
    app, aid = str((asset or {}).get('appid') or ''), str((asset or {}).get('id') or '')
    for ctx in ((assets or {}).get(app) or {}).values():
        hit = (ctx or {}).get(aid)
        if hit:
            return hit.get('market_hash_name') or hit.get('name')
    return None



# ── what you sold, and what you bought ───────────────────────────────────

def parse_sales(data, steamid):
    """A market-history page -> [{purchaseid, listingid, sold_ts, name,
    received_amount, received_currency, buyer_paid, buyer_currency}] for YOUR
    sales only. A row counts as a sale only when Steam's event_type says sold
    AND the purchaser is someone else; a failed or rolled-back sale is left
    out."""
    assets = data.get('assets') or {}
    purchases = data.get('purchases') or {}
    out = []
    for e in data.get('events') or []:
        if str(e.get('event_type')) != EVENT_SOLD:
            continue
        p = purchases.get(f"{e.get('listingid')}_{e.get('purchaseid')}")
        if not p or str(p.get('steamid_purchaser')) == str(steamid):
            continue
        if str(p.get('failed') or '0') != '0' or str(p.get('needs_rollback') or '0') != '0':
            continue
        sold_ts = int(p.get('time_sold') or e.get('time_event') or 0)
        if not sold_ts:
            continue
        out.append({
            'purchaseid': str(e.get('purchaseid')),
            'listingid': str(e.get('listingid')),
            'sold_ts': sold_ts,
            'market_hash_name': _name_of(assets, p.get('asset')),
            'received_amount': int(p.get('received_amount') or 0),
            'received_currency': _currency(p.get('received_currencyid')),
            'buyer_paid': int(p.get('paid_amount') or 0),
            'buyer_currency': _currency(p.get('currencyid')),
        })
    return out


def parse_purchases(data, steamid):
    """A market-history page -> [{purchaseid, listingid, asset_id, bought_ts,
    market_hash_name, paid_amount, paid_currency}] for YOUR purchases only --
    the counterpart to parse_sales(), reading the SAME already-fetched page
    (T2-C3, architecture review candidate 3, 2026-09-18). A row counts as a
    purchase only when Steam's event_type says bought AND you are the
    purchaser; a failed or rolled-back purchase is left out, same rule
    parse_sales() applies. paid_amount/paid_currency is kept exactly as
    Steam reported it -- never converted here; see
    portfolio/tokens.py's _price_correct_from_purchases() for where FX
    conversion (when paid_currency isn't GBP) happens, at suggestion time,
    not at ingest.

    asset_id is the purchase's `asset.new_id` -- NOT `asset.id` (that's the
    market-context id, contextid "16"; new_id/new_contextid "2" is the
    inventory-context id Steam re-assigns once the purchase lands in the
    inventory, the same one a real inventory scan -- and so
    new_item_queue.asset_id -- would see). See db.py's own note on
    steam_market_purchases for the same reasoning and its verification
    caveat."""
    assets = data.get('assets') or {}
    purchases = data.get('purchases') or {}
    out = []
    for e in data.get('events') or []:
        if str(e.get('event_type')) != EVENT_BOUGHT:
            continue
        p = purchases.get(f"{e.get('listingid')}_{e.get('purchaseid')}")
        if not p or str(p.get('steamid_purchaser')) != str(steamid):
            continue
        if str(p.get('failed') or '0') != '0' or str(p.get('needs_rollback') or '0') != '0':
            continue
        bought_ts = int(p.get('time_sold') or e.get('time_event') or 0)
        if not bought_ts:
            continue
        asset = p.get('asset') or {}
        out.append({
            'purchaseid': str(e.get('purchaseid')),
            'listingid': str(e.get('listingid')),
            'asset_id': str(asset.get('new_id')) if asset.get('new_id') else None,
            'bought_ts': bought_ts,
            'market_hash_name': _name_of(assets, p.get('asset')),
            'paid_amount': int(p.get('paid_amount') or 0),
            'paid_currency': _currency(p.get('currencyid')),
        })
    return out


def fetch_sales_page(steamid, start=0, count=PAGE_SIZE):
    """(ok, data, reason) for one page; `message` on a held request."""
    url = MYHISTORY_URL + '?' + urllib.parse.urlencode({'norender': 1, 'count': count, 'start': start})
    r = authfetch.get(steamid, url, FAMILY, needs='community', timeout=45)
    ok, body, reason = r
    if not ok:
        return False, None, reason
    try:
        data = json.loads(body.decode('utf-8', errors='replace'))
    except ValueError:
        return False, None, 'unexpected_reply'
    if not isinstance(data, dict) or data.get('success') is False:
        return False, None, 'unexpected_reply'
    return True, data, None


def store_rows(conn, steamid, sales, bought):
    """INSERT OR IGNORE: a row already stored is never changed. -> (new sales, new purchases)."""
    now = int(clock.now())
    new_s = new_p = 0
    for s in sales:
        cur = conn.execute(
            'INSERT OR IGNORE INTO market_sales (steamid, purchaseid, listingid, sold_ts, market_hash_name, '
            'received_amount, received_currency, buyer_paid, buyer_currency, fetched_ts) VALUES (?,?,?,?,?,?,?,?,?,?)',
            (steamid, s['purchaseid'], s['listingid'], s['sold_ts'], s['market_hash_name'],
             s['received_amount'], s['received_currency'], s['buyer_paid'], s['buyer_currency'], now))
        new_s += cur.rowcount or 0
    for pu in bought:
        cur = conn.execute(
            'INSERT OR IGNORE INTO market_purchases (steamid, purchaseid, listingid, asset_id, bought_ts, '
            'market_hash_name, paid_amount, paid_currency, fetched_ts) VALUES (?,?,?,?,?,?,?,?,?)',
            (steamid, pu['purchaseid'], pu['listingid'], pu['asset_id'], pu['bought_ts'],
             pu['market_hash_name'], pu['paid_amount'], pu['paid_currency'], now))
        new_p += cur.rowcount or 0
    return new_s, new_p


def sync_sales(steamid, max_pages=PAGE_LIMIT):
    """The daily read: the newest pages, stopping at the first page with
    nothing new. -> {ok, stored, seen, pages, reason, purchases_stored,
    purchases_seen}. Never raises for a Steam problem."""
    stored = seen = pages = purchases_stored = purchases_seen = 0
    reason = None
    for page in range(max_pages):
        ok, data, reason = fetch_sales_page(steamid, start=page * PAGE_SIZE)
        if not ok:
            break
        pages += 1
        from steam import icons
        icons.harvest(data.get('assets'))            # the pictures phase (1.5.0): this page's pictures, no extra request
        sales = parse_sales(data, steamid)
        bought = parse_purchases(data, steamid)
        seen += len(sales)
        purchases_seen += len(bought)
        conn = db.connect()
        try:
            with conn:
                new_s, new_p = store_rows(conn, steamid, sales, bought)
        finally:
            conn.close()
        stored += new_s
        purchases_stored += new_p
        events_here = data.get('events') or []
        if not events_here or ((sales or bought) and new_s == 0 and new_p == 0) or                 (page + 1) * PAGE_SIZE >= int(data.get('total_count') or 0):
            break
    return {'ok': reason is None, 'stored': stored, 'seen': seen, 'pages': pages, 'reason': reason,
            'purchases_stored': purchases_stored, 'purchases_seen': purchases_seen}


def counts(steamid=None):
    conn = db.connect()
    try:
        q = ' WHERE steamid=?' if steamid else ''
        a = (steamid,) if steamid else ()
        return {'purchases': conn.execute('SELECT COUNT(*) FROM market_purchases' + q, a).fetchone()[0],
                'sales': conn.execute('SELECT COUNT(*) FROM market_sales' + q, a).fetchone()[0]}
    finally:
        conn.close()
