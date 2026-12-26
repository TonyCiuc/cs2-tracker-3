"""steam/trade_offers.py -- trade offer alerts (full build, Step 5, 19 Oct 2026).

Every 2 minutes, for each signed-in account, Steam's documented Web API method
IEconService/GetTradeOffers (partner.steamgames.com/doc/webapi/IEconService:
get_sent_offers, get_received_offers, get_descriptions, active_only,
time_historical_cutoff) is asked for the account's offers, with:

  * an access token from the account's web sign-in (the steamLoginSecure
    cookie carries it), only while "Read my signed-in Steam pages by
    themselves" is on (steam/authfetch.signed_in_auto: Steam's Subscriber
    Agreement 4.C; a person pressing "Check now" always may); or
  * the Steam Web API key steam/trade_history.py uses, for the one account it
    belongs to (Settings says which: steam_webapi.owner).

The calls go to api.steampowered.com as source 'steam_webapi' (the Web API's
own documented limit is 100,000 calls a day), not the hourly Steam community
budget the price reads share. Live on 19 Oct, with that budget at its floor of
30 an hour, two accounts every 2 minutes used 20 of it by 16:20 and then waited
out the rest of each hour, so owner moved them back here.

Offers are kept in trade_offers. An alert (portfolio/alerts.py) for:
  * a new incoming offer: both sides priced (marketplaces/best.py), with
    "Open trade on Steam" (https://steamcommunity.com/tradeoffer/<id>/);
  * a change of state (accepted, declined, countered, expired, canceled, in
    escrow);
  * "tradable now" once an escrow end date (escrow_end_date) or a copy's GC
    trade-protection date (tradable_after, from a Storage Units read) passes:
    one alert per account per day, however many copies it frees. (The web
    inventory's owner descriptions are not read for this: their date is
    free text, and the GC gives the same date as a number.)

Nothing here declines or sends an offer. From 1 Nov 2026 one thing can accept
one: a gift (you give nothing), on an account switched on in Settings (see
"gifts accepted by themselves" below).
"""
import json
import threading
import urllib.parse

from core import clock, db, http, ratelimit, redact, scheduler

URL = 'https://api.steampowered.com/IEconService/GetTradeOffers/v1/'
SOURCE, FAMILY = 'steam_webapi', 'trade_offers'
EVERY_S = 120
OFFER_URL = 'https://steamcommunity.com/tradeoffer/{id}/'
INVENTORY_URL = 'https://steamcommunity.com/profiles/{sid}/inventory/'
STEAMID_BASE = 76561197960265728
OWNER_KEY = 'steam_webapi.owner'
WATCH_KEY = 'trade.tradable_watch'      # {"<steamid>:<asset id>": [name, ts]}
# ETradeOfferState (developer.valvesoftware.com/wiki/Steam_Web_API/IEconService)
STATES = {1: 'invalid', 2: 'active', 3: 'accepted', 4: 'countered', 5: 'expired', 6: 'canceled', 7: 'declined',
          8: 'invalid items', 9: 'waiting for confirmation', 10: 'canceled by Steam Guard', 11: 'in escrow'}
ALERT_STATES = (3, 4, 5, 6, 7, 8, 10, 11)

ratelimit.register(SOURCE, 600, 3600)    # our own cap, far under the documented 100,000 a day


def _now():
    return int(clock.now())


def owner():
    """The account the Steam Web API key belongs to, if Settings says so."""
    v = db.get_setting(OWNER_KEY) or ''
    return v if v.isdigit() and len(v) == 17 else None


def set_owner(steamid):
    db.set_setting(OWNER_KEY, steamid or '')


def _access_token(steamid):
    """The access token inside the account's web sign-in cookie, or None."""
    from steam import authfetch, sessions
    s = sessions.load_sessions().get(steamid)
    v = urllib.parse.unquote(authfetch.cookie_for(s, 'community') or '') if s else ''
    sid, sep, token = v.partition('||')
    return token if sep and sid == steamid and token.count('.') == 2 else None


