// The Changes rework (20 Oct 2026): your trade history. The Timeline tab
// lists every buy, sale, trade, opening, trade-up and token, newest first,
// with photos and filters; tapping an event shows both sides valued, tapping
// an item shows its copies, its events and its price chart. The Graphs tab
// draws money in and out, profit from sales and the portfolio's value. The
// words and shapes come from model.js (tlDays, tlItemsLine, tlAmount,
// tlTradeSummary, tlBars), checked by portfolio/tools/check_model.js. Reads
// /api/timeline*.
// Platform step 4 (20 Oct 2026; the owner's Q5/Q11/Q13): filters by category, by
// in or out, by a known price and (trade offers) by state. An event's window
// lists each copy (float, Pattern, stickers, its cost; links to its holding
// and to Inventory), the answer given about it ("Answered automatically",
// Undo, and the answers to choose from once undone: /api/confirmations/*),
// and each item's price that day (the day and the marketplace named, or "not
// recorded") beside today's, an estimate.
'use strict';

const TL_KINDS = [['', 'All'], ['buy,store', 'Bought'], ['sell', 'Sold'], ['trade', 'Traded'], ['unbox', 'Opened'],
  ['trade_up', 'Trade-ups'], ['token', 'Tokens'], ['offer', 'Trade offers'], ['drop,used,storage,read,left,other', 'Other']];
const TL_SOURCES = {steam_market: 'Steam Market', steam_history: 'Steam inventory history', steam_webapi: 'Steam trades',
  steam_store: 'Steam store and tokens', storage_read: 'Storage Unit reads', inventory: 'Inventory reads',
  skinport: 'Skinport', dmarket: 'DMarket', waxpeer: 'Waxpeer', csfloat: 'CSFloat'};
const TL_SIGN = {buy: '+', store: '+', token: '◆', sell: '−', trade: '⇄', unbox: '▢', trade_up: '⇈', drop: '★',
  used: '·', storage: '▣', read: '▣', left: '?', offer: '⇆', other: '·'};
TL_SOURCES.steam_offers = 'Steam trade offers';
let tl = {f: {steamid: '', kind: '', source: '', q: '', period: '', cat: '', dir: '', priced: false, status: ''}, events: [], next: null, total: 0, facets: null, seq: 0};
try { Object.assign(tl.f, JSON.parse(localStorage.getItem('tl.f') || '{}'), {q: ''}); } catch (e) { /* defaults */ }

function tlSaveFilters() { try { localStorage.setItem('tl.f', JSON.stringify({...tl.f, q: ''})); } catch (e) { /* fine */ } }

function tlImg(icon, cls) {
  return icon ? `<img class="${cls || 'tl-img'}" src="${esc(icon)}/96fx72f" alt="" loading="lazy">`
    : `<span class="${cls || 'tl-img'}" aria-hidden="true"></span>`;
}

function tlAcctName(sid) {
  const a = (acctState.accounts || []).find(x => x.steamid === sid);
  return a ? (a.account_name || sid) : (sid ? '…' + sid.slice(-4) : '');
}

function tlManyAccounts() { return (acctState.accounts || []).length > 1; }

function tlWhen(ts) {
  return new Date(ts * 1000).toLocaleTimeString('en-GB', {hour: '2-digit', minute: '2-digit', timeZone: 'UTC'}) + ' UTC';
}

// the period filter -> {since, until} (UTC seconds)
function tlPeriod(p) {
  const now = new Date(), y = now.getUTCFullYear();
  if (p === '30d') return {since: Math.floor(Date.now() / 1000) - 30 * 86400};
  if (p === '90d') return {since: Math.floor(Date.now() / 1000) - 90 * 86400};
  if (/^\d{4}$/.test(p || '')) return {since: Date.UTC(+p, 0, 1) / 1000, until: Date.UTC(+p + 1, 0, 1) / 1000};
  if (p === 'year') return {since: Date.UTC(y, 0, 1) / 1000};
  return {};
}

