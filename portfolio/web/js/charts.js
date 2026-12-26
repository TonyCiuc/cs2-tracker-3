// Slice 12b: price-history charts, hand-written SVG (no library, no CDN).
// The geometry is chartModel() and the tooltip's words chartTip() in
// model.js (checked by tools/check_model.js); this file only draws them,
// follows the pointer, and fetches /api/history/*. Colours are the page's
// tokens, so light and dark stay consistent.
'use strict';

// Draw one series into `box` (a .chart element). data: {points, currency,
// title}. o (Phase U): {tip(p) -> {title, value, lines}: the read-out's words
// (chartTip by default), big: the Portfolio's 300 px chart (220 on a phone),
// each: y labels as a price each (tenths of a penny when needed)}. Hover, a
// tap or the arrow keys (the chart takes focus) read any day.
function chDraw(box, data, key, o) {
  const opt = o || {};
  const pts = data.points || [];
  const width = Math.max(260, Math.round(box.clientWidth || 600));
  const height = opt.big ? (width < 480 ? 220 : 300) : (width < 480 ? 180 : 220);
  const padL = opt.each ? 64 : 60;
  const m = chartModel(pts, {width, height, padL, padR: 12, padT: 12, padB: 28, key, yTickCount: width < 480 ? 3 : 4,
    xTickCount: width < 480 ? 3 : 5, xTickGap: 64});
  if (m.empty) {
    box.innerHTML = `<div class="chart-empty muted">No prices in this range yet. Each “Update prices” adds a day.</div>`;
    return;
  }
  const cur = data.currency || 'GBP';
  const yLabel = v => opt.each ? eachMoney(v, cur) : money(v, cur).replace(/\.00$/, '');
  const yt = m.yTicks.map(t => `<line class="ch-grid" x1="${padL}" x2="${width - 12}" y1="${t.y}" y2="${t.y}"/>
      <text class="ch-axis" x="${padL - 6}" y="${t.y + 4}" text-anchor="end">${esc(yLabel(t.v))}</text>`).join('');
  const xt = m.xTicks.map((t, k) => `<text class="ch-axis" x="${t.x}" y="${height - 8}" text-anchor="${k === 0 && m.xTicks.length > 1 ? 'start' : k === m.xTicks.length - 1 && m.xTicks.length > 1 ? 'end' : 'middle'}">${esc(t.label)}</text>`).join('');
  const last = m.pts[m.pts.length - 1];
  const dots = (m.pts.length <= 1 ? m.pts : [last]).map(q => `<circle class="ch-dot" cx="${q.x}" cy="${q.y}" r="4"/>`).join('');
  const flags = m.flagged.map(q => `<circle class="ch-flag" cx="${q.x}" cy="${q.y}" r="5"><title>${esc(q.p.flag_reason || 'Flagged')}</title></circle>`).join('');
  // the Changes rework: marks on the line (the item window: when a copy came in or went out), at the
  // nearest day the chart has, only inside its range
  const d0 = dayMs(m.pts[0].p.day), d1 = dayMs(m.pts[m.pts.length - 1].p.day);
  const marks = (opt.marks || []).filter(k => dayMs(k.day) >= d0 - 86400000 && dayMs(k.day) <= d1 + 86400000).map(k => {
    const q = m.pts.reduce((b, x) => Math.abs(dayMs(x.p.day) - dayMs(k.day)) < Math.abs(dayMs(b.p.day) - dayMs(k.day)) ? x : b, m.pts[0]);
    return `<circle class="ch-mark ch-mark-${k.side === 'in' ? 'in' : 'out'}" cx="${q.x}" cy="${q.y}" r="5"><title>${esc(k.title || '')}</title></circle>`;
  }).join('');
  const label = `${data.title || 'Price history'}: ${m.pts.length} day${m.pts.length === 1 ? '' : 's'}, from ${money(m.min, cur)} to ${money(m.max, cur)}`;
  box.innerHTML = `<svg class="ch-svg" viewBox="0 0 ${width} ${height}" width="${width}" height="${height}" role="img" tabindex="0" aria-label="${esc(label)}. Arrow keys read each day.">
      ${yt}
      <path class="ch-area" d="${m.area}"/>
      <path class="ch-line" d="${m.line}"/>
      ${dots}${flags}${marks}
      <line class="ch-cross" x1="0" x2="0" y1="12" y2="${height - 28}" visibility="hidden"/>
      <circle class="ch-hover" r="5" cx="0" cy="0" visibility="hidden"/>
      ${xt}
      <rect class="ch-hit" x="${padL - 8}" y="0" width="${width - padL - 4}" height="${height}" fill="transparent"/>
    </svg><div class="ch-tip" hidden></div>`;
  const svg = box.querySelector('svg'), tip = box.querySelector('.ch-tip');
  const cross = svg.querySelector('.ch-cross'), hov = svg.querySelector('.ch-hover');
  let at = -1;
  const show = (clientX, idx) => {
    const r = svg.getBoundingClientRect();
    const q = m.pts[idx != null ? idx : m.nearest((clientX - r.left) * width / r.width)];
    at = q.i;
    cross.setAttribute('x1', q.x); cross.setAttribute('x2', q.x); cross.setAttribute('visibility', 'visible');
    hov.setAttribute('cx', q.x); hov.setAttribute('cy', q.y); hov.setAttribute('visibility', 'visible');
    hov.classList.toggle('is-flag', !!q.p.flagged);
    const t = opt.tip ? opt.tip(q.p) : chartTip(q.p, cur);
    tip.innerHTML = `<div class="ch-tip-value">${esc(t.value)}</div><div class="ch-tip-title">${esc(t.title)}</div>${t.lines.map(l => `<div class="ch-tip-line${l.startsWith('Flagged') ? ' ch-tip-flag' : ''}">${esc(l)}</div>`).join('')}`;
    tip.hidden = false;
    const bw = box.clientWidth;
    tip.classList.toggle('ch-tip-below', bw < 480);         // a phone: a readout under the chart, never over the line
    if (bw < 480) { tip.style.left = ''; tip.style.top = ''; return; }
    const px = q.x * r.width / width, py = q.y * r.height / height, tw = tip.offsetWidth, th = tip.offsetHeight;
    tip.style.left = Math.max(0, Math.min(bw - tw, px - tw / 2)) + 'px';
    tip.style.top = (py - th - 12 >= 0 ? py - th - 12 : py + 14) + 'px';
  };
  const hide = () => { at = -1; tip.hidden = true; cross.setAttribute('visibility', 'hidden'); hov.setAttribute('visibility', 'hidden'); };
  svg.addEventListener('pointermove', e => show(e.clientX));
  svg.addEventListener('pointerdown', e => show(e.clientX));
  svg.addEventListener('pointerleave', e => { if (e.pointerType === 'mouse') hide(); });
  svg.addEventListener('blur', hide);
  svg.addEventListener('keydown', e => {
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      e.preventDefault();
      const n = m.pts.length - 1;
      show(null, at < 0 ? n : Math.max(0, Math.min(n, at + (e.key === 'ArrowRight' ? 1 : -1))));
    } else if (e.key === 'Escape') hide();
  });
  box.chShow = i => show(null, i);
  box.chLast = () => m.pts.length - 1;
}
window.chDraw = chDraw;