def _auth(steamid, by_button):
    """-> ({param: value}, how) or (None, why)."""
    from steam import authfetch, trade_history
    key = trade_history.get_key()
    if key and owner() == steamid:
        return {'key': key}, 'key'
    tok = _access_token(steamid)
    if not tok:
        return None, 'not signed in on the web'
    if not by_button and not authfetch.signed_in_auto():
        return None, authfetch.AUTO_OFF_TEXT
    return {'access_token': tok}, 'sign-in'


def _sid(accountid):
    try:
        return str(STEAMID_BASE + int(accountid))
    except (TypeError, ValueError):
        return None


def parse(data):
    """GetTradeOffers' reply -> ([offer], {(classid, instanceid): name})."""
    r = (data or {}).get('response') if isinstance(data, dict) else None
    if not isinstance(r, dict):
        return None, {}
    names = {}
    for d in r.get('descriptions') or []:
        if isinstance(d, dict):
            names[(str(d.get('classid')), str(d.get('instanceid') or '0'))] = d.get('market_hash_name') or d.get('name')
    out = []
    for incoming, field in ((True, 'trade_offers_received'), (False, 'trade_offers_sent')):
        for o in r.get(field) or []:
            if not isinstance(o, dict) or o.get('tradeofferid') is None:
                continue

            def items(lst):
                return [{'assetid': str(i.get('assetid')), 'name': names.get((str(i.get('classid')),
                                                                              str(i.get('instanceid') or '0'))),
                         'amount': int(i.get('amount') or 1)} for i in (lst or []) if isinstance(i, dict)]
            out.append({'offer_id': str(o['tradeofferid']), 'incoming': incoming, 'partner': _sid(o.get('accountid_other')),
                        'state': o.get('trade_offer_state'), 'message': (o.get('message') or '')[:300],
                        'give': items(o.get('items_to_give')), 'get': items(o.get('items_to_receive')),
                        'time_created': o.get('time_created'), 'time_updated': o.get('time_updated'),
                        'expires_at': o.get('expiration_time'), 'escrow_end': o.get('escrow_end_date') or None})
    return out, names


def _priced(items):
    """Both sides priced at their best place to sell -> (total in GBP, as
    marketplaces/best.py gives every row, unpriced count)."""
    from marketplaces import best, markets
    names = [i['name'] for i in items if i.get('name')]
    total, missing = 0.0, 0
    try:
        rows = best.rows_for(names) if names else {}
        credit = markets.best_includes_credit()
    except Exception:
        rows, credit = {}, False
    for i in items:
        b = best.rank(rows.get(i.get('name'), []), 'sell', credit)['best'] if i.get('name') and rows.get(i['name']) else None
        if b and b.get('price') is not None:
            total += b['price'] * i['amount']
        else:
            missing += i['amount']
    return round(total, 2), missing


def _side(items):
    from portfolio import pricing
    total, missing = _priced(items)
    n = sum(i['amount'] for i in items)
    val = pricing.money(total, 'GBP') + (f', {missing} unpriced' if missing else '')
    return f"{n} item{'' if n == 1 else 's'} ({val})"


