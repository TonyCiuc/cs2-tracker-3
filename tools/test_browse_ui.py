#!/usr/bin/env python3
"""Browse every CS2 item, in the page (.scratch/item-browser/spec.md; owner,
31 Oct 2026: "Similarly how csfloat has it, I want to have buttons ... about
all skins in cs2 existance. Every single page needs to display the picture of
the item, item name, when I click on it, gives me the full availability of
that item, in terms of float, normal, star track, souvenir etc.").

In a real browser (headless Chromium, the offline app of the phone check,
tools/check_mobile.py), Browse's answers stubbed (tools/test_browse.py checks
the server's):
  * the bar: every category, in order, over Market Search; one with nothing
    in it can't be picked; the real route answers (no list yet: ready false);
  * a category: its sub-row (All and its weapons), the sort, tiles in the
    search results' place (their Filters, sort, Check prices now hidden):
    each tile a picture, what it is, its name, rarity, StatTrak™/Souvenir
    tags and "from" a price (or Not listed); the search box searches
    within it; a weapon, a sort and Show more ask again; Back to search,
    or the chip again, brings the results back;
  * a tile: the Availability window, under the item window: its picture with
    the 3D icon, rarity, the float range on the five exteriors,
    collection and case, Doppler phases; exteriors x Normal / StatTrak™ /
    Souvenir, priced, "Not listed", "—" where none exists; a price opens that
    exact item's window over it; Escape closes the item window first;
  * a sticker (one version): its item window at once; nothing there yet: said,
    and the page fills in by itself once the list is read (1 Nov: it stayed
    "Being read" until a reload);
  * pictures inside their boxes, on the tiles and Market Search's cards (1 Nov:
    a square one, a sticker or an agent, covered the line over the name);
  * 390 px: the bar wraps, every category and Back to search in view (1 Nov:
    scrolled sideways it showed 4 of 15), the page not sideways; 12 tiles a
    page; 44 px targets; no text under 13 px; no script errors.

    python -X utf8 tools/test_browse_ui.py
"""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
sys.argv = sys.argv[:1]                       # check_mobile reads its own options from argv
import cdp  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


if not cdp.available():
    print('  skip: no chromium')
    sys.exit(0)

import check_mobile  # noqa: E402   (its made-up Portfolio and offline app)

BASE = check_mobile.start_server()
p = cdp.Page(1400, 900)

CATS = [{'id': c, 'label': lb, 'count': n} for c, lb, n in (
    ('rifles', 'Rifles', 489), ('pistols', 'Pistols', 436), ('smgs', 'SMGs', 304), ('heavy', 'Heavy', 216), ('knives', 'Knives', 428),
    ('gloves', 'Gloves', 94), ('zeus', 'Zeus x27', 7), ('agents', 'Agents', 63), ('containers', 'Containers', 488),
    ('stickers', 'Stickers', 10433), ('charms', 'Charms', 11437), ('patches', 'Patches', 112), ('graffiti', 'Graffiti', 0),
    ('music', 'Music kits', 96), ('collectibles', 'Collectibles', 77), ('collections', 'Collections', 110))]
RED = ['AK-47 | Redline (Minimal Wear)', 'AK-47 | Redline (Field-Tested)', 'StatTrak™ AK-47 | Redline (Field-Tested)',
       'Souvenir AK-47 | Redline (Field-Tested)', 'StatTrak™ AK-47 | Redline (Minimal Wear)']


def cls(n, typ='rifle'):
    return {'type': typ, 'wear': None, 'weapon': None, 'skin': None, 'star': n.startswith('★'),
            'stattrak': 'StatTrak™' in n, 'souvenir': n.startswith('Souvenir')}


