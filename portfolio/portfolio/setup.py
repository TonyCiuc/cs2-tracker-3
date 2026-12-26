"""portfolio/setup.py -- getting started (platform step 5, owner, 20 Oct 2026).

What Settings walks you through, worked out from what is stored, never from a
"wizard finished" flag, so a new account added later gets the steps it still
needs:

  1. account       sign in with Steam (QR); until then Home, Portfolio,
                   Changes and Tokens show one Connect card and no figures;
  2. marketplaces  save a marketplace key (can be skipped: prices need none);
  3. primary       your primary marketplace, which values everything;
  4. storage       after an account's first inventory read: read its Storage
                   Units (per account; can be skipped).

Local only: nothing here contacts Steam or a marketplace.
"""
import json

from core import db

SKIP_KEY = 'setup.skipped'          # JSON {"marketplaces": 1, "storage": [steamid, ...]}
BANNER_KEY = 'setup.banner_hidden'  # UI redesign 2, step 4: Home's "N optional steps left" hidden, app-wide


def _skipped():
    try:
        v = json.loads(db.get_setting(SKIP_KEY) or '{}')
    except ValueError:
        v = {}
    return v if isinstance(v, dict) else {}


def view():
    from marketplaces import keys, markets, registry
    from steam import accounts, storage_read
    accs = accounts.list_accounts()
    skipped = _skipped()
    saved = [mid for mid in registry.load_all() if keys.get(mid)]
    conn = db.connect()
    try:
        stored = {r['steamid'] for r in conn.execute(
            "SELECT DISTINCT steamid FROM storage_reads WHERE status='applied' "
            'UNION SELECT DISTINCT steamid FROM storage_units')}
    finally:
        conn.close()
    clients = storage_read.overview()['accounts']
    storage = [{'steamid': a['steamid'], 'name': a['account_name'] or a['steamid'],
                'signed_in': bool((clients.get(a['steamid']) or {}).get('client'))}
               for a in accs if a['last_scan_at'] and a['last_scan_status'] in ('ok', 'incomplete')
               and a['steamid'] not in stored and a['steamid'] not in (skipped.get('storage') or [])]
    steps = {
        'account': {'done': bool(accs), 'count': len(accs)},
        'marketplaces': {'done': bool(saved) or bool(skipped.get('marketplaces')), 'saved': saved,
                         'skipped': bool(skipped.get('marketplaces')) and not saved},
        'primary': {'done': db.get_setting(markets.PRIMARY_KEY) is not None, 'primary': markets.primary(),
                    'title': (registry.get(markets.primary()) or {}).get('title') or markets.primary()},
        'storage': {'done': not storage, 'offer': storage},
    }
    return {'connected': bool(accs), 'steps': steps, 'done': all(s['done'] for s in steps.values()),
            'banner_hidden': bool(db.get_setting(BANNER_KEY))}


def hide_banner(hidden=True):
    """-> view(). Home's "Finish setting up" banner, hidden (or shown again)
    for the whole app; Settings -> Getting started keeps listing the steps."""
    db.set_setting(BANNER_KEY, '1' if hidden else '')
    return view()


def skip(step, steamid=None):
    """-> view(). Skipping marketplaces, or one account's Storage Units read."""
    s = _skipped()
    if step == 'marketplaces':
        s['marketplaces'] = 1
    elif step == 'storage' and steamid:
        s['storage'] = sorted(set(s.get('storage') or []) | {str(steamid)})
    else:
        raise ValueError('Only the marketplaces step or one account\'s Storage Units can be skipped.')
    db.set_setting(SKIP_KEY, json.dumps(s, sort_keys=True))
    return view()
