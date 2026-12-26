// Settings: Data checks (v1.3.0, the owner's decision 2). "Possible duplicates":
// the same cost or sale arriving from two places. Only one record of each is
// counted (the first stored) until you answer: Keep one, Merge (the same
// thing), or Dismiss (not duplicates: all counted); Undo takes it back.
// Worked out from stored data on the server (portfolio/dupes.py); nothing is
// sent. The Settings tab carries the open count. Below 600 px: a phone book.
// v1.3.1: each extra record (not counted) can be marked a duplicate on its
// own, per group or for the whole list (Undo); confirmed ones move to the
// "Confirmed duplicates" tab, read-only, never counted anywhere.
// Platform step 4 (20 Oct 2026): the price flags (figures that may be wrong,
// still counted) moved here from the Changes tab, which is your history only
// now: a third tab, "Prices to check" (/api/flags: type the right figure or
// dismiss; both undone here).
// 1 Nov 2026 (owner: 872 open, 742 of one kind): Dismiss all for a group, and one
// line with Undo all for it under Corrected or dismissed.
'use strict';

let dcState = null;
let dcTab = 'possible';
let dcFlagsView = null;

// Settings (the page around this one, when framed) counts the open checks beside
// "Backups & checks": ask it to count again after an answer.
function dcTellSettings() {
  try { if (parent !== window && typeof parent.setStatusLoad === 'function') parent.setStatusLoad(); } catch (e) { /* not framed by Settings */ }
}

function dcBadge(n) {
  const b = $('#dcBadge');
  if (!b) return;
  b.hidden = !n;
  b.textContent = n > 99 ? '99+' : String(n);
}

const DC_STATUS = {open: ['not counted twice: waiting for you', 'pill-warn'], kept: ['kept one', 'pill-ok'],
  merged: ['merged', 'pill-ok'], dismissed: ['not duplicates: all counted', '']};

function dcEntries(g) {
  return g.entries.map(e => `<div class="dc-entry"><span class="pill ${e.counted ? 'pill-ok' : ''}">${e.counted ? 'counted' : 'not counted'}</span>
      <span>${esc(e.what)}</span>${g.status === 'open' && g.entries.length > 1 && g.kind !== 'suggested_and_unmatched'
        ? `<button class="btn btn-ghost btn-sm" data-dc-keep="${esc(g.key)}" data-dc-ref="${esc(e.ref)}">Keep this one</button>` : ''}${!e.counted
        ? `<button class="btn btn-ghost btn-sm" data-dc-confirm="${esc(e.ref)}">Mark as duplicate</button>` : ''}</div>`).join('');
}

function dcActs(g) {
  const extra = g.entries.filter(e => !e.counted).length;
  const all = extra ? `<button class="btn btn-sm" data-dc-group="${esc(g.key)}">Mark all as duplicates (${extra})</button>` : '';
  if (g.status !== 'open') return `${all}<button class="btn btn-ghost btn-sm" data-dc-undo="${esc(g.key)}">Undo</button>`;
  return `${all}<button class="btn btn-ghost btn-sm" data-dc-act="merge" data-dc-key="${esc(g.key)}">Merge</button>
    <button class="btn btn-ghost btn-sm" data-dc-act="dismiss" data-dc-key="${esc(g.key)}">Dismiss</button>`;
}

function dcWhen(ts) { return ts ? new Date(ts * 1000).toLocaleString() : '?'; }

function dcConfBody(c) {
  return `<div class="muted corr-sub"><strong>${esc(dcState.kinds[c.kind] || c.kind)}.</strong> ${esc(c.why || '')}</div>
    <div class="dc-entry"><span class="pill">duplicate, not counted</span><span>${esc(c.what || '')}</span></div>
    <div class="muted corr-sub">Detected ${esc(dcWhen(c.detected_at))} · confirmed ${esc(dcWhen(c.confirmed_at))} by ${esc(c.by)}</div>`;
}

