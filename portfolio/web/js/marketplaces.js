// Settings: Marketplaces. Pick a marketplace from the list, then paste its
// key. "Detect" only looks at the key's shape (nothing is sent); a key is
// checked with ONE marketplace, after you confirm.
'use strict';

let mkState = {marketplaces: []};

function mkLogo(m, size = 28) {
  if (m.logo_url) return `<img class="mk-logo" src="${esc(m.logo_url)}" alt="" width="${size}" height="${size}">`;
  return `<span class="mk-logo mk-badge" style="background:${esc(m.color || '#666')}">${esc(m.fallback_letter || '?')}</span>`;
}

function mkKeyText(m) {
  const k = m.key || {};
  if (!m.auth_fields.length) return 'Takes no key';
  if (!k.saved) {
    const free = m.capabilities.filter(c => c.available && !c.needs_key).map(c => c.label.toLowerCase());
    return free.length ? `No key saved. ${(s => s.charAt(0).toUpperCase() + s.slice(1))(free.join(' and '))} need none.` : 'No key saved.';
  }
  const when = k.updated_at ? new Date(k.updated_at * 1000).toLocaleDateString() : '';
  // platform step 5: the key's last 4 characters (worked out on the Pi; the key itself never comes here)
  const tail = k.tail ? ` <span class="mono mk-tail">··${esc(k.tail)}</span>` : '';
  const chk = k.last_check_result === 'ok' ? ' · <span class="pill pill-ok">tested: accepted</span>'
    : k.last_check_result ? ` · <span class="pill pill-bad">tested: ${esc(k.last_check_result)}</span>`
    : mkCanTest(m) ? ' · not tested yet' : ` · saved, not tested (${esc(m.title)} documents no key test)`;
  return `Key saved${tail} ${esc(when)}${chk}`;
}

function mkVenue(m) {
  const v = ((mkState.venues || {}).venues || []).find(x => x.id === m.id);
  if (!v) return '';
  const read = v.manual ? `<div class="muted">${esc(v.note)}. A copy traded away is recorded as traded; record its sale in its event (Historic Purchases → Timeline: Undo, then Sold on CSFloat), or with a sales CSV (Portfolio → CSV).</div>`
    : `<div class="muted">${v.on ? `Your trades are read from ${esc(v.title)} once an hour, only what is new. ${v.stored} stored · ${v.matched} matched · ${v.unmatched} listed below` : `Turn on to import your ${esc(v.title)} purchases (each one costs its copy) and sales (recorded at what reached you), matched by asset id.`}</div>
      ${v.path_note ? `<div class="mk-fee-note">${esc(v.path_note)}</div>` : ''}`;
  return `<div class="mk-venue"><label class="switch"><input type="checkbox" data-mk-trade="${esc(m.id)}" ${v.on ? 'checked' : ''}
      ${v.can_turn_on || v.on ? '' : 'disabled'}> I trade here</label>
    ${v.can_turn_on || v.on ? '' : '<span class="muted"> (check the key first: that shows the account is yours)</span>'}
    ${v.on && !v.manual ? `<button class="btn btn-ghost btn-sm" data-mk-read="1">Read my trades now</button>` : ''}
    ${read}</div>`;
}

