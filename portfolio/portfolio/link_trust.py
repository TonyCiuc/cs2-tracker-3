"""portfolio/link_trust.py -- v1.3.2, v1.4 (owner, 2026-10-02).

v1.4: one proof verifies; after a contradiction a SECOND independent proof
is needed to be verified again (automatic). The hint window is the union of
the learned (or your) range and 0 .. +1 h after the purchase.

1. Item ID verification, per marketplace (Skinport, DMarket). A marketplace's
   "item ID" is VERIFIED when at least one of its matched purchases is proven
   by Steam's trade-history lineage: the purchase's asset id is an
   assets_received assetid of a received trade whose new_assetid IS the
   matched copy, with the trade from 1 h before to 8 days after the
   purchase. The proving row and the time are recorded. Once verified (and
   not overridden with "Don't trust item ID"), its "linked by item ID" links
   join Confirm all. A row whose lineage points to a DIFFERENT copy
   contradicts it: the marketplace is un-verified at once and flagged
   (Settings -> Data checks).
2. The Steam-trade-time hint window, per marketplace, learned from your own
   confirmed links (trade time minus purchase time): fewer than 3 -> the
   default -1 h .. +24 h; 3 or more -> the 10th..90th percentile
   (nearest rank, so one late delivery does not stretch it), widened by
   max(1 h, a quarter of that range), clamped to -1 h .. +8 days. A manual
   override wins until Reset. It only ranks and labels candidates.

Both are worked out from stored rows only, and only when Where from? is
opened (refresh, called by origins.view); Settings shows what was stored.
No request, no job.
"""
import json
import math
import sqlite3

from core import clock, db

SOURCES = ('skinport', 'dmarket')         # "linked by item ID" marketplaces
H, D = 3600, 86400
MIN_S, MAX_S = -H, 8 * D                  # lineage window and window clamp
DEFAULT = {'lo_s': -H, 'hi_s': 24 * H}
MIN_SAMPLES = 3
ALWAYS = {'lo_s': 0, 'hi_s': H}          # v1.4: 0 .. +1 h after the purchase is always in the window


def _now():
    return int(clock.now())


def _get(key):
    try:
        return json.loads(db.get_setting(key) or 'null')
    except ValueError:
        return None


def _set(key, value):
    db.set_setting(key, None if value is None else json.dumps(value))


def _set_derived(key, value):
    """A value refresh() works out again from stored rows each time: when the
    database is busy (a read writing right after a restart), skip it rather
    than fail the page that asked (24 Oct: /pf/api/needs answered 500)."""
    try:
        _set(key, value)
    except sqlite3.OperationalError as e:
        if 'locked' not in str(e):
            raise


# ── 1. item ID verification ──────────────────────────────────────────────

def _lineage(conn, mid):
    """[(purchase row, [(steam tradeid, new asset id)])] for matched buys with lineage in the window."""
    from portfolio import dupes
    skip = dupes.ids('venue_trade')
    out = []
    for r in conn.execute("SELECT id, name, asset_id, matched, steamid, at FROM venue_trades WHERE source=? "
                          "AND kind='buy' AND matched IS NOT NULL AND at IS NOT NULL "
                          "AND COALESCE(status,'') != 'reverted' ORDER BY id", (mid,)).fetchall():
        if r['id'] in skip:
            continue
        got = [(t['tradeid'], t['new_asset_id']) for t in conn.execute(
            "SELECT tradeid, new_asset_id FROM steam_trades WHERE direction='received' AND asset_id=? "
            'AND new_asset_id IS NOT NULL AND time_init BETWEEN ? AND ? ORDER BY time_init',
            (r['asset_id'], r['at'] + MIN_S, r['at'] + MAX_S))]
        if got:
            out.append((r, got))
    return out


def _row(r, tid):
    return {'trade_id': r['id'], 'name': r['name'], 'asset_id': r['asset_id'], 'copy': r['matched'],
            'at': r['at'], 'steam_trade': tid}


def _verify(conn, mid, now):
    """v1.4 (owner): one proof verifies. Once contradicted, it takes a SECOND
    independent proof (another purchase, another Steam trade) to be verified
    again; automatic, no tap."""
    prev = _get(f'venues.{mid}.item_id') or {}
    proofs, contra, seen = [], None, set()
    for r, got in _lineage(conn, mid):
        hit = next((t for t, new in got if new == r['matched']), None)
        if hit is not None:
            if hit not in seen:
                seen.add(hit)
                proofs.append(_row(r, hit))
        elif contra is None:
            contra = {**_row(r, got[0][0]), 'lineage_copy': got[0][1]}
    was = bool(prev.get('was_contradicted') or prev.get('state') == 'contradicted' or contra)
    need = 2 if was else 1
    st = {'distrust': prev.get('distrust', False), 'distrust_at': prev.get('distrust_at'),
          'was_contradicted': was, 'proofs': len(proofs), 'proofs_needed': need}
    old = prev.get('contradiction') or {}
    if contra:
        contra = {**contra, 'found_at': old.get('found_at') if old.get('trade_id') == contra['trade_id'] else now}
    if len(proofs) >= need:
        keep = prev.get('state') == 'verified'
        st.update(state='verified', verified_at=prev['verified_at'] if keep else now,
                  proof=prev['proof'] if keep else proofs[-1],
                  past_contradiction=contra or old or None)
    elif was:
        st.update(state='contradicted', contradiction=contra or old or None,
                  was_verified_at=prev.get('verified_at') or prev.get('was_verified_at'))
    else:
        st.update(state='none')
    _set_derived(f'venues.{mid}.item_id', st)
    return st


