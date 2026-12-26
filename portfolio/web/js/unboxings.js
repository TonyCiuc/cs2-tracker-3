// Portfolio, Unboxings (v1.1, owner 2026-10-01): one tab per kind, each with
// its own data and the same six ribbons (total spent, opened, average cost,
// value now, P/L after the chosen marketplace's fees, ROI):
//   Cases & Capsules (one summary, filter All / Cases / Capsules), Terminals,
//   Souvenir packages, Other unboxables, Trade-ups, Tokens.
// Unknown costs are listed and counted ("cost unknown"), never dropped.
// Every value names the marketplace that priced it. A part with no recorded
// cost can be typed in place (through its flag, so Undo is on Flags).
'use strict';

const UB_TABS = [['cases', 'Cases & Capsules'], ['terminals', 'Terminals'], ['souvenirs', 'Souvenir packages'],
  ['other', 'Other unboxables'], ['tradeups', 'Trade-ups'], ['tokens', 'Tokens']];
const UB_KINDS = [['', 'All'], ['case', 'Cases'], ['capsule', 'Capsules']];
const ubRemember = (k, d, ok) => { try { const v = localStorage.getItem(k); return ok(v) ? v : d; } catch (e) { return d; } };
let ubTab = ubRemember('ub.tab', 'cases', v => UB_TABS.some(t => t[0] === v));
let ubKind = ubRemember('ub.kind', '', v => UB_KINDS.some(t => t[0] === v));
let ubCounts = null;
let ubData = null;
let ubNotice = '';
let ubBox = null, ubQuery = null;

function ubIcon(icon) {
  return icon ? `<img class="h-icon" src="${esc(icon)}/96fx72f" alt="" loading="lazy">`
    : '<span class="h-icon" aria-hidden="true"></span>';
}

function ubWhen(ts) {
  return ts ? new Date(ts * 1000).toLocaleDateString('en-GB', {day: 'numeric', month: 'short', year: 'numeric'}) : '?';
}

function ubParts(o) {
  const known = o.parts.map(p => `${esc(p.name)} <span class="muted">${money(p.cost, 'GBP')} · ${esc(p.from)}</span>`);
  const keyless = !o.parts.concat(o.missing).some(p => p.role === 'key') ? ' <span class="muted">· no key (Steam lists none)</span>' : '';
  return known.concat(o.missing.map(m => `${esc(m.name)} <span class="pill pill-warn">cost unknown</span>`)).join(' + ') + keyless;
}

function ubMissing(o) {
  return o.missing.map(m => `<div class="ub-type">
      <div class="muted corr-sub">${esc(m.name)}: ${esc(m.why)}.</div>
      ${m.flag_id ? `<div class="ub-type-row"><label class="muted corr-sub" for="ubv${m.flag_id}">What it cost (£)</label>
        <input id="ubv${m.flag_id}" class="input ub-input" inputmode="decimal" placeholder="0.00" data-ub-value="${m.flag_id}">
        <button class="btn btn-sm" data-ub-type="${m.flag_id}">Save</button></div>` : ''}
    </div>`).join('');
}

// The four numbers every row shows; the value says which marketplace priced it.
function ubNums(o, cur, mk) {
  const cost = o.cost == null ? '<span class="pill pill-warn">cost unknown</span>'
    : `${money(o.cost, 'GBP')}${o.cost_basis === 'holding' ? ' <span class="h-sub">your cost</span>' : ''}`;
  const val = o.value_each == null ? `<span class="muted">${o.held ? 'no price' : 'no longer held'}</span>`
    : `${money(o.value_each, cur)}<span class="h-sub ub-mk">${esc(o.priced_by || mk)}</span>`;
  const net = o.net_each == null ? '<span class="muted">—</span>' : money(o.net_each, cur);
  const pl = o.pl == null ? '<span class="muted">—</span>'
    : `<span class="${o.pl > 0 ? 'pos' : o.pl < 0 ? 'neg' : ''}">${o.pl < 0 ? '-' : o.pl > 0 ? '+' : ''}${money(Math.abs(o.pl), cur)}</span>${o.pct != null ? ` <span class="h-sub">${(o.pct > 0 ? '+' : '') + o.pct.toFixed(1)}%</span>` : ''}`;
  // v1.4: value first (as the holdings rows), then after fees, cost, P/L
  return `<dl class="ub-nums">
      <div><dt>Value now</dt><dd>${val}</dd></div>
      <div><dt>After ${esc(mk)}’s fees</dt><dd>${net}</dd></div>
      <div><dt>Cost</dt><dd>${cost}</dd></div>
      <div><dt>P/L</dt><dd>${pl}</dd></div>
    </dl>`;
}

