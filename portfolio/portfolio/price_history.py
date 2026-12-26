"""portfolio/price_history.py -- the price history behind the charts.

Every price read appends rows to `price_points` (portfolio/pricing.py). This
module keeps them small without losing anything:

  rollup()   per item x source x series (kind, window) x UTC day: open,
             close, min, max, median, count, the close's currency and sale
             count, into `price_daily` (migration 13). Idempotent: a day is
             recomputed from its raw points, and a rollup never replaces a
             day with FEWER points than it already counted (so a day whose
             raw points were compacted keeps its full figures).
  compact()  deletes raw points older than KEEP_DAYS only when their day's
             rollup already counts at least as many points; the latest raw
             point of every (item, source, series) is always kept, because
             valuation (pricing.value_of) and the flags read it. It reads only
             the points it could delete (Phase D).
  job()      both, on the scheduler every 6 hours ('prices.rollup').

series() / portfolio_series() give the charts one value per day, from ONE
marketplace, by the same ladder as valuation (7-day sale median, then 30,
then 90, then the lowest ask). A price that was flagged (portfolio/flags.py,
kind 'price', any status) stays in the series and is marked with the flag's
reason. A marketplace quoting in another currency is converted at the
stored Frankfurter rate (core/fx.py), and the rate and its date go with the
series: each day at that day's rate (fx_daily, filled by fx_history()), else
today's, and the chart says which.
"""
import datetime
import json
import statistics
import threading
import time

from core import clock, db, fx, scheduler

DAY = 86400
KEEP_DAYS = 30
RANGES = {'7d': 7, '30d': 30, '90d': 90, '1y': 365, 'all': None}


def day_of(ts):
    return time.strftime('%Y-%m-%d', time.gmtime(int(ts)))


def _groups(rows):
    out = {}
    for r in rows:
        out.setdefault((r['market_hash_name'], r['source'], r['kind'], r['win'] or '', day_of(r['ts'])), []).append(r)
    return out


ROLLED_KEY = 'prices.rollup.last_id'
ROLL_EVERY_S = 300
_roll_lock = threading.Lock()
_rolled_at = [0.0]


def _upsert_days(conn, groups):
    for (name, src, kind, win, day), ps in groups.items():
        prices = [p['price'] for p in ps]
        close = ps[-1]
        conn.execute(
            'INSERT INTO price_daily (market_hash_name, source, kind, win, day, open, close, min, max, median, '
            'count, currency, volume, first_ts, last_ts) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) '
            'ON CONFLICT(market_hash_name, source, kind, win, day) DO UPDATE SET open=excluded.open, '
            'close=excluded.close, min=excluded.min, max=excluded.max, median=excluded.median, '
            'count=excluded.count, currency=excluded.currency, volume=excluded.volume, '
            'first_ts=excluded.first_ts, last_ts=excluded.last_ts WHERE excluded.count >= price_daily.count',
            (name, src, kind, win, day, prices[0], close['price'], min(prices), max(prices),
             round(statistics.median(prices), 4), len(prices), close['currency'], close['volume'],
             ps[0]['ts'], close['ts']))


ROLL_CHUNK = 500
CHUNK_PAUSE_S = 0.1     # between two commits: a waiting write polls about every 100 ms and gets its turn here


def _upsert_chunked(conn, groups, n=ROLL_CHUNK):
    """_upsert_days, committed every `n` days (20 Nov 2026, stage 6: one transaction for a whole rollup
    held portfolio.db's write lock 20-36 s on the Pi, so a flag write gave up after 15 s with "database is
    locked" and the start's warm-up stopped). Each row's upsert stands alone (it only ever raises a day's
    count), so a rollup stopped half-way leaves correct days and the next one finishes the rest."""
    items = list(groups.items())
    for i in range(0, len(items), n):
        if i:
            time.sleep(CHUNK_PAUSE_S)
        with conn:
            _upsert_days(conn, dict(items[i:i + n]))