def sync_account(steamid, by_button=False, now=None):
    """One check of one account. -> {ok, offers, alerts, how} or {ok: False, message}"""
    now = int(now or _now())
    auth, how = _auth(steamid, by_button)
    if auth is None:
        return {'ok': False, 'message': how}
    last = int(db.get_setting(f'trade.offers.last.{steamid}') or 0)
    params = {**auth, 'get_sent_offers': '1', 'get_received_offers': '1', 'get_descriptions': '1',
              'language': 'english', 'active_only': '1',
              'time_historical_cutoff': str(max(0, (last or now) - 3600))}
    r = http.request(SOURCE, FAMILY, 'GET', URL + '?' + urllib.parse.urlencode(params), budgeted=False)
    data = r.json() if r.ok else None
    offers, _ = parse(data)
    if offers is None:
        msg = r.reason or f"Steam answered {r.status or 'nothing'}" + (
            ' (the sign-in or key was refused)' if r.status in (401, 403) else '')
        db.set_setting(f'trade.offers.error.{steamid}', redact.redact_text(msg))
        return {'ok': False, 'message': msg}
    from portfolio import alerts
    pending = []                   # added after the offers are stored: an alert writes on its own connection
    conn = db.connect()
    try:
        known = {r['offer_id']: dict(r) for r in conn.execute('SELECT * FROM trade_offers WHERE steamid=?', (steamid,))}
        with conn:
            for o in offers:
                old = known.get(o['offer_id'])
                conn.execute(
                    'INSERT INTO trade_offers (steamid, offer_id, incoming, partner, state, message, items_give, items_get, '
                    'time_created, time_updated, expires_at, escrow_end, first_seen_at, last_seen_at) '
                    'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(steamid, offer_id) DO UPDATE SET state=excluded.state, '
                    'time_updated=excluded.time_updated, escrow_end=excluded.escrow_end, last_seen_at=excluded.last_seen_at',
                    (steamid, o['offer_id'], int(o['incoming']), o['partner'], o['state'], o['message'],
                     json.dumps(o['give']), json.dumps(o['get']), o['time_created'], o['time_updated'], o['expires_at'],
                     o['escrow_end'], now, now))
                who = f"…{o['partner'][-4:]}" if o['partner'] else 'someone'
                if old is None and o['incoming'] and o['state'] == 2:
                    pending.append(('trade_offer', o['offer_id'], f'New trade offer from {who}', o))
                elif (old is not None and old['state'] != o['state'] and o['state'] in ALERT_STATES
                      and not (o['state'] == 3 and _tried().get(o['offer_id'], [0, 0, ''])[2] == 'accepted')):
                    pending.append(('trade_state', f"{o['offer_id']}:{o['state']}",
                                    f"Trade offer {'from' if o['incoming'] else 'to'} {who}: "
                                    f"{STATES.get(o['state'], o['state'])}", o))
    finally:
        conn.close()
    done = _auto_gifts(steamid, [o for o in offers if is_gift(o)], auth, now) if auto_ready(steamid) else {}
    if done:                       # a gift accepted by itself says so instead of "New trade offer"
        gone = {o['offer_id'] for o in offers if done.get(o['offer_id'], ('',))[0] == 'accepted'}
        pending = [x for x in pending if x[3]['offer_id'] not in gone]
        for o in offers:
            if o['offer_id'] in done:
                outcome, why = done[o['offer_id']]
                who = f"…{o['partner'][-4:]}" if o['partner'] else 'someone'
                if outcome == 'accepted':
                    pending.append(('trade_gift', f"{o['offer_id']}:accepted", f'Gift from {who} accepted by itself', o))
                elif outcome in ('skipped', 'failed', 'confirm'):
                    pending.append(('trade_gift', f"{o['offer_id']}:{outcome}", f'Gift from {who} not accepted: {why}', o))
    n_alerts = 0
    for kind, ref, title, o in pending:
        body = f"You got {_side(o['get'])}" if ref.endswith(':accepted') else f"You give {_side(o['give'])}, you get {_side(o['get'])}"
        if alerts.add(kind, ref, title, body,
                      OFFER_URL.format(id=o['offer_id']), 'Open trade on Steam', steamid=steamid,
                      detail={'partner': o['partner'], 'state': o['state']}):
            n_alerts += 1
    # 2 Nov 2026: an accepted offer (or gift) is read soon, on both ends when both are yours
    from steam import jobs as steam_jobs
    accepted = [o for o in offers if o['state'] == 3 and (known.get(o['offer_id']) or {}).get('state') != 3]
    accepted += [o for o in offers if done.get(o['offer_id'], ('',))[0] == 'accepted']
    if accepted:
        steam_jobs.read_soon([steamid] + [o['partner'] for o in accepted if o['partner']], now)
    for o in offers:
        if o['state'] == 11 and o['escrow_end']:
            watch_many(steamid, [(it['assetid'], it['name']) for it in o['get']], o['escrow_end'])
    db.set_setting(f'trade.offers.last.{steamid}', now)
    db.set_setting(f'trade.offers.error.{steamid}', '')
    return {'ok': True, 'offers': len(offers), 'alerts': n_alerts, 'how': how}


