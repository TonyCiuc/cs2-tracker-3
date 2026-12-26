"""steam/inv_history.py -- Steam's own inventory history: the signed-in page
steamcommunity.com/profiles/<id>/inventoryhistory/, which says WHY items
arrived or left (traded, trade-up, moved to a Storage Unit, unboxed, ...).

VENDORED from Track2 steam/history.py @ 977c688 (see VENDORED.md).
Verbatim: HISTORY_URL, APP_CS2, PAGE_LIMIT, the row/description/date/group/
name regexes, _KINDS, EXPLANATIONS, classify(), _text(), parse_when(),
parse_page(), _dedup_key().
Changed: fetch_page() sends through steam/authfetch.py as (steam,
invhistory), so Steam-off, waits, the budget and the request log apply;
sync_history() writes this app's `inv_events` table and reports a held read;
explanations_for() is replaced by portfolio/history.py's classifier, which
matches by name and time against each copy's own window.

Track2's measured notes, kept: rows are `tradehistoryrow`; an asset id
exists only on the "+" side, never on the "-" side, so a departure is matched
by NAME and TIME; no Market SALE appears in inventory history (sales come
from the Market history); times are the account's local time.
"""
import hashlib
import html
import json
import re
import time
import urllib.parse

from core import clock, db
from steam import authfetch

FAMILY = 'invhistory'
HISTORY_URL = 'https://steamcommunity.com/profiles/{steamid}/inventoryhistory/'
APP_CS2 = '730'
PAGE_LIMIT = 6

_ROW_RE = re.compile(r'<div class="tradehistoryrow">(.*?)(?=<div class="tradehistoryrow">|$)', re.S)
_DESC_RE = re.compile(r'tradehistory_event_description[^>]*>(.*?)</div>', re.S)
_WHEN_RE = re.compile(r'tradehistory_date">(.*?)<div class="tradehistory_timestamp">(.*?)</div>', re.S)
_GROUP_RE = re.compile(r'tradehistory_items_plusminus">([+-])</div>(.*?)(?=<div class="tradehistory_items |$)', re.S)
_NAME_RE = re.compile(r'history_item_name[^>]*>(.*?)</span>', re.S)
_TAG_RE = re.compile(r'<[^>]+>')

_KINDS = (
    ('crafted', 'trade_up'),
    ('moved to storage unit', 'storage_unit'),
    ('retrieved from storage unit', 'storage_return'),
    ('you traded with', 'trade'),
    ('traded', 'trade'),
    ('unlocked a container', 'container_opened'),
    ('unsealed', 'container_opened'),
    ('used', 'used'),
    ('sticker applied', 'sticker_change'),
    ('sticker removed', 'sticker_change'),
    ('you purchased an item on the community market', 'market_purchase'),
    ('purchased from the store', 'store_purchase'),
    ('purchased from arms dealer', 'store_purchase'),
    ('earned a new rank and got a drop', 'game_drop'),
)

EXPLANATIONS = {
    'trade': 'traded away',
    'trade_up': 'used in a trade-up contract',
    'storage_unit': 'moved into a Storage Unit',
    'container_opened': 'opened',
    'used': 'used up',
    'sticker_change': 'applied to a weapon (or scraped off it)',
    'market_purchase': 'bought on the Community Market',
    'store_purchase': 'bought from the store',
    'game_drop': 'a game drop',
    'storage_return': 'taken out of a Storage Unit',
    'other': None,
}


def classify(description):
    """Steam's wording -> a kind. 'other' keeps the wording for the reader."""
    text = (description or '').strip().lower()
    for prefix, kind in _KINDS:
        if text.startswith(prefix):
            return kind
    return 'other'


def _text(html):
    return _TAG_RE.sub('', re.sub(r'\s+', ' ', html or '')).strip()


