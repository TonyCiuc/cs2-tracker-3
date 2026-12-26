"""portfolio/trade_costs.py -- Full build, Step 4 (19 Oct 2026): costs from
your trades.

Where a copy's cost comes from, per copy (steamid, asset id), in this order:
  1. a purchase on a marketplace you trade on (portfolio/venues.py reads the
     manifests that document a history: Skinport, DMarket, Waxpeer), matched
     to the copy by asset id (or the id Steam's trade history says it arrived
     under), or by name and day when exactly one copy fits (match_same_day);
  2. a Steam Market purchase (market_purchases), as the fallback.
Exact float + pattern would be matched first, but no documented trade
history carries a float or a pattern (CSFloat's would; CSFloat documents no
trades endpoint), so that step is left out rather than guessed.

The rules (owner, 19 Oct 2026):
  * per copy (platform step 1, 20 Oct 2026: portfolio/copy_costs.py): a cost
    from your trades fills a Copy's blank or estimated cost by itself, and
    one that differs from a cost you have is kept beside it;
  * a new account (no holdings at its first inventory read) starts at today's
    GBP price as an estimate (first_read), which its trades then replace;
  * an item a Storage Units read found that had no price then gets today's
    price once one arrives (read_estimates, hourly; 19 Oct: 94 of 100 such
    items had a price on another marketplace, none on Skinport).
Today's price is Skinport's, else the item's best place to sell (what Home
values it at: marketplaces/best.py), before the fee.

Local data only, except first_read's exchange rates (core/fx.py, stored 6 h).
"""
import time

from core import clock, db, scheduler
from marketplaces import registry

SOURCE = 'venue'                          # the proposals' source, as venues.py has always used
FILL_SOURCES = ('purchase', SOURCE)       # proposals that fill an estimated or blank cost by themselves
AUTO = 'auto'                             # price_corrections.applied_by / venue_suggestions.auto
DAY_S = 86400
ESTIMATE_EVERY_S = 3600


def _now():
    return int(clock.now())


# ── matching: name + same day, when exactly one copy fits ────────────────

def match_same_day():
    """Every purchase no asset id matched, and nobody answered: when exactly
    one held copy of that item first showed up the same UTC day, and no
    other such purchase wants that copy, it is linked by itself (shown with
    Undo in Settings -> Marketplaces). Several copies, or a later day, stay a
    suggestion for you to pick (venues.suggestions). -> linked count"""
    from portfolio import venues
    conn = db.connect()
    try:
        taken = venues._taken(conn)
        answered = {r[0] for r in conn.execute('SELECT trade_id FROM venue_suggestions')}
        want = {}
        for r in conn.execute("SELECT id, source, name, price, currency, at FROM venue_trades WHERE kind='buy' "
                              'AND problem IS NULL AND matched IS NULL AND name IS NOT NULL AND at IS NOT NULL '
                              'ORDER BY at, id').fetchall():
            if r['id'] in answered:
                continue
            cands = venues._candidates(conn, r, taken)
            if len(cands) == 1 and cands[0]['days_after'] == 0:
                want.setdefault((cands[0]['steamid'], cands[0]['asset_id']), []).append(r)
        linked = 0
        with conn:
            for (sid, aid), rs in want.items():
                if len(rs) != 1:
                    continue                      # two purchases, one copy: not guessed
                r = rs[0]
                conn.execute('INSERT INTO venue_suggestions (trade_id, status, steamid, asset_id, at, auto) '
                             "VALUES (?, 'applied', ?, ?, ?, 1)", (r['id'], sid, aid, _now()))
                conn.execute('UPDATE venue_trades SET matched=?, steamid=? WHERE id=?', (aid, sid, r['id']))
                conn.execute('UPDATE holding_assets SET bought_source=?, bought_at=? WHERE steamid=? AND asset_id=? '
                             'AND bought_source IS NULL', (r['source'], r['at'], sid, aid))
                linked += 1
        return linked
    finally:
        conn.close()