function tlQuery(before) {
  const f = tl.f, pr = tlPeriod(f.period), q = new URLSearchParams();
  if (f.steamid) q.set('steamid', f.steamid);
  if (f.kind) q.set('kind', f.kind);
  if (f.source) q.set('source', f.source);
  if (f.q) q.set('q', f.q);
  if (f.cat) q.set('cat', f.cat);
  if (f.dir) q.set('dir', f.dir);
  if (f.priced) q.set('priced', '1');
  if (f.status && f.kind === 'offer') q.set('status', f.status);
  if (pr.since) q.set('since', Math.floor(pr.since));
  if (pr.until) q.set('until', Math.floor(pr.until));
  if (before) q.set('before', before);
  return q.toString();
}

function tlFilters() {
  const f = tl.f, fc = tl.facets || {kinds: {}, sources: {}};
  const years = [];
  if (fc.first && fc.last) for (let y = new Date(fc.last * 1000).getUTCFullYear(); y >= new Date(fc.first * 1000).getUTCFullYear(); y--) years.push(String(y));
  const opt = (v, label, cur) => `<option value="${esc(v)}"${v === cur ? ' selected' : ''}>${esc(label)}</option>`;
  // UI redesign 2, step 6: the shared filter bar (kit.css): search, menus, then the kinds as chips
  const acct = tlManyAccounts() ? `<select class="k-select" id="tlAcct" aria-label="Account">${opt('', 'All accounts', f.steamid)}${
    acctState.accounts.map(a => opt(a.steamid, a.account_name || a.steamid, f.steamid)).join('')}</select>` : '';
  const srcs = Object.keys(fc.sources || {}).sort((a, b) => (fc.sources[b] - fc.sources[a]));
  const kinds = TL_KINDS.filter(([k]) => k !== 'offer' || (fc.kinds || {}).offer || f.kind === 'offer');   // offers: only once there are some
  const states = f.kind === 'offer' ? `<select class="k-select" id="tlStatus" aria-label="Offer state">${opt('', 'Any state', f.status)}${
    (fc.offer_states || []).map(s => opt(s, s[0].toUpperCase() + s.slice(1), f.status)).join('')}</select>` : '';
  return `<div class="k-filters tl-filters">
      <label class="k-find tl-q"><span class="sr-only">Search items</span><input id="tlQ" type="search" placeholder="Search an item" value="${esc(f.q)}" autocomplete="off"></label>
      ${acct}
      <select class="k-select" id="tlSrc" aria-label="Where">${opt('', 'Everywhere', f.source)}${srcs.map(s => opt(s, TL_SOURCES[s] || s, f.source)).join('')}</select>
      <select class="k-select" id="tlPer" aria-label="When">${opt('', 'All time', f.period)}${opt('30d', 'Last 30 days', f.period)}${opt('90d', 'Last 90 days', f.period)}${years.map(y => opt(y, y, f.period)).join('')}</select>
      <select class="k-select" id="tlCat" aria-label="Category">${opt('', 'Every category', f.cat)}${(fc.categories || []).map(c => opt(c, c, f.cat)).join('')}</select>
      <select class="k-select" id="tlDir" aria-label="In or out">${opt('', 'In and out', f.dir)}${opt('in', 'Came in', f.dir)}${opt('out', 'Went out', f.dir)}</select>
      ${states}
      <label class="k-chip tl-check"><input type="checkbox" id="tlPriced"${f.priced ? ' checked' : ''}> With a price only</label>
    </div>
    <div class="k-filters tl-kinds" role="group" aria-label="Kind">${kinds.map(([k, label]) =>
      `<button type="button" class="k-chip" aria-pressed="${f.kind === k}" data-tl-kind="${k}">${esc(label)}</button>`).join('')}</div>`;
}

function tlRow(e) {
  const a = tlAmount(e), pics = [...e.items_in, ...e.items_out].slice(0, 2);
  const sub = [e.title || e.label, tlManyAccounts() ? tlAcctName(e.steamid) : '', tlWhen(e.ts)].filter(Boolean).join(' · ');
  const line = tlItemsLine(e) || e.title || e.label;
  return `<button class="tl-ev" data-tl-ev="${e.id}">
    <span class="tl-pics" aria-hidden="true">${pics.length ? pics.map(p => tlImg(p.icon)).join('') : `<span class="tl-img tl-glyph">${esc(TL_SIGN[e.kind] || '·')}</span>`}</span>
    <span class="tl-main"><span class="tl-line">${esc(line)}</span><span class="tl-sub muted">${esc(sub)}</span></span>
    <span class="tl-amt ${a.tone}">${esc(a.text)}</span></button>`;
}

