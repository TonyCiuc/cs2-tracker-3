// Track2-Portfolio page script. Vanilla JS, no build step.
'use strict';

const $ = (sel, root = document) => root.querySelector(sel);
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g,
  c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

// v1.1.1 (owner): proposals withdrawn because the holding went or changed:
// kept, each with its plain reason (no buttons; they come back by themselves).
function withdrawnBlock(list) {
  const head = withdrawnHead(list);
  if (!head) return '';
  const row = c => `<div class="corr corr-withdrawn"><div class="corr-main"><div class="corr-name">${esc(c.name)}
      <span class="pill">withdrawn</span></div><div class="muted corr-sub">${esc(c.withdrawn_reason || '')}</div></div>
    <div class="corr-price muted"><s>${money(c.suggested_buy_price, c.currency)}</s></div></div>`;
  return `<details class="corr-withdrawn-list" open><summary class="muted">${esc(head)}</summary>${list.map(row).join('')}</details>`;
}

// v1.2 (Q2): ONE search term for the Portfolio holdings, its Unboxings tabs
// and the Changes lists (pfFilterRows in model.js). A search never hides
// anything unseen: the box says "N of M match" with a way to clear it.
let appQuery = '';
const searchPaint = {};          // scope -> repaints that scope's list from data already loaded

function searchBox(scope, shown, total) {
  const note = appQuery.trim() ? `<span class="muted search-note" role="status">${shown} of ${total} match
      · <button class="linkish" data-search-clear="${esc(scope)}">clear</button></span>` : '';
  return `<span class="search"><input type="search" class="input search-input" data-search="${esc(scope)}"
      placeholder="Search name, skin, wear, category" aria-label="Search by name, skin, wear or category" value="${esc(appQuery)}" autocomplete="off">${note}</span>`;
}

let searchTimer = null;
async function searchRepaint(scope, keepFocus) {
  if (!searchPaint[scope]) return;
  await searchPaint[scope]();
  const box = keepFocus && document.querySelector(`[data-search="${scope}"]`);
  if (box) { box.focus(); box.setSelectionRange(box.value.length, box.value.length); }
}
document.addEventListener('input', e => {
  const scope = e.target.dataset && e.target.dataset.search;
  if (!scope) return;
  appQuery = e.target.value;
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => searchRepaint(scope, true), 150);
});
document.addEventListener('click', e => {
  const b = e.target.closest('[data-search-clear]');
  if (!b) return;
  appQuery = '';
  searchRepaint(b.dataset.searchClear, true);
});

async function api(path, opts = {}) {
  const init = {method: opts.method || 'GET', headers: {}};
  if (opts.body !== undefined) {
    init.method = opts.method || 'POST';
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(opts.body);
  }
  let res, j = null;
  try {
    res = await fetch(path.charAt(0) === '/' ? path.slice(1) : path, init);   // relative: works under /pf/
    j = await res.json().catch(() => null);
  } catch (e) {
    throw new Error('Lost contact with Track2-Portfolio. Is it still running?');
  }
  if (!res.ok || !j || j.ok === false) throw new Error((j && j.error) || `HTTP ${res.status}`);
  return j;
}

// ── Tabs (hash routing: #portfolio, #changes, #tokens, #settings) ───────────────────
const TABS = ['portfolio', 'changes', 'tokens', 'settings'];
const onShow = {};

// UI redesign 2, step 3: #settings/<section> shows only that section's cards
// (index.html data-sec), for the tracker's one Settings page
const SET_SECS = ['start', 'accounts', 'markets', 'safety', 'help'];
function showTab(name) {
  const [base, sec] = String(name).split('/');
  name = base;
  if (name === 'settings' && SET_SECS.includes(sec)) document.documentElement.setAttribute('data-set-sec', sec);
  else document.documentElement.removeAttribute('data-set-sec');
  if (!TABS.includes(name)) name = 'portfolio';
  for (const t of TABS) {
    $(`[data-panel="${t}"]`).hidden = t !== name;
    $(`.tab[data-tab="${t}"]`).setAttribute('aria-selected', String(t === name));
  }
  const want = '#' + name + (name === 'settings' && SET_SECS.includes(sec) ? '/' + sec : '');
  if (location.hash !== want) history.replaceState(null, '', want);
  if (onShow[name]) onShow[name]();
}

document.addEventListener('click', e => {
  const t = e.target.closest('[data-tab],[data-goto]');
  if (t) showTab(t.dataset.tab || t.dataset.goto);
});
// #signin is a direct link to the QR sign-in (accounts.js's qrOpen).
// Platform step 3 (20 Oct 2026): the Unboxings page is gone; #unboxings (a
// link, the tracker's old sidebar item) opens the Portfolio on How you got
// them, which holds the openings, trade-ups and tokens.
function route() {
  if (location.hash === '#signin' && window.qrOpen) { showTab('settings'); window.qrOpen(); return; }
  const h = location.hash.slice(1);
  if (h === 'unboxings' || h === 'moves') {        // 5 Nov 2026: #moves (Home's "See all moves") opens Moves
    if (window.pfSetView) window.pfSetView(h === 'moves' ? 'moves' : 'howgot');
    history.replaceState(null, '', '#portfolio');
    showTab('portfolio');
    return;
  }
  showTab(h || 'portfolio');
}
window.addEventListener('hashchange', route);

