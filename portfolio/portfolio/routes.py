"""portfolio/routes.py -- HTTP routes for inventory reads and holdings."""
from app import HttpError, ok, route
from portfolio import corrections, holdings, progress, snipes, tokens as ptokens  # snipes: its job registers
from portfolio import trade_costs  # noqa: E402,F401  (registers the hourly read estimates)
from steam import jobs, market_backfill


@route('POST', '/api/inventory/sync')
def sync(req):
    sid = str(req.json().get('steamid') or '').strip()
    if sid:
        if not (sid.isdigit() and len(sid) == 17):
            raise HttpError(400, 'A 17-digit steamid is required.')
        results = [holdings.sync_account(sid)]
    else:
        results = holdings.sync_all()
    return ok({'results': results})


@route('GET', '/api/holdings')
def list_holdings(req):
    return ok({'holdings': holdings.list_holdings(req.arg('steamid') or None)})


# ── Phase I: "Add to Portfolio" on the Inventory tab ──

@route('GET', '/api/inventory/status')
def inventory_status(req):
    sid = str(req.arg('steamid') or '').strip()
    if not (sid.isdigit() and len(sid) == 17):
        raise HttpError(400, 'A 17-digit steamid is required.')
    from portfolio import inventory_add
    return ok(inventory_add.status(sid))


@route('GET', '/api/inventory/view')
def inventory_view(req):
    """Platform step 2: one of your accounts' inventory as the Portfolio
    stored it (the web read and the Storage Units), with each copy's state
    and cost. Nothing is sent to Steam."""
    from portfolio import inventory_view as iv
    sid = str(req.arg('steamid') or '').strip()
    if not (sid.isdigit() and len(sid) == 17):
        raise HttpError(400, 'A 17-digit steamid is required.')
    v = iv.view(sid)
    if v is None:
        raise HttpError(404, 'That account is not in your Portfolio.')
    return ok(v)


@route('POST', '/api/inventory/add')
def inventory_add_copies(req):
    from portfolio import inventory_add
    j = req.json()
    r = inventory_add.add(j.get('steamid'), j.get('copies'), j.get('price'), dry_run=bool(j.get('dry_run')))
    if not r['ok']:
        raise HttpError(409 if 'Already' in r['error'] or 'changed' in r['error'] else 400, r['error'])
    return ok(r)


# ── Slice 7: progress card, the older-history read, proposed corrections ──

@route('GET', '/api/progress')
def progress_card(req):
    return ok(progress.card())


@route('POST', '/api/backfill/start')
def backfill_start(req):
    return ok(market_backfill.start(again=bool(req.json().get('again')), by='button'))


@route('POST', '/api/backfill/stop')
def backfill_stop(req):
    return ok(market_backfill.stop())


@route('POST', '/api/backfill/auto')
def backfill_auto(req):
    return ok(market_backfill.set_auto(bool(req.json().get('on'))))


@route('POST', '/api/market/sync')
def market_sync(req):
    """The daily Market history read, now (the button)."""
    return ok(jobs.market_daily(force=True))


@route('GET', '/api/corrections')
def corrections_list(req):
    src = req.arg('source') or None
    return ok({'pending': corrections.listing(src), 'applied': corrections.listing(src, 'applied'),
               'withdrawn': corrections.listing(src, 'withdrawn')})


def _cid(req):
    try:
        return int(req.json().get('id'))
    except (TypeError, ValueError):
        raise HttpError(400, 'A proposal id is required.')


@route('POST', '/api/corrections/apply')
def corrections_apply(req):
    r = corrections.apply(_cid(req))
    if not r['ok']:
        raise HttpError(409, r['error'])
    return ok(r)


@route('POST', '/api/corrections/apply_all')
def corrections_apply_all(req):
    src = req.json().get('source')
    from portfolio import trade_costs
    if src not in (corrections.PURCHASE, corrections.TOKEN, trade_costs.SOURCE):
        raise HttpError(400, 'source must be purchase, token or venue.')
    return ok(corrections.apply_all(src))


@route('POST', '/api/corrections/dismiss')
def corrections_dismiss(req):
    return ok(corrections.dismiss(_cid(req)))


@route('POST', '/api/corrections/revert')
def corrections_revert(req):
    r = corrections.revert(_cid(req))
    if not r['ok']:
        raise HttpError(409, r['error'])
    return ok(r)


# ── Slice 8: the Tokens area ─────────────────────────────────────────────

@route('GET', '/api/tokens')
def tokens_view(req):
    return ok(ptokens.view(req.arg('steamid') or None, req.arg('source') or None))


@route('POST', '/api/tokens/sync')
def tokens_sync(req):
    return ok(jobs.tokens_daily(force=True))


# ── Slice 9: inventory history and grouped confirmations ─────────────────

from portfolio import confirmations  # noqa: E402


@route('GET', '/api/confirmations')
def confirmations_view(req):
    confirmations.refreshed()
    return ok(confirmations.view(req.arg('steamid') or None))


@route('GET', '/api/needs')
def confirmations_needs(req):
    """2026-10-14: the badges' and Home's count of what waits for you."""
    confirmations.refreshed()
    return ok(confirmations.needs(req.arg('steamid') or None))


