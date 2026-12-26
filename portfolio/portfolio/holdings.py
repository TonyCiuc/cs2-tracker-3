"""portfolio/holdings.py -- the book: holdings built from Steam inventories.

In this app a `holdings` row IS the Holding (Track2's CONTEXT.md term); there
is no workbook. Each signed-in account's inventory read creates DRAFT
holdings, one per (account, market_hash_name), and links every copy to its
holding by asset id in `holding_assets`. So every holding is asset-linked
from day one, which is what later slices match purchases and token
redemptions against (Track2's `(sheet, wb_row)` keys become `holding_id`).

Rules:
  * An asset already linked stays with its holding, whatever its name now.
  * A new asset joins the account's holding of that name (any status), or
    a new draft holding is made for it.
  * Only a COMPLETE read marks linked assets that were not seen as gone
    (present=0). Rows are never deleted: a missing copy is evidence for the
    later sold/traded/storage questions, not something to forget.
  * quantity = the holding's held copies: present in the inventory, or
    acknowledged as in a Storage Unit (slice 9).
  * Slice 9: after an account's first COMPLETE read (the baseline), each
    later read records its changes in `inventory_changes`
    (portfolio/history.py): a copy no longer seen in a complete read has
    GONE; a new asset id has ARRIVED (from any read).
  * Nothing here costs a Copy (portfolio/copy_costs.py does): buy_price is
    the average of the counted Copies' costs, worked out by recount().
"""
import json

from core import clock, db
from steam import accounts, icons, inventory

DRAFT = 'draft'
PROTECTED_CONTEXT = '16'                 # Steam's trade-protected context (steam/inventory.PROTECTED_CONTEXT)
READ_KEY = 'inventory.last.%s'           # the latest read's outcome, per account (Settings -> Steam accounts)
COMPLETE_KEY = 'inventory.complete.%s'   # the latest complete read, per account
# Phase 7c: with the 5 Aug workbook as the book, a Steam copy it does not cover
# is not counted (holding_assets.review): see reconcile().
BASELINE_KEY = 'workbook.baseline_at'
UNCOUNTED = ('pending', 'baseline', 'dismissed')
COUNTED = "COALESCE(a.review, '') NOT IN ('pending', 'baseline', 'dismissed')"
HELD = '(a.present=1 OR a.in_storage=1) AND ' + COUNTED     # a copy that counts in its holding
# Platform step 5 (scenario 57): a removed account's holdings stay stored but
# count nowhere; signing it in again brings them back (accounts.upsert_signed_in).
ACTIVE = "h.steamid NOT IN (SELECT steamid FROM accounts WHERE status='removed')"