function tlList() {
  if (!tl.events.length) {
    const any = tl.facets && Object.keys(tl.facets.kinds || {}).length;
    return `<p class="muted tl-none">${any ? 'Nothing matches these filters.' : 'No history yet. It fills in as your Steam Market history and inventory are read.'}</p>`;
  }
  return tlDays(tl.events).map(d => `<section class="tl-day"><h3 class="tl-dayhead">${esc(d.label)}</h3>${d.events.map(tlRow).join('')}</section>`).join('')
    + (tl.next ? `<button type="button" class="k-btn k-ghost tl-more" id="tlMore">Show more (${tl.events.length.toLocaleString('en-GB')} of ${tl.total.toLocaleString('en-GB')})</button>`
      : `<p class="muted tl-end">${tl.total.toLocaleString('en-GB')} event${tl.total === 1 ? '' : 's'}.${tlBackLine()}</p>`);
}

// how far back Steam's inventory history has been read (it is read further back slowly, from spare requests)
function tlBackLine() {
  const b = Object.entries(tl.back || {});
  if (!b.length) return '';
  const parts = b.map(([sid, x]) => `${tlManyAccounts() ? tlAcctName(sid) + ': ' : ''}${x.oldest ? 'from ' + tsDay(x.oldest) : 'not read yet'}${x.done ? ', all of it' : ', reading further back'}`);
  return ` Steam's inventory history ${parts.join('; ')}.`;
}

async function tlLoad(box, more) {
  const seq = ++tl.seq;
  let r;
  try { r = (await api('/api/timeline?' + tlQuery(more ? tl.next : null))).data; } catch (e) {
    if (seq === tl.seq && box.isConnected) box.innerHTML = `<div class="k-notice k-bad">${esc(e.message)}</div>`;
    return;
  }
  if (seq !== tl.seq || !box.isConnected) return;  // a newer filter won, or another tab is showing
  tl.events = more ? tl.events.concat(r.events) : r.events;
  tl.next = r.next; tl.total = r.total; tl.back = r.history_back;
  const first = !tl.facets;
  tl.facets = r.facets;
  if (first || !$('#tlFilters')) { box.innerHTML = `<div id="tlFilters">${tlFilters()}</div><div id="tlList"></div>`; tlWire(box); }
  $('#tlList').innerHTML = tlList();
}

let tlQTimer = null;
function tlWire(box) {
  const q = $('#tlQ');
  if (q) q.addEventListener('input', () => {
    clearTimeout(tlQTimer);
    tlQTimer = setTimeout(() => { tl.f.q = q.value.trim(); tlLoad(box); }, 300);
  });
  for (const [id, key] of [['#tlAcct', 'steamid'], ['#tlSrc', 'source'], ['#tlPer', 'period'], ['#tlCat', 'cat'], ['#tlDir', 'dir'],
    ['#tlStatus', 'status']]) {
    const el = $(id);
    if (el) el.addEventListener('change', () => { tl.f[key] = el.value; tlSaveFilters(); tlLoad(box); });
  }
  const pr = $('#tlPriced');
  if (pr) pr.addEventListener('change', () => { tl.f.priced = pr.checked; tlSaveFilters(); tlLoad(box); });
}

async function tlRender(box) {
  box.innerHTML = '<div class="muted">Loading your history…</div>';
  tl.facets = null;
  await tlLoad(box);
}

