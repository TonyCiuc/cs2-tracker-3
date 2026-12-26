// Portfolio tab (Phase U, 2026-10-12): the first screen a person wants when
// they open an investment portfolio, top to bottom:
//   1. what it is worth (after fees, if you sold today), 2. how it moved
//   since your last look, 3. paid and profit, 4. the trend (a chart you can
//   read any day of), 5. what moved, 6. where the money is, then the
//   holdings list (with a Bulk view). Platform step 4 (20 Oct 2026): nothing
//   waits for an answer any more, so the "needs you" line is gone.
// Every figure comes from /api/portfolio and its `summary`
// (portfolio/summary.py), so Home, the hero, the chart and the rows agree;
// the wording and slicing are model.js's (pfRangePoints, pfAlloc,
// pfListRows, bulkItems...). Price sources, progress and footnotes live in
// Settings, Changes and behind the ⓘ.
'use strict';

let pfFilter = 'all';     // steamid, or 'all' (Phase U: the Portfolio opens on all accounts)
let pfNotice = '';
let pfUpdT = 0;           // the timer that asks again while the figures are the saved ones (stage 6)
let pfData = null;        // the last /api/portfolio reply (with .summary)
let pfCat = 'all';        // the category picked under "Where your money is"
let pfCur = 'GBP';
let pfInfoOpen = false;
let pfShowSmall = false;
const pfStore = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } return null; };
// Slice 9c: the page below the hero shows the Holdings or the Unboxings (the tracker's sidebar picks).
// platform step 3: How you got them (the old Unboxings); 5 Nov 2026: Moves
const pfViewOf = v => (['unboxings', 'howgot'].includes(v) ? 'howgot' : v === 'moves' ? 'moves' : v === 'smart' ? 'smart' : 'holdings');
let pfView = pfViewOf(pfStore('pf.view'));
let pfTokOnly = pfStore('pf.tokens') === '1';
let pfSort = (() => { const v = pfStore('pf.sort2'); return PF_LIST_SORTS.some(s => s[0] === v) ? v : 'value'; })();
let pfRange = (() => { const v = pfStore('pf.range'); return PF_RANGES.some(r => r[0] === v) ? v : 'all'; })();
let pfHView = pfStore('pf.hview') === 'bulk' ? 'bulk' : 'all';
let pfBulkKind = pfStore('pf.bulkkind') || 'all';
let pfShowHidden = false;  // Phase V: the hidden items' fold
const pfHiddenSet = () => new Set((pfData && pfData.view && pfData.view.hidden_items) || []);
const pfIncludeHidden = () => !pfData || !pfData.view || pfData.view.totals_include_hidden !== false;
const pfShown = d => pfSplitHidden(d.holdings, pfHiddenSet()).shown;
let pfBulkSort = (() => { const v = pfStore('pf.bulksort'); return BULK_SORTS.some(s => s[0] === v) ? v : 'net'; })();
let pfBulkOpen = null;    // the bulk item being inspected (market_hash_name)
let pfBulk = null;        // {items, error} once its prices are read (one local request each, per load)
const PF_CAT_COLOUR = {'Cases & Capsules': 1, 'Skins': 2, 'Stickers': 3, 'Knives & Gloves': 4, 'Agents': 5, 'Other': 6};

function pfAccountName(steamid) {
  const a = acctState.accounts.find(x => x.steamid === steamid);
  return a ? (a.account_name || a.steamid) : steamid;
}
const pfM = v => money(v, pfCur);
const pfS = v => signedMoney(v, pfCur);

function pfPic(icon, cls) {
  return icon ? `<img class="${cls || 'pu-pic'}" src="${esc(icon)}/96fx72f" alt="" loading="lazy">`
    : `<span class="${cls || 'pu-pic'}" aria-hidden="true"></span>`;
}

