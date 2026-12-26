#!/usr/bin/env python3
"""Smart's page (21 Nov 2026, owner: "another button alongside market search,
Called Smart ... a lot more vibrant colours ... a different font, bolded";
"sort of like a bookshelf"; "the graphics similar to our own"). In a real
browser (the offline app of the phone check), /api/smart stubbed
(tools/test_smart.py checks the server's):
  * a Smart button in Market Search's header, vibrant (Smart's own colours),
    a different font, bold; it opens its own page, not a sidebar entry;
  * four shelves with their counts; a shelf asks for itself; Trending asks
    for trending only and its count shows; Market Search's filters ask with
    them; the cards are Market Search's, each with its call, "Trending" and
    "You hold N"; a card opens the item window; Show more asks for the next;
  * while the first build runs: "Being worked out", asked again later;
  * 360 px: nothing sideways, 44 px targets, no text under 13 px; no script errors.

    python -X utf8 tools/test_smart_ui.py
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


def card(name, shelf, held=0, trending=False, typ='rifle'):
    act = {'buy': 'buy', 'check': 'check', 'sell': 'wait', 'wait': 'wait'}[shelf]
    return {'name': name, 'type': typ, 'wear': 'FT', 'weapon': name.split(' | ')[0], 'skin': name.split(' | ')[-1].split(' (')[0],
            'star': False, 'stattrak': False, 'souvenir': False, 'icon': None, 'collection': 'The Phoenix Collection', 'float_deal': None,
            'cheapest': {'id': 'skinport', 'label': 'Skinport', 'price': 14.0, 'url': 'https://skinport.example/x'}, 'saving': None,
            'rows': [{'id': 'skinport', 'label': 'Skinport', 'price': 14.0, 'age_h': 1, 'stale': False, 'check': False, 'none': False,
                      'listed': 40, 'cheapest': True, 'url': 'https://skinport.example/x'}],
            'call': {'shelves': [shelf], 'buy': {'action': act, 'headline': f'Buy: 18% under its usual price' if act == 'buy' else 'Wait: it is at its usual price'},
                     'sell': {'action': 'sell' if shelf == 'sell' else 'wait', 'headline': 'Sell: it sells 20% over its usual' if shelf == 'sell' else 'Hold'},
                     'gap_pct': 18, 'level_pct': 20, 'usual': 17, 'n7': 40, 'n30': 90, 'held': held, 'trend_pct': 70 if trending else 2,
                     'trending': trending}}


def answer(shelf, n=30, offset=0):
    items = [card(f'AK-47 | Redline {i} (Field-Tested)', shelf, held=2 if i == 0 else 0, trending=i % 3 == 0) for i in range(offset, min(n, offset + 24))]
    return {'status': 'ok', 'shelf': shelf, 'trending': False, 'building': False, 'done': 0, 'of': 0, 'every_h': 6, 'items': items, 'total': n,
            'offset': offset, 'limit': 24, 'more': offset + 24 < n, 'counts': {'buy': 30, 'sell': 12, 'wait': 4800, 'check': 7},
            'trending_counts': {'buy': 10, 'sell': 4, 'wait': 900, 'check': 2}, 'none': 25000, 'at': 0, 'age_h': 2.0,
            'currency': 'GBP', 'trend_up': 20, 'markets': [{'id': 'skinport', 'label': 'Skinport'}, {'id': 'csfloat', 'label': 'CSFloat'}]}


def stub(building=False):
    p.eval(f"""(() => {{ window.__ans = {json.dumps({sh: answer(sh) for sh in ('buy', 'sell', 'wait', 'check')})};
      window.__more = {json.dumps(answer('buy', 30, 24))}; window.__asked = []; window.__building = {json.dumps(building)};
      if (!window.__api) window.__api = api;
      api = (path, ...r) => {{
        const u = new URL(path, location.origin);
        if (u.pathname === '/api/smart') {{ window.__asked.push(u.search);
          if (window.__building) return Promise.resolve({{status: 'building', items: [], total: 0, more: false, building: true, done: 5000, of: 30000, every_h: 6}});
          const sh = u.searchParams.get('shelf');
          return Promise.resolve(u.searchParams.get('offset') !== '0' ? window.__more : window.__ans[sh]); }}
        return window.__api(path, ...r);
      }}; return 1; }})()""")


def settle(expr, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        v = p.eval(expr)
        if v and not (isinstance(v, dict) and '__error__' in v):
            return v
        p.pump(0.3)
    return p.eval(expr)


def last():
    return p.eval("window.__asked[window.__asked.length - 1] || ''")


try:
    p.goto(BASE + '/', 2)
    p.eval("localStorage.setItem('cs2t_keys_setup_seen', '1'); sessionStorage.setItem('cs2t_fr_closed', '1'); 1")
    p.goto(BASE + '/', 4)
    p.eval("typeof closeKeySetup === 'function' && closeKeySetup(); 1")
    stub()

    print('the Smart button')
    b = p.eval("""(() => { const b = document.querySelector('#hmSearch .ms-head #msSmart'); if (!b) return null;
      const s = getComputedStyle(b), m = getComputedStyle(document.getElementById('msCheck'));
      return {text: b.textContent.trim(), bg: s.backgroundImage, font: s.fontFamily, other: m.fontFamily, weight: +s.fontWeight,
              h: b.getBoundingClientRect().height}; })()""")
    chk("in Market Search's header, named Smart", bool(b) and b['text'] == 'Smart', b)
    chk('vibrant: a gradient of its own colours', bool(b) and 'gradient' in b['bg'], b and b['bg'])
    chk('a different font, bold', bool(b) and b['font'] != b['other'] and b['weight'] >= 700, b and (b['font'], b['weight']))
    chk('44 px tall at least', bool(b) and b['h'] >= 44, b and b['h'])
    chk('not in the sidebar', not p.eval("!!document.querySelector('.tab[data-tab=\"smart\"]')"))

    print('its page')
    p.eval("document.getElementById('msSmart').click(); 1")
    settle("document.querySelectorAll('#smGrid .sm-card').length > 0")
    chk('opens its own page', p.eval("document.getElementById('panel-smart').classList.contains('active') && !document.getElementById('panel-overview').classList.contains('active')"))
    chk('asked for the Buy shelf first', 'shelf=buy' in last(), last())
    sh = p.eval("[...document.querySelectorAll('#smShelves .sm-shelf')].map(b => [b.querySelector('.sm-sl').textContent, b.querySelector('.sm-sc').textContent, b.getAttribute('aria-pressed')])")
    chk('four shelves with their counts, Buy picked', sh == [['Buy', '30', 'true'], ['Sell', '12', 'false'], ['Wait', '4,800', 'false'], ['Check first', '7', 'false']], sh)
    chk('the shelf says what it holds', 'well under its usual price' in p.eval("document.getElementById('smAbout').textContent"))
    note = p.eval("document.getElementById('smNote').textContent")
    chk('how old the calls are, and how many have none', '2 h ago' in note and 'every 6 h' in note and '25,000 with no call' in note, note)
    c = p.eval("""(() => { const c = document.querySelector('#smGrid .sm-card'); return {badge: c.querySelector('.adv-badge').textContent,
      why: c.querySelector('.sm-why').textContent, held: (c.querySelector('.sm-held') || {}).textContent, hot: !!c.querySelector('.sm-hot'),
      ms: !!c.querySelector('.ms-open') && !!c.querySelector('.ms-prices')}; })()""")
    chk("Market Search's card with its call over it", c['ms'] and c['badge'] == 'Buy' and c['why'].startswith('Buy: 18%'), c)
    chk('"You hold 2" and "Trending" on it', c['held'] == 'You hold 2' and c['hot'], c)
    chk('24 shown, Show more for the rest', p.eval("document.querySelectorAll('#smGrid .sm-card').length") == 24
        and p.eval("!document.getElementById('smMore').hidden"))
    p.eval("document.getElementById('smMore').click(); 1")
    settle("document.querySelectorAll('#smGrid .sm-card').length === 30")
    chk('Show more asks for the next 24', 'offset=24' in last() and p.eval("document.querySelectorAll('#smGrid .sm-card').length") == 30, last())

    p.eval("[...document.querySelectorAll('#smShelves .sm-shelf')][1].click(); 1")
    settle("document.querySelector('#smGrid .sm-card .adv-badge') && document.querySelector('#smGrid .sm-card .adv-badge').textContent === 'Sell'")
    chk('a shelf asks for itself (Sell)', 'shelf=sell' in last() and p.eval("document.querySelector('#smGrid .sm-card .adv-badge').textContent") == 'Sell', last())
    p.eval("document.getElementById('smTrend').click(); 1")
    settle("document.getElementById('smTrend').getAttribute('aria-pressed') === 'true'")
    chk('Trending asks for trending only', 'trending=1' in last(), last())
    sh = p.eval("[...document.querySelectorAll('#smShelves .sm-sc')].map(b => b.textContent)")
    chk('the shelves count trending items then', sh == ['10', '4', '900', '2'], sh)
    chk('the Trending switch shows its count', p.eval("document.getElementById('smTn').textContent") == ' (4)')

    p.eval("document.getElementById('smFiltersBtn').click(); 1")
    settle("document.querySelectorAll('#smFilters .k-chip').length > 5")
    p.eval("[...document.querySelectorAll('#smFilters .k-chip')].find(b => b.textContent === 'Rifles').click(); 1")
    settle("window.__asked[window.__asked.length - 1].includes('type=rifle')")
    chk("Market Search's filters ask with the shelf", 'type=rifle' in last() and 'shelf=sell' in last(), last())
    chk('the filter count shows', p.eval("document.getElementById('smNf').textContent") == ' (1)')
    p.eval("document.getElementById('smQ').value = 'redline'; smSearchSoon(); 1")
    settle("window.__asked[window.__asked.length - 1].includes('q=redline')")
    chk('words ask too', 'q=redline' in last(), last())

    p.eval("document.querySelector('#smGrid .sm-card .ms-open').click(); 1")
    settle("document.getElementById('itemModal').classList.contains('open')", 10)
    chk('a card opens the item window', p.eval("document.getElementById('itemModal').classList.contains('open')"))
    p.eval("closeItemModal(); 1")

    print('while the first build runs')
    stub(building=True)
    p.eval("smRun(); 1")
    settle("document.getElementById('smGrid').innerText.includes('Being worked out')")
    chk('"Being worked out", with how far it is', 'Being worked out' in p.eval("document.getElementById('smGrid').innerText")
        and '17%' in p.eval("document.getElementById('smNote').textContent"), p.eval("document.getElementById('smNote').textContent"))
    stub()
    p.eval("smRun(); 1")
    settle("document.querySelectorAll('#smGrid .sm-card').length > 0")

    print('a phone, 360 px')
    p.size(360, 800, mobile=True)
    p.pump(1)
    chk('nothing sideways', p.eval("document.documentElement.scrollWidth <= window.innerWidth"),
        p.eval("[document.documentElement.scrollWidth, window.innerWidth]"))
    small = p.eval("""[...document.querySelectorAll('#panel-smart a, #panel-smart button, #panel-smart input')]
      .filter(b => b.offsetParent !== null).map(b => [b.textContent.trim().slice(0, 20) || b.id,
        Math.round((b.closest('label.k-find') || b).getBoundingClientRect().height)]).filter(x => x[1] < 44)""")   # a search box: the whole box takes the tap
    chk('44 px targets', not small, small[:6])
    text = p.eval("""[...document.querySelectorAll('#panel-smart *')].filter(e => e.offsetParent && [...e.childNodes].some(t =>
      t.nodeType === 3 && t.textContent.trim()) && parseFloat(getComputedStyle(e).fontSize) < 13).map(e => e.className || e.tagName)""")
    chk('no text under 13 px', not text, text[:6])
    p.eval("showTab('overview'); 1")
    p.pump(1)
    chk('Home on a phone: nothing sideways with the Smart button', p.eval("document.documentElement.scrollWidth <= window.innerWidth"))
    errs = [e for e in p.events if e[0] == 'exception']
    chk('no script errors', not errs, errs[:3])
finally:
    p.close()

print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