document.addEventListener('click', ev => {
  const k = ev.target.closest('[data-tl-kind]');
  if (k) {
    const was = tl.f.kind;
    tl.f.kind = k.dataset.tlKind; tlSaveFilters();
    if ((was === 'offer') !== (tl.f.kind === 'offer')) { tl.f.status = ''; const f = $('#tlFilters'); if (f) f.remove(); }   // the offer state comes and goes
    document.querySelectorAll('[data-tl-kind]').forEach(b => b.setAttribute('aria-pressed', b.dataset.tlKind === tl.f.kind));
    tlLoad($('#tlBox'));
    return;
  }
  if (ev.target.closest('#tlMore')) { ev.target.closest('#tlMore').disabled = true; tlLoad($('#tlBox'), true); return; }
  const ans = ev.target.closest('[data-tl-undo], [data-tl-act]');
  if (ans && ans.closest('#tlModal')) { tlAnswerAct(ans); return; }
  const ho = ev.target.closest('[data-tl-holding]');
  if (ho) { tlClose(); if (window.pfOpenHolding) window.pfOpenHolding(+ho.dataset.tlHolding); return; }
  const inv = ev.target.closest('[data-tl-inv]');
  if (inv) { tlClose(); try { window.parent.invShowCopy(inv.dataset.tlInv, inv.dataset.tlInvname); } catch (err) { /* not framed */ } return; }
  const e = ev.target.closest('[data-tl-ev]');
  if (e) { tlOpenEvent(+e.dataset.tlEv); return; }
  const it = ev.target.closest('[data-tl-item]');
  if (it) { tlOpenItem(it.dataset.tlItem); return; }
  if (ev.target.closest('[data-tl-close]')) tlClose();
  if (ev.target.id === 'tlModal') tlClose();
  const gr = ev.target.closest('[data-tl-grange]');
  if (gr) { tlG.range = gr.dataset.tlGrange; tlGraphs($('#tlBox')); }
});
document.addEventListener('keydown', ev => { if (ev.key === 'Escape' && $('#tlModal') && !$('#tlModal').hidden) tlClose(); });

// ── one event, one item (a dialog) ───────────────────────────────────────

let tlBack = [];
function tlModal(title, html, keep) {
  let m = $('#tlModal');
  if (!m) {
    document.body.insertAdjacentHTML('beforeend', `<div class="k-dialog k-side" id="tlModal" hidden role="dialog" aria-modal="true" aria-labelledby="tlTitle">
      <div class="k-dialog-box tl-box"><div class="tl-head"><h2 id="tlTitle"></h2><button class="btn btn-ghost btn-sm" data-tl-close="1">Close</button></div><div id="tlBody"></div></div></div>`);
    m = $('#tlModal');
  }
  const box = m.querySelector('.tl-box'), top = keep ? box.scrollTop : 0;
  $('#tlTitle').textContent = title;
  $('#tlBody').innerHTML = html;
  m.hidden = false;
  box.scrollTop = top;
}

function tlClose() { const m = $('#tlModal'); if (m) m.hidden = true; }

// Q13: what was paid or received is the event's own figure; each item's
// price that day is the one recorded (the day and the marketplace named),
// never today's; today's is labelled an estimate.
function tlThenText(x, day) {
  if (x.then == null) return 'Price that day: not recorded';
  const when = x.then_day === day ? 'that day' : `on ${dayLong(x.then_day)}`;
  return `Price ${when} (${x.then_market || x.then_source}): ${money(x.then, 'GBP')}`;
}

function tlItemRow(x, day) {
  const vals = day !== undefined;
  return `<button class="tl-item" data-tl-item="${esc(x.name)}">${tlImg(x.icon)}<span class="tl-main"><span class="tl-line">${esc(x.name)}</span>${
    vals ? `<span class="tl-sub muted tl-prices">${esc(tlThenText(x, day))} · Today · estimate: ${esc(x.now == null ? 'no price' : money(x.now, 'GBP'))}</span>` : ''}</span></button>`;
}

// One copy the event moved: its details, where it is now, what it cost.
function tlCopyRow(c, e) {
  const bits = [c.wear, c.float != null ? `Float ${Number(c.float).toFixed(6)}` : '', c.pattern != null ? `Pattern ${c.pattern}` : ''].filter(Boolean);
  const applied = [...(c.stickers || []).map(n => n.replace(/^Sticker \| /, '')), ...(c.charms || []).map(n => n.replace(/^Charm \| /, ''))];
  const cost = c.cost != null ? `${money(c.cost, c.cost_currency || 'GBP')} (${c.cost_label})` : 'No cost yet';
  const links = c.held ? `<span class="tl-links"><button class="btn btn-ghost btn-sm" data-tl-holding="${c.holding_id}">Open in Portfolio</button>${
    window.parent !== window && window.parent.invShowCopy ? `<button class="btn btn-ghost btn-sm" data-tl-inv="${esc(e.steamid)}" data-tl-invname="${esc(c.name)}">Show in Inventory</button>` : ''}</span>` : '';
  return `<div class="tl-copy"><div class="tl-main"><span class="tl-line">${esc(c.name)} <span class="pill">${esc(c.category)}</span></span>
      <span class="tl-sub muted">${esc([...bits, applied.length ? `On it: ${applied.join(', ')}` : ''].filter(Boolean).join(' · ') || 'No float or Pattern recorded')}</span>
      <span class="tl-sub muted">${c.side === 'in' ? 'Came in' : 'Went out'} · ${esc(c.state)}${c.unit ? ` (${esc(c.unit)})` : ''} · cost ${esc(cost)}</span></div>${links}</div>`;
}