def _r(r):
    if not r['ok']:
        raise HttpError(409 if 'not found' in r.get('error', '') or 'Only' in r.get('error', '') else 400, r['error'])
    return ok(r)


@route('POST', '/api/confirmations/apply_all')
def confirmations_apply_all(req):
    j = req.json()
    if j.get('group') not in confirmations.GROUPS:
        raise HttpError(400, 'Unknown group.')
    if j.get('answer') not in (None, 'apply', 'deny'):
        raise HttpError(400, 'answer must be apply or deny.')
    return _r(confirmations.apply_all(j['group'], j.get('steamid') or None, deny=j.get('answer') == 'deny'))


@route('POST', '/api/confirmations/act')
def confirmations_act(req):
    j = req.json()
    try:
        cid = int(j.get('id'))
    except (TypeError, ValueError):
        raise HttpError(400, 'A change id is required.')
    return _r(confirmations.act(cid, j.get('action'), j.get('price'), venue=j.get('venue') or None))


@route('POST', '/api/confirmations/act_many')
def confirmations_act_many(req):
    j = req.json()
    if not isinstance(j.get('ids'), list):
        raise HttpError(400, 'A list of change ids is required.')
    return _r(confirmations.act_many(j['ids'], j.get('action')))


# owner, 20 Oct: the copies hidden on 9 Oct, counted once (portfolio/copy_guard.py); their whole Undo
from portfolio import copy_guard  # noqa: E402  (registers its once-only job)


@route('GET', '/api/copies/hidden')
def copies_hidden(req):
    import json as _json
    from core import db as _db
    return ok(_json.loads(_db.get_setting(copy_guard.HIDDEN_KEY) or 'null') or {})


@route('POST', '/api/copies/hidden')
def copies_hidden_act(req):
    act = req.json().get('action')
    if act == 'count':
        return ok({'result': copy_guard.count_hidden()})
    if act == 'undo':
        return ok({'hidden_again': copy_guard.uncount_hidden()})
    raise HttpError(400, 'action must be count or undo.')


@route('GET', '/api/setup')
def setup_view(req):
    """Platform step 5: getting started, worked out from what is stored."""
    from portfolio import setup
    return ok(setup.view())


@route('POST', '/api/setup/skip')
def setup_skip(req):
    from portfolio import setup
    j = req.json()
    try:
        return ok(setup.skip(str(j.get('step') or ''), str(j.get('steamid') or '') or None))
    except ValueError as e:
        raise HttpError(400, str(e))


@route('POST', '/api/setup/banner')
def setup_banner(req):
    """UI redesign 2, step 4: {hidden: true|false} for Home's set-up banner."""
    from portfolio import setup
    return ok(setup.hide_banner(bool(req.json().get('hidden', True))))


@route('POST', '/api/confirmations/undo')
def confirmations_undo(req):
    try:
        cid = int(req.json().get('id'))
    except (TypeError, ValueError):
        raise HttpError(400, 'A change id is required.')
    return _r(confirmations.undo(cid))


@route('POST', '/api/confirmations/cost')
def confirmations_cost(req):
    j = req.json()
    try:
        hid = int(j.get('holding_id'))
    except (TypeError, ValueError):
        raise HttpError(400, 'A holding id is required.')
    if j.get('action') == 'undo':
        return _r(confirmations.undo_cost(hid))
    return _r(confirmations.cost(hid, j.get('action'), j.get('price'), confirm=bool(j.get('confirm'))))


# ── Slice 10: the Portfolio dashboard ────────────────────────────────────

@route('GET', '/api/portfolio')
def portfolio_view(req):
    """Phase U: with `summary`, the first screen (portfolio/summary.py), worked
    out from this same view; ?look=1 (the page opening) records a look."""
    from portfolio import dashboard, saved, summary
    sid = req.arg('steamid') or None
    whole = not sid and not req.arg('source')
    if whole and not dashboard.view_ready():
        # 20 Nov 2026 (stage 6): just after a restart, the last saved figures at once ("updating"), while the
        # warm-up works the new ones out; the page asks again until they are in
        last = saved.load('portfolio')
        if last:
            dashboard.warm_job()
            from portfolio import targets
            targets.attach(last.get('holdings') or [])     # 12 Dec 2026: targets as they are now, not as saved
            return ok(last)
    try:
        v = dashboard.view_kept(sid, req.arg('source') or None)       # 20 Nov 2026: kept (stage 6)
    except dashboard.UnknownSource as e:
        raise HttpError(400, str(e))
    from portfolio import baseline
    baseline.attach(v['holdings'])              # 12 Dec 2026 (owner): cost first, else the value when first seen
    from portfolio import targets
    targets.attach(v['holdings'])               # 12 Dec 2026 (owner): sell targets and break-even
    v['summary'] = summary.first_screen(sid, mark=req.arg('look') == '1', view=v)
    from portfolio import view as pview
    v['view'] = pview.get()                     # Phase V: hidden items, the totals switch
    if whole:
        saved.save('portfolio', v)
    return ok(v)


# ── Phase V: what you choose to see (hidden items, totals, Home's cards) ──

@route('GET', '/api/view')
def view_get(req):
    from portfolio import view as pview
    return ok(pview.get())