// ── 1-3: the hero ────────────────────────────────────────────────────────
function pfHero(s, hero) {
  const c = s.change;
  const chg = c ? `<div class="pu-chg ${toneOf(c.amount)}">${arrowOf(c.amount)} ${esc(pfS(c.amount))}${c.pct != null ? ` (${esc(pctText(c.pct))})` : ''}
      <span class="pu-since">since ${esc(dayShort(c.since_day))}</span></div>`
    : '<div class="pu-chg pu-since">No daily prices yet, so no change to show.</div>';
  // 12 Dec 2026 (owner): Paid in amber, Profit green or red, both labelled and big
  const pp = `<div class="pu-pp"><span class="pu-ppb"><span class="pu-k">Paid</span><b class="pu-paid-amt">${s.paid != null ? esc(pfM(s.paid)) : '—'}</b></span>
      <span class="pu-ppb"><span class="pu-k">Profit</span><b class="${toneOf(s.profit)}">${s.profit != null ? esc(pfS(s.profit)) : '—'}${s.profit_pct != null ? ` (${esc(pctText(s.profit_pct))})` : ''}</b></span></div>`;
  const f = s.freshness || {};
  const age = f.newest ? agoText(Date.now() / 1000 - f.newest) : null;
  const fresh = `<div class="pu-fresh${f.warn ? ' warn' : ''}"><span class="pu-dot" aria-hidden="true"></span>
      ${f.warn ? `${esc(f.warn)} · <button class="linkish" data-goto="settings">Fetch status</button>`
        : age ? `Prices read ${esc(age)}` : 'No prices read yet'}</div>`;
  const cov = s.coverage || {};
  const asOf = hero.priced_at ? new Date(hero.priced_at * 1000).toLocaleString('en-GB', {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'}) : null;
  const about = `<div class="pu-about" id="pfAbout"${pfInfoOpen ? '' : ' hidden'}>
      <p>${hero.source === 'best' ? 'Each item is valued at its best place to sell, after that marketplace’s fee.'
        : `Every item is valued on ${esc(hero.source_label)}, your primary marketplace, after its fee${cov.of > cov.valued ? `. ${cov.of - cov.valued} holding${cov.of - cov.valued === 1 ? '' : 's'} no marketplace has a cash price for ${cov.of - cov.valued === 1 ? 'is' : 'are'} left out of the total` : ''}.`} Before fees it would be ${esc(pfM(s.market_value))}.</p>
      <p>Valued ${cov.valued} of ${cov.of} holdings · costed ${hero.costed} of ${hero.holdings}${hero.estimated ? ` (${hero.estimated} estimated)` : ''}${hero.in_storage ? ` · ${hero.in_storage} in Storage Units` : ''}${asOf ? ` · newest price ${esc(asOf)}` : ''}.
        Profit counts only holdings with both a price and a cost${hero.flags_open ? `; <button class="linkish" data-pf-flags="1">${hero.flags_open} figure${hero.flags_open === 1 ? '' : 's'} flagged as possibly wrong</button> (still counted)` : ''}.</p>
      ${s.change ? `<p>The change is since your last look: the first time you open the Portfolio on a new day, it compares with the day you looked before. ${esc(s.line.basis)}</p>` : ''}
      ${pfFxLine(hero) ? `<p>${esc(pfFxLine(hero))}</p>` : ''}
      ${(hero.notes || []).map(n => `<p>${esc(n)}</p>`).join('')}
      <p>Price sources, their state and what each needs are in <button class="linkish" data-goto="settings">Settings → Fetch status</button>.</p>
    </div>`;
  return `<section class="card pu-hero" aria-label="What your portfolio is worth">
    <div class="pu-worth">${s.worth != null ? esc(pfM(s.worth)) : 'No price yet'}</div>
    <div class="pu-cap">if you sold today · after fees${hero.source !== 'best' ? ` · on ${esc(hero.source_label)}` : ''}${s.hidden && !s.hidden.counted ? ` · <span class="pu-hidnote">leaves out ${s.hidden.count} hidden item${s.hidden.count === 1 ? '' : 's'} (${esc(pfM(s.hidden.worth))})</span>` : ''}
      <button class="pu-info" data-pf-info="1" aria-expanded="${pfInfoOpen}" aria-controls="pfAbout" aria-label="How this is worked out">i</button></div>
    ${chg}${pp}${fresh}<div id="pfMkHero">${pfMkHeroHtml()}</div>${about}
  </section>`;
}

// ── 4: the chart ─────────────────────────────────────────────────────────
// 21 Oct 2026 (owner): the logos above the line show it on ONE other
// marketplace (/api/summary?source=&points=1), with what everything is worth
// there now -- a look, never a change of your primary (the hero's logos do that).
let pfChartSrc = null;     // null: the primary's line (pfData.summary)
const pfChartGot = {};     // 'source|filter' -> that marketplace's summary (with its points)
let pfChartGen = 0;        // bumped when fresh figures empty pfChartGot: a reply from before is dropped
let pfChartErr = '';
function pfChartSum() {
  const s = pfData && pfData.summary;
  return (pfChartSrc && pfChartGot[`${pfChartSrc}|${pfFilter}`]) || s;
}
function pfChartMkHtml() {
  if (!window.MK || !pfMk) return '';
  const srcs = pfMkSources().filter(x => !x.wallet_only), pri = srcs.find(x => x.primary);
  if (!pri || srcs.length < 2) return '';
  const on = pfChartSrc || pri.id, cs = pfChartSum(), m = srcs.find(x => x.id === on) || pri;
  const busy = pfChartSrc && !pfChartGot[`${pfChartSrc}|${pfFilter}`];
  const cov = (cs && cs.coverage) || {}, cur = (cs && cs.currency) || pfCur;
  const now = pfChartErr ? `<span class="pu-warn">${esc(pfChartErr)}</span>`
    : busy ? `<span class="muted">Reading ${esc(m.title)}…</span>`
    : cs && cs.worth != null ? `<span>On <b>${esc(m.title)}</b> now: <b>${esc(money(cs.worth, cur))}</b> after fees${m.primary ? ' (your primary)' : ''}
        <span class="muted">· ${cov.valued} of ${cov.of} holdings priced${cs.market_value != null ? ` · ${esc(money(cs.market_value, cur))} before fees` : ''}</span></span>`
    : cs && cov.valued ? `<span class="muted">${esc(m.title)} prices ${cov.valued} of ${cov.of} holdings, but its fee isn’t known yet, so there is no after-fees worth.</span>`
    : `<span class="muted">${esc(m.title)} has no price for what you hold.</span>`;
  return `<div class="pu-chmk">${MK.badges(srcs, {key: 'chart', active: on})}${now}</div>`;
}
async function pfChartPick(id) {
  const pri = (pfMkSources().find(x => x.primary) || {}).id;
  pfChartErr = '';
  pfChartSrc = !window.MK || !MK.on() || !pri || !id || id === pri || id === pfChartSrc ? null : id;   // no logos: the primary
  const k = `${pfChartSrc}|${pfFilter}`, d = pfData, gen = pfChartGen;
  pfChartPaint();
  if (!pfChartSrc || pfChartGot[k]) return;
  try {
    const q = `source=${encodeURIComponent(pfChartSrc)}&points=1${pfFilter !== 'all' ? `&steamid=${encodeURIComponent(pfFilter)}` : ''}`;
    const got = (await api('/api/summary?' + q)).data;
    if (gen !== pfChartGen) return;              // fresh figures came in meanwhile: this reply is from before
    pfChartGot[k] = got;
  } catch (e) {
    if (gen !== pfChartGen) return;
    pfChartErr = `${e.message} Showing your primary.`;
    pfChartSrc = null;
  }
  if (pfData === d) pfChartPaint();
}
function pfChartPaint() {
  const mk = $('#pfChartMk');
  if (mk) mk.innerHTML = pfChartMkHtml();
  const b = mk && mk.querySelector(`[data-mks="${CSS.escape(pfChartSrc || (pfMkSources().find(x => x.primary) || {}).id || '')}"]`);
  if (b && mk.contains(document.activeElement)) b.focus();
  pfDrawChart();
}
function pfChartCard(s) {
  return `<section class="card pu-card" aria-label="Value over time">
    <div class="pu-head"><h2>Value over time</h2>
      <div class="k-seg" role="group" aria-label="Chart range">${PF_RANGES.map(([k, label]) =>
        `<button type="button" data-pf-range="${k}" aria-pressed="${k === pfRange}">${label}</button>`).join('')}</div></div>
    <div id="pfChartMk">${pfChartMkHtml()}</div>
    <div class="pu-range" id="pfRangeLine"></div>
    <div class="chart pu-chart" id="pfChart"></div>
    <p class="muted pu-note" id="pfChartNote"></p>
    <details class="pu-table"><summary>Show as a table</summary><div class="pu-table-wrap" id="pfTable"></div></details>
  </section>`;
}
function pfDrawChart() {
  const s = pfChartSum(), box = $('#pfChart');
  if (!s || !box) return;
  const cur = s.currency || pfCur, M = v => money(v, cur);
  const all = (s.line && s.line.points) || [];
  const note = $('#pfChartNote'), rl = $('#pfRangeLine'), t = $('#pfTable');
  if (all.length < 2) {
    box.innerHTML = `<p class="muted">The line starts once ${esc((s.line && s.line.market) || 'the chart marketplace')} has prices on two days for what you hold.</p>`;
    if (note) note.textContent = '';
    if (rl) rl.innerHTML = '';
    if (t) t.innerHTML = '';
    return;
  }
  if (note) note.textContent = `${s.line.basis} ${s.hidden && !s.hidden.counted ? `The line includes your hidden items, so its last day is ${M(all[all.length - 1].value)}, not the worth.` : pfChartSrc ? `The last day is its worth now.` : 'The last day is the big number.'} ${all.length} days so far, since ${dayShort(all[0].day)}.`;
  const pts = pfRangePoints(all, pfRange), c = pfRangeChange(pts);
  if (rl) rl.innerHTML = c ? `<span class="${toneOf(c.amount)}">${arrowOf(c.amount)} ${esc(signedMoney(c.amount, cur))}${c.pct != null ? ` (${esc(pctText(c.pct))})` : ''}</span> since ${esc(dayShort(c.from))}` : '';
  if (window.chDraw) {
    window.chDraw(box, {points: pts, currency: cur, title: `Portfolio value after fees on ${s.line.market}`}, 'value',
      {tip: p => pfLineTip(p, pts[0], cur), big: true});
  }
  if (t) t.innerHTML = `<table><thead><tr><th>Day</th><th class="num">Value after fees on ${esc(s.line.market)}</th></tr></thead><tbody>${pts.slice().reverse().map(p =>
    `<tr><td>${esc(dayLong(p.day))}</td><td class="num">${esc(M(p.value))}</td></tr>`).join('')}</tbody></table>`;
}

// ── 5: what moved ────────────────────────────────────────────────────────
function pfMoversCard(s) {
  if (!s.change) return '';
  const col = (title, list) => `<div><h3 class="pu-h3">${title}</h3>${list.length ? list.map(m => `
      <button type="button" class="pu-mv" data-pf-detail="${m.id}">${pfPic(m.icon)}
        <span class="pu-nm">${esc(m.name)}${m.quantity > 1 ? ` <span class="muted">×${m.quantity.toLocaleString('en-GB')}</span>` : ''}</span>
        <span class="pu-amt ${toneOf(m.amount)}">${arrowOf(m.amount)} ${esc(pfS(m.amount))}<small>${esc(pctText(m.pct))}</small></span>
      </button>`).join('') : '<p class="muted">Nothing moved this way.</p>'}</div>`;
  const none = !s.movers.up.length && !s.movers.down.length;
  return `<section class="card pu-card" aria-label="What moved">
    <div class="pu-head"><h2>What moved since ${esc(dayShort(s.change.since_day))}</h2>
      <button type="button" class="btn btn-ghost pu-mv-all" data-pf-view="moves">All moves, with times</button></div>
    ${none ? '<p class="muted">No price has changed since then.</p>'
      : `<div class="pu-movers">${col('Went up', s.movers.up)}${col('Went down', s.movers.down)}</div>`}
  </section>`;
}

// ── 7: where the money is ────────────────────────────────────────────────
function pfAllocCard(rows) {
  const cats = pfAlloc(rows);
  if (!cats.length) return '';
  const colour = c => `pu-c${PF_CAT_COLOUR[c] || 6}`;
  return `<section class="card pu-card" aria-label="Where your money is">
    <div class="pu-head"><h2>Where your money is</h2><span class="muted pu-hint">Tap one to show only those</span></div>
    <div class="pu-bar" aria-hidden="true">${cats.map(c => `<span class="${colour(c.category)}${pfCat !== 'all' && pfCat !== c.category ? ' off' : ''}" style="flex:${Math.max(c.share, 0.6).toFixed(2)}"></span>`).join('')}</div>
    <div class="pu-alloc">${cats.map(c => `<button type="button" data-pf-cat="${esc(c.category)}" aria-pressed="${pfCat === c.category}">
        <span class="pu-sw ${colour(c.category)}"></span><span class="pu-an">${esc(c.category)}</span><span class="pu-av">${esc(pfM(c.value))}</span>
        <span class="pu-as">${c.share.toFixed(1)}% · ${c.count} holding${c.count === 1 ? '' : 's'}</span></button>`).join('')}</div>
  </section>`;
}

// ── the holdings list ────────────────────────────────────────────────────
function pfRowSub(h, showAccount) {
  const bits = [`×${(h.quantity || 0).toLocaleString('en-GB')}`, esc(categoryOf(h))];
  if (showAccount) bits.push(esc(pfAccountName(h.steamid)));
  if ((h.flags || []).length) bits.push('<span class="pu-warn">check</span>');
  if (h.cost_state === 'estimate') bits.push('cost estimated');
  if (h.value && h.value.fallback) bits.push(esc(h.value.basis));   // 19 Nov 2026: "Not on CSFloat · DMarket price"
  return bits.join(' · ');
}
// 12 Dec 2026 (owner): each row is measured against one baseline (portfolio/baseline.py): a recorded cost
// wins ("Paid", dated by the purchase); with none, what the copies were worth when the app first found the
// item ("First seen", after the same fee as Now). Paid amber, Now green above it and red below, row tinted.
// 12 Dec 2026 (owner): "Targets + break-even" (portfolio/targets.py): per copy, after fees, as Now is.
function pfGoalLine(h) {
  const bits = [];
  if (h.breakeven) bits.push(`break-even ${esc(eachMoney(h.breakeven.net_each, pfCur))} each`);
  const t = h.target;
  if (t) bits.push(t.reached
    ? `<span class="pu-hit">target ${esc(eachMoney(t.net_each, pfCur))} reached</span>`
    : `target ${esc(eachMoney(t.net_each, pfCur))}${t.gap != null ? ` · ${esc(eachMoney(t.gap, pfCur))} to go` : ''}`);
  return bits.length ? `<span class="pu-goal">${bits.join(' · ')}</span>` : '';
}
function pfTone(h) {
  const b = h.baseline;
  const c = b ? b.change : null;
  return c == null || Math.abs(c) < 0.005 ? '' : (c > 0 ? 'up' : 'down');
}
function pfRowFig(h) {
  if (h.net_total == null) return '<span class="pu-v muted">no price yet</span>';
  const b = h.baseline, tone = pfTone(h);
  const then = b
    ? `<span class="pu-fx"><span class="pu-k">${b.kind === 'cost' ? 'Paid' : 'Tracked'}</span><span class="pu-then${b.kind === 'cost' ? '' : ' tracked'}">${esc(pfM(b.amount))}</span></span>`
    : `<span class="pu-fx"><span class="pu-k">Paid</span><span class="pu-then none">no cost</span></span>`;
  const now = `<span class="pu-fx"><span class="pu-k">Now</span><span class="pu-v${tone ? ' pc-' + tone : ''}">${esc(pfM(h.net_total))}</span></span>`;
  let sub;
  if (pfSort === 'change') {
    sub = h.change == null ? '<span class="muted">no daily price</span>'
      : `<span class="${toneOf(h.change)}">${arrowOf(h.change)} ${esc(pfS(h.change))} today</span>`;
  } else if (b && b.change != null) {
    sub = `<span class="${toneOf(b.change)}">${esc(pfS(b.change))}${b.pct != null ? ` (${esc(pctText(b.pct))})` : ''}</span>`;
  } else {
    sub = `<span class="muted">${h.buy_price == null ? 'no cost yet' : 'no profit'}</span>`;
  }
  const when = b && b.at ? `<span class="pu-when">${b.kind === 'cost' && b.how !== 'first found' ? 'bought' : b.kind === 'cost' ? 'first seen' : 'tracked since'} ${esc(tsDay(b.at))}</span>` : '';
  // 21 Oct 2026 (owner): a stack shows what ONE copy is worth too, not just the total
  const paidEach = h.buy_price != null && h.invested != null ? h.buy_price : null;   // the exact average (invested is rounded)
  const each = (h.quantity || 0) > 1 && h.net_each != null
    ? `<span class="pu-each">${esc(eachMoney(h.net_each, pfCur))} each${paidEach != null ? ` · paid ${esc(eachMoney(paidEach, h.buy_currency || pfCur))}` : ''}</span>` : '';
  return `<span class="pu-figs2">${then}${now}</span><span class="pu-p">${sub}</span>${when}${pfGoalLine(h)}${each}`;
}
const PF_EYE_OFF = '<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3l18 18"/><path d="M10.6 10.6a2 2 0 0 0 2.8 2.8"/><path d="M9.4 5.2A9.8 9.8 0 0 1 12 5c4.5 0 8.2 2.8 10 7a12.7 12.7 0 0 1-2.4 3.6M6.3 6.3A12.4 12.4 0 0 0 2 12c1.8 4.2 5.5 7 10 7a9.9 9.9 0 0 0 5.7-1.8"/></svg>';
// 21 Oct 2026 (owner): every figure is on your primary marketplace; the logos
// under each row show ONE other marketplace's price, after fees and P/L on that
// row (tap it again: back to the primary). /api/market_strip, read once after
// the list (portfolio/market_strip.py). The switch beside Sort turns them off.
let pfMk = null;          // {sources, currency, rows: {source: {holding_id: [price, net_each, net_total, pl, pct]}}}
const pfMkRow = {};       // holding id -> the marketplace shown on that row
function pfMkSources() {
  return (pfMk && pfMk.sources) || [];
}
function pfMkHtml(h) {
  if (!window.MK || !MK.on() || !pfMk) return '';
  const srcs = pfMkSources(), pri = (srcs.find(x => x.primary) || {}).id;
  const shown = pfMkRow[h.id] && pfMkRow[h.id] !== pri ? pfMkRow[h.id] : null;
  const val = id => id === pri ? (h.value ? [h.value.price, h.net_each, h.net_total, h.pl, h.pct] : null)
    : ((pfMk.rows[id] || {})[h.id] || null);
  const cur = id => (pfMk.currency && pfMk.currency[id]) || pfCur;
  const s = shown && srcs.find(x => x.id === shown);
  return `${MK.badges(srcs, {key: h.id, active: shown || pri, has: id => !!val(id),
      price: id => { const v = val(id); return v ? `${MK.money(v[1] != null ? v[1] : v[0], cur(id))}${v[1] != null ? ' after fees' : ''}${h.quantity > 1 ? ' each' : ''}` : null; }})}
    ${s ? MK.rowLine(s, val(shown), cur(shown), h.quantity || 0) : ''}`;
}
async function pfMkLoad() {
  if (!window.MK || !MK.on()) return;
  const d = pfData;
  try {
    const q = pfFilter !== 'all' ? `?steamid=${encodeURIComponent(pfFilter)}` : '';
    const got = (await api('/api/market_strip' + q)).data;
    if (pfData !== d) return;
    pfMk = got;
  } catch (e) { return; }
  pfMkPaint();
}
function pfMkPaint() {
  const hero = document.getElementById('pfMkHero');
  if (hero) hero.innerHTML = pfMkHeroHtml();
  const cm = document.getElementById('pfChartMk');
  if (cm) cm.innerHTML = pfChartMkHtml();
  document.querySelectorAll('#pfBody .pu-mk[data-hid]').forEach(el => {
    const h = pfData && pfData.holdings.find(x => x.id === +el.dataset.hid);
    if (h) el.innerHTML = pfMkHtml(h);
  });
}
// The hero: which marketplace the figures are on, and "Make … primary"
let pfMkAsk = null;
function pfMkHeroHtml() {
  if (!window.MK || !pfMk) return '';
  const srcs = pfMkSources().filter(x => !x.wallet_only), pri = srcs.find(x => x.primary);
  if (!pri) return '';
  const ask = pfMkAsk && srcs.find(x => x.id === pfMkAsk);
  return `<div class="pu-mkp"><span class="muted">On</span> ${MK.badges(srcs, {key: 'primary', active: pri.id})}
      <span class="muted">${ask ? '' : `your primary, ${esc(pri.title)}. Tap another to make it your primary.`}</span></div>
    ${ask ? `<div class="pu-mkask" role="group" aria-label="Change your primary marketplace">
      <span>Value everything on <b>${esc(ask.title)}</b> instead? Items it has no price for are left out of the totals.</span>
      <button type="button" class="btn btn-sm" data-pf-mkset="${esc(ask.id)}">Make ${esc(ask.title)} primary</button>
      <button type="button" class="btn btn-ghost btn-sm" data-pf-mkset="">Keep ${esc(pri.title)}</button></div>` : ''}`;
}
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-mks-key],[data-pf-mkset]');
  if (!b || !b.closest('#tab-portfolio, #pfTop, #pfBody')) return;
  if (b.dataset.pfMkset != null) {
    const id = b.dataset.pfMkset;
    pfMkAsk = null;
    if (!id) { pfMkPaint(); return; }
    b.disabled = true;
    try {
      await api('/api/markets/primary', {body: {id}});
      pfMk = null;
      await renderPortfolio();
    } catch (err) { pfNotice = esc(err.message); pfRender(); }
    return;
  }
  const key = b.dataset.mksKey, id = b.dataset.mks;
  if (key === 'chart') { pfChartPick(id); return; }
  if (key === 'primary') {
    pfMkAsk = (pfMkSources().find(x => x.primary) || {}).id === id ? null : id;
    pfMkPaint();
    return;
  }
  const hid = +key;
  pfMkRow[hid] = pfMkRow[hid] === id ? null : id;
  const el = document.querySelector(`#pfBody .pu-mk[data-hid="${hid}"]`);
  const h = pfData && pfData.holdings.find(x => x.id === hid);
  if (el && h) el.innerHTML = pfMkHtml(h);
  const again = document.querySelector(`#pfBody .pu-mk[data-hid="${hid}"] [data-mks="${CSS.escape(id)}"]`);
  if (again) again.focus();
});