// The answers about the event's copies, alike ones together: "Answered
// automatically" (or yours) with Undo; once undone, the answers to choose.
function tlAnswerGroups(answers) {
  const by = new Map();
  for (const a of answers || []) {
    const k = [a.name, a.change, a.answered, a.decision, a.auto, a.by_read, a.venue, a.price_needed].join('|');
    const g = by.get(k) || {...a, ids: []};
    g.ids.push(a.id);
    by.set(k, g);
  }
  return [...by.values()];
}

function tlAnswerRow(g, i) {
  const n = g.ids.length, who = n > 1 ? `${n} copies of ${g.name}` : g.name;
  if (g.answered) {
    const amt = g.amount != null ? ` · ${money(g.amount, g.currency || 'GBP')}${n > 1 ? ' each' : ''}` : '';
    const tag = g.by_read ? '<span class="pill">Storage Units read</span>' : g.auto ? '<span class="pill pill-accent">Answered automatically</span>' : '<span class="pill">Your answer</span>';
    const act = g.can_undo ? `<button class="btn btn-ghost btn-sm" data-tl-undo="${i}">${n > 1 ? `Undo all ${n}` : 'Undo'}</button>`
      : g.by_read ? '<span class="muted tl-note">Undo that read in Inventory, beside the account.</span>' : '';
    return `<div class="tl-answer"><div class="tl-main"><span class="tl-line">${tag} ${esc(g.label)}${esc(amt)}</span><span class="tl-sub muted">${esc(who)}</span></div>${act}</div>`;
  }
  const price = g.choices.some(c => c.action === 'sold') && g.price_needed
    ? `<input class="input tl-price" inputmode="decimal" placeholder="${g.venue === 'csfloat' ? 'Sold for (£)' : '£ price'}" aria-label="Sale price" data-tl-price="${i}" value="${g.proposal ? esc(String(g.proposal.price)) : ''}">` : '';
  return `<div class="tl-answer open"><div class="tl-main"><span class="tl-line"><span class="pill pill-warn">Not answered</span> ${esc(who)}</span>
      <span class="tl-sub muted">${g.change === 'unregistered' ? 'Not in your 5 Aug workbook: count it?' : g.change === 'never_seen' ? 'Bought, never seen by a read' : 'What happened to it?'}${
        g.venue === 'csfloat' ? " CSFloat's fee is taken off a sale's price." : ''}</span></div>
    <div class="tl-acts">${price}${g.choices.map(c => `<button class="btn btn-sm${c.action === 'not_mine' || c.action === 'ignore' ? ' btn-ghost' : ''}" data-tl-act="${i}" data-tl-action="${c.action}">${esc(c.label)}</button>`).join('')}</div></div>`;
}

