"""steam/trade_history.py -- optional: Steam's trade history with your own
Steam Web API key (v1.2 step 7).

GET https://api.steampowered.com/IEconService/GetTradeHistory/v1/ is a
documented Steam Web API method (partner.steamgames.com/doc/webapi/IEconService:
key, max_trades, start_after_time, start_after_tradeid, navigating_back,
get_descriptions, language, include_failed, include_total), but its reply
fields are not listed there. The parser below reads the shape of a sample
(tests/fixtures/steam/trade_history.json) and the manifest marks it
`documented: false` (marketplaces/manifests/steam.json, capabilities.trades).

What it is used for, nothing else:
  * the exact time of each trade a copy left in ("Sold on CSFloat?" shows it)
  * the asset id a copy got when it was delivered to you (assets_received
    new_assetid), so a marketplace purchase can match the copy you hold
  * v1.3.1 (owner): the trade's `tradeid` is KEPT (steam_trades.tradeid):
    a Waxpeer purchase whose trade_id is that tradeid and whose item_id is
    that trade's assets_received assetid is "linked by trade ID"
    (portfolio/origins.py); `time_init` of a received trade ranks a
    same-item suggestion (portfolio/venues.py). Still `documented: false`.

Per account since 2 Nov 2026 (sync_account): each account's own access, as
steam/trade_offers.py asks GetTradeOffers: the Web API key for the account it
belongs to, else the account's web sign-in (only while "Read my signed-in
Steam pages by themselves" is on, or a button). The key is stored like the
marketplace keys (in <data>/secrets/, never the DB, never a reply), goes only
in the documented `key` parameter; core/redact.py hides `key` and
`access_token` in every log line. Read every 30 min, newest page first; held
in Steam-off. Each read's outcome is kept per account (last_read).
"""
import re
import urllib.parse

from core import clock, db, fetch_mode, http, redact, scheduler, vault as secrets

FILE = 'steam_web_api_key.json'
SOURCE, FAMILY = 'steam_webapi', 'trades'
URL = 'https://api.steampowered.com/IEconService/GetTradeHistory/v1/'
EVERY_S = 30 * 60       # the Web API (100,000 a day documented); an accepted offer also asks at once


class KeyProblem(ValueError):
    """Safe to show."""


def get_key():
    k = secrets.read_json(FILE).get('key')
    return k if isinstance(k, str) and k else None


def save_key(text):
    k = str(text or '').strip()
    if not k:
        raise KeyProblem('Paste your Steam Web API key.')
    if len(k) > 128 or re.search(r'\s', k):
        raise KeyProblem("That doesn't look like a key (spaces, or far too long).")
    secrets.write_json(FILE, {'key': k})
    db.set_setting('steam_webapi.last_error', '')


def remove_key():
    secrets.write_json(FILE, {})


def status():
    from steam import accounts
    last = db.get_setting('steam_webapi.last_read')
    return {'saved': get_key() is not None, 'last_read': int(last) if last else None,
            'last_error': db.get_setting('steam_webapi.last_error') or None,
            'accounts': {sid: last_read(sid) for sid in accounts.active_steamids()}}


def parse(data):
    """The reply -> [(tradeid, asset_id, direction, new_asset_id, time_init, status, partner)]."""
    out = []
    trades = ((data or {}).get('response') or {}).get('trades') if isinstance(data, dict) else None
    for t in trades if isinstance(trades, list) else []:
        if not isinstance(t, dict):
            continue
        for direction, field in (('given', 'assets_given'), ('received', 'assets_received')):
            for a in t.get(field) or []:
                if not isinstance(a, dict) or a.get('assetid') is None or t.get('tradeid') is None:
                    continue
                out.append((str(t['tradeid']), str(a['assetid']), direction,
                            str(a['new_assetid']) if a.get('new_assetid') is not None else None,
                            int(t['time_init']) if str(t.get('time_init', '')).isdigit() else None,
                            t.get('status'),
                            str(t['steamid_other']) if str(t.get('steamid_other') or '').isdigit() else None))
    return out


PAGES = 5               # newest first, 100 a page: a read stops at the first page it already has
LAST_KEY = 'trade_history.last.%s'


