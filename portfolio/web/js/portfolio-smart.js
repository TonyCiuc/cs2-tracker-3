// Portfolio Smart (23 Nov 2026; the owner's spec, HANDOFF.md): the items you hold on three shelves by urgency
// (/api/portfolio_smart, portfolio/portfolio_smart.py): Sell NOW! (red), Good Sell (orange), Hold (grey, faded).
//   * Only paid-for copies show; a note counts the unboxed and unknown ones it hides, and the
//     "Show unboxed & unknown" chip (off by default, remembered on this device) shows them.
//   * Sort: strongest call first (default), profit £, profit %, worth, name. 24 a shelf, then Show more.
//   * A card is Moves' card: click or tap opens the item's chart.
'use strict';

(function () {
  const M = window.Moves;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const SORTS = [['strength', 'Strongest call'], ['money', 'Profit (£)'], ['pct', 'Profit (%)'], ['worth', 'Most worth'], ['name', 'Name']];
  const SHELVES = [
    ['now', 'Sell window', 'ti-flame', 'A Sell call, 20% or more over its usual price, and its sales starting to turn down.'],
    ['good', 'Watch', 'ti-trending-up', 'The other Sell calls.'],
    ['hold', 'Hold', 'ti-hourglass', 'Everything else, with the reason beside it.']];
  const KEY = 'pfsmart.state';
  const PAGE = 24;
  const WEARS = {FN: 'Factory New', MW: 'Minimal Wear', FT: 'Field-Tested', WW: 'Well-Worn', BS: 'Battle-Scarred'};


  // the item's price graph, the last 7 days drawn thicker, an end dot (css/portfolio-smart.css)
  function spark(pts) {
    if (!pts || pts.length < 2) return '';
    const w = 160, h = 36, t0 = pts[0][0], t1 = pts[pts.length - 1][0] || t0 + 1;
    const ps = pts.map(p => p[1]), lo = Math.min(...ps), hi = Math.max(...ps);
    const x = t => 2 + (t1 > t0 ? (t - t0) / (t1 - t0) : .5) * (w - 4), y = p => 3 + (hi > lo ? (hi - p) / (hi - lo) : .5) * (h - 6);
    const cut = t1 - 7 * 86400;
    let d = '', d7 = '';
    pts.forEach((p, i) => {
      const seg = (i ? `H${x(p[0]).toFixed(1)}V` : `M${x(p[0]).toFixed(1)},`) + y(p[1]).toFixed(1);
      d += seg;
      if (p[0] >= cut) d7 += (d7 ? seg : `M${x(pts[Math.max(0, i - 1)][0]).toFixed(1)},${y(pts[Math.max(0, i - 1)][1]).toFixed(1)}` + seg);
    });
    const e = pts[pts.length - 1];
    return `<svg class="psm-spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true"><path class="psm-s-all" d="${d}"/><path class="psm-s-7" d="${d7}"/><circle class="psm-s-dot" cx="${x(e[0]).toFixed(1)}" cy="${y(e[1]).toFixed(1)}" r="3"/></svg>`;
  }
  function sellLink(c, cur) {
    const b = c.best;
    if (!b || !/^https:\/\//.test(b.url || '')) return '';
    return `<a class="psm-sell" href="${esc(b.url)}" target="_blank" rel="noopener noreferrer" title="Opens ${esc(b.label)}'s page for this item, where you can list it. Net after its ${b.fee_pct == null ? '' : b.fee_pct + '% '}fee, from the lowest ask.">Sell on ${esc(b.label)} · <b>${M.money(b.net, cur)}</b> net <i class="ti ti-external-link"></i></a>`;
  }
  function card(c, i, shelf, cur, opts) {
    cur = cur || 'GBP';
    const tag = c.wear ? `<span class="mvl-tag" title="${esc(WEARS[c.wear] || c.wear)}">${c.wear}</span>` : '';
    const lock = c.locked ? '<span class="mvl-tag psm-lock" title="Every copy is trade locked">Locked</span>' : '';
    const chip = shelf === 'now' ? '<span class="mvl-tag psm-chip">Sell window</span>' : '';
    // 13 Dec 2026 (owner): the Portfolio's price text. Paid (amber) or, with no cost, Tracked (yellow: the
    // value when the app first tracked it), then Now in green above it or red below; the card tinted the same.
    const t = c.tracked;
    const base = c.paid != null ? {k: 'Paid', amt: c.paid, cls: '', chg: c.profit, pct: c.profit_pct, note: 'on cost'}
      : t ? {k: 'Tracked', amt: t.amount, cls: ' tracked', chg: t.change, pct: t.pct,
        note: t.at ? `since tracked ${new Date(t.at * 1000).toLocaleDateString('en-GB', {day: 'numeric', month: 'short'})}` : 'since tracked'}
      : null;
    const tone = base && base.chg ? (base.chg > 0 ? 'up' : 'down') : 'none';
    const figs = `<span class="pu-figs2 psm-figs">
        <span class="pu-fx"><span class="pu-k">${base ? base.k : 'Paid'}</span>${base
          ? `<span class="pu-then${base.cls}">${M.money(base.amt, cur)}</span>` : '<span class="pu-then none">no cost</span>'}</span>
        <span class="pu-fx"><span class="pu-k">Now</span><span class="pu-v${tone === 'none' ? '' : ' pc-' + tone}">${c.worth != null ? M.money(c.worth, cur) : '—'}</span></span></span>`;
    const profit = base && base.chg != null ? `<span class="psm-profit ${M.tone(base.chg)}">${M.signed(base.chg, cur)} ${base.pct == null ? '' : M.pct(base.pct)} ${base.note}</span>` : '';
    const hid = c.hidden_copies ? `<span class="psm-hid">${c.hidden_copies} unboxed or unknown copies not shown</span>` : '';
    return `<article class="mvl-card psm-card psm-${shelf} pu-cd-${tone}${c.locked ? ' psm-locked' : ''}">
      <button type="button" class="mvl-open" data-psm-k="${shelf}:${i}" aria-label="Open ${esc(c.name)}">
        <span class="mvl-tags">${chip}${tag}${lock}</span>
        <span class="mvl-pic">${opts.pic ? opts.pic(c) : ''}</span>
        <span class="mvl-weapon">${esc(c.weapon || '')}</span>
        <span class="mvl-skin" title="${esc(c.market_hash_name)}">${esc(c.skin && c.weapon ? c.skin : c.name)}</span>
        ${figs}
        <span class="mvl-best">${c.price != null ? `${M.money(c.price, cur)} each on ${esc(c.market || '')}` : 'No price'}</span>
        <span class="psm-why">${esc(c.reason)}</span>
        ${shelf === 'now' ? spark(c.points) : ''}
        <span class="mvl-own"><span>×${c.quantity.toLocaleString('en-GB')} · worth ${M.money(c.worth, cur)}</span>${profit}${hid}</span>
      </button>${shelf === 'now' ? sellLink(c, cur) : ''}</article>`;
  }

  // The shelf above Holdings: only the Sell window items, nothing when there are none.
  function shelf(host, opts) {
    opts = opts || {};
    async function run() {
      try {
        const j = await (await fetch('api/portfolio_smart?limit=6&read=0', {cache: 'no-store'})).json();
        const s = j.ok && j.data.shelves.now;
        if (!s || !s.items.length) { host.hidden = true; host.innerHTML = ''; return; }
        host.hidden = false; host.psmShelf = s.items;
        host.innerHTML = `<h3 class="psm-shelf-h"><i class="ti ti-flame"></i> Sell window <span class="psm-n">${s.total}</span></h3>
          <div class="mvl-grid">${s.items.map((c, i) => card(c, i, 'now', j.data.currency, opts)).join('')}</div>`;
      } catch (e) { host.hidden = true; }
    }
    host.addEventListener('click', e => {
      const b = e.target.closest('button[data-psm-k]');
      if (b && opts.open) opts.open(host.psmShelf[+b.dataset.psmK.split(':')[1]]);
    });
    run();
    return {reload: run};
  }

  function load() {
    try { return JSON.parse(localStorage.getItem(KEY) || '{}') || {}; } catch (e) { return {}; }
  }
  function keep(st) {
    try { localStorage.setItem(KEY, JSON.stringify({sort: st.sort, all: st.all})); } catch (e) { /* not kept */ }
  }

  function mount(host, opts) {
    opts = opts || {};
    const was = load();
    const st = {sort: SORTS.some(s => s[0] === was.sort) ? was.sort : 'strength', all: was.all === true, q: '',
      limit: {now: PAGE, good: PAGE, hold: PAGE}, data: null, err: '', seq: 0, timer: 0};
    host.psm = st;
    host.classList.add('psm');
    host.innerHTML = `<div class="psm-head"><h2 class="psm-title"><i class="ti ti-bolt"></i> Smart</h2>
        <p class="psm-note" id="psmNote"></p></div>
      <div class="k-filters psm-bar">
        <label class="k-find psm-find"><i class="ti ti-search"></i>
          <input type="search" autocomplete="off" data-psm="q" aria-label="Search your items" placeholder="Search your items"></label>
        <select class="k-select" data-psm="sort" aria-label="Sort"></select>
        <button type="button" class="k-chip" data-psm="all" aria-pressed="false"><i class="ti ti-eye"></i> Show unboxed &amp; unknown</button>
      </div>
      <div class="psm-shelves" aria-live="polite"></div>
      <p class="psm-basis"></p>`;
    const $ = s => host.querySelector(s);
    $('[data-psm="sort"]').innerHTML = SORTS.map(s => `<option value="${s[0]}">${s[1]}</option>`).join('');

    function query() {
      const p = new URLSearchParams({sort: st.sort, limit: String(Math.max(st.limit.now, st.limit.good, st.limit.hold)),
        all: st.all ? '1' : '0', q: st.q.trim()});
      return `api/portfolio_smart?${p}`;
    }
    async function run() {
      const seq = ++st.seq;
      host.classList.add('psm-busy');
      try {
        const r = await fetch(query(), {cache: 'no-store'});
        const j = await r.json();
        if (seq !== st.seq) return;
        if (!j.ok) throw new Error(j.error || 'Your items could not be read.');
        st.data = j.data; st.err = '';
      } catch (e) {
        if (seq !== st.seq) return;
        st.err = e.message || 'Your items could not be read.';
      }
      host.classList.remove('psm-busy');
      paint();
    }

    function cardHtml(c, i, shelf) {
      return card(c, i, shelf, st.data && st.data.currency, opts);
    }

    function paint() {
      const d = st.data;
      $('[data-psm="sort"]').value = st.sort;
      const chip = $('[data-psm="all"]');
      chip.setAttribute('aria-pressed', String(st.all));
      if (M && M.hidePop) M.hidePop();
      const box = $('.psm-shelves');
      if (!d) { box.innerHTML = st.err ? `<div class="k-empty"><h2>Not read</h2><p>${esc(st.err)}</p></div>` : ''; return; }
      const h = d.hidden;
      $('#psmNote').textContent = st.all ? 'Showing every copy, including unboxed and unknown ones.'
        : h.copies ? `${h.copies.toLocaleString('en-GB')} unboxed or unknown copies${h.items ? ` (${h.items.toLocaleString('en-GB')} items)` : ''} are worked out but not shown.`
        : 'Only copies you paid for are shown.';
      box.innerHTML = SHELVES.map(([k, title, icon, tip]) => {
        const s = d.shelves[k];
        const cards = s.items.map((c, i) => cardHtml(c, i, k)).join('');
        return `<section class="psm-shelf psm-s-${k}" aria-label="${title}">
          <h3 class="psm-shelf-h" title="${esc(tip)}"><i class="ti ${icon}"></i> ${title} <span class="psm-n">${s.total.toLocaleString('en-GB')}</span></h3>
          ${s.total ? `<div class="mvl-grid">${cards}</div>` : `<p class="psm-empty">${k === 'now' ? 'Nothing to sell right now.' : 'Nothing here.'}</p>`}
          ${s.more ? `<div class="mvl-foot"><span>${s.items.length} of ${s.total.toLocaleString('en-GB')}</span>
            <button class="k-btn k-ghost" type="button" data-psm-more="${k}"><i class="ti ti-chevron-down"></i> Show more</button></div>` : ''}
        </section>`;
      }).join('');
      const when = d.calls_at ? new Date(d.calls_at * 1000).toLocaleString('en-GB', {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'}) : null;
      $('.psm-basis').textContent = `${d.basis} ${when ? `Calls worked out ${when}.` : 'The first calls are still being worked out: Hold shows "No call yet".'} Click an item for its chart.`;
    }

    host.addEventListener('input', e => {
      if (e.target.dataset.psm === 'q') {
        st.q = e.target.value;
        clearTimeout(st.timer); st.timer = setTimeout(() => { st.limit = {now: PAGE, good: PAGE, hold: PAGE}; run(); }, 250);
      }
    });
    host.addEventListener('change', e => {
      if (e.target.dataset.psm === 'sort') { st.sort = e.target.value; keep(st); run(); }
    });
    host.addEventListener('click', e => {
      const b = e.target.closest('button');
      if (!b || !host.contains(b)) return;
      if (b.dataset.psm === 'all') { st.all = !st.all; keep(st); run(); return; }
      if (b.dataset.psmMore) {
        const k = b.dataset.psmMore;
        st.limit[k] += PAGE;
        const max = Math.max(st.limit.now, st.limit.good, st.limit.hold);
        st.limit.now = st.limit.good = st.limit.hold = max;
        run();
        return;
      }
      if (b.dataset.psmK) {
        const [k, i] = b.dataset.psmK.split(':');
        const c = st.data && st.data.shelves[k].items[+i];
        if (c && opts.open) { if (M && M.hidePop) M.hidePop(); opts.open(c); }
      }
    });
    paint();
    run();
    return {reload: run};
  }

  window.PortfolioSmart = {mount, shelf};
})();