def apply_inventory(steamid, items, complete, protected_read=False):
    """Merge one inventory read into the book. Returns counts.

    protected_read (2 Nov 2026): whether this read also read Steam's
    trade-protected context (16; steam/inventory._read_protected). When it
    did not, a copy last seen there is not taken for gone, however complete
    the rest of the read: it is still yours, Steam just did not show it."""
    # the pictures phase (from 1.5.0): by name, for every screen, kept after the item leaves
    icons.remember((it.get('market_hash_name'), it.get('icon')) for it in items or [])
    now = int(clock.now())
    created = linked = gone = 0
    baseline = db.get_setting(COMPLETE_KEY % steamid)
    changes = []
    conn = db.connect()
    try:
        with conn:
            rows = {r['asset_id']: r for r in conn.execute(
                'SELECT asset_id, holding_id, present, in_storage, last_seen_at, origin, review, context '
                'FROM holding_assets '
                'WHERE steamid=?', (steamid,))}
            known = {a: r['holding_id'] for a, r in rows.items()}
            by_name = {r['market_hash_name']: r['id'] for r in conn.execute(
                'SELECT id, market_hash_name FROM holdings WHERE steamid=?', (steamid,))}
            new_account = not baseline and not by_name       # Full build, Step 4 (trade_costs.first_read)
            seen = set()
            for it in items:
                aid = it.get('asset_id')
                mhn = it.get('market_hash_name') or it.get('name')
                if not aid or not mhn or aid in seen:
                    continue
                seen.add(aid)
                if aid in known:
                    conn.execute('UPDATE holding_assets SET present=1, in_storage=0, last_seen_at=?, float=?, '
                                 'paint_seed=?, applied=?, context=?, protected_until=? WHERE steamid=? AND asset_id=?',
                                 (now, it.get('float'), it.get('paint_seed'), web_applied(it), it.get('context') or '2',
                                  it.get('protected_until'), steamid, aid))
                    if not rows[aid]['present']:
                        # back again: whatever was said about its leaving is settled
                        conn.execute("UPDATE inventory_changes SET status='returned' WHERE steamid=? AND "
                                     "asset_id=? AND change IN ('gone','never_seen') AND status!='returned'",
                                     (steamid, aid))
                    continue
                hid = by_name.get(mhn)
                if hid is None:
                    hid = conn.execute(
                        'INSERT INTO holdings (steamid, market_hash_name, name, type, exterior, rarity, '
                        'rarity_color, icon, marketable, tradable, quantity, status, created_at, updated_at) '
                        'VALUES (?,?,?,?,?,?,?,?,?,?,0,?,?,?)',
                        (steamid, mhn, it.get('name') or mhn, it.get('type'), it.get('exterior'),
                         it.get('rarity'), it.get('rarity_color'), it.get('icon'),
                         int(bool(it.get('marketable'))), int(bool(it.get('tradable'))), DRAFT, now, now)).lastrowid
                    by_name[mhn] = hid
                    created += 1
                conn.execute('INSERT INTO holding_assets (steamid, asset_id, holding_id, float, paint_seed, '
                             'present, first_seen_at, last_seen_at, applied, context, protected_until) '
                             'VALUES (?,?,?,?,?,1,?,?,?,?,?)',
                             (steamid, aid, hid, it.get('float'), it.get('paint_seed'), now, now, web_applied(it),
                              it.get('context') or '2', it.get('protected_until')))
                linked += 1
                if baseline:
                    changes.append((steamid, aid, hid, mhn, 'arrived', int(baseline), now))
            # 2 Nov 2026: a holding's Tradable / Marketable follow its copies as Steam shows them now (they
            # were the first copy's for ever: one read while trade-protected said "not tradable" for good)
            flags = {}
            for it in items:
                aid, mhn = it.get('asset_id'), it.get('market_hash_name') or it.get('name')
                hid = (known.get(aid) if aid in known else by_name.get(mhn)) if aid and mhn else None
                if hid is not None:
                    f = flags.setdefault(hid, [0, 0])
                    f[0] |= int(bool(it.get('marketable')))
                    f[1] |= int(bool(it.get('tradable')))
            for hid, (mk, tr) in flags.items():
                conn.execute('UPDATE holdings SET marketable=?, tradable=? WHERE id=? AND (marketable IS NOT ? '
                             'OR tradable IS NOT ?)', (mk, tr, hid, mk, tr))
            if complete:
                missing = [a for a in known if a not in seen
                           and (protected_read or rows[a]['context'] != PROTECTED_CONTEXT)]
                names = {r['id']: r['market_hash_name'] for r in conn.execute(
                    'SELECT id, market_hash_name FROM holdings WHERE steamid=?', (steamid,))}
                for aid in missing:
                    cur = conn.execute('UPDATE holding_assets SET present=0 WHERE steamid=? AND asset_id=? '
                                       'AND present=1', (steamid, aid))
                    gone += cur.rowcount
                    if cur.rowcount and rows[aid]['review'] in UNCOUNTED:
                        # Phase 7c: never counted, so its leaving asks nothing; an unanswered
                        # "not in your workbook" question goes with it
                        conn.execute("DELETE FROM inventory_changes WHERE steamid=? AND asset_id=? "
                                     "AND change='unregistered' AND status='open'", (steamid, aid))
                    elif cur.rowcount and baseline:
                        changes.append((steamid, aid, known[aid], names.get(known[aid]), 'gone',
                                        rows[aid]['last_seen_at'], now))
            conn.executemany('INSERT OR IGNORE INTO inventory_changes (steamid, asset_id, holding_id, name, change, '
                             'last_seen_at, noticed_at) VALUES (?,?,?,?,?,?,?)', changes)
            if reconcile(conn, now)['active']:
                for sid in {r['steamid'] for r in conn.execute('SELECT DISTINCT steamid FROM holdings')}:
                    recount(conn, sid, now)
            else:
                recount(conn, steamid, now)
    finally:
        conn.close()
    if complete:
        db.set_setting(COMPLETE_KEY % steamid, now)
        if new_account and seen:
            from portfolio import trade_costs
            trade_costs.first_read(steamid)
    return {'holdings_created': created, 'assets_linked': linked, 'assets_seen': len(seen),
            'assets_gone': gone, 'changes': len(changes)}