function dcConfRow(c) {
  return `<div class="corr dc-row"><div class="corr-main"><div class="corr-name">${esc(c.title || c.name || c.ref)}</div>${dcConfBody(c)}</div>
    <div class="corr-act"><button class="btn btn-ghost btn-sm" data-dc-unconfirm="${esc(c.ref)}">Undo</button></div></div>`;
}

function dcConfirmedHtml() {
  const cs = dcState.confirmed || [];
  const book = pbList(cs, {scope: 'dupes-conf', name: c => c.name || c.title,
    meta: c => [dcState.kinds[c.kind] || c.kind, 'not counted'].join(' · '),
    body: c => `${dcConfBody(c)}<div class="corr-act"><button class="btn btn-ghost btn-sm" data-dc-unconfirm="${esc(c.ref)}">Undo</button></div>`});
  return `<p class="muted" style="font-size:14px">Records you confirmed as duplicates, kept here for the record (what was
      detected, why, when and who confirmed it). They are <strong>never counted</strong>: not in profit, totals, cost, sales,
      Unboxings or charts. <a href="api/export/duplicates.csv" download>Download them as CSV</a> (flagged "duplicate, not counted").</p>
    ${cs.length ? `<div class="corr-act" style="margin-bottom:8px"><button class="btn btn-ghost btn-sm" data-dc-unconfirm-all="1">Undo all</button></div>
      <div class="pb-desktop">${cs.map(dcConfRow).join('')}</div>${book}` : '<div class="notice ok">No confirmed duplicates yet.</div>'}`;
}

function dcRow(g) {
  const [st, cls] = DC_STATUS[g.status] || [g.status, ''];
  return `<div class="corr dc-row"><div class="corr-main"><div class="corr-name">${esc(g.title)} <span class="pill ${cls}">${esc(st)}</span></div>
      <div class="muted corr-sub"><strong>${esc(dcState.kinds[g.kind] || g.kind)}.</strong> ${esc(g.why)}</div>${dcEntries(g)}</div>
    <div class="corr-act">${dcActs(g)}</div></div>`;
}

// The price flags: data that may be wrong stays in use; type the right
// figure or dismiss the flag; both can be undone.
function dcFlagsHtml(f) {
  const c = f.counts;
  const head = `<p class="muted" style="font-size:14px">Nothing is hidden: a figure that looks wrong is still used, flagged here with the reason. Type the right figure, or dismiss the flag once you have looked. Both can be undone. Dismiss all clears a whole group at once; Undo all puts it back.</p>
    <div class="fl-sum"><span class="pill ${c.open ? 'pill-warn' : 'pill-ok'}">${c.open} open</span> <span class="pill">${c.corrected} corrected</span> <span class="pill">${c.dismissed} dismissed</span></div>`;
  const open = f.flags.filter(x => x.status === 'open');
  const done = f.flags.filter(x => x.status !== 'open' && !x.batch);   // a Dismiss all: one line below, not a row each
  const batches = f.batches || [];
  const fixInput = x => x.fix ? `<input class="input ch-price" inputmode="decimal" placeholder="${x.fix === 'price' ? '£ right price' : '£ cost each'}" aria-label="${x.fix === 'price' ? 'Right price' : 'Cost each'}" data-fl-value="${x.id}">
      <button class="btn btn-sm" data-fl-correct="${x.id}">Use this</button>` : '';
  const kinds = f.kinds.filter(k => k.open).map(k => `<details class="card fl-kind"${dcFlagsOpen.has(k.kind) ? ' open' : ''} data-fl-kind="${esc(k.kind)}">
      <summary><strong>${esc(k.title)} (${k.open})</strong></summary>
      <div class="corr-act fl-all"><button class="btn btn-danger btn-sm" data-fl-dismiss-all="${esc(k.kind)}">Dismiss all ${k.open.toLocaleString('en-GB')}</button></div>
      ${open.filter(x => x.kind === k.kind).map(x => `<div class="corr fl-row">
        <div class="corr-main"><div class="corr-name">${esc(x.name || '')}</div>
          <div class="corr-sub fl-reason">${esc(x.reason)}</div></div>
        <div class="corr-act">${fixInput(x)}<button class="btn btn-danger btn-sm" data-fl-dismiss="${x.id}">Dismiss</button></div>
      </div>`).join('')}</details>`).join('');
  const nDone = done.length + batches.reduce((n, b) => n + b.n, 0);
  const resolved = nDone ? `<details class="card"><summary><strong>Corrected or dismissed (${nDone.toLocaleString('en-GB')})</strong> <span class="muted">· each can be undone</span></summary>
      ${batches.map(b => `<div class="corr fl-row"><div class="corr-main"><div class="corr-name">${esc(b.title)}</div>
        <div class="muted corr-sub">${b.n.toLocaleString('en-GB')} dismissed all at once</div></div>
        <div class="corr-act"><button class="btn btn-ghost btn-sm" data-fl-undo-all="${esc(b.kind)}">Undo all</button></div></div>`).join('')}
      ${done.map(x => `<div class="corr fl-row"><div class="corr-main"><div class="corr-name">${esc(x.name || '')}</div>
        <div class="muted corr-sub">${x.status === 'corrected' ? `you typed ${money(x.user_value, 'GBP')}${x.previous_value != null ? ` (was ${money(x.previous_value, 'GBP')})` : ''}` : 'dismissed'} · ${esc(x.reason)}</div></div>
        <div class="corr-act"><button class="btn btn-ghost btn-sm" data-fl-undo="${x.id}">Undo</button></div></div>`).join('')}</details>` : '';
  return head + (open.length ? kinds : '<div class="notice ok">No open flags: nothing looks wrong right now.</div>') + resolved;
}
const dcFlagsOpen = new Set();

