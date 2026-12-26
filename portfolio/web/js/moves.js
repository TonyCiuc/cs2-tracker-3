// Price moves (owner, 5 Nov 2026: "know a lot more details about certain items
// going up in price, knowing the time and date when they went up, showing
// small graphs if I hover with my mouse on top of the item that's going up or
// down, having 10 items each page"; portfolio/price_moves.py).
// Loaded by the Portfolio (/pf/, its Moves tab) and by the tracker page
// (Home's "Biggest moves" card), so it carries its own helpers and styles
// (css/moves.css), as js/mkstrip.js does.
//   * 24 h / 7 days / 30 days, by money (£) or by %; Rising and Falling,
//     10 a page each (Home: the first 5 of each and "See all").
//   * Each row: its picture, name, the price from -> to, its biggest jump
//     (the step and its time), a small graph, and the move in money (the
//     price change x the copies held) and %. The head names the marketplace
//     and its newest read, so a phone (no hover) has both too.
//   * Hover (or keyboard focus) on a row: a bigger graph of every price read
//     in the span, the jump marked, with its times. A finger sees the row's
//     own small graph and times; tapping opens the item, as a click does.
'use strict';

(function () {
  const BASE = location.pathname.startsWith('/pf/') ? '' : '/pf/';
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const money = (v, cur) => {
    if (v == null) return '—';
    const small = v !== 0 && Math.abs(v) < 0.1;
    try {
      return new Intl.NumberFormat('en-GB', {style: 'currency', currency: cur || 'GBP', minimumFractionDigits: 2,
        maximumFractionDigits: small ? 3 : 2}).format(v);
    } catch (e) { return `${v.toFixed(2)} ${cur || ''}`.trim(); }
  };
  const signed = (v, cur) => v == null ? '—' : (v > 0 ? '+' : v < 0 ? '−' : '') + money(Math.abs(v), cur);
  const pct = v => v == null ? '' : `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toLocaleString('en-GB', {maximumFractionDigits: 1})}%`;
  const tone = v => !v ? '' : v > 0 ? 'pm-up' : 'pm-down';
  // "18:50 Tue 4 Nov" in this browser's own time
  const when = ts => {
    const d = new Date(ts * 1000);
    return `${d.toLocaleTimeString('en-GB', {hour: '2-digit', minute: '2-digit'})} ${
      d.toLocaleDateString('en-GB', {weekday: 'short', day: 'numeric', month: 'short'})}`;
  };
  const SPANS = [['24h', '24 h'], ['7d', '7 days'], ['30d', '30 days']];
  const COMPACT = 5;
  const SORTS = [['money', '£', 'Sort by the move in money'], ['pct', '%', 'Sort by the move in percent']];
  function store(k, v) {
    try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { /* not kept */ }
    return null;
  }

  // ── the graphs ────────────────────────────────────────────────────────
  // pts [[ts, price]...] oldest first; the jump's step drawn on top in the move's colour
  function graph(it, w, h, big) {
    const pts = it.points || [];
    if (pts.length < 2) return '';
    const pad = big ? {l: 4, r: 4, t: 10, b: 10} : {l: 1, r: 1, t: 2, b: 2};
    const t0 = pts[0][0], t1 = pts[pts.length - 1][0] || t0 + 1;
    const ps = pts.map(p => p[1]), lo = Math.min(...ps), hi = Math.max(...ps);
    const x = t => pad.l + (t1 > t0 ? (t - t0) / (t1 - t0) : 0.5) * (w - pad.l - pad.r);
    const y = p => pad.t + (hi > lo ? (hi - p) / (hi - lo) : 0.5) * (h - pad.t - pad.b);
    // a price holds until the next read: steps, never a made-up slope between reads
    let d = `M${x(pts[0][0]).toFixed(1)},${y(pts[0][1]).toFixed(1)}`;
    for (let i = 1; i < pts.length; i++) d += `H${x(pts[i][0]).toFixed(1)}V${y(pts[i][1]).toFixed(1)}`;
    let jump = '';
    const j = it.jump;
    if (j) {
      const k = pts.findIndex(p => p[0] === j.ts);
      if (k > 0) {
        const jx = x(pts[k][0]);
        jump = `<path class="pm-g-jump" d="M${jx.toFixed(1)},${y(pts[k - 1][1]).toFixed(1)}V${y(pts[k][1]).toFixed(1)}"/>`
          + (big ? `<circle class="pm-g-dot" cx="${jx.toFixed(1)}" cy="${y(pts[k][1]).toFixed(1)}" r="3.5"/>` : '');
      }
    }
    const area = big ? `<path class="pm-g-area" d="${d}V${h - pad.b}H${x(pts[0][0]).toFixed(1)}Z"/>` : '';
    return `<svg class="pm-g ${tone(it.amount)}${big ? ' pm-g-big' : ''}" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" aria-hidden="true">
      ${area}<path class="pm-g-line" d="${d}"/>${jump}</svg>`;
  }

  function popHtml(it, cur, market) {
    const pts = it.points || [], j = it.jump;
    const ps = pts.map(p => p[1]);
    return `<div class="pm-pop-n">${esc(it.name)}${it.quantity > 1 ? ` <span class="pm-dim">×${it.quantity.toLocaleString('en-GB')}</span>` : ''}</div>
      <div class="pm-pop-big ${tone(it.amount)}">${signed(it.amount, cur)} <span>${pct(it.pct)}</span></div>
      ${graph(it, 280, 110, true)}
      <div class="pm-pop-ax"><span>${pts.length ? esc(when(pts[0][0])) : ''}</span><span>${pts.length ? esc(when(pts[pts.length - 1][0])) : ''}</span></div>
      <dl class="pm-pop-kv">
        <dt>Price</dt><dd>${money(it.from_price, cur)} → ${money(it.to_price, cur)} on ${esc(market)}</dd>
        ${j ? `<dt>Biggest jump</dt><dd><span class="${tone(it.amount)}">${money(j.from, cur)} → ${money(j.to, cur)} (${pct(j.pct)})</span>,
          seen at <b>${esc(when(j.ts))}</b>${j.prev_ts ? `; the read before was ${esc(when(j.prev_ts))}` : ''}</dd>` : ''}
        ${ps.length ? `<dt>High, low</dt><dd>${money(Math.max(...ps), cur)}, ${money(Math.min(...ps), cur)}</dd>` : ''}
        <dt>Reads</dt><dd>${it.reads} in this span, the last at ${esc(when(it.last_ts))}</dd>
        <dt>Worth</dt><dd>${money(it.worth, cur)} after fees${it.quantity > 1 ? ` (${it.quantity.toLocaleString('en-GB')} copies)` : ''}</dd>
      </dl>`;
  }

  // ── one list on the page ─────────────────────────────────────────────
  // opts: {compact, pic(it) -> html, open(it), seeAll(), steamid() -> id | null, after()}
  function mount(host, opts) {
    opts = opts || {};
    const st = {span: SPANS.some(s => s[0] === store('pm.span')) ? store('pm.span') : '24h',
      sort: store('pm.sort') === 'pct' ? 'pct' : 'money', up: 1, down: 1, data: null, err: '', seq: 0, busy: false};
    host.pm = st;
    host.classList.add('pm');
    if (opts.compact) host.classList.add('pm-compact');

    async function load() {
      const seq = ++st.seq;
      st.busy = true;
      paint();
      const q = new URLSearchParams({span: st.span, sort: st.sort, up_page: st.up, down_page: st.down});
      const sid = opts.steamid && opts.steamid();
      if (sid) q.set('steamid', sid);
      try {
        const r = await fetch(`${BASE}api/price_moves?${q}`, {cache: 'no-store'});
        const j = await r.json();
        if (seq !== st.seq) return;
        if (!j.ok) throw new Error(j.error || 'The moves could not be read.');
        st.data = j.data; st.err = '';
        st.up = j.data.up.page; st.down = j.data.down.page;
        // 20 Nov 2026 (stage 6): the list saved before a restart ("updating"): ask again until the new one is in
        clearTimeout(st.updT);
        if (j.data.updating) st.updT = setTimeout(() => { if (host.isConnected && st.data && st.data.updating) load(); }, 15000);
      } catch (e) {
        if (seq !== st.seq) return;
        st.err = e.message || 'The moves could not be read.';
      }
      st.busy = false;
      paint();
    }

    function rowHtml(it, dir, k, cur) {
      const j = it.jump;
      return `<li><button type="button" class="pm-row" data-pm-dir="${dir}" data-pm-k="${k}">
        <span class="pm-pic">${opts.pic ? opts.pic(it) : ''}</span>
        <span class="pm-id"><span class="pm-nm">${esc(it.name)}${it.quantity > 1 ? ` <span class="pm-dim">×${it.quantity.toLocaleString('en-GB')}</span>` : ''}</span>
          <span class="pm-sub"><span>${money(it.from_price, cur)} → ${money(it.to_price, cur)}</span>${j ? `<span class="pm-when">${
            signed(j.to - j.from, cur)} at ${esc(when(j.ts))}</span>` : ''}</span></span>
        ${graph(it, 72, 28, false)}
        <span class="pm-fig ${tone(it.amount)}"><span class="pm-amt">${signed(it.amount, cur)}</span><span class="pm-pct">${pct(it.pct)}</span></span>
      </button></li>`;
    }

    // Home's card shows the first COMPACT of each list; the Moves tab the whole page (10)
    const shown = page => (opts.compact ? page.items.slice(0, COMPACT) : page.items);

    function colHtml(dir, title, page, cur) {
      const items = shown(page);
      const pager = opts.compact || page.pages < 2 ? '' : `<nav class="pm-pager" aria-label="${title} pages">
        <button type="button" class="pm-pg" data-pm-page="${dir}:${page.page - 1}" ${page.page <= 1 ? 'disabled' : ''} aria-label="Previous ${title.toLowerCase()} page"><i class="ti ti-chevron-left"></i></button>
        <span class="pm-pg-n">Page ${page.page} of ${page.pages}</span>
        <button type="button" class="pm-pg" data-pm-page="${dir}:${page.page + 1}" ${page.page >= page.pages ? 'disabled' : ''} aria-label="Next ${title.toLowerCase()} page"><i class="ti ti-chevron-right"></i></button></nav>`;
      const first = (page.page - 1) * (st.data.per_page || 10) + 1;
      return `<section class="pm-col" aria-label="${title}">
        <h3 class="pm-h ${dir === 'up' ? 'pm-up' : 'pm-down'}"><i class="ti ${dir === 'up' ? 'ti-trending-up' : 'ti-trending-down'}"></i> ${title}
          <span class="pm-dim">${page.total.toLocaleString('en-GB')}${page.total && !opts.compact ? `, ${first}–${first + items.length - 1} shown` : ''}</span></h3>
        ${items.length ? `<ol class="pm-list">${items.map((it, k) => rowHtml(it, dir, k, cur)).join('')}</ol>`
          : `<p class="pm-none">Nothing ${dir === 'up' ? 'rose' : 'fell'} in this span.</p>`}
        ${pager}</section>`;
    }

    function paint() {
      hidePop();
      const d = st.data;
      const chips = `<div class="pm-chips" role="group" aria-label="Over">${SPANS.map(([k, l]) =>
        `<button type="button" class="pm-chip" data-pm-span="${k}" aria-pressed="${st.span === k}">${l}</button>`).join('')}</div>
        <div class="pm-chips" role="group" aria-label="Sort by">${SORTS.map(([k, l, t]) =>
        `<button type="button" class="pm-chip" data-pm-sort="${k}" aria-pressed="${st.sort === k}" title="${t}" aria-label="${t}">${l}</button>`).join('')}</div>`;
      let body;
      if (st.err && !d) body = `<p class="pm-none">${esc(st.err)}</p>`;
      else if (!d) body = '<p class="pm-none">Reading your price moves…</p>';
      else {
        const cur = d.currency || 'GBP';
        body = `<div class="pm-cols">${colHtml('up', 'Rising', d.up, cur)}${colHtml('down', 'Falling', d.down, cur)}</div>
          ${st.err ? `<p class="pm-none">${esc(st.err)}</p>` : ''}
          <p class="pm-basis">${esc(d.basis)} Times are when the price was read${opts.compact ? '' : ': it changed between that read and the one before'}.</p>
          ${opts.compact && opts.seeAll ? `<button type="button" class="pm-all" data-pm-all="1">See all ${
            (d.up.total + d.down.total).toLocaleString('en-GB')} moves <i class="ti ti-arrow-right"></i></button>` : ''}`;
      }
      const on = d ? `<p class="pm-on">Prices on ${esc(d.market)}${d.last_read_ts ? `, the newest read at ${esc(when(d.last_read_ts))}` : ''}</p>${
        d.updating ? '<p class="pm-on" role="status">Updating… this is the list saved before the app restarted. The new one replaces it in a minute or two.</p>' : ''}` : '';
      host.innerHTML = `<div class="pm-head"><div>${opts.title || ''}${on}</div><div class="pm-ctl">${chips}</div></div>
        <div class="pm-body${st.busy ? ' pm-busy' : ''}" aria-busy="${st.busy}">${body}</div>`;
      if (opts.after) opts.after();
    }

    function item(btn) {
      const d = st.data, dir = btn.dataset.pmDir, k = +btn.dataset.pmK;
      return d && d[dir] && shown(d[dir])[k];
    }

    host.addEventListener('click', e => {
      const b = e.target.closest('button');
      if (!b || !host.contains(b)) return;
      if (b.dataset.pmSpan) { st.span = b.dataset.pmSpan; store('pm.span', st.span); st.up = st.down = 1; return load(); }
      if (b.dataset.pmSort) { st.sort = b.dataset.pmSort; store('pm.sort', st.sort); st.up = st.down = 1; return load(); }
      if (b.dataset.pmPage) {
        const [dir, n] = b.dataset.pmPage.split(':');
        st[dir] = +n;
        load().then(() => { const c = host.querySelector(`[data-pm-page^="${dir}:"]`); if (c && c.closest('.pm-col')) c.closest('.pm-col').scrollIntoView({block: 'nearest'}); });
        return;
      }
      if (b.dataset.pmAll) { if (opts.seeAll) opts.seeAll(); return; }
      if (b.classList.contains('pm-row')) { const it = item(b); if (it && opts.open) { hidePop(); opts.open(it); } }
    });
    // the bigger graph: a mouse over a row, or a row with keyboard focus
    host.addEventListener('pointerover', e => {
      if (e.pointerType !== 'mouse') return;
      const b = e.target.closest('.pm-row');
      if (b && host.contains(b)) showPop(b);
    });
    host.addEventListener('pointerout', e => {
      const b = e.target.closest('.pm-row');
      if (b && !b.contains(e.relatedTarget)) hidePop();
    });
    host.addEventListener('focusin', e => { const b = e.target.closest('.pm-row'); if (b && b.matches(':focus-visible')) showPop(b); });
    host.addEventListener('focusout', () => hidePop());

    function showPop(btn) {
      const it = item(btn), d = st.data;
      if (!it) return;
      const pop = popEl();
      pop.innerHTML = popHtml(it, d.currency || 'GBP', d.market || 'your primary marketplace');
      pop.hidden = false;
      const r = btn.getBoundingClientRect(), pw = pop.offsetWidth, ph = pop.offsetHeight;
      const vw = document.documentElement.clientWidth, vh = document.documentElement.clientHeight;
      let left, top;
      if (r.right + 8 + pw <= vw - 8) { left = r.right + 8; top = r.top + r.height / 2 - ph / 2; }       // beside it, right
      else if (r.left - 8 - pw >= 8) { left = r.left - 8 - pw; top = r.top + r.height / 2 - ph / 2; }    // or left
      else {                                                                                              // else under (or over) it
        left = Math.max(8, Math.min(vw - pw - 8, r.left));
        top = r.bottom + 6 + ph <= vh - 8 ? r.bottom + 6 : r.top - 6 - ph;
      }
      pop.style.left = `${Math.round(left)}px`;
      pop.style.top = `${Math.round(Math.max(8, Math.min(vh - ph - 8, top)))}px`;
    }

    load();
    return {reload: load, state: st};
  }

  let POP = null;
  function popEl() {
    if (!POP) {
      POP = document.createElement('div');
      POP.className = 'pm-pop';
      POP.setAttribute('role', 'tooltip');
      POP.hidden = true;
      document.body.appendChild(POP);
    }
    return POP;
  }
  function hidePop() { if (POP) POP.hidden = true; }
  window.addEventListener('scroll', hidePop, true);
  document.addEventListener('keydown', e => { if (e.key === 'Escape') hidePop(); });

  // 22 Nov 2026: the Moves tab's cards (js/moves-list.js) draw the same graphs and hover window
  window.Moves = {mount, hidePop, graph, popHtml, popEl, money, signed, pct, tone, when};
})();