def web_applied(it):
    """Platform step 2: the stickers, charms and patches a web read shows on
    an item, kept on its copy (JSON text), or None."""
    keep = {}
    for k in ('stickers', 'charms', 'patches'):
        lst = [{'name': x.get('name'), 'full_name': x.get('full_name'), 'icon': x.get('icon')}
               for x in it.get(k) or [] if isinstance(x, dict) and x.get('name')]
        if lst:
            keep[k] = lst
    return json.dumps(keep, sort_keys=True) if keep else None


def holding_for(conn, steamid, name, now=None, exterior=None):
    """The account's holding of that name, made (an empty draft) if missing.
    Used for copies no read has seen: a never-seen purchase put in Storage,
    and the 5 Aug workbook's copies (Phase 7)."""
    r = conn.execute('SELECT id FROM holdings WHERE steamid=? AND market_hash_name=?', (steamid, name)).fetchone()
    if r:
        return r['id']
    now = int(now or clock.now())
    return conn.execute('INSERT INTO holdings (steamid, market_hash_name, name, exterior, quantity, status, '
                        "created_at, updated_at) VALUES (?,?,?,?,0,'draft',?,?)",
                        (steamid, name, name, exterior, now, now)).lastrowid


def reconcile(conn, now=None):
    """Phase 7c (owner, 2026-10-09): the 5 Aug workbook is the book. Every Steam
    copy that counts and is not matched yet takes the place of one workbook
    copy of the same name (that account first, then the same pattern): the
    item's count stays the workbook's, now with the real copy, on the account
    Steam sees it on. A copy the workbook does not cover is not counted:
    first seen by the cut-off (BASELINE_KEY) it was 'baseline' (hidden: it was
    there already); after it, 'pending' and asked in Changes ("Not in your
    5 Aug workbook": Keep -> 'kept', Not mine -> 'dismissed'). owner, 20 Oct:
    nothing is hidden any more (every copy Steam shows counts): a new one is
    'pending', answered Keep by itself (portfolio/auto_answers.py), and
    portfolio/copy_guard.py counted the hidden ones once. Off until the
    cut-off is set (portfolio/tools/import_workbook.py --link-steam).
    Inside the caller's transaction; the caller recounts every account."""
    r = conn.execute('SELECT value FROM app_settings WHERE key=?', (BASELINE_KEY,)).fetchone()
    out = {'active': bool(r and r['value']), 'linked': 0, 'baseline': 0, 'pending': 0, 'kept': 0, 'costs_moved': 0}
    if not out['active']:
        return out
    cut, now = int(float(r['value'])), int(now or clock.now())
    free = {}
    for w in conn.execute("SELECT a.steamid, a.asset_id, a.paint_seed, h.market_hash_name AS name "
                          'FROM holding_assets a JOIN holdings h ON h.id=a.holding_id '
                          "WHERE a.origin='workbook' AND a.in_storage=1 AND a.storage_retired_by IS NULL "
                          'ORDER BY a.asset_id'):
        free.setdefault(w['name'], []).append(dict(w))
    matched = {r[0] for r in conn.execute("SELECT storage_retired_by FROM holding_assets "
                                          "WHERE origin='workbook' AND storage_retired_by IS NOT NULL")}
    todo = conn.execute("SELECT a.steamid, a.asset_id, a.holding_id, a.paint_seed, a.first_seen_at, "
                        'h.market_hash_name AS name FROM holding_assets a JOIN holdings h ON h.id=a.holding_id '
                        "WHERE (a.present=1 OR a.in_storage=1) AND COALESCE(a.origin, '') != 'workbook' "
                        'AND a.review IS NULL ORDER BY a.first_seen_at, a.asset_id').fetchall()
    # the Tokens phase (owner, 9 Oct): a Copy whose asset id is a Redemption on
    # its account has a certain Origin, so it is kept, not asked about
    redeemed = {(t['steamid'], t['asset_id']): t for t in conn.execute(
        'SELECT steamid, asset_id, tokens, refunded_tokens, transaction_date, tournament FROM token_redemptions')}
    asks = []
    for c in todo:
        if c['asset_id'] in matched:
            continue
        ws = free.get(c['name'])
        if ws:
            w = min(ws, key=lambda w: (w['steamid'] != c['steamid'],
                                       not (c['paint_seed'] is not None and w['paint_seed'] == c['paint_seed'])))
            ws.remove(w)
            conn.execute('UPDATE holding_assets SET in_storage=0, storage_retired_by=? WHERE steamid=? AND asset_id=?',
                         (c['asset_id'], w['steamid'], w['asset_id']))
            out['linked'] += 1
            continue
        state = 'pending'                     # owner, 20 Oct: never 'baseline' (hidden) any more
        t = redeemed.get((c['steamid'], c['asset_id']))
        if t is not None:                       # its Origin is certain: kept, whenever it arrived
            _keep_redeemed(conn, c, t, now)
            out['kept'] += 1
            continue
        conn.execute('UPDATE holding_assets SET review=? WHERE steamid=? AND asset_id=?',
                     (state, c['steamid'], c['asset_id']))
        out[state] += 1
        if state == 'pending':
            asks.append((c['steamid'], c['asset_id'], c['holding_id'], c['name'], now))
    conn.executemany("INSERT OR IGNORE INTO inventory_changes (steamid, asset_id, holding_id, name, change, "
                     "noticed_at, cls, status) VALUES (?,?,?,?,'unregistered',?,'unregistered','open')", asks)
    # owner, 10 Oct: a redeemed Copy already hidden as 'baseline' (in the inventory
    # on the cut-off day, not in the Workbook) is counted too, with Undo.
    for b in conn.execute("SELECT a.steamid, a.asset_id, a.holding_id, h.market_hash_name AS name "
                          "FROM holding_assets a JOIN holdings h ON h.id=a.holding_id "
                          "WHERE a.review='baseline'").fetchall():
        t = redeemed.get((b['steamid'], b['asset_id']))
        if t is not None:
            _keep_redeemed(conn, b, t, now)
            out['kept'] += 1
    # Found live 10 Oct: a Copy matched to a Workbook copy on the other account
    # left its Workbook cost behind. The cost follows the Copy (platform step 1:
    # the Workbook copy's own cost, to a Copy with no cost or only an estimate);
    # run every time, so a Copy linked before gets its cost too.
    from portfolio import copy_costs
    if conn.execute('SELECT 1 FROM holdings WHERE cost_known IS NULL AND buy_price IS NOT NULL LIMIT 1').fetchone():
        copy_costs.rollup(conn, now=now)       # a holding costed the old way: its copies carry it first
    moves = conn.execute(
        "SELECT w.steamid AS wsid, w.asset_id AS waid, s.steamid AS ssid, s.asset_id AS said FROM holding_assets w "
        "JOIN holding_assets s ON s.asset_id=w.storage_retired_by AND COALESCE(s.origin, '') != 'workbook' "
        "WHERE w.origin='workbook' AND w.cost IS NOT NULL AND (s.cost IS NULL OR s.cost_source='estimate')").fetchall()
    batch = copy_costs.new_batch('workbook_link') if moves else None
    for m in moves:
        out['costs_moved'] += copy_costs.carry(conn, (m['wsid'], m['waid']), (m['ssid'], m['said']), batch,
                                               'its 5 Aug workbook copy\'s cost', now)
    return out


