// Steam accounts: list, add (QR sign-in), switch, remove. (Someone else's
// account is watched from the Inventory tab: platform step 2.)
// The QR part is adapted from Track2's web/js/04-tokens.js (steamQr*).
'use strict';

let acctState = {accounts: [], current: null, secrets_private: true};

async function loadAccounts() {
  try {
    const j = await api('/api/accounts');
    acctState = j.data;
  } catch (e) {
    acctState = {accounts: [], current: null, secrets_private: true, error: e.message};
  }
  renderAccountChip();
  return acctState;
}

function renderAccountChip() {
  const chip = $('#accountChip');
  const cur = acctState.accounts.find(a => a.current);
  if (!cur) { chip.hidden = true; return; }
  const n = acctState.accounts.length;
  chip.textContent = (cur.account_name || cur.steamid) + (n > 1 ? ` +${n - 1}` : '');
  chip.title = 'Current Steam account';
  chip.hidden = false;
}

function accountRow(a) {
  const exp = a.public_only
    ? {cls: 'pill-muted', text: 'public only'}     // merged app: read from its public inventory, no sign-in
    : expiryLabel(a);
  const name = esc(a.account_name || (a.public_only ? 'Public account' : 'Steam account'));
  const scan = a.last_scan_at
    ? `Inventory read ${new Date(a.last_scan_at * 1000).toLocaleString()}` +
      (a.last_scan_count != null ? ` · ${a.last_scan_count} items` : '')
    : 'Inventory not read yet';
  return `<div class="acct${a.current ? ' current' : ''}">
    <div class="acct-main">
      <div class="acct-name">${name} ${a.current ? '<span class="pill pill-accent">current</span>' : ''}</div>
      <div class="acct-meta mono">${esc(a.steamid)}</div>
      <div class="acct-meta"><span class="pill ${exp.cls}">${esc(exp.text)}</span> · ${esc(scan)}</div>
      ${a.public_only ? `<div class="acct-meta muted" style="font-size:14px">Holdings, values, charts and the costs you type
        work. Market history costs, tokens, unboxings and Steam's own history need this account's sign-in.</div>` : ''}
      ${acctStorageLine(a)}
      ${acctSyncLines(a)}
    </div>
    <div class="acct-actions">
      ${a.current ? '' : `<button class="btn btn-ghost btn-sm" data-switch="${esc(a.steamid)}">Make current</button>`}
      ${a.public_only ? '<button class="btn btn-sm" data-qr="1">Sign in to unlock</button>'
        : a.needs_signin ? '<button class="btn btn-sm" data-qr="1">Sign in again</button>' : ''}
      <button class="btn btn-danger btn-sm" data-remove="${esc(a.steamid)}" data-name="${name}">Remove</button>
    </div>
    ${acctStorageBlock(a)}
  </div>`;
}

// 2 Nov 2026 (the trade-detection round): what this account's syncing last did,
// in plain words (steam/jobs.sync_status), so a part Steam would not show, a
// refused sign-in or a waiting read is said, never silent.
const ACCT_SYNC = {ok: ['pill-ok', 'up to date'], syncing: ['pill-ok', 'reading soon'],
  delayed: ['pill-warn', 'delayed'], attention: ['pill-warn', 'needs a look'], sign_in: ['pill-bad', 'sign in again']};

function acctSyncLines(a) {
  const s = a.sync;
  if (!s) return '';
  const [cls, label] = ACCT_SYNC[s.state] || ACCT_SYNC.attention;
  const mark = {ok: '', warn: '⚠ ', bad: '⚠ '};
  return `<div class="acct-meta">Syncing: <span class="pill ${cls}">${esc(label)}</span></div>` +
    (s.lines || []).map(l => `<div class="acct-meta${l.level === 'ok' ? ' muted' : ''}" style="font-size:14px">` +
      `${mark[l.level] || ''}${esc(l.text)}</div>`).join('');
}

