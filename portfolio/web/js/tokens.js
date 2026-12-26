// Tokens (the Tokens phase, owner 2026-10-09): every Token purchase and
// Redemption from one ledger (portfolio/tokens.ledger), words as CONTEXT.md.
//   * totals: money paid per tournament, Tokens bought / redeemed / refunded,
//     Tokens left per account (Steam's own balance), Unpaid tokens on their
//     own line, and what is still held: value now, after fees, P/L;
//   * the purchases, and any store line the app cannot read as Tokens;
//   * the exact-cost proposals for the Portfolio (Apply all / Undo);
//   * tabs by Item kind (Stickers, Charms, Souvenir weapons, and any kind Steam
//     adds later under its own name), grouped by tournament, then Finish;
//   * one row per item (x count), opening to every Redemption: date, account,
//     Tokens, exact Token cost, where it is now, Pattern. Gone ones stay, greyed.
// Token costs are exact: Tokens x the rate you paid for that tournament's Tokens.
// UI redesign 2, step 6 (22 Oct 2026): the shared page pattern. Four number
// cards and one line of the rest; then one list whose tabs are the Item kinds,
// the Token purchases and (while there are some) the exact costs to apply.
'use strict';

let tkState = null;
const tkOpen = new Set();
let tkKind = (() => { try { return localStorage.getItem('tk.kind') || ''; } catch (e) { return ''; } })();
const TK_KIND_ORDER = ['Sticker', 'Charm', 'Souvenir weapon'];
const TK_PLURAL = {Sticker: 'Stickers', Charm: 'Charms', 'Souvenir weapon': 'Souvenir weapons', 'Weapon skin': 'Weapon skins',
  'Sticker slab': 'Sticker slabs', Patch: 'Patches', Graffiti: 'Graffiti', 'Music kit': 'Music kits'};
const TK_FINISH_ORDER = ['Paper', 'Glitter', 'Holo', 'Foil', 'Gold', 'Embroidered', 'Lenticular'];
const TK_HOW = {sold: 'Sold', traded: 'Traded away', used: 'Used', trade_up: 'Used in a trade-up',
  ignore: 'Not yours any more', keep: 'Kept'};
const TK_PROVEN = ['inventory', 'storage'];                 // its Copy, by asset ID
const TK_HELD = [...TK_PROVEN, 'by_name'];                   // ... or the Portfolio holds it on that account, by name

function tkDay(ts) {
  return ts ? new Date(ts * 1000).toLocaleDateString('en-GB', {day: 'numeric', month: 'short', year: 'numeric'}) : '?';
}

// A single Token cost is kept to a fraction of a penny: up to 4 places, never trailing zeros
// past 2. Totals and P/L are pounds and pence (money()), like the rest of the app (final audit).
function tkMoney(v, cur) {
  if (v === null || v === undefined || isNaN(v)) return '—';
  const d = displayFx(cur || 'GBP');
  let n = Number(v), c = cur || 'GBP';
  if (d) { n *= d.k; c = d.cur; }
  const sign = (d && d.sym) || {GBP: '£', USD: '$', EUR: '€'}[c];
  const places = Math.abs(Math.round(n * 100) - n * 100) < 1e-6 ? 2 : 4;      // whole pennies: 2, else 4
  const s = Math.abs(n).toLocaleString('en-GB', {minimumFractionDigits: places, maximumFractionDigits: places});
  return (n < 0 ? '-' : '') + (sign ? sign + s : `${s} ${c}`);
}

function tkIcon(icon) {
  return icon ? `<img class="h-icon" src="${esc(icon)}/96fx72f" alt="" loading="lazy">`
    : '<span class="h-icon" aria-hidden="true"></span>';
}

function tkWhere(w) {
  if (w.state === 'inventory') return {text: 'In your inventory', tone: 'ok'};
  if (w.state === 'storage') return {text: 'In a Storage Unit', tone: 'ok'};
  if (w.state === 'by_name') return {text: 'In your Portfolio by name: held on this account, no asset ID match (a Copy moved into a Storage Unit gets a new one)', tone: 'byname'};
  if (w.state === 'left') return {text: `Left on ${tkDay(w.at)}`, tone: 'warn'};
  if (w.state === 'gone') return {text: w.how ? `${TK_HOW[w.how] || w.how}, ${tkDay(w.at)}` : `Gone after ${tkDay(w.at)}`, tone: 'gone'};
  return {text: 'Never seen by an inventory read', tone: 'gone'};
}