// ── One holding's price chart (a dialog) ─────────────────────────────────
let chHolding = null;     // {id, source, name}
async function chOpenHolding(h, source) {
  chHolding = {id: h.id, source, name: h.market_hash_name, h, d: null};
  let modal = $('#chModal');
  if (!modal) {
    document.body.insertAdjacentHTML('beforeend', `<div class="k-dialog k-side" id="chModal" hidden role="dialog" aria-modal="true" aria-labelledby="phTitle">
      <div class="k-dialog-box ch-modal-box"><div class="ch-head"><h2 id="phTitle"></h2><button class="btn btn-ghost btn-sm" data-ch-close="1">Close</button></div><div id="phBody"></div></div></div>`);
    modal = $('#chModal');
  }
  if (modal.hidden) history.pushState({chModal: 1}, '');
  modal.hidden = false;
  await chRenderHolding();
  const close = modal.querySelector('[data-ch-close]');
  if (close) close.focus();
}

// Phase U: the item window leads with what your copies are worth after fees,
// what you paid and the profit; then where to sell, the price chart, and the
// details (float, pattern, bought, origin, tokens, asset ids) folded away.
// 21 Oct 2026 (owner): the chart shows one marketplace at a time (your primary
// first; its logos switch it, as does picking a row in Where to sell), with
// what you paid, your buys and sales, the change, the high and the low
// (js/mkstrip.js, /api/item_chart).
async function chRenderHolding() {
  const c = chHolding, body = $('#phBody');
  $('#phTitle').textContent = c.name;
  body.innerHTML = `<div class="ph-top" id="chTop">${chTopHtml(c)}</div>
    <h3 class="pu-h3">Price history</h3><div class="ph-chart" id="chH"></div>
    <h3 class="pu-h3">Where to sell</h3><div id="chPrices" class="ch-prices"><div class="muted">Loading prices…</div></div>
    <h3 class="pu-h3">What each copy cost</h3><div id="chCopies" class="pf-copies"><div class="muted">Loading…</div></div>
    <details class="ph-details"><summary>Details</summary>${chLeadHtml(c)}<div id="chHnotes">${window.pfDetailsFor ? window.pfDetailsFor(c.h) : ''}</div></details>
    <div class="ph-hide" id="chHide">${chHideHtml(c)}</div>`;
  chRenderPrices(c);
  if (window.pfCopiesRender) window.pfCopiesRender(c);       // platform step 3: each copy's own cost
  chChart(c);
}
function chChart(c) {
  const box = $('#chH');
  if (!box || !window.MK) return;
  box.mkcState = {...(box.mkcState || {}), source: c.source === 'best' ? '' : c.source};
  MK.itemChart(box, {holding: c.id}, {onSource: id => {
    if (chHolding !== c) return;
    c.source = id;
    chRenderLead(c);
    chMarkSource(c);
  }});
}
// the row of Where to sell for the marketplace shown, marked
function chMarkSource(c) {
  document.querySelectorAll('#chPrices [data-ch-src]').forEach(b => {
    const on = b.dataset.chSrc === c.source;
    b.setAttribute('aria-pressed', on);
    const tr = b.closest('tr');
    if (tr) tr.classList.toggle('ch-current', on);
  });
}

