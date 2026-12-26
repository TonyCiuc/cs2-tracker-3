#!/usr/bin/env python3
"""Which marketplaces the app shows (portfolio/marketplaces/markets.py).

  * available = the app can fetch from it: Steam always, Skinport and Waxpeer
    with no key, CSFloat / DMarket / SteamApis (Buff163) only with a key;
  * selected = available minus what you unticked; Steam can't be unticked;
  * saving a key shows that marketplace again;
  * the shared fee table: your override, else the fee model / the API's fee;
  * the Portfolio's chart lines and source picker follow the selection.

    python -X utf8 tools/test_markets.py
"""
import atexit
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='markets-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ['TRACK2P_DATA'] = TMP
os.environ['CS2T_SECRETS_DIR'] = os.path.join(TMP, 'secrets')
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import db  # noqa: E402
from marketplaces import keys, markets  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()

print('with no keys')
avail = markets.available_ids()
chk('Steam, Skinport and Waxpeer are available', {'steam', 'skinport', 'waxpeer'} <= set(avail), avail)
chk('CSFloat, DMarket and SteamApis are not', not ({'csfloat', 'dmarket', 'steamapis'} & set(avail)), avail)
chk('everything available is selected by default', markets.selected_ids() == avail, markets.selected_ids())
chk('BitSkins, CS.Money and Buff are nowhere',
    not ({'bitskins', 'csmoney', 'buff'} & {m['id'] for m in markets.catalogue()}))

print('unticking')
markets.set_selected(['skinport'])
chk('Waxpeer hidden, Steam kept', markets.selected_ids() == ['steam', 'skinport'], markets.selected_ids())
markets.set_selected([])
chk('Steam can never be unticked', markets.selected_ids() == ['steam'], markets.selected_ids())
v = markets.view()
chk('the view still lists every available marketplace', {m['id'] for m in v['markets']} == set(avail))
chk('Steam is locked', next(m for m in v['markets'] if m['id'] == 'steam')['locked'] is True)

print('saving a key')
markets.set_selected(['skinport'])
keys.save('csfloat', {'api_key': 'a' * 32})
markets.on_key_saved('csfloat')        # what POST /api/marketplaces/key does after keys.save
chk('CSFloat becomes available', 'csfloat' in markets.available_ids())
chk('and is shown at once', 'csfloat' in markets.selected_ids(), markets.selected_ids())
chk('Waxpeer stays unticked', 'waxpeer' not in markets.selected_ids())
chk('a stored Buff163 line is hidden without a SteamApis key',
    markets.filter_sources(['steam', 'buff163_steamapis', 'skinport']) == ['steam', 'skinport'])

print('fees')
f = markets.fee('skinport')
chk('Skinport defaults to the fee model (8%)', f['pct'] == 8.0 and not f['overridden'], f)
markets.set_fee('skinport', 10)
chk('an override wins', markets.fee('skinport')['pct'] == 10.0)
markets.set_fee('skinport', None)
chk('clearing it goes back to the default', markets.fee('skinport')['pct'] == 8.0)
try:
    markets.set_fee('bitskins', 5)
    chk('an unknown marketplace is refused', False)
except ValueError:
    chk('an unknown marketplace is refused', True)
try:
    markets.set_fee('steam', 80)
    chk('a fee over 50% is refused', False)
except ValueError:
    chk('a fee over 50% is refused', True)
chk('Waxpeer has no figure until its API fee is read', markets.fee('waxpeer')['pct'] is None)

print('the Portfolio follows the selection')
from portfolio import dashboard  # noqa: E402
markets.set_selected(['steam', 'waxpeer', 'csfloat'])
shown = {s['id'] for s in dashboard._shown_sources()}
chk('Skinport is not offered when unticked', 'skinport' not in shown, shown)
d = dashboard.view(source='skinport')
chk('asking for an unticked source values by a ticked one', d['hero']['source'] != 'skinport', d['hero']['source'])

print('the removed marketplaces are gone from the code')
import re  # noqa: E402
GONE = re.compile(r"bitskins|csmoney|cs\.money|['\"]buff['\"]|\bbuff:|\btradeit\b", re.I)
hits = []
for top in ('app', 'portfolio', 'web'):
    for dirpath, _, files in os.walk(os.path.join(ROOT, top)):
        if 'fixtures' in dirpath or '__pycache__' in dirpath or 'node_modules' in dirpath:   # npm packages aren't ours
            continue
        for fn in files:
            if fn == 'waiting.json':      # 1 Nov 2026: the list of those that CAN'T be added, with why (checked below)
                continue
            if fn.endswith(('.py', '.js', '.html', '.css', '.json')):
                path = os.path.join(dirpath, fn)
                for i, line in enumerate(open(path, encoding='utf-8', errors='replace'), 1):
                    if GONE.search(line):
                        hits.append(f'{os.path.relpath(path, ROOT)}:{i}: {line.strip()[:80]}')
chk('no BitSkins / CS.Money / Buff / Tradeit left (Buff163 via SteamApis is a real line)', not hits, hits[:5])
from marketplaces import registry  # noqa: E402
cannot = {u['id'] for u in registry.unavailable()}
chk('... named only as marketplaces that can\'t be added, each with why',
    {'bitskins', 'csmoney', 'tradeit', 'buff163'} <= cannot and all(u['reason'] for u in registry.unavailable())
    and not (cannot & set(registry.load_all())) and not (cannot & {m['id'] for m in markets.catalogue()}), sorted(cannot))

print('\nMARKETS VERIFIED' if not fails else f'\n*** {len(fails)} FAILED ***')
sys.exit(1 if fails else 0)