// v1.4: what went in (parts and their costs) under "More details".
function ubMore(title, html) {
  return `<details class="sk-more ub-more"><summary>More details</summary><div class="sk-groups"><section class="sk-group"><h4>Origin &amp; purchase</h4>
    <div class="corr-sub">${esc(title || '')}</div><div class="corr-sub ub-parts">${html}</div></section></div></details>`;
}

const UB_KIND_LABEL = {case: 'Case', capsule: 'Capsule', terminal: 'Terminal', souvenir: 'Souvenir package', other: 'Other'};

function ubOpeningRow(o, cur, mk) {
  const out = o.output || {name: '(Steam named nothing)'};
  return `<div class="ub-row">
    <div class="ub-item">${ubIcon(o.icon)}<div class="corr-main"><div class="corr-name">${esc(out.name)}</div>
      <div class="muted corr-sub">${esc(ubWhen(o.at))} · ${esc(UB_KIND_LABEL[o.container_kind] || 'Other')}${o.missing.length ? ' · <span class="pill pill-warn">cost unknown</span>' : ''}</div>
      ${ubMissing(o)}${ubMore(o.description, ubParts(o))}</div></div>
    ${ubNums(o, cur, mk)}
  </div>`;
}

function ubTradeRow(t, cur, mk) {
  const inputs = t.inputs.map(i => `${esc(i.name)} <span class="muted">${money(i.cost, 'GBP')}</span>`)
    .concat(t.missing.map(m => `${esc(m.name)} <span class="pill pill-warn">${esc(m.why)}</span>`)).join(' + ');
  return `<div class="ub-row">
    <div class="ub-item">${ubIcon(t.icon)}<div class="corr-main"><div class="corr-name">${esc(t.name)}</div>
      <div class="muted corr-sub">${esc(ubWhen(t.at))} · trade-up of ${t.inputs.length + t.missing.length} items</div>
      ${t.total == null ? `<div class="muted corr-sub">${esc(t.reason)}</div>` : ''}${ubMore('Inputs', inputs)}</div></div>
    ${ubNums(t, cur, mk)}
  </div>`;
}

function ubTokenRow(r, cur, mk) {
  return `<div class="ub-row">
    <div class="ub-item">${ubIcon(r.icon)}<div class="corr-main"><div class="corr-name">${esc(r.name)}</div>
      <div class="muted corr-sub">${esc(ubWhen(r.at))} · ${esc(r.skin_type)}${r.tournament ? ' · ' + esc(r.tournament) : ''}</div>
      <div class="muted corr-sub">${r.tokens.toLocaleString('en-GB')} tokens${r.refunded_tokens ? ` (${r.refunded_tokens} refunded)` : ''}</div></div></div>
    ${ubNums(r, cur, mk)}
  </div>`;
}

function ubProposals(p, what) {
  if (!p || (!p.pending.length && !p.applied.length && !(p.withdrawn || []).length)) return '';
  const row = c => `<div class="corr">
      <div class="corr-main"><div class="corr-name">${esc(c.name)}</div><div class="muted corr-sub">${esc(c.source_note || '')}</div></div>
      <div class="corr-price">${c.current_buy_price != null ? `<s class="muted">${money(c.current_buy_price, 'GBP')}</s> → ` : ''}<strong>${money(c.suggested_buy_price, c.currency)}</strong>${c.total_count > 1 ? ' each' : ''}</div>
      <div class="corr-act">${c.status === 'pending'
        ? `<button class="btn btn-sm" data-corr-apply="${c.id}">Apply</button><button class="btn btn-ghost btn-sm" data-corr-dismiss="${c.id}">Dismiss</button>`
        : `<button class="btn btn-ghost btn-sm" data-corr-revert="${c.id}">Undo</button>`}</div></div>`;
  return `<div class="card" id="ubProposals"><div class="corr-head"><div><strong>${esc(what)}: proposed cost (${p.pending.length})</strong>
      <div class="muted corr-sub">From what you actually paid (Steam Market purchases, tokens, or a cost on the parts). Never from market prices. When you already hold other copies, it is the holding’s new average, and only when every copy’s cost is known. Nothing is costed until you tap Apply.</div></div></div>
    ${p.pending.map(row).join('')}
    ${p.applied.length ? `<details><summary class="muted">Applied (${p.applied.length})</summary>${p.applied.map(row).join('')}</details>` : ''}
    ${withdrawnBlock(p.withdrawn)}</div>`;
}