# ── per-copy costs, and the proposals ────────────────────────────────────

def costs():
    """{(steamid, asset_id): (minor units, currency, where, when)}: every
    copy a matched marketplace purchase covers, then -- for the holdings
    with at least one such copy -- the copies a Steam Market purchase covers.
    Holdings only the Steam Market covers are corrections.from_purchases()'s
    (source 'purchase'), as before."""
    from portfolio import dupes
    from portfolio.corrections import _present_assets
    from steam import market_account
    conn = db.connect()
    try:
        skip = dupes.ids('venue_trade')                # a possible duplicate is not counted
        out = {}
        for r in conn.execute("SELECT * FROM venue_trades WHERE kind='buy' AND matched IS NOT NULL ORDER BY id"):
            if r['id'] not in skip and r['price'] is not None:
                out[(r['steamid'], r['matched'])] = (int(round(r['price'] * 100)), r['currency'], r['source'], r['at'])
        if not out:
            return out
        held = _present_assets(conn)
        with_venue = {k for keys in held.values() if any(x in out for x in keys) for k in keys}
        skip = dupes.ids('market_purchase')
        for r in conn.execute('SELECT id, steamid, asset_id, paid_amount, paid_currency, bought_ts FROM market_purchases '
                              'WHERE asset_id IS NOT NULL ORDER BY id'):
            k = (r['steamid'], r['asset_id'])
            if k in with_venue and k not in out and r['id'] not in skip:
                out[k] = (r['paid_amount'], market_account.iso_currency(r['paid_currency']), 'steam_market',
                          r['bought_ts'])
        return out
    finally:
        conn.close()


def _note(found):
    def note(keys):
        seen = sorted({('Steam Market' if found[k][2] == 'steam_market' else registry.title(found[k][2]),
                        time.strftime('%Y-%m-%d', time.gmtime(found[k][3] or 0))) for k in keys if k in found})
        return 'Bought on ' + ', '.join(f'{t} {d}' for t, d in seen)
    return note


def propose():
    """Matched purchases -> cost proposals (source 'venue'), then the
    estimated or blank costs among them filled by themselves. -> counts"""
    from core import fx
    from portfolio import corrections
    match_same_day()
    found = costs()
    need = {c for _, c, _, _ in found.values() if c != corrections.BOOK_CURRENCY}
    if need:
        fx.ensure(need, corrections.BOOK_CURRENCY)
    # per copy (platform step 1): a marketplace purchase as one, a Steam Market purchase as the other
    venue = {k: v[:2] for k, v in found.items() if v[2] != 'steam_market'}
    market = {k: v[:2] for k, v in found.items() if v[2] == 'steam_market'}
    out = corrections.from_costs(SOURCE, venue, note=_note(found))
    if market:
        m = corrections.from_costs(corrections.PURCHASE, market, note=_note(found))
        out = {**out, 'set': out.get('set', 0) + m.get('set', 0), 'beside': out.get('beside', 0) + m.get('beside', 0),
               'batches': [out.get('batch'), m.get('batch')]}
    out['filled'] = autofill()
    return out


def autofill(sources=FILL_SOURCES):
    """Platform step 1 (20 Oct 2026): costs from your trades are recorded on
    each Copy as they are found (portfolio/copy_costs.record fills a blank or
    an estimate by itself), so nothing waits to be filled here any more. Kept
    for its callers. -> 0"""
    return 0


# ── a new account: today's price first ───────────────────────────────────

def price_today(names):
    """{name: today's price per copy in GBP, or None}: the Portfolio's own
    value (portfolio/pricing.value_of), converted at the stored rate."""
    from core import fx
    from portfolio import pricing
    vals = pricing.value_of(names)
    need = {v['currency'] for v in vals.values() if v and v['currency'] != 'GBP'}
    if need:
        fx.ensure(need, 'GBP')
    out = {}
    for n, v in vals.items():
        r = fx.rate(v['currency'], 'GBP') if v else None
        out[n] = round(v['price'] * r['rate'], 2) if v and r else None
    missing = [n for n, p in out.items() if p is None]
    if missing:
        out.update(price_best(missing))
    return out