// v1.4 (owner): the item window opens with the same lead figures as its row
// (price, float, date of purchase, cost, P/L) and its own 7/30/90 sparkline
// toggle. v1.4.1 (owner): those figures come from the same
// /api/holding/prices read as the per-marketplace table (itemLead in
// model.js), so the two always match; until that read is back the list's
// figures show, marked "loading".
let chSparkDays = null;
function chSparkBox(c) {
  const days = chSparkDays || 30;
  const L = itemLead(c.h, c.d, c.source);
  const opt = L.spark ? {w: 150, h: 34, series: L.spark.series, until: L.spark.until} : {w: 150, h: 34};
  return `<div class="k-seg sk-range" role="group" aria-label="This item's trend over">${[7, 30, 90].map(d =>
    `<button type="button" data-ch-spark="${d}" aria-pressed="${d === days}">${d} d</button>`).join('')}</div>
    ${window.pfSparkHtml ? window.pfSparkHtml(c.name, days, opt) : ''}`;
}
function chSourceTitle(c) {
  return itemSourceTitle(c.d, c.source);
}
function chTopHtml(c) {
  const L = itemLead(c.h, c.d, c.source), h = L.h;
  const cur = (h.value && h.value.currency) || (c.d && c.d.currency) || 'GBP';
  const q = h.quantity || 0;
  // platform step 1: paid is the copies that have a cost (cost_known), as the server works it out
  const worth = h.net_each != null ? h.net_each * q : null,
    paid = h.invested != null ? h.invested : h.buy_price != null ? h.buy_price * (h.cost_known != null ? h.cost_known : q) : null;
  return `${h.icon ? `<img class="ph-pic" src="${esc(h.icon)}/96fx72f" alt="">` : ''}<div class="ph-figs${L.loading ? ' is-loading' : ''}" aria-live="polite">
    <div class="ph-worth">${worth != null ? esc(money(worth, cur)) : 'No price yet'}</div>
    <div class="muted">${q > 1 ? `your ${q.toLocaleString('en-GB')} · ` : ''}after fees, at ${esc(itemOpenTitle(c.h, c.d, c.source))}${L.loading ? ' · reading…' : ''}</div>
    ${paid == null && h.baseline && h.baseline.kind === 'seen' && h.baseline.amount != null
      // 13 Dec 2026 (owner): no cost -> the value when the app first tracked it, in the tracked yellow
      ? `<div class="pu-pp"><span class="pu-ppb"><span class="pu-k">Tracked${h.baseline.at ? ` since ${esc(new Date(h.baseline.at * 1000).toLocaleDateString('en-GB', {day: 'numeric', month: 'short', year: 'numeric'}))}` : ''}</span><b class="pu-tracked-amt">${esc(money(h.baseline.amount, cur))}</b></span>`
      : `<div class="pu-pp"><span class="pu-ppb"><span class="pu-k">Paid</span><b class="pu-paid-amt">${paid != null ? esc(money(paid, h.buy_currency || 'GBP')) : '—'}</b></span>`}
      ${h.pl == null && paid == null && h.baseline && h.baseline.kind === 'seen' && h.baseline.change != null
        ? `<span class="pu-ppb"><span class="pu-k">Since tracked</span><b class="${toneOf(h.baseline.change)}">${esc(signedMoney(h.baseline.change, cur))}${h.baseline.pct != null ? ` (${esc(pctText(h.baseline.pct))})` : ''}</b></span></div>`
        : `<span class="pu-ppb"><span class="pu-k">Profit</span><b class="${toneOf(h.pl)}">${h.pl != null ? esc(signedMoney(h.pl, cur)) : '—'}${h.pct != null ? ` (${esc(pctText(h.pct))})` : ''}</b></span></div>`}
    ${window.pfTokenPill ? window.pfTokenPill(h) : ''}</div>`;
}
function chLeadInner(c) {
  if (chSparkDays == null) { try { chSparkDays = +localStorage.getItem('pf.spark') || 30; } catch (e) { chSparkDays = 30; } }
  const L = itemLead(c.h, c.d, c.source);
  const cur = (L.h.value && L.h.value.currency) || (c.d && c.d.currency) || 'GBP';
  const head = `<div class="muted ch-sub ph-lead-head" aria-live="polite">${L.loading
    ? '<span class="pill">loading…</span> figures from the list, being re-read'
    : `Figures on ${esc(chSourceTitle(c))}, read just now (as in Where to sell, above)`}</div>`;
  return `${head}<div class="ph-lead-row${L.loading ? ' is-loading' : ''}"><div class="sk-figs">${window.pfLeadHtml(L.h, cur)}</div><div class="ph-spark" id="chSpark">${chSparkBox(c)}</div></div>`;
}
// Phase V: hide the item from the Portfolio list (every account), or show it again.
function chHideHtml(c) {
  if (!window.pfHiddenNow) return '';
  const on = window.pfHiddenNow(c.name);
  return `<button type="button" class="btn btn-ghost btn-sm" data-pf-hide="${esc(c.name)}" data-pf-on="${on ? 0 : 1}">${on ? 'Show it in the Portfolio list again' : 'Hide from the Portfolio list'}</button>
    <span class="muted">${on ? 'Hidden from the Portfolio list.' : 'Only the list: it stays in your Portfolio.'}</span>`;
}
window.chHideSync = () => { const b = document.getElementById('chHide'); if (b && chHolding) b.innerHTML = chHideHtml(chHolding); };
// platform step 3: a copy's cost changed in the window: its figures follow
window.chUpdateHolding = h => {             // a cost changed: the lead figures and the chart's paid line
  if (chHolding && chHolding.id === h.id) { chHolding.h = h; chRenderLead(chHolding); chRenderPrices(chHolding); chChart(chHolding); }
};