function ubTabBar() {
  const label = ([k, name]) => {
    const n = ubCounts && ubCounts[k] != null ? ` <span class="k-n">${ubCounts[k]}</span>` : '';
    return `<button type="button" role="tab" class="k-tab" aria-selected="${k === ubTab}" data-ub-tab="${k}">${esc(name)}${n}</button>`;
  };
  return `<div class="k-tabs ub-tabs" role="tablist" aria-label="Unboxings">${UB_TABS.map(label).join('')}</div>`;
}

const UB_EMPTY = {
  cases: 'No cases or capsules opened yet. One you open shows here after the next inventory read and Steam’s history.',
  terminals: 'No terminals opened yet.', souvenirs: 'No souvenir packages opened yet.',
  other: 'Nothing else opened yet (graffiti boxes, music kit boxes, gift packages…).',
  tradeups: 'No trade-ups yet. One shows here after the next inventory read and Steam’s history.',
  tokens: 'No token redemptions read yet. Sign in with Steam in Settings; Tokens reads them.',
};

function ubHtml(v) {
  const cur = v.currency || 'GBP', mk = v.source_label;
  const notice = ubNotice ? `<div class="notice">${ubNotice}</div>` : '';
  const filter = ubTab === 'cases' ? `<div class="k-seg ub-kinds" role="group" aria-label="Cases or capsules">${UB_KINDS.map(([k, name]) =>
    `<button type="button" aria-pressed="${k === ubKind}" data-ub-kind="${k}">${name}</button>`).join('')}</div>` : '';
  const ribbons = unboxRibbons(v).map(r => `<div class="card ub-ribbon ub-ribbon-${r.key}">
      <div class="pf-k">${esc(r.title)}</div><div class="pf-v ${r.cls}">${esc(r.value)}</div>${r.sub ? `<div class="muted corr-sub">${esc(r.sub)}</div>` : ''}</div>`).join('');
  const notes = (v.notes || []).map(n => `<div class="pf-hero-note">${esc(n)}</div>`).join('');
  const what = ubTab === 'tokens' ? null : ubTab === 'tradeups' ? 'Trade-up outputs' : 'Unboxed items';
  const rowFn = ubTab === 'tradeups' ? ubTradeRow : ubTab === 'tokens' ? ubTokenRow : ubOpeningRow;
  const listTitle = {tradeups: 'Trade-ups', tokens: 'Token redemptions'}[ubTab] || 'Openings';
  const shown = pfFilterRows(v.rows, {q: appQuery});       // v1.2: the Portfolio's search term
  const none = !shown.length ? `<div class="notice pf-search-none">Nothing here matches “${esc(appQuery.trim())}”. <button class="linkish" data-search-clear="unboxings">Clear the search</button></div>` : '';
  const list = v.rows.length ? `<div class="card ub-list" style="padding:0"><div class="pf-table-head"><div class="pf-table-title"><strong>${listTitle}</strong> <span class="muted">${v.rows.length} · newest first</span></div>
      ${searchBox('unboxings', shown.length, v.rows.length)}</div>${none}
      ${shown.map(o => rowFn(o, cur, mk)).join('')}</div>` : `<div class="notice">${esc(UB_EMPTY[ubTab])}</div>`;
  const tokenNote = ubTab === 'tokens' ? ' Token costs are exact: 100 tokens = £0.75, less any refund.' : '';
  return notice + filter + `<div class="ub-ribbons">${ribbons}</div>${notes}${what ? ubProposals(v.proposals, what) : ''}${list}
    <p class="muted" style="font-size:14px">Values: ${esc(v.market ? v.market.basis : mk)}${v.fx ? `, converted at ${esc(v.fx.label)}` : ''}, one copy each. P/L is the value after ${esc(mk)}’s fees minus the cost. Costs are only what you really paid; an unknown cost is listed and counted, never guessed.${tokenNote}</p>`;
}