def roll_item(name, source, ts):
    """2026-10-14 ("Get CSFloat price now"): roll ONE item's points on one
    source for the UTC day of `ts` into price_daily straight away, so a point
    read on request shows on its chart now, not after the next rollup. The
    regular rollup recomputes the same day the same way later."""
    start = int(ts) - int(ts) % DAY
    conn = db.connect()
    try:
        rows = conn.execute('SELECT * FROM price_points WHERE market_hash_name=? AND source=? AND ts>=? AND ts<? '
                            'ORDER BY ts, id', (name, source, start, start + DAY)).fetchall()
        groups = _groups(rows)
        with conn:
            _upsert_days(conn, groups)
    finally:
        conn.close()
    return {'rows': len(groups)}


def rollup(full=False):
    """Roll raw points up into their days. Incremental: only the days that
    points added since the last rollup touch are recomputed (full=True
    redoes every day). -> {rows}"""
    conn = db.connect()
    try:
        top = conn.execute('SELECT MAX(id) FROM price_points').fetchone()[0] or 0
        last = 0 if full else int(db.get_setting(ROLLED_KEY) or 0)
        if top <= last:
            return {'rows': 0}
        since = conn.execute('SELECT MIN(ts) FROM price_points WHERE id>?', (last,)).fetchone()[0] or 0
        start = int(since) - int(since) % DAY            # the UTC day of the oldest new point
        rows = conn.execute('SELECT * FROM price_points WHERE ts>=? ORDER BY ts, id', (start,)).fetchall()
        groups = _groups(rows)
        _upsert_chunked(conn, groups)
    finally:
        conn.close()
    db.set_setting(ROLLED_KEY, top)
    return {'rows': len(groups)}


def rolled():
    """For page reads: roll up at most every ROLL_EVERY_S, one thread at a
    time. A read never waits for, or fails on, another thread's rollup: it
    uses the days already stored (at most a few minutes behind). Only the
    first read since a start rolls up before answering; after that an old
    rollup is redone on its own thread (3 Nov 2026: Home after 5 minutes away
    waited ~3 s for it, ~11 s on the busy Pi)."""
    if time.time() - _rolled_at[0] < ROLL_EVERY_S or not _roll_lock.acquire(blocking=False):
        return
    if not _rolled_at[0]:
        _roll_held()
        return
    threading.Thread(target=_roll_held, daemon=True, name='prices.roll').start()


def _roll_held():
    """rolled()'s rollup; the caller holds _roll_lock (released here)."""
    try:
        rollup()
        _rolled_at[0] = time.time()
    except Exception as e:                   # e.g. 'database is locked' by a price read: next time
        print(f'[PRICES] rollup skipped: {type(e).__name__}: {e}', flush=True)
    finally:
        _roll_lock.release()


def roll_warm():
    """Kept warm: a page after a while away finds the days rolled up."""
    if _roll_lock.acquire(blocking=False):
        _roll_held()


def compact(now=None, keep_days=KEEP_DAYS):
    """Delete raw points older than keep_days whose day is rolled up.
    Phase D (2026-10-13): only points before the cut-off day are read into
    Python (the whole-market reads keep ~800,000 newer ones on the Pi).
    -> {deleted, kept}"""
    now = clock.now() if now is None else now
    start = int(now - keep_days * DAY) // DAY * DAY      # the cut-off day's first second (UTC)
    cutoff = day_of(start)
    conn = db.connect()
    try:
        latest = {r[0] for r in conn.execute(
            'SELECT p.id FROM price_points p JOIN (SELECT market_hash_name, source, kind, win, MAX(ts) AS ts '
            'FROM price_points GROUP BY market_hash_name, source, kind, win) l ON p.market_hash_name=l.market_hash_name '
            'AND p.source=l.source AND p.kind=l.kind AND p.win IS l.win AND p.ts=l.ts WHERE p.ts<?', (start,))}
        rows = conn.execute('SELECT * FROM price_points WHERE ts<? ORDER BY ts, id', (start,)).fetchall()
        rolled = {(r['market_hash_name'], r['source'], r['kind'], r['win'], r['day']): r['count']
                  for r in conn.execute('SELECT market_hash_name, source, kind, win, day, count FROM price_daily '
                                        'WHERE day < ?', (cutoff,))}
        doomed, kept = [], 0
        for key, ps in _groups(rows).items():
            if key[4] >= cutoff:
                continue
            if rolled.get(key, 0) < len(ps):
                kept += len(ps)                  # not (fully) rolled up yet: keep every point
                continue
            for p in ps:
                if p['id'] in latest:
                    kept += 1
                else:
                    doomed.append(p['id'])
        for i in range(0, len(doomed), 500):           # 20 Nov 2026: committed a chunk at a time (see _upsert_chunked)
            if i:
                time.sleep(CHUNK_PAUSE_S)
            chunk = doomed[i:i + 500]
            with conn:
                conn.execute('DELETE FROM price_points WHERE id IN (%s)' % ','.join('?' * len(chunk)), chunk)
    finally:
        conn.close()
    return {'deleted': len(doomed), 'kept': kept}