function pfRow(h, showAccount, isHidden) {
  // Phase V: each row has its own Hide (or, in the hidden fold, Show again)
  const eye = isHidden
    ? `<button type="button" class="pu-eye pu-eye-txt" data-pf-hide="${esc(h.market_hash_name)}" data-pf-on="0" aria-label="Show ${esc(h.market_hash_name)} in the list again">Show again</button>`
    : `<button type="button" class="pu-eye" data-pf-hide="${esc(h.market_hash_name)}" data-pf-on="1" aria-label="Hide ${esc(h.market_hash_name)} from this list" title="Hide from this list">${PF_EYE_OFF}</button>`;
  return `<div class="pu-rw${pfTone(h) ? ' pu-rw-' + pfTone(h) : (h.baseline ? '' : ' pu-rw-none')}"><button type="button" class="pu-row" data-pf-detail="${h.id}">${pfPic(h.icon)}
    <span class="pu-id"><span class="pu-nm"${h.rarity_color ? ` style="--rar:${esc(h.rarity_color)}"` : ''}>${esc(h.market_hash_name)}</span>
      <span class="pu-sub">${pfRowSub(h, showAccount)}</span>${pfBreakdownHtml(h)}</span>
    <span class="pu-fig">${pfRowFig(h)}</span></button>${eye}${window.MK && MK.on() ? `<div class="pu-mk" data-hid="${h.id}">${pfMkHtml(h)}</div>` : ''}</div>`;
}
// Phase V: the hidden items, folded, and the totals switch beside them.
function pfHiddenHtml(split, showAccount) {
  if (!split.hidden.length) return '';
  const inc = pfIncludeHidden();
  return `<button type="button" class="pu-fold" data-pf-hidden="1" aria-expanded="${pfShowHidden}"><span class="pu-pic pu-pic-txt" aria-hidden="true">${PF_EYE_OFF}</span>
      <span>${split.n} hidden item${split.n === 1 ? '' : 's'} · ${esc(pfM(split.value))}</span><span class="pu-go">${pfShowHidden ? 'Hide them' : 'Show'}</span></button>
    ${pfShowHidden ? `<div class="pu-list">${split.hidden.map(h => pfRow(h, showAccount, true)).join('')}</div>` : ''}
    <label class="pu-switch"><input type="checkbox" id="pfTotalsHidden"${inc ? ' checked' : ''}>
      <span>Totals include hidden items <span class="muted">${inc ? '(worth, paid and profit count them)' : '(worth, paid and profit leave them out; the chart still has them)'}</span></span></label>`;
}

function pfListHtml(d) {
  const showAccount = new Set(d.holdings.map(h => h.steamid)).size > 1;
  const split = pfSplitHidden(d.holdings, pfHiddenSet());
  const base = pfTokOnly ? split.shown.filter(h => h.tokens) : split.shown;
  const L = pfListRows(base, {cat: pfCat, q: appQuery, sort: pfSort});
  const searching = pfSearchKey(appQuery).length > 0;
  // UI redesign 2, step 2 (owner, 21 Oct 2026): every holding, in a box 7 rows
  // tall that scrolls inside (kit.css), instead of the first 20 and a button
  const shown = L.rows;
  const none = !L.total && (searching || pfCat !== 'all' || pfTokOnly)
    ? `<div class="notice">Nothing ${pfCat !== 'all' ? `in ${esc(pfCat)} ` : ''}matches${searching ? ` “${esc(appQuery.trim())}”` : ''}. <button class="linkish" data-pf-clear="1">Show everything</button></div>` : '';
  const filters = [pfCat !== 'all' ? `<button type="button" class="pu-chipx" data-pf-cat="${esc(pfCat)}">${esc(pfCat)} ✕</button>` : '',
    d.holdings.some(h => h.tokens) ? `<button type="button" class="pu-chipx${pfTokOnly ? ' on' : ''}" data-pf-tokens="1" aria-pressed="${pfTokOnly}">From tokens${pfTokOnly ? ' ✕' : ''}</button>` : ''].join('');
  return `<div class="pu-tools">${searchBox('portfolio', L.total, base.length)}
      <label class="pu-sort"><span class="muted">Sort</span> <select class="input" id="pfSort" aria-label="Sort holdings">${PF_LIST_SORTS.map(([k, label]) =>
        `<option value="${k}"${k === pfSort ? ' selected' : ''}>${esc(label)}</option>`).join('')}</select></label>${filters}
      ${window.MK ? `<label class="pu-switch pu-mkswitch"><input type="checkbox" id="pfMkOn"${MK.on() ? ' checked' : ''}> <span>Marketplace logos</span></label>` : ''}</div>
    ${none}
    ${shown.length ? `<div class="pf-box"><div class="k-scroll k-7" tabindex="0" aria-label="Holdings, scrolls"><div class="pu-list">${shown.map(h => pfRow(h, showAccount)).join('')}</div></div>
      <div class="k-foot"><span>${shown.length.toLocaleString('en-GB')} holding${shown.length === 1 ? '' : 's'} shown</span>${shown.length > 7 ? '<span>scroll the list for more</span>' : ''}</div></div>` : ''}
    ${L.small.n ? `<button type="button" class="pu-fold" data-pf-small="1" aria-expanded="${pfShowSmall}"><span class="pu-pic pu-pic-txt" aria-hidden="true">£&lt;1</span>
        <span>${L.small.n} small holding${L.small.n === 1 ? '' : 's'} under £1 each · ${esc(pfM(L.small.value))} in total</span><span class="pu-go">${pfShowSmall ? 'Hide' : 'Show'}</span></button>
      ${pfShowSmall ? `<div class="pu-list">${L.small.rows.map(h => pfRow(h, showAccount)).join('')}</div>` : ''}` : ''}
    ${pfHiddenHtml(split, showAccount)}`;
}