function chLeadHtml(c) {
  if (!window.pfLeadHtml) return '';
  return `<div class="ph-lead" id="chLead">${chLeadInner(c)}</div>`;
}
function chRenderLead(c) {
  if (chHolding !== c) return;
  const el = document.getElementById('chLead'), top = document.getElementById('chTop');
  if (el && window.pfLeadHtml) el.innerHTML = chLeadInner(c);
  if (top) top.innerHTML = chTopHtml(c);
}
document.addEventListener('click', e => {
  const b = e.target.closest('[data-ch-spark]');
  if (!b || !chHolding) return;
  chSparkDays = +b.dataset.chSpark;
  const box = document.getElementById('chSpark');
  if (box) box.innerHTML = chSparkBox(chHolding);
});

// v1.2 step 4 (Q4): this item's price on every marketplace, above the chart.
// The best after-fees price is marked; sources with no price say why.
async function chRenderPrices(c) {
  const el = $('#chPrices');
  if (!el) return;
  let d;
  try { d = (await api(`/api/holding/prices?id=${c.id}`)).data; } catch (e) { el.innerHTML = `<div class="notice bad">${esc(e.message)}</div>`; return; }
  if (!$('#chPrices') || chHolding !== c) return;
  c.d = d;                      // v1.4.1: the top figures from this same read
  chRenderLead(c);
  const t = pfPriceTable(d, Date.now() / 1000);
  // v1.4: the marketplace, its price and after-fees figure lead; how it was
  // priced, the rate and the notes go under "More details" (nothing dropped).
  const row = r => {
    const more = [r.sub, r.note, r.undocumented ? 'Not officially documented by this marketplace.' : null].filter(Boolean);
    return `<tr class="${r.best ? 'ch-best' : ''}${r.source === c.source ? ' ch-current' : ''}">
      <td><button class="h-name-btn" data-ch-src="${esc(r.source)}" aria-pressed="${r.source === c.source}" title="Show this marketplace's figures at the top"><strong>${esc(r.title)}</strong></button>${r.best ? ' <span class="pill pill-ok">best after fees</span>' : ''}${r.walletOnly ? ' <span class="pill" title="Steam wallet credit only (can’t be withdrawn)">wallet credit only</span>' : ''}${r.flagged ? ` <span class="pill pill-warn">${r.flagged} flag${r.flagged === 1 ? '' : 's'}</span>` : ''}
        <div class="muted ch-sub">${esc(r.when)}</div>${more.length ? `<details class="sk-more ch-pmore"><summary>More details</summary><div class="muted ch-sub">${more.map(esc).join('<br>')}</div></details>` : ''}</td>
      <td class="num">${esc(r.price)}</td><td class="num">${esc(r.net)}</td><td class="num ${r.plCls}">${esc(r.pl)}</td></tr>`;
  };
  el.innerHTML = (t.priced.length ? `<div class="ch-prices-wrap"><table class="ch-prices-table"><caption class="muted">Price on each marketplace, per item${d.quantity > 1 ? ` (P/L for the ${d.quantity} you hold)` : ''}</caption>
      <thead><tr><th>Marketplace</th><th class="num">Price</th><th class="num">After fees</th><th class="num">P/L</th></tr></thead>
      <tbody>${t.priced.map(row).join('')}</tbody></table></div>` : '<div class="muted">No marketplace has a price for this item yet.</div>')
    + (t.missing.length ? `<ul class="ch-missing muted">${t.missing.map(m => `<li><strong>${esc(m.title)}:</strong> ${esc(m.why)}</li>`).join('')}</ul>` : '');
}