// One row per item (its market name), with every Redemption of it.
function tkItems(rows) {
  const by = new Map();
  for (const r of rows) {
    let it = by.get(r.name);
    if (!it) {
      it = {name: r.name, kind: r.kind, finish: r.finish, tags: r.tags || [], tournament: r.tournament, icon: r.icon,
        wear_unknown: r.wear_unknown, rows: [], tokens: 0, cost: 0, costKnown: true, held: 0, value: 0, net: 0,
        pl: 0, valued: 0, last: 0, redeemedAs: new Set(), pricedBy: null, holdings: new Map()};
      by.set(r.name, it);
    }
    it.rows.push(r);
    it.tokens += r.tokens;
    if (r.cost == null) it.costKnown = false; else it.cost += r.cost;
    if (TK_HELD.includes(r.where.state)) {
      it.held += 1;
      if (r.value_each != null) { it.value += r.value_each; it.net += r.net_each || 0; it.valued += 1; it.pricedBy = it.pricedBy || r.priced_by; }
      if (r.pl != null) it.pl += r.pl;
    }
    if (r.holding_id && !it.holdings.has(r.steamid)) it.holdings.set(r.steamid, r.holding_id);   // platform step 5
    it.icon = it.icon || r.icon;
    it.last = Math.max(it.last, r.at || 0);
    if (r.redeemed_as && r.redeemed_as !== r.name) it.redeemedAs.add(r.redeemed_as);
  }
  return [...by.values()].sort((a, b) => b.cost - a.cost || a.name.localeCompare(b.name));
}

function tkKinds(rows) {
  const counts = new Map();
  for (const r of rows) counts.set(r.kind, (counts.get(r.kind) || 0) + 1);
  const rank = k => { const i = TK_KIND_ORDER.indexOf(k); return i < 0 ? TK_KIND_ORDER.length : i; };
  return [...counts.entries()].sort((a, b) => rank(a[0]) - rank(b[0]) || a[0].localeCompare(b[0]));
}

function tkGroups(rows) {
  const tours = new Map();
  for (const r of rows) {
    const t = r.tournament || 'No tournament';
    if (!tours.has(t)) tours.set(t, []);
    tours.get(t).push(r);
  }
  const out = [];
  for (const [tour, rs] of [...tours.entries()].sort((a, b) => Math.max(...b[1].map(r => r.at || 0)) - Math.max(...a[1].map(r => r.at || 0)))) {
    const finishes = new Map();
    for (const r of rs) {
      const f = r.finish || '';
      if (!finishes.has(f)) finishes.set(f, []);
      finishes.get(f).push(r);
    }
    const order = f => { const i = TK_FINISH_ORDER.indexOf(f); return i < 0 ? 99 : i; };
    for (const [finish, fr] of [...finishes.entries()].sort((a, b) => order(a[0]) - order(b[0]))) {
      out.push({tournament: tour, finish, rows: fr});
    }
  }
  return out;
}