def group_days(rows):
    """[{ts, price, volume?}] -> one row a UTC day: [{day, open, close, min,
    max, median, count, volume, first_ts, last_ts}], oldest first. Used for a
    marketplace's past sales (DMarket last-sales) and past prices (Steam's
    price history, SteamApis), v1.2 step 5."""
    by = {}
    for r in sorted(rows, key=lambda r: r['ts']):
        by.setdefault(day_of(r['ts']), []).append(r)
    out = []
    for day in sorted(by):
        ps = by[day]
        prices = [p['price'] for p in ps]
        vols = [p.get('volume') for p in ps if p.get('volume') is not None]
        out.append({'day': day, 'open': prices[0], 'close': prices[-1], 'min': min(prices), 'max': max(prices),
                    'median': round(statistics.median(prices), 4), 'count': len(prices),
                    'volume': sum(vols) if vols else len(prices), 'first_ts': int(ps[0]['ts']),
                    'last_ts': int(ps[-1]['ts'])})
    return out


def store_days(name, source, kind, days, currency, after=None):
    """Write daily rows into price_daily (close = the day's median, so a
    day's price is its typical sale, not its last). A day already stored
    from MORE rows is kept. `after`: only days later than this one (Steam:
    after the first lifetime read, only new days). -> days written"""
    rows = [d for d in days if after is None or d['day'] > after]
    conn = db.connect()
    try:
        with conn:
            for d in rows:
                conn.execute(
                    'INSERT INTO price_daily (market_hash_name, source, kind, win, day, open, close, min, max, median, '
                    "count, currency, volume, first_ts, last_ts) VALUES (?,?,?,'',?,?,?,?,?,?,?,?,?,?,?) "
                    'ON CONFLICT(market_hash_name, source, kind, win, day) DO UPDATE SET open=excluded.open, '
                    'close=excluded.close, min=excluded.min, max=excluded.max, median=excluded.median, '
                    'count=excluded.count, currency=excluded.currency, volume=excluded.volume, '
                    'first_ts=excluded.first_ts, last_ts=excluded.last_ts WHERE excluded.count >= price_daily.count',
                    (name, source, kind, d['day'], d['open'], d['median'], d['min'], d['max'], d['median'],
                     d['count'], currency, d['volume'], d['first_ts'], d['last_ts']))
    finally:
        conn.close()
    return len(rows)


def last_day(name, source, kind):
    conn = db.connect()
    try:
        r = conn.execute('SELECT MAX(day) FROM price_daily WHERE market_hash_name=? AND source=? AND kind=?',
                         (name, source, kind)).fetchone()
    finally:
        conn.close()
    return r[0] if r else None


# Phase D (owner, 2026-10-12): 90 days, not a year. The whole-market reads add
# ~25,000 rows (~5 MB) a day and only ~800 are items you hold or watch.
THIN_AFTER_DAYS = 90
THIN_KEY = 'prices.thin.until'