async function renderDataChecks() {
  const host = $('#dcCard');
  if (!host) return;
  try { dcState = (await api('/api/dupes')).data; } catch (e) {
    host.innerHTML = `<h2>Data checks</h2><p class="muted">${esc(e.message)}</p>`; return;
  }
  try { dcFlagsView = (await api('/api/flags')).data; } catch (e) { dcFlagsView = null; }
  dcBadge(dcState.counts.open);
  const gs = dcState.groups;
  const book = pbList(gs, {scope: 'dupes', name: g => g.name || g.title,
    meta: g => [dcState.kinds[g.kind] || g.kind, (DC_STATUS[g.status] || [g.status])[0]].join(' · '),
    body: g => `<div class="muted">${esc(g.why)}</div>${dcEntries(g)}<div class="corr-act">${dcActs(g)}</div>`});
  const nConf = (dcState.confirmed || []).length;
  const nFlags = dcFlagsView ? dcFlagsView.counts.open : null;
  const tabs = `<div class="tabs dc-tabs" role="tablist" style="margin-bottom:8px">
      <button class="tab" role="tab" data-dc-tab="possible" aria-selected="${dcTab === 'possible'}">Possible duplicates (${dcState.counts.open} open)</button>
      <button class="tab" role="tab" data-dc-tab="confirmed" aria-selected="${dcTab === 'confirmed'}">Confirmed duplicates (${nConf})</button>
      <button class="tab" role="tab" data-dc-tab="prices" aria-selected="${dcTab === 'prices'}">Checks${nFlags != null ? ` (${nFlags} open)` : ''}</button></div>`;
  if (dcTab === 'confirmed') {
    host.innerHTML = `<h2>Data checks</h2>${tabs}${dcConfirmedHtml()}<div id="dcMsg"></div>`;
    return;
  }
  if (dcTab === 'prices') {
    host.innerHTML = `<h2>Data checks</h2>${tabs}${dcFlagsView ? dcFlagsHtml(dcFlagsView) : '<p class="muted">The flags could not be read.</p>'}<div id="dcMsg"></div>`;
    return;
  }
  const extra = gs.reduce((n, g) => n + g.entries.filter(e => !e.counted).length, 0);
  host.innerHTML = `<h2>Data checks</h2>${tabs}
    <p class="muted" style="font-size:14px">The same cost or sale arriving from two places (a purchase read twice, one copy
      costed by two purchases, one sale answered for two copies). Nothing is counted twice: only the first record stored is
      counted until you answer. <strong>Keep</strong> one, <strong>Merge</strong> (they are the same thing), or
      <strong>Dismiss</strong> (not duplicates: every record counts), or <strong>Mark as duplicate</strong> one extra record
      (or all of them) to move it to Confirmed duplicates, never counted. Every answer can be undone.</p>
    ${extra ? `<div class="corr-act" style="margin-bottom:8px"><button class="btn btn-sm" data-dc-all="1">Mark all as duplicates (${extra})</button></div>` : ''}
    ${gs.length ? `<div class="pb-desktop">${gs.map(dcRow).join('')}</div>${book}` : '<div class="notice ok">No possible duplicates: nothing is counted twice.</div>'}
    <div id="dcMsg"></div>`;
}

