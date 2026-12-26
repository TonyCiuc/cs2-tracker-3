#!/usr/bin/env python3
"""Market Search's Inspect (app/steam_listings.py, /api/inspect; 24 Oct 2026).

On a made-up Steam listing page in the shape Valve's 2026 market serves
(a valve-ssr-data script holding the page's queries), no network:
  * an item's name is sent to its listing group once, then the group is
    filtered to that exterior and Normal / StatTrak / Souvenir / knife;
  * only listings of that exact item, cheapest first (price + fee), at most 10;
  * float, pattern, Doppler phase, name tag, stickers with scrape, pictures;
  * the Inspect in Game link has its placeholders filled; a link that isn't
    a steam:// CS2 link, or keeps a placeholder, is dropped; a picture off
    Steam's servers is dropped;
  * Steam busy (429) or a changed page: a reason, never an error;
  * a second ask within 5 minutes sends nothing;
  * /api/inspect answers in GBP, and the page has the Inspect button.

    python -X utf8 tools/test_inspect.py
"""
import json
import os
import shutil
import sys
import tempfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _no_net(req, *a, **k):
    raise OSError('network blocked in test_inspect')


urllib.request.urlopen = _no_net
TMP = tempfile.mkdtemp(prefix='inspect-')
os.environ.update({'TRACK2P_DATA': os.path.join(TMP, 'portfolio'), 'CS2T_SECRETS_DIR': os.path.join(TMP, 'secrets'),
                   'CS2T_SPEED_DIR': TMP, 'TRACK2P_FAKE_STEAM': '1'})
sys.path.insert(0, os.path.join(ROOT, 'app'))
import steam_listings as sl  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


KNIFE = '★ Karambit | Doppler (Factory New)'
ST = '★ StatTrak™ Karambit | Doppler (Factory New)'
LINK = 'steam://run/730//+csgo_econ_action_preview%20%propid:6%'


def listing(lid, name, price, fee, props, link=LINK, pics=2, stickers=()):
    return {'listingid': lid, 'unPrice': price, 'unFee': fee, 'eCurrency': 2,
            'enhanced_appearances': [{'mime_type': 'image/avif', 'url':
                                      f'https://shared.akamai.steamstatic.com/market_listings/ea/730/{lid}/{j}_1.avif'}
                                     for j in range(pics)],
            'description': {'market_hash_name': name, 'icon_url': 'abc_DEF-1',
                            'actions': [{'link': link, 'name': 'Inspect in Game...'}]},
            'asset': {'id': '49059736176', 'asset_properties': props,
                      'asset_accessories': [{'description': {'market_hash_name': s, 'icon_url': 'stk1'},
                                             'parent_relationship_properties': [{'propertyid': 4, 'float_value': 0.5}]}
                                            for s in stickers]}}


def props(seed, fl, fin, cert, tag=None):
    p = [{'propertyid': 1, 'int_value': str(seed)}, {'propertyid': 2, 'float_value': fl},
         {'propertyid': 7, 'int_value': str(fin)}, {'propertyid': 6, 'string_value': cert}]
    return p + ([{'propertyid': 5, 'string_value': tag}] if tag else [])


ROWS = [listing('3', KNIFE, 125000, 18750, props(995, 0.043, 418, 'ADBD15')),
        listing('1', KNIFE, 107724, 16158, props(685, 0.0525, 420, '071788'), stickers=['Sticker | Crown (Foil)'],
                pics=4),
        listing('2', ST, 100000, 15000, props(1, 0.01, 421, 'FFFF')),                  # another item in the group
        listing('4', KNIFE, 130000, 19500, props(7, 0.06, 415, 'AA'), link='javascript:alert(1)'),
        listing('5', KNIFE, 140000, 21000, [{'propertyid': 2, 'float_value': 0.02}])]   # no certificate: no link
ROWS[0]['enhanced_appearances'].append({'url': 'https://evil.example.com/x.avif'})


def page(rows, total=8):
    q = {'queries': [{'queryKey': ['AOWarningCookie'], 'state': {'data': None}},
                     {'queryKey': ['market_item_search', {'appid': 730}],
                      'state': {'data': {'pages': [{'start': 0, 'total_count': total, 'listings': rows}]}}}]}
    ssr = {'route': '/market/listings/:appid/:name/:bucket?', 'renderContext': {'queryData': json.dumps(q)}}
    return f'<html><script type="application/json" id="valve-ssr-data" nonce="x">{json.dumps(ssr)}</script></html>'


asked = []
ANSWER = {'mode': 'ok'}


def get(url):
    asked.append(url)
    if ANSWER['mode'] == '429':
        return None, 429, None
    if '/730/G' not in url:
        return None, 302, 'https://steamcommunity.com/market/listings/730/G18FB03209F033003'
    if ANSWER['mode'] == 'changed':
        return '<html>new look</html>', 200, None
    return page(ROWS), 200, None