def thin(now=None, keep_names=None):
    """Phase 9 (owner, 2026-10-09: "thin after a year"; Phase D, 2026-10-12: after
    90 days). price_daily rows over THIN_AFTER_DAYS old keep the latest day of each ISO week per item,
    marketplace and series, for items you neither hold nor watch
    (pricing.tracked_names()); those keep every day. Nothing is thinned while
    that set is empty (it would thin everything). Only days since the last
    cut-off are looked at (less 8 days, so a split week is finished later),
    so the first run after the cut-off moved thins the whole gap once.
    -> {deleted}"""
    now = clock.now() if now is None else now
    if keep_names is None:
        from portfolio import pricing
        keep_names = pricing.tracked_names()
    if not keep_names:
        return {'deleted': 0, 'skipped': 'nothing held or watched'}
    cut = day_of(now - THIN_AFTER_DAYS * DAY)
    last = db.get_setting(THIN_KEY)
    if last == cut:
        return {'deleted': 0}
    since = (datetime.date.fromisoformat(last) - datetime.timedelta(days=8)).isoformat() if last else ''
    conn = db.connect()
    try:
        rows = [tuple(r) for r in conn.execute(
            'SELECT market_hash_name, source, kind, win, day FROM price_daily WHERE day>=? AND day<?', (since, cut))
            if r[0] not in keep_names]
        latest = {}
        for name, src, kind, win, day in rows:
            key = (name, src, kind, win) + tuple(datetime.date.fromisoformat(day).isocalendar())[:2]
            latest[key] = max(latest.get(key, day), day)
        gone = [r for r in rows if r[4] != latest[r[:4] + tuple(datetime.date.fromisoformat(r[4]).isocalendar())[:2]]]
        with conn:
            conn.executemany('DELETE FROM price_daily WHERE market_hash_name=? AND source=? AND kind=? AND win=? '
                             'AND day=?', gone)
    finally:
        conn.close()
    db.set_setting(THIN_KEY, cut)
    return {'deleted': len(gone)}


def job():
    return {'rollup': rollup(), 'compact': compact(), 'thin': thin()}


scheduler.register('prices.rollup', 6 * 3600, job)
scheduler.register('prices.roll_warm', ROLL_EVERY_S, roll_warm)


def fx_history():
    """Each day's rate from the book currency (GBP) to every shown one, so
    History converts every day at that day's rate (core/fx.backfill)."""
    from portfolio import pricing
    return {'fx': fx.backfill(pricing.currency())}


scheduler.register('fx.history', 6 * 3600, fx_history)


# ── the series behind the charts ─────────────────────────────────────────

def _since(rng, now):
    if rng not in RANGES:
        raise ValueError('range must be 7d, 30d, 90d, 1y or all.')
    n = RANGES[rng]
    return None if n is None else day_of(now - (n - 1) * DAY)


def _flagged(source):
    """{(name, ts): reason} of every price flag ever raised for this source."""
    conn = db.connect()
    try:
        rows = conn.execute("SELECT name, reason, detail, status FROM flags WHERE kind='price'").fetchall()
    finally:
        conn.close()
    out = {}
    for r in rows:
        d = json.loads(r['detail'] or '{}')
        if d.get('source') == source and d.get('ts') is not None:
            say = {'dismissed': ' (you dismissed this flag)', 'corrected': ' (you typed a correction)'}
            out[(r['name'], int(d['ts']))] = r['reason'] + say.get(r['status'], '')
    return out


def _daily_values(names, source, until_day=None):
    """{name: [(day, {price, currency, basis, min, max, kind, win, first_ts, last_ts})]} oldest first."""
    from marketplaces import registry
    from portfolio import pricing
    names = sorted(set(names))
    if not names:
        return {}
    rolled()
    conn = db.connect()
    try:
        rows = conn.execute('SELECT * FROM price_daily WHERE source=? AND market_hash_name IN (%s) ORDER BY day'
                            % ','.join('?' * len(names)), [source] + names).fetchall()
        raw = conn.execute('SELECT market_hash_name, kind, win, ts FROM price_points WHERE source=? AND '
                           'market_hash_name IN (%s)' % ','.join('?' * len(names)), [source] + names).fetchall()
    finally:
        conn.close()
    title = registry.title(source)
    by = {}
    for r in rows:
        by.setdefault((r['market_hash_name'], r['day']), {})[(r['kind'], r['win'] or None)] = r
    ts_by = {}
    for r in raw:
        ts_by.setdefault((r['market_hash_name'], day_of(r['ts']), r['kind'], r['win']), []).append(r['ts'])
    out = {}
    for (name, day), series in sorted(by.items(), key=lambda kv: kv[0][1]):
        for kind, win, basis in pricing.LADDER:
            r = series.get((kind, win))
            if r is None or (kind == 'sale_agg' and not r['volume']):
                continue
            out.setdefault(name, []).append((day, {
                'price': r['close'], 'currency': r['currency'], 'basis': basis.format(title=title),
                'min': r['min'], 'max': r['max'], 'count': r['count'], 'kind': kind, 'win': win,
                'ts': set(ts_by.get((name, day, kind, win), [])) | {r['first_ts'], r['last_ts']}}))
            break
    return out