// Full build (19 Oct 2026): Storage Units are read through CS2's Game
// Coordinator, which needs a second sign-in per account, as a Steam client
// (steam/storage_read.py). Its state comes with /api/accounts (`storage`).
function acctStorageOf(a) {
  const st = (acctState.storage && acctState.storage.accounts) || {};
  return st[a.steamid] || {};
}

function acctStorageLine(a) {
  const c = acctStorageOf(a).client;
  const pill = !c ? '<span class="pill">not signed in</span>'
    : c.needs_signin ? '<span class="pill pill-bad">sign in again</span>'
    : '<span class="pill pill-ok">signed in</span>';
  return `<div class="acct-meta">Storage Units: ${pill}</div>`;
}

// Platform step 2 (20 Oct 2026): the Storage Units read itself, its result and
// its Undo are in the Inventory tab, beside the account; here, only the
// Steam-client sign-in it needs.
function acctStorageBlock(a) {
  const st = acctStorageOf(a), c = st.client;
  const off = acctState.secrets_private ? '' : ' disabled title="The secrets folder is not private"';
  return `<div class="acct-storage">
    <button class="btn btn-ghost btn-sm" data-qr-storage="${esc(a.steamid)}"${off}>${c ? 'Sign in for Storage Units again' : 'Sign in for Storage Units'}</button>
    ${c ? `<button class="btn btn-ghost btn-sm" data-storage-out="${esc(a.steamid)}">Forget this sign-in</button>` : ''}
    ${c ? `<button class="btn btn-sm" data-to-inventory="1">Read Storage Units in Inventory</button>` : ''}
  </div>`;
}

async function renderAccountsCard() {
  const host = $('#acctCard');
  if (!host) return;
  await loadAccounts();
  const s = acctState;
  const list = s.accounts.length
    ? `<div class="acct-list">${s.accounts.map(accountRow).join('')}</div>`
    : '<p class="muted">No Steam account yet. Sign in with the Steam mobile app: this app never sees your password.</p>';
  const disabled = s.secrets_private ? '' : ' disabled title="The secrets folder is not private"';
  const full = s.accounts.length >= 5;
  host.innerHTML = `<h2>Steam accounts <span class="muted" style="font-size:14px;font-weight:400">${s.accounts.length} of 5</span></h2>${list}
    <div class="actions">
      <button class="btn" data-qr="1"${disabled}${full ? ' disabled title="5 accounts is the most this app keeps"' : ''}>${s.accounts.length ? 'Add another account' : 'Sign in with Steam'}</button>
    </div>
    <p class="muted" style="font-size:14px;margin:10px 0 0">Someone else's inventory? Watch it from the Inventory tab:
      it is never part of your Portfolio.</p>
    <p class="muted" style="font-size:14px;margin:12px 0 0">${s.secrets_encrypted
      ? 'Sign-ins are kept in the app’s key store, encrypted so only your Windows user can read them.'
      : 'Sign-ins are kept in the app’s key store: a private folder on this computer that only the app’s own user can read.'}
      Removing an account deletes its sign-in here; Steam keeps listing it under
      <em>Authorized devices</em> until you remove it there.</p>
    <div class="auto-read" style="margin-top:14px;padding-top:12px;border-top:1px solid var(--line, rgba(127,127,127,.25))">
      <label style="display:flex;gap:10px;align-items:flex-start;cursor:pointer">
        <input type="checkbox" data-signed-auto="1"${s.signed_in_auto ? ' checked' : ''} style="margin-top:3px">
        <span><b>Read my signed-in Steam pages by themselves</b>
          <span class="muted" style="display:block;font-size:14px;margin-top:2px">Market history (costs), inventory history
          (Historic Purchases), token history and long price history, a little at a time in the background. <b>Off</b> by default:
          Steam's Subscriber Agreement (4.C) does not allow non-human-controlled systems, and an unattended read is one.
          With it off, every <em>Read now</em> / <em>Update</em> button still works: that is you pressing it. Nothing in
          this app can buy, sell or list; the one trade it can make is accepting a gift, on an account you switch that on for (below).</span></span>
      </label>
    </div>
    ${tradeAlertsBlock(s)}`;
}