def _keep_redeemed(conn, c, t, now):
    """Keep a Copy whose asset id is a Redemption on its account, recorded as
    an answered 'not in your Workbook' change (Keep), so Changes history shows
    it and Undo puts it back to waiting."""
    conn.execute("UPDATE holding_assets SET review='kept' WHERE steamid=? AND asset_id=?", (c['steamid'], c['asset_id']))
    conn.execute("INSERT OR IGNORE INTO inventory_changes (steamid, asset_id, holding_id, name, change, noticed_at, "
                 "cls, status, decision, decided_at, evidence) VALUES (?,?,?,?,'unregistered',?,'unregistered','done',"
                 "'keep',?,?)",
                 (c['steamid'], c['asset_id'], c['holding_id'], c['name'], now, now,
                  json.dumps({'source': 'token_redemption', 'tokens': abs(t['tokens']) - (t['refunded_tokens'] or 0),
                              'at': t['transaction_date'], 'tournament': t['tournament']})))


def recount(conn, steamid, now=None):
    """quantity = held copies: in the inventory, or in a Storage Unit (and, in
    Phase 7c, not a copy the workbook does not cover: see reconcile()); then
    the cost, buy_price, the average of those copies' (copy_costs.rollup)."""
    held = ('(SELECT COUNT(*) FROM holding_assets a '
            'WHERE a.holding_id=holdings.id AND ' + HELD + ')')
    conn.execute(f'UPDATE holdings SET quantity={held}, updated_at=? WHERE steamid=? AND quantity!={held}',
                 (int(now or clock.now()), steamid))
    from portfolio import copy_costs          # platform step 1: the cost is the counted Copies' average
    copy_costs.rollup(conn, steamid, now=now)


