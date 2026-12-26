"""portfolio/advice.py -- Buy, Sell or Wait for one item (1 Nov 2026).

owner: "based on data and analytics, recomend it's a good time to buy, sell or
wait ... Make this data right and correct when buying the skin or selling the
skin without making a bad mistake." He chose: Cautious (Buy or Sell only on
strong evidence, otherwise Wait with the reason), judged over weeks to two
months, and Steam's whole sales history read for any item he opens.

LIKE WITH LIKE. Steam's prices are wallet money, about a quarter over the cash
marketplaces (AK-47 | Redline (FT), 1 Nov: £23.43 on Steam, £17.76 on
CSFloat). Comparing a cash listing with Steam's usual price would call nearly
everything a bargain, so nothing here does:
  * buying: the cheapest cash listing now against the same marketplaces'
    usual cheapest listing, the median day of the last 30 days the app
    recorded (price_daily, kind ask: every marketplace but Steam, in pounds
    at each day's stored rate), only marketplaces with a price now and at
    least MIN_DAYS of the 30 recorded;
  * selling: what it really sold for on Skinport (a cash marketplace; its
    sales API gives the 7, 30 and 90 days' median and count for every item):
    this week against the last three months;
  * the trend: the same marketplaces' usual cheapest listing this week against
    the three weeks before, and Skinport's sales this week against the month.

CAUTIOUS. Buy needs the cheapest cash listing BUY_GAP or more under its usual,
listings and sales not falling FALLING or more, a price read in the last
FRESH_H hours and SALES_MIN sales in 30 days (it can be sold again). CHECK_GAP
or more under: "check it first" (a phase, a float, stickers or a mistaken
price), never Buy. Sell needs this week's sales SELL_UP or more over the
three months' and not still climbing RISING or more. Too little data: said,
never guessed. Every verdict carries its numbers and why.

  advise(name, rows, sales, now)   rows: all_prices' rows for the item (GBP),
                                   sales: Skinport's {v7_median, v7_volume, ...}
"""
import statistics

from core import clock, db, fx

BUY_GAP = 8.0
CHECK_GAP = 30.0
FALLING = -5.0
RISING = 5.0
SELL_UP = 8.0
SELL_LOW = -8.0
FAST = -10.0             # this week's sales this far under the month's: falling fast, no call either way
MIN_SAVING = 0.02        # a buy saves at least this much: on a 10p case a penny is 10%
# a Doppler's phases are priced far apart and every price list and Skinport's sales mix them under one name
# (Butterfly Knife | Doppler (FN), 1 Nov: "falling fast" was only the mix of phases sold changing)
PHASED = (' | Doppler', ' | Gamma Doppler')
MIN_DAYS = 14
SALES_MIN = 10
FRESH_H = 24
WINDOW = 30
DAY = 86400


def _day(ts):
    import time
    return time.strftime('%Y-%m-%d', time.gmtime(ts))


def _gbp(cur, day, cache):
    """GBP for one unit of `cur` on `day` (that day's stored rate, else today's), or None."""
    if cur in (None, 'GBP'):
        return 1.0
    if (cur, day) not in cache:
        r = fx.rate_on(cur, 'GBP', day) or fx.rate(cur, 'GBP')
        cache[(cur, day)] = r['rate'] if r else None
    return cache[(cur, day)]


def cash_days(name, now=None, days=60):
    """{source: {day: price}}: each cash marketplace's usual listing price each day (that day's median
    reading of its cheapest listing), in pounds, the last `days` days."""
    now = int(clock.now() if now is None else now)
    since = _day(now - (days - 1) * DAY)
    conn = db.connect()
    try:
        rows = conn.execute("SELECT source, day, median, currency FROM price_daily WHERE market_hash_name=? AND kind='ask' "
                            "AND source!='steam' AND day>=? ORDER BY day", (name, since)).fetchall()
    finally:
        conn.close()
    return days_from(rows)


def days_from(rows, cache=None):
    """cash_days' answer from its price_daily rows (source, day, median, currency), in day order.
    Smart (portfolio/smart.py) reads many items' rows at once and calls this for each."""
    out, cache = {}, ({} if cache is None else cache)
    for r in rows:
        k = _gbp(r['currency'], r['day'], cache)
        if k and r['median'] and r['median'] > 0:
            out.setdefault(r['source'], {})[r['day']] = round(r['median'] * k, 4)
    return out