print('filters')
chk('a knife: its exterior and ★', sl.filters(KNIFE) == {'category_Exterior': 'WearCategory0', 'category_Quality': 'unusual'})
chk('★ StatTrak™', sl.filters(ST)['category_Quality'] == 'unusual_strange')
chk('StatTrak™ rifle, Minimal Wear', sl.filters('StatTrak™ AK-47 | Redline (Minimal Wear)')
    == {'category_Exterior': 'WearCategory1', 'category_Quality': 'strange'})
chk('Souvenir', sl.filters('Souvenir AWP | Safari Mesh (Battle-Scarred)')['category_Quality'] == 'tournament')
chk('a plain skin: Normal', sl.filters('AK-47 | Redline (Field-Tested)')['category_Quality'] == 'normal')
chk('an agent (no exterior): no filter', sl.filters('Sir Bloody Miami Darryl | The Professionals') == {})

print('listings')
r = sl.listings(KNIFE, get)
chk('ok, Steam\'s count of listings', r['status'] == 'ok' and r['total'] == 8, r.get('reason'))
chk('two requests: the name (to find its group), then the group filtered',
    len(asked) == 2 and asked[1].endswith('/G18FB03209F033003?category_Exterior=WearCategory0&category_Quality=unusual'),
    asked)
ids = [x['id'] for x in r['listings']]
chk('only this exact item (not the StatTrak™ one), cheapest first', ids == ['1', '3', '4', '5'], ids)
a = r['listings'][0]
chk('price is what a buyer pays (price + fee): £1,238.82', a['price'] == 1238.82 and a['currency'] == 'GBP', a['price'])
chk('float, pattern, Doppler phase', a['float'] == 0.0525 and a['seed'] == 685 and a['phase'] == 'Phase 3', a)
chk('stickers with their scrape', a['stickers'] and a['stickers'][0]['name'] == 'Sticker | Crown (Foil)'
    and a['stickers'][0]['scrape'] == 0.5 and a['stickers'][0]['icon'].startswith('https://community.akamai.steamstatic.com/'))
chk('Inspect in Game link filled in', a['inspect'] == 'steam://run/730//+csgo_econ_action_preview%20071788', a['inspect'])
chk('four pictures of this copy', len(a['pictures']) == 4)
b = r['listings'][1]
chk('a picture off Steam\'s servers is dropped', all('steamstatic.com' in u for u in b['pictures']) and len(b['pictures']) == 2,
    b['pictures'])
chk('a link that isn\'t steam://...730 is dropped', r['listings'][2]['inspect'] is None)
chk('a placeholder left unfilled: no link', r['listings'][3]['inspect'] is None)

print('kept, busy, changed')
n = len(asked)
r2 = sl.listings(KNIFE, get)
chk('asked again within 5 minutes: nothing sent', len(asked) == n and r2['status'] == 'ok')
sl._CACHE.clear()
sl.listings(KNIFE, get)
chk('later: one request (the group is remembered)', len(asked) == n + 1, asked[n:])
sl._CACHE.clear()
ANSWER['mode'] = '429'
r3 = sl.listings(KNIFE, get)
chk('Steam busy: a reason, not an error', r3['status'] == 'unavailable' and 'busy' in r3['reason'], r3)
ANSWER['mode'] = 'changed'
r4 = sl.listings(KNIFE, get)
chk('a page in a new shape: says so', r4['status'] == 'unavailable' and 'changed' in r4['reason'], r4)
ANSWER['mode'] = 'ok'
chk('an empty name', sl.listings('  ', get)['status'] == 'unavailable')
r5 = sl.listings(KNIFE, lambda url: (_ for _ in ()).throw(RuntimeError('boom')))
chk('anything else going wrong: a reason, never raises', r5['status'] == 'unavailable', r5)

print('/api/inspect')
sl._CACHE.clear()
import server  # noqa: E402
server._steam_listing_get = get
res = server.inspect_listings(KNIFE)
chk('answers in GBP', res['status'] == 'ok' and res['listings'][0]['gbp'] == 1238.82, res.get('reason'))
import subprocess  # noqa: E402
_run = subprocess.run
subprocess.run = lambda cmd, **k: type('P', (), {'stdout': b'Found.\n302 https://steamcommunity.com/market/listings/730/G1'})()
chk('through curl: a redirect comes back with where it points',
    server._listing_curl('https://x') == (None, 302, 'https://steamcommunity.com/market/listings/730/G1'))
subprocess.run = lambda cmd, **k: type('P', (), {'stdout': page(ROWS).encode() + b'\n200 '})()
t, st, loc = server._listing_curl('https://x')
chk('through curl: a page comes back whole', st == 200 and loc is None and sl._page(t) is not None)
subprocess.run = _run
html = open(os.path.join(ROOT, 'web', 'vendor', 'ui-new.html'), encoding='utf-8').read()
chk('Market Search cards have Inspect, opening the listings panel',
    'onclick="msInspect(${i})"' in html and "/api/inspect?name=" in html)

shutil.rmtree(TMP, ignore_errors=True)
print('\nINSPECT VERIFIED' if not fails else f'\n*** {len(fails)} FAILED ***')
sys.exit(1 if fails else 0)
