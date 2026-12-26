#!/usr/bin/env python3
"""Float deals (1 Nov 2026, owner: "display the float anywhere possible when
the price is reasonable or low for that float specifically, basd on the float
and wear etc."; he chose "Listings only", at least 10% under, for what he
opens, holds or watches). marketplaces/float_deals.py, on a throwaway
Portfolio, no network:
  * a listing at least 10% under the median of the 6 listings with the
    nearest floats (same item, same Doppler phase, at most 0.06 away, 4 or
    more of them) is a deal; 9% isn't; too few near it, or only far ones,
    or another phase's: not judged;
  * kept per item, the biggest first, at most 5, "none" kept too (checked);
    older than 2 days: gone;
  * what is checked by itself: what you watch, then what you hold, each with
    an exterior; one item every 10 minutes, going round them; only the
    ticked marketplaces asked; prices in GBP;
  * Floats (the server's float search) marks its listings and keeps them;
    Market Search's cards carry the biggest deal kept; /api/float_deals.

    python -X utf8 tools/test_float_deals.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='floatdeals-')
atexit.register(shutil.rmtree, TMP, True)


def _no_net(req, *a, **k):
    raise OSError('network blocked in test_float_deals')


os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets')})
sys.path.insert(0, os.path.join(ROOT, 'app'))
sys.path.insert(0, os.path.join(ROOT, 'portfolio'))
import server  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


if server.pf_bridge.load() is None:
    sys.exit(f'FAIL: the Portfolio did not load: {server.pf_bridge.error()}')
urllib.request.urlopen = _no_net
from core import clock, db, fx  # noqa: E402
from marketplaces import float_deals as fd, floats, markets  # noqa: E402
from portfolio import pricing  # noqa: E402
import app as pfapp  # noqa: E402

NOW = [1793500000]
clock.now = lambda: NOW[0]


def row(f, gbp, market='csfloat', phase=None):
    return {'market': market, 'label': {'csfloat': 'CSFloat', 'dmarket': 'DMarket', 'waxpeer': 'Waxpeer'}[market],
            'float': f, 'gbp': gbp, 'price': gbp, 'seed': 7, 'phase': phase, 'url': f'https://x/{f}', 'inspect': None}


print('what is a deal')
rows = [row(0.200, 15.0), row(0.201, 20.0), row(0.203, 21.0), row(0.205, 19.0), row(0.198, 20.5), row(0.21, 20.0, 'dmarket'),
        row(0.199, 18.3, 'waxpeer')]
fd.mark(rows)
d = rows[0].get('deal')
chk('25% under the listings at the nearest floats: a deal', d and d['pct'] == 25 and d['usual'] == 20.0 and d['near'] == 6, d)
chk('... 8.5% under: not', 'deal' not in rows[6], rows[6].get('deal'))
chk('... the others: not', not any(r.get('deal') for r in rows[1:]))
lone = [row(0.30, 5.0), row(0.301, 20.0), row(0.302, 20.0), row(0.303, 20.0)]
chk('three near it: too few to say', not fd.mark(lone)[0].get('deal'))
far = [row(0.10, 5.0), row(0.17, 20.0), row(0.18, 20.0), row(0.19, 20.0), row(0.2, 20.0)]
chk('only floats more than 0.06 away: not judged', not fd.mark(far)[0].get('deal'))
ph = [row(0.01, 100.0, phase='Phase 2')] + [row(0.011 + k / 1000, 400.0, phase='Ruby') for k in range(6)]
chk('another phase is not "similar"', not fd.mark(ph)[0].get('deal'))
chk('no float or no price: skipped, no error', fd.mark([{'float': None, 'gbp': 3}, {'float': 0.2, 'gbp': None}]) is not None)

print('kept per item')
NAME = 'AK-47 | Redline (Field-Tested)'
k = fd.remember(NAME, rows)
chk('the deal kept: where, its float, price, how much under', k['at'] == NOW[0] and k['deals'] == [{
    'market': 'csfloat', 'label': 'CSFloat', 'float': 0.2, 'gbp': 15.0, 'seed': 7, 'phase': None, 'url': 'https://x/0.2',
    'inspect': None, 'pct': 25, 'usual': 20.0}], k)
many = [row(0.2 + k / 1000, 20.0) for k in range(8)] + [row(0.2 + k / 1000, 10.0 + k) for k in range(8, 15)]
fd.remember('M4A4 | Howl (Field-Tested)', fd.mark(many))
got = fd.deals(['M4A4 | Howl (Field-Tested)'])['M4A4 | Howl (Field-Tested)']['deals']
chk('the biggest first, at most 5', len(got) <= 5 and [g['pct'] for g in got] == sorted([g['pct'] for g in got], reverse=True), [g['pct'] for g in got])
fd.remember('AWP | Asiimov (Field-Tested)', fd.mark([row(0.3, 50.0)]))
chk('none found: kept as checked', fd.deals(['AWP | Asiimov (Field-Tested)'])['AWP | Asiimov (Field-Tested)']['deals'] == [])
NOW[0] += 2 * 86400 + 1
chk('two days on: gone', fd.deals([NAME]) == {})
NOW[0] -= 2 * 86400 + 1

print('checked by themselves')
pricing._held_names = lambda: {'Recoil Case', 'Glock-18 | Fade (Factory New)', 'AK-47 | Redline (Field-Tested)'}
pricing.watch('M4A4 | Howl (Field-Tested)')
pricing.watch('Sticker | Crown (Foil)')
chk('what you watch, then what you hold; only items with an exterior', fd.targets() == [
    'M4A4 | Howl (Field-Tested)', 'AK-47 | Redline (Field-Tested)', 'Glock-18 | Fade (Factory New)'], fd.targets())
asked = []


def fake_find(name, lo, hi, cap_s=floats.CAP_S, markets=None):
    asked.append((name, lo, hi, tuple(markets or ())))
    return {m: {'status': 'ok', 'label': m.title(), 'rows': [dict(row(0.2 + k / 1000, 10.0 if k == 0 else 20.0, 'csfloat'), price=10.0 if k == 0 else 20.0)
                                                           for k in range(7)] if m == 'csfloat' else []} for m in (markets or floats.MARKETS)}


floats.find = fake_find
fx.rate = lambda base, to='GBP': {'rate': 0.8} if base == 'USD' else None
markets.selected_ids = lambda: ['steam', 'skinport', 'csfloat', 'waxpeer']
r = fd.job()
chk('one item a run, the first', r['checked'] == 'M4A4 | Howl (Field-Tested)' and r['deals'] == 1, r)
chk('... only the ticked marketplaces with floats asked, every float', asked[-1] == ('M4A4 | Howl (Field-Tested)', 0, 1, ('csfloat', 'waxpeer')), asked[-1])
g = fd.deals(['M4A4 | Howl (Field-Tested)'])['M4A4 | Howl (Field-Tested)']['deals'][0]
chk('... in GBP ($10 at 0.80 = £8.00, the usual £16.00)', g['gbp'] == 8.0 and g['usual'] == 16.0 and g['pct'] == 50, g)
chk('the next run, the next item; then round again', [fd.job()['checked'] for _ in range(3)] == [
    'AK-47 | Redline (Field-Tested)', 'Glock-18 | Fade (Factory New)', 'M4A4 | Howl (Field-Tested)'])
chk('a job of its own, every 10 minutes', fd.EVERY_S == 600)

print('Floats, the cards, the route')
server.pf_bridge.floats = lambda name, lo, hi: {'found': {'csfloat': {'status': 'ok', 'label': 'CSFloat', 'scanned': 50, 'rows': [
    dict(row(0.2 + k / 1000, 0, 'csfloat'), price=10.0 if k == 0 else 20.0) for k in range(7)]}}, 'looks': {}}
server.pf_bridge.usd_to_gbp = lambda: 0.8
res = server.float_search('USP-S | Kill Confirmed (Field-Tested)', 0, 1)
chk('Floats marks its listings', res['status'] == 'ok' and res['listings'][0].get('deal', {}).get('pct') == 50, res['listings'][:1])
chk('... and keeps them for the item', fd.deals(['USP-S | Kill Confirmed (Field-Tested)'])['USP-S | Kill Confirmed (Field-Tested)']['deals'][0]['gbp'] == 8.0)
st, h, body = pfapp.dispatch('GET', '/api/float_deals?names=' + urllib.request.quote('USP-S | Kill Confirmed (Field-Tested)\x1fNothing'), b'', {})
j = json.loads(body)
chk('/api/float_deals: the kept ones asked for', st == 200 and list(j['data']) == ['USP-S | Kill Confirmed (Field-Tested)'], j)
chk("the cards' field: the biggest kept, by name", server.pf_bridge.float_deals(['USP-S | Kill Confirmed (Field-Tested)'])[
    'USP-S | Kill Confirmed (Field-Tested)']['deals'][0]['pct'] == 50)

print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