def sync_account(steamid):
    """Read one signed-in account's inventory into draft holdings."""
    if steamid not in accounts.active_steamids():
        return {'steamid': steamid, 'ok': False, 'reason': 'not_signed_in',
                'message': 'That account is not signed in here.'}
    r = inventory.steam_inventory(steamid)
    if r.get('error'):
        accounts.mark_scan(steamid, r['reason'], r.get('message'))
        return {'steamid': steamid, 'ok': False, 'reason': r['reason'], 'message': r.get('message')}
    incomplete = bool(r.get('incomplete'))
    prot = r.get('protected') or {}
    counts = apply_inventory(steamid, r['items'], complete=not incomplete, protected_read=bool(prot.get('read')))
    _remember_read(steamid, r, prot, counts)
    accounts.mark_scan(steamid, 'incomplete' if incomplete else 'ok',
                       r.get('message') if incomplete else None, r['count'])
    from portfolio import confirmations
    hist = confirmations.after_inventory(steamid, counts)
    return {'steamid': steamid, 'ok': True, 'incomplete': incomplete, 'count': r['count'],
            'message': r.get('message'), 'history_read': hist, **counts}


def _remember_read(steamid, r, prot, counts):
    """2 Nov 2026: what the latest read saw, kept per account, so a part
    Steam would not show (the trade-protected items) is said, not silent."""
    from core import redact
    db.set_setting(READ_KEY % steamid, json.dumps({
        'at': int(clock.now()), 'count': r.get('count'), 'incomplete': bool(r.get('incomplete')),
        'signed_in': bool(r.get('signed_in')), 'shared': bool(r.get('shared')),
        'protected_read': bool(prot.get('read')), 'protected': prot.get('count') or 0,
        'protected_reason': None if prot.get('read') else prot.get('reason'),
        'arrived': counts.get('assets_linked'), 'gone': counts.get('assets_gone')}))
    if not prot.get('read') and prot.get('reason') not in (None, 'not_signed_in'):
        redact.log('STEAM', f"inventory …{steamid[-4:]}: trade-protected items not read ({prot.get('reason')}); "
                            'copies last seen there are kept as they were')