document.addEventListener('click', async e => {
  const t = e.target.closest('button');
  if (!t || !t.closest('#dcCard')) return;
  const d = t.dataset;
  if (d.dcTab) { dcTab = d.dcTab; await renderDataChecks(); return; }
  if (d.flDismissAll || d.flUndoAll) {
    t.disabled = true;
    try {
      await api(d.flDismissAll ? '/api/flags/dismiss_all' : '/api/flags/undo_all', {body: {kind: d.flDismissAll || d.flUndoAll}});
      await renderDataChecks();
      dcTellSettings();
    } catch (err) { t.disabled = false; const m = $('#dcMsg'); if (m) m.innerHTML = `<div class="notice bad">${esc(err.message)}</div>`; }
    return;
  }
  if (d.flDismiss || d.flCorrect || d.flUndo) {
    const id = +(d.flDismiss || d.flCorrect || d.flUndo), inp = $(`[data-fl-value="${id}"]`);
    t.disabled = true;
    try {
      if (d.flDismiss) await api('/api/flags/dismiss', {body: {id}});
      else if (d.flUndo) await api('/api/flags/undo', {body: {id}});
      else await api('/api/flags/correct', {body: {id, value: inp ? inp.value : null}});
      await renderDataChecks();
      dcTellSettings();
    } catch (err) { t.disabled = false; const m = $('#dcMsg'); if (m) m.innerHTML = `<div class="notice bad">${esc(err.message)}</div>`; }
    return;
  }
  let body = null;
  if (d.dcConfirm) body = {action: 'confirm', ref: d.dcConfirm};
  else if (d.dcGroup) body = {action: 'confirm_group', key: d.dcGroup};
  else if (d.dcAll) body = {action: 'confirm_all'};
  else if (d.dcUnconfirm) body = {action: 'unconfirm', ref: d.dcUnconfirm};
  else if (d.dcUnconfirmAll) body = {action: 'unconfirm_all'};
  else if (d.dcKeep) body = {key: d.dcKeep, action: 'keep', keep: d.dcRef};
  else if (d.dcAct) body = {key: d.dcKey, action: d.dcAct};
  else if (d.dcUndo) body = {key: d.dcUndo, action: 'undo'};
  if (!body) return;
  try { await api('/api/dupes', {body}); await renderDataChecks(); }
  catch (err) { const m = $('#dcMsg'); if (m) m.innerHTML = `<div class="notice bad">${esc(err.message)}</div>`; }
});

document.addEventListener('toggle', e => {
  const k = e.target && e.target.dataset && e.target.dataset.flKind;
  if (k) { if (e.target.open) dcFlagsOpen.add(k); else dcFlagsOpen.delete(k); }
}, true);

window.renderDataChecks = renderDataChecks;
window.dcShowTab = t => { dcTab = t; };
document.addEventListener('DOMContentLoaded', () => {
  api('/api/dupes').then(j => dcBadge(j.data.counts.open)).catch(() => {});
});
