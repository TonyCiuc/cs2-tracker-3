// Getting started (platform step 5, owner 20 Oct 2026; portfolio/setup.py).
//   * No account: Portfolio, Changes and Tokens show one Connect card and no
//     figures (Home shows the same card, web/vendor/ui-new.html).
//   * Settings → "Getting started": sign in with Steam → a marketplace key
//     (can be skipped) → your primary marketplace → after an account's first
//     inventory read, its Storage Units. Worked out from what is stored, so a
//     new account added later gets the steps it still needs. Hidden once done.
'use strict';

// UI redesign 2, step 4: the one Connect card, the same as the tracker's own
// pages (kit.css .k-empty). Inside the tracker its button opens the first-run
// guide; this app on its own opens the Steam sign-in.
function setupConnectHtml() {
  const P = window.parent, guide = P !== window && typeof P.frOpen === 'function';
  return `<div class="k-empty"><span class="k-empty-ic" aria-hidden="true"><svg width="24" height="24" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/></svg></span>
    <h2 class="empty-title">Add your Steam account</h2>
    <p class="muted">Your inventory, its worth and your history appear here once an account is added. Sign in with the Steam app, or watch a public profile.</p>
    <div class="actions setup-connect-acts"><button class="btn k-btn" ${guide ? 'data-fr-open="1"' : 'data-qr="1"'}>Add account</button></div></div>`;
}

function setupPaintConnect() {
  document.querySelectorAll('.empty.connect').forEach(el => { el.innerHTML = setupConnectHtml(); });
}
document.addEventListener('click', e => {
  if (!e.target.closest('[data-fr-open]')) return;
  try { window.parent.frOpen(1); } catch (err) { if (window.qrOpen) window.qrOpen(); }
});

let setupState = null;

function setupStep(n, title, done, body) {
  return `<li class="setup-step${done ? ' done' : ''}">
    <span class="setup-n" aria-hidden="true">${done ? '✓' : n}</span>
    <div class="setup-main"><div class="setup-title">${title}${done ? ' <span class="pill pill-ok">done</span>' : ''}</div>
      ${done ? '' : body}</div></li>`;
}

async function renderSetupCard() {
  const host = $('#setupCard');
  if (!host) return;
  try {
    setupState = (await api('/api/setup')).data;
  } catch (e) {
    host.hidden = true;
    return;
  }
  const s = setupState, st = s.steps;
  if (s.done) { host.hidden = true; host.innerHTML = ''; return; }
  const offers = st.storage.offer.map(o => `<div class="setup-acct"><strong>${esc(o.name)}</strong>
      <div class="actions">${o.signed_in
        ? '<button class="btn btn-sm" data-to-inventory="1">Read its Storage Units in Inventory</button>'
        : `<button class="btn btn-sm" data-qr-storage="${esc(o.steamid)}">Sign in for Storage Units</button>`}
        <button class="btn btn-ghost btn-sm" data-setup-skip="storage" data-sid="${esc(o.steamid)}">Not now</button></div></div>`).join('');
  host.hidden = false;
  host.innerHTML = `<h2>Getting started</h2>
    <ol class="setup-steps">
      ${setupStep(1, 'Sign in with Steam', st.account.done, `<p class="muted">Scan a QR code with the Steam mobile app. Up to 5 accounts.</p>
        <div class="actions"><button class="btn" data-qr="1">Sign in with Steam</button></div>`)}
      ${setupStep(2, 'Marketplaces', st.marketplaces.done, `<p class="muted">Prices need no key. A marketplace key adds your own
        trades there (purchases cost their copies) and a key test. You can add one any time.</p>
        <div class="actions"><button class="btn btn-sm" data-setup-goto="mkCard">Add a key</button>
          <button class="btn btn-ghost btn-sm" data-setup-skip="marketplaces">Skip</button></div>`)}
      ${setupStep(3, 'Your primary marketplace', st.primary.done, `<p class="muted">Every figure is on it: Home, the Portfolio,
        the Inventory and the item charts. The small logos on each item show the other marketplaces.</p>
        <div class="actions"><button class="btn btn-sm" data-setup-primary="${esc(st.primary.primary)}">Keep ${esc(st.primary.title)}</button>
          <button class="btn btn-ghost btn-sm" data-setup-goto="mkCard">Choose another</button></div>`)}
      ${setupStep(4, 'Your Storage Units', st.storage.done, `<p class="muted">Read after an account's first inventory read:
        items kept in Storage Units count too. It needs a second sign-in, as a Steam client, and CS2 closed.</p>${offers}`)}
    </ol>`;
}

document.addEventListener('click', async e => {
  const b = e.target.closest('[data-setup-skip],[data-setup-goto],[data-setup-primary]');
  if (!b) return;
  try {
    if (b.dataset.setupGoto) {
      const el = document.getElementById(b.dataset.setupGoto);
      // inside the tracker's Settings page each card is in its own section: go there
      const sec = el && el.dataset.sec, P = window.parent;
      if (sec && document.documentElement.hasAttribute('data-set-sec') && P !== window && P.setShow) { P.setShow(sec); return; }
      if (el) el.scrollIntoView({behavior: 'smooth', block: 'start'});
      return;
    }
    if (b.dataset.setupSkip) {
      await api('/api/setup/skip', {body: {step: b.dataset.setupSkip, steamid: b.dataset.sid || ''}});
    } else if (b.dataset.setupPrimary) {
      await api('/api/markets/primary', {body: {id: b.dataset.setupPrimary}});
      if (window.renderMarketplacesCard) await window.renderMarketplacesCard();
    }
    await renderSetupCard();
  } catch (err) {
    alert(err.message);
  }
});

window.renderSetupCard = renderSetupCard;
document.addEventListener('DOMContentLoaded', setupPaintConnect);
