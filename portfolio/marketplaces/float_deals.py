"""marketplaces/float_deals.py -- a listing cheap for its float (1 Nov 2026).

owner: "display the float anywhere possible when the price is reasonable or low
for that float specifically, basd on the float and wear etc." He chose
"Listings only": a listing is compared with the current listings of the same
item at a similar float, on every marketplace that gives floats (CSFloat,
DMarket, Waxpeer: marketplaces/floats.py); a deal is at least DEAL_PCT under
them; for the items he opens (Floats), holds or watches.

  mark(rows, price)   each listing with a float and a price compared with the
                      NEAR_K nearest floats among the others (same item, same
                      Doppler phase, at most NEAR_GAP away; NEAR_MIN or more of
                      them): 'deal': {pct, usual, near} when its price is at
                      least DEAL_PCT under their median ("usual")
  remember(name, rows)  the deals of one item, kept KEEP_S (also "none")
  deals(names)        {name: {at, deals: [...]}} for the items kept
  job()               every EVERY_S: the next item you watch or hold (an exterior,
                      so it has floats), read on the ticked marketplaces

Prices are GBP. Sends nothing itself; job() asks floats.find (its own pacing,
each marketplace's saved key, its 5-minute keep).
"""
import json
import re
import statistics

from core import clock, db, fx, scheduler

DEAL_PCT = 10            # owner: "10% cheaper"
NEAR_K = 6
NEAR_MIN = 4             # fewer listings near it: too few to say what is usual
NEAR_GAP = 0.06          # a float further than this isn't "similar"
KEEP_S = 2 * 86400
MAX_KEPT = 400           # items kept (the oldest go)
MAX_DEALS = 5            # deals kept an item, the biggest first
EVERY_S = 600
STORE_KEY = 'float_deals'
CURSOR_KEY = 'float_deals.cursor'
_WEAR = re.compile(r' \((Factory New|Minimal Wear|Field-Tested|Well-Worn|Battle-Scarred)\)$')


def mark(rows, price='gbp'):
    """Adds 'deal' to each row cheap for its float. -> rows"""
    pts = [(i, float(r['float']), float(r[price]), r.get('phase')) for i, r in enumerate(rows)
           if r.get('float') is not None and r.get(price)]
    for i, f, p, ph in pts:
        near = sorted((abs(f2 - f), p2) for j, f2, p2, ph2 in pts if j != i and ph2 == ph and abs(f2 - f) <= NEAR_GAP)[:NEAR_K]
        if len(near) < NEAR_MIN:
            continue
        usual = statistics.median(p2 for _, p2 in near)
        pct = (usual - p) / usual * 100 if usual > 0 else 0
        if pct >= DEAL_PCT:
            rows[i]['deal'] = {'pct': int(pct), 'usual': round(usual, 2), 'near': len(near)}
    return rows


def _kept():
    try:
        d = json.loads(db.get_setting(STORE_KEY) or '{}')
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def remember(name, rows, now=None):
    """Keep one item's deals (rows already marked), the biggest first; none is kept too (checked)."""
    now = int(now or clock.now())
    got = sorted((r for r in rows if r.get('deal')), key=lambda r: (-r['deal']['pct'], r.get('gbp') or 0))[:MAX_DEALS]
    d = _kept()
    d[name] = {'at': now, 'deals': [{k: r.get(k) for k in ('market', 'label', 'float', 'gbp', 'seed', 'phase', 'url', 'inspect')}
                                    | {'pct': r['deal']['pct'], 'usual': r['deal']['usual']} for r in got]}
    keep = sorted(d.items(), key=lambda kv: -int(kv[1].get('at') or 0))[:MAX_KEPT]
    db.set_setting(STORE_KEY, json.dumps(dict(keep)))
    return d[name]


def deals(names, now=None):
    now = int(now or clock.now())
    d = _kept()
    return {n: d[n] for n in names if n in d and now - int(d[n].get('at') or 0) < KEEP_S}


def targets():
    """The items to check by themselves: what you watch, then what you hold; each with an exterior."""
    from portfolio import pricing
    held = sorted(pricing._held_names())
    out = []
    for n in pricing.watched() + held:
        if _WEAR.search(n) and n not in out:
            out.append(n)
    return out


def check(name):
    """One item read on the ticked marketplaces with floats, marked and kept. -> its kept entry"""
    from marketplaces import floats, markets
    ticked = [m for m in floats.MARKETS if m in set(markets.selected_ids())]
    found = floats.find(name, 0, 1, markets=ticked) if ticked else {}
    r = (fx.rate('USD', 'GBP') or {}).get('rate')
    rows = []
    for mid, ans in found.items():
        for x in ans.get('rows') or []:
            rows.append(dict(x, label=ans.get('label') or mid, gbp=round(x['price'] * r, 2) if r else None))
    return remember(name, mark(rows))


def job():
    """Every EVERY_S: the next item of targets() (a cursor goes round them)."""
    names = targets()
    if not names:
        return {'checked': None}
    k = int(db.get_setting(CURSOR_KEY) or 0) % len(names)
    db.set_setting(CURSOR_KEY, k + 1)
    got = check(names[k])
    return {'checked': names[k], 'deals': len(got['deals'])}


scheduler.register('marketplaces.float_deals', EVERY_S, job)