// the four number cards, then one line with the rest of the totals (nothing is dropped)
function tkSummary(L, cur) {
  const t = L.totals;
  const held = L.redemptions.filter(r => TK_HELD.includes(r.where.state));
  const proven = held.filter(r => TK_PROVEN.includes(r.where.state)).length;
  const valued = held.filter(r => r.value_each != null);
  const value = valued.reduce((s, r) => s + r.value_each, 0);
  const net = valued.reduce((s, r) => s + (r.net_each || 0), 0);
  const pl = held.filter(r => r.pl != null).reduce((s, r) => s + r.pl, 0);
  const names = Object.fromEntries((tkState.accounts || []).map(a => [a.steamid, a.name]));
  const left = Object.entries(L.tokens_left || {}).map(([sid, n]) => `${esc(names[sid] || sid)} ${n.toLocaleString('en-GB')}`).join(', ') || '—';
  const nTours = (t.tournaments || []).length;
  const card = (label, value, sub) => `<div class="k-card"><span class="k-k">${label}</span><span class="k-v">${value}</span><span class="k-s">${sub}</span></div>`;
  const facts = [
    `<b>Tokens left</b> (as Steam states it, after your latest redemption): ${left}.`,
    t.unpaid_tokens ? `<b>Unpaid tokens</b>: ${t.unpaid_tokens.toLocaleString('en-GB')}, redeemed beyond the Tokens you bought (rewards, gifts); ${money(t.unpaid_value, 'GBP')} at the rate you paid.`
      : 'Every Token redeemed was bought.',
    held.length ? `<b>Still held</b>: ${held.length.toLocaleString('en-GB')} items, ${proven.toLocaleString('en-GB')} proven by asset ID${valued.length
      ? `; after fees ${money(net, cur)}${valued.length < held.length ? ` (${valued.length.toLocaleString('en-GB')} priced)` : ''}` : '; no price yet'}.` : 'Nothing redeemed is still held.',
    `Valued on ${esc(L.source_label || tkPrimaryTitle(L))}, your primary marketplace (Settings → Marketplaces).`];
  return `<div class="k-cards tk-summary">
      ${card('Paid for Tokens', money(t.paid, 'GBP'), `${nTours.toLocaleString('en-GB')} tournament${nTours === 1 ? '' : 's'}`)}
      ${card('Tokens redeemed', t.tokens_redeemed.toLocaleString('en-GB'), `${t.tokens_bought.toLocaleString('en-GB')} bought${t.tokens_refunded ? ` · ${t.tokens_refunded.toLocaleString('en-GB')} refunded` : ''}`)}
      ${card('Cost of what you redeemed', money(t.cost, 'GBP'), 'at the rate you paid')}
      ${card('Still held', valued.length ? money(value, cur) : '—', valued.length ? `P/L ${money(pl, cur)}` : held.length ? 'no price yet' : 'none held')}
    </div>
    <p class="muted tk-facts">${facts.join(' ')}</p>`;
}

// the Purchases tab: what each tournament's Tokens cost, then every purchase
function tkKnownPurchases(L) {
  const other = L.unrecognised_purchases || [];
  return (L.purchases || []).filter(p => !other.some(o => o.description === p.description && o.purchased_at === p.purchased_at));
}
function tkPurchases(L) {
  const other = L.unrecognised_purchases || [];
  const row = p => `<div class="corr"><div class="corr-main"><div class="corr-name">${esc(p.description || '?')}</div>
      <div class="muted corr-sub">${tkDay(p.purchased_at)}${p.quantity ? ` · ${p.quantity.toLocaleString('en-GB')}` : ''}</div></div>
      <div class="corr-price"><strong>${money(p.amount, p.currency || 'GBP')}</strong></div></div>`;
  const known = tkKnownPurchases(L);
  const total = known.reduce((s, p) => s + (p.currency === 'GBP' ? p.amount : 0), 0);
  const tours = (L.totals.tournaments || []).map(x => `<li>${esc(x.tournament)}: ${x.bought.toLocaleString('en-GB')} Tokens for ${money(x.paid, 'GBP')} (${tkMoney(x.rate, 'GBP')} each)</li>`).join('');
  return `${other.length ? `<div class="k-notice k-warn">${other.length} store purchase${other.length > 1 ? 's are' : ' is'} not Tokens the app can read, so ${other.length > 1 ? 'they are' : 'it is'} not in the rate you paid:
      ${other.map(o => `“${esc(o.description)}” (${money(o.amount, o.currency || 'GBP')}, ${tkDay(o.purchased_at)})`).join('; ')}.</div>` : ''}
    ${tours ? `<h3 class="tk-h">The rate you paid</h3><ul class="tk-tours">${tours}</ul>` : ''}
    <h3 class="tk-h">Token purchases (${known.length}) <span class="muted">· ${money(total, 'GBP')} in all</span></h3>
    ${known.map(row).join('') || '<p class="muted">No Token purchases read yet.</p>'}${other.length ? `<h3 class="tk-h">Not read as Tokens</h3>${other.map(row).join('')}` : ''}`;
}