// ── Bulk: items held 10 or more of ──────────────────────────────────────
function pfBulkNames(d) {
  const q = {};
  for (const h of pfShown(d)) q[h.market_hash_name] = (q[h.market_hash_name] || 0) + (h.quantity || 0);
  return Object.keys(q).filter(n => q[n] >= BULK_MIN);
}
async function pfLoadBulk() {
  const d = pfData, names = pfBulkNames(d);
  if (!names.length) { pfBulk = {items: []}; return; }
  const qs = `names=${encodeURIComponent(names.join('\x1f'))}&currency=${encodeURIComponent(pfCur)}`;
  // the tracker's own local tables (server.py): every marketplace's price, and Skinport's 30-day sales
  const get = path => fetch(path, {cache: 'no-store'}).then(r => r.ok ? r.json() : null).then(j => j && j.ok ? j.data : null).catch(() => null);
  const [prices, cash] = await Promise.all([get(`/api/prices/all?${qs}&side=sell`), get(`/api/cashout?${qs}`)]);
  if (pfData !== d) return;
  pfBulk = {items: bulkItems(pfShown(d), prices || {}, (cash && cash.items) || {}),
    error: prices ? null : 'The marketplace prices could not be read here, so where to sell and sell speed are missing.'};
}
function pfSpeedChip(sp) {
  const [label, mark] = SELL_SPEED[sp];
  return `<span class="pu-spd ${sp}">${mark} ${label}</span>`;
}
function pfBulkHtml() {
  if (!pfBulk) return '<p class="muted">Reading every marketplace’s price for your bulk items…</p>';
  const all = pfBulk.items;
  if (!all.length) return `<p class="muted">You hold no item ${BULK_MIN} or more times.</p>`;
  const kinds = bulkKinds(all);
  if (pfBulkKind !== 'all' && !kinds.some(k => k.kind === pfBulkKind)) pfBulkKind = 'all';
  const items = bulkSort(all.filter(b => pfBulkKind === 'all' || b.kind === pfBulkKind), pfBulkSort);
  const s = bulkSummary(items);
  const stat = (k, v, sub, cls) => `<div><span class="k">${k}</span><span class="v ${cls || ''}">${v}</span>${sub ? `<span class="s">${sub}</span>` : ''}</div>`;
  const n = x => x.toLocaleString('en-GB');
  return `${pfBulk.error ? `<div class="notice">${esc(pfBulk.error)}</div>` : ''}
    <p class="muted pu-lead">Items you hold ${BULK_MIN} or more of. Pick a kind to check, then tap an item to inspect it.</p>
    <div class="pu-kinds" role="group" aria-label="Item kind">${[{kind: 'all', n: all.length}].concat(kinds).map(k =>
      `<button type="button" data-pf-bulkkind="${esc(k.kind)}" aria-pressed="${pfBulkKind === k.kind}">${k.kind === 'all' ? 'All bulk' : esc(k.kind)} <span class="muted">${k.n}</span></button>`).join('')}</div>
    <div class="pu-bksum">${stat('Copies', n(s.copies), `${s.items} item${s.items === 1 ? '' : 's'}`)}
      ${stat('Worth after fees', esc(pfM(s.net)), 'if sold today')}
      ${stat('Profit', s.costed ? esc(pfS(s.pl)) : '—', s.costed ? `${esc(pctText(s.pct))} on ${esc(pfM(s.paid))} paid` : 'no costs yet', s.costed ? toneOf(s.pl) : '')}
      ${stat('In Storage Units', n(s.store), `of ${n(s.copies)} copies`)}</div>
    <p class="pu-speeds"><span class="muted">Sell speed:</span> ${['fast', 'steady', 'slow', 'none'].filter(k => s.speeds[k]).map(k =>
      `<span class="pu-spd ${k}">${SELL_SPEED[k][1]} ${s.speeds[k]} ${SELL_SPEED[k][0].toLowerCase()}</span>`).join(' ')}</p>
    <div class="pu-tools"><label class="pu-sort"><span class="muted">Sort</span> <select class="input" id="pfBulkSort" aria-label="Sort bulk items">${BULK_SORTS.map(([k, label]) =>
      `<option value="${k}"${k === pfBulkSort ? ' selected' : ''}>${esc(label)}</option>`).join('')}</select></label></div>
    <div class="pu-list">${items.map(b => `<button type="button" class="pu-row pu-bkrow" data-pf-bulk="${esc(b.mhn)}" aria-expanded="${pfBulkOpen === b.mhn}">${pfPic(b.icon)}
        <span class="pu-id"><span class="pu-nm">${esc(b.name)}</span>
          <span class="pu-sub">×${n(b.qty)}${b.store ? (b.store === b.qty ? ' · all in Storage Units' : ` · ${n(b.store)} in Storage Units`) : ''} ${pfSpeedChip(b.speed)}</span></span>
        <span class="pu-fig"><span class="pu-v">${b.net == null ? 'no price' : esc(pfM(b.net))}</span>
          ${b.netEach != null ? `<span class="pu-each">${esc(eachMoney(b.netEach, pfCur))} each${b.paidEach != null ? ` · paid ${esc(eachMoney(b.paidEach, pfCur))}` : ''}</span>` : ''}
          <span class="pu-p muted">${b.src ? esc(b.src) : ''} <span class="pu-chev" aria-hidden="true">›</span></span></span>
      </button>${pfBulkOpen === b.mhn ? pfInspect(b) : ''}`).join('')}</div>`;
}
function pfInspect(b) {
  const n = x => x.toLocaleString('en-GB');
  const fig = (k, v, sub, cls) => `<div><span class="k">${k}</span><span class="v ${cls || ''}">${v}</span>${sub ? `<span class="s">${sub}</span>` : ''}</div>`;
  const be = b.breakEven != null && b.each != null
    ? `<p class="pu-be">Break-even: ${esc(eachMoney(b.breakEven, pfCur))} each on ${esc(b.src || 'its best marketplace')} (after its ${b.fee}% fee). Today it sells for ${esc(eachMoney(b.each, pfCur))}, ${b.each >= b.breakEven ? 'above' : 'below'} break-even.</p>` : '';
  const mk = b.markets.length ? `<div class="pu-table-wrap"><table class="pu-mk"><thead><tr><th>Marketplace</th><th>Each</th><th>After fee</th><th>Your ${n(b.qty)}</th><th class="pu-listed">Listed</th></tr></thead>
      <tbody>${b.markets.map(m => `<tr class="${m.best ? 'best' : ''}"><td>${esc(m.label)}${m.best ? ' <span class="pill pill-ok">best</span>' : ''}${m.cash ? '' : ' <span class="pill">wallet credit</span>'}</td>
        <td>${esc(eachMoney(m.price, pfCur))}</td><td>${m.net == null ? '—' : esc(eachMoney(m.net, pfCur))}</td>
        <td class="tot">${m.net == null ? '—' : esc(pfM(m.net * b.qty))}</td><td class="pu-listed">${m.listed == null ? '—' : n(m.listed)}</td></tr>`).join('')}</tbody></table></div>
      <p class="muted pu-note">Assumes every copy sells at today’s price. A stack this size may need a lower price to sell quickly.</p>`
    : '<p class="muted">No marketplace has a price for it yet.</p>';
  const lines = [];
  if (b.v30) lines.push(`Skinport sold ${n(b.v30)} in the last 30 days (about ${n(Math.max(1, Math.round(b.v30 / 30)))} a day).`);
  if (b.steamDay) lines.push(`Steam sells about ${n(b.steamDay)} a day, paid as Steam wallet credit.`);
  if (b.days != null) lines.push(`Your ${n(b.qty)} equal ${b.days < 1 ? 'less than a day' : `about ${Math.round(b.days)} day${Math.round(b.days) === 1 ? '' : 's'}`} of those sales.`);
  if (!lines.length) lines.push('No sales recorded on Skinport or Steam in 30 days; only listing prices are known. Check a marketplace before you sell.');
  return `<div class="pu-insp">
    <div class="pu-figs">${fig('Worth if sold today', b.net == null ? 'no price' : esc(pfM(b.net)), b.netEach == null ? '' : `${esc(eachMoney(b.netEach, pfCur))} each after fees${b.src ? ' · ' + esc(b.src) : ''}`)}
      ${fig('Paid', b.paid == null ? 'no cost yet' : esc(pfM(b.paid)), b.paidEach == null ? '' : `${esc(eachMoney(b.paidEach, pfCur))} each`)}
      ${fig('Profit', b.pl == null ? '—' : esc(pfS(b.pl)), b.pct == null ? '' : esc(pctText(b.pct)), b.pl == null ? '' : toneOf(b.pl))}</div>
    ${be}
    <div><h3 class="pu-h3">Where to sell your ${n(b.qty)}</h3>${mk}</div>
    <div><h3 class="pu-h3">Can ${n(b.qty)} sell?</h3><div class="pu-sell">${pfSpeedChip(b.speed)}${lines.map(l => `<div>${esc(l)}</div>`).join('')}</div></div>
    <div><h3 class="pu-h3">Price each</h3><div class="chart pu-chart" id="pfBulkChart"><div class="chart-empty muted">Loading…</div></div></div>
    ${b.links.length ? `<div class="pu-links"><span class="muted">Check it on</span>${b.links.map(l => `<a href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.label)} ↗</a>`).join('')}</div>` : ''}
    <button type="button" class="btn btn-ghost btn-sm" data-pf-detail="${b.id}">Open the item window</button>
  </div>`;
}
async function pfBulkChart(b) {
  const box = $('#pfBulkChart');
  if (!box) return;
  let d;
  try { d = (await api(`/api/history/holding?id=${b.id}&range=90d&source=best`)).data; } catch (e) { box.innerHTML = `<div class="muted">${esc(e.message)}</div>`; return; }
  if (pfBulkOpen !== b.mhn || !$('#pfBulkChart')) return;
  const pts = d.points || [];
  if (pts.length < 2) { box.innerHTML = '<div class="chart-empty muted">Fewer than two days of prices so far.</div>'; return; }
  const cur = d.currency || pfCur;
  window.chDraw(box, {points: pts, currency: cur, title: `${b.name}, price each on ${d.market}`}, 'price', {
    each: true,
    tip: p => ({title: dayLong(p.day), value: `${eachMoney(p.price, cur)} each on ${d.market}`,
      lines: [`Your ${b.qty.toLocaleString('en-GB')}: ${money(p.price * b.qty, cur)} before fees`]})});
}

function pfHoldingsCard(d) {
  const nBulk = pfBulkNames(d).length;
  const view = nBulk ? pfHView : 'all';
  return `<section class="card pu-card" aria-label="Holdings">
    <div class="pu-head"><h2>${view === 'bulk' ? 'Bulk items' : 'Holdings'} <span class="muted pu-count">${view === 'bulk' ? (pfBulk ? pfBulk.items.length : nBulk) : pfShown(d).length}</span></h2>
      ${nBulk ? `<div class="k-seg" role="group" aria-label="Which holdings"><button type="button" data-pf-hview="all" aria-pressed="${view === 'all'}">All</button><button type="button" data-pf-hview="bulk" aria-pressed="${view === 'bulk'}">Bulk · ${nBulk}</button></div>` : ''}</div>
    <div id="pfList">${view === 'bulk' ? pfBulkHtml() : pfListHtml(d)}</div>
  </section>`;
}