let tlEv = null, tlGroups = [];
async function tlOpenEvent(id, keep) {
  if (!keep) tlModal('Loading…', '');
  let e;
  try { e = (await api('/api/timeline/event?id=' + id)).data; } catch (err) { tlModal('Not found', `<div class="notice bad">${esc(err.message)}</div>`); return; }
  tlEv = e;
  tlGroups = tlAnswerGroups(e.answers);
  const a = tlAmount(e), s = tlTradeSummary(e);
  const side = (label, sd) => sd.items.length ? `<div class="tl-side"><h3>${esc(label)} <span class="muted">${esc(money(sd.now, 'GBP'))} today · estimate</span></h3>${sd.items.map(x => tlItemRow(x, e.day)).join('')}</div>` : '';
  const meta = [dayLong(e.day) + ', ' + tlWhen(e.ts), tlManyAccounts() ? tlAcctName(e.steamid) : '', TL_SOURCES[e.source] || e.source].filter(Boolean).join(' · ');
  const det = e.detail || {};
  const paid = a.text ? `<p class="tl-big ${a.tone}">${esc(a.text)} <span class="muted tl-paidlabel">${e.amount < 0 ? 'paid' : 'received'}</span></p>` : '';
  const extra = e.kind === 'sell' && det.fee != null ? `<p class="muted">Sold for ${esc(money(det.price, e.currency))}, fee ${esc(money(det.fee, e.currency))}.</p>`
    : e.kind === 'read' && det.after ? `<p class="muted">${esc((det.before || {}).copies || 0)} → ${esc(det.after.copies)} copies counted after the read.</p>`
    : e.kind === 'offer' ? `<p class="muted">${esc(det.incoming ? 'Sent to you' : 'Sent by you')} · ${esc(det.state || '')}</p>` : '';
  const copies = e.copies || [];
  const answers = tlGroups.length ? `<h3>What the Portfolio did</h3><div class="tl-answers" id="tlAnswers">${tlGroups.map(tlAnswerRow).join('')}</div>` : '';
  const copyList = copies.length ? `<details class="tl-copies"${copies.length <= 6 ? ' open' : ''}><summary>Each copy (${copies.length.toLocaleString('en-GB')})</summary>${copies.map(c => tlCopyRow(c, e)).join('')}</details>` : '';
  tlModal(e.title || e.label, `<p class="muted tl-meta">${esc(meta)}</p>
    ${paid}${extra}
    ${s.line ? `<div class="notice tl-verdict ${s.tone}"><strong>${esc(s.line)}</strong><br><span class="muted">${esc(s.then)}${s.note ? ' · ' + esc(s.note) : ''}</span></div>` : ''}
    <div class="tl-sides">${side(e.items_out.length && e.items_in.length ? 'You gave' : 'Went out', e.out)}${side(e.items_out.length && e.items_in.length ? 'You got' : 'Came in', e.in)}</div>
    ${answers}<div id="tlAnsMsg" role="status"></div>${copyList}`, keep);
}

// An Undo or an answer from the event's window, then the window read again.
async function tlAnswerAct(t) {
  const g = tlGroups[+(t.dataset.tlUndo || t.dataset.tlAct)];
  if (!g || !tlEv) return;
  const msg = $('#tlAnsMsg');
  t.disabled = true;
  try {
    if (t.dataset.tlUndo) {
      for (const id of g.ids) await api('/api/confirmations/undo', {body: {id}});
    } else {
      const action = t.dataset.tlAction, inp = $(`[data-tl-price="${t.dataset.tlAct}"]`), price = inp && inp.value.trim() ? inp.value.trim() : null;
      const venue = action === 'sold' && g.venue === 'csfloat' ? 'csfloat' : null;
      if (g.ids.length > 1 && !price && !venue) await api('/api/confirmations/act_many', {body: {ids: g.ids, action}});
      else for (const id of g.ids) await api('/api/confirmations/act', {body: {id, action, price, venue}});
    }
  } catch (err) {
    t.disabled = false;
    if (msg) msg.innerHTML = `<div class="notice bad">${esc(err.message)}</div>`;
    return;
  }
  await tlOpenEvent(tlEv.id, true);
}
async function tlOpenItem(name) {
  tlModal(name, '<div class="muted">Loading…</div>');
  let d;
  try { d = (await api('/api/timeline/item?name=' + encodeURIComponent(name))).data; } catch (err) { tlModal(name, `<div class="notice bad">${esc(err.message)}</div>`); return; }
  const copies = d.copies || [];
  const row = c => `<tr><td>${esc(tlManyAccounts() ? tlAcctName(c.steamid) : '')}</td><td>${esc(c.state)}</td><td>${c.first_seen_at ? esc(tsDay(c.first_seen_at)) : '—'}</td>
    <td>${c.float != null ? esc(Number(c.float).toFixed(6)) : '—'}</td><td>${c.paint_seed != null ? esc(c.paint_seed) : '—'}</td></tr>`;
  const head = `<div class="tl-itemhead">${tlImg(d.icon, 'tl-hero')}<div><p class="tl-big">${d.held ? `${d.held.toLocaleString('en-GB')} held` : 'None held now'}</p>
    <p class="muted">${d.now != null ? `${esc(money(d.now, 'GBP'))} each at its best place to sell` : 'No price yet'}${d.held && d.now != null ? ` · ${esc(money(d.now * d.held, 'GBP'))} in all` : ''}</p></div></div>`;
  tlModal(name, `${head}
    <div class="card tl-chartcard"><h3>Price ${d.series && d.series.market ? `<span class="muted">(${esc(d.series.market)})</span>` : ''}</h3><div class="chart" id="tlChart"></div>
      <p class="muted tl-legend"><span class="tl-dot in"></span> came in <span class="tl-dot out"></span> went out</p></div>
    <h3>History <span class="muted">(${d.events.length})</span></h3><div class="tl-evlist">${d.events.slice(0, 100).map(tlRow).join('') || '<p class="muted">No events name this item.</p>'}</div>
    ${copies.length ? `<details class="tl-copies"><summary>Copies (${copies.length.toLocaleString('en-GB')})</summary><div class="tl-tablewrap"><table class="tl-table">
      <thead><tr><th>${tlManyAccounts() ? 'Account' : ''}</th><th>Where</th><th>First seen</th><th>Float</th><th>Pattern</th></tr></thead>
      <tbody>${copies.slice(0, 200).map(row).join('')}</tbody></table></div></details>` : ''}`);
  const box = $('#tlChart');
  if (box && window.chDraw) {
    const marks = (d.marks || []).map(m => ({day: tlDays([{ts: m.ts}])[0].day, side: m.side,
      title: `${m.side === 'in' ? 'Came in' : 'Went out'} ${tsDay(m.ts)}${m.amount != null ? ': ' + signedMoney(m.amount, m.currency || 'GBP') : ''}`}));
    chDraw(box, {...(d.series || {}), title: name}, 'price', {each: true, marks});
  }
}