def _fx(cur):
    from portfolio import pricing
    home = pricing.currency()
    if cur == home:
        return home, None, None
    r = fx.rate(cur, home)
    if not r:
        return cur, None, (f'These prices are in {cur} and there is no {cur} to {home} exchange rate yet, so the '
                           f'chart stays in {cur}.')
    info = {'rate': r['rate'], 'date': r['date'], 'source': r['source'], 'stale': r['stale'],
            'label': fx.label(r, cur, home), 'base': cur, 'to': home}
    return home, info, None


def _day_rate(info, day):
    """(rate, fx_day) for one chart day: that day's stored rate when there is
    one (fx_day = its date), else today's (fx_day None)."""
    if not info:
        return 1.0, None
    r = fx.rate_on(info['base'], info['to'], day)
    return (r['rate'], r['date']) if r else (info['rate'], None)


def _fx_notes(info, days, used):
    """The conversion note: how many days used their own day's rate."""
    if not info or not days:
        return []
    if used == days:
        return [f"Converted at each day's stored exchange rate ({info['base']}→{info['to']}, ECB where it publishes)."]
    if used == 0:
        return [f"Converted at {info['label']}: today's stored rate, used for every day shown."]
    return [f"Converted {used} of {days} days at that day's stored exchange rate; the other {days - used} at "
            f"{info['label']}: today's stored rate (no rate stored for those days)."]


def _title(source):
    from marketplaces import registry
    return registry.title(source)


def series(name, source, rng='30d'):
    """One holding's price per day: {name, source, currency, fx, notes, points:
    [{day, ts, price, min, max, count, basis, market, flagged, flag_reason, original?, fx_day?}]}"""
    title = _title(source)
    since = _since(rng, clock.now())
    vals = _daily_values([name], source).get(name, [])
    flagged = _flagged(source)
    src_cur = vals[-1][1]['currency'] if vals else None
    cur, info, note = _fx(src_cur) if src_cur else (None, None, None)
    pts = []
    used = 0
    for day, v in vals:
        if since and day < since:
            continue
        k, fx_day = _day_rate(info, day)
        used += fx_day is not None
        reason = next((flagged[(name, t)] for t in sorted(v['ts']) if (name, t) in flagged), None)
        p = {'day': day, 'source': source, 'price': round(v['price'] * k, 2), 'min': round(v['min'] * k, 2),
             'max': round(v['max'] * k, 2), 'count': v['count'], 'basis': v['basis'],
             'flagged': reason is not None, 'flag_reason': reason, 'market': title}
        if info:
            p['original'] = {'price': v['price'], 'currency': v['currency']}
            p['fx_day'] = fx_day
        pts.append(p)
    notes = ([note] if note else []) + _fx_notes(info, len(pts), used)
    return {'name': name, 'source': source, 'market': title, 'range': rng, 'currency': cur, 'fx': info, 'notes': notes, 'points': pts}


def portfolio_series(source, rng='30d', steamid=None):
    """The value of what you hold now, at each day's prices: {currency, fx,
    notes, points: [{day, value, valued, of, carried, flagged}]}. A holding
    with no price that day uses its last earlier price (counted in
    `carried`); one with no price yet is not valued (valued < of)."""
    title = _title(source)
    from portfolio import holdings
    since = _since(rng, clock.now())
    rows = holdings.list_holdings(steamid)
    qty = {}
    for r in rows:
        qty[r['market_hash_name']] = qty.get(r['market_hash_name'], 0) + r['quantity']
    vals = _daily_values(list(qty), source)
    flagged = _flagged(source)
    curs = {v[-1][1]['currency'] for v in vals.values() if v}
    src_cur = sorted(curs)[0] if curs else None
    cur, info, note = _fx(src_cur) if src_cur else (None, None, None)
    days = sorted({d for v in vals.values() for d, _ in v})
    by = {n: dict(v) for n, v in vals.items()}
    last, pts, used = {}, [], 0
    for day in days:
        k, fx_day = _day_rate(info, day)
        total, carried, flag = 0.0, 0, 0
        for n in qty:
            v = by.get(n, {}).get(day)
            if v is not None:
                last[n] = v
                if any((n, t) in flagged for t in v['ts']):
                    flag += 1
            elif n in last:
                carried += 1
            else:
                continue
            total += last[n]['price'] * k * qty[n]
        if since and day < since:
            continue
        used += bool(info) and fx_day is not None
        pts.append({'day': day, 'source': source, 'value': round(total, 2), 'valued': len(last), 'of': len(qty), 'carried': carried,
                    'flagged': flag, 'fx_day': fx_day, 'market': title})
    notes = ([note] if note else []) + _fx_notes(info, len(pts), used)
    if len(curs) > 1:
        notes.append(f"Prices came in more than one currency ({', '.join(sorted(curs))}).")
    return {'source': source, 'range': rng, 'currency': cur, 'fx': info, 'notes': notes, 'points': pts,
            'market': title, 'basis': f"What you own today, at {title}'s price on each day"}