def last_read(steamid):
    try:
        return json.loads(db.get_setting(READ_KEY % steamid) or 'null')
    except ValueError:
        return None


def sync_all():
    """Every signed-in account, oldest first. Once Steam asks for a wait,
    the later reads are held back by core/http.py without being sent."""
    out = []
    for sid in accounts.active_steamids():
        res = sync_account(sid)
        out.append(res)
    return out


def list_holdings(steamid=None, include_empty=False, ids=None, values=True):
    """ids: only these holdings (the item window wants one; building all ~700
    to pick it was most of its time, 25 Oct 2026). values=False: no 'value'
    (None) for a caller that prices them on its own marketplace
    (dashboard.view: Skinport's values were worked out and thrown away, 0.8 s
    of every Portfolio card on the live data, 26 Oct 2026)."""
    conn = db.connect()
    try:
        q = ('SELECT h.*, (SELECT GROUP_CONCAT(asset_id) FROM holding_assets a '
             'WHERE a.holding_id=h.id AND ' + HELD + ') AS asset_csv, '
             '(SELECT COUNT(*) FROM holding_assets a WHERE a.holding_id=h.id AND a.in_storage=1 AND ' + COUNTED + ') AS in_storage, '
             "(SELECT GROUP_CONCAT(a.bought_source || ':' || a.bought_at) FROM holding_assets a "
             'WHERE a.holding_id=h.id AND ' + HELD + ' AND a.bought_source IS NOT NULL) AS bought_csv, '
             "(SELECT GROUP_CONCAT(a.came_from || '|' || COALESCE(json_extract(a.came_from_detail, '$.detail'), '')) "
             'FROM holding_assets a WHERE a.holding_id=h.id AND ' + HELD + ' '
             'AND a.came_from IS NOT NULL) AS came_csv, '
             # v1.4: the copies' floats (Wear Rating, from the inventory read) and dates of purchase
             '(SELECT GROUP_CONCAT(a.float) FROM holding_assets a WHERE a.holding_id=h.id '
             'AND ' + HELD + ' AND a.float IS NOT NULL) AS float_csv, '
             # Phase 7: the copies' patterns (Pattern Template; a charm's pattern from the workbook)
             '(SELECT GROUP_CONCAT(a.paint_seed) FROM holding_assets a WHERE a.holding_id=h.id '
             'AND ' + HELD + ' AND a.paint_seed IS NOT NULL) AS seed_csv, '
             "(SELECT GROUP_CONCAT(COALESCE(a.bought_source, '') || '|' || COALESCE(a.bought_at, '') || '|' || "
             "COALESCE((SELECT MIN(mp.bought_ts) FROM market_purchases mp WHERE mp.steamid=a.steamid "
             "AND mp.asset_id=a.asset_id), '') || '|' || COALESCE(a.came_from, '') || '|' || a.first_seen_at) "
             'FROM holding_assets a WHERE a.holding_id=h.id AND ' + HELD + ') AS when_csv '
             'FROM holdings h')
        where, args = [], []
        if steamid:
            where.append('h.steamid=?')
            args.append(steamid)
        if not include_empty:
            where += ['h.quantity>0', ACTIVE]
        if ids is not None:
            ids = [int(i) for i in ids][:500]
            where.append('h.id IN (%s)' % ','.join('?' * len(ids)) if ids else '0')
            args += ids
        if where:
            q += ' WHERE ' + ' AND '.join(where)
        rows = conn.execute(q + ' ORDER BY h.steamid, h.quantity DESC, h.market_hash_name', args).fetchall()
    finally:
        conn.close()
    from portfolio import origins, pricing
    values = pricing.value_of([r['market_hash_name'] for r in rows]) if values else {}
    # the pictures phase: a holding no inventory read showed (the 5 Aug
    # workbook's) takes the picture remembered for its name
    pictures = icons.lookup([r['market_hash_name'] for r in rows if not r['icon']])
    from portfolio import tokens               # the Tokens phase: where token items came from
    by_tokens = tokens.labels()
    from portfolio import copy_costs           # platform step 3: what the counted copies cost, by where from
    conn = db.connect()
    try:
        costs = copy_costs.breakdown(conn, [r['id'] for r in rows])
    finally:
        conn.close()
    out = []
    for r in rows:
        d = dict(r)
        d['icon'] = icons.shown(d['icon'] or pictures.get(d['market_hash_name']))   # the copy kept here, if any
        d['value'] = values.get(d['market_hash_name'])
        csv = d.pop('asset_csv')
        d['asset_ids'] = sorted(csv.split(',')) if csv else []
        t = by_tokens.get((d['steamid'], d['market_hash_name']))
        d['tokens'] = ({'proven': len(t['proven_ids'] & set(d['asset_ids'])), 'redeemed_here': t['redeemed_here'],
                        'cost_each': t['cost_each'], 'tournament': t['tournament']} if t else None)
        d['cost_breakdown'] = costs.get(d['id'], [])
        d['bought'] = _bought(d.pop('bought_csv'))
        d['came_from'] = origins.tags(d.pop('came_csv'))           # v1.3.0: confirmed origins
        fl = d.pop('float_csv')
        d['floats'] = sorted(float(x) for x in fl.split(',')) if fl else []
        d['float'] = d['floats'][0] if (len(d['floats']) == 1 and d['quantity'] == 1) else None
        seeds = d.pop('seed_csv')
        d['patterns'] = sorted(int(x) for x in seeds.split(',')) if seeds else []
        d['purchased'] = _purchased(d.pop('when_csv'))
        d['marketable'], d['tradable'] = bool(d['marketable']), bool(d['tradable'])
        out.append(d)
    return out