@route('POST', '/api/view')
def view_change(req):
    from portfolio import view as pview
    try:
        return ok(pview.change(req.json()))
    except ValueError as e:
        raise HttpError(400, str(e))


@route('POST', '/api/targets')
def targets_change(req):
    """12 Dec 2026 (owner): set or clear one item's sell target (net price per copy, after fees).
    {market_hash_name, target: number | null}"""
    from portfolio import targets                # attached on every read: nothing to work out again
    body = req.json() or {}
    try:
        got = targets.set_target(body.get('market_hash_name'), body.get('target'))
    except ValueError as e:
        raise HttpError(400, str(e))
    return ok({'market_hash_name': body.get('market_hash_name'), 'target': got})


@route('GET', '/api/summary')
def summary_view(req):
    """Phase U: Home's portfolio card (no daily line: it shows the figures).
    21 Oct 2026: ?source= works the card out on that one marketplace instead
    of your primary (Home's logos; never records a look), and `markets` lists
    the logos (portfolio/market_strip.py). ?points=1 keeps the daily line
    (the Portfolio chart's logos)."""
    from portfolio import dashboard, market_strip, saved, summary
    sid, src = req.arg('steamid') or None, req.arg('source')
    if src and src not in {m['id'] for m in market_strip.sources()}:
        raise HttpError(400, 'Pick a ticked marketplace that has prices.')
    whole = not sid and not src and req.arg('points') != '1'
    if whole and not dashboard.view_ready():
        last = saved.load('summary')               # 20 Nov 2026 (stage 6): as /api/portfolio
        if last:
            dashboard.warm_job()
            return ok(last)
    try:
        view = dashboard.view_kept(sid, src or None)                  # 20 Nov 2026: kept (stage 6)
    except dashboard.UnknownSource as e:
        raise HttpError(400, str(e))
    s = summary.first_screen(sid, mark=req.arg('look') == '1' and not src, view=view)
    if req.arg('points') != '1':       # the Portfolio chart's logos ask for the line too
        s['line'] = {k: v for k, v in s['line'].items() if k != 'points'}
    s['markets'] = market_strip.sources()
    if whole:
        saved.save('summary', s)
    return ok(s)


@route('GET', '/api/price_moves')
def moves_view(req):
    """5 Nov 2026 (owner): held items' price moves read by read (portfolio/
    price_moves.py): ?span=24h|7d|30d, ?sort=money|pct, ?up_page=, ?down_page=
    (10 a page), ?steamid= one account."""
    from portfolio import price_moves
    pages = {}
    for k in ('up_page', 'down_page'):
        try:
            pages[k] = int(req.arg(k) or 1)
        except ValueError:
            raise HttpError(400, f'{k} must be a page number.')
    try:
        return ok(price_moves.moves(req.arg('span') or '24h', req.arg('steamid') or None,
                                    req.arg('sort') or 'money', saved_ok=True, **pages))
    except ValueError as e:
        raise HttpError(400, str(e))



@route('GET', '/api/moves_list')
def moves_list_view(req):
    """22 Nov 2026 (owner): the Moves tab, every held item as a card (portfolio/moves_list.py):
    ?span=first|24h|7d|30d, ?dir=all|up|down, ?sort=money|pct|price|worth|name|first, ?offset=, ?limit=,
    ?steamid= one account, ?f= the filters as JSON. The cards on screen are read again, as Market Search's."""
    import json as _json
    import threading as _threading
    from portfolio import item_reads, moves_list
    try:
        f = _json.loads(req.arg('f') or '{}')
        if not isinstance(f, dict):
            raise ValueError
    except ValueError:
        raise HttpError(400, 'f must be the filters as JSON.')
    try:
        out = moves_list.page(req.arg('span') or 'first', req.arg('steamid') or None, f, req.arg('dir') or 'all',
                              req.arg('sort') or 'money', req.arg('offset') or 0, req.arg('limit') or moves_list.PER_PAGE,
                              saved_ok=True)
    except ValueError as e:
        raise HttpError(400, str(e))
    names = [c['market_hash_name'] for c in out['items']]
    if names and req.arg('read') != '0':
        _threading.Thread(target=item_reads.on_screen, args=(names,), daemon=True, name='moves-on-screen').start()
    return ok(out)

@route('GET', '/api/portfolio_smart')
def portfolio_smart_view(req):
    """23 Nov 2026 (owner): Portfolio Smart, the items you hold on Sell NOW! / Good Sell / Hold
    (portfolio/portfolio_smart.py): ?sort=strength|money|pct|worth|name, ?limit= per shelf, ?all=1 shows unboxed
    and unknown copies too, ?q= words. The cards on screen are read again, as on Moves."""
    import threading as _threading
    from portfolio import item_reads, portfolio_smart
    try:
        out = portfolio_smart.page(show_hidden=req.arg('all') == '1', sort=req.arg('sort') or 'strength',
                                   limit=req.arg('limit') or portfolio_smart.PER_SHELF, f={'q': req.arg('q') or ''},
                                   saved_ok=True)
    except ValueError as e:
        raise HttpError(400, str(e))
    names = [c['market_hash_name'] for sh in out['shelves'].values() for c in sh['items']]
    if names and req.arg('read') != '0':
        _threading.Thread(target=item_reads.on_screen, args=(names,), daemon=True, name='smart-on-screen').start()
    return ok(out)