// v1.3.2 (owner): item ID verified by Steam's trade history (Skinport, DMarket),
// and the Steam-trade hint window learned from your own confirmed links.
const mkHours = s => { const h = s / 3600; return (Math.abs(h) >= 48 ? (h / 24).toFixed(h % 24 ? 1 : 0) + ' days' : (+h.toFixed(1)) + ' h'); };
function mkTrust(v) {
  const t = v.item_id, w = v.hint_window;
  let html = '';
  if (t) {
    const p = t.proof || {}, c = t.contradiction || {};
    const day = x => x ? new Date(x * 1000).toLocaleDateString() : '';
    const state = t.state === 'verified'
      ? `<span class="pill pill-ok">Item ID: verified on ${esc(day(t.verified_at))}</span>${t.was_contradicted ? ' <span class="pill">re-verified by 2 proofs after a contradiction</span>' : ''} by the ${esc(p.name || 'purchase')} bought ${esc(day(p.at))} (Steam trade ${esc(p.steam_trade || '')} delivered it as copy ${esc(p.copy || '')})`
      : t.state === 'contradicted'
        ? `<span class="pill pill-warn">Item ID: not verified (contradicted)</span> the ${esc(c.name || 'purchase')} is matched to copy ${esc(c.copy || '')}, but Steam says its id became copy ${esc(c.lineage_copy || '')}. Flagged in Data checks. Verified again automatically after ${esc(String(t.proofs_needed || 2))} independent proofs (${esc(String(t.proofs || 0))} so far).`
        : '<span class="pill">Item ID: not yet verified</span> verified automatically once Steam’s trade history shows one of these purchases arriving as the copy it is matched to.';
    const over = t.distrust
      ? ` <span class="pill pill-warn">you said: don't trust item ID</span> <button class="btn btn-ghost btn-sm" data-mk-trust="${esc(v.id)}" data-on="1">Undo</button>`
      : ` <button class="btn btn-ghost btn-sm" data-mk-trust="${esc(v.id)}" data-on="0">Don't trust item ID</button>`;
    html += `<div class="mk-trust">${state}${over}
      <div class="muted">${t.trusted ? 'Its “linked by item ID” links are included in Confirm all.' : 'Its “linked by item ID” links wait for your tap, one by one.'}</div></div>`;
  }
  if (w) {
    const how = w.how === 'override' ? 'set by you' : w.how === 'learned' ? `learned from ${w.n} link${w.n === 1 ? '' : 's'}` : 'default';
    html += `<div class="mk-window"><div>Steam-trade hint window: <strong>${esc(mkHours(-w.lo_s))} before</strong> to <strong>${esc(mkHours(w.hi_s))} after</strong> the purchase <span class="pill">${esc(how)}</span>${w.always ? ' <span class="muted">· plus always 0–1 h after</span>' : ''}</div>
      <div class="muted">Only ranks and labels candidates in Where from?; never picks one. Learned from your confirmed links when Where from? is opened (3 or more needed).</div>
      <div class="mk-form mk-window-form"><label class="mk-field">Hours before <input class="input" type="number" step="0.5" min="0" max="1" data-mk-wb="${esc(v.id)}" value="${esc(String(+(-w.lo_s / 3600).toFixed(1)))}"></label>
        <label class="mk-field">Hours after <input class="input" type="number" step="1" min="0" max="192" data-mk-wa="${esc(v.id)}" value="${esc(String(+(w.hi_s / 3600).toFixed(1)))}"></label>
        <button class="btn btn-ghost btn-sm" data-mk-wset="${esc(v.id)}">Use this window</button>
        ${w.how === 'override' ? `<button class="btn btn-ghost btn-sm" data-mk-wreset="${esc(v.id)}">Reset</button>` : ''}</div></div>`;
  }
  return html;
}

