#!/usr/bin/env python3
"""Full build, Step 9 (19 Oct 2026): the trial ~/cs2tracker-ops/deploy.sh runs
on copies of the live Portfolio before anything live changes.

    full_trial.py <code> <now> figures <trial>   old or new code on a copy: Home's
                                                 figures, Changes' count, timings
    full_trial.py <code> <now> read <trial> [raw]
                                                 new code: a saved Storage Units read
                                                 (<trial>/<raw>, .json or .json.gz; by
                                                 default raw-1988.json, the checkpoint-B
                                                 dry run) applied, then undone: the copy
                                                 must come back exactly
    full_trial.py <code> <now> firstday <trial>  new code (platform step 1): the jobs that run
                                                 in the first hours (costs recorded on each copy,
                                                 questions answered by themselves), what they
                                                 change, then every change undone: Home must
                                                 come back exactly
    full_trial.py <code> <now> logos <trial> <side>
                                                 one turn of the logos read (5 Nov 2026): the
                                                 deploy runs old and new code in turns, 3 each
    full_trial.py --compare old.json new.json read.json...
                                                 the verdict: exit 1 on any difference
                                                 that is not one of the intended ones
                                                 ('-' for no read)

The intended differences (listed when they show):
  * Needs you: the open "Never seen in your inventory" questions are no longer
    asked (Step 8: no storage guesses), so the count drops by exactly that many.
Everything else Home shows (worth, paid, profit, the change, movers, each
account's copies and worth) must be identical before any read.
  * 21 Oct 2026 (owner): every figure moves to your primary marketplace
    (it was each item's best place to sell). Both codes also work Home out on
    the primary (`on_primary`); the new code's figures must equal the old
    code's on the primary exactly, and the move is listed.
  * platform-7 (21 Oct 2026): a marketplace's odd latest price is held back
    at its week's median (pricing._hold_odd); the new code also works Home
    out without that (`unguarded`), which must equal the old code exactly,
    and the held items and the worth they move are listed.
  * Platform step 1: questions are answered by themselves from migration 28
    on, so Needs you counts nothing (the badge is still compared); every
    holding's cost must be its copies' average (copy_costs.check: none off). The Changes
rework adds the Timeline's timings and the dry-run preview of "answered by
themselves", which is off until you turn it on (it changes nothing here).
  * 19 Nov 2026 (owner): an item your primary has no price for is valued at
    the best other cash marketplace's price (dashboard._fill); the new code
    also works Home out without that (`unfilled`), which must equal the old
    code exactly, and the filled items and the worth they add are listed.
  * 20 Nov 2026 (stage 6, speed): no intended difference. The odd-price
    check reads the other marketplaces' latest prices from price_latest
    (the same rows), the Portfolio's view and Home's daily closes are kept
    in memory: every figure must be exactly the deployed code's.
"""
import gzip
import json
import statistics
import sys
import time


def _priced(markets):
    return [m['id'] for m in markets.view()['markets'] if m['selected'] and m.get('prices')]


def _quiet(wait_s=120):
    """Wait for the app's own background threads (core/warm rebuilds, a flag
    scan, picture copies) before a timing, so they are never timed with it."""
    import threading
    end = time.time() + wait_s
    for t in threading.enumerate():
        if t is not threading.current_thread() and t.daemon and t.name.split('.')[0] in ('warm', 'flags', 'strip', 'icons'):
            t.join(max(0.0, end - time.time()))