# ── Slice 9b: flags (data that may be wrong: kept, flagged, correctable) ──

def _fid(req):
    try:
        return int(req.json().get('id'))
    except (TypeError, ValueError):
        raise HttpError(400, 'A flag id is required.')


def _flag(r):
    if not r['ok']:
        raise HttpError(409 if r['error'].startswith(('Only', 'This flag', 'That')) else 400, r['error'])
    return ok(r)


@route('GET', '/api/flags')
def flags_view(req):
    from portfolio import flags
    return ok(flags.view())


@route('POST', '/api/flags/dismiss')
def flags_dismiss(req):
    from portfolio import flags
    return _flag(flags.dismiss(_fid(req)))


@route('POST', '/api/flags/correct')
def flags_correct(req):
    from portfolio import flags
    return _flag(flags.correct(_fid(req), req.json().get('value')))


@route('POST', '/api/flags/undo')
def flags_undo(req):
    from portfolio import flags
    return _flag(flags.undo(_fid(req)))


@route('POST', '/api/flags/dismiss_all')
def flags_dismiss_all(req):
    from portfolio import flags
    return _flag(flags.dismiss_all(str(req.json().get('kind') or '')))


@route('POST', '/api/flags/undo_all')
def flags_undo_all(req):
    from portfolio import flags
    return _flag(flags.undo_all(str(req.json().get('kind') or '')))


# ── Slice 9c: older unmatched sales (a list, not flags; local data only) ──

@route('GET', '/api/older_sales')
def older_sales_view(req):
    from portfolio import older_sales
    try:
        offset, limit = int(req.arg('offset') or 0), int(req.arg('limit') or older_sales.PAGE)
    except ValueError:
        raise HttpError(400, 'offset and limit must be whole numbers.')
    return ok(older_sales.listing(offset, limit))


# ── Slice 9c: unboxings (cases, capsules and terminals opened) ────────────

@route('GET', '/api/unboxings')
def unboxings_view(req):
    from portfolio import dashboard, unboxings
    confirmations.refreshed()               # local data only: explains changes, then proposes
    try:
        return ok(unboxings.view(req.arg('source') or dashboard.SOURCE, req.arg('steamid') or None,
                                 req.arg('tab') or 'cases', req.arg('kind') or None))
    except (dashboard.UnknownSource, ValueError) as e:
        raise HttpError(400, str(e))


@route('GET', '/api/how_got')
def how_got_view(req):
    """Platform step 3: every copy you hold by how you got it, with the six
    ribbons, priced by your primary marketplace (or ?source=)."""
    from portfolio import dashboard, how_got
    src = req.arg('source') or None
    try:
        return ok(how_got.view(req.arg('steamid') or None, src))
    except dashboard.UnknownSource as e:
        raise HttpError(400, str(e))


@route('GET', '/api/tradeups')
def tradeups_view(req):
    from portfolio import dashboard, tradeups
    confirmations.refreshed()
    try:
        return ok(tradeups.view(req.arg('source') or dashboard.SOURCE, req.arg('steamid') or None))
    except dashboard.UnknownSource as e:
        raise HttpError(400, str(e))


@route('GET', '/api/tokens/tab')
def tokens_tab(req):
    from portfolio import dashboard, tokens as ptokens
    try:
        return ok(ptokens.tab_view(req.arg('source') or dashboard.SOURCE, req.arg('steamid') or None))
    except dashboard.UnknownSource as e:
        raise HttpError(400, str(e))


# ── Slice 12b: price history (daily rollups) for the charts ─────────────

from portfolio import price_history  # noqa: E402  (registers the rollup job)


def _source(req):
    from portfolio import dashboard
    from marketplaces import registry
    src = req.arg('source') or dashboard.SOURCE
    if src == dashboard.BEST:              # Phase 4: charts need one marketplace
        src = dashboard.chart_source()
    if not ((registry.manifest(src) or {}).get('capabilities') or {}).get('prices'):
        raise HttpError(400, 'Pick a marketplace that has prices.')
    return src


@route('GET', '/api/history/holding')
def history_holding(req):
    try:
        hid = int(req.arg('id'))
    except (TypeError, ValueError):
        raise HttpError(400, 'A holding id is required.')
    h = next((h for h in holdings.list_holdings(None, include_empty=True) if h['id'] == hid), None)
    if not h:
        raise HttpError(404, 'That holding was not found.')
    try:
        s = price_history.series(h['market_hash_name'], _source(req), req.arg('range') or '30d')
    except ValueError as e:
        raise HttpError(400, str(e))
    return ok({**s, 'holding_id': hid, 'quantity': h['quantity']})


@route('GET', '/api/history/holding_lines')
def history_holding_lines(req):
    """v1.2 step 5: one line per source for the item chart."""
    try:
        hid = int(req.arg('id'))
    except (TypeError, ValueError):
        raise HttpError(400, 'A holding id is required.')
    h = next((h for h in holdings.list_holdings(None, include_empty=True) if h['id'] == hid), None)
    if not h:
        raise HttpError(404, 'That holding was not found.')
    try:
        s = price_history.series_all(h['market_hash_name'], req.arg('range') or '30d')
    except ValueError as e:
        raise HttpError(400, str(e))
    return ok({**s, 'holding_id': hid, 'quantity': h['quantity']})