def tile(key, weapon, skin, price, rarity='Classified', color='#d32ce6', st=True, sv=False, variants=10, phases=0, first=None, typ='rifle'):
    first = first or f'{key} (Field-Tested)'
    return {'key': key, 'name': key, 'weapon': weapon, 'skin': skin, 'star': key.startswith('Karambit'), 'rarity': rarity, 'color': color,
            'icon': None, 'first': first, 'variants': variants, 'cls': cls(first, typ), 'stattrak': st, 'souvenir': sv, 'phases': phases,
            'listed': 40, 'from': {'price': price, 'id': 'waxpeer', 'label': 'Waxpeer', 'fresh': True} if price is not None else None}


RIFLES = [tile('AK-47 | Redline', 'AK-47', 'Redline', 11.0, sv=True), tile('AWP | Asiimov', 'AWP', 'Asiimov', 80.0, 'Covert', '#eb4b4b'),
          tile('AWP | Safari Mesh', 'AWP', 'Safari Mesh', None, 'Consumer Grade', 'javascript:alert(1)', st=False)]
SUBS = [{'id': 'AWP', 'count': 2}, {'id': 'AK-47', 'count': 1}]
STICKERS = [tile('Sticker | Crown (Foil)', 'Sticker', 'Crown (Foil)', 900.0, 'Remarkable', '#8847ff', st=False, variants=1,
                 first='Sticker | Crown (Foil)', typ='sticker')]
ITEM = {'key': 'AK-47 | Redline', 'cat': 'rifles', 'sub': 'AK-47', 'name': 'AK-47 | Redline', 'weapon': 'AK-47', 'skin': 'Redline',
        'star': False, 'rarity': 'Classified', 'color': '#d32ce6', 'mn': 0.1, 'mx': 0.7, 'phases': [],
        'collections': ['The Phoenix Collection'], 'cases': ['Operation Phoenix Weapon Case'], 'tournament': None, 'icon': None,
        'wears': ['MW', 'FT'], 'cols': ['normal', 'stattrak', 'souvenir'], 'currency': 'GBP', 'markets': [],
        'cells': {RED[0]: {'wear': 'MW', 'st': False, 'sv': False, 'cls': cls(RED[0]), 'price': 25.0, 'id': 'skinport', 'label': 'Skinport', 'listed': 3},
                  RED[1]: {'wear': 'FT', 'st': False, 'sv': False, 'cls': cls(RED[1]), 'price': 11.0, 'id': 'waxpeer', 'label': 'Waxpeer', 'listed': 1046},
                  RED[3]: {'wear': 'FT', 'st': False, 'sv': True, 'cls': cls(RED[3]), 'price': None, 'id': None, 'label': None, 'listed': 0},
                  RED[2]: {'wear': 'FT', 'st': True, 'sv': False, 'cls': cls(RED[2]), 'price': 30.0, 'id': 'skinport', 'label': 'Skinport', 'listed': 2},
                  RED[4]: {'wear': 'MW', 'st': True, 'sv': False, 'cls': cls(RED[4]), 'price': 61.5, 'id': 'dmarket', 'label': 'DMarket', 'listed': 1}}}
DOPPLER = dict(ITEM, key='Karambit | Doppler', name='Karambit | Doppler', weapon='Karambit', skin='Doppler', star=True, rarity='Covert',
               color='#eb4b4b', mn=0, mx=0.08, phases=['Phase 1', 'Phase 2', 'Ruby'], collections=[], cases=[], wears=['FN', 'MW'],
               cols=['normal', 'stattrak'], cells={'★ Karambit | Doppler (Factory New)': {'wear': 'FN', 'st': False, 'sv': False,
               'cls': cls('★ Karambit | Doppler (Factory New)', 'knife'), 'price': 1450.0, 'label': 'DMarket', 'listed': 4}})