// Full build, Step 5: trade offer alerts (steam/trade_offers.py), checked
// every 2 minutes; a new or changed offer pops up with "Open trade on Steam".
function tradeAlertsBlock(s) {
  const t = s.trade_offers || {accounts: {}};
  const now = Date.now() / 1000;
  const line = a => {
    const st = t.accounts[a.steamid] || {};
    const key = t.key_saved && t.owner === a.steamid;
    const how = key ? 'with your Steam Web API key'
      : a.public_only ? 'needs its sign-in, or your Steam Web API key'
      : s.signed_in_auto ? 'with its sign-in' : 'with its sign-in, when you press Check now';
    const when = st.last ? `checked ${agoText(now - st.last)}` : 'not checked yet';
    return `<li><span class="to-name">${esc(a.account_name || a.steamid)}</span>
      <span class="muted">${esc(when)} · ${esc(how)}</span>${st.error ? ` <span class="pill pill-bad">${esc(st.error)}</span>` : ''}
      <label class="to-auto"><input type="checkbox" data-to-auto="${esc(a.steamid)}"${st.auto_gift ? ' checked' : ''}${s.signed_in_auto ? '' : ' disabled'}>
        <span>Accept gifts by themselves</span></label></li>`;
  };
  // 1 Nov 2026: what was accepted by itself, or why not, newest first
  const said = {accepted: 'accepted', skipped: 'left to you', failed: 'not accepted', confirm: 'to confirm in the Steam app'};
  const log = (t.auto_log || []).map(x => {
    const a = s.accounts.find(y => y.steamid === x.steamid);
    return `<li><span class="muted">${esc(agoText(now - x.at))}</span> ${esc((a && a.account_name) || x.steamid)}:
      a gift from …${esc(String(x.partner || '').slice(-4))} ${esc(said[x.outcome] || x.outcome)}${x.why ? ` (${esc(x.why)})` : ''}${x.get && x.get.length
      ? ` · ${esc(x.get.slice(0, 3).join(', '))}${x.get.length > 3 ? ` and ${x.get.length - 3} more` : ''}` : ''}</li>`;
  }).join('');
  const owner = t.key_saved ? `<label class="to-owner">Your Steam Web API key is for
      <select class="input" data-to-owner="1"><option value="">none of these accounts</option>${s.accounts.map(a =>
        `<option value="${esc(a.steamid)}"${t.owner === a.steamid ? ' selected' : ''}>${esc(a.account_name || a.steamid)}</option>`).join('')}</select></label>` : '';
  return `<div class="trade-alerts">
    <b>Trade offer alerts</b>
    <span class="muted to-note">Checked every 2 minutes. A new offer, or one accepted, declined, countered or expired, pops up
      with both sides priced and "Open trade on Steam". Checks use the Steam Web API's own allowance, so price reads keep
      the whole hourly Steam budget. Nothing here declines or sends an offer.</span>
    <ul class="to-list">${s.accounts.map(line).join('')}</ul>
    <span class="muted to-note"><b>Accept gifts by themselves</b> accepts, within 2 minutes, an offer where you give nothing
      (a P2P marketplace seller's delivery, or your other account), checked again with Steam just before. An offer that asks for
      any of your items is never accepted: it pops up for you as always. ${s.signed_in_auto ? '' : 'It needs <b>Read my signed-in Steam pages by themselves</b> on (above). '}Steam's
      rules don't allow accepting by a program, so this can cost a trade ban.</span>
    ${log ? `<ul class="to-list to-log" aria-label="Gifts accepted by themselves">${log}</ul>` : ''}
    ${owner}
    <div class="actions"><button class="btn btn-ghost btn-sm" data-to-check="1"${s.accounts.length ? '' : ' disabled'}>Check trade offers now</button></div>
    <div id="toMsg" role="status"></div>
  </div>`;
}