function tkProposals(p) {
  if (!p || (!p.pending.length && !p.applied.length)) return '';
  const row = c => `<div class="corr">
      <div class="corr-main"><div class="corr-name">${esc(c.name)}</div><div class="muted corr-sub">${esc(c.source_note || '')}</div></div>
      <div class="corr-price">${c.current_buy_price != null ? `<s class="muted">${tkMoney(c.current_buy_price, 'GBP')}</s> → ` : ''}<strong>${tkMoney(c.suggested_buy_price, c.currency)}</strong> each</div>
      <div class="corr-act">${c.status === 'pending'
        ? `<button class="btn btn-sm" data-corr-apply="${c.id}">Apply</button><button class="btn btn-ghost btn-sm" data-corr-dismiss="${c.id}">Dismiss</button>`
        : `<button class="btn btn-ghost btn-sm" data-corr-revert="${c.id}">Undo</button>`}</div></div>`;
  return `<div id="tkProposals"><div class="corr-head"><div><strong>Exact Token cost for your Portfolio (${p.pending.length})</strong>
      <div class="muted corr-sub">Your Workbook rounds these costs to the penny. Each is what the item cost in Tokens, at the rate you paid. Nothing changes until you tap Apply; every one can be undone.</div></div>
      ${p.pending.length > 1 ? `<button class="btn btn-sm" data-corr-all="token_name">Apply all ${p.pending.length}</button>` : ''}</div>
    ${p.pending.map(row).join('')}
    ${p.applied.length ? `<details><summary class="muted">Applied (${p.applied.length})</summary>${p.applied.map(row).join('')}</details>` : ''}</div>`;
}

function tkItemRow(it, cur, names) {
  const n = it.rows.length, open = tkOpen.has(it.name);
  const each = [...new Set(it.rows.map(r => r.tokens))];
  const tokens = each.length === 1 ? `${each[0].toLocaleString('en-GB')} Tokens each` : `${it.tokens.toLocaleString('en-GB')} Tokens in all`;
  const states = new Map();
  for (const r of it.rows) {
    const w = tkWhere(r.where), key = r.where.state === 'gone' ? `gone:${r.where.how || ''}` : r.where.state;
    if (!states.has(key)) states.set(key, {n: 0, tone: w.tone, label: r.where.state === 'gone' ? (TK_HOW[r.where.how] || 'Gone') : w.text.split(':')[0]});
    states.get(key).n += 1;
  }
  const where = [...states.values()].map(s => `<span class="pill tk-${s.tone}">${s.n} · ${esc(s.label)}</span>`).join(' ');
  const tags = it.tags.map(t => `<span class="pill">${esc(t)}</span>`).join(' ')
    + (it.wear_unknown ? ' <span class="pill pill-warn">wear unknown</span>' : '');
  const asWas = it.redeemedAs.size ? `<div class="muted corr-sub">In Steam’s Credits Audit as “${esc([...it.redeemedAs][0])}”</div>` : '';
  const val = it.held ? (it.valued ? `${money(it.value, cur)}<span class="h-sub ub-mk">${it.held.toLocaleString('en-GB')} held${it.pricedBy ? ` · ${esc(it.pricedBy)}` : ''}</span>`
    : `<span class="muted">no price yet</span><span class="h-sub">${it.held.toLocaleString('en-GB')} held</span>`) : '<span class="muted">none held</span>';
  const copies = open ? `<div class="tk-copies" role="list">${it.rows.slice().sort((a, b) => (b.at || 0) - (a.at || 0)).map(r => {
    const w = tkWhere(r.where);
    return `<div class="tk-copy${TK_HELD.includes(r.where.state) ? '' : ' tk-gone'}" role="listitem">
      <span>${tkDay(r.at)}</span><span>${esc(names[r.steamid] || r.steamid)}</span>
      <span>${r.tokens.toLocaleString('en-GB')} Tokens${r.refunded_tokens ? ` (${r.refunded_tokens} refunded)` : ''}</span>
      <span>${r.cost == null ? 'no rate yet' : tkMoney(r.cost, 'GBP')}</span><span class="tk-where-${w.tone}">${esc(w.text)}</span>
      <span>${r.pattern != null ? `Pattern ${r.pattern}` : ''}</span></div>`;
  }).join('')}</div>` : '';
  return `<div class="ub-row tk-item${it.held ? '' : ' tk-gone'}">
    <div class="ub-item">${tkIcon(it.icon)}<div class="corr-main">
      <div class="corr-name">${esc(it.name)} <span class="muted">×${n.toLocaleString('en-GB')}</span></div>
      ${tags ? `<div class="tk-tags">${tags}</div>` : ''}
      <div class="muted corr-sub">${tokens} · last ${tkDay(it.last)}</div>${asWas}
      <div class="tk-where">${where}</div>
      <div class="tk-links"><button class="linkish" data-tk-open="${esc(it.name)}" aria-expanded="${open}">${open ? 'Hide' : 'Show'} the ${n === 1 ? 'redemption' : `${n.toLocaleString('en-GB')} redemptions`}</button>
        ${[...it.holdings].map(([sid, hid]) => `<button class="linkish" data-tk-holding="${hid}">Open in Portfolio${it.holdings.size > 1 ? ` (${esc(names[sid] || sid)})` : ''}</button>`).join('')}</div>
    </div></div>
    <dl class="ub-nums">
      <div><dt>Value now</dt><dd>${val}</dd></div>
      <div><dt>After fees</dt><dd>${it.valued ? money(it.net, cur) : '<span class="muted">—</span>'}</dd></div>
      <div><dt>Token cost</dt><dd>${it.costKnown
        ? `${n > 1 ? money(it.cost, 'GBP') : tkMoney(it.cost, 'GBP')}<span class="h-sub tk-each">${tkMoney(it.cost / n, 'GBP')} each</span>`
        : `<span class="pill pill-warn">no rate yet</span><span class="h-sub tk-each">${it.tokens.toLocaleString('en-GB')} Tokens</span>`}</dd></div>
      <div><dt>P/L (held)</dt><dd>${it.valued ? `<span class="${it.pl > 0 ? 'pos' : it.pl < 0 ? 'neg' : ''}">${money(it.pl, cur)}</span>` : '<span class="muted">—</span>'}</dd></div>
    </dl>
    ${copies}
  </div>`;
}

