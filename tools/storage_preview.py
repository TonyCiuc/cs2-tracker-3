#!/usr/bin/env python3
"""Full build, Step 2: the dry-run Storage Units read for the preview
(checkpoint B). Nothing live is touched.

For every account with a Steam-client sign-in in --secrets (checkpoint A's
~/cs2tracker-ops/gc-probe/secrets), on a throwaway copy of --data (the live
copy from ~/cs2tracker-ops/copy.sh):
  1. the helper reads every Storage Unit (portfolio/gc/read_storage.js);
  2. every copy is named (steam/item_schema.py) and the main inventory is
     checked against Steam's web inventory (the self-test);
  3. the read is applied to the copy, the figures taken before and after,
     then undone, and the copy checked to be exactly as before;
  4. the reply is saved scrubbed (fake asset ids, steamids and unit names)
     as a test fixture, and the preview's figures as JSON.

    python3 -X utf8 tools/storage_preview.py --data ~/cs2tracker-ops/live-copy/portfolio \
        --secrets ~/cs2tracker-ops/gc-probe/secrets --out <dir>
"""
import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ATTR_CUSTOM_NAME = 111                 # a name tag (or a unit's own name): left out of the fixture

ap = argparse.ArgumentParser()
ap.add_argument('--data', required=True)
ap.add_argument('--secrets', required=True)
ap.add_argument('--out', required=True)
ap.add_argument('--raw', help='use saved raw replies (<out>/raw-<steamid>.json) instead of reading again')
args = ap.parse_args()