document.addEventListener('change', async e => {
  const g = e.target.closest('[data-to-auto]');
  if (g) {                                 // 1 Nov 2026: gifts accepted by themselves, per account
    if (g.checked && !confirm('Accept gifts on this account by themselves?\n\nOnly offers where you give nothing are ' +
        'accepted, checked again just before. Steam\'s rules don\'t allow accepting by a program: this can cost a trade ban.')) {
      g.checked = false; return;
    }
    try { await api('/api/trade_offers/auto_gift', {body: {steamid: g.dataset.toAuto, on: g.checked}}); } catch (err) { alert(err.message); }
    return renderAccountsCard();
  }
  const o = e.target.closest('[data-to-owner]');
  if (o) {
    try { await api('/api/trade_offers/owner', {body: {steamid: o.value}}); } catch (err) { alert(err.message); }
    return renderAccountsCard();
  }
  const t = e.target.closest('[data-signed-auto]');
  if (!t) return;
  if (t.checked && !confirm('Let the app read your signed-in Steam pages by itself, in the background?\n\n' +
      "This is the grey area of Steam's rules (non-human-controlled access). It only ever reads your own " +
      'history, slowly, and never buys, sells or trades. See the security report before switching it on.')) {
    t.checked = false; return;
  }
  try { await api('/api/steam/signed_in_auto', {body: {on: t.checked}}); } catch (err) { alert(err.message); }
  await renderAccountsCard();
});

document.addEventListener('click', async e => {
  const b = e.target.closest('[data-switch],[data-remove],[data-qr],[data-qr-close],[data-qr-retry],[data-qr-storage],[data-storage-out],[data-to-inventory],[data-to-check]');
  if (!b) return;
  try {
    if (b.dataset.toInventory) {             // platform step 2: the read is beside the account in Inventory
      const top = window.parent !== window ? window.parent : null;
      if (top && typeof top.showTab === 'function') top.showTab('inventory');
      else location.href = '/#inventory';
      return;
    } else if (b.dataset.switch) {
      await api('/api/accounts/switch', {body: {steamid: b.dataset.switch}});
    } else if (b.dataset.remove) {
      if (!confirm(`Remove ${b.dataset.name}? Its sign-in is deleted from this app. Its holdings stay.`)) return;
      await api('/api/accounts/remove', {body: {steamid: b.dataset.remove}});
    } else if (b.dataset.qrStorage) {
      return qrOpen('storage');
    } else if (b.dataset.toCheck) {
      b.disabled = true;
      const r = (await api('/api/trade_offers/check', {body: {}})).data;
      const rows = Object.entries(r);
      await renderAccountsCard();
      const msg = rows.length ? rows.map(([sid, x]) => {
        const a = acctState.accounts.find(y => y.steamid === sid);
        const n = esc((a && a.account_name) || sid);
        return x.ok ? `${n}: ${x.offers} open offer${x.offers === 1 ? '' : 's'}${x.alerts ? `, ${x.alerts} new alert${x.alerts === 1 ? '' : 's'}` : ''}` : `${n}: ${esc(x.message)}`;
      }).join('<br>') : 'No account can be checked: sign in, or save your Steam Web API key and say whose it is.';
      $('#toMsg').innerHTML = `<div class="notice">${msg}</div>`;
      return;
    } else if (b.dataset.storageOut) {
      if (!confirm('Forget the Storage Units sign-in for this account? Its web sign-in stays. Steam keeps listing it under Authorized devices until you remove it there.')) return;
      await api('/api/storage/sign_out', {body: {steamid: b.dataset.storageOut}});
    } else if (b.dataset.qrRetry) {
      return qrOpen(qr && qr.kind);
    } else if (b.dataset.qr) {
      return qrOpen();
    } else if (b.dataset.qrClose) {
      return qrClose();
    }
    await renderAccountsCard();
    if (window.renderSetupCard) window.renderSetupCard();
    if (window.renderPortfolio) window.renderPortfolio();
  } catch (err) {
    alert(err.message);
  }
});