// ── platform step 3 (20 Oct 2026): what each copy cost, How you got them, No cost yet ──
// "2 Token @ £0.0075 · 3 Steam Market @ £1.00": a holding's counted copies by
// where their cost came from, shown when they differ or any came from Tokens.
// a cost to the penny, or to 4 places when it has fractions of a penny (a Token's £0.0075)
function pfCostMoney(v, cur) {
  return money(v, cur, Math.abs(v * 100 - Math.round(v * 100)) > 1e-6 ? 4 : 2);
}
function pfBreakdownText(bd, cur) {
  return (bd || []).map(b => `${b.n.toLocaleString('en-GB')} ${b.label} @ ${pfCostMoney(b.each, b.currency || cur)}`).join(' · ');
}
function pfBreakdownHtml(h) {
  const bd = h.cost_breakdown || [];
  if (!(bd.length > 1 || bd.some(b => b.source === 'token'))) return '';
  const none = h.quantity - bd.reduce((n, b) => n + b.n, 0);
  return `<span class="pu-bd">${esc(pfBreakdownText(bd, pfCur))}${none > 0 ? ` · ${none} no cost yet` : ''}</span>`;
}

// How you got them: every copy you hold, in one group by its Origin, with the
// six ribbons (/api/how_got, portfolio/how_got.py); below, every opening,
// trade-up and token, also what you no longer hold (the old Unboxings tab).
let pfHg = null, pfHgFor = null;
async function pfHowGotLoad(box) {
  const key = pfFilter;
  if (!pfHg || pfHgFor !== key) {
    box.innerHTML = '<div class="muted">Working out how you got them…</div>';
    const q = new URLSearchParams();
    if (pfFilter !== 'all') q.set('steamid', pfFilter);
    try { pfHg = (await api('/api/how_got?' + q)).data; pfHgFor = key; } catch (e) {
      box.innerHTML = `<div class="notice bad">${esc(e.message)}</div>`; return;
    }
  }
  if (pfView !== 'howgot' || !document.body.contains(box)) return;
  box.innerHTML = pfHowGotHtml(pfHg);
}
function pfHgRibbons(r, v) {
  return `<div class="ub-ribbons hg-ribbons">${unboxRibbons({ribbons: r, currency: v.currency, source_label: v.source_label, tab: 'copies'}).map(x =>
    `<div class="card ub-ribbon ub-ribbon-${x.key}"><div class="pf-k">${esc(x.title)}</div><div class="pf-v ${x.cls}">${esc(x.value)}</div>${x.sub ? `<div class="muted corr-sub">${esc(x.sub)}</div>` : ''}</div>`).join('')}</div>`;
}
function pfHgItems(g, v) {
  const cur = v.currency;
  const rows = (g.items || []).map(it => `<button type="button" class="pu-row hg-row" data-pf-detail="${it.holding_id}">${pfPic(it.icon)}
      <span class="pu-id"><span class="pu-nm">${esc(it.name)}</span><span class="pu-sub">×${it.copies.toLocaleString('en-GB')}${
        it.costed < it.copies ? ` · ${it.copies - it.costed} no cost yet` : ''}${Object.keys(it.sources).length ? ' · ' + esc(Object.entries(it.sources).map(([k, n]) => `${n} ${k}`).join(', ')) : ''}</span></span>
      <span class="pu-fig"><span class="pu-v">${it.net_total != null ? esc(money(it.net_total, cur)) : '<span class="muted">no price</span>'}</span>
        <span class="pu-p muted">${it.spent != null ? 'paid ' + esc(money(it.spent, cur)) : 'no cost yet'}</span></span></button>`).join('');
  return `<div class="pu-list hg-items">${rows}</div>${g.items_more ? `<p class="muted hg-more">and ${g.items_more} more item${g.items_more === 1 ? '' : 's'}: the Holdings list has them all.</p>` : ''}`;
}
function pfHowGotHtml(v) {
  const t = v.totals.ribbons, cur = v.currency;
  const sum = `<p class="muted hg-lede">Every copy you hold, by how you got it: ${v.totals.copies.toLocaleString('en-GB')} copies${
    t.value.net_total != null ? `, worth ${esc(money(t.value.net_total, cur))} after ${esc(v.source_label)}'s fees (your primary marketplace)` : ''}.
    A copy whose cost isn't known is counted in its group, never dropped.</p>`;
  const groups = v.groups.map(g => {
    const pl = g.ribbons.pl.amount;
    const subs = g.subs && g.subs.length > 1 ? `<div class="hg-subs">${g.subs.map(s => `<div class="hg-sub"><span>${esc(s.title)}</span>
        <span class="muted">×${s.copies.toLocaleString('en-GB')}${s.ribbons.spent.amount ? ' · paid ' + esc(money(s.ribbons.spent.amount, cur)) : ''}${
          s.ribbons.value.net_total != null ? ' · worth ' + esc(money(s.ribbons.value.net_total, cur)) : ''}</span></div>`).join('')}</div>` : '';
    return `<details class="card hg-group" data-hg="${esc(g.key)}"><summary><span class="hg-title">${esc(g.title)}</span>
        <span class="hg-n muted">${g.copies.toLocaleString('en-GB')} cop${g.copies === 1 ? 'y' : 'ies'}</span>
        <span class="hg-pl ${toneOf(pl)}">${pl != null ? esc(signedMoney(pl, cur)) : ''}</span></summary>
      ${pfHgRibbons(g.ribbons, v)}${subs}${pfHgItems(g, v)}</details>`;
  }).join('');
  return `${sum}${pfHgRibbons(t, v)}<div class="hg-groups">${groups}</div>
    <details class="card hg-history" id="hgHist"><summary><span class="hg-title">Every opening, trade-up and token</span>
      <span class="muted hg-n">also what you no longer hold</span></summary><div id="ubBox"></div></details>
    <p class="muted" style="font-size:14px">Values: ${esc(v.market ? v.market.basis : v.source_label)}${v.fx ? `, converted at ${esc(v.fx.label)}` : ''}. P/L is the value after ${esc(v.source_label)}'s fees minus what each copy cost.</p>`;
}
document.addEventListener('toggle', e => {          // a folded part loads when opened
  const d = e.target;
  if (!(d instanceof HTMLDetailsElement) || !d.open) return;
  if (d.id === 'hgHist' && window.ubRender && !d.dataset.loaded) {
    d.dataset.loaded = '1';
    const q = new URLSearchParams({source: (pfHg && pfHg.source) || 'skinport'});
    if (pfFilter !== 'all') q.set('steamid', pfFilter);
    window.ubRender($('#ubBox'), q);
  }
  if (d.id === 'pfNoCost') { pfNcOpen = true; pfNoCostLoad(); }
}, true);