from portfolio import item_reads  # noqa: E402,F401  (registers the per-item and daily price jobs)


@route('GET', '/api/history/portfolio')
def history_portfolio(req):
    try:
        return ok(price_history.portfolio_series(_source(req), req.arg('range') or '30d', req.arg('steamid') or None))
    except ValueError as e:
        raise HttpError(400, str(e))


@route('GET', '/api/history/sparklines')
def history_sparklines(req):
    """v1.4: one batched reply with the holdings list's sparklines."""
    return ok(price_history.sparklines(_source(req), req.arg('steamid') or None))


# ── Slice 12b: CSV export and the CSV import of costs (as proposals) ─────

from portfolio import csvio  # noqa: E402


def _export(kind):
    def handler(req):
        src = _source(req) if kind in ('holdings', 'history', 'unboxings') else None
        try:
            data = csvio.export(kind, source=src, steamid=req.arg('steamid') or None, rng=req.arg('range') or 'all')
        except ValueError as e:
            raise HttpError(400, str(e))
        import time as _t
        name = f"track2-{kind}{'-' + src if src else ''}-{_t.strftime('%Y-%m-%d')}.csv"
        return 200, {'Content-Type': 'text/csv; charset=utf-8', 'Cache-Control': 'no-store',
                     'Content-Disposition': f'attachment; filename="{name}"'}, data
    return handler


for _kind in csvio.KINDS:
    route('GET', f'/api/export/{_kind}.csv')(_export(_kind))


def _csv_text(req):
    text = req.json().get('csv')
    if not isinstance(text, str) or not text.strip():
        raise HttpError(400, 'Paste or choose a CSV file first.')
    return text


@route('POST', '/api/import/costs/preview')
def import_preview(req):
    r = csvio.preview(_csv_text(req))
    if not r['ok']:
        raise HttpError(400, r['error'])
    return ok(r)


@route('POST', '/api/import/costs/propose')
def import_propose(req):
    r = csvio.propose(_csv_text(req))
    if not r['ok']:
        raise HttpError(400, r['error'])
    return ok(r)


@route('POST', '/api/import/sales/preview')
def import_sales_preview(req):
    r = csvio.preview_sales(_csv_text(req))
    if not r['ok']:
        raise HttpError(400, r['error'])
    return ok(r)


@route('POST', '/api/import/sales/propose')
def import_sales_propose(req):
    r = csvio.propose_sales(_csv_text(req))
    if not r['ok']:
        raise HttpError(400, r['error'])
    return ok(r)


@route('GET', '/api/import/costs')
def import_listing(req):
    return ok(csvio.listing())


# ── v1.1: database backups (data/backups; Phase 9: each checked, cs2tracker.db
# with them; Phase D: gzipped, free space checked; 22 Oct 2026: every 2 weeks,
# the newest 6 kept) ──

from core import backup  # noqa: E402  (registers the backup job)


@route('GET', '/api/backups')
def backups_list(req):
    return ok({'backups': backup.listing(), 'keep': backup.KEEP, 'folder': backup.folder(), 'sets': backup.sets(),
               'disk': backup.disk(),           # Phase D: the SD card's free space
               'files': backup.files(),         # 1 Nov 2026: every file in each folder, to download or delete
               'every_days': backup.EVERY_DAYS, 'stale_days': backup.STALE_DAYS, 'next': backup.next_at()})


@route('POST', '/api/backups/now')
def backups_now(req):
    return ok(backup.make_all())


@route('GET', '/api/backups/download')
def backups_download(req):
    """One listed backup, sent from its file (its side files aren't: a copy the
    app made has none)."""
    import os
    from app import FileBody
    dest, f = backup.find(req.arg('set') or '', req.arg('name') or '')
    if not f:
        raise HttpError(404, 'That backup is not there any more.')
    shown = ''.join(c if c.isascii() and c.isprintable() and c not in '"\\' else '_' for c in f['name'])
    return 200, {'Content-Type': 'application/octet-stream', 'Cache-Control': 'no-store',
                 'Content-Disposition': f'attachment; filename="{shown}"'}, FileBody(os.path.join(dest, f['name']))


@route('GET', '/api/combos')
def combos_list(req):
    from portfolio import combos
    return ok(combos.listing())


@route('POST', '/api/combos/save')
def combos_save(req):
    from portfolio import combos
    j = req.json()
    r = combos.save(j.get('combo'), j.get('id'))
    if not r['ok']:
        raise HttpError(409 if 'any more' in r['error'] or 'delete one' in r['error'] else 400, r['error'])
    return ok(r)


@route('POST', '/api/combos/delete')
def combos_delete(req):
    from portfolio import combos
    r = combos.delete(str(req.json().get('id') or ''))
    if not r['ok']:
        raise HttpError(409, r['error'])
    return ok(r)


@route('POST', '/api/combos/loadout')
def combos_loadout(req):
    from portfolio import combos
    return ok(combos.set_loadout(req.json().get('loadout')))


