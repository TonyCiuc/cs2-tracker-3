#!/usr/bin/env python3
"""The item window, redesigned (1 Nov 2026, owner: "a whole redesign, easy to
understand, showing the float of the lowest price from each market place" and
buy, sell or wait "without making a bad mistake"; he chose the advice first). In
a real browser (the offline app of the phone check), the Pi's answers stubbed
(tools/test_item_advice.py checks the server's):
  * first the advice: the main verdict (buying, or selling when you hold it) with
    its reasons, the other one folded, how it is judged; a failure said;
  * then every marketplace cheapest first: the cheapest cash one marked, Steam
    marked wallet money and never "cheapest", not listed at the end; the float of
    each one's cheapest listing (CSFloat, DMarket, Waxpeer by themselves; Steam's
    on a tap; the price lists: not given); no float column for a case;
  * where to sell after each fee, your copies and the profit each;
  * the history: the cheapest cash listing and Steam's sales; another exterior
    asks again, a late answer for the one before is dropped;
  * 390 px: nothing sideways, 44 px targets, no text under 13 px; no script errors.

    python -X utf8 tools/test_item_window_ui.py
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
RED, CASE = 'AK-47 | Redline (Field-Tested)', 'Revolution Case'


def rowp(mid, label, ask, cash=True, net=None, age=2.0, **kw):
    return dict({'id': mid, 'label': label, 'ask': ask, 'sale': ask, 'price': ask, 'cash': cash, 'net': net if net is not None else round(ask * 0.94, 2),
                 'age_h': age, 'stale': False, 'check': False, 'url': f'https://{mid}.example/x'}, **kw)


ROWS = [rowp('steam', 'Steam', 15.0, cash=False, net=13.04), rowp('skinport', 'Skinport', 18.36), rowp('csfloat', 'CSFloat', 17.76),
        rowp('dmarket', 'DMarket', 18.09), rowp('waxpeer', 'Waxpeer', 19.93)]
ADV = {'status': 'ok', 'currency': 'GBP', 'primary': 'buy',
       'buy': {'action': 'buy', 'headline': 'Buy: 10% under its usual price', 'confidence': 'high',
               'reasons': ['Cheapest now £17.76; the same marketplaces\' cheapest was usually £19.80 over the last 30 days (25 days recorded).']},
       'sell': {'action': 'wait', 'headline': 'Hold: it sells near its usual price', 'confidence': 'high', 'reasons': ['No edge in selling now.']},
       'facts': {'sellers': [{'id': 'waxpeer', 'label': 'Waxpeer', 'net': 18.73, 'cash': True, 'fee_pct': 6.0},
                             {'id': 'steam', 'label': 'Steam', 'net': 13.04, 'cash': False, 'fee_pct': 15.0}],
                 'held': {'qty': 2, 'cost': 15.0, 'costed': 2, 'profit_each': 3.73}},
       'listings': [{'day': f'2026-10-{d:02d}', 'price': 19.5 + d / 100} for d in range(3, 31)],
       'steam': [{'day': f'2026-10-{d:02d}', 'price': 23.0, 'volume': 50} for d in range(3, 31)],
       'rules': {'buy_gap': 8, 'check_gap': 30, 'falling': -5, 'rising': 5, 'sell_up': 8, 'sell_low': -8, 'fast': -10, 'min_saving': 0.02,
                 'min_days': 14, 'sales_min': 10, 'window': 30},
       'steam_history': {'state': 'queued', 'why': 'no spare Steam budget this hour'}}
FLOATS = {'status': 'ok', 'listings': [
    {'market': 'csfloat', 'float': 0.3104, 'gbp': 17.80}, {'market': 'csfloat', 'float': 0.2219, 'gbp': 17.76},
    {'market': 'dmarket', 'float': 0.1873, 'gbp': 18.10}], 'markets': [{'id': 'waxpeer', 'status': 'ok'}]}
STEAM = {'status': 'ok', 'listings': [{'float': 0.25, 'gbp': 15.10}, {'float': 0.155, 'gbp': 15.0}]}


def settle(expr, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        v = p.eval(expr)
        if v and not (isinstance(v, dict) and '__error__' in v):
            return v
        p.pump(0.2)
    return p.eval(expr)


def stub():
    p.eval(f"""(() => {{ window.__adv = {json.dumps(ADV)}; window.__asked = [];
      if (!window.__hp) {{ window.__hp = hpFetch; window.__api = api; window.__fc = freshChart;
        freshChart = (ctx, cfg) => {{ window.__chart = cfg.data.datasets.map(d => d.label); return window.__fc(ctx, cfg); }}; }}
      window.__slow = null;
      hpFetch = (path, o) => {{
        const u = new URL(path, location.href), n = u.searchParams.get('name');
        if (u.pathname === '/api/item/advice') {{ window.__asked.push(n);
          const a = n.includes('Doppler') ? {{...window.__adv, buy: {{action: 'unknown', headline: 'No call for a Doppler: its phases are mixed',
            confidence: 'low', reasons: ['mixed']}}}} : n === 'Broken' ? null : {{...window.__adv}};
          const ans = a ? {{ok: true, data: a}} : {{ok: false, error: 'no answer in time'}};
          return window.__slow && n === window.__slow ? new Promise(r => setTimeout(() => r({{ok: true, data: {{...window.__adv, buy: {{...window.__adv.buy, headline: 'LATE'}}}}}}), 1500)) : Promise.resolve(ans); }}
        if (u.pathname === '/api/floats') return Promise.resolve({{ok: true, data: {json.dumps(FLOATS)}}});
        if (u.pathname === '/api/inspect') return Promise.resolve({{ok: true, data: {json.dumps(STEAM)}}});
        return window.__hp(path, o);
      }};
      api = (path, ...r) => {{
        const u = new URL(path, location.origin);
        if (u.pathname === '/api/prices/all') {{ const n = u.searchParams.get('names');
          return Promise.resolve({{[n]: {{rows: {json.dumps(ROWS)}, currency: 'GBP'}}}}); }}
        if (u.pathname === '/api/steam/price') return Promise.resolve(null);
        if (u.pathname === '/api/steam/history') return Promise.resolve([]);
        return window.__api(path, ...r);
      }};
      INS_FOUND.clear(); return 1; }})()""")


def open_item(name, star=False, typ='rifle'):
    p.eval(f"""msOpenCard({{name: {json.dumps(name)}, type: {json.dumps(typ)}, wear: 'FT', weapon: '', skin: '', star: {json.dumps(star)},
      stattrak: false, souvenir: false}}); 1""")


ROWS_JS = "[...document.querySelectorAll('#imPriceRows .im-mk-r')].map(r => [r.querySelector('.mp-badge').textContent, (r.querySelector('.im-mk-p') || {}).innerText, (r.querySelector('.im-mk-f') || {innerText: null}).innerText, [...r.querySelectorAll('.im-mk-tag')].map(t => t.textContent)])"
try:
    p.goto(BASE + '/', 2)
    p.eval("localStorage.setItem('cs2t_keys_setup_seen', '1'); sessionStorage.setItem('cs2t_fr_closed', '1'); 1")
    p.goto(BASE + '/', 4)
    p.eval("typeof closeKeySetup === 'function' && closeKeySetup(); 1")
    stub()
    p.eval("MARKETS.forEach(m => { if (['steam', 'skinport', 'csfloat', 'dmarket', 'waxpeer', 'whitemarket'].includes(m.id)) m.selected = true; }); 1")

    print('the order')
    open_item(RED)
    settle("!!document.querySelector('#imAdvice .adv') && !!document.querySelector('#imPriceRows .im-mk-r')")
    order = p.eval("[...document.getElementById('imBody').children].map(e => e.id || e.className).filter(Boolean)")
    chk('the picture, the exteriors, the advice, the marketplaces, float deals, the history',
        [x for x in order if x in ('imPic', 'imWearTabs', 'wear-tabs', 'imAdvice', 'imPriceRows', 'imDeals', 'im-chart')]
        in (['imPic', 'imWearTabs', 'imAdvice', 'imPriceRows', 'imDeals', 'im-chart'],), order)

    print('the advice first')
    head = p.eval("[...document.querySelectorAll('#imAdvice .adv')].map(a => [a.querySelector('.adv-badge').textContent, a.querySelector('.adv-head b').textContent, a.classList.contains('adv-small')])")
    chk('buying first, with its reasons; selling folded under it', head == [['Buy', 'Buy: 10% under its usual price', False],
        ['Hold', 'Hold: it sells near its usual price', True]], head)
    chk('... its reasons shown, the other\'s behind Why', 'usually £19.80' in p.eval("document.querySelector('#imAdvice .adv ul').innerText")
        and p.eval("!!document.querySelector('#imAdvice .adv-small details:not([open])')"))
    how = p.eval("document.querySelector('#imAdvice .adv-how').textContent.replace(/\\s+/g, ' ')")
    chk('how it is judged: cash marketplaces only, the rules, Steam\'s history', 'wallet money' in how and '8%' in how
        and "Steam's whole sales history: not read yet (no spare Steam budget this hour)" in how, how[:200])

    print('the marketplaces, cheapest first')
    rows = settle(f"(r => r.length && r.every(x => !/reading/.test(x[2] || '')) ? r : null)({ROWS_JS})")
    names = [r[0] for r in rows]
    chk('cheapest first, not listed at the end', names[:5] == ['Steam', 'CSFloat', 'DMarket', 'Skinport', 'Waxpeer'] and names[-1] == 'White.market'
        and 'not listed' in rows[-1][1], names)
    chk("Steam marked wallet money, never 'cheapest'; the cheapest cash one is", rows[0][3] == ['Steam wallet money']
        and rows[1][3] == ['cheapest'], [r[3] for r in rows[:2]])
    fl = {r[0]: ' '.join((r[2] or '').split()) for r in rows}
    chk("each one's cheapest listing's float: CSFloat's cheapest (0.2219 at £17.76), DMarket's",
        fl['CSFloat'] == '0.2219 £17.76' and fl['DMarket'] == '0.1873 £18.10', fl)
    chk('... Waxpeer: none found; Skinport: not given; Steam: on a tap', fl['Waxpeer'] == 'none found' and fl['Skinport'] == 'not given'
        and fl['Steam'] == 'Show float', fl)
    p.eval("document.querySelector('#imPriceRows .im-fbtn').click(); 1")
    st = settle(f"(r => /0\\.1550/.test(r[0][2]) ? r[0][2] : '')({ROWS_JS})")
    chk("... Steam's: its cheapest listing's float, a tap away", ' '.join(st.split()) == '0.1550 £15.00', st)
    sell = p.eval("document.querySelector('#imPriceRows .im-sell').innerText")
    chk('if you sell: after each fee, Steam marked; your copies and the profit each', 'Waxpeer' in sell and '£18.73' in sell and 'after its 6% fee' in sell
        and 'Steam wallet money' in sell and 'You hold 2, £15.00 each' in sell and '+£3.73' in sell, ' '.join(sell.split()))

    print('the history')
    labels = settle("window.__chart || null")
    chk('the cheapest cash listing each day, and Steam\'s sales', labels == ['Cheapest cash listing', 'Steam sales (wallet money)'], labels)

    print('another exterior, a late answer')
    p.eval("window.__slow = 'AK-47 | Redline (Well-Worn)'; 1")
    p.eval("[...document.querySelectorAll('#imWearTabs .wear-tab')].find(t => t.textContent === 'WW').click(); 1")
    p.pump(0.3)
    p.eval("window.__slow = null; [...document.querySelectorAll('#imWearTabs .wear-tab')].find(t => t.textContent === 'BS').click(); 1")
    p.pump(2.5)
    chk('asked again for each; the late one for Well-Worn dropped', p.eval("window.__asked.slice(-2)") == ['AK-47 | Redline (Well-Worn)', 'AK-47 | Redline (Battle-Scarred)']
        and 'LATE' not in p.eval("document.getElementById('imAdvice').innerText"), p.eval("window.__asked"))
    p.eval("closeItemModal(); 1")

    print('a case, a Doppler, a failure')
    open_item(CASE, typ='case')
    settle("!!document.querySelector('#imPriceRows .im-mk-r')")
    chk('a case: no float column', not p.eval("!!document.querySelector('#imPriceRows .im-mk-f')")
        and p.eval("document.querySelector('#imPriceRows .im-mk-l').classList.contains('im-nof')"))
    p.eval("closeItemModal(); 1")
    open_item('★ Karambit | Doppler (Factory New)', star=True, typ='knife')
    chk('a Doppler: no call, said', 'No call for a Doppler' in settle("(document.querySelector('#imAdvice .adv') || {}).innerText || ''"))
    p.eval("closeItemModal(); 1")
    p.eval("showItemModal({n: 'Broken', type: 'case', cat: 'case', wears: []}); 1")
    chk('the advice failing: said', 'could not be worked out: no answer in time' in settle("(t => /could not/.test(t) ? t : '')(document.getElementById('imAdvice').innerText)"))
    p.eval("closeItemModal(); 1")

    print('390 px')
    p.size(390, 844, mobile=True)
    p.send('Emulation.setEmulatedMedia', {'features': [{'name': 'pointer', 'value': 'coarse'}, {'name': 'hover', 'value': 'none'}]})
    p.pump(0.6)
    open_item(RED)
    settle("document.querySelectorAll('#imPriceRows .im-mk-r').length > 3 && !!document.querySelector('#imAdvice .adv')")
    p.pump(1)
    chk('nothing sideways', p.eval("document.documentElement.scrollWidth <= window.innerWidth && (m => m.scrollWidth <= m.clientWidth + 1)(document.querySelector('#itemModal .modal-body'))"),
        p.eval("[document.documentElement.scrollWidth, window.innerWidth, document.querySelector('#itemModal .modal-body').scrollWidth, document.querySelector('#itemModal .modal-body').clientWidth]"))
    small = p.eval("""[...document.querySelectorAll('#imAdvice a, #imAdvice button, #imAdvice summary, #imPriceRows a, #imPriceRows button')]
      .filter(b => b.offsetParent !== null).map(b => [b.textContent.trim().slice(0, 20), Math.round(b.getBoundingClientRect().height)]).filter(x => x[1] < 44)""")
    chk('44 px targets', not small, small[:5])
    text = p.eval("""[...document.querySelectorAll('#imAdvice *, #imPriceRows *')].filter(e => e.offsetParent && [...e.childNodes].some(t =>
      t.nodeType === 3 && t.textContent.trim()) && parseFloat(getComputedStyle(e).fontSize) < 13).map(e => e.className || e.tagName)""")
    chk('no text under 13 px', not text, text[:5])
    over = p.eval("""[...document.querySelectorAll('#imPriceRows .im-mk-r')].filter(r => [...r.children].some(c => { const a = c.getBoundingClientRect(), b = r.getBoundingClientRect();
      return a.right > b.right + 1 || a.left < b.left - 1; })).length""")
    chk('each marketplace inside its row', over == 0, over)
    errs = [e for e in p.events if e[0] == 'exception']
    chk('no script errors', not errs, errs[:3])
finally:
    p.close()

print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
