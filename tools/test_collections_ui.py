#!/usr/bin/env python3
"""Collections, in the page (1 Nov 2026, owner: "I want for items to be
selected based on their collection, I want to have an option (with the full
pictures) to browse the collection i want to browse, and also for each single
item that in there, to have an option to display the full collection name
based on search. Also the item when i click on it"; all 110, grouped).

In a real browser (headless Chromium, the offline app of the phone check,
tools/check_mobile.py), the Pi's answers stubbed (tools/test_browse.py checks
the server's):
  * Browse's bar: Collections, last; its tiles: the rarest four items'
    pictures, the name, how many items (and knives or gloves), released, its
    case; the two groups and Newest / Name;
  * a collection: its name, date and case, its items by rarity (each a Browse
    tile with its picture and price, opening as any other), its case's knives
    and gloves after them; Every collection goes back;
  * Market Search's cards name each item's collection; words naming a
    collection offer it, a click away; the item window and Browse's window name
    it, a click away (the item window makes way);
  * 390 px: nothing sideways, 44 px targets, no text under 13 px; no script errors.

    python -X utf8 tools/test_collections_ui.py
"""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
sys.argv = sys.argv[:1]
import cdp  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


if not cdp.available():
    print('  skip: no chromium')
    sys.exit(0)

import check_mobile  # noqa: E402

BASE = check_mobile.start_server()
p = cdp.Page(1400, 900)
KW = 'The Kilowatt Collection'
CATS = [{'id': 'rifles', 'label': 'Rifles', 'count': 489}, {'id': 'stickers', 'label': 'Stickers', 'count': 10433},
        {'id': 'collections', 'label': 'Collections', 'count': 110}]


def tile(key, name, rarity, color, price=None, cat='rifles', first=None, star=False, collection=KW):
    w, _, sk = key.partition(' | ')
    return {'key': key, 'name': name, 'weapon': w if sk else None, 'skin': sk or None, 'star': star, 'rarity': rarity, 'color': color,
            'icon': None, 'first': first or key + ' (Field-Tested)', 'variants': 5, 'cls': None, 'stattrak': True, 'souvenir': False,
            'phases': 0, 'listed': 40, 'cat': cat, 'collection': collection,
            'from': {'price': price, 'id': 'waxpeer', 'label': 'Waxpeer', 'fresh': True} if price else None}


COLLS = {'items': [
    {'kind': 'collection', 'key': 'collection-set-kilowatt', 'name': KW, 'date': '2024-02-07', 'group': 'Weapon collections',
     'count': 17, 'rare': 13, 'cases': ['Kilowatt Case'], 'pics': [{'n': f'Item {k} (Field-Tested)', 'icon': None} for k in range(4)]},
    {'kind': 'collection', 'key': 'collection-set-stickers', 'name': 'Fruits And Veggies Sticker Collection', 'date': '2026-07-08',
     'group': 'Stickers, charms, graffiti and agents', 'count': 27, 'rare': 0, 'cases': [], 'pics': [{'n': 'Sticker | X', 'icon': None}]}],
    'total': 2, 'offset': 0, 'more': False, 'sort': 'newest',
    'subs': [{'id': 'Weapon collections', 'count': 94}, {'id': 'Stickers, charms, graffiti and agents', 'count': 16}]}
ONE = {'id': 'collection-set-kilowatt', 'name': KW, 'date': '2024-02-07', 'group': 'Weapon collections', 'cases': ['Kilowatt Case'],
       'currency': 'GBP', 'sections': [
           {'rarity': 'Covert', 'color': '#eb4b4b', 'items': [tile('AK-47 | Inheritance', 'AK-47 | Inheritance', 'Covert', '#eb4b4b', 42.5)]},
           {'rarity': 'Classified', 'color': '#d32ce6', 'items': [tile('AWP | Chrome Cannon', 'AWP | Chrome Cannon', 'Classified', '#d32ce6', 9.1),
                                                                   tile('M4A1-S | Black Lotus', 'M4A1-S | Black Lotus', 'Classified', '#d32ce6')]}],
       'rare': [tile('Kukri Knife | Fade', 'Kukri Knife | Fade', 'Covert', '#eb4b4b', 210.0, 'knives', '★ Kukri Knife | Fade (Factory New)', True, None)]}
ITEM = {'key': 'AK-47 | Inheritance', 'name': 'AK-47 | Inheritance', 'cat': 'rifles', 'rarity': 'Covert', 'color': '#eb4b4b', 'mn': 0, 'mx': 0.8,
        'phases': [], 'collections': [KW], 'cases': ['Kilowatt Case'], 'tournament': None, 'wears': ['FT'], 'cols': ['normal'],
        'cells': {'AK-47 | Inheritance (Field-Tested)': {'price': 42.5, 'label': 'Waxpeer', 'listed': 40}},
        'rows': [{'wear': 'FT', 'normal': 'AK-47 | Inheritance (Field-Tested)', 'stattrak': None, 'souvenir': None}], 'currency': 'GBP'}