def price_best(names):
    """{name: the price at its best place to sell, before that marketplace's
    fee, in GBP, or None}: what Home values the item at."""
    from marketplaces import best, markets
    rows, credit = best.rows_for(names), markets.best_includes_credit()
    out = {}
    for n in names:
        b = best.rank(rows[n], 'sell', credit)['best'] if rows.get(n) else None
        out[n] = round(b['price'], 2) if b and b.get('price') is not None else None
    return out


def first_read(steamid):
    """An account that had no holdings at its first complete inventory read:
    every Copy it got with no cost starts at today's GBP price, marked an
    estimate (per copy, platform step 1); its trades then replace it. -> count set"""
    from portfolio import holdings
    conn = db.connect()
    try:
        rows = conn.execute("SELECT a.steamid, a.asset_id, h.market_hash_name FROM holding_assets a "
                            "JOIN holdings h ON h.id=a.holding_id WHERE a.steamid=? AND a.cost IS NULL "
                            "AND COALESCE(h.cost_state, '') != 'blank' AND " + holdings.HELD, (steamid,)).fetchall()
    finally:
        conn.close()
    return _set_estimates(rows, _now(), "today's price (a new account)") if rows else 0


# ── a Storage Units read's new copies: today's price once there is one ───

def _set_estimates(rows, now, why):
    from portfolio import copy_costs
    prices = price_today(sorted({r['market_hash_name'] for r in rows}))
    want = {(r['steamid'], r['asset_id']): (prices.get(r['market_hash_name']), 'GBP') for r in rows
            if prices.get(r['market_hash_name']) is not None}
    if not want:
        return 0
    conn = db.connect()
    try:
        with conn:
            return copy_costs.set_estimates(conn, want, why=why, now=now)
    finally:
        conn.close()


def read_estimates(now=None):
    """Copies a Storage Units read found that still have no cost (there was
    no price for them then): today's price, an estimate, as the read would
    have set. -> count set"""
    from portfolio import holdings
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT a.steamid, a.asset_id, h.market_hash_name FROM holding_assets a JOIN holdings h ON h.id=a.holding_id "
            "WHERE a.origin='storage_read' AND a.cost IS NULL AND COALESCE(h.cost_state, '') != 'blank' AND "
            + holdings.HELD).fetchall()
    finally:
        conn.close()
    return _set_estimates(rows, int(now or _now()), "today's price (a Storage Units read)") if rows else 0


scheduler.register('portfolio.read_estimates', ESTIMATE_EVERY_S, read_estimates)


# ── platform step 1: once, right after migration 28 ──────────────────────

CATCHUP_KEY = 'copy_costs.caught_up'


def catch_up(now=None):
    """Once, after migration 28 (costs per copy): every recorded cost the
    per-copy rules can set from what is already stored (Token Redemptions,
    Steam Market and marketplace purchases, a Storage Units read's estimates),
    then the open questions answered, so the first hour after the update shows
    what its trial showed instead of waiting for each job's next turn (Tokens
    every 6 hours, the Steam Market at its next new purchase). Local data,
    except exchange rates a foreign-currency purchase needs. -> counts, or
    None once done"""
    if db.get_setting(CATCHUP_KEY):
        return None
    from portfolio import confirmations, corrections, tokens, venues
    out = {'tokens': tokens.propose(), 'market': corrections.from_purchases(), 'trades': venues.propose(),
           'estimates': read_estimates(now)}
    confirmations.refresh()
    db.set_setting(CATCHUP_KEY, int(now or _now()))
    return out


scheduler.register('portfolio.copy_costs_catchup', 600, catch_up)