@route('POST', '/api/backups/delete')
def backups_delete(req):
    j = req.json()
    r = backup.delete(str(j.get('set') or ''), str(j.get('name') or ''))
    if not r['ok']:
        raise HttpError(409, r['error'])
    return ok(r)


# ── v1.2 step 4 (Q4): one holding's price on every marketplace ───────────

@route('GET', '/api/holding/prices')
def holding_prices(req):
    from portfolio import holding_prices as hp
    try:
        hid = int(req.arg('id'))
    except (TypeError, ValueError):
        raise HttpError(400, 'A holding id is required.')
    h = hp.find(hid)
    if not h:
        raise HttpError(404, 'That holding was not found.')
    return ok(hp.for_holding(h))


# ── platform step 1: a cost on each copy (portfolio/copy_costs.py) ───────

@route('GET', '/api/holding/copies')
def holding_copies(req):
    from core import db
    from portfolio import copy_costs
    try:
        hid = int(req.arg('id'))
    except (TypeError, ValueError):
        raise HttpError(400, 'A holding id is required.')
    conn = db.connect()
    try:
        if not conn.execute('SELECT 1 FROM holdings WHERE id=?', (hid,)).fetchone():
            raise HttpError(404, 'That holding was not found.')
        return ok({'holding_id': hid, 'copies': copy_costs.copies(conn, hid),
                   'breakdown': copy_costs.breakdown(conn, [hid]).get(hid, [])})
    finally:
        conn.close()


@route('GET', '/api/no_cost')
def no_cost_list(req):
    """Platform step 3: the counted copies with no cost, by item, priced at
    today's value where there is one (the Portfolio's No cost yet section)."""
    from core import db
    from portfolio import copy_costs, trade_costs
    conn = db.connect()
    try:
        items = copy_costs.no_cost(conn, req.arg('steamid') or None)
    finally:
        conn.close()
    from steam import icons
    today = trade_costs.price_today([i['name'] for i in items]) if items else {}
    for i in items:
        i['icon'] = icons.shown(i['icon'])
        i['price_today'] = today.get(i['name'])
    return ok({'items': items})


@route('POST', '/api/copy_cost')
def copy_cost_act(req):
    """action: 'copy' (one copy's cost; price empty clears it), 'holding'
    (every counted copy: confirm to override recorded costs), 'missing' (only
    the copies with no cost), 'estimate' (today's price on the copies with no
    cost), 'use_found' (the recorded costs kept beside yours: one copy, or a
    holding's), or 'undo' (a batch)."""
    from core import db
    from portfolio import confirmations, copy_costs, pricing
    j = req.json()
    action = j.get('action')
    conn = db.connect()
    try:
        with conn:
            if action == 'undo':
                if not j.get('batch'):
                    raise HttpError(400, 'Which change? (batch)')
                r = {'ok': True, **copy_costs.undo(conn, str(j['batch']))}
            elif action == 'estimate':
                try:
                    hid = int(j.get('holding_id'))
                except (TypeError, ValueError):
                    raise HttpError(400, 'A holding id is required.')
                h = conn.execute('SELECT market_hash_name FROM holdings WHERE id=?', (hid,)).fetchone()
                if not h:
                    raise HttpError(404, 'That holding was not found.')
                from portfolio import trade_costs
                p = trade_costs.price_today([h['market_hash_name']]).get(h['market_hash_name'])
                if p is None:
                    raise HttpError(400, 'No price yet to estimate from.')
                batch = copy_costs.new_batch('estimate')
                n = copy_costs.set_estimates(conn, {(c['steamid'], c['asset_id']): (p, 'GBP')
                                                    for c in copy_costs.held_copies(conn, hid) if c['cost'] is None},
                                             batch, "today's price (you chose it)")
                r = {'ok': True, 'set': n, 'batch': batch, 'price': p}
            elif action in ('copy', 'copies', 'holding', 'missing', 'use_found'):
                p, err = copy_costs.check_price(j.get('price'))
                if err:
                    raise HttpError(400, err)
                if action == 'copy':
                    if not (j.get('steamid') and j.get('asset_id')):
                        raise HttpError(400, 'Which copy? (steamid, asset_id)')
                    r = copy_costs.set_copy(conn, str(j['steamid']), str(j['asset_id']), p, pricing.currency())
                elif action == 'copies':
                    keys = [(str(k.get('steamid')), str(k.get('asset_id'))) for k in (j.get('copies') or [])
                            if isinstance(k, dict) and k.get('steamid') and k.get('asset_id')]
                    if not keys or len(keys) != len(j.get('copies') or []) or len(keys) > 5000:
                        raise HttpError(400, 'Which copies? (copies: [{steamid, asset_id}])')
                    r = copy_costs.set_copies(conn, keys, p, pricing.currency(), confirm=bool(j.get('confirm')))
                    if not r['ok']:
                        if r.get('ask'):
                            return ok(r)               # asks first over a recorded cost: {ok: False, ask, error}
                        raise HttpError(404, r['error'])
                elif action in ('holding', 'missing'):
                    try:
                        hid = int(j.get('holding_id'))
                    except (TypeError, ValueError):
                        raise HttpError(400, 'A holding id is required.')
                    if p is None:
                        raise HttpError(400, 'Enter a price.')
                    r = copy_costs.set_holding(conn, hid, p, pricing.currency(), 'typed', confirm=bool(j.get('confirm')),
                                               only_missing=action == 'missing')
                    if not r['ok']:
                        return ok(r)                   # asks first: {ok: False, ask, error}
                else:
                    if j.get('holding_id') is not None:
                        keys = [(c['steamid'], c['asset_id']) for c in copy_costs.held_copies(conn, int(j['holding_id']))]
                    else:
                        keys = [(str(j.get('steamid')), str(j.get('asset_id')))]
                    r = copy_costs.use_found(conn, keys)
            else:
                raise HttpError(400, f'Unknown action: {action!r}')
        if not r.get('ok', True):
            raise HttpError(404 if 'not found' in r.get('error', '') else 400, r['error'])
    finally:
        conn.close()
    confirmations.stale()
    return ok(r)