// v1.2.1: purchases no asset id matched, with a held copy of the same item that
// first showed up the same day. Worked out from stored data; never applied
// without a tap. Several copies that day: listed and flagged, you pick.
function mkSuggestions() {
  const rows = (mkState.venues || {}).suggestions || [];
  if (!rows.length) return '';
  const item = s => {
    const head = `<div class="corr-name">${esc(s.name)} <span class="pill pill-accent">${esc(s.label)}</span>${s.ambiguous ? ' <span class="pill pill-warn">several copies: you pick</span>' : ''}</div>
      <div class="muted corr-sub">Bought on ${esc(s.title)} ${esc(new Date(s.at * 1000).toLocaleDateString())}${s.price == null ? '' : ' · ' + esc(s.price.toFixed(2) + ' ' + s.currency)}${s.note ? ' · ' + esc(s.note) : ''}</div>`;
    let acts;
    if (s.status === 'applied') {
      acts = `<span class="pill pill-ok">${s.auto ? 'linked by itself' : 'applied'}: copy ${esc(s.candidates[0].asset_id)}</span> <button class="btn btn-ghost btn-sm" data-sg-undo="${s.trade_id}">Undo</button>`;
    } else if (s.status === 'dismissed') {
      acts = `<span class="pill">dismissed</span> <button class="btn btn-ghost btn-sm" data-sg-undo="${s.trade_id}">Undo</button>`;
    } else {
      acts = s.candidates.map(c => `<button class="btn btn-sm" data-sg-apply="${s.trade_id}" data-sid="${esc(c.steamid)}" data-aid="${esc(c.asset_id)}">Apply${s.ambiguous ? ': copy ' + esc(c.asset_id) : ''}</button>`).join(' ')
        + `${s.more ? ' <span class="muted">(more copies within 8 days)</span>' : ''} <button class="btn btn-ghost btn-sm" data-sg-dismiss="${s.trade_id}">Dismiss</button>`;
    }
    return `<li class="corr sg-row"><div class="corr-main">${head}</div><div class="actions sg-acts">${acts}</div></li>`;
  };
  return `<h3>Suggested matches for your marketplace purchases (${rows.length})</h3>
    <p class="muted" style="font-size:14px">A purchase whose asset id matches no copy (without a Steam Web API key a bought copy
      can arrive under a new id), next to the copies of the same item that first showed up from that day up to 8 days later
      (a marketplace's trade protection can hold a delivery that long), closest first. Worked out from what is
      already stored: nothing is sent. Only when exactly one copy showed up the same day, and no other purchase wants it,
      is it linked by itself (Undo keeps it unlinked). Otherwise nothing changes until you tap Apply. Its price then costs that
      copy by itself (a cost you typed stays, the price shown beside it).</p>
    <ul class="sg-list">${rows.map(item).join('')}</ul>`;
}

const mkWhat = r => ({buy: 'Bought', sell: 'Sold'}[r.kind] || 'Other');
const mkWhy = r => r.problem || (r.kind === 'buy' ? 'No held copy has this asset id yet' : 'No read saw this copy leave');
const mkDay = r => r.at ? new Date(r.at * 1000).toLocaleDateString() : '';
const mkPrice = r => r.price == null ? '' : r.price.toFixed(2) + ' ' + r.currency;

// v1.3.0 (owner): below 600 px the list is a phone book (pbList, app.js).
function mkUnmatched() {
  const rows = (mkState.venues || {}).unmatched || [];
  if (!rows.length) return '';
  const book = pbList(rows, {scope: 'unmatched', name: r => r.name,
    meta: r => [r.title, mkWhat(r).toLowerCase(), mkDay(r), mkPrice(r)].filter(Boolean).join(' · '),
    body: r => `<div>${esc(mkWhat(r))} on ${esc(r.title)}${r.at ? ' ' + esc(mkDay(r)) : ''}${r.price == null ? '' : ' for ' + esc(mkPrice(r))}</div>
      <div class="muted">${esc(mkWhy(r))}${r.inferred ? ' · <span class="pill pill-warn">inferred</span>' : ''}</div>`});
  return `<h3>Your marketplace trades that match no copy (${rows.length})</h3>
    <p class="muted" style="font-size:14px">Kept, never dropped, and flagged: a purchase whose copy isn't in any inventory read
      (or was delivered under a new asset id), a sale whose copy no read saw leave, or a row the app can't read.</p>
    ${book}
    <div class="table-wrap pb-desktop"><table class="tbl"><thead><tr><th>Marketplace</th><th>What</th><th>Item</th><th>Price</th><th>When</th><th>Why</th></tr></thead><tbody>
    ${rows.map(r => `<tr><td>${esc(r.title)}</td><td>${esc(mkWhat(r))}</td><td>${esc(r.name || '')}</td>
      <td>${esc(mkPrice(r))}</td><td>${esc(mkDay(r))}</td>
      <td>${esc(mkWhy(r))}${r.inferred ? ' · <span class="pill pill-warn">inferred</span>' : ''}</td></tr>`).join('')}
    </tbody></table></div>`;
}