def _figures(code, now):
    sys.path.insert(0, code + '/portfolio')
    from core import db
    db.init()
    from portfolio import confirmations as cf, flags, price_history, summary
    # the flag scan is not part of this comparison: never due during the trial
    # (an expired scan since 26 Oct runs on a background thread and landed in
    # a timing: timeline item 0.2 s -> 0.88 s, the same code alone 0.18 s)
    flags._scanned_at[0] = time.time() + 10 ** 9
    day = price_history.day_of(now - 86400)

    def timed(fn, n=3):
        out, took = None, []
        for _ in range(n):
            _quiet()
            t0 = time.perf_counter()
            out = fn()
            took.append(time.perf_counter() - t0)
        return out, round(statistics.median(took), 3)
    s, t_summary = timed(lambda: summary.first_screen(None, mark=False, now=now, since_day=day))
    v, t_view = timed(cf.view)
    from portfolio import holdings
    _, t_holdings = timed(holdings.list_holdings)

    def home(s):
        out = {k: s[k] for k in ('worth', 'paid', 'profit', 'change')}
        out['movers'] = [(m['market_hash_name'], m['amount']) for m in s['movers']['up'] + s['movers']['down']]
        out['accounts'] = {a['steamid']: {k: a.get(k) for k in ('name', 'copies', 'worth', 'in_storage', 'storage_worth',
                                                                'paid', 'profit')} for a in s.get('accounts') or []}
        out['coverage'] = s.get('coverage')
        return out
    out = home(s)
    out['default_source'] = s.get('source')
    try:                                         # 21 Oct 2026: Home on your primary marketplace, with either code
        from marketplaces import markets
        from portfolio import dashboard
        prim = markets.primary()
        out['on_primary'] = {**home(summary.first_screen(None, mark=False, now=now, since_day=day,
                                                         view=dashboard.view(None, prim))), 'source': prim}
    except (ImportError, AttributeError):
        pass
    try:                                         # 21 Oct 2026 (platform-7): odd prices held back on the primary
        from portfolio import pricing
        keep = pricing._hold_odd
        out['held'] = sorted({h['market_hash_name'] for h in dashboard.view(None, prim)['holdings']
                              if (h.get('value') or {}).get('held')})
        pricing._hold_odd = lambda *a: None
        try:
            out['unguarded'] = home(summary.first_screen(None, mark=False, now=now, since_day=day,
                                                         view=dashboard.view(None, prim)))
        finally:
            pricing._hold_odd = keep
    except (ImportError, AttributeError, NameError):
        pass
    try:                                         # 14 Dec 2026: prices far above every other marketplace, held back
        from portfolio import pricing
        if hasattr(pricing, '_hold_far'):        # new code only: the deployed code has no such guard
            keep_far = pricing._hold_far
            out['far_held'] = sorted({h['market_hash_name'] for h in dashboard.view(None, prim)['holdings']
                                      if ((h.get('value') or {}).get('held') or {}).get('why') == 'others'})
            pricing._hold_far = lambda *a: None
            try:
                out['unfar'] = home(summary.first_screen(None, mark=False, now=now, since_day=day,
                                                         view=dashboard.view(None, prim)))
            finally:
                pricing._hold_far = keep_far
    except (ImportError, AttributeError, NameError):
        pass
    try:                                         # 24 Oct 2026 (asking price step 4): worth capped at the listing
        from portfolio import pricing
        keep_cap = pricing._cap
        pricing._cap = lambda *a: None
        try:
            out['uncapped'] = home(summary.first_screen(None, mark=False, now=now, since_day=day,
                                                        view=dashboard.view(None, prim)))
            plain = {m: dashboard.view(None, m)['hero'] for m in _priced(markets)}
        finally:
            pricing._cap = keep_cap
        capped = {m: dashboard.view(None, m) for m in plain}
        out['cap_effect'] = {m: {'source': plain[m]['source'], 'before': plain[m]['value_total'],
                                 'after': v['hero']['value_total'],
                                 'capped': sum(1 for h in v['holdings'] if (h.get('value') or {}).get('capped')),
                                 'none_listed': sum(1 for h in v['holdings'] if (h.get('value') or {}).get('none_listed'))}
                             for m, v in capped.items() if v['hero']['source'] == m}
    except (ImportError, AttributeError, NameError):
        pass
    try:                                         # 19 Nov 2026 (owner): gaps on the primary filled from another marketplace
        if hasattr(dashboard, '_fill'):
            fv = dashboard.view(None, prim)
            out['filled'] = {'hero': fv['hero'].get('filled'),
                             'names': sorted({h['market_hash_name'] for h in fv['holdings'] if (h.get('value') or {}).get('fallback')})}
            keep_fill = dashboard._fill
            dashboard._fill = lambda *a: {}
            try:
                out['unfilled'] = home(summary.first_screen(None, mark=False, now=now, since_day=day,
                                                            view=dashboard.view(None, prim)))
            finally:
                dashboard._fill = keep_fill
    except (ImportError, AttributeError, NameError):
        pass
    try:                                         # 21 Oct 2026: the marketplace logos (read after the list) and a chart
        from portfolio import market_strip
        market_strip.stale()
        # 4 Nov 2026: median of 3 (was one run): one run took 42 s while the Pi was busy (13.9-15.5 s
        # on a quiet one) and failed a deploy that had not touched this code.
        strip, t_strip = timed(lambda: (market_strip.stale(), market_strip.holdings_view())[1], 3)
        big = max(holdings.list_holdings(), key=lambda h: h['quantity'] or 0)
        out['background_timings'] = {'logos_s': t_strip}
        out['new_timings'] = {**out.get('new_timings', {}),
                              'item_chart_s': timed(lambda: market_strip.chart(big['market_hash_name'], None, '30d',
                                                                               big['id']))[1]}
        out['strip'] = {k: len(v) for k, v in strip['rows'].items()}
    except ImportError:
        pass
    out['badge'] = (sum(g['count'] for g in v['groups'] if g['key'] != 'no_cost') + len(v['tradeups']['pending'])
                    + (v['origins'].get('waiting') or 0))
    out['needs'] = cf.needs()['total'] if hasattr(cf, 'needs') else None
    c = db.connect()
    out['never_seen_open'] = c.execute("SELECT COUNT(*) FROM inventory_changes WHERE change='never_seen' "
                                       "AND status='open'").fetchone()[0]
    try:                                         # platform step 2: your accounts' Inventory, as the Portfolio stored it
        from portfolio import inventory_view
        from steam import accounts as _acc
        sids = _acc.active_steamids()
        if sids:
            big = max(sids, key=lambda sid: len(inventory_view.view(sid)['items']))
            out['new_timings'] = {**out.get('new_timings', {}),
                                  'inventory_view_s': timed(lambda: inventory_view.view(big))[1]}
    except ImportError:
        pass
    try:                                         # platform step 3: How you got them
        from portfolio import how_got
        hg, t_hg = timed(how_got.view)
        out['new_timings'] = {**out.get('new_timings', {}), 'how_got_s': t_hg}
        out['how_got'] = {'copies': hg['totals']['copies'], 'groups': {g['key']: g['copies'] for g in hg['groups']}}
    except ImportError:
        pass
    try:                                         # platform step 1: costs per copy
        from portfolio import auto_answers, copy_costs
        out['copy_check'] = len(copy_costs.check(c))
        out['auto_on'] = auto_answers.on()
    except ImportError:
        pass
    c.close()
    out['timings'] = {'summary_s': t_summary, 'changes_s': t_view, 'holdings_s': t_holdings}
    try:                                         # the new code's own pages and its background requests
        from portfolio import alerts, snipes
        from steam import storage_read, trade_offers
        out['new_timings'] = {**out.get('new_timings', {}), 'accounts_storage_s': timed(storage_read.overview)[1],
                              'snipes_s': timed(snipes.view)[1], 'alerts_s': timed(alerts.pending)[1]}
        out['budget'] = _budget(snipes, trade_offers)
    except ImportError:
        pass
    try:                                         # the Changes rework: the Timeline's pages, and what turning on
        from portfolio import auto_answers, timeline     # "answered by themselves" would do (a dry run)
        tl_page, _ = timed(timeline.page)
        busiest = (timeline.graphs()['top'] or [{}])[0].get('name')
        out['new_timings'] = {**out.get('new_timings', {}), 'timeline_s': timed(timeline.page)[1],
                              'timeline_item_s': timed(lambda: timeline.item(busiest))[1] if busiest else 0,
                              'timeline_graphs_s': timed(timeline.graphs)[1]}
        out['timeline'] = {'events': tl_page['total'], 'kinds': tl_page['facets']['kinds'],
                           'first': tl_page['facets']['first']}
        pv = auto_answers.preview()
        out['auto_preview'] = {'total': pv['total'], 'skipped': pv['skipped'],
                               'rules': {r['key']: r['answered'] for r in pv['rules']},
                               'accounts': {a['name']: [a['before'], a['after']] for a in pv['accounts']}}
    except ImportError:
        pass
    try:                                         # platform step 4: an event's window (copies, answers, prices that day)
        from portfolio import timeline
        if hasattr(timeline, '_event_copies'):
            c = db.connect()
            try:
                big = [r[0] for r in c.execute('SELECT id FROM timeline ORDER BY json_array_length(items_in) + '
                                               'json_array_length(items_out) DESC LIMIT 1')]
                big += [r[0] for r in c.execute("SELECT id FROM timeline WHERE kind='trade' ORDER BY ts DESC LIMIT 1")]
                n_ev = c.execute('SELECT COUNT(*) FROM timeline').fetchone()[0]
                sample = [r[0] for r in c.execute('SELECT id FROM timeline WHERE id % ? = 0', (max(1, n_ev // 200),))]
                marked = c.execute("SELECT COUNT(*) FROM inventory_changes WHERE status='done' AND json_valid(evidence) "
                                   "AND json_extract(evidence, '$.auto') IS NOT NULL").fetchone()[0]
                answered = c.execute("SELECT COUNT(*) FROM inventory_changes WHERE status='done' "
                                     "AND change IN ('gone', 'never_seen', 'unregistered')").fetchone()[0]
            finally:
                c.close()
            out['new_timings'] = {**out.get('new_timings', {}),
                                  'timeline_event_s': max([timed(lambda i=i: timeline.event(i))[1] for i in big] or [0]),
                                  'timeline_filter_s': timed(lambda: timeline.page(cat='Skins', direction='in'))[1]}
            w = {'checked': 0, 'failed': 0, 'copies': 0, 'answers': 0, 'auto': 0, 'then_named': 0, 'then_none': 0}
            for i in sample:
                try:
                    e = timeline.event(i)
                except Exception:                # every window must answer
                    w['failed'] += 1
                    continue
                w['checked'] += 1
                w['copies'] += bool(e['copies'])
                w['answers'] += bool(e['answers'])
                w['auto'] += any(a['auto'] for a in e['answers'])
                for x in e['in']['items'] + e['out']['items']:
                    w['then_named' if x['then'] is not None and x['then_market'] else 'then_none'] += 1
            out['windows'] = {**w, 'marked': marked, 'answered': answered}
    except ImportError:
        pass
    try:                                         # owner, 20 Oct: one Copy, counted once; the copies hidden on 9 Oct
        from portfolio import copy_guard
        c = db.connect()
        try:
            found = copy_guard.check(c)
            hidden = c.execute("SELECT COUNT(*), COALESCE(SUM(a.present), 0), COALESCE(SUM(a.in_storage), 0) "
                               "FROM holding_assets a JOIN holdings h ON h.id=a.holding_id WHERE a.review='baseline' "
                               "AND (a.present=1 OR a.in_storage=1) AND COALESCE(h.marketable, 1) != 0").fetchone()
            twice = c.execute("SELECT COUNT(*) FROM (SELECT steamid, asset_id FROM holding_assets a WHERE "
                              + copy_guard._held_sql('a') + " GROUP BY asset_id HAVING COUNT(*) > 1)").fetchone()[0]
            out['guard'] = {'flags': sorted(f['subject'].split(':')[0] for f in found), 'hidden': list(hidden),
                            'retrievals': len(copy_guard._candidates(c)), 'asset_twice': twice}
        finally:
            c.close()
    except ImportError:
        pass
    return out


def _logos(code):
    """5 Nov 2026: one turn of the marketplace logos read (the read after the
    list, in the background). The figures runs time it minutes apart, old code
    first: on a busy Pi that gap alone failed three deploys that never touched
    this read (today 9.9 s old vs 13.8 s new; the same two codes in turns on
    one copy: 12.7-21.8 s old, 12.3-22.4 s new). The deploy now runs old and
    new code in turns and compares each side's fastest turn: a busy spell
    slows both sides alike, a real slowdown still shows on every turn.
    19 Nov 2026: the item chart is timed in the same turns (one run in the
    figures read: 0.39 s deployed vs 7.5 s new on a busy Pi, code the change
    never touched; the same copy timed again: deployed 0.61-2.89 s, new
    0.39-3.85 s). -> (logos s, item chart s)"""
    sys.path.insert(0, code + '/portfolio')
    from core import db
    db.init()
    from portfolio import flags, holdings, market_strip
    flags._scanned_at[0] = time.time() + 10 ** 9
    market_strip.stale()
    market_strip.holdings_view()              # the first read fills the disk cache: not timed
    _quiet()
    t0 = time.perf_counter()
    market_strip.stale()
    market_strip.holdings_view()
    logos = round(time.perf_counter() - t0, 3)
    big = max(holdings.list_holdings(), key=lambda h: h['quantity'] or 0)
    market_strip.chart(big['market_hash_name'], None, '30d', big['id'])     # the same: not timed
    _quiet()
    t0 = time.perf_counter()
    market_strip.chart(big['market_hash_name'], None, '30d', big['id'])
    return logos, round(time.perf_counter() - t0, 3)


def _home(summary, now):
    s = summary.first_screen(None, mark=False, now=now)
    return {'worth': s['worth'], 'paid': s['paid'], 'profit': s['profit'],
            'accounts': {a['steamid']: {k: a.get(k) for k in ('name', 'copies', 'worth', 'paid', 'profit')}
                         for a in s.get('accounts') or []}}


def _firstday(code, now):
    """Platform step 1: the jobs of the first hours after the deploy, on the
    copy: Token, Steam Market, marketplace, opening and trade-up costs recorded
    on each copy, Storage Unit copies' estimates, and the open questions
    answered by themselves. What they change, then all of it undone."""
    sys.path.insert(0, code + '/portfolio')
    from core import clock, db
    clock.now = lambda: now
    db.init()
    from portfolio import auto_answers, confirmations as cf, copy_costs, corrections, flags, summary, tokens
    from portfolio import trade_costs, venues
    flags._scanned_at[0] = time.time() + 10 ** 9
    c = db.connect()
    log0 = c.execute('SELECT COALESCE(MAX(id), 0) FROM copy_cost_log').fetchone()[0]
    c.close()
    before = _home(summary, now)
    t0 = time.perf_counter()
    if hasattr(trade_costs, 'catch_up'):          # what the update's one catch-up job runs, in its order
        trade_costs.catch_up(now)
    else:
        tokens.propose()
        corrections.from_purchases()
        venues.propose()
        trade_costs.read_estimates(now)
        cf.refresh()                              # openings, trade-ups, then the questions answered
    took = round(time.perf_counter() - t0, 2)
    after = _home(summary, now)
    c = db.connect()
    rows = c.execute('SELECT * FROM copy_cost_log WHERE id>? ORDER BY id', (log0,)).fetchall()
    batches = list(dict.fromkeys(r['batch'] for r in rows))
    kinds = {}
    for r in rows:
        new = json.loads(r['now'])
        k = (new['cost_source'] if new.get('cost_source') else
             'beside yours: ' + new['found_source'] if new.get('found_source') else
             'cleared' if 'cost' in new else 'other')
        kinds[k] = kinds.get(k, 0) + 1
    from portfolio import holdings
    beside = c.execute('SELECT COUNT(*) FROM holding_assets a WHERE a.found_cost IS NOT NULL AND '
                       + holdings.HELD).fetchone()[0]          # the counted copies, as Export -> copies.csv
    c.close()
    st = auto_answers.status()
    answered = st['first_run']
    off = auto_answers.turn_off(undo_first_run=True)
    c = db.connect()
    with c:
        for b in reversed(batches):
            copy_costs.undo(c, b)
        bad = copy_costs.check(c)
    c.close()
    undone = _home(summary, now)
    return {'before': before, 'after': after, 'undone': undone, 'exact': undone == before, 'copy_changes': kinds,
            'beside_yours': beside, 'answered': answered, 'auto_undo': off, 'took_s': took, 'copy_check': len(bad)}


def _budget(snipes, trade_offers):
    """The most each new background job can send in an hour, against the limit
    it is held to (core/ratelimit.py). Storage Units reads are button presses."""
    from core import ratelimit
    from marketplaces import client
    from steam import accounts, item_schema  # noqa: F401  (item_schema registers its own limit)
    client.register_all()                    # the marketplaces' limits, as the app registers them at start

    def cap(source):
        st = ratelimit.status(source)
        return None if not st else int(st['requests'] * 3600 / st['per_s'])
    n_acc = len(accounts.active_steamids())
    return [
        {'job': 'trade offers (every 2 min, each account; the Steam Web API, not the hourly Steam budget)',
         'source': trade_offers.SOURCE,
         'most_per_h': n_acc * int(3600 / trade_offers.EVERY_S), 'limit_per_h': cap(trade_offers.SOURCE)},
        {'job': 'Snipes (CSFloat listings)', 'source': 'csfloat',
         'most_per_h': snipes.per_minute() * 60, 'limit_per_h': cap('csfloat'),
         'share_per_h': int((cap('csfloat') or 0) * snipes.SHARE)},
        {'job': 'CS2 item names (game files, only for an unknown item at a read)', 'source': 'gamefiles',
         'most_per_h': 6, 'limit_per_h': cap('gamefiles')},
    ] + _history_back_row() + _float_deals_row(cap) + _held_prices_row(cap)


def _held_prices_row(cap):
    """3 Nov 2026: held items' CSFloat price, sized so each is read within the manifest's every_s."""
    try:
        from portfolio import item_reads
        from marketplaces import registry
    except ImportError:
        return []
    c = ((registry.get('csfloat') or {}).get('capabilities') or {}).get('prices') or {}
    if not hasattr(item_reads, 'per_tick') or not c:
        return []
    n = len(item_reads._held())
    per = item_reads.per_tick(n, int(c.get('every_s') or 86400))
    return [{'job': f'held items\' CSFloat price ({per} every {item_reads.TICK_S // 60} min for {n} held items)',
             'source': 'csfloat', 'most_per_h': per * int(3600 / item_reads.TICK_S), 'limit_per_h': cap('csfloat')}]


def _float_deals_row(cap):
    """1 Nov 2026: float deals, one held or watched item every 10 minutes on each ticked marketplace with floats."""
    try:
        from marketplaces import float_deals as fd
    except ImportError:
        return []
    return [{'job': f'float deals (one item you hold or watch every {fd.EVERY_S // 60} min, each marketplace with floats)',
             'source': 'csfloat', 'most_per_h': int(3600 / fd.EVERY_S), 'limit_per_h': cap('csfloat')}]


def _history_back_row():
    """The Changes rework: older inventory history, from spare Steam budget only."""
    try:
        from steam import inv_history_back as back
    except ImportError:
        return []
    return [{'job': f'older Steam inventory history ({back.PAGES_PER_RUN} pages every {back.EVERY_S // 60} min, '
                    'spare Steam budget only)', 'source': 'steam',
             'most_per_h': back.PAGES_PER_RUN * 3600 // back.EVERY_S, 'limit_per_h': None}]


def _dump(db):
    c = db.connect()
    out = {}
    for t in ('holdings', 'holding_assets', 'inventory_changes', 'price_corrections'):
        cols = [r[1] for r in c.execute(f'PRAGMA table_info({t})') if r[1] not in ('updated_at', 'last_seen_at')]
        q = f"SELECT {', '.join(cols)} FROM {t}" + (" WHERE change != 'storage_read'" if t == 'inventory_changes' else '')
        out[t] = sorted(json.dumps(dict(zip(cols, r)), sort_keys=True, default=str) for r in c.execute(q))
    c.close()
    return out


def _read(code, now, trial, raw_name='raw-1988.json'):
    sys.path.insert(0, code + '/portfolio')
    from core import clock, db
    clock.now = lambda: now
    db.init()
    from portfolio import confirmations as cf, holdings, storage_apply
    from steam import item_schema
    with open(trial + '/item_schema.json', encoding='utf-8') as f:
        item_schema.set_table(json.load(f))
    with (gzip.open if raw_name.endswith('.gz') else open)(f'{trial}/{raw_name}', 'rt', encoding='utf-8') as f:
        raw = json.load(f)
    sid = raw.get('steamid') or '76561199038461988'
    before = _dump(db)

    def copies():
        rows = holdings.list_holdings(sid)
        return sum(h['quantity'] or 0 for h in rows), sum(h.get('in_storage') or 0 for h in rows)
    c0, s0 = copies()
    conn = db.connect()
    with conn:
        rid = conn.execute("INSERT INTO storage_reads (steamid, at, status, detail_json) VALUES (?,?,'read','{}')",
                           (sid, int(now))).lastrowid
    conn.close()
    named = storage_apply.name_read(raw)
    rep = storage_apply.apply(sid, rid, named)
    c1, s1 = copies()
    undo = cf.undo(rep['change_id'])
    after = _dump(db)
    return {'steamid': sid, 'units': len(named['units']), 'stored': sum(len(u['copies']) for u in named['units']),
            'unknown': named['unknown'], 'copies': [c0, c1], 'in_storage': [s0, s1],
            'report': {k: v for k, v in rep.items() if k in ('added', 'moved', 'renamed', 'retired', 'retrieved', 'gone')},
            'new_holdings': len(rep.get('new_holdings') or []), 'undo': undo, 'undo_exact': before == after}


def _compare(old_p, new_p, *read_ps):
    def load(p):
        return json.loads(open(p).read().strip().splitlines()[-1])
    o, n = load(old_p), load(new_p)
    reads = [load(p) for p in read_ps if p != '-']   # '-': no saved read to apply
    first = next((r for r in reads if 'firstday' in r), None)
    turns = {}                                       # 5 Nov 2026: the logos read, old and new code in turns
    chart_turns = {}                                 # 19 Nov 2026: and the item chart, in the same turns
    for r in reads:
        if 'logos_turn' in r:
            turns.setdefault(r['logos_turn']['side'], []).append(r['logos_turn']['s'])
            if r['logos_turn'].get('chart_s') is not None:
                chart_turns.setdefault(r['logos_turn']['side'], []).append(r['logos_turn']['chart_s'])
    reads = [r for r in reads if 'firstday' not in r and 'logos_turn' not in r]
    moved = None
    if o.get('default_source') != n.get('default_source') and o.get('on_primary'):
        # 21 Oct 2026, intended: the totals move to your primary marketplace; they must be the old code's there
        moved = (o.get('default_source'), n.get('default_source'), o['worth'], n['worth'], o['coverage'], n['coverage'])
        if o['on_primary']['source'] != n.get('default_source'):
            print(f"   DIFFERENT: the new code is on {n.get('default_source')}, your primary is {o['on_primary']['source']}")
            return 1
        o = {**o, **o['on_primary']}
    if n.get('on_primary') and {k: n['on_primary'][k] for k in ('worth', 'paid', 'profit')} != {
            k: n[k] for k in ('worth', 'paid', 'profit')}:
        print('   DIFFERENT: the new code\'s Home is not its own figures on your primary marketplace')
        return 1
    farfx = None
    if n.get('unfar') and 'unfar' not in o:
        # 14 Dec 2026, intended: a price far above every other marketplace is held back; without that the
        # figures must be the old code's exactly
        farfx = (n.get('far_held') or [], n['unfar']['worth'], n['worth'], n['unfar']['profit'], n['profit'])
        n = {**n, **n['unfar']}
    guard = None
    if n.get('held') and n.get('unguarded') and 'held' not in o:
        # platform-7, intended: odd prices are held back; without that the figures must be the old code's exactly.
        # Old code that holds them back too (from platform-7 on) is compared as it is.
        guard = (n['held'], n['unguarded']['worth'], n['worth'], n['unguarded']['profit'], n['profit'])
        n = {**n, **n['unguarded']}
    capfx = None
    if n.get('uncapped') and 'uncapped' not in o:
        # asking price step 4, intended: worth is capped at the cheapest listing; without that the figures
        # must be the old code's exactly
        capfx = (n.get('cap_effect') or {}, n['uncapped']['worth'], n['worth'])
        n = {**n, **n['uncapped']}
    fillfx = None
    if n.get('unfilled') and 'unfilled' not in o:
        # 19 Nov 2026, intended: gaps on the primary are filled from another marketplace; without that the
        # figures must be the old code's exactly
        fillfx = (n.get('filled') or {}, n['unfilled']['worth'], n['worth'], n['unfilled']['profit'], n['profit'])
        n = {**n, **n['unfilled']}
    bad = [k for k in ('worth', 'paid', 'profit', 'change', 'movers') if o[k] != n[k]]
    for sid in set(o['accounts']) | set(n['accounts']):
        a, b = o['accounts'].get(sid) or {}, n['accounts'].get(sid) or {}
        diff = [k for k in ('copies', 'worth', 'in_storage', 'paid', 'profit') if a.get(k) != b.get(k)]
        if diff:
            bad.append(f"account …{sid[-4:]}: {', '.join(diff)} differ ({a} vs {b})")
    # the same count, or (old code from before Step 8) less exactly the open never-seen questions
    if n['badge'] not in (o['badge'], o['badge'] - n['never_seen_open']):
        bad.append(f"Changes' count {n['badge']} (old code {o['badge']}; at most the {n['never_seen_open']} "
                   'never-seen questions may go)')
    if n['needs'] is not None and n['needs'] != n['badge'] and not n.get('auto_on'):
        bad.append(f"Needs you {n['needs']} is not the Changes badge {n['badge']}")
    if n.get('copy_check'):
        bad.append(f"{n['copy_check']} holdings' costs are not their copies' average")
    if chart_turns.get('old') and chart_turns.get('new'):
        # 19 Nov 2026: decided on the turns (see _logos), each side's fastest
        o = {**o, 'new_timings': {**(o.get('new_timings') or {}), 'item_chart_s': min(chart_turns['old'])}}
        n = {**n, 'new_timings': {**(n.get('new_timings') or {}), 'item_chart_s': min(chart_turns['new'])}}
        print(f"   item chart, each side's fastest of {len(chart_turns['new'])} turns: new {', '.join(map(str, chart_turns['new']))}; "
              f"deployed {', '.join(map(str, chart_turns['old']))}")
    slow = [f"{k} {o['timings'][k]}s -> {n['timings'][k]}s" for k in o['timings']
            if n['timings'][k] > o['timings'][k] * 1.5 + 0.1]
    # a page both codes have: slower than the old code's, as above (a single
    # timing over a fixed 0.5 s failed a deploy that never touched the page:
    # inventory view 0.53 s on a busy Pi, 0.23 s with old and new code, 25 Oct 2026);
    # a page only the new code has: over 0.5 s
    o_new = o.get('new_timings') or {}
    slow += [f"{k} {o_new[k]}s -> {v}s" if k in o_new else f"{k} {v}s" for k, v in (n.get('new_timings') or {}).items()
             if v > (o_new[k] * 1.5 + 0.1 if k in o_new else 0.5)]
    for b in n.get('budget') or []:
        if b['limit_per_h'] is not None and b['most_per_h'] > b.get('share_per_h', b['limit_per_h']):
            bad.append(f"{b['job']}: up to {b['most_per_h']} requests an hour, over its {b.get('share_per_h', b['limit_per_h'])}")
    if slow:
        bad.append('slower: ' + '; '.join(slow))
    for r in reads:
        if not r.get('undo', {}).get('ok') or not r.get('undo_exact'):
            bad.append(f"the Storage Units read of …{r['steamid'][-4:]} did not undo exactly ({r.get('undo')})")
    pounds = lambda v: '—' if v is None else f'£{v:,.2f}'
    print(f"   worth {pounds(n['worth'])} · paid {pounds(n['paid'])} · profit {pounds(n['profit'])}: "
          + ('the same with old and new code' if not [b for b in bad if not b.startswith(('Changes', 'slower', 'the Storage'))]
             else 'DIFFERENT'))
    for sid, a in n['accounts'].items():
        if a['copies'] or a['worth']:
            print(f"   {a['name']}: {pounds(a['worth'])}, {a['copies']:,} copies ({a['in_storage']:,} in Storage Units)")
    print(f"   Needs you: {o['badge']} -> {n['badge']}" + (f" (intended: {n['never_seen_open']} never-seen questions no longer asked)"
                                                         if n['badge'] != o['badge'] else ''))
    print('   timings (median of 3): ' + ', '.join(f"{k.replace('_s', '')} {o['timings'][k]}s -> {n['timings'][k]}s"
                                                 for k in o['timings']))
    if n.get('new_timings'):
        print('   new pages: ' + ', '.join(f"{k[:-2].replace('_', ' ')} {v}s" for k, v in n['new_timings'].items()))
    for b in n.get('budget') or []:
        lim = '' if b['limit_per_h'] is None else f" (limit {b['limit_per_h']}" + (
            f", Snipes' share {b['share_per_h']})" if 'share_per_h' in b else ')')
        print(f"   requests an hour at most: {b['job']}: {b['most_per_h']}{lim}")
    if n.get('how_got'):
        hg = n['how_got']
        print(f"   How you got them: {hg['copies']:,} copies: "
              + ', '.join(f'{k.replace("_", " ")} {v:,}' for k, v in sorted(hg['groups'].items(), key=lambda x: -x[1])))
        own = sum((a.get('copies') or 0) for a in n['accounts'].values())
        if hg['copies'] != own:
            bad.append(f"How you got them has {hg['copies']} copies, the Portfolio {own}")
    if n.get('timeline'):
        t = n['timeline']
        print(f"   Timeline: {t['events']:,} events since {time.strftime('%Y', time.gmtime(t['first'] or 0))} "
              f"({', '.join(f'{k} {v:,}' for k, v in sorted(t['kinds'].items(), key=lambda x: -x[1]))})")
    if n.get('windows'):
        w = n['windows']
        print(f"   event windows (a sample of {w['checked'] + w['failed']}): {w['copies']} list their copies, "
              f"{w['answers']} an answer ({w['auto']} answered automatically); items' price that day: "
              f"{w['then_named']:,} recorded (marketplace named), {w['then_none']:,} not recorded; "
              f"{w['marked']:,} of {w['answered']:,} answers marked automatic")
        if w['failed']:
            bad.append(f"{w['failed']} event windows failed")
    if n.get('guard'):
        g = n['guard']
        print(f"   one Copy, counted once: asset ids counted twice {g['asset_twice']}; possible duplicates flagged "
              f"{len(g['flags'])} ({', '.join(sorted(set(g['flags']))) or 'none'}); items taken out of a Storage Unit "
              f"waiting {g['retrievals']}; hidden on 9 Oct, to count: {g['hidden'][0]:,} "
              f"({g['hidden'][1]:,} in inventories, {g['hidden'][2]:,} in Storage Units)")
        if g['asset_twice']:
            bad.append(f"{g['asset_twice']} asset ids counted on two accounts")
    if n.get('auto_preview'):
        a = n['auto_preview']
        print(f"   Answered by themselves ({'on from this update, in its first hour' if n.get('auto_on') else 'off until you turn it on'}),"
              f" the preview: {a['total']} questions "
              f"({', '.join(f'{k} {v}' for k, v in a['rules'].items())}); copies "
              + ', '.join(f'{k} {v[0]:,} -> {v[1]:,}' for k, v in a['accounts'].items()))
    for r in reads:
        print(f"   Storage Units read of …{r['steamid'][-4:]}: {r['units']} units, {r['stored']:,} stored, "
              f"copies {r['copies'][0]:,} -> {r['copies'][1]:,}, in Storage Units {r['in_storage'][0]:,} -> "
              f"{r['in_storage'][1]:,}" + (f", {r['report']['renamed']} renamed" if r['report'].get('renamed') else '')
              + (f", names unknown: {r['unknown']}" if r['unknown'] else '')
              + f"; undone: {'exactly as before' if r['undo_exact'] else 'NOT exact'}")
    if first:
        f = first['firstday']
        b0, b1 = f['before'], f['after']
        print(f"   first hours (costs on each copy, questions answered by themselves, {f['took_s']}s): "
              f"worth {pounds(b0['worth'])} -> {pounds(b1['worth'])}, paid {pounds(b0['paid'])} -> {pounds(b1['paid'])}, "
              f"profit {pounds(b0['profit'])} -> {pounds(b1['profit'])}")
        for sid, a in b1['accounts'].items():
            a0 = b0['accounts'].get(sid) or {}
            print(f"     {a['name']}: copies {a0.get('copies') or 0:,} -> {a['copies'] or 0:,}, "
                  f"paid {pounds(a0.get('paid'))} -> {pounds(a.get('paid'))}")
        print(f"     {f['answered']} questions answered; copy cost changes: "
              + (', '.join(f'{k} {v:,}' for k, v in sorted(f['copy_changes'].items(), key=lambda x: -x[1])) or 'none')
              + f"; {f['beside_yours']:,} counted copies with a recorded cost beside yours")
        print(f"     all of it undone: {'exactly as before' if f['exact'] else 'NOT exact'}")
        if not f['exact']:
            bad.append(f"the first hours did not undo exactly ({f['before']} vs {f['undone']})")
        if f['copy_check']:
            bad.append(f"after the first hours' undo, {f['copy_check']} holdings' costs are not their copies' average")
    if moved:
        f, t, w0, w1, c0, c1 = moved
        print(f"   intended: every figure moves from {f} to your primary, {t}: worth {pounds(w0)} -> {pounds(w1)}; "
              f"priced {c0['valued']:,} -> {c1['valued']:,} of {c1['of']:,} holdings (the rest unpriced, never borrowed)")
    if farfx:
        held, w0, w1, p0, p1 = farfx
        print(f"   intended: {len(held)} price{'s' if len(held) != 1 else ''} far above every other marketplace held back "
              f"(e.g. {', '.join(held[:3]) or 'none'}): worth {pounds(w0)} -> {pounds(w1)}, profit {pounds(p0)} -> {pounds(p1)}")
    if guard:
        held, w0, w1, p0, p1 = guard
        print(f"   intended: {len(held)} odd price{'s' if len(held) != 1 else ''} held back at the week's price "
              f"(e.g. {', '.join(held[:3])}): worth {pounds(w0)} -> {pounds(w1)}, profit {pounds(p0)} -> {pounds(p1)}")
    if capfx:
        eff, w0, w1 = capfx
        print(f"   intended: worth capped at each marketplace's cheapest listing; Home {pounds(w0)} -> {pounds(w1)}"
              + ('' if w0 == w1 else ' (your primary is valued at recent sales)'))
        for m, e in eff.items():
            gone = f", {e['none_listed']} none listed now" if e['none_listed'] else ''
            print(f"     {m}: {pounds(e['before'])} -> {pounds(e['after'])}, {e['capped']} holdings at their listing{gone}")
    if fillfx:
        fl, w0, w1, p0, p1 = fillfx
        h = fl.get('hero') or {}
        print(f"   intended: {h.get('items', 0)} item{'s' if h.get('items') != 1 else ''} your primary has no price for "
              f"valued at another marketplace's price (e.g. {', '.join((fl.get('names') or [])[:3])}): "
              f"worth {pounds(w0)} -> {pounds(w1)}, profit {pounds(p0)} -> {pounds(p1)}"
              + (f"; {', '.join(f'{k} {pounds(v)}' for k, v in (h.get('by') or {}).items())}" if h.get('by') else ''))
    for k, v in (n.get('background_timings') or {}).items():
        # 3 Nov 2026: 8 s was set when this read took ~4 s; with the data grown
        # the DEPLOYED code takes 7.5 s on its own, so the Pi's noise alone
        # failed a trial (8.5 s new vs 7.5 s old; on/off runs of the change
        # showed no cost). A slowdown is now measured against the old code on
        # the same copy: at most 25% slower, never a stricter limit than 8 s.
        was = (o.get('background_timings') or {}).get(k)
        how = ''
        if k == 'logos_s' and turns.get('old') and turns.get('new'):
            # 5 Nov 2026: decided on the turns (see _logos), each side's fastest
            v, was = min(turns['new']), min(turns['old'])
            how = (f"; each side's fastest of {len(turns['new'])} turns, old and new code taking turns: "
                   f"new {', '.join(map(str, turns['new']))}; deployed {', '.join(map(str, turns['old']))}")
        limit = max(8.0, round(was * 1.25, 2)) if was else 8.0
        print(f"   read after the page, in the background: {k[:-2]} {v}s"
              + (f" (deployed code {was}s{how})" if was else '')
              + (f" ({', '.join(f'{s} {c:,} holdings' for s, c in n.get('strip', {}).items())})" if k == 'logos_s' else ''))
        if v > limit:
            bad.append(f'the background read {k[:-2]} took {v}s (limit {limit}s)')
    for b in bad:
        print('   DIFFERENT: ' + b)
    return 1 if bad else 0


if __name__ == '__main__':
    if sys.argv[1] == '--compare':
        sys.exit(_compare(*sys.argv[2:]))
    code, now, mode, trial = sys.argv[1], float(sys.argv[2]), sys.argv[3], sys.argv[4]
    if mode == 'logos':
        t_logos, t_chart = _logos(code)
        print(json.dumps({'logos_turn': {'side': sys.argv[5], 's': t_logos, 'chart_s': t_chart}}))
        sys.exit(0)
    print(json.dumps(_figures(code, now) if mode == 'figures' else {'firstday': _firstday(code, now)}
                     if mode == 'firstday' else _read(code, now, trial, *sys.argv[5:6]), default=str))