function tkAccounts(rows) {
  return `<div class="acct-list">${rows.map(a => `<div class="acct"><div class="acct-main">
    <div class="acct-name">${esc(a.name)}</div>
    <div class="acct-meta">Purchases ${a.purchases_complete ? 'read to the start' : 'partly read'} ·
      redemptions ${a.redemptions_complete ? 'read to the start' : 'partly read'} · last read ${tkDay(a.checked_at)}
      ${a.error ? ` · <span class="pill pill-bad">${esc(a.error.replace('_', ' '))}</span>` : ''}</div>
    </div></div>`).join('')}</div>
    <p class="muted corr-sub">Read once a day from your Steam account pages, through the same polite fetch rules as everything else.</p>`;
}

function tkPaint() {
  const host = $('#tkBody');
  const s = tkState;
  if (!host || !s) return;
  const L = s.ledger, cur = L.currency || 'GBP';
  const names = Object.fromEntries((s.accounts || []).map(a => [a.steamid, a.name]));
  const all = L.redemptions;
  const kinds = tkKinds(all);
  const p = s.proposals, nProp = p ? p.pending.length + p.applied.length : 0;
  const extra = [['purchases', 'Purchases', tkKnownPurchases(L).length]].concat(nProp ? [['costs', 'Exact costs', p.pending.length]] : []);
  if (!kinds.some(([k]) => k === tkKind) && !extra.some(([k]) => k === tkKind)) tkKind = kinds.length ? kinds[0][0] : 'purchases';
  const tab = (k, label, n) => `<button type="button" role="tab" class="k-tab" aria-selected="${k === tkKind}" data-tk-kind="${esc(k)}">${esc(label)} <span class="k-n">${n.toLocaleString('en-GB')}</span></button>`;
  const tabs = `<div class="k-tabs tk-tabs" role="tablist" aria-label="Item kinds, purchases and costs">${
    kinds.map(([k, n]) => tab(k, TK_PLURAL[k] || k, n)).join('')}${extra.map(([k, label, n]) => tab(k, label, n)).join('')}</div>`;
  const accts = `<details class="card tk-accts"><summary><strong>Accounts</strong> <span class="muted">· how far each one is read</span></summary>${tkAccounts(s.accounts)}</details>`;
  if (tkKind === 'purchases' || tkKind === 'costs') {
    host.innerHTML = `${tkSummary(L, cur)}<div class="k-list tk-list">${tabs}<div class="tk-body">${
      tkKind === 'purchases' ? tkPurchases(L) : tkProposals(p)}</div></div>${accts}`;
    return;
  }
  const shown = pfFilterRows(all.filter(r => r.kind === tkKind), {q: appQuery});
  const groups = tkGroups(shown).map(g => {
    const items = tkItems(g.rows);
    const cost = g.rows.reduce((s2, r) => s2 + (r.cost || 0), 0);
    const held = g.rows.filter(r => TK_HELD.includes(r.where.state)).length;
    return `<details class="tk-group" open><summary><strong>${esc(g.tournament)}${g.finish ? ` · ${esc(g.finish)}` : ''}</strong>
        <span class="muted"> · ${items.length} item${items.length === 1 ? '' : 's'} · ${g.rows.length.toLocaleString('en-GB')} redeemed · ${held.toLocaleString('en-GB')} still held · ${money(cost, 'GBP')}</span></summary>
      ${items.map(it => tkItemRow(it, cur, names)).join('')}</details>`;
  }).join('');
  const none = !shown.length && appQuery.trim() ? `<p class="muted">Nothing in ${esc(TK_PLURAL[tkKind] || tkKind)} matches “${esc(appQuery.trim())}”. <button class="linkish" data-search-clear="tokens">Clear the search</button></p>` : '';
  host.innerHTML = `
    ${tkSummary(L, cur)}
    <div class="k-list tk-list">${tabs}
      <div class="tk-body"><div class="k-filters tk-filters">${searchBox('tokens', shown.length, all.filter(r => r.kind === tkKind).length)}</div>
      ${none}${groups}</div></div>
    ${accts}`;
}