def _purchased(text):
    """v1.4: the date of purchase, from the earliest copy that has one: a
    marketplace purchase (bought_at), else a Steam Market purchase, else, for
    a copy whose origin you confirmed, when it first showed up.
    -> {at, how, n (copies with a date)} or None."""
    from marketplaces import registry
    from portfolio import origins
    got = []
    for part in (text or '').split(','):
        bits = part.split('|')
        if len(bits) != 5:
            continue
        src, at, mp, came, seen = bits
        if at.isdigit():
            got.append((int(at), registry.title(src) if src else 'Marketplace'))
        elif mp.isdigit():
            got.append((int(mp), 'Steam Market'))
        elif came and seen.isdigit():
            got.append((int(seen), origins.label(came) + ' (arrived)'))
    if not got:
        return None
    at, how = min(got)
    return {'at': at, 'how': how, 'n': len(got)}


def _bought(text):
    """v1.2 step 6: where and when copies were bought on a marketplace
    (portfolio/venues.py): [{source, title, at}], one per marketplace and day."""
    from marketplaces import registry
    out = {}
    for part in (text or '').split(','):
        src, _, at = part.rpartition(':')
        if src and at.isdigit():
            out.setdefault((src, int(at) // 86400), {'source': src, 'title': registry.title(src), 'at': int(at)})
    return sorted(out.values(), key=lambda b: (b['at'], b['source']))


def assets_of(holding_id):
    conn = db.connect()
    try:
        return [dict(r) for r in conn.execute(
            'SELECT * FROM holding_assets WHERE holding_id=? ORDER BY asset_id', (holding_id,))]
    finally:
        conn.close()