// v1.4 (owner): the card leads with the key and trading state; item ID, the
// hint window, capabilities, limits and fee notes are grouped under "More details".
function mkTrustPill(m) {
  const v = ((mkState.venues || {}).venues || []).find(x => x.id === m.id);
  const t = v && v.item_id;
  if (!t) return '';
  const cls = t.state === 'verified' && !t.distrust ? 'pill-ok' : t.state === 'contradicted' || t.distrust ? 'pill-warn' : '';
  const txt = t.distrust ? "item ID: you don't trust it" : t.state === 'verified' ? 'item ID verified' : t.state === 'contradicted' ? `item ID contradicted (${t.proofs || 0} of ${t.proofs_needed || 2} proofs)` : 'item ID not yet verified';
  return ` · <span class="pill ${cls}">${esc(txt)}</span>`;
}
function mkMore(m, caps) {
  const v = ((mkState.venues || {}).venues || []).find(x => x.id === m.id);
  const trust = v ? mkTrust(v) : '';
  const limit = m.rate_limit_documented === false && m.rate_limit_why ? `<div class="mk-fee-note mk-limit-why"><strong>Rate limit not documented:</strong> ${esc(m.rate_limit_why)}</div>` : '';
  const fees = m.fees_note ? `<div class="mk-fee-note">${esc(m.fees_note)}</div>` : '';
  const sec = (t, html) => html ? `<section class="sk-group"><h4>${t}</h4>${html}</section>` : '';
  return `<details class="sk-more mk-more"><summary>More details</summary><div class="sk-groups mk-groups">
    ${sec('Flags &amp; checks', trust + limit)}${sec('Value', fees)}${sec('Technical', `<div class="caps">${caps}</div>`)}</div></details>`;
}

const mkCanTest = m => m.capabilities.some(c => c.name === 'whoami' && c.available);

// Platform step 5 (owner, 20 Oct): your primary marketplace, at the top of the
// card. Since 21 Oct (owner) it values everything: Home, the Portfolio, the
// Inventory and the item charts; an item it has no price for is unpriced.
function mkPrimary() {
  const rows = ((mkState.markets || {}).markets || []).filter(r => r.selected && r.prices && r.id !== 'steam');
  if (!rows.length) return '';
  const cur = mkState.primary;
  return `<div class="mk-primary"><label class="mk-field">Primary marketplace
      <select class="input" id="mkPrimary">${rows.map(r => `<option value="${esc(r.id)}"${r.id === cur ? ' selected' : ''}>${esc(r.label)}</option>`).join('')}</select></label>
    <p class="muted mk-primary-note">Every figure is on it: Home, the Portfolio, the Inventory, Tokens and the item charts.
      An item it has no price for is left out of the totals; the small logos on each item show the other marketplaces.</p></div>`;
}

function mkRow(m) {
  const caps = m.capabilities.map(c => `<span class="cap${c.available ? '' : ' cap-off'}" title="${esc(c.available
    ? (c.needs_key ? 'Needs your key' : 'No key needed') : c.reason)}">${c.available ? '✓' : '–'} ${esc(c.label)}${c.needs_key ? ' (key)' : ''}</span>`).join('');
  const k = m.key || {};
  return `<div class="mk${m.id === mkState.primary ? ' mk-is-primary' : ''}">
    <div class="mk-head">${mkLogo(m)}<div class="mk-title"><strong>${esc(m.title)}</strong>
      ${m.id === mkState.primary ? '<span class="pill pill-accent">primary</span>' : ''}
      <span class="pill ${m.documented ? 'pill-ok' : 'pill-warn'}">${m.documented ? 'documented' : 'manual only'}</span>
      <div class="muted mk-sub"><a href="${esc(m.docs_url)}" target="_blank" rel="noopener noreferrer">Docs</a> · limit ${m.rate_limit_documented === false
        ? `<span class="pill pill-warn" title="${esc(m.rate_limit_why || '')}">${esc(m.rate_limit_text)}</span>` : esc(m.rate_limit_text)}
        · checked ${esc(m.checked)}${m.requires_brotli ? ' · needs brotli' : ''}</div></div></div>
    <div class="mk-key">${mkKeyText(m)}${mkTrustPill(m)}</div>
    ${k.saved ? `<div class="actions">${mkCanTest(m) ? `<button class="btn btn-ghost btn-sm" data-mk-check="${esc(m.id)}">Test key</button>` : ''}
      <button class="btn btn-danger btn-sm" data-mk-remove="${esc(m.id)}">Remove key</button></div>` : ''}
    ${mkVenue(m)}
    ${mkMore(m, caps)}
  </div>`;
}