// v1.4.1: picking a marketplace in the table re-reads (one local request) and
// shows that marketplace's figures at the top, from the same read as the table.
document.addEventListener('click', e => {
  const b = e.target.closest('[data-ch-src]');
  if (!b || !chHolding) return;
  const c = chHolding;
  c.source = b.dataset.chSrc;
  c.d = null;
  chRenderLead(c);
  const box = document.getElementById('chH');
  if (box && box.mkcState) { box.mkcState.source = c.source; chChart(c); }
  const el = document.getElementById('chPrices');
  if (el) el.insertAdjacentHTML('afterbegin', '<div class="muted">Re-reading prices…</div>');
  chRenderPrices(c);
});

// UI redesign 2, step 2: one way to close, as in the tracker's item windows:
// Close, a click beside it, Escape, or Back on a phone (opening adds one
// history entry; closing any other way takes it back off).
let chBack = 0;
function chClose() {
  const m = $('#chModal');
  if (!m || m.hidden) return;
  m.hidden = true;
  if (history.state && history.state.chModal) { chBack++; history.back(); }
}
document.addEventListener('click', e => {
  const t = e.target.closest('[data-ch-close]');
  if (!t) {
    const m = $('#chModal');
    if (m && !m.hidden && e.target === m) chClose();
    return;
  }
  chClose();
});
document.addEventListener('keydown', e => {
  const m = $('#chModal');
  if (e.key === 'Escape' && m && !m.hidden) chClose();
});
window.addEventListener('popstate', () => {
  if (chBack > 0) { chBack--; return; }
  const m = $('#chModal');
  if (m && !m.hidden) m.hidden = true;
});

window.chOpenHolding = chOpenHolding;