// ── graphs ───────────────────────────────────────────────────────────────

const tlG = {range: (() => { try { return localStorage.getItem('tl.grange') || 'all'; } catch (e) { return 'all'; } })()};
const TL_GRANGES = [['all', 'All time'], ['1y', '12 months'], ['year', 'This year']];

function tlBarSvg(months, keys, labels, width) {
  const height = width < 480 ? 180 : 220, padL = 56;
  const g = tlBars(months, keys, {width, height, padL, padR: 8, padT: 10, padB: 26, yTickCount: width < 480 ? 3 : 4, xTickCount: width < 480 ? 3 : 6});
  if (g.empty) return '<div class="chart-empty muted">Nothing in this range.</div>';
  const yl = v => money(v, 'GBP').replace(/\.00$/, '');
  const total = k => months.reduce((s, m) => s + (Number(m[k]) || 0), 0);
  return `<svg class="tl-bars" viewBox="0 0 ${width} ${height}" width="${width}" height="${height}" role="img" aria-label="${esc(keys.map((k, i) => `${labels[i]} ${money(total(k), 'GBP')}`).join(', '))}">
    ${g.yTicks.map(t => `<line class="ch-grid" x1="${padL}" x2="${width - 8}" y1="${t.y}" y2="${t.y}"/><text class="ch-axis" x="${padL - 6}" y="${t.y + 4}" text-anchor="end">${esc(yl(t.v))}</text>`).join('')}
    ${g.bars.map(b => `<rect class="tl-bar tl-bar-${b.key}${b.v < 0 ? ' neg' : ''}" x="${b.x}" y="${b.y}" width="${b.w}" height="${b.h}"><title>${esc(`${b.month} · ${labels[keys.indexOf(b.key)]}: ${money(b.v, 'GBP')}`)}</title></rect>`).join('')}
    <line class="tl-zero" x1="${padL}" x2="${width - 8}" y1="${g.zero}" y2="${g.zero}"/>
    ${g.xTicks.map((t, k) => `<text class="ch-axis" x="${t.x}" y="${height - 8}" text-anchor="${k === 0 && g.xTicks.length > 1 ? 'start' : k === g.xTicks.length - 1 && g.xTicks.length > 1 ? 'end' : 'middle'}">${esc(t.label)}</text>`).join('')}</svg>`;
}