# ── gifts accepted by themselves (1 Nov 2026) ───────────────────────────
# owner: "an auto-accept trade option. An option I can select if I want to use it on both accounts
# logged, have the posibility to only accept on one account, or not accept at all ... through the
# settings menue". He chose gifts only, from anyone, told it is against Steam's Subscriber Agreement
# (3.D, 4.B, 4.C) and may cost a trade ban. Steam's Web API has no accept method
# (partner.steamgames.com/doc/webapi/IEconService), so an accept is the Accept button of the offer's
# page on steamcommunity.com, sent with the account's web sign-in (steam/authfetch.post). Only:
#   * on an account switched on in Settings, while "Read my signed-in Steam pages by themselves" is on;
#   * an incoming active offer where you give nothing and get something, read again with the
#     documented GetTradeOffer just before (an offer that changed is left to you);
#   * at most AUTO_MAX_H an hour an account; an offer tried at most AUTO_TRIES times.
# A gift needs no Steam Guard confirmation (only giving does). Each one accepted, or not, pops up.
AUTO_KEY = 'trade.auto_gift.'              # + steamid: '1' on
AUTO_TRIED_KEY = 'trade.auto_gift_tried'   # {offer_id: [tries, last_at, outcome]}
AUTO_LOG_KEY = 'trade.auto_gift_log'       # the newest AUTO_LOG_N: {at, steamid, offer_id, partner, outcome, why, get}
AUTO_MAX_H, AUTO_TRIES, AUTO_LOG_N = 20, 3, 30
ONE_URL = 'https://api.steampowered.com/IEconService/GetTradeOffer/v1/'
ACCEPT_URL = 'https://steamcommunity.com/tradeoffer/{id}/accept'
ACCEPT_FAMILY = 'trade_accept'
_AUTO_LOCK = threading.Lock()


def auto_on(steamid):
    return db.get_setting(AUTO_KEY + str(steamid)) == '1'


def set_auto(steamid, on):
    db.set_setting(AUTO_KEY + str(steamid), '1' if on else '0')


def auto_ready(steamid):
    """Switched on, and background reads allowed (the accept is a background job's)."""
    from steam import authfetch
    return auto_on(steamid) and authfetch.signed_in_auto()


def is_gift(o):
    return bool(o.get('incoming')) and o.get('state') == 2 and not o.get('give') and bool(o.get('get'))


def _tried():
    try:
        return json.loads(db.get_setting(AUTO_TRIED_KEY) or '{}')
    except ValueError:
        return {}


def auto_log():
    try:
        return json.loads(db.get_setting(AUTO_LOG_KEY) or '[]')
    except ValueError:
        return []


def _still_gift(offer_id, auth):
    """GetTradeOffer just before the accept -> (True, None), (False, why: left to you) or
    (None, why: ask again next time)."""
    params = {**auth, 'tradeofferid': offer_id, 'language': 'english'}
    r = http.request(SOURCE, FAMILY, 'GET', ONE_URL + '?' + urllib.parse.urlencode(params), budgeted=False)
    data = r.json() if r.ok else None
    o = ((data or {}).get('response') or {}).get('offer') if isinstance(data, dict) else None
    if not isinstance(o, dict):
        return None, r.reason or f"Steam answered {r.status or 'nothing'}"
    if o.get('trade_offer_state') != 2:
        return False, f"it is {STATES.get(o.get('trade_offer_state'), 'changed')} now"
    if o.get('is_our_offer'):
        return False, 'you sent it'
    if o.get('items_to_give'):
        return False, 'it now asks for your items'
    if not o.get('items_to_receive'):
        return False, 'it gives you nothing'
    return True, None


