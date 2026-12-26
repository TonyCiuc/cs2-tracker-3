#!/usr/bin/env python3
"""Phase 7, step 0: work out what the 5 Aug workbook adds to the live Portfolio.

Reads (nothing is written anywhere but --out):
  * the 5 Aug workbook, with the Desktop app's own reader (investments.py);
  * the live Portfolio (GET /pf/api/portfolio, or a saved copy of that reply);
  * the Desktop item catalog (catalog.json), to check every name.

Rules (decided 2026-10-09, plan quirky-booping-avalanche.md):
  * a Charm name ending in a number ("Charm | Disco MAC 70415", "#25245") is
    that charm with that pattern, when what is left is a known charm or the
    number has 3+ digits or a '#' ("Charm | Lil' No. 2" stays as it is);
  * typos are fixed (NAME_FIXES, a missing ™ after StatTrak, " | " spacing) and
    every fix is listed on the item;
  * rows with the same name are one item; cost per copy is the Buy Price
    column, merged as sum(buy x copies) / copies over the rows that have one;
  * copies to add = workbook copies - live copies (both accounts), never < 0:
    where Steam counts more, Steam's count stays;
  * account: the one already holding the item; both or neither -> DEFAULT_SID;
  * every workbook cost replaces the live cost, on every account holding it.

    python3 -I tools/workbook_plan.py --live http://127.0.0.1:5000/pf/api/portfolio \
        --out workbook-5aug-plan.json
"""
import argparse
import collections
import csv
import hashlib
import io
import json
import os
import re
import sys
import time
import urllib.request

DESKTOP = os.path.expanduser('~/Desktop/cs2tracker')
DEFAULT_SID = '76561198191939073'          # reddead00700
WEAR_RE = re.compile(r'\s*\((Factory New|Minimal Wear|Field-Tested|Well-Worn|Battle-Scarred)\)\s*$')
PATTERN_RE = re.compile(r'^(Charm \| .+?)\s+(#?)(\d+)$')
NAME_FIXES = {
    # row 67: cut short; the same 2 copies at £0.11 as row 30 (Factory New)
    'Five-SeveN | Midnight Paintove': 'Five-SeveN | Midnight Paintover (Factory New)',
}
MARKET_NAMES = {
    # the market's own spelling (checked against the marketplaces' names, 9 Oct)
    'Charm | Pop Art': 'Charm | POP Art',
}
FAR = 10                                   # cost >= 10x or <= 1/10 of today's value is flagged


def load_live(src):
    if src.startswith('http'):
        with urllib.request.urlopen(src, timeout=60) as r:
            body = json.load(r)
    else:
        with open(src, encoding='utf-8') as f:
            body = json.load(f)
    return body['data']['holdings']


def catalog_names(path):
    with open(path, encoding='utf-8') as f:
        d = json.load(f)
    out = {k: {x['n'] for x in d[k]} for k in ('skins', 'stickers', 'charms', 'cases')}
    out['starred'] = {x['n'] for x in d['skins'] if x.get('c') in ('knife', 'gloves')}
    return out


def star(name, starred):
    """Knives' and gloves' market names start with ★ (before StatTrak™)."""
    if name.startswith('★') or base_name(name) not in starred:
        return name
    return '★ ' + name


def base_name(name):
    n = WEAR_RE.sub('', name)
    for p in ('StatTrak™ ', 'Souvenir ', '★ '):
        if n.startswith(p):
            n = n[len(p):]
    return n.replace('★ StatTrak™ ', '').strip()


def split_pattern(name, charms):
    m = PATTERN_RE.match(name)
    if m and (m.group(1) in charms or m.group(2) == '#' or len(m.group(3)) >= 3):
        return m.group(1), int(m.group(3))
    return name, None


def fix_name(name):
    n = NAME_FIXES.get(name, name)
    n = re.sub(r'\s*\|\s*', ' | ', n).strip()
    n = re.sub(r'^StatTrak(?!™)\s*', 'StatTrak™ ', n)
    return n