function mkFieldsHtml(id) {
  const m = mkState.marketplaces.find(x => x.id === id);
  if (!m || !m.auth_fields.length) return '<p class="muted">That marketplace takes no key.</p>';
  return m.auth_fields.map(f => `<label class="mk-field">${esc(f.label)}
    <input class="input" type="password" autocomplete="off" spellcheck="false" data-mk-field="${esc(f.name)}"></label>`).join('');
}

async function renderMarketplacesCard() {
  const host = $('#mkCard');
  if (!host) return;
  try {
    const [a, b] = await Promise.all([api('/api/marketplaces'), api('/api/markets')]);
    mkState = {...a.data, markets: b.data};
  } catch (e) {
    host.innerHTML = `<h2>Marketplaces</h2><p class="muted">${esc(e.message)}</p>`;
    return;
  }
  const withKeys = mkState.marketplaces.filter(m => m.auth_fields.length);
  const opts = withKeys.map(m => `<option value="${esc(m.id)}">${esc(m.title)}</option>`).join('');
  // the primary one first, then the rest as listed
  const listed = [...mkState.marketplaces].sort((x, y) => (y.id === mkState.primary) - (x.id === mkState.primary));
  host.innerHTML = `<h2>Marketplaces</h2>
    ${mkPrimary()}
    <div class="mk-list">${listed.map(mkRow).join('')}</div>
    <div class="mk-add">
      <h3>Add a key</h3>
      <p class="muted">1. Pick the marketplace. 2. Paste its key. Keys stay in your secrets folder and are never shown again.</p>
      <div class="mk-form">
        <label class="mk-field">Marketplace <select id="mkPick" class="input"><option value="">Choose…</option>${opts}</select></label>
        <div id="mkFields"></div>
        <button class="btn" id="mkSave" disabled>Save key</button>
      </div>
      <details class="mk-detect"><summary>Not sure which marketplace a key is for?</summary>
        <p class="muted">Paste it here. Detect only looks at its shape: nothing is sent anywhere.</p>
        <input class="input" id="mkDetectText" type="password" autocomplete="off" placeholder="Paste the key">
        <button class="btn btn-ghost btn-sm" id="mkDetect">Detect</button>
        <div id="mkDetectOut"></div>
      </details>
      <div id="mkMsg" data-mk-msg></div>
    </div>
    ${(mkState.waiting || []).length ? `<details class="set-more"><summary>More options: marketplaces not supported yet</summary>${mkWaiting(mkState.waiting)}</details>` : ''}`;
  // UI redesign 2, step 3: the Steam Web API key sits with the Steam accounts,
  // and matching your trades to copies on Historic Purchases
  const sk = $('#steamKeyBody');
  if (sk) sk.innerHTML = mkSteamKey() + '<div data-mk-msg></div>';
  // UI redesign 2, step 6: #matchCard is Historic Purchases' To match tab
  const mc = $('#matchCard');
  if (mc) {
    const body = mkSuggestions() + mkUnmatched();
    mc.innerHTML = body ? `<p class="muted">Your marketplace purchases and sales that match no copy yet.</p>${body}<div data-mk-msg></div>`
      : '<p class="muted">Nothing to match: every marketplace purchase and sale the app has read matches a copy.</p><div data-mk-msg></div>';
    if (window.chMatchCount) window.chMatchCount(mkToMatch(mkState.venues || {}));
  }
}

// what To match counts: suggested matches still waiting for you, and trades that match no copy
function mkToMatch(v) {
  return (v.suggestions || []).filter(s => s.status !== 'applied' && s.status !== 'dismissed').length + (v.unmatched || []).length;
}