def accept_gift(steamid, o, auth):
    """One gift: checked again, then accepted. -> (outcome, why): 'accepted', 'confirm' (Steam
    wants it confirmed in its app), 'skipped' (not a gift any more), 'failed', 'retry', or 'wait' (the
    app's own Steam allowance held it: not a try)."""
    from steam import authfetch
    ok, why = _still_gift(o['offer_id'], auth)
    if ok is None:
        return 'retry', why
    if not ok:
        return 'skipped', why
    res = authfetch.post(steamid, ACCEPT_URL.format(id=o['offer_id']),
                         {'serverid': '1', 'tradeofferid': o['offer_id'], 'partner': o.get('partner') or '', 'captcha': ''},
                         ACCEPT_FAMILY, referer=OFFER_URL.format(id=o['offer_id']))
    sent, body, reason = res
    if not sent:
        if reason in ('session_expired', 'no_session'):
            return 'failed', 'the account\'s web sign-in has expired (sign in again in Settings)'
        if reason == 'held':
            return 'wait', getattr(res, 'message', None) or reason
        return 'retry', getattr(res, 'message', None) or reason
    try:
        j = json.loads(body)
    except (TypeError, ValueError):
        j = {}
    if not isinstance(j, dict):
        j = {}
    if j.get('tradeid'):
        return 'accepted', None
    if j.get('needs_mobile_confirmation') or j.get('needs_email_confirmation'):
        return 'confirm', 'Steam wants it confirmed in the Steam app'
    return 'failed', str(j.get('strError') or 'Steam did not accept it')[:160]


def _auto_gifts(steamid, gifts, auth, now):
    """Accept the gifts not tried too often yet, within the hourly cap. -> {offer_id: (outcome, why)}"""
    out = {}
    with _AUTO_LOCK:
        tried, log = _tried(), auto_log()
        recent = sum(1 for x in log if x.get('steamid') == steamid and x.get('outcome') == 'accepted'
                     and now - int(x.get('at') or 0) < 3600)
        for o in gifts:
            t = tried.get(o['offer_id']) or [0, 0, '']
            if t[2] in ('accepted', 'skipped', 'failed', 'confirm') or t[0] >= AUTO_TRIES:
                continue
            if recent >= AUTO_MAX_H:
                break
            outcome, why = accept_gift(steamid, o, auth)
            if outcome == 'wait':              # held by the app's own allowance: the next check asks again
                continue
            tried[o['offer_id']] = [t[0] + 1, now, outcome]
            if outcome == 'retry' and t[0] + 1 < AUTO_TRIES:
                continue
            if outcome == 'retry':
                outcome, why = 'failed', f'not accepted after {AUTO_TRIES} tries ({why})'
                tried[o['offer_id']][2] = outcome
            recent += outcome == 'accepted'
            out[o['offer_id']] = (outcome, why)
            log.insert(0, {'at': now, 'steamid': steamid, 'offer_id': o['offer_id'], 'partner': o.get('partner'),
                           'outcome': outcome, 'why': why, 'get': [i['name'] for i in o['get']][:10]})
        keep = sorted(tried.items(), key=lambda kv: -kv[1][1])[:500]
        db.set_setting(AUTO_TRIED_KEY, json.dumps(dict(keep)))
        db.set_setting(AUTO_LOG_KEY, json.dumps(log[:AUTO_LOG_N]))
    return out


# ── "tradable now" ───────────────────────────────────────────────────────