def build(args):
    sys.path.insert(0, args.reader_dir)
    import investments  # the Desktop app's stdlib .xlsx reader
    pf = investments.load_portfolio(args.workbook)
    cat = catalog_names(args.catalog)
    live = load_live(args.live)

    known = set().union(*(v for k, v in cat.items() if k != 'starred')) | {base_name(h['market_hash_name']) for h in live} \
        | {h['market_hash_name'] for h in live}
    by_name = collections.defaultdict(dict)        # name -> {steamid: holding}
    for h in live:
        by_name[h['market_hash_name']][h['steamid']] = h

    items = collections.OrderedDict()
    for h in pf['active'] + pf['for_sale']:
        raw = h.get('match_name') or h['name']
        name, pattern = split_pattern(fix_name(raw), cat['charms'] | known)
        name = star(MARKET_NAMES.get(name, name), cat['starred'])
        it = items.setdefault(name, {'name': name, 'rows': [], 'qty': 0, 'priced_qty': 0, 'paid': 0.0,
                                     'patterns': [], 'renamed': []})
        if fix_name(raw) != raw:
            it['renamed'].append(f"Workbook row {h.get('wb_row')} “{h['name']}” read as “{fix_name(raw)}”.")
        q = int(h['quantity'] or 0)
        it['rows'].append({'sheet': h['sheet'], 'row': h.get('wb_row'), 'workbook_name': h['name'], 'qty': q,
                           'buy': h.get('buy_price'), 'invested': h.get('total_invested'), 'pattern': pattern})
        it['qty'] += q
        if h.get('buy_price'):
            it['priced_qty'] += q
            it['paid'] += h['buy_price'] * q
        if pattern is not None:
            it['patterns'] += [pattern] * max(q, 1)

    out_items, cost_lines = [], []
    for name, it in items.items():
        held = by_name.get(name, {})
        live_qty = {sid: h['quantity'] or 0 for sid, h in held.items()}
        live_total = sum(live_qty.values())
        account = next(iter(held)) if len(held) == 1 else DEFAULT_SID
        add = max(0, it['qty'] - live_total)
        cost = round(it['paid'] / it['priced_qty'], 2) if it['priced_qty'] else None
        flags = list(it['renamed'])
        for r in it['rows']:
            if r['buy'] and r['qty'] and abs(r['buy'] * r['qty'] - (r['invested'] or 0)) >= 0.02:
                flags.append(f"Workbook row {r['row']} ({r['sheet']}): {r['qty']} × £{r['buy']:.2f} is not the "
                             f"£{(r['invested'] or 0):.2f} Total Invested. Buy Price used.")
            if not r['buy']:
                flags.append(f"Workbook row {r['row']} ({r['sheet']}) has no buy price: its copies are added, "
                             'the cost is left as it is.')
        if cost:
            for sid, h in held.items():
                v = (h.get('value') or {}).get('price')
                if v and v > 0 and (cost / v >= FAR or cost / v <= 1 / FAR):
                    flags.append(f'Cost £{cost:.2f} is far from today’s value £{v:.2f}.')
                    break
        accounts = sorted(set(held) | ({account} if add else set()))
        if cost is not None:
            for sid in accounts:
                cost_lines.append([name, sid, f'{cost:.2f}', 'GBP'])
        pats = it['patterns']
        out_items.append({
            'name': name, 'workbook_qty': it['qty'], 'live_qty': live_qty, 'live_total': live_total,
            'account': account, 'add': add, 'cost_each': cost,
            'current': {sid: {'buy_price': h.get('buy_price'), 'cost_state': h.get('cost_state'),
                              'holding_id': h['id']} for sid, h in held.items()},
            'patterns_added': pats[:add], 'patterns_not_placed': pats[add:],
            'rows': it['rows'], 'flags': flags,
            # not in the 1 Aug catalog nor held live: checked against marketplace prices in the trial
            'unverified_name': base_name(name) not in known and name not in known,
        })

    buf = io.StringIO()
    w = csv.writer(buf, lineterminator='\n')
    w.writerow(['Item', 'Account', 'Cost per copy', 'Currency'])
    w.writerows(cost_lines)
    with open(args.workbook, 'rb') as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    wb_names = set(items)
    summary = {
        'workbook_items': len(out_items),
        'workbook_copies': sum(i['workbook_qty'] for i in out_items),
        'live_holdings': len(live), 'live_copies': sum(h['quantity'] or 0 for h in live),
        'same_count': sum(1 for i in out_items if i['live_total'] and i['live_total'] == i['workbook_qty']),
        'workbook_more': sum(1 for i in out_items if i['live_total'] and i['add']),
        'live_more': sum(1 for i in out_items if i['live_total'] > i['workbook_qty']),
        'workbook_only': sum(1 for i in out_items if not i['live_total']),
        'live_only': sum(1 for h in live if h['market_hash_name'] not in wb_names),
        'copies_to_add': sum(i['add'] for i in out_items),
        'copies_to_add_by_account': dict(collections.Counter(
            {sid: sum(i['add'] for i in out_items if i['account'] == sid) for sid in {i['account'] for i in out_items}})),
        'new_holdings': sum(1 for i in out_items if i['add'] and i['account'] not in i['live_qty']),
        'cost_lines': len(cost_lines),
        'flagged_items': sum(1 for i in out_items if i['flags']),
        'unverified_names': sum(1 for i in out_items if i['unverified_name']),
    }
    return {'generated': int(time.time()), 'workbook': os.path.abspath(args.workbook), 'workbook_sha256': digest,
            'default_account': DEFAULT_SID, 'summary': summary, 'items': out_items, 'cost_csv': buf.getvalue()}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--workbook', default=os.path.join(DESKTOP, 'CS2 Intentory Book.xlsx'))
    ap.add_argument('--reader-dir', default=DESKTOP)
    ap.add_argument('--catalog', default=os.path.join(DESKTOP, 'catalog.json'))
    ap.add_argument('--live', default='http://127.0.0.1:5000/pf/api/portfolio')
    ap.add_argument('--out', required=True)
    args = ap.parse_args()
    plan = build(args)
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump(plan, f, ensure_ascii=False, indent=1)
    print(json.dumps(plan['summary'], indent=1))


if __name__ == '__main__':
    main()