// ── QR sign-in ────────────────────────────────────────────────────────────
let qr = null;   // {handle, timer, url, interval} for the sign-in on screen

function qrLib() {
  if (window.qrcode) return Promise.resolve();
  return new Promise((ok, fail) => {
    const s = document.createElement('script');
    s.src = 'vendor/qrcode.js';
    s.onload = ok;
    s.onerror = () => fail(new Error('The QR code library failed to load.'));
    document.head.appendChild(s);
  });
}

function qrStatus(text, bad) {
  const el = $('#qrStatus');
  el.textContent = text || '';
  el.classList.toggle('bad', !!bad);
}

function qrDraw(url) {
  if (!url || (qr && qr.url === url)) return;
  const code = qrcode(0, 'M');
  code.addData(url);
  code.make();
  $('#qrBox').innerHTML = code.createSvgTag({cellSize: 6, margin: 2, scalable: true});
  if (qr) qr.url = url;
}

function qrFail(msg) {
  if (qr && qr.timer) clearTimeout(qr.timer);
  qrStatus(msg, true);
  $('#qrRetry').hidden = false;
}

function qrClose() {
  if (qr && qr.timer) clearTimeout(qr.timer);
  qr = null;
  $('#qrModal').hidden = true;
  $('#qrNote').hidden = true;
}

async function qrOpen(kind) {
  qrClose();
  const me = {handle: null, timer: null, url: null, interval: 5000, kind: kind === 'storage' ? 'storage' : 'web'};
  qr = me;
  $('#qrTitle').textContent = me.kind === 'storage' ? 'Sign in for Storage Units' : 'Sign in with Steam';
  $('#qrNote').hidden = me.kind !== 'storage';
  $('#qrModal').hidden = false;
  $('#qrBox').innerHTML = '<span>Starting…</span>';
  $('#qrRetry').hidden = true;
  qrStatus('');
  try {
    await qrLib();
    const j = await api('/api/steam/qr/start', {body: me.kind === 'storage' ? {for: 'storage'} : {}});
    if (qr !== me) return;
    me.handle = j.data.handle;
    me.interval = Math.max(2, Number(j.data.interval) || 5) * 1000;
    qrDraw(j.data.challenge_url);
    qrStatus('Open the Steam app, tap the shield (Steam Guard), then scan this code.');
    me.timer = setTimeout(qrPoll, me.interval);
  } catch (e) {
    if (qr === me) qrFail(e.message || String(e));
  }
}

async function qrPoll() {
  const me = qr;
  if (!me || !me.handle) return;
  let j;
  try {
    j = await api('/api/steam/qr/poll?handle=' + encodeURIComponent(me.handle));
  } catch (e) {
    if (qr === me) { qrStatus('Lost contact with the app — retrying…', true); me.timer = setTimeout(qrPoll, me.interval); }
    return;
  }
  if (qr !== me) return;
  const d = j.data || {};
  if (d.state === 'done') {
    qrClose();
    await renderAccountsCard();
    if (window.renderSetupCard) window.renderSetupCard();
    if (window.renderPortfolio) window.renderPortfolio();
    return;
  }
  if (d.state === 'failed') return qrFail('Steam sign-in failed: ' + (d.error || 'unknown error'));
  if (d.state === 'expired') return qrFail('This code has expired. Start again for a new one.');
  if (d.challenge_url) qrDraw(d.challenge_url);
  qrStatus(d.state === 'scanned'
    ? 'Scanned — now approve the sign-in in the Steam app…'
    : 'Open the Steam app, tap the shield (Steam Guard), then scan this code.');
  me.timer = setTimeout(qrPoll, me.interval);
}

document.addEventListener('keydown', e => { if (e.key === 'Escape' && qr) qrClose(); });

window.renderSettingsExtras = renderAccountsCard;
document.addEventListener('DOMContentLoaded', loadAccounts);