def sources_for(name):
    """Every source with a stored daily price for this item (Steam, DMarket,
    a SteamApis line...), in the chart's fixed order."""
    rolled()
    conn = db.connect()
    try:
        got = {r[0] for r in conn.execute('SELECT DISTINCT source FROM price_daily WHERE market_hash_name=?', (name,))}
    finally:
        conn.close()
    return sorted(got, key=lambda s: (LINE_ORDER.index(s) if s in LINE_ORDER else len(LINE_ORDER), s))


# A source keeps its line colour whatever else is on the chart (charts.js).
LINE_ORDER = ['skinport', 'dmarket', 'waxpeer', 'steam', 'csfloat', 'buff163_steamapis']


def lines_for(name, skip=(), rng='all'):
    """Phase 3, for the tracker's Price History: every ticked marketplace's
    daily line for one item, in the book currency (each day at that day's
    rate), except the sources in `skip` (the tracker draws its own Steam and
    Skinport). -> [{source, market, slot, points: [{day, price}]}]"""
    from marketplaces import markets
    out = []
    for s in series_all(name, rng)['lines']:
        if s['source'] in skip:
            continue
        label = markets.label(s['source'], s['market'])
        out.append({'source': s['source'], 'market': label, 'slot': s['slot'],
                    'points': [{'day': p['day'], 'price': p['price']} for p in s['points']]})
    return out


def moves(names, recent_days=1, base_days=14, skip=('steam', 'skinport')):
    """Phase 4: how far each item's price moved on every other ticked
    marketplace: the latest day's close against the median close of the
    days before it (at least 3). -> {name: [{source, market, change_pct, days}]}"""
    from marketplaces import markets
    names = sorted({n for n in names if n})
    if not names:
        return {}
    rolled()
    sel = set(markets.selected_ids())
    since = day_of(clock.now() - (recent_days + base_days) * DAY)
    conn = db.connect()
    try:
        rows = conn.execute('SELECT market_hash_name, source, kind, day, close FROM price_daily WHERE day>=? AND '
                            'market_hash_name IN (%s) ORDER BY day' % ','.join('?' * len(names)),
                            [since] + names).fetchall()
    finally:
        conn.close()
    by = {}
    for r in rows:
        src = r['source']
        if src in skip or markets.SOURCE_MARKET.get(src, src) not in sel:
            continue
        by.setdefault((r['market_hash_name'], src, r['kind']), []).append((r['day'], r['close']))
    out = {}
    best_kind = {}
    for (n, src, kind), pts in by.items():
        if len(pts) < 4:
            continue
        recent, base = pts[-recent_days:], pts[:-recent_days]
        b = statistics.median(c for _, c in base)
        if not b:
            continue
        chg = round((statistics.median(c for _, c in recent) - b) / b * 100.0, 1)
        k = (n, src)
        if k in best_kind and best_kind[k][0] >= len(pts):     # one series a marketplace: the longest
            continue
        best_kind[k] = (len(pts), chg)
    for (n, src), (days, chg) in best_kind.items():
        label = markets.label(src)
        out.setdefault(n, []).append({'source': src, 'market': label, 'change_pct': chg, 'days': days})
    return out