# ── v1.3.0: "Where did this come from?" and possible duplicates ──────────

@route('GET', '/api/origins')
def origins_view(req):
    from portfolio import origins
    return ok(origins.view())


@route('POST', '/api/origins')
def origins_act(req):
    from portfolio import origins
    j = req.json()
    action = j.get('action')
    if action == 'confirm_all':
        return ok(origins.confirm_all())
    sid, aid = str(j.get('steamid') or ''), str(j.get('asset_id') or '')
    if not sid or not aid:
        raise HttpError(400, 'A copy (steamid and asset_id) is required.')
    if action == 'confirm':
        tid = j.get('trade_id')
        try:
            tid = None if tid in (None, '') else int(tid)
        except (TypeError, ValueError):
            raise HttpError(400, 'trade_id must be a number.')
        r = origins.confirm(sid, aid, j.get('origin') or None, trade_id=tid)
    elif action == 'undo':
        r = origins.undo(sid, aid)
    else:
        raise HttpError(400, 'action must be confirm, confirm_all or undo.')
    if not r['ok']:
        raise HttpError(409 if r['error'].startswith(('Only', 'That')) else 400, r['error'])
    return ok(r)


@route('GET', '/api/dupes')
def dupes_view(req):
    from portfolio import dupes
    return ok(dupes.view())


@route('POST', '/api/dupes')
def dupes_act(req):
    from portfolio import dupes
    j = req.json()
    key, action = str(j.get('key') or ''), j.get('action')
    ref = str(j.get('ref') or '')
    if action in ('confirm', 'unconfirm') and not ref:
        raise HttpError(400, 'Which record? (ref)')
    if action == 'confirm':                        # v1.3.1: confirmed duplicates
        r = dupes.confirm(ref)
    elif action == 'unconfirm':
        r = dupes.unconfirm(ref)
    elif action == 'confirm_all':
        r = dupes.confirm_all()
    elif action == 'unconfirm_all':
        r = dupes.unconfirm_all()
    elif not key:
        raise HttpError(400, 'Which possible duplicate? (key)')
    elif action == 'confirm_group':
        r = dupes.confirm_group(key)
    elif action == 'unconfirm_group':
        r = dupes.unconfirm_group(key)
    elif action == 'undo':
        r = dupes.undo(key)
    elif action in dupes.ACTIONS:
        r = dupes.answer(key, action, j.get('keep'))
    else:
        raise HttpError(400, 'action must be keep, merge, dismiss, undo, confirm, confirm_group, confirm_all, '
                        'unconfirm, unconfirm_group or unconfirm_all.')
    if not r['ok']:
        raise HttpError(409 if r['error'].startswith(('Only', 'That')) else 400, r['error'])
    return ok(r)


# ── Full build: the alerts the shared pop-up shows (portfolio/alerts.py) ──

@route('GET', '/api/alerts')
def alerts_list(req):
    from portfolio import alerts
    return ok({'pending': alerts.pending(), 'recent': alerts.recent() if req.arg('recent') == '1' else None})


@route('POST', '/api/alerts/seen')
def alerts_seen(req):
    from portfolio import alerts
    j = req.json()
    if j.get('all') is True:
        return ok({'seen': alerts.seen(all_=True)})
    if not isinstance(j.get('ids'), list):
        raise HttpError(400, 'A list of alert ids is required.')
    return ok({'seen': alerts.seen(j['ids'])})


# ── Full build, Step 7: Snipes (portfolio/snipes.py) ──

@route('GET', '/api/snipes')
def snipes_view(req):
    """The Snipes tab and Home's card: every target with its best live
    listings. Reads the DB only."""
    return ok(snipes.view())


def _snipe_id(j):
    try:
        return int(j.get('id'))
    except (TypeError, ValueError):
        raise HttpError(400, 'A Snipe id is required.')


@route('POST', '/api/snipes/save')
def snipes_save(req):
    """A new target (no id) or an edited one."""
    j = req.json()
    try:
        return ok(snipes.update(_snipe_id(j), j) if j.get('id') else snipes.create(j))
    except ValueError as e:
        raise HttpError(400, str(e))


@route('POST', '/api/snipes/act')
def snipes_act(req):
    """pause / resume / delete / undelete / up / down."""
    j = req.json()
    try:
        return ok(snipes.act(_snipe_id(j), str(j.get('action') or '')))
    except ValueError as e:
        raise HttpError(400, str(e))