// ── Settings: this app ────────────────────────────────────────────────────
async function renderAppInfo() {
  try {
    const h = await fetch('health').then(r => r.json());
    const rows = [
      ['Status', `<span class="pill pill-ok">running</span> v${esc(h.version)}`],
      ['Database', `schema v${esc(h.schema_version)}`],
    ];
    if (h.data_dir) rows.push(['Data folder', `<span class="mono">${esc(h.data_dir)}</span>`]);
    if ('secrets_private' in h) {
      rows.push(['Secrets folder', h.secrets_private
        ? '<span class="pill pill-ok">owner-only</span>'
        : '<span class="pill pill-bad">NOT private</span>']);
    }
    if (h.fake_steam) rows.push(['Steam', '<span class="pill pill-warn">fake (fixtures, offline)</span>']);
    $('#appInfo').innerHTML = rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join('');
    const banner = $('#secretsBanner');
    if (h.secrets_private === false) {
      banner.textContent = 'Your secrets folder can be read by other users of this computer, so Steam ' +
        'sign-in is switched off. Restart the app; if this stays, check the folder’s permissions.';
      banner.hidden = false;
    } else banner.hidden = true;
  } catch (e) {
    $('#appInfo').innerHTML = `<dt>Status</dt><dd class="muted">${esc(e.message)}</dd>`;
  }
}
onShow.settings = () => {
  renderAppInfo();
  if (window.renderSetupCard) window.renderSetupCard();      // platform step 5: Getting started
  if (window.renderSettingsExtras) window.renderSettingsExtras();
  if (window.renderHistoryCard) window.renderHistoryCard();
  if (window.renderMarketplacesCard) window.renderMarketplacesCard();
  if (window.renderDataChecks) window.renderDataChecks();
  if (window.renderFetchCard) window.renderFetchCard();
  if (window.renderBackupsCard) window.renderBackupsCard();
};

document.addEventListener('DOMContentLoaded', () => {
  try { route(); } finally { document.documentElement.classList.remove('routing'); }
  renderAppInfo();
  pbTopbar();
  fxNote();
});

// Merged app (Q18): say so when money is shown converted from what is stored.
function fxNote() {
  const d = displayFx('GBP'), main = document.querySelector('main');
  if (!d || !main) return;
  const n = document.createElement('div');
  n.className = 'muted fx-note';
  n.style.cssText = 'font-size:14px;margin:0 0 10px';
  n.textContent = `Money is shown in ${d.cur} at today's rate (1 GBP = ${d.k.toFixed(4)} ${d.cur}); ` +
    'it is stored in GBP. Prices you type are in £, as the boxes show.';
  main.prepend(n);
}

// ── v1.3.0 (owner): the phone book, below 600 px ──────────────────────────
// A list rendered twice: the desktop's own markup (.pb-desktop) and, for a
// phone, an alphabetical list with sticky letter headers and compact cards
// that open on tap (.pb-phone). CSS shows one of the two. phoneBook() and
// pbLetter() (model.js) do the sorting, checked by tools/check_model.js.
// o: {scope, name(r), meta(r) -> text, body(r) -> HTML}
function pbList(rows, o) {
  const secs = phoneBook(rows, o.name);
  if (!secs.length) return '';
  const id = l => `pb-${o.scope}-${l === '#' ? 'num' : l}`;
  const card = r => `<details class="pb-card"><summary class="pb-sum"><span class="pb-name">${esc(o.name(r) || '(no name)')}</span>
      <span class="pb-meta muted">${esc(o.meta(r))}</span></summary><div class="pb-body">${o.body(r)}</div></details>`;
  return `<div class="pb-phone" data-pb="${esc(o.scope)}"><div class="pb-wrap">
    <div class="pb-secs">${secs.map(s => `<section class="pb-sec"><h4 class="pb-letter" id="${id(s.letter)}">${esc(s.letter)}</h4>
      ${s.rows.map(card).join('')}</section>`).join('')}</div>
    ${secs.length > 1 ? `<nav class="pb-index" aria-label="Jump to a letter">${secs.map(s =>
      `<button class="pb-jump" data-pb-jump="${id(s.letter)}">${esc(s.letter)}</button>`).join('')}</nav>` : ''}
  </div></div>`;
}
// v1.4 (owner): the shared "More details" block: grouped label/value rows
// (Value, Origin & purchase, Flags & checks, Technical); empty groups left out.
function moreDetails(groups, open) {
  const gs = (groups || []).map(g => ({title: g.title, rows: g.rows.filter(r => r && r[1] != null && r[1] !== '')})).filter(g => g.rows.length);
  if (!gs.length) return '';
  return `<details class="sk-more"${open ? ' open' : ''}><summary>More details</summary><div class="sk-groups">${gs.map(g =>
    `<section class="sk-group"><h4>${esc(g.title)}</h4><dl>${g.rows.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(String(v))}</dd></div>`).join('')}</dl></section>`).join('')}</div></details>`;
}
function pbTopbar() {
  const t = document.querySelector('.topbar');
  if (t) document.documentElement.style.setProperty('--topbar-h', t.offsetHeight + 'px');
}
window.addEventListener('resize', pbTopbar);
document.addEventListener('click', e => {
  const b = e.target.closest('[data-pb-jump]');
  if (!b) return;
  const h = document.getElementById(b.dataset.pbJump);
  if (h) h.scrollIntoView({block: 'start'});
});