function tkPrimaryTitle(L) {
  const m = (L.sources || []).find(x => x.id === L.source);
  return m ? m.title : (L.source || 'your primary marketplace');
}

async function renderTokens() {
  const host = $('#tkBody');
  if (!host) return;
  try {
    const q = new URLSearchParams();
    tkState = (await api('/api/tokens?' + q)).data;
  } catch (e) {
    host.innerHTML = `<div class="k-notice k-bad">${esc(e.message)}</div>`;
    return;
  }
  if (!tkState.accounts.length) {
    $('#tkEmpty').hidden = false;
    host.innerHTML = '';
    $('#tkActions').innerHTML = '';
    return;
  }
  $('#tkEmpty').hidden = true;
  $('#tkActions').innerHTML = '<button type="button" class="k-btn" id="tkSync">Read token history now</button>';
  tkPaint();
}

searchPaint.tokens = tkPaint;

document.addEventListener('click', async e => {
  const k = e.target.closest('[data-tk-kind]');
  if (k) {
    tkKind = k.dataset.tkKind;
    try { localStorage.setItem('tk.kind', tkKind); } catch (err) { /* private window: not remembered */ }
    return tkPaint();
  }
  const ho = e.target.closest('[data-tk-holding]');
  if (ho) { if (window.pfOpenHolding) window.pfOpenHolding(+ho.dataset.tkHolding); return; }
  const o = e.target.closest('[data-tk-open]');
  if (o) {
    const n = o.dataset.tkOpen;
    tkOpen.has(n) ? tkOpen.delete(n) : tkOpen.add(n);
    return tkPaint();
  }
  const t = e.target.closest('#tkSync');
  if (!t) return;
  t.disabled = true;
  t.textContent = 'Reading…';
  try {
    const r = (await api('/api/tokens/sync', {body: {}})).data;
    if (r.held) alert(r.held);
  } catch (err) { alert(err.message); }
  renderTokens();
});

onShow.tokens = renderTokens;
window.renderTokens = renderTokens;