work = tempfile.mkdtemp(prefix='storprev-')
try:
    os.makedirs(os.path.join(work, 'data'))
    src = sqlite3.connect(f"file:{os.path.join(os.path.expanduser(args.data), 'portfolio.db')}?mode=ro", uri=True)
    dst = sqlite3.connect(os.path.join(work, 'data', 'portfolio.db'))
    src.backup(dst)
    src.close()
    dst.close()
    os.environ['TRACK2P_DATA'] = os.path.join(work, 'data')
    os.environ['CS2T_SECRETS_DIR'] = os.path.expanduser(args.secrets)
    sys.path.insert(0, os.path.join(ROOT, 'portfolio'))
    from core import db  # noqa: E402
    db.init()
    from portfolio import holdings, pricing, storage_apply  # noqa: E402
    from steam import auth, inventory, item_schema, storage_read  # noqa: E402

    out = os.path.expanduser(args.out)
    os.makedirs(out, exist_ok=True)
    table, err = item_schema.fetch(force=False)
    if err:
        print('name table:', err)

    def dump(conn):
        out = {}
        for t in ('holdings', 'holding_assets', 'inventory_changes'):
            cols = [r[1] for r in conn.execute(f'PRAGMA table_info({t})') if r[1] != 'updated_at']
            q = f"SELECT {', '.join(cols)} FROM {t}" + (" WHERE change != 'storage_read'" if t == 'inventory_changes' else '')
            out[t] = sorted(tuple(r) for r in conn.execute(q))
        return out

    def worth(steamid):
        rows = holdings.list_holdings(steamid)
        w = sum((r['value'] or {}).get('price', 0) * r['quantity'] for r in rows if r.get('value'))
        return {'copies': sum(r['quantity'] for r in rows), 'stored': sum(r['in_storage'] or 0 for r in rows),
                'worth': round(w, 2), 'currency': pricing.currency(),
                'unpriced': sum(r['quantity'] for r in rows if not r.get('value'))}

    names = {r['steamid']: r['account_name'] for r in db.connect().execute('SELECT steamid, account_name FROM accounts')}
    preview = {'accounts': [], 'table': item_schema.info()}
    for sid in sorted(auth.client_signed_in()):
        print(f'account ...{sid[-4:]}')
        raw_path = os.path.join(out, f'raw-{sid}.json')
        if args.raw and os.path.exists(raw_path):
            res = json.load(open(raw_path))
        else:
            res = storage_read.run_helper(sid, on_stage=lambda s: print('  stage', s))
            with open(raw_path, 'w') as f:
                json.dump(res, f)
            os.chmod(raw_path, 0o600)
        acc = {'steamid_tail': sid[-4:], 'name': names.get(sid) or ('...' + sid[-4:]), 'ok': res.get('ok'),
               'complete': res.get('complete'), 'code': res.get('code'), 'message': res.get('message')}
        if not res.get('ok'):
            print('  read failed:', res.get('code'), res.get('message'))
            preview['accounts'].append(acc)
            continue
        named = storage_apply.name_read(res)
        web = inventory.steam_inventory(sid)
        st = storage_apply.self_test(named['inventory'], web)
        print(f"  units {len(named['units'])}, stored {sum(len(u['copies']) for u in named['units'])}, "
              f"self-test {'ok' if st['ok'] else 'BLOCKED: ' + str(st['reason'])}")
        conn = db.connect()
        snap = dump(conn)
        conn.close()
        before = worth(sid)
        other = [s for s in names if s != sid]
        others_before = {s: worth(s) for s in other}
        conn = db.connect()
        with conn:
            rid = conn.execute("INSERT INTO storage_reads (steamid, at, status, detail_json) VALUES (?, 0, 'dry_run', '{}')",
                               (sid,)).lastrowid
        conn.close()
        rep = storage_apply.apply(sid, rid, named)
        after = worth(sid)
        others_after = {s: worth(s) for s in other}
        from portfolio import confirmations
        undone = confirmations.undo(rep['change_id'])
        conn = db.connect()
        snap2 = dump(conn)
        with conn:
            conn.execute('DELETE FROM storage_reads WHERE id=?', (rid,))
        conn.close()
        exact = snap == snap2
        print(f"  copies {before['copies']} -> {after['copies']}, worth {before['worth']} -> {after['worth']}; "
              f"undo {'exact' if exact else 'NOT EXACT'} ({undone})")
        floats = [c for u in named['units'] for c in u['copies'] if c['float'] is not None]
        acc.update({
            'units': [{'name': u['name'] or 'Storage Unit', 'item_count': u['item_count'], 'loaded': u['loaded'],
                       'error': u['error']} for u in named['units']],
            'self_test': {k: (v if not isinstance(v, list) else v[:40]) for k, v in st.items()},
            'self_test_counts': {k: len(v) for k, v in st.items() if isinstance(v, list)},
            'items': rep['items'], 'report': {k: v for k, v in rep.items() if k not in ('items', 'change_id')},
            'before': before, 'after': after, 'others_unchanged': others_before == others_after,
            'undo_exact': exact, 'unknown': named['unknown'],
            'unrecognised': [{'why': c['why'], 'def_index': c['def_index'], 'paint_index': c['paint_index']}
                             for u in named['units'] for c in u['copies'] if not c['name']][:60],
            'floats': sorted(({'name': c['name'], 'float': c['float'], 'paint_seed': c['paint_seed']} for c in floats),
                             key=lambda c: c['float'])[:400],
        })
        preview['accounts'].append(acc)

        # the scrubbed fixture: fake asset ids and unit names (and no name tags), no steamid
        def fake_id(a):
            base = item_schema.GC_ONLY_ID if int(a) >= item_schema.GC_ONLY_ID else 10_000_000_000
            return str(base + int(hashlib.sha256(f'{sid}:{a}'.encode()).hexdigest()[:8], 16))

        def bare(it, **kw):
            return {**it, 'id': fake_id(it['id']), 'custom_name': None, **kw,
                    'attribute': [x for x in it.get('attribute') or [] if x.get('def_index') != ATTR_CUSTOM_NAME]}
        scrub = {'inventory': [bare(it, casket_id=fake_id(it['casket_id']) if it.get('casket_id') else None)
                               for it in res['inventory']],
                 'units': [{**u, 'unit_id': fake_id(u['unit_id']), 'name': f'Unit {i + 1}',
                            'items': [bare(it, casket_id=fake_id(u['unit_id'])) for it in u['items']]}
                           for i, u in enumerate(res['units'])]}
        lines = [{'type': 'stage', 'stage': 'logon'}, {'type': 'account', 'steamid': '{steamid}'},
                 {'type': 'inventory', 'items': scrub['inventory']}]
        lines += [{'type': 'unit', 'unit_id': u['unit_id'], 'name': u['name'], 'item_count': u['item_count'],
                   'loaded': u['loaded'], 'items': u['items']} for u in scrub['units']]
        lines.append({'type': 'done', 'units': len(scrub['units'])})
        with open(os.path.join(out, f'fixture-{sid[-4:]}.jsonl'), 'w') as f:
            for x in lines:
                f.write(json.dumps(x) + '\n')
    with open(os.path.join(out, 'preview.json'), 'w') as f:
        json.dump(preview, f, indent=1)
    print('wrote', os.path.join(out, 'preview.json'))
finally:
    shutil.rmtree(work, True)
