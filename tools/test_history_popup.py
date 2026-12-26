#!/usr/bin/env python3
"""2026-10-14: the price-history window in a real browser (headless Chromium
through tools/cdp.py, the seeded offline copy from tools/check_mobile.py).

On 14 Oct the window showed only a bare orange spinner while CSFloat and
Steam were asked, and said nothing about CSFloat having no history. The
page's requests are answered here by a stub where a test needs a slow, a
failing or a CSFloat answer; everything else is the offline copy. Checks:
  * an answer for an item opened earlier never replaces the item now open;
  * every wait says what it waits for and counts seconds (no bare spinner);
  * a failed read says why, with Try again;
  * "Update from Steam" keeps the ladder on screen and can't be sent twice;
  * "Find listings near this float" can't be sent twice, and says why it failed;
  * CSFloat with no readings shows a greyed chip, the reason and the button;
    the button's answer goes on the chart without reloading the window;
  * without a CSFloat key the window says where to add one.

    python -X utf8 tools/test_history_popup.py
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
_argv, sys.argv = sys.argv, [sys.argv[0]]
import cdp  # noqa: E402
import check_mobile as cm  # noqa: E402   (its seeded offline copy; cleans up after itself)
sys.argv = _argv

fails = []
ITEM = 'AK-47 | Redline (Field-Tested)'


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


# A stub in front of the page's fetch: window.__rules = [{match, delay, status, body, edit, never}],
# first match wins; `edit` (a JS function body over `d`) changes the real answer. Calls are counted.
STUB = r'''(function () {
  if (window.__realFetch) return 'already';
  window.__realFetch = window.fetch.bind(window);
  window.__rules = []; window.__calls = {};
  window.fetch = async function (u, o) {
    const url = String(u && u.url || u);
    const r = window.__rules.find(x => url.includes(x.match) && (!x.method || (o && o.method) === x.method));
    if (!r) return window.__realFetch(u, o);
    window.__calls[r.match] = (window.__calls[r.match] || 0) + 1;
    if (r.never) return new Promise(() => {});
    if (r.delay) await new Promise(res => setTimeout(res, r.delay));
    if (r.edit) {
      const real = await window.__realFetch(r.realUrl || u, o);
      const j = await real.json();
      new Function('d', r.edit)(j.data);
      return new Response(JSON.stringify(j), {status: 200, headers: {'Content-Type': 'application/json'}});
    }
    return new Response(JSON.stringify(r.body), {status: r.status || 200, headers: {'Content-Type': 'application/json'}});
  };
  return 'ok';
})()'''


def rules(p, lst):
    p.eval(f'window.__rules = {json.dumps(lst)}; window.__calls = {{}}; 1')


def main():
    base = cm.start_server()
    p = cdp.Page(1400, 1000)
    try:
        p.goto(base + '/', settle=2)
        p.eval("localStorage.setItem('cs2t_keys_setup_seen','1')")
        p.goto(base + '/', settle=6)
        p.eval(STUB)
        enc = ITEM.replace(' ', '%20').replace('|', '%7C').replace('(', '(').replace(')', ')')

        print('an answer for an earlier item')
        rules(p, [{'match': 'name=A%20marker', 'delay': 1500, 'edit': "d.name = 'A marker';",
                   'realUrl': f'/api/history/item?name={enc}&currency=GBP'}])
        p.eval("openHistory('A marker'); setTimeout(() => openHistory(%s), 100); 1" % json.dumps(ITEM))
        p.pump(0.05)
        early = p.eval("[document.querySelectorAll('#hpBody .spinner').length, (document.querySelector('#hpBody .hp-wait') || {}).innerText || '']")
        chk('while it loads: words and seconds, no bare spinner', early and early[0] == 0 and 'Reading' in early[1], early)
        p.pump(3)
        got = p.eval("[document.getElementById('hpTitle').textContent, HP_DATA && HP_DATA.name, !!document.getElementById('hpChart')]")
        chk('the late answer for A does not replace B', got == [ITEM, ITEM, True], got)

        print('a failed read')
        rules(p, [{'match': '/api/history/item', 'status': 500, 'body': {'ok': False, 'error': 'boom'}}])
        p.eval("openHistory(%s); 1" % json.dumps(ITEM))
        p.pump(1.5)
        txt = p.eval("document.getElementById('hpBody').innerText")
        chk('says why, with Try again', 'boom' in txt and 'Try again' in txt, txt[:160])
        rules(p, [])

        print('Update from Steam')
        p.eval("openHistory(%s); 1" % json.dumps(ITEM))
        p.pump(3)
        rules(p, [{'match': 'refresh=1', 'never': True}])
        p.eval("loadWearLadder(HP_NAME, false, null, true); loadWearLadder(HP_NAME, false, null, true); 1")
        p.pump(1.6)
        st = p.eval("""[!!document.querySelector('#hpLadder .wl-rows'),
          (document.querySelector('#hpLadder .wl-waitrow') || {}).innerText || '',
          [...document.querySelectorAll('#hpLadder .wl-actions button')].every(b => b.disabled),
          window.__calls['refresh=1'] || 0]""")
        chk('the ladder stays on screen while Steam is asked', st[0], st)
        chk('it says what it asks and counts seconds', st[1].startswith('Asking Steam for') and ' s' in st[1], st[1])
        chk('its buttons wait, and a second tap sends nothing', st[2] and st[3] == 1, st)

        print('Find listings near this float')
        p.eval("openHistory(%s, 0.18); 1" % json.dumps(ITEM))
        p.pump(3)
        rules(p, [{'match': '/api/floatcomps', 'delay': 800,
                   'body': {'ok': True, 'data': {'status': 'unavailable', 'reason': 'CSFloat test reason.'}}}])
        p.eval("loadFloatComps(HP_NAME, 0.18); loadFloatComps(HP_NAME, 0.18); 1")
        p.pump(0.3)
        mid = p.eval("[(document.querySelector('#wlComps .hp-wait') || {}).innerText || '', window.__calls['/api/floatcomps'] || 0]")
        chk('one request for two taps, with words while it waits', mid[1] == 1 and 'CSFloat' in mid[0], mid)
        p.pump(1.2)
        txt = p.eval("(document.getElementById('wlComps') || {}).innerText || ''")
        chk('the reason is shown, with Try again', 'CSFloat test reason.' in txt and 'Try again' in txt, txt)

        print('CSFloat with no readings')
        no_read = ("d.markets = (d.markets || []).filter(m => m.id !== 'csfloat'); "
                   "d.csfloat = {has_key: true, ticked: true, held: true, readings: 0, since_day: null, last_ts: null, every_h: 12};")
        today = p.eval("new Date().toISOString().slice(0, 10)")
        one_read = ("d.markets = (d.markets || []).filter(m => m.id !== 'csfloat').concat([{id: 'csfloat', label: 'CSFloat', "
                    "slot: 'ask', points: [{ts: Math.floor(Date.now() / 1000), price: 25}]}]); "
                    "d.csfloat = {has_key: true, ticked: true, held: true, readings: 1, since_day: '%s', last_ts: 1, every_h: 12};" % today)
        rules(p, [{'match': '/api/history/item', 'edit': no_read}])
        p.eval("openHistory(%s); 1" % json.dumps(ITEM))
        p.pump(3)
        st = p.eval("""[(document.getElementById('hpCsf') || {}).innerText || '',
          (document.getElementById('hpTools') || {}).innerText || '']""")
        chk('a greyed chip and the reason', 'no readings yet' in st[0] and 'no price history' in st[0]
            and 'CSFloat · no readings' in st[1], st)
        chk('the button is offered', 'Get CSFloat price now' in st[0], st[0])
        rules(p, [{'match': '/pf/api/prices/item_now', 'method': 'POST', 'delay': 300,
                   'body': {'ok': True, 'data': {'ok': True, 'stored': 1, 'message': "CSFloat's lowest buy-now price is in."}}},
                  {'match': '/api/history/item', 'edit': one_read}])
        p.eval("document.getElementById('hpCsfBtn').click(); 1")
        p.pump(0.15)
        wait = p.eval("(document.getElementById('hpCsfMsg') || {}).innerText || ''")
        chk('while CSFloat is asked, it says so', 'Asking CSFloat' in wait, wait)
        p.pump(1.5)
        st = p.eval("""[(document.querySelector('#hpBody .hp-legend') || {}).innerText || '',
          (document.getElementById('hpCsf') || {}).innerText || '', !!document.querySelector('#hpLadder .wl-rows')]""")
        chk("the answer is on the chart's legend", 'CSFloat' in st[0], st[0])
        chk('the box counts the reading and says it is today’s point', '1 reading since' in st[1]
            and 'today' in st[1], st[1])
        chk('the rest of the window stayed (no reload)', st[2], st)

        print('no CSFloat key')
        rules(p, [{'match': '/api/history/item', 'edit': no_read.replace('has_key: true', 'has_key: false')}])
        p.eval("openHistory(%s); 1" % json.dumps(ITEM))
        p.pump(3)
        txt = p.eval("(document.getElementById('hpCsf') || {}).innerText || ''")
        chk('says where to add a key, offers no button', 'Add your CSFloat key' in txt and 'Get CSFloat' not in txt, txt)

        errs = [e for e in p.events if e[0] == 'exception']
        chk('no script errors', not errs, json.dumps(errs)[:600])
    finally:
        p.close()


if not cdp.available():
    print('skip: no Chromium on this machine')
    sys.exit(0)
main()
print()
if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
