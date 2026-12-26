#!/usr/bin/env python3
"""Update prices on Best price (final audit, 2026-10-11).

The Portfolio opens on Best price, and its Update prices button sent
{source: 'best'}, which POST /api/prices/refresh refused ("Pick a marketplace
that has prices."), so the button never worked in the default view. Best
price values each holding at its own best ticked marketplace, so the button
now asks each ticked marketplace that has prices, as if each were picked:

  * only ticked marketplaces; a keyed one only with its key saved;
  * never Steam, nor a marketplace read one item at a time (CSFloat): both
    read by themselves, a few items at a time;
  * each answer is in the message, a refusal by name; ok only if all were;
  * anything else that is not a price source is still refused.

pricing.refresh is replaced by a recorder: nothing is sent.

    python -X utf8 tools/test_best_refresh.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='best-refresh-')
atexit.register(shutil.rmtree, TMP, True)   # /tmp is RAM on the Pi
os.environ.update({'TRACK2P_DATA': TMP, 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))

from core import db  # noqa: E402
from marketplaces import keys, markets  # noqa: E402
from portfolio import pricing  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


db.init()
import app as pfapp  # noqa: E402   (the Portfolio's router, with every route registered)

asked = []
REFUSE = set()


def fake_refresh(source='skinport'):
    asked.append(source)
    if source in REFUSE:
        return {'ok': False, 'requests': 1, 'stored': 0, 'message': f'{source} said no', 'errors': [{'code': 'x'}],
                'valued': 0, 'holdings': 3, 'value_total': 0, 'currency': 'GBP'}
    return {'ok': True, 'requests': 1, 'stored': 2, 'message': f'Valued 2 of 3 holdings from {source}.',
            'errors': [], 'valued': 2, 'holdings': 3, 'value_total': 5.0, 'currency': 'GBP'}


pricing.refresh = fake_refresh
HDR = {'Content-Type': 'application/json'}


def post(body):
    asked.clear()
    st, _, raw = pfapp.dispatch('POST', '/api/prices/refresh', json.dumps(body).encode(), HDR)
    return st, json.loads(raw)


print('Best price, Skinport and Waxpeer ticked, no keys')
markets.set_selected(['skinport', 'waxpeer'])
st, j = post({'source': 'best'})
chk('answered, not refused', st == 200 and j.get('ok'), (st, j.get('error')))
chk('asked Skinport and Waxpeer, never Steam', sorted(asked) == ['skinport', 'waxpeer'], asked)
msg = (j.get('data') or {}).get('message') or ''
chk('the message names both', 'Skinport' in msg and 'Waxpeer' in msg, msg)
chk('requests and stored are added up', ((j.get('data') or {}).get('requests'), (j.get('data') or {}).get('stored')) == (2, 4),
    j.get('data'))

print('Waxpeer unticked')
markets.set_selected(['skinport'])
st, j = post({'source': 'best'})
chk('only Skinport is asked', asked == ['skinport'], asked)

print('a keyed marketplace: DMarket with its key; CSFloat reads itself')
from marketplaces import ed25519  # noqa: E402
SEED = bytes(range(32))                # a made-up key pair, never sent anywhere
PUB = ed25519.public_key(SEED).hex()
keys.save('dmarket', {'public_key': PUB, 'secret_key': SEED.hex() + PUB})
markets.on_key_saved('dmarket')
keys.save('csfloat', {'api_key': 'c' * 32})
markets.on_key_saved('csfloat')
st, j = post({'source': 'best'})
chk('DMarket asked once its key is saved', 'dmarket' in asked, asked)
chk('CSFloat (one item at a time) is not asked', 'csfloat' not in asked, asked)

print('one marketplace refuses')
REFUSE.add('dmarket')
st, j = post({'source': 'best'})
d = j.get('data') or {}
chk('still answered, the others asked', st == 200 and 'skinport' in asked, (st, asked))
chk('ok is false', d.get('ok') is False, d.get('ok'))
chk('the refusal is in the message, by name', 'DMarket' in (d.get('message') or '') and 'dmarket said no' in (d.get('message') or ''),
    d.get('message'))

print('anything else is still refused')
st, j = post({'source': 'nope'})
chk('an unknown source is 400', st == 400 and 'Pick a marketplace' in (j.get('error') or ''), (st, j))
st, j = post({'source': 'skinport'})
chk('one marketplace still works as before', st == 200 and asked == ['skinport'], (st, asked))

print()
if fails:
    print(f'FAILED: {len(fails)}')
    sys.exit(1)
print('Best-price refresh: all checks passed')
