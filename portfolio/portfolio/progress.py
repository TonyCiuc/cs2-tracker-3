"""portfolio/progress.py -- the onboarding progress card:

  "Steam history 38 of 96 pages · about 6 h left"

v1.1.1 (owner): no "Costs found X of Y" in the text any more; the hero's
"costed N of M" is the single count. `costs` (holdings with a cost, or with a
pending proposal) is still returned for the card's other uses.
History pages = the older-history read's pages, per account and summed (the
total is known after its first page). The ETA is the pages left at the
read's pace (at most PAGES_PER_HOUR), plus any running Steam wait on the
Market family: core/eta.py, the friend-copy note §3.3 formula. All local
data; nothing here sends a request.
"""
from core import backoff, clock, db, eta, fetch_status
from portfolio import corrections, holdings
from steam import market_backfill as backfill


def _costs():
    conn = db.connect()
    try:
        total = conn.execute('SELECT COUNT(*) FROM holdings h WHERE quantity>0 AND ' + holdings.ACTIVE).fetchone()[0]
        costed = conn.execute('SELECT COUNT(*) FROM holdings h WHERE quantity>0 AND buy_price IS NOT NULL AND '
                              + holdings.ACTIVE).fetchone()[0]
        proposed = conn.execute("SELECT COUNT(DISTINCT c.holding_id) FROM price_corrections c JOIN holdings h "
                                "ON h.id=c.holding_id WHERE c.status='pending' AND h.quantity>0 "
                                'AND h.buy_price IS NULL').fetchone()[0]
    finally:
        conn.close()
    return {'holdings': total, 'costed': costed, 'proposed': proposed, 'found': costed + proposed}


def history():
    st = backfill.status()
    accts = st['accounts']
    read = sum(a['pages'] for a in accts)
    known = [a for a in accts if a['pages_total'] is not None]
    total = sum(a['pages_total'] for a in known) if accts and len(known) == len(accts) else None
    done = bool(accts) and all(a['status'] == backfill.COMPLETE for a in accts)
    left = None
    if total is not None:
        # the pages not read yet, plus the one verifying page each walk ends with
        left = 0 if done else sum(max(0, a['pages_total'] - a['pages']) + 1 for a in accts
                                  if a['status'] not in (backfill.COMPLETE, backfill.STOPPED))
    run = st['run']
    wait = backoff.until('steam', 'market')
    secs = eta.seconds(left, backfill.PAGES_PER_HOUR, wait, clock.now()) if left is not None else None
    held = (run.get('last') or {}).get('held') if run.get('state') == backfill.RUNNING else None
    return {'pages_read': read, 'pages_total': total, 'pages_left': left, 'complete': done,
            'state': run.get('state'), 'stopped_by': run.get('stopped_by'), 'auto': st['auto'],
            'held': held, 'last': run.get('last'), 'accounts': accts,
            'eta': {'seconds': secs, 'text': eta.text(secs) if left is not None else 'after the first page'},
            'per_hour': backfill.PAGES_PER_HOUR}


def card():
    c = _costs()
    h = history()
    parts = []
    if h['pages_total'] is not None:
        parts.append(f"Steam history {h['pages_read']} of {h['pages_total']} pages")
    elif h['accounts']:
        parts.append('Steam history: starting')
    if h['complete']:
        parts.append('history read')
    elif h['state'] == backfill.RUNNING and h['pages_left']:
        parts.append(f"{h['eta']['text']} left")
    return {'text': ' · '.join(parts) or 'Steam history: not started', 'costs': c, 'history': h,
            'pending': {'purchase': len(corrections.listing(corrections.PURCHASE)),
                        'token': len(corrections.listing(corrections.TOKEN))},
            'waiting_fx': corrections.waiting_fx()}


def _eta_job():
    h = history()
    if h['state'] != backfill.RUNNING or not h['pages_left']:
        return None
    return {'source': 'steam', 'family': 'market', 'label': 'Older Market history',
            'remaining': h['pages_left'], 'per_hour': backfill.PAGES_PER_HOUR, 'held': h['held']}


fetch_status.register_job(_eta_job)