def series_all(name, rng='30d'):
    """v1.2 step 5: one line per source for the item chart. A line that
    could not be put in the book's currency (no exchange rate) is listed in
    `apart` with why, never drawn on the same axis or dropped silently.
    -> {name, range, currency, lines: [series()...], apart: [{source, market, why}]}"""
    from portfolio import pricing
    from marketplaces import markets
    home = pricing.currency()
    lines, apart = [], []
    for src in markets.filter_sources(sources_for(name)):     # only marketplaces ticked in Settings
        s = series(name, src, rng)
        s['slot'] = LINE_ORDER.index(src) if src in LINE_ORDER else len(LINE_ORDER)
        if not s['points']:
            continue
        if s['currency'] != home:
            apart.append({'source': src, 'market': s['market'],
                          'why': (s['notes'] or [f'No exchange rate into {home} yet.'])[0]})
            continue
        lines.append(s)
    return {'name': name, 'range': rng, 'currency': home, 'lines': lines, 'apart': apart}


# ── v1.4: the sparklines in the holdings list ────────────────────────────

SPARK_DAYS = 90
SPARK_BY_NAME = 50          # up to this many items: read by name, else one pass over every item


def sparklines(source, steamid=None, days=SPARK_DAYS):
    """Compact daily series for every holding in view, in ONE pass over
    price_daily (no rollup, no per-item query): {source, currency, days,
    until, series: {name: [[day, price], ...]}} oldest first, the last
    `days` days; a name with no stored day is left out (the row says "no
    history yet"). One price per day by the valuation ladder, as the charts.
    Converted at today's stored rate when the source quotes in another
    currency (the shape and the % change do not depend on it)."""
    from portfolio import holdings
    names = {r['market_hash_name'] for r in holdings.list_holdings(steamid)}
    return _spark_series(source, names, days)


def _spark_series(source, names, days=SPARK_DAYS):
    from portfolio import pricing
    now = clock.now()
    since, until = day_of(now - (days - 1) * DAY), day_of(now)
    names = set(names)
    conn = db.connect()
    try:
        if len(names) <= SPARK_BY_NAME:
            # a few items (the item window): by name, on the table's key. Read
            # every item's days and kept one, 1 s of the window's 1.5 s (25 Oct 2026)
            rows = []
            for n in names:
                rows += conn.execute('SELECT market_hash_name, kind, win, day, close, currency, volume FROM price_daily '
                                     'WHERE market_hash_name=? AND source=? AND day BETWEEN ? AND ?',
                                     (n, source, since, until)).fetchall()
        else:
            rows = conn.execute('SELECT market_hash_name, kind, win, day, close, currency, volume FROM price_daily '
                                'WHERE source=? AND day BETWEEN ? AND ?', (source, since, until)).fetchall()
    finally:
        conn.close()
    rank = {(k, w or ''): i for i, (k, w, _) in enumerate(pricing.LADDER)}
    best = {}
    for r in rows:
        n = r['market_hash_name']
        i = rank.get((r['kind'], r['win'] or ''))
        if n not in names or i is None or (r['kind'] == 'sale_agg' and not r['volume']):
            continue
        k = (n, r['day'])
        if k not in best or i < best[k][0]:
            best[k] = (i, r['close'], r['currency'])
    curs = {c for _, _, c in best.values() if c}
    src_cur = sorted(curs)[0] if curs else pricing.currency()
    cur, info, _ = _fx(src_cur)
    k = info['rate'] if info else 1.0
    series = {}
    for (n, day), (_, close, _c) in sorted(best.items(), key=lambda kv: kv[0][1]):
        series.setdefault(n, []).append([day, round(close * k, 2)])
    return {'source': source, 'currency': cur, 'days': days, 'until': until, 'series': series}


def item_sparks(name, sources, days=SPARK_DAYS):
    """v1.4.1: one item's sparkline series per source, worked exactly as the
    list's sparklines() (same ladder, same rate), for the item window's top
    figures: {until, days, series: {source: [[day, price], ...]}}; a source
    with no stored day is left out."""
    series, until = {}, day_of(clock.now())
    for sid in sources:
        s = _spark_series(sid, {name}, days)
        until = s['until']
        if name in s['series']:
            series[sid] = s['series'][name]
    return {'until': until, 'days': days, 'series': series}