function mkWaiting(list) {
  if (!list.length) return '';
  return `<h3>Not supported yet: docs not confirmed</h3>
    <p class="muted" style="font-size:14px">Their own docs were read on 1 Oct 2026, but did not confirm everything the app needs
      (a key check, prices with their units, a rate limit). They get no requests until they do.</p>
    <ul class="mk-waiting">${list.map(w => `<li><span class="mk-logo mk-badge" style="background:#666">${esc(w.title.charAt(0))}</span>
      <div><strong>${esc(w.title)}</strong> · <a href="${esc(w.docs_url)}" target="_blank" rel="noopener noreferrer">Docs</a>
      <div>${esc(w.reason)}</div></div></li>`).join('')}</ul>`;
}

function mkSteamKey() {
  const k = mkState.steam_webapi || {};
  return `<h3>Optional: your Steam Web API key</h3>
    <p class="muted" style="font-size:14px">Off unless you paste one. With it the app reads Steam's documented trade history
      (IEconService/GetTradeHistory) to show each traded copy's exact trade time, and the new asset id a bought copy got.
      Steam doesn't list that endpoint's reply fields, so they are read from a sample (not documented). The key stays in
      your secrets folder and is hidden in every log line.</p>
    ${k.saved ? `<div class="mk-key">Key saved${k.last_read ? ' · last read ' + esc(new Date(k.last_read * 1000).toLocaleString()) : ''}${k.last_error ? ' · <span class="pill pill-bad">' + esc(k.last_error) + '</span>' : ''}</div>
      <div class="mk-steam-actions"><button class="btn btn-danger btn-sm" id="mkSteamRemove">Remove key</button></div>`
    : `<div class="mk-form mk-steam-actions"><input class="input" id="mkSteamKey" type="password" autocomplete="off" spellcheck="false" placeholder="Paste your Steam Web API key">
      <button class="btn btn-sm" id="mkSteamSave">Save key</button></div>`}`;
}

function mkMsg(text, bad) {        // every message spot: the card, the Steam key, To match
  document.querySelectorAll('[data-mk-msg]').forEach(el => {
    el.innerHTML = text ? `<div class="notice ${bad ? 'bad' : 'ok'}">${text}</div>` : '';
  });
}

async function mkCheck(id) {
  const m = mkState.marketplaces.find(x => x.id === id);
  if (!confirm(`Test the key with ${m.title}? This sends it to ${m.title} once (a documented account request), and to no one else.`)) return;
  const r = (await api('/api/marketplaces/check', {body: {id, confirm: true}})).data;
  await renderMarketplacesCard();
  mkMsg(esc(r.message), !r.ok);
}

document.addEventListener('change', async e => {
  if (e.target.dataset && e.target.dataset.mkTrade) {
    try {
      await api('/api/venues/trading', {body: {id: e.target.dataset.mkTrade, on: e.target.checked}});
      await renderMarketplacesCard();
    } catch (err) { e.target.checked = !e.target.checked; mkMsg(esc(err.message), true); }
    return;
  }
  if (e.target.id === 'mkPrimary') {
    try {
      await api('/api/markets/primary', {body: {id: e.target.value}});
      await renderMarketplacesCard();
      if (window.renderSetupCard) window.renderSetupCard();
      mkMsg('Primary marketplace saved.');
    } catch (err) { mkMsg(esc(err.message), true); }
    return;
  }
  if (e.target.id !== 'mkPick') return;
  $('#mkFields').innerHTML = e.target.value ? mkFieldsHtml(e.target.value) : '';
  $('#mkSave').disabled = !e.target.value;
});