def parse_when(date_text, time_text):
    """'9 Sep, 2026' + '12:06am' -> epoch seconds. None when Steam changes the
    format.

    2 Nov 2026: Steam renders this page in US Pacific time (it gets no
    timezone from us), not the Pi's local time as Track2 assumed. Proven on
    the live data: a Market purchase at 02:15:45 UTC shows as 19:15 the day
    before (PDT, -7 h) and one at 14:07:27 UTC as 06:07 (PST, -8 h, after the
    US clocks went back at 02:00 PDT on 1 Nov). So the wall clock is placed
    in America/Los_Angeles (core/db.STEAM_HISTORY_TZ), daylight saving and all."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from core.db import STEAM_HISTORY_TZ
    stamp = f"{(date_text or '').strip()} {(time_text or '').strip()}".strip()
    for fmt in ('%d %b, %Y %I:%M%p', '%d %B, %Y %I:%M%p', '%d %b %Y %I:%M%p', '%b %d, %Y %I:%M%p',
                '%B %d, %Y %I:%M%p'):
        try:
            wall = datetime.strptime(stamp, fmt)
        except ValueError:
            continue
        return int(wall.replace(tzinfo=ZoneInfo(STEAM_HISTORY_TZ)).timestamp())
    return None


def parse_page(html):
    """The page's rows -> [{event_ts, kind, description, items_out, items_in}],
    newest first, exactly as Steam lists them."""
    events = []
    for row in _ROW_RE.findall(html or ''):
        desc_m = _DESC_RE.search(row)
        description = _text(desc_m.group(1)) if desc_m else ''
        when_m = _WHEN_RE.search(row)
        event_ts = parse_when(_text(when_m.group(1)), _text(when_m.group(2))) if when_m else None
        sides = {'+': [], '-': []}
        for sign, chunk in _GROUP_RE.findall(row):
            sides[sign].extend(_text(n) for n in _NAME_RE.findall(chunk))
        if not description and not sides['+'] and not sides['-']:
            continue
        events.append({'event_ts': event_ts, 'kind': classify(description), 'description': description,
                       'items_out': sides['-'], 'items_in': sides['+']})
    return events


def _dedup_key(steamid, event):
    raw = json.dumps([steamid, event['event_ts'], event['description'],
                      event['items_out'], event['items_in']], sort_keys=True)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:32]


# ── reading Steam (rewritten onto steam/authfetch.py) ────────────────────

def fetch_page(steamid, cursor=None):
    """One page -> (ok, data, reason, message)."""
    params = {'ajax': '1', 'app[]': APP_CS2}
    for k, v in (cursor or {}).items():
        params[f'cursor[{k}]'] = v
    url = HISTORY_URL.format(steamid=steamid) + '?' + urllib.parse.urlencode(params)
    r = authfetch.get(steamid, url, FAMILY)
    ok, body, reason = r
    if not ok:
        return False, None, reason, r.message
    try:
        data = json.loads(body.decode('utf-8', errors='replace'))
    except ValueError:
        return False, None, 'unexpected_reply', None
    if not isinstance(data, dict) or not data.get('success'):
        return False, None, 'session_expired', None
    from steam import icons
    icons.harvest(data.get('descriptions'))          # the pictures phase (1.5.0): items that came and went
    return True, data, None, None


def store_events(steamid, events):
    """INSERT OR IGNORE events (dedup by Track2's key). -> how many were new."""
    now = int(clock.now())
    new = 0
    conn = db.connect()
    try:
        with conn:
            for e in events:
                if not e.get('event_ts'):
                    continue
                cur = conn.execute(
                    'INSERT OR IGNORE INTO inv_events (steamid, event_ts, kind, description, items_out, items_in, '
                    'dedup_key, fetched_ts) VALUES (?,?,?,?,?,?,?,?)',
                    (steamid, e['event_ts'], e['kind'], e['description'], json.dumps(e['items_out']),
                     json.dumps(e['items_in']), _dedup_key(steamid, e), now))
                new += cur.rowcount or 0
    finally:
        conn.close()
    return new


def sync_history(steamid, max_pages=PAGE_LIMIT):
    """Read the newest pages and store anything new, stopping at the first
    page that is all known. -> {ok, stored, seen, pages, reason, message}."""
    stored = seen = pages = undated = 0
    newest = None
    cursor, reason, message = None, None, None
    for _ in range(max_pages):
        ok, data, reason, message = fetch_page(steamid, cursor)
        if not ok:
            break
        pages += 1
        events = parse_page(data.get('html') or '')
        seen += len(events)
        undated += sum(1 for e in events if not e.get('event_ts'))
        newest = max([newest or 0] + [e['event_ts'] for e in events if e.get('event_ts')]) or None
        new_here = store_events(steamid, events)
        stored += new_here
        cursor = data.get('cursor')
        if not cursor or (events and new_here == 0):
            break
    out = {'ok': reason is None, 'stored': stored, 'seen': seen, 'pages': pages, 'reason': reason,
           'message': message, 'undated': undated, 'newest': newest}
    _remember(steamid, out)
    return out


LAST_KEY = 'invhistory.last.%s'


def _remember(steamid, out):
    """2 Nov 2026: each read's outcome is kept per account (Settings -> Steam
    accounts shows it) and a read that failed, or found rows it could not
    date, is logged: before, a failure was dropped and nobody saw that one
    account's history had stored nothing for a week."""
    from core import redact
    db.set_setting(LAST_KEY % steamid, json.dumps({'at': int(clock.now()), **{k: out.get(k) for k in (
        'ok', 'stored', 'seen', 'pages', 'reason', 'undated', 'newest')}}))
    if not out['ok'] or out['undated'] or (out['pages'] and not out['seen']):
        redact.log('STEAM', f"inventory history …{steamid[-4:]}: {out['reason'] or 'read'}; pages {out['pages']}, "
                            f"events {out['seen']}, new {out['stored']}, undated {out['undated']}")
    elif out['ok']:
        # 3 Nov 2026: reddead70000's reads answered 200 and stored nothing after
        # 26 Oct though trades were accepted after; the newest row Steam showed
        # is now kept and logged, so the next look says what Steam sent
        redact.log('STEAM', f"inventory history …{steamid[-4:]}: pages {out['pages']}, events {out['seen']}, "
                            f"new {out['stored']}, newest row "
                            f"{time.strftime('%d %b %H:%M', time.localtime(newest)) if (newest := out.get('newest')) else 'none'}")


def last_read(steamid):
    try:
        return json.loads(db.get_setting(LAST_KEY % steamid) or 'null')
    except ValueError:
        return None


def events(steamid=None, since=None):
    conn = db.connect()
    try:
        q, args = 'SELECT * FROM inv_events WHERE 1=1', []
        if steamid:
            q += ' AND steamid=?'
            args.append(steamid)
        if since:
            q += ' AND event_ts>=?'
            args.append(since)
        # Times are to the minute, so ties are common (two cases opened in one
        # minute). id breaks them in the order the events were stored: callers
        # number same-minute events by position, and that must not shuffle.
        rows = conn.execute(q + ' ORDER BY event_ts DESC, id ASC', args).fetchall()
    finally:
        conn.close()
    # v1.1: Steam HTML-escapes names on the page ("Lil&#x27; Squirt") and the
    # vendored parser keeps them as sent; unescape on the way out so they match
    # the inventory's names (stored rows and dedup keys stay as they are).
    def names(raw):
        return [html.unescape(n) for n in json.loads(raw)]
    return [{'steamid': r['steamid'], 'event_ts': r['event_ts'], 'kind': r['kind'],
             'description': html.unescape(r['description'] or ''),
             'items_out': names(r['items_out']), 'items_in': names(r['items_in'])} for r in rows]