def _ask(params):
    """One page. -> (reply dict or None, message or None)"""
    r = http.request(SOURCE, FAMILY, 'GET', URL + '?' + urllib.parse.urlencode(params), budgeted=False)
    data = r.json() if r.ok else None
    if not r.ok or not isinstance(data, dict) or not isinstance(data.get('response'), dict):
        msg = r.reason or f"Steam answered {r.status or 'nothing'}"
        if r.status in (401, 403):
            msg += ' (the sign-in or key was refused)'
        elif r.ok:
            msg = 'Steam answered something that is not a trade history'
        return None, msg
    return data, None


def _store(rows, steamid, now):
    conn = db.connect()
    try:
        with conn:
            return sum(conn.execute(
                'INSERT OR IGNORE INTO steam_trades (tradeid, asset_id, direction, new_asset_id, time_init, status, '
                'fetched_at, steamid, partner) VALUES (?,?,?,?,?,?,?,?,?)',
                (*row[:6], now, steamid, row[6])).rowcount for row in rows)
    finally:
        conn.close()


def sync_account(steamid, by_button=False, now=None):
    """2 Nov 2026 (the trade-detection round): one account's newest trades,
    asked with that account's own access (trade_offers._auth: the Web API key
    for the account it belongs to, else the account's web sign-in, which
    GetTradeOffers has used every 2 minutes since 19 Oct), newest page first
    and back until a page it already has.

    Before, one key was read for "the" account (which one was never known:
    steam_webapi.owner was unset on the Pi), from start_after_time = the
    newest stored trade, which pages BACKWARDS (Steam: "the time of the last
    trade shown on the previous page"), so no new trade could ever have come;
    live it stored 0 trades in 4 reads a day, and said nothing.
    -> {ok, stored, trades, total, how} or {ok: False, message}"""
    from steam import trade_offers
    now = int(clock.now() if now is None else now)
    off = fetch_mode.off_message()
    if off:
        return {'ok': False, 'message': off}
    auth, how = trade_offers._auth(steamid, by_button)
    if auth is None:
        return {'ok': False, 'message': how, 'held': True}
    params = {**auth, 'max_trades': '100', 'get_descriptions': '1', 'include_failed': '0', 'include_total': '1',
              'language': 'english'}
    stored = seen = 0
    total = None
    for _ in range(PAGES):
        data, msg = _ask(params)
        if data is None:
            _remember(steamid, {'ok': False, 'how': how, 'message': redact.redact_text(msg), 'stored': stored})
            return {'ok': False, 'message': msg, 'how': how}
        resp = data['response']
        total = resp.get('total_trades', total)
        from steam import icons
        icons.harvest(resp.get('descriptions'))      # the pictures phase (1.5.0)
        trades = [t for t in resp.get('trades') or [] if isinstance(t, dict)]
        rows = parse(data)
        seen += len(trades)
        new = _store(rows, steamid, now)
        stored += new
        if not resp.get('more') or not trades or new < len(rows):     # a known trade: caught up
            break
        last = trades[-1]
        params = {**params, 'start_after_time': str(last.get('time_init') or ''),
                  'start_after_tradeid': str(last.get('tradeid') or '')}
    res = {'ok': True, 'stored': stored, 'trades': seen, 'total': total, 'how': how}
    _remember(steamid, res)
    return res


def _remember(steamid, res):
    import json
    db.set_setting(LAST_KEY % steamid, json.dumps({'at': int(clock.now()), **res}))
    if res.get('ok'):
        db.set_setting('steam_webapi.last_read', int(clock.now()))
        db.set_setting('steam_webapi.last_error', '')
    else:
        db.set_setting('steam_webapi.last_error', redact.redact_text(res.get('message') or ''))
        redact.log('STEAM', f"trade history …{steamid[-4:]}: {res.get('message')}")


def last_read(steamid):
    import json
    try:
        return json.loads(db.get_setting(LAST_KEY % steamid) or 'null')
    except ValueError:
        return None


def sync(now=None, by_button=False):
    """Every active account's newest trades. -> {ok, stored, accounts}"""
    from steam import accounts
    out = [{'steamid': sid, **sync_account(sid, by_button=by_button, now=now)} for sid in accounts.active_steamids()]
    return {'ok': any(r.get('ok') for r in out) or not out, 'stored': sum(r.get('stored') or 0 for r in out),
            'accounts': out}


def trade_times():
    """{asset id given: trade time} for portfolio/confirmations.py."""
    conn = db.connect()
    try:
        return {r['asset_id']: r['time_init'] for r in conn.execute(
            "SELECT asset_id, time_init FROM steam_trades WHERE direction='given'")}
    finally:
        conn.close()


def job():
    return sync()


scheduler.register('steam.trade_history', EVERY_S, job)
