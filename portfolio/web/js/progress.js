// Settings: the older Market history read (switch, Stop / Continue, per account).
// The Apply / Dismiss / Undo buttons of a proposed cost (data-corr-*: the
// Tokens tab's and the openings list's). Platform step 1 (20 Oct 2026): costs
// from your Steam purchases and trades are set on each copy by themselves,
// so the "Costs from your Steam purchases" list left Changes in step 4.
'use strict';

async function renderHistoryCard() {
  const host = $('#histCard');
  if (!host) return;
  let c;
  try { c = (await api('/api/progress')).data; } catch (e) { host.innerHTML = `<h2>Steam Market history</h2><p class="muted">${esc(e.message)}</p>`; return; }
  const h = c.history;
  const running = h.state === 'running';
  const acct = a => `<li><strong>${esc(a.label || a.steamid)}</strong>: ${esc(a.status.replace('_', ' '))} ·
    ${a.pages} of ${a.pages_total == null ? '?' : a.pages_total} pages · ${a.purchases_stored} purchases, ${a.sales_stored} sales
    ${a.problem ? `<div class="pg-held">${esc(a.problem)}</div>` : ''}</li>`;
  host.innerHTML = `<h2>Steam Market history</h2>
    <p class="muted">Your purchases and sales are read once a day (the newest 8 pages). The older history is read once,
      from spare Steam budget only: at most ${h.per_hour} pages an hour, in the second half of each hour, never in Conserve or Steam-off.</p>
    <label class="switch"><input type="checkbox" id="histAuto"${h.auto ? ' checked' : ''}> Read the older history automatically after sign-in</label>
    ${h.auto && typeof acctState !== 'undefined' && acctState.signed_in_auto === false
      ? '<div class="pg-held">Held for now: <em>Read my signed-in Steam pages by themselves</em> (Steam accounts, above) is off, so nothing reads this by itself. <em>Read the newest history now</em> still works.</div>' : ''}
    <ul class="hist-accts">${h.accounts.map(acct).join('') || '<li class="muted">No signed-in account yet.</li>'}</ul>
    ${h.held ? `<div class="pg-held">Waiting: ${esc(h.held)}</div>` : ''}
    <div class="actions">
      ${running ? '<button class="btn btn-ghost btn-sm" id="histStop">Stop</button>'
        : `<button class="btn btn-sm" id="histStart">${h.pages_read ? 'Continue' : 'Start'}</button>`}
      ${h.accounts.some(a => a.status === 'stopped') ? '<button class="btn btn-ghost btn-sm" id="histAgain">Start over the stopped ones</button>' : ''}
      <button class="btn btn-ghost btn-sm" id="histSync">Read the newest history now</button>
    </div>
    <div id="histMsg"></div>`;
}

document.addEventListener('change', async e => {
  if (e.target.id !== 'histAuto') return;
  await api('/api/backfill/auto', {body: {on: e.target.checked}});
  renderHistoryCard();
});

document.addEventListener('click', async e => {
  const t = e.target;
  try {
    if (t.dataset.corrApply) await api('/api/corrections/apply', {body: {id: +t.dataset.corrApply}});
    else if (t.dataset.corrDismiss) await api('/api/corrections/dismiss', {body: {id: +t.dataset.corrDismiss}});
    else if (t.dataset.corrRevert) await api('/api/corrections/revert', {body: {id: +t.dataset.corrRevert}});
    else if (t.dataset.corrAll) {
      if (!confirm('Apply every proposed cost in this group? Each can be undone.')) return;
      await api('/api/corrections/apply_all', {body: {source: t.dataset.corrAll}});
    } else if (t.id === 'histStart') { await api('/api/backfill/start', {body: {}}); return renderHistoryCard(); }
    else if (t.id === 'histStop') { await api('/api/backfill/stop', {body: {}}); return renderHistoryCard(); }
    else if (t.id === 'histAgain') { await api('/api/backfill/start', {body: {again: true}}); return renderHistoryCard(); }
    else if (t.id === 'histSync') {
      t.disabled = true;
      const r = (await api('/api/market/sync', {body: {}})).data;
      $('#histMsg').innerHTML = `<div class="notice">${r.held ? esc(r.held) : r.accounts.map(a =>
        `${a.ok ? `${a.pages} pages read, ${a.purchases_stored} new purchases, ${a.stored} new sales` : esc(a.reason)}`).join('<br>') || 'Nothing to read.'}</div>`;
      t.disabled = false;
      return;
    } else return;
    if (location.hash === '#tokens' && window.renderTokens) window.renderTokens();
    else if (location.hash === '#changes' && window.renderChanges) window.renderChanges();
    else if (window.renderPortfolio) window.renderPortfolio();
  } catch (err) {
    alert(err.message);
  }
});

window.renderHistoryCard = renderHistoryCard;