def item_id(mid):
    """Stored state for Settings and Where from?: {state, trusted, ...}."""
    if mid not in SOURCES:
        return None
    st = _get(f'venues.{mid}.item_id') or {'state': 'none', 'distrust': False}
    return {**st, 'trusted': st.get('state') == 'verified' and not st.get('distrust')}


def trusted(mid):
    s = item_id(mid)
    return bool(s and s['trusted'])


def set_trust(mid, trust):
    """Your tap: "Don't trust item ID" (trust False), or Undo (trust True)."""
    if mid not in SOURCES:
        return {'ok': False, 'error': 'Only Skinport and DMarket link by item ID.'}
    st = _get(f'venues.{mid}.item_id') or {'state': 'none'}
    st.update(distrust=not trust, distrust_at=None if trust else _now())
    _set(f'venues.{mid}.item_id', st)
    return {'ok': True}


# ── 2. the hint window ───────────────────────────────────────────────────

def _rank(xs, p):
    return xs[max(0, math.ceil(p * len(xs)) - 1)]


def learn(delays):
    """Trade time minus purchase time, in seconds -> {lo_s, hi_s, how, n}."""
    xs = sorted(int(x) for x in delays)
    if len(xs) < MIN_SAMPLES:
        return {**DEFAULT, 'how': 'default', 'n': len(xs)}
    lo, hi = _rank(xs, 0.1), _rank(xs, 0.9)
    margin = max(H, (hi - lo) // 4)
    lo, hi = max(MIN_S, min(MAX_S, lo - margin)), max(MIN_S, min(MAX_S, hi + margin))
    if hi - lo < H:
        hi = min(MAX_S, lo + H)
    return {'lo_s': lo, 'hi_s': hi, 'how': 'learned', 'n': len(xs)}


def _samples(conn, mid):
    """Your confirmed links to `mid`: trade time minus purchase time."""
    out = []
    for r in conn.execute(
            'SELECT vt.at, (SELECT MIN(st.time_init) FROM steam_trades st WHERE st.direction=\'received\' '
            'AND st.new_asset_id = ha.asset_id) AS t FROM holding_assets ha '
            "JOIN venue_trades vt ON vt.kind='buy' AND vt.source=? AND vt.matched=ha.asset_id AND vt.steamid=ha.steamid "
            "WHERE ha.came_from='marketplace' AND vt.at IS NOT NULL", (mid,)):
        if r['t'] is not None:
            out.append(r['t'] - r['at'])
    return out


def window(mid):
    """{lo_s, hi_s, how: default | learned | override, n, learned}. Stored only."""
    learned = _get(f'venues.{mid}.hint_window') or {**DEFAULT, 'how': 'default', 'n': 0}
    o = _get(f'venues.{mid}.hint_window_override')
    if o:
        return {'lo_s': o['lo_s'], 'hi_s': o['hi_s'], 'how': 'override', 'n': learned.get('n', 0),
                'learned': learned, 'always': ALWAYS}
    return {**learned, 'learned': learned, 'always': ALWAYS}


def set_window(mid, before_h=None, after_h=None, reset=False):
    if reset:
        _set(f'venues.{mid}.hint_window_override', None)
        return {'ok': True}
    try:
        lo, hi = int(round(-float(before_h) * H)), int(round(float(after_h) * H))
    except (TypeError, ValueError):
        return {'ok': False, 'error': 'Give the hours before and after the purchase as numbers.'}
    if lo < MIN_S or hi > MAX_S or hi <= lo:
        return {'ok': False, 'error': 'The window must lie within 1 h before and 8 days (192 h) after the purchase.'}
    _set(f'venues.{mid}.hint_window_override', {'lo_s': lo, 'hi_s': hi, 'at': _now()})
    return {'ok': True}


# ── when Where from? is opened ───────────────────────────────────────────

def refresh(conn):
    """Recompute both from stored rows (origins.view). No request."""
    from portfolio import venues
    now = _now()
    for mid in SOURCES:
        _verify(conn, mid, now)
    for mid in venues.venue_ids():
        _set_derived(f'venues.{mid}.hint_window', {**learn(_samples(conn, mid)), 'at': now})