// No cost yet (the owner's Q12/Q19): at the bottom of Holdings, folded, only when a
// counted copy has no cost, and counted nowhere until you open it.
let pfNc = null, pfNcOpen = false, pfNcMsg = '';
function pfNoCostAny(d) {
  return d.holdings.some(h => h.cost_state !== 'blank' && h.quantity > (h.cost_known == null ? (h.buy_price == null ? 0 : h.quantity) : h.cost_known));
}
function pfNoCostHtml(d) {
  if (pfHView === 'bulk' || !pfNoCostAny(d)) return '';
  return `<details class="card pu-card pf-nocost" id="pfNoCost"${pfNcOpen ? ' open' : ''}><summary><h2>No cost yet</h2></summary>
    <div id="pfNoCostBody">${pfNcOpen && pfNc ? pfNoCostRows() : '<div class="muted">Loading…</div>'}</div></details>`;
}
async function pfNoCostLoad() {
  const q = new URLSearchParams();
  if (pfFilter !== 'all') q.set('steamid', pfFilter);
  try { pfNc = (await api('/api/no_cost?' + q)).data.items; } catch (e) { pfNc = null; pfNcMsg = esc(e.message); }
  const b = $('#pfNoCostBody');
  if (b) b.innerHTML = pfNoCostRows();
}
function pfNoCostRows() {
  const msg = pfNcMsg ? `<div class="notice">${pfNcMsg}</div>` : '';
  if (!pfNc) return msg;
  if (!pfNc.length) return msg + '<p class="muted">Every copy you hold has a cost.</p>';
  return msg + `<p class="muted pf-nc-lede">Copies with no cost are in your worth, never in what you paid or your profit.
      Type what each cost, use today's price as an estimate, or leave it blank.</p>` + pfNc.map(it => `<div class="pf-nc-row">
      <button type="button" class="pu-row pf-nc-item" data-pf-detail="${it.holding_id}">${pfPic(it.icon)}<span class="pu-id"><span class="pu-nm">${esc(it.name)}</span>
        <span class="pu-sub">${it.missing === it.copies ? (it.copies === 1 ? '1 copy' : `all ${it.copies} copies`) : `${it.missing} of ${it.copies} copies`}${pfAccountName(it.steamid) && acctState.accounts.length > 1 ? ' · ' + esc(pfAccountName(it.steamid)) : ''}</span></span></button>
      <div class="pf-nc-acts"><input class="input" inputmode="decimal" autocomplete="off" placeholder="£ each" aria-label="What each cost" data-nc-input="${it.holding_id}">
        <button type="button" class="btn btn-sm" data-nc-set="${it.holding_id}">Save</button>
        ${it.price_today != null ? `<button type="button" class="btn btn-ghost btn-sm" data-nc-est="${it.holding_id}">Today's price, ${esc(money(it.price_today, 'GBP'))}</button>` : ''}
        <button type="button" class="btn btn-ghost btn-sm" data-nc-blank="${it.holding_id}">Leave blank</button></div></div>`).join('');
}
async function pfNoCostAct(t) {
  const d = t.dataset;
  t.disabled = true;
  try {
    if (d.ncSet) {
      const inp = document.querySelector(`[data-nc-input="${d.ncSet}"]`);
      await api('/api/copy_cost', {body: {action: 'missing', holding_id: +d.ncSet, price: inp ? inp.value : ''}});
    } else if (d.ncEst) {
      await api('/api/copy_cost', {body: {action: 'estimate', holding_id: +d.ncEst}});
    } else if (d.ncBlank) {
      await api('/api/confirmations/cost', {body: {holding_id: +d.ncBlank, action: 'blank'}});
    }
    pfNcMsg = '';
  } catch (e) { pfNcMsg = esc(e.message); }
  pfNcOpen = true;
  pfHg = null;
  await renderPortfolio();
}

// The item window (charts.js): each copy, what it cost and where that came
// from; change one, set them all (asked first over a recorded cost), or use
// the recorded costs kept beside yours.
let pfCp = null;      // {id, d, ask, msg, edit}
async function pfCopiesRender(c) {
  const box = document.getElementById('chCopies');
  if (!box) return;
  if (!pfCp || pfCp.id !== c.id) pfCp = {id: c.id, d: null, ask: null, msg: '', edit: null, all: false, groups: {}};
  try { pfCp.d = (await api(`/api/holding/copies?id=${c.id}`)).data; } catch (e) { box.innerHTML = `<div class="notice bad">${esc(e.message)}</div>`; return; }
  if (!document.body.contains(box) || pfCp.id !== c.id) return;
  box.innerHTML = pfCopiesHtml();
}
function pfCopyCost(x) {
  if (x.cost == null) return '<span class="muted">no cost yet</span>';
  return `${esc(pfCostMoney(x.cost, x.currency || 'GBP'))} <span class="muted">${esc(x.label || '')}</span>`;
}
// 21 Oct 2026 (owner): identical copies (same account, cost, source and place,
// no float or Pattern of their own) are one row with a count, changed together.
function pfCpGroups(list) {
  const out = [], by = new Map();
  for (const x of list) {
    const k = x.float != null || x.pattern != null || x.found ? null
      : [x.steamid, x.cost, x.currency, x.label, x.state, x.counted].join('|');
    const g = k && by.get(k);
    if (g) { g.copies.push(x); continue; }
    const ng = {id: `${x.steamid}|${x.asset_id}`, x, copies: [x]};
    if (k) by.set(k, ng);
    out.push(ng);
  }
  return out;
}
function pfCopiesHtml() {
  const d = pfCp.d, counted = d.copies.filter(x => x.counted), left = d.copies.filter(x => !x.counted);
  const beside = counted.filter(x => x.found);
  pfCp.groups = {};
  const row = g => {
    const x = g.x, n = g.copies.length, gid = esc(g.id);
    pfCp.groups[g.id] = g.copies.map(c => ({steamid: c.steamid, asset_id: c.asset_id}));
    const where = [x.state, x.float != null ? `float ${Number(x.float).toFixed(6)}` : '', x.pattern != null ? `Pattern ${x.pattern}` : ''].filter(Boolean).join(' · ');
    const editing = pfCp.edit === g.id;
    const found = x.found ? `<div class="muted pf-cp-found">Recorded: ${esc(pfCostMoney(x.found.cost, x.found.currency || 'GBP'))} (${esc(x.found.label)})</div>` : '';
    const these = n > 1 ? ` all ${n.toLocaleString('en-GB')}` : '';
    return `<div class="pf-cp-row${n > 1 ? ' pf-cp-grp' : ''}"><div class="pf-cp-main"><div class="pf-cp-cost">${n > 1 ? `<span class="pf-cp-n">${n.toLocaleString('en-GB')} ×</span> ` : ''}${pfCopyCost(x)}</div><div class="muted pf-cp-where">${esc(where)}</div>${found}</div>
      ${!x.counted ? '' : editing ? `<div class="pf-cp-edit"><input class="input" inputmode="decimal" autocomplete="off" aria-label="${n > 1 ? `Each copy's cost, for${these}` : "This copy's cost"}" data-cp-input="${gid}" value="${x.cost != null ? esc(String(x.cost)) : ''}">
          <button type="button" class="btn btn-sm" data-cp-save="${gid}">Save${these}</button>${x.cost != null ? `<button type="button" class="btn btn-ghost btn-sm" data-cp-clear="${gid}">No cost</button>` : ''}
          <button type="button" class="btn btn-ghost btn-sm" data-cp-cancel="1">Cancel</button></div>`
        : `<button type="button" class="btn btn-ghost btn-sm" data-cp-edit="${gid}">Change${these}</button>`}</div>`;
  };
  const groups = pfCpGroups(counted), gone = pfCpGroups(left);
  const shown = pfCp.all ? groups : groups.slice(0, 30);
  const more = groups.slice(shown.length).reduce((t, g) => t + g.copies.length, 0);
  const bd = d.breakdown && d.breakdown.length ? `<p class="pf-cp-bd">${esc(pfBreakdownText(d.breakdown, 'GBP'))}${
    counted.length - d.breakdown.reduce((n, b) => n + b.n, 0) > 0 ? ` · ${counted.length - d.breakdown.reduce((n, b) => n + b.n, 0)} no cost yet` : ''}</p>` : '';
  const ask = pfCp.ask ? `<div class="notice pf-cp-ask">${esc(pfCp.ask.error)} <button type="button" class="btn btn-sm" data-cp-yes="1">Yes, set ${pfCp.ask.ask && pfCp.ask.ask.copies > 1 ? `all ${pfCp.ask.ask.copies}` : 'it'}</button>
      <button type="button" class="btn btn-ghost btn-sm" data-cp-no="1">Cancel</button></div>` : '';
  return `${pfCp.msg ? `<div class="notice">${pfCp.msg}</div>` : ''}${bd}
    ${beside.length ? `<div class="notice pf-cp-beside">${beside.length} cop${beside.length === 1 ? 'y has' : 'ies have'} a recorded cost different from yours (shown under each).
      <button type="button" class="btn btn-sm" data-cp-found="1">Use exact costs</button></div>` : ''}
    <div class="pf-cp-all"><input class="input" inputmode="decimal" autocomplete="off" placeholder="£ each" aria-label="One cost for every copy" id="cpAll">
      <button type="button" class="btn btn-sm" data-cp-allset="1">Set every copy</button></div>${ask}
    <div class="pf-cp-list">${shown.map(row).join('')}</div>
    ${more ? `<button type="button" class="pu-more" data-cp-more="1">Show the other ${more} copies</button>` : ''}
    ${left.length ? `<details class="pf-cp-left"><summary>${left.length} cop${left.length === 1 ? 'y' : 'ies'} that left or aren't counted</summary><div class="pf-cp-list">${gone.slice(0, 50).map(row).join('')}</div></details>` : ''}`;
}
async function pfCopiesAct(t) {
  const d = t.dataset, c = pfCp;
  if (!c) return;
  const key = v => { const [steamid, asset_id] = v.split('|'); return {steamid, asset_id}; };
  let body = null;
  if (d.cpEdit) { c.edit = d.cpEdit; return pfCopiesRepaint(); }
  if (d.cpCancel) { c.edit = null; return pfCopiesRepaint(); }
  if (d.cpMore) { c.all = true; return pfCopiesRepaint(); }
  if (d.cpNo) { c.ask = null; return pfCopiesRepaint(); }
  const group = id => {                        // one copy: 'copy'; a group of identical ones: 'copies' (one Undo)
    const ks = (c.groups && c.groups[id]) || [key(id)];
    return ks.length > 1 ? {action: 'copies', copies: ks} : {action: 'copy', ...ks[0]};
  };
  if (d.cpSave) { const inp = document.querySelector(`[data-cp-input="${CSS.escape(d.cpSave)}"]`); body = {...group(d.cpSave), price: inp ? inp.value : ''};
    if (!body.price.trim()) { c.msg = 'Type a cost, or press No cost.'; return pfCopiesRepaint(); } }
  if (d.cpClear) body = {...group(d.cpClear), price: ''};
  if (d.cpFound) body = {action: 'use_found', holding_id: c.id};
  if (d.cpAllset) body = {action: 'holding', holding_id: c.id, price: ($('#cpAll') || {}).value};
  if (d.cpYes) body = {...c.ask.body, confirm: true};          // asked first over a recorded cost: yes
  if (!body) return;
  t.disabled = true;
  try {
    const r = (await api('/api/copy_cost', {body})).data;
    if (r && r.ok === false && r.ask) { c.ask = {...r, body}; return pfCopiesRepaint(); }
    c.msg = ''; c.ask = null; c.edit = null;
  } catch (e) { c.msg = esc(e.message); }
  await pfCopiesRender({id: c.id});
  pfHg = null;
  await renderPortfolio();
  const h = pfData && pfData.holdings.find(x => x.id === c.id);
  if (h && window.chUpdateHolding) window.chUpdateHolding(h);
}
function pfCopiesRepaint() { const box = document.getElementById('chCopies'); if (box && pfCp && pfCp.d) box.innerHTML = pfCopiesHtml(); }
document.addEventListener('click', e => {
  const t = e.target.closest('button');
  if (!t) return;
  if (t.closest('#chCopies')) return pfCopiesAct(t);
  if (t.closest('#pfNoCostBody') && (t.dataset.ncSet || t.dataset.ncEst || t.dataset.ncBlank)) return pfNoCostAct(t);
});
window.pfCopiesRender = pfCopiesRender;

// ── the page ─────────────────────────────────────────────────────────────
function pfRender() {
  const top = $('#pfTop'), d = pfData;
  const upd = savedNote(d.updating, Date.now());
  const notice = (upd ? `<div class="notice" role="status">${esc(upd)}</div>` : '')
    + (pfNotice ? `<div class="notice">${pfNotice}</div>` : '');
  pfCur = (d.hero && d.hero.currency) || 'GBP';
  if (!d.holdings.length) {
    top.innerHTML = notice;
    $('#pfBody').innerHTML = `<div class="empty"><div class="empty-title">No holdings yet</div>
      <p class="muted">Read the inventory to turn every item into a draft holding, linked to Steam by asset id.
      One request per 2,000 items.</p></div>`;
    return;
  }
  const s = d.summary;
  top.innerHTML = notice + pfHero(s, d.hero) + pfChartCard(s) + pfMoversCard(s) + pfAllocCard(pfIncludeHidden() ? d.holdings : pfShown(d));
  pfDrawChart();
  if (window.csvRender) window.csvRender(d.hero.source);
  pfRenderBody();
}

// Below the top: the Holdings card or the Unboxings. Typing in the search box
// repaints only the list (searchPaint.portfolio).
function pfRenderBody() {
  const body = $('#pfBody'), d = pfData;
  if (!d || !d.holdings.length) return;
  const views = `<div class="k-tabs pf-views" role="tablist" aria-label="Holdings, how you got them, or price moves">
      <button type="button" role="tab" class="k-tab" aria-selected="${pfView === 'holdings'}" data-pf-view="holdings">Holdings</button><button type="button" role="tab" class="k-tab" aria-selected="${pfView === 'howgot'}" data-pf-view="howgot">Origins</button><button type="button" role="tab" class="k-tab" aria-selected="${pfView === 'moves'}" data-pf-view="moves">Moves</button><button type="button" role="tab" class="k-tab psm-tab" aria-selected="${pfView === 'smart'}" data-pf-view="smart"><i class="ti ti-bolt"></i> Smart</button></div>`;
  if (pfView === 'moves') {
    body.innerHTML = views;
    body.appendChild(pfMovesEl());
    return;
  }
  if (window.Moves) window.Moves.hidePop();
  if (pfView === 'smart') {
    body.innerHTML = views;
    body.appendChild(pfSmartEl());
    return;
  }
  if (pfView === 'howgot') {
    body.innerHTML = views + '<div id="hgBox"></div>';
    pfHowGotLoad($('#hgBox'));
    return;
  }
  body.innerHTML = views + '<section class="card pu-card psm-shelf-top" id="psmTop" hidden aria-label="Sell window"></section>' + pfHoldingsCard(d) + pfNoCostHtml(d);
  if (window.PortfolioSmart) window.PortfolioSmart.shelf($('#psmTop'), {pic: it => pfPic(it.icon, 'mvl-img'), open: it => { const h = pfData && pfData.holdings.find(x => x.id === it.id); if (h && window.chOpenHolding) window.chOpenHolding(h, itemOpenSource(h, pfData.hero.source)); }});
  pfSizeBox();
  if (pfNcOpen) pfNoCostLoad();
  const open = pfBulk && pfBulkOpen && pfBulk.items.find(b => b.mhn === pfBulkOpen);
  if (pfHView === 'bulk' && open) pfBulkChart(open);
}

// 5 Nov 2026 (owner): Moves; 22 Nov 2026 (owner, 19 Nov "Yes to all"): every item you hold as a card,
// searched and filtered like Market Search (js/moves-list.js, /api/moves_list). One card kept across
// repaints (typing in the search box repaints the body), read again when the Portfolio is.
let pfMv = null, pfMvFor = null;
function pfMovesEl() {
  if (!pfMv) {
    pfMv = document.createElement('section');
    pfMv.className = 'card pu-card pf-moves';
    pfMv.setAttribute('aria-label', 'Price moves');
    pfMv.api = window.MovesList.mount(pfMv, {
      pic: it => pfPic(it.icon, 'mvl-img'),
      steamid: () => (pfFilter === 'all' ? null : pfFilter),
      open: it => {
        const h = pfData && pfData.holdings.find(x => x.id === it.id);
        if (h && window.chOpenHolding) window.chOpenHolding(h, itemOpenSource(h, pfData.hero.source));
      },
    });
    pfMvFor = pfFilter;
  } else if (pfMvFor !== pfFilter) {
    pfMvFor = pfFilter;
    pfMv.api.reload();
  }
  return pfMv;
}

// 23 Nov 2026 (owner): Portfolio Smart, the items you hold on Sell NOW! / Good Sell / Hold
// (js/portfolio-smart.js, /api/portfolio_smart). One card kept across repaints, read again with the Portfolio.
let pfSm = null;
function pfSmartEl() {
  if (!pfSm) {
    pfSm = document.createElement('section');
    pfSm.className = 'card pu-card pf-smart';
    pfSm.setAttribute('aria-label', 'Smart');
    pfSm.api = window.PortfolioSmart.mount(pfSm, {
      pic: it => pfPic(it.icon, 'mvl-img'),
      open: it => {
        const h = pfData && pfData.holdings.find(x => x.id === it.id);
        if (h && window.chOpenHolding) window.chOpenHolding(h, itemOpenSource(h, pfData.hero.source));
      },
    });
  }
  return pfSm;
}

// the list box is exactly 7 holdings tall, whatever a row's height on this screen
// (and again whenever the rows change size: the marketplace logos arrive later)
let pfBoxObs = null;
function pfSizeBox() {
  const box = document.querySelector('#pfList .pf-box .k-scroll');
  if (!box) return;
  const rows = [...box.querySelectorAll('.pu-list > *')].slice(0, 7);
  const h = rows.length === 7 ? rows[6].getBoundingClientRect().bottom - rows[0].getBoundingClientRect().top : 0;
  if (h > 0) box.style.setProperty('--k-rows-h', (h + 2) + 'px');
  if (window.ResizeObserver && box.pfObserved !== true) {
    if (pfBoxObs) pfBoxObs.disconnect();
    pfBoxObs = new ResizeObserver(() => pfSizeBox());
    pfBoxObs.observe(box.querySelector('.pu-list'));
    box.pfObserved = true;
  }
}
window.addEventListener('resize', () => pfSizeBox());
window.pfRender = pfRender;
searchPaint.portfolio = () => pfRenderBody();
window.pfCurrentSource = () => (pfData && pfData.hero ? pfData.hero.source : 'best');

function pfHeadActions(accts) {
  const opts = [`<option value="all"${pfFilter === 'all' ? ' selected' : ''}>All accounts</option>`]
    .concat(accts.map(a => `<option value="${esc(a.steamid)}"${a.steamid === pfFilter ? ' selected' : ''}>${esc(a.account_name || a.steamid)}</option>`));
  return `${accts.length > 1 ? `<select id="pfAccount" class="input pu-acct" aria-label="Account">${opts.join('')}</select>` : ''}
    <details class="pu-menu"><summary aria-label="More: update prices, read inventories, CSV">···</summary>
      <div class="pu-menu-box" role="menu">
        <button type="button" role="menuitem" id="pfPrices">Update prices</button>
        <button type="button" role="menuitem" id="pfSync">Read inventor${accts.length > 1 ? 'ies' : 'y'}</button>
        <button type="button" role="menuitem" data-csv-toggle="1">CSV export and import</button>
      </div></details>`;
}

async function renderPortfolio() {
  const empty = $('#pfEmpty'), actions = $('#pfActions');
  await loadAccounts();
  const accts = acctState.accounts;
  if (!accts.length) {
    empty.hidden = false; $('#pfTop').innerHTML = ''; $('#pfCsv').innerHTML = ''; $('#pfBody').innerHTML = ''; actions.innerHTML = '';
    return;
  }
  empty.hidden = true;
  if (pfFilter !== 'all' && !accts.some(a => a.steamid === pfFilter)) pfFilter = 'all';
  actions.innerHTML = pfHeadActions(accts);
  try {
    const q = new URLSearchParams({look: '1'});      // opening the page is a look ("since your last look")
    if (pfFilter !== 'all') q.set('steamid', pfFilter);
    pfData = (await api('/api/portfolio?' + q)).data;
  } catch (e) {
    $('#pfBody').innerHTML = `<div class="notice bad">${esc(e.message)}</div>`;
    return;
  }
  pfBulk = null;
  pfMk = null;
  // 20 Nov 2026 (stage 6): figures saved before a restart ("updating"): ask again until the new ones are in
  clearTimeout(pfUpdT);
  if (pfData.updating) pfUpdT = setTimeout(() => { if (pfData && pfData.updating && !$('#tab-portfolio').hidden) renderPortfolio(); }, 15000);
  if (pfMv && pfView === 'moves') pfMv.api.reload();
  if (pfSm && pfView === 'smart') pfSm.api.reload();
  for (const k of Object.keys(pfChartGot)) delete pfChartGot[k];   // fresh figures: read the other marketplace again
  pfChartGen++;
  const again = pfChartSrc;
  pfChartSrc = null;
  pfRender();
  pfMkLoad().then(() => { if (again && pfData && pfMk) pfChartPick(again); });
  if (pfHView === 'bulk' && pfBulkNames(pfData).length) pfLoadBulk().then(() => pfRenderBody());
}

document.addEventListener('change', e => {
  if (e.target.id === 'pfAccount') { pfFilter = e.target.value; pfCat = 'all'; renderPortfolio(); }
  if (e.target.id === 'pfSort') { pfSort = e.target.value; pfStore('pf.sort2', pfSort); pfRenderBody(); }
  if (e.target.id === 'pfTotalsHidden') pfViewChange({totals_include_hidden: e.target.checked});
  if (e.target.id === 'pfMkOn') {
    MK.setOn(e.target.checked);
    if (!e.target.checked && pfChartSrc) pfChartPick(null);   // no logos, no way back: the chart goes back to the primary
    pfRenderBody(); if (e.target.checked && !pfMk) pfMkLoad();
  }
  if (e.target.id === 'pfBulkSort') { pfBulkSort = e.target.value; pfStore('pf.bulksort', pfBulkSort); pfRenderBody(); }
});

// Phase V: hide or show an item, or the totals switch, saved on the Pi; the
// figures are read again, since the totals may change.
async function pfViewChange(body) {
  try {
    const v = (await api('/api/view', {body})).data;
    if (pfData) pfData.view = v;
  } catch (e) {
    pfNotice = esc(e.message);
  }
  if (window.chHideSync) window.chHideSync();
  if ($('#tab-portfolio') && !$('#tab-portfolio').hidden) await renderPortfolio();
}
window.pfHiddenNow = name => pfHiddenSet().has(name);
window.pfViewChange = pfViewChange;

document.addEventListener('click', async e => {
  const hide = e.target.closest('[data-pf-hide]');
  if (hide) {
    const name = hide.dataset.pfHide;
    hide.disabled = true;
    await pfViewChange(hide.dataset.pfOn === '1' ? {hide: name} : {unhide: name});
    return;
  }
  const det = e.target.closest('[data-pf-detail]');
  if (det && det.closest('#tab-portfolio')) {
    const h = pfData && pfData.holdings.find(x => x.id === +det.dataset.pfDetail);
    if (h && window.chOpenHolding) window.chOpenHolding(h, itemOpenSource(h, pfData.hero.source));
    return;
  }
  const t = e.target.closest('button');
  if (!t || !t.closest('#tab-portfolio')) return;
  const d = t.dataset;
  if (t.closest('.pu-menu')) t.closest('.pu-menu').open = false;
  if (d.pfInfo) {
    pfInfoOpen = !pfInfoOpen;
    t.setAttribute('aria-expanded', String(pfInfoOpen));
    const a = $('#pfAbout');
    if (a) a.hidden = !pfInfoOpen;
    return;
  }
  if (d.pfRange) { pfRange = d.pfRange; pfStore('pf.range', pfRange);
    document.querySelectorAll('[data-pf-range]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.pfRange === pfRange)));
    return pfDrawChart(); }
  if (d.pfCat) {
    pfCat = pfCat === d.pfCat ? 'all' : d.pfCat; pfHView = 'all';
    pfRender();
    const list = $('#pfList');
    if (list && pfCat !== 'all') list.scrollIntoView({block: 'start', behavior: 'smooth'});
    return;
  }
  if (d.pfClear) { pfCat = 'all'; pfTokOnly = false; appQuery = ''; pfStore('pf.tokens', '0'); return pfRender(); }
  if (d.pfTokens) { pfTokOnly = !pfTokOnly; pfStore('pf.tokens', pfTokOnly ? '1' : '0'); return pfRenderBody(); }
  if (d.pfSmall) { pfShowSmall = !pfShowSmall; return pfRenderBody(); }
  if (d.pfHidden) { pfShowHidden = !pfShowHidden; return pfRenderBody(); }
  if (d.pfHview) {
    pfHView = d.pfHview; pfStore('pf.hview', pfHView); pfBulkOpen = null;
    pfRenderBody();
    if (pfHView === 'bulk' && !pfBulk) { await pfLoadBulk(); pfRenderBody(); }
    return;
  }
  if (d.pfBulkkind) { pfBulkKind = d.pfBulkkind; pfStore('pf.bulkkind', pfBulkKind); pfBulkOpen = null; return pfRenderBody(); }
  if (d.pfBulk) {
    pfBulkOpen = pfBulkOpen === d.pfBulk ? null : d.pfBulk;
    pfRenderBody();
    const row = document.querySelector(`[data-pf-bulk="${CSS.escape(d.pfBulk)}"]`);
    if (row) row.focus({preventScroll: true});
    return;
  }
  if (d.pfView) {
    pfView = d.pfView; pfStore('pf.view', pfView);
    pfRender();
    if (t.classList.contains('pu-mv-all') && pfMv) pfMv.scrollIntoView({block: 'start', behavior: 'smooth'});
    return;
  }
  if (d.pfFlags) {             // platform step 4: the flags are in Settings -> Data checks
    if (window.dcShowTab) window.dcShowTab('prices');
    location.hash = '#settings';
    setTimeout(() => { const c = $('#dcCard'); if (c) c.scrollIntoView({block: 'start'}); }, 400);
    return;
  }
  if (t.id === 'pfPrices') {
    t.disabled = true;
    try { pfNotice = esc((await api('/api/prices/refresh', {body: {source: (pfData && pfData.hero && pfData.hero.source) || 'best'}})).data.message); } catch (err) { pfNotice = esc(err.message); }
    return renderPortfolio();
  }
  if (t.id === 'pfSync') {
    t.disabled = true;
    try {
      const j = await api('/api/inventory/sync', {body: pfFilter === 'all' ? {} : {steamid: pfFilter}});
      pfNotice = j.data.results.map(r => {
        const who = esc(pfAccountName(r.steamid));
        if (!r.ok) return `<strong>${who}:</strong> ${esc(r.message || r.reason)}`;
        const bits = [`${r.count} items read`, `${r.holdings_created} new holdings`, `${r.assets_linked} copies linked`];
        if (r.assets_gone) bits.push(`${r.assets_gone} no longer in the inventory`);
        if (r.changes) bits.push(`<a href="#changes">${r.changes} change${r.changes === 1 ? '' : 's'} to look at</a>`);
        return `<strong>${who}:</strong> ${bits.join(' · ')}${r.incomplete ? ` · <em>incomplete:</em> ${esc(r.message)}` : ''}`;
      }).join('<br>');
    } catch (err) {
      pfNotice = esc(err.message);
    }
    renderPortfolio();
  }
});
// a tap outside the ··· menu closes it
document.addEventListener('click', e => {
  const m = document.querySelector('.pu-menu[open]');
  if (m && !m.contains(e.target)) m.open = false;
});

let pfResizeT = null;
window.addEventListener('resize', () => {
  clearTimeout(pfResizeT);
  pfResizeT = setTimeout(() => { if (pfData && $('#pfChart')) pfDrawChart(); }, 150);
});

// ── the item window's figures (charts.js chRenderHolding) ───────────────
// v1.4 (owner): price, float, date of purchase, cost and P/L for one holding;
// they now live in the item window only (the rows lead with value and profit).
function pfFig(k, v, sub, cls) {
  return `<div class="sk-fig ${cls || ''}"><span class="sk-k">${k}</span><span class="sk-v">${v}</span>${sub ? `<span class="sk-s">${sub}</span>` : ''}</div>`;
}
function pfLead(h, cur) {
  const c = pfHoldingCells(h, cur);
  const price = c.valueEach
    ? pfFig('Price', c.valueEach, `${c.afterFeesEach} after fees${c.original ? ' · ' + esc(c.original) : ''}${h.value && h.value.fallback ? ' · ' + esc(h.value.basis) : ''}`, 'sk-price')
    : pfFig('Price', '<span class="muted">no price</span>', '', 'sk-price');
  const fl = pfFloatText(h);
  const flt = fl.text
    ? pfFig('Float', esc(fl.text), fl.note ? esc(fl.note) : (h.exterior ? esc(h.exterior) : ''), 'sk-float' + (fl.note === 'float not available' ? ' sk-nofloat' : ''))
    : pfFig('Float', '<span class="muted">—</span>', 'no wear', 'sk-float');
  const date = h.purchased ? pfFig('Bought', esc(tsDay(h.purchased.at)), esc(h.purchased.how), 'sk-date')
    : pfFig('Bought', '<span class="muted">—</span>', 'no date stored', 'sk-date');
  const cost = h.buy_price != null
    ? pfFig('Cost', money(h.buy_price, h.buy_currency || 'GBP'), h.cost_state === 'estimate' ? '<span class="sk-warn">estimated</span>' : 'each', 'sk-cost')
    : pfFig('Cost', `<span class="muted">${h.cost_state === 'blank' ? 'left blank' : 'none yet'}</span>`, '', 'sk-cost');
  const pl = h.pl != null
    ? pfFig('P/L', `<span class="${toneOf(h.pl)}">${esc(signedMoney(h.pl, cur))}</span>`, `<span class="${toneOf(h.pct)}">${esc(pctText(h.pct))}</span>${h.quantity > 1 ? ' · all ' + h.quantity : ''}`, 'sk-pl')
    : pfFig('P/L', '<span class="muted">—</span>', h.buy_price == null ? 'needs a cost' : 'needs a price', 'sk-pl');
  const be = h.breakeven
    ? pfFig('Break-even', esc(eachMoney(h.breakeven.net_each, cur)), `list at ${esc(eachMoney(h.breakeven.ask_each, cur))}`, 'sk-be')
    : pfFig('Break-even', '<span class="muted">—</span>', 'needs a cost', 'sk-be');
  const t = h.target;
  const tg = pfFig('Target', `<form class="sk-tg" data-pf-target="${esc(h.market_hash_name)}">
      <input type="number" step="0.01" min="0.01" inputmode="decimal" value="${t ? t.net_each : ''}" placeholder="per copy" aria-label="Sell target for ${esc(h.market_hash_name)}, per copy after fees">
      <button type="submit" class="btn">Save</button>${t ? '<button type="button" class="btn btn-ghost sk-tg-clear" data-pf-target-clear="1">Clear</button>' : ''}</form>`,
    t ? (t.reached ? '<span class="pos">reached</span>' : 'per copy, after fees') : 'per copy, after fees', 'sk-target');
  return price + flt + date + cost + pl + be + tg;
}
async function pfTargetSave(form, value) {
  const btns = form.querySelectorAll('button');
  btns.forEach(b => { b.disabled = true; });
  try {
    await api('/api/targets', {body: {market_hash_name: form.dataset.pfTarget, target: value}});
    const sub = form.closest('.sk-fig') && form.closest('.sk-fig').querySelector('.sk-s');
    if (sub) sub.textContent = value == null ? 'cleared' : 'saved';
    if (value == null) form.querySelector('input').value = '';
  } catch (e) {
    const sub = form.closest('.sk-fig') && form.closest('.sk-fig').querySelector('.sk-s');
    if (sub) sub.textContent = e.message;
  }
  btns.forEach(b => { b.disabled = false; });
  if ($('#tab-portfolio') && !$('#tab-portfolio').hidden) await renderPortfolio();
}
document.addEventListener('submit', e => {
  const form = e.target.closest('form[data-pf-target]');
  if (!form) return;
  e.preventDefault();
  const raw = form.querySelector('input').value.trim();
  pfTargetSave(form, raw === '' ? null : Number(raw));
});
document.addEventListener('click', e => {
  const b = e.target.closest('[data-pf-target-clear]');
  if (b) pfTargetSave(b.closest('form[data-pf-target]'), null);
});
function pfDetailsHtml(groups, open) {
  if (!groups.length) return '';
  return `<details class="sk-more"${open ? ' open' : ''}><summary>More details</summary><div class="sk-groups">${groups.map(g =>
    `<section class="sk-group"><h4>${esc(g.title)}</h4><dl>${g.rows.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join('')}</dl></section>`).join('')}</div></details>`;
}
// The Tokens phase (owner, 9 Oct: proven vs redeemed, side by side): what came
// from Tokens is proven by asset ID; what is only known by name is said as such.
function pfTokenPill(h) {
  const t = h.tokens;
  if (!t) return '';
  const proven = t.proven ? `${t.proven} of ${h.quantity} proven` : 'none proven';
  const title = `From Tokens: ${t.proven} of ${h.quantity} copies proven by asset ID. You redeemed ${t.redeemed_here} of this item with Tokens on this account${t.tournament ? ` (${t.tournament})` : ''}. Open Tokens.`;
  return ` <button class="pill pill-accent pf-tok" data-goto="tokens" title="${esc(title)}">Tokens · ${esc(proven)} · ${t.redeemed_here} redeemed</button>`;
}
function pfSparkHtml(name, days, o) {
  const opt = o || {}, w = opt.w || 96, ht = opt.h || 26;
  const m = sparkModel(opt.series, days, opt.until, w, ht);
  if (!m.n) return `<div class="sk-spark sk-spark-none"><span class="muted">no history yet</span></div>`;
  const cls = {up: 'pos', down: 'neg'}[m.trend] || '';
  const pct = m.pct == null ? `<span class="muted">${m.n === 1 ? '1 day so far' : 'no change'}</span>`
    : `<span class="sk-pct ${cls}">${esc(pctText(m.pct))}</span>`;
  const label = `${days}-day trend: ${m.pct == null ? 'not enough days' : (m.pct > 0 ? 'up ' : m.pct < 0 ? 'down ' : 'flat ') + Math.abs(m.pct).toFixed(1) + '%'}`;
  return `<div class="sk-spark"><svg class="sk-svg sk-${m.trend}" viewBox="-3 -3 ${w + 6} ${ht + 6}" width="${w + 6}" height="${ht + 6}" role="img" aria-label="${esc(label)}">
      <path d="${m.path}"/><circle cx="${m.dot[0]}" cy="${m.dot[1]}" r="2.5"/></svg>
    <span class="sk-pct-wrap">${pct}<span class="sk-days muted">${days} d</span></span></div>`;
}
window.pfSparkHtml = pfSparkHtml;
window.pfLeadHtml = pfLead;
window.pfTokenPill = pfTokenPill;
window.pfDetailsFor = h => pfDetailsHtml(pfDetailGroups(h, {account: pfAccountName(h.steamid)}));

window.renderPortfolio = renderPortfolio;
onShow.portfolio = renderPortfolio;
// Merged app: the tracker's sidebar picks Holdings or Unboxings (app.js route()).
// Platform step 4: a copy's "Open in Portfolio" (Changes -> an event's
// window) opens its item window, on the Portfolio once it has loaded.
window.pfOpenHolding = async hid => {
  const has = () => pfData && pfData.holdings.some(x => x.id === hid);
  if (!has()) {
    location.hash = '#portfolio';
    for (let i = 0; i < 40 && !has(); i++) await new Promise(r => setTimeout(r, 250));
  }
  const h = pfData && pfData.holdings.find(x => x.id === hid);
  if (h && window.chOpenHolding) window.chOpenHolding(h, itemOpenSource(h, pfData.hero.source));
  return !!h;
};
window.pfSetView = v => { pfView = pfViewOf(v); pfStore('pf.view', pfView); };