def settle(expr, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        v = p.eval(expr)
        if v:
            return v
        p.pump(0.2)
    return p.eval(expr)


def stub(ready=True):
    """Browse's answers from here; each question written down."""
    p.eval(f"""(() => {{ window.__br = {{cats: {json.dumps(CATS)}, rifles: {json.dumps(RIFLES)}, subs: {json.dumps(SUBS)},
        stickers: {json.dumps(STICKERS)}, item: {json.dumps(ITEM)}, doppler: {json.dumps(DOPPLER)}, ready: {json.dumps(ready)}}};
      window.__asked = [];
      if (!window.__hp) window.__hp = hpFetch;
      hpFetch = (path, o) => {{
        if (path.startsWith('/api/browse/item?')) {{
          const q = new URLSearchParams(path.split('?')[1]); window.__asked.push('item:' + q.get('key'));
          const d = q.get('key') === 'Karambit | Doppler' ? window.__br.doppler : window.__br.item;
          return new Promise(r => setTimeout(() => r({{ok: true, data: JSON.parse(JSON.stringify(d))}}), 150));
        }}
        if (path.startsWith('/api/browse')) {{
          const q = new URLSearchParams(path.split('?')[1] || ''); window.__asked.push(q.toString());
          const B = window.__br, cat = q.get('cat') || '', sub = q.get('sub') || '', words = (q.get('q') || '').toLowerCase();
          let items = !B.ready ? [] : cat === 'rifles' ? B.rifles : cat === 'stickers' ? B.stickers : [];
          items = items.filter(t => (!sub || t.weapon === sub) && (!words || t.name.toLowerCase().includes(words)));
          if (q.get('sort') === 'price_desc') items = items.slice().reverse();
          const off = +(q.get('offset') || 0), lim = +(q.get('limit') || 24);
          return Promise.resolve({{ok: true, data: {{ready: B.ready, cats: B.cats, subs: cat === 'rifles' ? B.subs : [],
            items: JSON.parse(JSON.stringify(items.slice(off, off + lim))), total: items.length, offset: off, more: off + lim < items.length,
            currency: 'GBP', sort: q.get('sort') || 'price_asc'}}}});
        }}
        return window.__hp(path, o);
      }};
      BR.loaded = false; }})()""")


def esc_key():
    for t in ('keyDown', 'keyUp'):
        p.send('Input.dispatchKeyEvent', {'type': t, 'key': 'Escape', 'code': 'Escape', 'windowsVirtualKeyCode': 27})
    p.pump(0.2)


BAR, GRID, BODY = "document.getElementById('brBar')", "document.getElementById('brGrid')", "document.getElementById('brBody')"
SHOWN = "(el => !!el && el.offsetParent !== null)"
try:
    p.goto(BASE + '/', 2)
    p.eval("localStorage.setItem('cs2t_keys_setup_seen', '1'); sessionStorage.setItem('cs2t_fr_closed', '1'); 1")
    p.goto(BASE + '/', 3)
    chk('the app opens', settle("typeof brPick === 'function' && document.readyState === 'complete' && !!document.getElementById('msGrid')"))
    real = p.eval("(async () => { const r = await hpFetch('/api/browse'); return r.ok && r.data.cats.length === 16 && r.data.ready === false; })()")
    chk('the real route answers: every category, no list yet here (ready false)', real)
    bad = p.eval("(async () => { const r = await fetch('/api/browse?sort=evil'); return r.status; })()")
    chk('... a sort it doesn\'t know: refused', bad == 400, bad)
    miss = p.eval("(async () => { const r = await fetch('/api/browse/item?key=Nothing'); return r.status; })()")
    chk('... an item it doesn\'t have: not found', miss == 404, miss)

    print('the bar')
    stub()
    p.eval("brLoad(); 1")
    chk('every category, in order, over Market Search', settle(f"{BAR}.querySelectorAll('.br-cat').length === 16")
        and p.eval(f"[...{BAR}.querySelectorAll('.br-cat')].map(b => b.textContent.trim())") == [c['label'] for c in CATS])
    chk('... one with nothing in it can\'t be picked', p.eval(f"[...{BAR}.querySelectorAll('.br-cat')].find(b => b.textContent.trim() === 'Graffiti').disabled"))
    chk('... above the search box', p.eval(f"{BAR}.getBoundingClientRect().bottom <= document.getElementById('msQ').getBoundingClientRect().top"))

    print('a category')
    p.eval(f"[...{BAR}.querySelectorAll('.br-cat')].find(b => b.textContent.trim() === 'Rifles').click(); 1")
    chk('tiles in the results\' place', settle(f"{GRID}.querySelectorAll('.br-tile').length === 3") and p.eval(f"{SHOWN}({GRID})")
        and not p.eval(f"{SHOWN}(document.getElementById('msGrid'))"))
    chk('... the results\' own buttons hidden: Filters, sort, Check prices now', not any(p.eval(f"{SHOWN}(document.getElementById({i!r}))")
        for i in ('msFiltersBtn', 'msSort', 'msCheck')))
    chk('... Rifles pressed, Back to search offered', p.eval(f"{BAR}.querySelector('.br-cat.on').textContent.trim()") == 'Rifles'
        and p.eval(f"!!{BAR}.querySelector('.br-back')"))
    chk('... the search box searches Rifles', p.eval("document.getElementById('msQ').placeholder") == 'Search Rifles')
    subs = p.eval("[...document.querySelectorAll('#brSubs .k-chip')].map(b => b.textContent.trim())")
    chk('its sub-row: All and its weapons', subs == ['All', 'AWP', 'AK-47'], subs)
    tiles = p.eval(f"""[...{GRID}.querySelectorAll('.br-tile')].map(t => ({{w: t.querySelector('.ms-weapon').textContent.trim(),
      n: t.querySelector('.ms-skin').textContent.trim(), r: t.querySelector('.br-rar').textContent.trim(),
      tags: [...t.querySelectorAll('.ms-tag')].map(x => x.textContent), best: t.querySelector('.ms-best').textContent.replace(/\\s+/g, ' ').trim(),
      pic: !!t.querySelector('img.ipic'), rar: t.style.getPropertyValue('--rar')}}))""")
    chk('a tile: picture, what it is, name, rarity, tags, from a price', tiles[0] == {'w': 'AK-47', 'n': 'Redline', 'r': 'Classified',
        'tags': ['StatTrak™', 'Souvenir'], 'best': 'from £11.00 on Waxpeer', 'pic': True, 'rar': '#d32ce6'}, tiles[0])
    chk('... none listed: said', tiles[2]['best'] == 'Not listed', tiles[2])
    chk('... a colour that isn\'t a colour: the plain one', tiles[2]['rar'] == 'var(--r-consumer)', tiles[2]['rar'])
    p.eval("document.querySelector('#brSubs [data-sub=\"AWP\"]').click(); 1")
    chk('a weapon: asked for, its tiles', settle(f"{GRID}.querySelectorAll('.br-tile').length === 2") and 'sub=AWP' in p.eval("window.__asked.at(-1)"))
    p.eval("(() => { const s = document.querySelector('#brSubs .br-sort'); s.value = 'price_desc'; s.dispatchEvent(new Event('change')); })()")
    chk('a sort: asked for', settle("window.__asked.at(-1).includes('sort=price_desc')"))
    p.eval("document.querySelector('#brSubs .k-chip').click(); 1")
    settle(f"{GRID}.querySelectorAll('.br-tile').length === 3")
    p.eval("(() => { const q = document.getElementById('msQ'); q.value = 'asii'; q.dispatchEvent(new Event('input')); })()")
    chk('the search box: within Rifles', settle(f"{GRID}.querySelectorAll('.br-tile').length === 1") and 'q=asii' in p.eval("window.__asked.at(-1)")
        and 'cat=rifles' in p.eval("window.__asked.at(-1)"))
    p.eval("(() => { const q = document.getElementById('msQ'); q.value = ''; q.dispatchEvent(new Event('input')); })()")
    settle(f"{GRID}.querySelectorAll('.br-tile').length === 3")
    p.eval("window.__ps = window.__ps || brPageSize; brPageSize = () => 2; brRun(); 1")
    chk('Show more: the next page', settle(f"{GRID}.querySelectorAll('.br-tile').length === 2") and p.eval(f"{SHOWN}(document.getElementById('brMore'))"))
    p.eval("document.getElementById('brMore').click(); 1")
    chk('... added under', settle(f"{GRID}.querySelectorAll('.br-tile').length === 3") and not p.eval(f"{SHOWN}(document.getElementById('brMore'))")
        and 'offset=2' in p.eval("window.__asked.at(-1)"))
    chk('... counted', p.eval("document.getElementById('brCount').textContent") == '3 of 3 items')
    p.eval("brPageSize = window.__ps; 1")

    print('the Availability window')
    p.eval(f"[...{GRID}.querySelectorAll('.br-open')].find(b => b.getAttribute('aria-label') === 'Open AK-47 | Redline').click(); 1")
    chk('a tile opens it, asking for that item', settle("document.getElementById('brDialog').classList.contains('show')")
        and settle("window.__asked.includes('item:AK-47 | Redline')"))
    settle(f"!!{BODY}.querySelector('.br-table')")
    txt = p.eval(f"{BODY}.innerText.replace(/\\s+/g, ' ')")
    chk('its name in the title', p.eval("document.getElementById('brTitle').textContent") == 'AK-47 | Redline')
    chk('rarity, collection, case', 'Classified' in txt and 'Collection The Phoenix Collection' in txt and 'Case Operation Phoenix Weapon Case' in txt, txt[:300])
    chk('the float range, and the exteriors it covers', 'Float 0.10 to 0.70: MW, FT, WW, BS' in txt, txt[:400])
    rng = p.eval(f"(() => {{ const r = {BODY}.querySelector('.br-range'), f = {BODY}.querySelector('.br-float').getBoundingClientRect(), b = r.getBoundingClientRect();"
                 " return [Math.round((b.left - f.left) / f.width * 100), Math.round((b.right - f.left) / f.width * 100)]; })()")
    chk('... drawn from 0.10 to 0.70 of the bar', rng == [10, 70], rng)
    chk('... over the five exteriors\' bands', p.eval(f"[...{BODY}.querySelectorAll('.br-band')].map(b => getComputedStyle(b, '::after').content)")
        == ['"FN"', '"MW"', '"FT"', '"WW"', '"BS"'], p.eval(f"[...{BODY}.querySelectorAll('.br-band')].map(b => getComputedStyle(b, '::after').content)"))
    chk('its picture, with the 3D icon', p.eval(f"!!{BODY}.querySelector('.br-big img.ipic')")
        and p.eval(f"[...{BODY}.querySelectorAll('.br-big .ins-ic')].map(b => b.getAttribute('aria-label'))") == ['Inspect in 3D'])
    head = p.eval(f"[...{BODY}.querySelectorAll('.br-table thead th')].map(t => t.textContent.trim())")
    chk('the table: Normal, StatTrak™, Souvenir', head == ['Exterior', 'Normal', 'StatTrak™', 'Souvenir'], head)
    rows = p.eval(f"[...{BODY}.querySelectorAll('.br-table tbody tr')].map(r => [...r.children].map(c => c.innerText.replace(/\\s+/g, ' ').trim()))")
    chk('... each exterior: priced, where, listed; Not listed; — where none exists', rows == [
        ['MW', '£25.00 Skinport · 3 listed', '£61.50 DMarket · 1 listed', '—'],
        ['FT', '£11.00 Waxpeer · 1k listed', '£30.00 Skinport · 2 listed', 'Not listed open it']], rows)
    p.eval(f"[...{BODY}.querySelectorAll('.br-cell')].find(b => b.dataset.n === {RED[2]!r}).click(); 1")
    chk('a price opens that exact item\'s window', settle("document.getElementById('itemModal').classList.contains('open')")
        and p.eval("document.getElementById('imTitle').textContent") == 'StatTrak™ AK-47 | Redline'
        and p.eval("(document.querySelector('#imWearTabs .wear-tab.active') || {}).textContent") == 'FT',
        (p.eval("document.getElementById('imTitle').textContent"), p.eval("(document.querySelector('#imWearTabs .wear-tab.active') || {}).textContent")))
    chk('... over the Availability window', p.eval(
        "(() => { const b = document.querySelector('#itemModal .modal').getBoundingClientRect();"
        " return !!document.elementFromPoint(b.left + b.width / 2, b.top + 30).closest('#itemModal'); })()"))
    esc_key()
    chk('Escape: the item window first, the Availability window stays', settle("!document.getElementById('itemModal').classList.contains('open')")
        and p.eval("document.getElementById('brDialog').classList.contains('show')"))
    esc_key()
    chk('... then the Availability window', settle("document.getElementById('brDialog').hidden"))
    p.eval("brItem('Karambit | Doppler'); 1")
    settle(f"!!{BODY}.querySelector('.br-table')")
    txt = p.eval(f"{BODY}.innerText.replace(/\\s+/g, ' ')")
    chk('a Doppler: its phases, ★ in its title and Normal column', 'Phases Phase 1, Phase 2, Ruby' in txt
        and p.eval("document.getElementById('brTitle').textContent") == '★ Karambit | Doppler'
        and p.eval(f"[...{BODY}.querySelectorAll('.br-table thead th')].map(t => t.textContent.trim())") == ['Exterior', '★ Normal', 'StatTrak™'], txt[:300])
    chk('... a version the list has but no price for here: —', p.eval(f"{BODY}.querySelectorAll('.br-no').length") == 3)
    p.eval("brClose(); 1")

    print('a sticker, one version')
    p.eval(f"[...{BAR}.querySelectorAll('.br-cat')].find(b => b.textContent.trim() === 'Stickers').click(); 1")
    settle(f"{GRID}.querySelectorAll('.br-tile').length === 1 && {GRID}.textContent.includes('Crown')")
    chk('no sub-row of one', p.eval("document.querySelectorAll('#brSubs .k-chip').length") == 0)
    p.eval(f"{GRID}.querySelector('.br-open').click(); 1")
    chk('its item window at once', settle("document.getElementById('itemModal').classList.contains('open')")
        and p.eval("document.getElementById('imTitle').textContent") == 'Sticker | Crown (Foil)'
        and not p.eval("document.getElementById('brDialog').classList.contains('show')"))
    p.eval("closeItemModal(); 1")
    p.eval(f"{BAR}.querySelector('.br-back').click(); 1")
    chk('Back to search: the results again, Browse gone', settle(f"{SHOWN}(document.getElementById('msGrid'))") and not p.eval(f"{SHOWN}({GRID})")
        and p.eval(f"{SHOWN}(document.getElementById('msSort'))") and p.eval("document.getElementById('msQ').placeholder") == 'Search every marketplace')

    print('nothing there yet')
    stub(ready=False)
    p.eval("BR_WAIT_MS = 400; brPick('rifles'); 1")
    chk('said: read once after an update, within the hour', settle(f"{GRID}.textContent.includes('within the hour')"), p.eval(f"{GRID}.textContent"))
    p.eval("window.__br.ready = true; 1")
    chk('... the list read meanwhile: the page fills in by itself, no reload', settle(f"{GRID}.querySelectorAll('.br-tile').length === 3", 10))
    p.eval("brPick('rifles'); 1")
    chk('the chip again: Browse left', settle(f"!{SHOWN}({GRID})"))
    stub(ready=False)
    p.eval("brLoad(); 1")
    settle("BR.loaded && !BR.ready")
    p.eval("window.__br.ready = true; 1")
    chk('the bar alone, the list read meanwhile: asked again until it is', settle("BR.ready === true", 10))
    n = p.eval("window.__asked.length")
    p.pump(1.5)
    chk('... then no more asking', p.eval("window.__asked.length") == n, p.eval("window.__asked.length") - n)
    p.eval("BR_WAIT_MS = 60000; 1")

    print('pictures inside their boxes')
    SQUARE = "'data:image/svg+xml,' + encodeURIComponent('<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"144\" height=\"144\"/>')"
    OVER = (f"""(async sel => {{ const box = [...document.querySelectorAll(sel)].find(b => b.offsetParent); if (!box) return null;
        box.innerHTML = '<img class="ipic ms-img" alt="">'; const i = box.firstChild;
        await new Promise(r => {{ i.onload = r; i.onerror = r; i.src = {SQUARE}; }});
        return Math.round(i.getBoundingClientRect().bottom - box.getBoundingClientRect().bottom); }})""")
    settle("!MS.busy && [...document.querySelectorAll('#msGrid .ms-pic')].some(b => b.offsetParent)", 30)
    card = p.eval(OVER + "('#msGrid .ms-pic')")
    stub()
    p.eval("BR.loaded = false; brLoad().then(() => brPick('rifles')); 1")
    settle(f"{GRID}.querySelectorAll('.br-tile').length === 3")
    tile_ = p.eval(OVER + "('#brGrid .br-pic')")
    chk('a square picture stays in its box: a Market Search card, a tile', card is not None and card <= 0 and tile_ is not None and tile_ <= 0, [card, tile_])
    p.eval("brPick('rifles'); 1")

    print('390 px')
    stub()
    p.size(390, 844, mobile=True)
    p.pump(0.5)
    p.eval("BR.loaded = false; brLoad().then(() => brPick('rifles')); 1")
    settle(f"{GRID}.querySelectorAll('.br-tile').length === 3")
    chk('nothing sideways', p.eval("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
    chk('the bar wraps: every category and Back to search in view', p.eval(f"{BAR}.scrollWidth <= {BAR}.clientWidth + 1")
        and p.eval(f"[...{BAR}.querySelectorAll('button')].every(b => {{ const r = b.getBoundingClientRect(); return r.left >= 0 && r.right <= document.documentElement.clientWidth; }})")
        and p.eval(f"!!{BAR}.querySelector('.br-back')"))
    chk('12 tiles a page (two a row, six rows)', p.eval("brPageSize()") == 12, p.eval("brPageSize()"))
    chk('two tiles a row', p.eval(f"getComputedStyle({GRID}).gridTemplateColumns.split(' ').length") == 2)
    hs = p.eval("[...document.querySelectorAll('#brBar button, #brSubs button, #brSubs select, #brGrid .br-open')].filter(e => e.offsetParent)"
                ".map(e => Math.round(e.getBoundingClientRect().height))")
    chk('44 px targets', hs and min(hs) >= 44, sorted(hs)[:4])
    p.eval(f"{GRID}.querySelector('.br-open').click(); 1")
    settle(f"!!{BODY}.querySelector('.br-table')")
    chk('the window: nothing sideways', p.eval("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
        and p.eval("document.querySelector('#brDialog .br-box').getBoundingClientRect().right <= document.documentElement.clientWidth + 1"))
    lab = p.eval(f"[...{BODY}.querySelectorAll('.br-band')].map(b => getComputedStyle(b, '::after').content)")
    chk('... the bar\'s narrow bands (FN, MW, WW) unlabelled: the line under it names them', lab == ['none', 'none', '"FT"', 'none', '"BS"'], lab)
    chk('... the prices\' second line whole', p.eval(f"[...{BODY}.querySelectorAll('.br-cell span')].every(x => x.scrollWidth <= x.clientWidth + 1)"))
    hs = p.eval("[...document.querySelectorAll('#brDialog button')].filter(e => e.offsetParent).map(e => Math.round(e.getBoundingClientRect().height))")
    chk('... 44 px targets (Close aside, as every window\'s)', hs and min(h for h in hs[1:]) >= 44, hs)
    small = p.eval("[...document.querySelectorAll('#hmSearch *, #brDialog *')].filter(e => e.offsetParent && [...e.childNodes].some(t => t.nodeType === 3 && t.textContent.trim())"
                   " && parseFloat(getComputedStyle(e).fontSize) < 13).map(e => e.tagName + '.' + e.className)")
    chk('no text under 13 px', not small, small[:4])
    p.eval("brClose(); 1")
    chk('no script errors', not [e for e in p.events if e[0] == 'exception'], [e for e in p.events if e[0] == 'exception'][:2])
finally:
    p.close()

print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