@route('POST', '/api/snipes/check')
def snipes_check(req):
    """A button: check one target now (the budget rules still apply)."""
    t = snipes.get(_snipe_id(req.json()))
    if not t or t['deleted_at']:
        raise HttpError(404, 'That Snipe was not found.')
    return ok({'result': snipes.check(t), 'view': snipes.view()})


@route('GET', '/api/snipes/context')
def snipes_context(req):
    """The editor's price context for one name: stored prices only."""
    name = str(req.arg('name') or '').strip()
    if not name or len(name) > 200:
        raise HttpError(400, 'An item name is required.')
    return ok(snipes.context(name))


@route('POST', '/api/snipes/inspect')
def snipes_inspect(req):
    """A button: an inspect link read through the GC helper."""
    try:
        return ok(snipes.inspect(req.json().get('link')))
    except ValueError as e:
        raise HttpError(400, str(e))


@route('POST', '/api/snipes/settings')
def snipes_settings(req):
    """How often each target is checked by default (5-60 min)."""
    try:
        return ok({'every_min': snipes.set_every_min(req.json().get('every_min'))})
    except (TypeError, ValueError):
        raise HttpError(400, 'Pick 5 to 60 minutes.')


# ── the Changes rework (20 Oct 2026): your trade history ────────────────

from portfolio import timeline  # noqa: E402  (registers its rebuild job)
from steam import inv_history_back  # noqa: E402,F401  (registers the slow read of older inventory history)


@route('GET', '/api/timeline')
def timeline_page(req):
    try:
        return ok(timeline.page(steamid=req.arg('steamid') or None, kind=req.arg('kind') or None,
                                source=req.arg('source') or None, q=(req.arg('q') or '').strip()[:100] or None,
                                since=_int_arg(req, 'since'), until=_int_arg(req, 'until'),
                                before=req.arg('before') or None, limit=_int_arg(req, 'limit') or timeline.PAGE,
                                cat=req.arg('cat') or None, status=req.arg('status') or None,
                                direction=req.arg('dir') or None, priced=req.arg('priced') == '1'))
    except ValueError as e:
        raise HttpError(400, str(e))


@route('GET', '/api/timeline/event')
def timeline_event(req):
    e = timeline.event(_int_arg(req, 'id', required=True))
    if not e:
        raise HttpError(404, 'That event was not found.')
    return ok(e)


@route('GET', '/api/timeline/item')
def timeline_item(req):
    name = (req.arg('name') or '').strip()
    if not name or len(name) > 200:
        raise HttpError(400, 'An item name is required.')
    return ok(timeline.item(name))


@route('GET', '/api/timeline/graphs')
def timeline_graphs(req):
    return ok(timeline.graphs(steamid=req.arg('steamid') or None, since=_int_arg(req, 'since')))


def _int_arg(req, key, required=False):
    v = req.arg(key)
    if v in (None, ''):
        if required:
            raise HttpError(400, f'{key} is required.')
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        raise HttpError(400, f'{key} must be a number.')


@route('GET', '/api/changes/auto')
def changes_auto(req):
    """The questions answered by themselves: on or off, and what turning it
    on would answer (a preview: nothing is written)."""
    from portfolio import auto_answers
    return ok({**auto_answers.status(), 'preview': auto_answers.preview()})


@route('POST', '/api/changes/auto')
def changes_auto_set(req):
    from portfolio import auto_answers
    j = req.json()
    if j.get('on') is True:
        r = auto_answers.turn_on()
    elif j.get('on') is False:
        r = auto_answers.turn_off(undo_first_run=bool(j.get('undo')))
    else:
        raise HttpError(400, 'on must be true or false.')
    if not r.get('ok'):
        raise HttpError(409, r.get('error') or 'Not changed.')
    return ok(r)


# ── 21 Oct 2026 (owner): the marketplace badges on every item, and the
# one-marketplace item chart (portfolio/market_strip.py) ─────────────────

@route('GET', '/api/market_strip')
def market_strip_view(req):
    from portfolio import market_strip
    return ok(market_strip.holdings_view(req.arg('steamid') or None))


@route('POST', '/api/market_strip/names')
def market_strip_names(req):
    from portfolio import market_strip
    names = (req.json() or {}).get('names')
    if not isinstance(names, list):
        raise HttpError(400, 'names must be a list of item names.')
    return ok(market_strip.names([str(n) for n in names]))


@route('GET', '/api/item_chart')
def item_chart(req):
    from portfolio import market_strip
    name = req.arg('name')
    hid = req.arg('holding')
    if hid:
        try:
            hid = int(hid)
        except ValueError:
            raise HttpError(400, 'holding must be a holding id.')
        h = next((h for h in holdings.list_holdings(None, include_empty=True) if h['id'] == hid), None)
        if not h:
            raise HttpError(404, 'That holding was not found.')
        name = h['market_hash_name']
    if not name:
        raise HttpError(400, 'An item name or a holding id is required.')
    try:
        return ok(market_strip.chart(name, req.arg('source'), req.arg('range') or '30d', hid or None))
    except ValueError as e:
        raise HttpError(400, str(e))