document.addEventListener('click', async e => {
  const t = e.target;
  try {
    if (t.id === 'mkSave') {
      const id = $('#mkPick').value;
      const fields = {};
      document.querySelectorAll('[data-mk-field]').forEach(i => { fields[i.dataset.mkField] = i.value; });
      await api('/api/marketplaces/key', {body: {id, fields}});
      await renderMarketplacesCard();
      const m = mkState.marketplaces.find(x => x.id === id);
      mkMsg(m && mkCanTest(m) ? 'Key saved. Use “Test key” to confirm the marketplace accepts it.' : 'Key saved.');
      if (window.renderSetupCard) window.renderSetupCard();
    } else if (t.dataset.mkRemove) {
      if (!confirm('Remove this key from the app?')) return;
      await api('/api/marketplaces/key/remove', {body: {id: t.dataset.mkRemove}});
      await renderMarketplacesCard();
    } else if (t.dataset.mkRead) {
      t.disabled = true;
      await api('/api/venues/read', {body: {}});
      await renderMarketplacesCard();
      mkMsg('Read. New purchases cost their copies; sales are recorded at what reached you.');
    } else if (t.dataset.sgApply || t.dataset.sgDismiss || t.dataset.sgUndo) {
      const body = t.dataset.sgApply ? {trade_id: +t.dataset.sgApply, action: 'apply', steamid: t.dataset.sid, asset_id: t.dataset.aid}
        : t.dataset.sgDismiss ? {trade_id: +t.dataset.sgDismiss, action: 'dismiss'} : {trade_id: +t.dataset.sgUndo, action: 'undo'};
      await api('/api/venues/suggestion', {body});
      await renderMarketplacesCard();
      if (body.action === 'apply') mkMsg('Applied. The copy is tagged as bought there; its cost waits in Corrections after the next read.');
    } else if (t.dataset.mkTrust) {
      await api('/api/venues/item_id', {body: {id: t.dataset.mkTrust, trust: t.dataset.on === '1'}});
      await renderMarketplacesCard();
    } else if (t.dataset.mkWset) {
      const id = t.dataset.mkWset;
      await api('/api/venues/hint_window', {body: {id, before_h: +document.querySelector(`[data-mk-wb="${id}"]`).value,
        after_h: +document.querySelector(`[data-mk-wa="${id}"]`).value}});
      await renderMarketplacesCard();
    } else if (t.dataset.mkWreset) {
      await api('/api/venues/hint_window', {body: {id: t.dataset.mkWreset, reset: true}});
      await renderMarketplacesCard();
    } else if (t.id === 'mkSteamSave') {
      await api('/api/steam/webapi_key', {body: {key: $('#mkSteamKey').value}});
      await renderMarketplacesCard();
      mkMsg('Steam Web API key saved. Trade times are read only for copies waiting in “Sold on CSFloat?”.');
    } else if (t.id === 'mkSteamRemove') {
      if (!confirm('Remove your Steam Web API key from the app?')) return;
      await api('/api/steam/webapi_key/remove', {body: {}});
      await renderMarketplacesCard();
    } else if (t.dataset.mkCheck) {
      await mkCheck(t.dataset.mkCheck);
    } else if (t.id === 'mkDetect') {
      const text = $('#mkDetectText').value;
      const d = (await api('/api/marketplaces/detect', {body: {text}})).data;
      const out = $('#mkDetectOut');
      if (!d.candidates.length) { out.innerHTML = '<p class="muted">No listed marketplace uses keys of that shape. Pick it from the list instead.</p>'; return; }
      out.innerHTML = d.candidates.map(c => `<div class="notice">Looks like a <strong>${esc(c.title)}</strong> key. ${esc(c.why)}
        <div class="actions" style="margin-top:8px"><button class="btn btn-sm" data-mk-use="${esc(c.id)}">Use for ${esc(c.title)}${c.can_check ? ' and check it' : ''}</button></div></div>`).join('');
      out.dataset.fields = JSON.stringify(d.fields || {});
    } else if (t.dataset.mkUse) {
      const fields = JSON.parse($('#mkDetectOut').dataset.fields || '{}');
      await api('/api/marketplaces/key', {body: {id: t.dataset.mkUse, fields}});
      const m = mkState.marketplaces.find(x => x.id === t.dataset.mkUse);
      const can = mkCanTest(m);
      await renderMarketplacesCard();
      if (can) await mkCheck(m.id); else mkMsg('Key saved.');
    }
  } catch (err) {
    mkMsg(esc(err.message), true);
  }
});

window.renderMarketplacesCard = renderMarketplacesCard;