_WATCH_LOCK = threading.Lock()    # the read thread and the job both change the watch list


def _watched():
    try:
        return json.loads(db.get_setting(WATCH_KEY) or '{}')
    except ValueError:
        return {}


def watch_many(steamid, copies, ts):
    """Remember copies [(asset id, name)] that become tradable at ts (an
    escrow end, a GC trade-protection date), to say so once it passes."""
    ts = int(ts or 0)
    if ts <= _now() or not copies:
        return
    with _WATCH_LOCK:
        w = _watched()
        for aid, name in copies:
            w[f'{steamid}:{aid}'] = [name, ts]
        db.set_setting(WATCH_KEY, json.dumps(w))


def watch_read(steamid, named):
    """After a Storage Units read: every copy whose GC trade-protection date is
    still ahead (storage_apply.name_read()'s inventory and units)."""
    every = list(named.get('inventory') or [])
    for u in named.get('units') or []:
        every += u.get('copies') or []
    by_ts = {}
    for c in every:
        if c.get('tradable_after') and c.get('name') and not c.get('outside'):
            by_ts.setdefault(int(c['tradable_after']), []).append((c['asset_id'], c['name']))
    for ts, copies in by_ts.items():
        watch_many(steamid, copies, ts)


def tradable_due(now=None):
    """One alert per account per day for the watched copies whose date
    passed ("Sealed Genesis Terminal and 28 more are tradable now"). -> how many."""
    from portfolio import alerts
    import time as _t
    now = int(now or _now())
    due = {}
    with _WATCH_LOCK:
        w = _watched()
        for k, (name, ts) in list(w.items()):
            if ts > now:
                continue
            sid, _, aid = k.partition(':')
            due.setdefault((sid, _t.strftime('%Y-%m-%d', _t.gmtime(ts))), []).append((name, ts))
            del w[k]
        db.set_setting(WATCH_KEY, json.dumps(w))
    n = 0
    for (sid, day), got in sorted(due.items()):
        names = sorted({nm or 'An item' for nm, _ in got})
        more = len(got) - 1
        title = f"{names[0]}{f' and {more} more' if more else ''} {'is' if not more else 'are'} tradable now"
        body = ('Trade protection ended ' + clock_text(max(ts for _, ts in got))
                + (': ' + ', '.join(names[:6]) + (' …' if len(names) > 6 else '') if more else ''))
        if alerts.add('tradable', f'{sid}:{day}', title, body, INVENTORY_URL.format(sid=sid),
                      'Open inventory on Steam', steamid=sid, detail={'copies': len(got)}):
            n += 1
    return n


def clock_text(ts):
    import time as _t
    return _t.strftime('%d %b %Y, %H:%M', _t.localtime(int(ts)))


def checkable():
    """The accounts whose offers can be read: signed in on the web, or the one
    the Steam Web API key belongs to."""
    from steam import accounts, sessions, trade_history
    signed, key = sessions.load_sessions(), trade_history.get_key()
    return [sid for sid in accounts.active_steamids() if sid in signed or (key and owner() == sid)]


def job(now=None):
    """Every 2 minutes: each signed-in account's offers, then tradable dates."""
    out = {sid: sync_account(sid, now=now) for sid in checkable()}
    out['tradable'] = tradable_due(now)
    return out


def status():
    """For Settings: per account, the last check and its error. Reads only."""
    from steam import accounts, trade_history
    return {'owner': owner(), 'every_s': EVERY_S, 'key_saved': bool(trade_history.get_key()),
            'accounts': {sid: {'last': int(db.get_setting(f'trade.offers.last.{sid}') or 0) or None,
                               'error': db.get_setting(f'trade.offers.error.{sid}') or None,
                               'auto_gift': auto_on(sid)}
                         for sid in accounts.active_steamids()},
            'auto_log': auto_log()[:10]}


scheduler.register('steam.trade_offers', EVERY_S, job)