async function tlGraphs(box) {
  try { localStorage.setItem('tl.grange', tlG.range); } catch (e) { /* fine */ }
  const now = Date.now() / 1000, y = new Date().getUTCFullYear();
  const since = tlG.range === '1y' ? Math.floor(now - 365 * 86400) : tlG.range === 'year' ? Date.UTC(y, 0, 1) / 1000 : null;
  const sid = tl.f.steamid;
  const bw = Math.max(260, Math.round((box.clientWidth || 600) - 34));     // the card's inside: pixels, so text keeps its size
  box.innerHTML = '<div class="muted">Loading graphs…</div>';
  let d;
  try { d = (await api('/api/timeline/graphs?' + new URLSearchParams({...(sid ? {steamid: sid} : {}), ...(since ? {since} : {})}))).data; } catch (e) {
    if (box.isConnected) box.innerHTML = `<div class="k-notice k-bad">${esc(e.message)}</div>`;
    return;
  }
  if (!box.isConnected) return;                   // another tab is showing
  const sum = k => d.months.reduce((s, m) => s + (m[k] || 0), 0);
  const inn = sum('in'), out = sum('out'), profit = sum('profit'), noCost = sum('no_cost');
  const seg = `<div class="k-seg" role="group" aria-label="Range">${TL_GRANGES.map(([k, l]) => `<button type="button" aria-pressed="${k === tlG.range}" data-tl-grange="${k}">${l}</button>`).join('')}</div>`;
  box.innerHTML = `<div class="tl-gtop">${seg}${sid ? `<span class="muted">${esc(tlAcctName(sid))} only (set in Timeline)</span>` : ''}</div>
    <div class="k-cards tl-totals">
      <div class="k-card tl-tot"><span class="k-k">Money in</span><span class="k-v k-up">${esc(money(inn, 'GBP'))}</span></div>
      <div class="k-card tl-tot"><span class="k-k">Money out</span><span class="k-v k-down">${esc(money(out, 'GBP'))}</span></div>
      <div class="k-card tl-tot"><span class="k-k">Net</span><span class="k-v">${esc(signedMoney(inn - out, 'GBP'))}</span></div>
      <div class="k-card tl-tot"><span class="k-k">Profit from sales</span><span class="k-v ${profit >= 0 ? 'k-up' : 'k-down'}">${esc(signedMoney(profit, 'GBP'))}</span></div>
    </div>
    <section class="tl-graph"><h3>Money in and out, per month</h3>${tlBarSvg(d.months, ['in', 'out'], ['In', 'Out'], bw)}
      <p class="muted tl-legend"><span class="tl-dot in"></span> in (sales) <span class="tl-dot out"></span> out (purchases, tokens) · ${esc(d.basis.money)}</p></section>
    <section class="tl-graph"><h3>Profit from sales, per month</h3>${tlBarSvg(d.months, ['profit'], ['Profit'], bw)}
      <p class="muted tl-legend">${esc(d.basis.profit)}${noCost ? ` ${noCost.toLocaleString('en-GB')} sale${noCost === 1 ? '' : 's'} of items with no cost ${noCost === 1 ? 'is' : 'are'} left out.` : ''}</p></section>
    <section class="tl-graph"><h3>Portfolio value</h3><div class="chart" id="tlValue"></div><p class="muted tl-legend">${esc((d.value && d.value.basis) || '')}</p></section>
    <section class="tl-graph"><h3>Most traded</h3><div class="tl-top">${d.top.map(t => `<button class="tl-item" data-tl-item="${esc(t.name)}">${tlImg(t.icon)}<span class="tl-main"><span class="tl-line">${esc(t.name)}</span><span class="tl-sub muted">${t.count.toLocaleString('en-GB')} time${t.count === 1 ? '' : 's'} bought, sold or traded</span></span></button>`).join('') || '<p class="muted">Nothing yet.</p>'}</div></section>`;
  const vb = $('#tlValue');
  if (vb && window.chDraw) chDraw(vb, {...(d.value || {}), title: 'Portfolio value'}, 'value',
    {big: true, tip: p => ({value: money(p.value, d.value.currency || 'GBP'), title: dayLong(p.day), lines: [`${p.valued} of ${p.of} items priced`]})});
}

window.tlRender = tlRender;
window.tlGraphs = tlGraphs;