async function ubLoad() {
  if (ubTab === 'tokens') {      // the Tokens phase: token numbers live in one place, the Tokens page
    ubBox.innerHTML = ubTabBar() + `<div class="card"><strong>Token redemptions are on the Tokens page</strong>
      <p class="muted corr-sub">Every redemption with its exact cost at the rate you paid, where it is now and what it is worth, grouped by kind and tournament: one set of numbers, in one place.</p>
      <button class="btn" data-goto="tokens">Open Tokens</button></div>`;
    return;
  }
  const q = new URLSearchParams(ubQuery);
  let path;
  if (ubTab === 'tradeups') path = '/api/tradeups?';
  else if (ubTab === 'tokens') path = '/api/tokens/tab?';
  else {
    q.set('tab', ubTab);
    if (ubTab === 'cases' && ubKind) q.set('kind', ubKind);
    path = '/api/unboxings?';
  }
  ubBox.innerHTML = ubTabBar() + '<div class="muted">Loading…</div>';
  try { ubData = (await api(path + q)).data; } catch (e) {
    ubBox.innerHTML = ubTabBar() + `<div class="notice bad">${esc(e.message)}</div>`; return;
  }
  if (ubData.tabs) ubCounts = {...(ubCounts || {}), ...ubData.tabs};
  if (ubTab === 'tradeups' || ubTab === 'tokens') ubCounts = {...(ubCounts || {}), [ubTab]: ubData.rows.length};
  ubBox.innerHTML = ubTabBar() + ubHtml(ubData);
  const wrap = ubBox.querySelector('.ub-tabs'), act = ubBox.querySelector('.ub-tabs [aria-selected="true"]');
  if (wrap && act) wrap.scrollLeft = Math.max(0, act.offsetLeft - (wrap.clientWidth - act.offsetWidth) / 2);   // a phone: the chosen tab in view
}

async function ubRender(box, q) {
  ubBox = box; ubQuery = q;
  if (!ubCounts) {
    // the tab counts, once (later loads keep them current)
    try {
      const [u, t, k] = await Promise.all([api('/api/unboxings?' + q), api('/api/tradeups?' + q), api('/api/tokens/tab?' + q)]);
      ubCounts = {...u.data.tabs, tradeups: t.data.rows.length, tokens: k.data.rows.length};
    } catch (e) { /* counts are a nicety */ }
  }
  return ubLoad();
}

document.addEventListener('click', async e => {
  const t = e.target.closest('button');
  if (!t) return;
  if (t.dataset.ubTab) {
    ubTab = t.dataset.ubTab; ubNotice = '';
    try { localStorage.setItem('ub.tab', ubTab); } catch (err) { /* not remembered */ }
    return ubLoad();
  }
  if (t.dataset.ubKind !== undefined && t.closest('.ub-kinds')) {
    ubKind = t.dataset.ubKind;
    try { localStorage.setItem('ub.kind', ubKind); } catch (err) { /* not remembered */ }
    return ubLoad();
  }
  if (!t.dataset.ubType) return;
  const id = +t.dataset.ubType, inp = $(`[data-ub-value="${id}"]`);
  try {
    await api('/api/flags/correct', {body: {id, value: inp ? inp.value : null}});
    ubNotice = 'Saved. Undo it in Settings → Data checks → Prices to check.';
  } catch (err) { ubNotice = esc(err.message); }
  if (window.renderPortfolio) window.renderPortfolio();
});

window.ubRender = ubRender;
searchPaint.unboxings = () => { if (ubBox && ubData) ubBox.innerHTML = ubTabBar() + ubHtml(ubData); };
