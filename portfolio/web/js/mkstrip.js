// Marketplace badges and the one-marketplace item chart (owner, 21 Oct 2026;
// portfolio/market_strip.py). Loaded by the Portfolio (/pf/) and by the
// tracker page (Home, Inventory, price history), so it carries its own
// helpers and its own styles (css/mkstrip.css).
//   * Every figure is on your primary marketplace. A row of small logos sits
//     on each item: tapping one shows that ONE marketplace on that row (or the
//     chart); tapping it again goes back to the primary. Never several at once.
//   * The chart: one marketplace's price a day as an area, what you paid each
//     as a dashed line, your buys (dots) and sales (crosses), the change over
//     the range, its high and low. A day with no price is not recorded: the
//     line has a gap (a faint dotted bridge), never a made-up point.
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
  const pct = v => v == null ? '' : `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(1)}%`;
  const tone = v => v == null || Math.abs(v) < 0.005 ? '' : v > 0 ? 'mk-up' : 'mk-down';
  const DAY = 86400000;
  const dayMs = d => Date.UTC(+d.slice(0, 4), +d.slice(5, 7) - 1, +d.slice(8, 10));
  const dayText = (d, long) => new Date(dayMs(d)).toLocaleDateString('en-GB', long
    ? {weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC'}
    : {day: 'numeric', month: 'short', timeZone: 'UTC'});
  const RANGES = [['7d', '7D'], ['30d', '1M'], ['90d', '3M'], ['1y', '1Y'], ['all', 'All']];

  // ── the badges ────────────────────────────────────────────────────────
  function store(k, v) {
    try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { /* not kept */ }
    return null;
  }
  const on = () => store('mk.strip') !== '0';
  function logo(s, size) {
    const z = size || 22;
    return s.logo_url ? `<img class="mk-logo" src="${esc(BASE + s.logo_url)}" alt="" width="${z}" height="${z}" loading="lazy">`
      : `<span class="mk-logo mk-letter" style="--mk-c:${esc(s.color || '#666')};width:${z}px;height:${z}px" aria-hidden="true">${esc(s.letter || '?')}</span>`;
  }
  // sources: market_strip.sources(); o: {key, active (the one shown), has(id) -> bool|null, price(id) -> text|null}
  function badges(sources, o) {
    const opt = o || {};
    const active = opt.active || (sources.find(s => s.primary) || {}).id;
    return `<span class="mks" role="group" aria-label="Marketplaces: tap one to see its price here">${sources.map(s => {
      const has = opt.has ? opt.has(s.id) : s.has_prices;
      const price = opt.price ? opt.price(s.id) : null;
      const why = has === false ? (s.has_prices ? 'no price for this item' : (s.why || 'no prices yet')) : '';
      const tip = `${s.title}${s.primary ? ' (your primary)' : ''}${price ? `: ${price}` : ''}${why ? ` (${why})` : ''}${s.wallet_only ? ' · Steam wallet credit' : ''}`;
      return `<button type="button" class="mks-b${s.primary ? ' pri' : ''}${s.id === active ? ' on' : ''}${has === false ? ' none' : ''}"
        data-mks="${esc(s.id)}"${opt.key != null ? ` data-mks-key="${esc(opt.key)}"` : ''} aria-pressed="${s.id === active}"
        aria-label="${esc(tip)}" title="${esc(tip)}">${logo(s)}</button>`;
    }).join('')}</span>`;
  }
  // One marketplace's figures for a row: [price, net_each, net_total, pl, pct] (market_strip.holdings)
  function rowLine(s, v, cur, qty) {
    if (!v) return `<span class="mk-row-line"><b>${esc(s.title)}</b> <span class="mk-dim">no price for this item${s.has_prices ? '' : ` (${esc(s.why || 'no prices yet')})`}</span></span>`;
    const [price, net, total, pl, p] = v;
    return `<span class="mk-row-line"><b>${esc(s.title)}</b> ${esc(money(price, cur))}${qty > 1 ? ' each' : ''}
      · <span class="mk-dim">after fees</span> ${net != null ? esc(money(qty > 1 ? total : net, cur)) + (qty > 1 ? ` <span class="mk-dim">for ${qty.toLocaleString('en-GB')}</span>` : '') : '—'}
      ${pl != null ? `· <span class="${tone(pl)}">${esc(signed(pl, cur))}${p != null ? ` (${esc(pct(p))})` : ''}</span>` : ''}
      ${s.wallet_only ? '<span class="mk-dim">· wallet credit</span>' : ''}</span>`;
  }

  // ── the chart ─────────────────────────────────────────────────────────
  // d: /api/item_chart; o: {range, onPick(id), onRange(r), title}
  function chart(box, d, o) {
    const opt = o || {};
    const cur = d.currency || 'GBP';
    const src = (d.sources || []).find(s => s.id === d.source) || {id: d.source, title: d.market};
    const st = d.stats;
    const rangeLabel = (RANGES.find(r => r[0] === (opt.range || d.range)) || [0, ''])[1];
    const head = `<div class="mkc-head">
        <div class="mkc-mk">${logo(src, 24)}<b>${esc(src.title || d.market)}</b>${src.primary ? '<span class="mk-pill">primary</span>' : ''}${src.wallet_only ? '<span class="mk-pill">wallet credit</span>' : ''}</div>
        ${st ? `<div class="mkc-big">${esc(money(st.last, cur))}<small>${st.last_net != null ? ` · ${esc(money(st.last_net, cur))} after fees` : ''} · ${esc(dayText(st.last_day))}</small></div>
        <div class="mkc-chg ${tone(st.change)}">${st.change > 0 ? '▲' : st.change < 0 ? '▼' : '■'} ${esc(signed(st.change, cur))}${st.pct != null ? ` (${esc(pct(st.pct))})` : ''}
          <span class="mk-dim">${st.days > 1 ? `since ${esc(dayText(st.first_day))}` : 'one day so far'}${rangeLabel ? ` · ${rangeLabel}` : ''}</span></div>
        <div class="mkc-hl"><span>High <b>${esc(money(st.high, cur))}</b> <span class="mk-dim">${esc(dayText(st.high_day))}</span></span>
          <span>Low <b>${esc(money(st.low, cur))}</b> <span class="mk-dim">${esc(dayText(st.low_day))}</span></span>
          ${d.paid_each != null ? `<span>You paid <b>${esc(money(d.paid_each, cur))}</b> <span class="mk-dim">each</span></span>` : ''}</div>`
        : `<div class="mkc-big mk-dim">No ${esc(src.title || d.market)} prices for this item in this range.</div>`}
      </div>`;
    const ctl = `<div class="mkc-ctl">${badges(d.sources || [], {active: d.source, has: id => {
        const s = (d.sources || []).find(x => x.id === id);
        return s ? (s.has_prices ? !!s.has_line : false) : null;
      }})}
      <span class="mkc-rng" role="group" aria-label="Range">${RANGES.map(([k, l]) =>
        `<button type="button" data-mkc-range="${k}" aria-pressed="${k === (opt.range || d.range)}">${l}</button>`).join('')}</span></div>`;
    box.innerHTML = `<div class="mkc">${head}${ctl}<div class="mkc-plot"></div><div class="mkc-tip" hidden></div>
      <div class="mkc-key mk-dim"><span><i class="mkc-k-line"></i>${esc(src.title || d.market)} price</span>${d.paid_each != null ? '<span><i class="mkc-k-paid"></i>you paid</span>' : ''}
        <span><i class="mkc-k-in"></i>you got one</span><span><i class="mkc-k-out"></i>one left</span><span><i class="mkc-k-gap"></i>not recorded</span></div>
      ${table(d)}${(d.notes || []).map(n => `<div class="mk-dim mkc-note">${esc(n)}</div>`).join('')}</div>`;
    draw(box, d);
    box.querySelectorAll('[data-mkc-range]').forEach(b => b.addEventListener('click', () => opt.onRange && opt.onRange(b.dataset.mkcRange)));
    box.querySelectorAll('.mkc-ctl [data-mks]').forEach(b => b.addEventListener('click', e => {
      e.stopPropagation();
      if (opt.onPick) opt.onPick(b.dataset.mks);
    }));
  }

  function table(d) {
    if (!d.points.length) return '';
    const cur = d.currency || 'GBP';
    return `<details class="mkc-table"><summary class="mk-dim">Show every day as a table</summary><div class="mkc-table-wrap"><table>
      <thead><tr><th>Day</th><th class="num">${esc(d.market)} price</th><th class="num">After fees</th><th>How it was priced</th></tr></thead>
      <tbody>${d.points.slice().reverse().map(p => `<tr><td>${esc(dayText(p.day, true))}</td><td class="num">${esc(money(p.price, cur))}${p.flagged ? ' (flagged)' : ''}</td>
        <td class="num">${esc(money(p.net, cur))}</td><td class="mk-dim">${esc(p.basis || '')}</td></tr>`).join('')}</tbody></table></div></details>`;
  }

  function draw(box, d) {
    const plot = box.querySelector('.mkc-plot'), tip = box.querySelector('.mkc-tip');
    const pts = d.points || [];
    if (!pts.length) { plot.innerHTML = '<div class="mkc-empty mk-dim">No prices in this range. Each day’s price is kept, so the line grows from here.</div>'; return; }
    const cur = d.currency || 'GBP';
    const W = Math.max(280, Math.round(plot.clientWidth || 600)), H = W < 480 ? 200 : 260;
    const padL = 8, padR = W < 480 ? 52 : 60, padT = 14, padB = 26;
    const t0 = dayMs(pts[0].day), t1 = Math.max(dayMs(pts[pts.length - 1].day), t0 + DAY);
    const vals = pts.map(p => p.price).concat(d.paid_each != null ? [d.paid_each] : []);
    let lo = Math.min(...vals), hi = Math.max(...vals);
    if (hi - lo < 1e-9) { lo = lo * 0.9; hi = hi * 1.1 || 1; }
    const pad = (hi - lo) * 0.1;
    lo = Math.max(0, lo - pad); hi += pad;
    const X = t => padL + (t - t0) / (t1 - t0) * (W - padL - padR);
    const Y = v => padT + (1 - (v - lo) / (hi - lo)) * (H - padT - padB);
    const P = pts.map(p => ({p, x: X(dayMs(p.day)), y: Y(p.price)}));
    // solid where days follow on, a gap (dotted bridge) where days are missing
    let line = '', bridge = '', area = '', lone = '', seg = [];
    const flush = () => {
      if (!seg.length) return;
      if (seg.length === 1) lone += `<circle class="mkc-lone" cx="${seg[0].x.toFixed(1)}" cy="${seg[0].y.toFixed(1)}" r="3.5"/>`;
      line += seg.map((q, i) => `${i ? 'L' : 'M'}${q.x.toFixed(1)},${q.y.toFixed(1)}`).join('');
      if (seg.length > 1) area += `M${seg[0].x.toFixed(1)},${(H - padB).toFixed(1)}` + seg.map(q => `L${q.x.toFixed(1)},${q.y.toFixed(1)}`).join('')
        + `L${seg[seg.length - 1].x.toFixed(1)},${(H - padB).toFixed(1)}Z`;
      seg = [];
    };
    P.forEach((q, i) => {
      if (i && dayMs(q.p.day) - dayMs(P[i - 1].p.day) > DAY * 1.5) {
        flush();
        bridge += `M${P[i - 1].x.toFixed(1)},${P[i - 1].y.toFixed(1)}L${q.x.toFixed(1)},${q.y.toFixed(1)}`;
      }
      seg.push(q);
    });
    flush();
    const ticks = 4, yt = [];
    for (let k = 0; k <= ticks; k++) {
      const v = lo + (hi - lo) * k / ticks;
      yt.push(`<line class="mkc-grid" x1="${padL}" x2="${W - padR}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}"/>
        <text class="mkc-axis" x="${W - padR + 6}" y="${(Y(v) + 4).toFixed(1)}">${esc(money(v, cur))}</text>`);
    }
    const nx = W < 480 ? 3 : 5, xt = [];
    for (let k = 0; k < nx; k++) {
      const t = t0 + (t1 - t0) * k / (nx - 1);
      const day = new Date(t).toISOString().slice(0, 10);
      xt.push(`<text class="mkc-axis" x="${X(t).toFixed(1)}" y="${H - 8}" text-anchor="${k === 0 ? 'start' : k === nx - 1 ? 'end' : 'middle'}">${esc(dayText(day))}</text>`);
    }
    const paid = d.paid_each != null ? `<line class="mkc-paid" x1="${padL}" x2="${W - padR}" y1="${Y(d.paid_each).toFixed(1)}" y2="${Y(d.paid_each).toFixed(1)}"/>
      <text class="mkc-paid-t" x="${padL + 4}" y="${(Y(d.paid_each) - 5).toFixed(1)}">paid ${esc(money(d.paid_each, cur))}</text>` : '';
    const byDay = Object.fromEntries(P.map(q => [q.p.day, q]));
    const marks = (d.marks || []).filter(k => dayMs(k.day) >= t0 && dayMs(k.day) <= t1).map(k => {
      const q = byDay[k.day], x = X(dayMs(k.day)), y = q ? q.y : H - padB - 6;
      return k.side === 'in' ? `<circle class="mkc-in" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${k.count > 1 ? 6 : 4.5}"/>`
        : `<path class="mkc-out" d="M${(x - 5).toFixed(1)},${(y - 5).toFixed(1)}l10,10m0,-10l-10,10"/>`;
    }).join('');
    const flags = P.filter(q => q.p.flagged).map(q => `<circle class="mkc-flag" cx="${q.x.toFixed(1)}" cy="${q.y.toFixed(1)}" r="6"/>`).join('');
    const last = P[P.length - 1];
    const st = d.stats || {};
    plot.innerHTML = `<svg class="mkc-svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" tabindex="0"
        aria-label="${esc(`${d.market}: ${pts.length} day${pts.length === 1 ? '' : 's'} of prices, from ${money(st.low, cur)} to ${money(st.high, cur)}. Arrow keys read each day.`)}">
      ${yt.join('')}<path class="mkc-area" d="${area}"/><path class="mkc-bridge" d="${bridge}"/><path class="mkc-line" d="${line}"/>${lone}
      ${paid}${flags}${marks}<circle class="mkc-last" cx="${last.x.toFixed(1)}" cy="${last.y.toFixed(1)}" r="4"/>
      <line class="mkc-cross" x1="0" x2="0" y1="${padT}" y2="${H - padB}" visibility="hidden"/>
      <circle class="mkc-hov" r="5" cx="0" cy="0" visibility="hidden"/>${xt.join('')}
      <rect x="${padL}" y="0" width="${W - padL - padR}" height="${H}" fill="transparent"/></svg>`;
    const svg = plot.querySelector('svg'), cross = svg.querySelector('.mkc-cross'), hov = svg.querySelector('.mkc-hov');
    const markOn = day => (d.marks || []).filter(k => k.day === day);
    let at = -1;
    const show = (clientX, idx) => {
      const r = svg.getBoundingClientRect();
      let i = idx;
      if (i == null) {
        const t = t0 + ((clientX - r.left) * W / r.width - padL) / (W - padL - padR) * (t1 - t0);
        const day = new Date(Math.round(t / DAY) * DAY).toISOString().slice(0, 10);
        i = P.reduce((b, q, k) => Math.abs(dayMs(q.p.day) - t) < Math.abs(dayMs(P[b].p.day) - t) ? k : b, 0);
        if (!byDay[day] && dayMs(day) >= t0 && dayMs(day) <= t1 && Math.abs(dayMs(P[i].p.day) - t) > DAY * 0.75) {
          // a day with no price: said plainly, not drawn
          const x = X(dayMs(day));
          cross.setAttribute('x1', x); cross.setAttribute('x2', x); cross.setAttribute('visibility', 'visible');
          hov.setAttribute('visibility', 'hidden');
          tip.innerHTML = `<div class="mkc-tip-t">${esc(dayText(day, true))}</div><div class="mk-dim">${esc(d.market)}: not recorded that day</div>`
            + markOn(day).map(k => `<div>${esc(markText(k, cur))}</div>`).join('');
          place(x, padT);
          return;
        }
      }
      const q = P[i];
      at = i;
      cross.setAttribute('x1', q.x); cross.setAttribute('x2', q.x); cross.setAttribute('visibility', 'visible');
      hov.setAttribute('cx', q.x); hov.setAttribute('cy', q.y); hov.setAttribute('visibility', 'visible');
      const vsPaid = d.paid_each != null && q.p.net != null ? q.p.net - d.paid_each : null;
      tip.innerHTML = `<div class="mkc-tip-t">${esc(dayText(q.p.day, true))}</div>
        <div class="mkc-tip-v">${esc(money(q.p.price, cur))}</div>
        <div>${q.p.net != null ? `${esc(money(q.p.net, cur))} after fees` : 'no after-fees figure'}</div>
        ${vsPaid != null ? `<div class="${tone(vsPaid)}">${esc(signed(vsPaid, cur))} each against what you paid</div>` : ''}
        <div class="mk-dim">${esc(q.p.basis || '')}${q.p.count > 1 ? ` · ${q.p.count} reads that day (${esc(money(q.p.min, cur))}–${esc(money(q.p.max, cur))})` : ''}</div>
        ${q.p.flagged ? `<div class="mk-down">Flagged: ${esc(q.p.flag_reason || 'may be wrong')}</div>` : ''}
        ${markOn(q.p.day).map(k => `<div>${esc(markText(k, cur))}</div>`).join('')}`;
      place(q.x, q.y);
    };
    const place = (x, y) => {
      tip.hidden = false;
      const bw = box.clientWidth, r = svg.getBoundingClientRect();
      tip.classList.toggle('mkc-tip-below', bw < 480);
      if (bw < 480) { tip.style.left = ''; tip.style.top = ''; return; }
      const pr = plot.getBoundingClientRect(), br = box.getBoundingClientRect();
      const px = x * r.width / W + (pr.left - br.left), py = y * r.height / H + (pr.top - br.top), tw = tip.offsetWidth, th = tip.offsetHeight;
      tip.style.left = Math.max(0, Math.min(bw - tw, px - tw / 2)) + 'px';
      tip.style.top = (py - th - 14 >= pr.top - br.top ? py - th - 14 : py + 16) + 'px';
    };
    const hide = () => { at = -1; tip.hidden = true; cross.setAttribute('visibility', 'hidden'); hov.setAttribute('visibility', 'hidden'); };
    svg.addEventListener('pointermove', e => show(e.clientX));
    svg.addEventListener('pointerdown', e => show(e.clientX));
    svg.addEventListener('pointerleave', e => { if (e.pointerType === 'mouse') hide(); });
    svg.addEventListener('blur', hide);
    svg.addEventListener('keydown', e => {
      if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
        e.preventDefault();
        show(null, at < 0 ? P.length - 1 : Math.max(0, Math.min(P.length - 1, at + (e.key === 'ArrowRight' ? 1 : -1))));
      } else if (e.key === 'Escape') hide();
    });
    box.mkcShow = i => show(null, i);
  }
  function markText(k, cur) {
    const n = k.count > 1 ? ` ×${k.count}` : '';
    return `${k.label || k.kind}${n}${k.each != null ? ` at ${money(k.each, k.currency || cur)}${k.count > 1 ? ' each' : ''}` : ''}`;
  }

  // Load and draw one item's chart into `box`, keeping its own marketplace
  // and range; q: {name} or {holding}. o.onSource(id) hears a switch.
  async function itemChart(box, q, o) {
    const opt = o || {};
    const state = box.mkcState || (box.mkcState = {source: opt.source || '', range: store('mkc.range') || '30d'});
    if (!RANGES.some(r => r[0] === state.range)) state.range = store('mkc.range') || '30d';
    if (!RANGES.some(r => r[0] === state.range)) state.range = '30d';
    const seq = (box.mkcSeq = (box.mkcSeq || 0) + 1);
    const qs = new URLSearchParams({range: state.range});
    if (q.holding != null) qs.set('holding', q.holding); else qs.set('name', q.name);
    if (state.source) qs.set('source', state.source);
    if (!box.querySelector('.mkc')) box.innerHTML = '<div class="mk-dim mkc-empty">Reading this item’s prices…</div>';
    let d;
    try {
      const r = await fetch(`${BASE}api/item_chart?${qs}`, {cache: 'no-store'});
      const j = await r.json();
      if (!j.ok) throw new Error(j.error || 'no answer');
      d = j.data;
    } catch (e) {
      if (seq === box.mkcSeq) box.innerHTML = `<div class="mk-dim mkc-empty">This item’s prices could not be read (${esc(e.message)}).</div>`;
      return;
    }
    if (seq !== box.mkcSeq) return;
    state.source = d.source;
    chart(box, d, {range: state.range,
      onPick: id => {
        const pri = (d.sources.find(s => s.primary) || {}).id;
        state.source = id === state.source && pri ? pri : id;      // tapping the shown one again: back to the primary
        if (opt.onSource) opt.onSource(state.source);
        itemChart(box, q, opt);
      },
      onRange: r => { state.range = r; store('mkc.range', r); itemChart(box, q, opt); }});
  }

  let resizeT = null;
  window.addEventListener('resize', () => {
    clearTimeout(resizeT);
    resizeT = setTimeout(() => document.querySelectorAll('.mkc').forEach(el => {
      const box = el.parentElement;
      if (box && box.mkcState && el.offsetParent) itemChart(box, box.mkcQuery || {}, box.mkcOpt);
    }), 200);
  });

  window.MK = {BASE, esc, money, signed, pct, tone, on, setOn: v => store('mk.strip', v ? '1' : '0'), logo, badges, rowLine, chart,
    itemChart: (box, q, o) => { box.mkcQuery = q; box.mkcOpt = o; return itemChart(box, q, o); }};
})();