def steam_days(name, now=None, days=365):
    """Steam's sales each day (its whole history, read signed in: steam/prices.py), the last `days`, in
    pounds: [{day, price, volume}]. Steam's prices are wallet money: shown, never compared with cash ones."""
    now = int(clock.now() if now is None else now)
    conn = db.connect()
    try:
        rows = conn.execute("SELECT day, median, volume, currency FROM price_daily WHERE market_hash_name=? AND source='steam' "
                            "AND kind='sale_daily' AND day>=? ORDER BY day", (name, _day(now - (days - 1) * DAY))).fetchall()
    finally:
        conn.close()
    cache = {}
    out = []
    for r in rows:
        k = _gbp(r['currency'], r['day'], cache)
        if k and r['median']:
            out.append({'day': r['day'], 'price': round(r['median'] * k, 2), 'volume': r['volume']})
    return out


def held(name):
    """{qty, cost (average a copy, pounds) or None}: the copies of it you hold, on every account."""
    conn = db.connect()
    try:
        rows = conn.execute('SELECT quantity, buy_price, buy_currency, cost_known FROM holdings '
                            'WHERE market_hash_name=? AND quantity>0', (name,)).fetchall()
    finally:
        conn.close()
    qty = sum(r['quantity'] or 0 for r in rows)
    spent = known = 0
    for r in rows:
        if r['buy_price'] is None:
            continue
        n = r['quantity'] if r['cost_known'] is None else r['cost_known']
        k = 1.0 if (r['buy_currency'] or 'GBP') == 'GBP' else ((fx.rate(r['buy_currency'], 'GBP') or {}).get('rate'))
        if k and n:
            spent += r['buy_price'] * k * n
            known += n
    return {'qty': qty, 'cost': round(spent / known, 2) if known else None, 'costed': known}


def _pct(a, b):
    return (a - b) / b * 100 if a is not None and b else None


def _fresh(r):
    return (r.get('price') is not None and not r.get('stale') and not r.get('check') and not r.get('none_listed')
            and (r.get('age_h') is None or r['age_h'] <= FRESH_H))


def _money(v):
    return f'£{v:,.2f}'