def settle(expr, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        v = p.eval(expr)
        if v and not (isinstance(v, dict) and '__error__' in v):
            return v
        p.pump(0.2)
    return p.eval(expr)


def stub():
    p.eval(f"""(() => {{ window.__d = {{cats: {json.dumps(CATS)}, colls: {json.dumps(COLLS)}, one: {json.dumps(ONE)}, item: {json.dumps(ITEM)}}};
      window.__asked = [];
      if (!window.__hp) window.__hp = hpFetch;
      hpFetch = (path, o) => {{
        const u = new URL(path, location.href), q = Object.fromEntries(u.searchParams), D = window.__d;
        if (u.pathname.startsWith('/api/browse') || u.pathname === '/api/item/collection') window.__asked.push([u.pathname, q]);
        if (u.pathname === '/api/browse') return Promise.resolve({{ok: true, data: Object.assign({{ready: true, cats: D.cats, currency: 'GBP'}},
          q.cat === 'collections' ? D.colls : {{items: [], subs: [], total: 0, more: false}})}});
        if (u.pathname === '/api/browse/collection') return Promise.resolve(q.key === 'collection-set-kilowatt' || q.key === {KW!r}
          ? {{ok: true, data: D.one}} : {{ok: false, error: 'No such collection'}});
        if (u.pathname === '/api/browse/item') return Promise.resolve({{ok: true, data: D.item}});
        if (u.pathname === '/api/item/collection') return Promise.resolve({{ok: true, data: {{names: q.name.startsWith('AK-47 | Inheritance') ? [{KW!r}] : []}}}});
        return window.__hp(path, o);
      }}; }})()""")


GRID = "document.getElementById('brGrid')"
try:
    p.goto(BASE + '/', 2)
    p.eval("localStorage.setItem('cs2t_keys_setup_seen', '1'); sessionStorage.setItem('cs2t_fr_closed', '1'); 1")
    p.goto(BASE + '/', 3)
    chk('the app opens', settle("typeof brOpenColl === 'function' && document.readyState === 'complete'"))
    stub()
    p.eval("BR.loaded = false; brLoad(); 1")
    chk('Collections in Browse\'s bar, last', settle("[...document.querySelectorAll('#brBar .br-cat')].map(b => b.textContent.trim()).pop() === 'Collections'"))

    print('every collection')
    p.eval("brPick('collections'); 1")
    chk('its tiles', settle(f"{GRID}.querySelectorAll('.br-ctile').length") == 2)
    t = p.eval(f"{GRID}.querySelector('.br-ctile').innerText.replace(/\\s+/g, ' ').trim()")
    chk('... the name, items and knives, released, its case', t == f'{KW} 17 items · 13 knives or gloves Released 7 Feb 2024 · Kilowatt Case', t)
    chk('... the four rarest items\' pictures', p.eval(f"{GRID}.querySelector('.br-ctile .br-mosaic').children.length") == 4)
    subs = p.eval("[...document.querySelectorAll('#brSubs .k-chip')].map(b => b.textContent.trim())")
    chk('the two groups', subs == ['All', 'Weapon collections', 'Stickers, charms, graffiti and agents'], subs)
    chk('... Newest or Name', p.eval("[...document.querySelectorAll('#brSubs .br-sort option')].map(o => o.textContent)") == ['Newest', 'Name'])
    chk('the search box searches them', p.eval("document.getElementById('msQ').placeholder") == 'Search Collections')

    print('one collection')
    p.eval(f"{GRID}.querySelector('.br-ctile .br-open').click(); 1")
    chk('its name, how many, released, its case', ' '.join((settle(f"({GRID}.querySelector('.br-chead') || {{}}).innerText || ''") or '').split())
        == f'{KW} 3 items · released 7 Feb 2024 · from Kilowatt Case', p.eval(f"({GRID}.querySelector('.br-chead') || {{}}).innerText"))
    heads = p.eval(f"[...{GRID}.querySelectorAll('.br-crar')].map(h => h.innerText.replace(/\\s+/g, ' ').trim())")
    chk('its items by rarity, rarest first, then the case\'s knives and gloves',
        heads == ['Covert 1', 'Classified 2', 'Rare special items 1 the knives and gloves of Kilowatt Case'], heads)
    names = p.eval(f"[...{GRID}.querySelectorAll('.br-tile .ms-skin')].map(s => s.textContent)")
    chk('... each a tile with its name and price', names == ['Inheritance', 'Chrome Cannon', 'Black Lotus', 'Fade']
        and 'from £42.50 on Waxpeer' in p.eval(f"{GRID}.querySelector('.br-tile').innerText"), names)
    chk('... a heading across the grid', p.eval(f"(() => {{ const g = {GRID}.getBoundingClientRect(), h = {GRID}.querySelector('.br-crar').getBoundingClientRect(); return h.width > g.width - 4; }})()"))
    chk('Every collection, to go back', p.eval("[...document.querySelectorAll('#brSubs .k-chip')].map(b => b.textContent.trim())") == ['Every collection'])
    p.eval(f"[...{GRID}.querySelectorAll('.br-tile .br-open')][3].click(); 1")
    chk('a knife opens its window as any Browse tile', settle("document.getElementById('brDialog').classList.contains('show')")
        and p.eval("window.__asked.some(a => a[0] === '/api/browse/item' && a[1].key === 'Kukri Knife | Fade')"))
    chk('... its collection a click away', settle("!!document.querySelector('#brBody .br-clink')"))
    p.eval("brClose(); 1")
    p.eval("[...document.querySelectorAll('#brSubs .k-chip')][0].click(); 1")
    chk('Every collection: back to them', settle(f"{GRID}.querySelectorAll('.br-ctile').length") == 2 and not p.eval("BR.coll"))

    print('Market Search')
    p.eval("brPick(''); 1")
    p.eval(f"""MS.items = [{{name: 'AK-47 | Inheritance (Field-Tested)', type: 'rifle', wear: 'FT', weapon: 'AK-47', skin: 'Inheritance',
      rows: [], cheapest: null, stattrak: false, souvenir: false, star: false, collection: {KW!r}}},
      {{name: 'Kilowatt Case', type: 'case', wear: null, weapon: null, skin: null, rows: [], cheapest: null, stattrak: false,
      souvenir: false, star: false, collection: null}}];
      MS.total = 2; MS.more = false; MS.msg = ''; MS.colls = [{{id: 'collection-set-kilowatt', name: {KW!r}, count: 17}}]; msPaint(); 1""")
    cols = p.eval("[...document.querySelectorAll('#msGrid .ms-card .ms-col')].map(s => s.textContent)")
    chk('each card names its collection (none: an empty line, the prices line up)', cols == [KW, ''], cols)
    h = p.eval("[...document.querySelectorAll('#msGrid .ms-card .ms-best')].map(b => Math.round(b.getBoundingClientRect().top))")
    chk('... the prices at the same height', h and len(set(h)) == 1, h)
    chk('words naming a collection offer it', p.eval("(document.querySelector('#msGrid .ms-colls') || {}).innerText || ''").replace('\n', ' ').strip()
        .startswith(f'Collection {KW} · 17 items'))
    p.eval("document.querySelector('#msGrid .ms-colls .br-clink').click(); 1")
    chk('... a click: that collection in Browse', settle(f"({GRID}.querySelector('.br-chead h2') || {{}}).textContent === {KW!r}")
        and p.eval("BR.cat") == 'collections')

    print('the item window')
    p.eval("brPick(''); 1")
    p.eval("msOpenCard({name: 'AK-47 | Inheritance (Field-Tested)', type: 'rifle', wear: 'FT', weapon: 'AK-47', skin: 'Inheritance', star: false, stattrak: false, souvenir: false}); 1")
    chk('its collection, a click away', settle("(document.getElementById('imCol') || {}).innerText || ''").startswith('Collection'), p.eval("(document.getElementById('imCol') || {}).innerText"))
    p.eval("document.querySelector('#imCol .br-clink').click(); 1")
    chk('... a click: the item window makes way for the collection', settle(f"({GRID}.querySelector('.br-chead h2') || {{}}).textContent === {KW!r}")
        and not p.eval("document.getElementById('itemModal').classList.contains('open')"))

    print('390 px')
    p.size(390, 844, mobile=True)
    p.send('Emulation.setEmulatedMedia', {'features': [{'name': 'pointer', 'value': 'coarse'}, {'name': 'hover', 'value': 'none'}]})
    p.pump(0.8)
    chk('a collection: nothing sideways', p.eval("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
    hs = p.eval(f"[...{GRID}.querySelectorAll('.br-open'), ...document.querySelectorAll('#brSubs .k-chip')].filter(e => e.offsetParent).map(e => Math.round(e.getBoundingClientRect().height))")
    chk('44 px targets', hs and min(hs) >= 44, sorted(hs)[:3])
    small = p.eval(f"""[...{GRID}.querySelectorAll('*')].filter(e => e.offsetParent && [...e.childNodes].some(t => t.nodeType === 3 && t.textContent.trim())
      && parseFloat(getComputedStyle(e).fontSize) < 13).map(e => e.className || e.tagName)""")
    chk('no text under 13 px', not small, small[:4])
    p.eval("brCollBack(); 1")
    chk('every collection: nothing sideways', settle(f"{GRID}.querySelectorAll('.br-ctile').length") == 2
        and p.eval("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
    errs = [e for e in p.events if e[0] == 'exception']
    chk('no script errors', not errs, errs[:3])
finally:
    p.close()

print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