def judge(rows, days, sales, own, now, name=''):
    """The verdicts from what is known (see the module's note). -> {buy, sell, facts}"""
    cash = [r for r in rows if r.get('cash') and r.get('id') != 'steam' and _fresh(r)]
    cheapest = min(cash, key=lambda r: r['price']) if cash else None
    today, cut = _day(now), _day(now - (WINDOW - 1) * DAY)
    week = _day(now - 6 * DAY)
    core = [s for s, d in days.items() if sum(1 for day in d if day >= cut) >= MIN_DAYS and any(r['id'] == s for r in cash)]
    per_day = {}
    for s in core:
        for day, p in days[s].items():
            if day >= cut:
                per_day.setdefault(day, []).append(p)
    lows = {day: min(ps) for day, ps in per_day.items() if len(ps) >= max(1, len(core) // 2 + len(core) % 2)}
    usual = statistics.median(lows.values()) if lows else None
    this_week = [p for day, p in lows.items() if day >= week]
    before = [p for day, p in lows.items() if day < week]
    trend = _pct(statistics.median(this_week), statistics.median(before)) if len(this_week) >= 3 and len(before) >= 7 else None
    now_core = min((r['price'] for r in cash if r['id'] in core), default=None)
    gap = -_pct(now_core, usual) if now_core is not None and usual else None
    v7, v30, v90 = (sales or {}).get('v7_median'), (sales or {}).get('v30_median'), (sales or {}).get('v90_median')
    n7, n30 = (sales or {}).get('v7_volume') or 0, (sales or {}).get('v30_volume') or 0
    sales_trend = _pct(v7, v30) if v7 and v30 and n7 >= 3 else None
    sales_level = _pct(v7, v90) if v7 and v90 and n7 >= 3 else None
    sellers = sorted((r for r in rows if _fresh(r) and r.get('net') is not None and r.get('eligible', True)),
                     key=lambda r: -r['net'])
    best_cash = next((r for r in sellers if r.get('cash')), None)
    facts = {
        'cheapest': {k: cheapest.get(k) for k in ('id', 'label', 'price', 'age_h', 'url')} if cheapest else None,
        'usual_listing': round(usual, 2) if usual else None, 'core': core, 'days': len(lows), 'gap_pct': round(gap, 1) if gap is not None else None,
        'trend_pct': round(trend, 1) if trend is not None else None,
        'sales': {'v7': v7, 'n7': n7, 'v30': v30, 'n30': n30, 'v90': v90, 'n90': (sales or {}).get('v90_volume') or 0},
        'sales_trend_pct': round(sales_trend, 1) if sales_trend is not None else None,
        'sales_level_pct': round(sales_level, 1) if sales_level is not None else None,
        'best_sell': {k: best_cash.get(k) for k in ('id', 'label', 'price', 'net', 'cash', 'fee_pct', 'url')} if best_cash else None,
        'sellers': [{k: r.get(k) for k in ('id', 'label', 'price', 'net', 'cash', 'fee_pct', 'url')} for r in sellers[:4]],
        'held': own,
    }
    if own and own['qty'] and own['cost'] is not None and best_cash:
        facts['held']['profit_each'] = round(best_cash['net'] - own['cost'], 2)
    if any(p in name for p in PHASED):
        why = ["Its phases (Ruby, Sapphire, Phase 1 to 4...) sell for very different prices, and the marketplaces' price lists "
               "and Skinport's sales put them all under one name, so a usual price can't be told. Compare listings of the "
               "phase you want in Floats or on the marketplace."]
        no = {'action': 'unknown', 'headline': 'No call for a Doppler: its phases are mixed', 'reasons': why, 'confidence': 'low'}
        return {'buy': no, 'sell': dict(no), 'facts': facts}
    return {'buy': _buy(facts, gap, trend, sales_trend, n30, cheapest, now_core),
            'sell': _sell(facts, sales_level, sales_trend, trend, n30, n7), 'facts': facts}


def _conf(facts, n30):
    return 'high' if facts['days'] >= 25 and n30 >= 50 else 'medium'


def _buy(facts, gap, trend, sales_trend, n30, cheapest, now_core):
    short = []
    if not cheapest:
        return {'action': 'unknown', 'headline': 'No cash marketplace has a fresh price for it',
                'reasons': ['None of your ticked marketplaces (Steam aside) has listed it in the last day.'], 'confidence': 'low'}
    if facts['usual_listing'] is None:
        short.append(f"Too few days of listing prices recorded: it needs {MIN_DAYS} of the last {WINDOW} on a marketplace "
                     'that lists it now.')
    if n30 < SALES_MIN:
        short.append(f"Only {n30} sold on Skinport in 30 days: too few to know its usual price, or to sell it again easily.")
    if short:
        return {'action': 'unknown', 'headline': 'Not enough data to say', 'reasons': short, 'confidence': 'low'}
    c, u = cheapest['price'], facts['usual_listing']
    tip = []
    if cheapest['price'] < now_core - 0.005:
        tip.append(f"{cheapest['label']} has it for {_money(c)}, under the others (it has little price history here).")
    line = (f"Cheapest now {_money(now_core)}; the same marketplaces' cheapest was usually {_money(u)} over the last "
            f"{WINDOW} days ({facts['days']} days recorded).")
    trend_line = (f"Listings this week: {'+' if trend >= 0 else '−'}{abs(trend):.0f}% against the three weeks before."
                  if trend is not None else 'Not enough days yet to say which way listings are going.')
    s = facts['sales']
    sales_line = (f"Skinport sales: {_money(s['v7'])} this week, {_money(s['v30'])} over 30 days ({s['n30']} sold)."
                  if s['v7'] and s['v30'] else f"Skinport sales: {_money(s['v30'])} over 30 days ({s['n30']} sold)." if s['v30'] else '')
    reasons = [line, trend_line] + ([sales_line] if sales_line else []) + tip
    falling = (trend is not None and trend <= FALLING) or (sales_trend is not None and sales_trend <= FALLING)
    if gap >= CHECK_GAP:
        return {'action': 'check', 'headline': f'Check it first: {gap:.0f}% under its usual price',
                'reasons': ['That is far under what it usually lists for: make sure it is the same item (phase, float, '
                            'stickers) and not a mistaken or odd price before buying.'] + reasons, 'confidence': 'medium'}
    small = u - now_core < MIN_SAVING
    if gap >= BUY_GAP and not falling and not small:
        return {'action': 'buy', 'headline': f'Buy: {gap:.0f}% under its usual price', 'reasons': reasons, 'confidence': _conf(facts, n30)}
    if falling:
        head = 'Wait: prices are falling'
        why = 'Prices fell this week: it may get cheaper, so waiting costs nothing.'
    elif gap >= BUY_GAP and small:
        head = 'Wait: only a penny under its usual price'
        why = f'On a price this small {gap:.0f}% is about a penny: a good buy saves at least {_money(MIN_SAVING)}.'
    elif gap >= 0:
        head = f'Wait: only {gap:.0f}% under its usual price' if gap >= 1 else 'Wait: it is at its usual price'
        why = f'A good buy is at least {BUY_GAP:.0f}% under its usual price.'
    else:
        head = f'Wait: {-gap:.0f}% over its usual price'
        why = 'Listings are dearer than usual right now.'
    return {'action': 'wait', 'headline': head, 'reasons': [why] + reasons, 'confidence': _conf(facts, n30)}


def _sell(facts, level, sales_trend, trend, n30, n7):
    s, best = facts['sales'], facts['best_sell']
    if n30 < SALES_MIN or level is None:
        return {'action': 'unknown', 'headline': 'Not enough sales to say',
                'reasons': [f"Skinport sold {n30} in 30 days and {n7} this week: it needs {SALES_MIN} a month and 3 this week "
                            'to judge a good moment to sell.'], 'confidence': 'low'}
    line = (f"Skinport sales: {_money(s['v7'])} this week against {_money(s['v90'])} over three months "
            f"({'+' if level >= 0 else '−'}{abs(level):.0f}%).")
    reasons = [line]
    if best:
        reasons.append(f"Best now: {best['label']}, {_money(best['net'])} after its fee.")
    h = facts['held']
    if h and h.get('qty') and h.get('profit_each') is not None:
        p = h['profit_each']
        reasons.append(f"You hold {h['qty']}; at that price each makes {'+' if p >= 0 else '−'}{_money(abs(p))} over its cost {_money(h['cost'])}.")
    climbing = (trend is not None and trend >= RISING) or (sales_trend is not None and sales_trend >= RISING)
    if level >= SELL_UP and not climbing:
        return {'action': 'sell', 'headline': f'Sell: it sells {level:.0f}% over its usual', 'reasons': reasons,
                'confidence': 'high' if n30 >= 50 else 'medium'}
    if level >= SELL_UP:
        return {'action': 'wait', 'headline': 'Hold: high and still climbing', 'reasons': [
            'It sells well over its usual and is still going up: sell when it stops climbing.'] + reasons, 'confidence': 'medium'}
    if sales_trend is not None and sales_trend <= FAST:
        return {'action': 'wait', 'headline': 'Wait: falling fast', 'reasons': [
            f"This week's sales are {-sales_trend:.0f}% under the month's: it may fall further or bounce back, and "
            "nothing here can tell which, so there is no safe call either way. If you need the money, the best price "
            "now is below."] + reasons, 'confidence': 'low'}
    if level <= SELL_LOW:
        return {'action': 'wait', 'headline': f'Hold: it sells {-level:.0f}% under its usual', 'reasons': [
            'Selling now would lock in a low price.'] + reasons, 'confidence': 'high' if n30 >= 50 else 'medium'}
    return {'action': 'wait', 'headline': 'Hold: it sells near its usual price', 'reasons': [
        f'No edge in selling now: a good moment is {SELL_UP:.0f}% or more over its usual.'] + reasons,
        'confidence': 'high' if n30 >= 50 else 'medium'}


def advise(name, rows, sales, now=None):
    """-> {buy, sell, primary ('sell' when you hold it), facts, listings: [{day, price}] (the usual cheapest
    listing each day, for the chart)}"""
    now = int(clock.now() if now is None else now)
    days = cash_days(name, now)
    own = held(name)
    out = judge(rows, days, sales, own, now, name)
    lows = {}
    for d in days.values():
        for day, p in d.items():
            lows[day] = min(p, lows.get(day, p))
    out['listings'] = [{'day': d, 'price': round(p, 2)} for d, p in sorted(lows.items())]
    out['steam'] = steam_days(name, now)
    out['primary'] = 'sell' if own['qty'] else 'buy'
    out['rules'] = {'buy_gap': BUY_GAP, 'check_gap': CHECK_GAP, 'falling': FALLING, 'rising': RISING, 'sell_up': SELL_UP,
                    'sell_low': SELL_LOW, 'fast': FAST, 'min_saving': MIN_SAVING, 'min_days': MIN_DAYS, 'sales_min': SALES_MIN, 'window': WINDOW}
    return out
