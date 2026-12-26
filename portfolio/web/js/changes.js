// Changes tab: your accounts' history, two tabs (the platform redesign, step
// 4, 20 Oct 2026; the owner's Q5/Q11): Timeline (every buy, sale, trade, opening,
// trade-up and token, timeline.js) and Graphs. Nothing waits here for an
// answer any more: what left or arrived is answered by itself
// (portfolio/auto_answers.py), and each event's window says so, with Undo.
// Price flags moved to Settings -> Data checks; Storage Unit reads
// to the Inventory tab (step 2); "How you got them" to the Portfolio (step 3).
// UI redesign 2, step 6 (22 Oct 2026): the shared page pattern. Number cards
// (every event, bought, sold, and what is left to match), then one list with
// Timeline | Graphs | To match as tabs. To match is the matching that moved
// here from Settings in step 3 (marketplaces.js fills #matchCard).
'use strict';

let chNotice = '';
let chTab = (() => { try { return localStorage.getItem('ch.tab2') || 'timeline'; } catch (e) { return 'timeline'; } })();
let chToMatch = null;           // marketplace trades still to match: the To match tab's count
let chFacets = null;            // the history's own counts, for the number cards

const CH_TABS = [['timeline', 'Timeline'], ['graphs', 'Graphs'], ['match', 'To match']];

function chTabsPaint() {
  const el = $('#chTabs');
  if (!el) return;
  el.innerHTML = CH_TABS.map(([k, label]) => `<button type="button" role="tab" class="k-tab" aria-selected="${k === chTab}"
    data-ch-tab="${k}">${esc(label)}${k === 'match' && chToMatch != null ? ` <span class="k-n">${chToMatch.toLocaleString('en-GB')}</span>` : ''}</button>`).join('');
}

// the four number cards: from the history's own counts (any filter aside) and the match lists
function chCardsPaint() {
  const el = $('#chCards'), facets = chFacets;
  if (!el) return;
  const k = (facets && facets.kinds) || {};
  const n = (...kinds) => kinds.reduce((s, x) => s + (k[x] || 0), 0);
  const all = Object.values(k).reduce((s, x) => s + x, 0);
  const since = facets && facets.first ? `since ${new Date(facets.first * 1000).getUTCFullYear()}` : 'nothing read yet';
  const num = v => facets ? v.toLocaleString('en-GB') : '…';
  const card = (label, v, sub, tab) => `<${tab ? `button type="button" data-ch-tab="${tab}"` : 'div'} class="k-card">
    <span class="k-k">${label}</span><span class="k-v">${v}</span><span class="k-s">${sub}</span></${tab ? 'button' : 'div'}>`;
  el.innerHTML = card('Events', num(all), since)
    + card('Bought', num(n('buy', 'store')), n('store') ? `${n('store').toLocaleString('en-GB')} from the store` : 'purchases')
    + card('Sold', num(n('sell')), `${n('trade').toLocaleString('en-GB')} trades besides`)
    + card('To match', chToMatch == null ? '…' : chToMatch.toLocaleString('en-GB'),
      chToMatch ? 'trades with no copy' : 'all matched', 'match');
}

async function chCountsLoad() {
  const [t, v] = await Promise.all([
    api('/api/timeline?limit=1').then(j => j.data.facets).catch(() => null),
    api('/api/venues').then(j => j.data).catch(() => null)]);
  if (v) chToMatch = mkToMatch(v);
  if (t) chFacets = t;
  chCardsPaint();
  chTabsPaint();
}

async function renderChanges(opts = {}) {
  const body = $('#chBody'), empty = $('#chEmpty');
  if (opts.accounts || !acctState.accounts.length) await loadAccounts();
  const none = !acctState.accounts.length;
  empty.hidden = !none;
  $('#chCards').hidden = none;
  $('#chList').hidden = none;
  if (none) { body.innerHTML = ''; $('#chActions').innerHTML = ''; return; }
  $('#chActions').innerHTML = '<button type="button" class="k-btn" id="chSync">Read inventories now</button>';
  if (!CH_TABS.some(([k]) => k === chTab)) chTab = 'timeline';
  chTabsPaint();
  if (!$('#chCards').innerHTML || opts.accounts) { chCardsPaint(); chCountsLoad(); }
  const notice = chNotice ? `<div class="k-notice ch-notice">${chNotice}</div>` : '';
  if (chTab === 'match') {
    body.innerHTML = notice + '<div id="matchCard" class="ch-match"><p class="muted">Loading…</p></div>';
    if (window.renderMarketplacesCard) window.renderMarketplacesCard();
    return;
  }
  body.innerHTML = notice + '<div id="tlBox"></div>';
  if (chTab === 'graphs') tlGraphs($('#tlBox'));
  else tlRender($('#tlBox'));
}

// marketplaces.js, after filling #matchCard (an Apply, Dismiss or Undo too)
window.chMatchCount = n => { chToMatch = n; chTabsPaint(); chCardsPaint(); };

document.addEventListener('click', e => {
  const t = e.target.closest('button');
  if (!t || !t.closest('#tab-changes')) return;
  if (t.dataset.chTab) {
    chTab = t.dataset.chTab; chNotice = '';
    try { localStorage.setItem('ch.tab2', chTab); } catch (err) { /* not remembered */ }
    renderChanges(); return;
  }
  if (t.id === 'chSync') {
    t.disabled = true; t.textContent = 'Reading…';
    api('/api/inventory/sync', {body: {}}).then(j => {
      chNotice = j.data.results.map(r => r.ok ? `${r.count} items read, ${r.changes || 0} changes` : esc(r.message || r.reason)).join('<br>');
    }).catch(err => { chNotice = esc(err.message); }).then(() => renderChanges({accounts: true}));
  }
});

window.renderChanges = renderChanges;
window.chShowTab = t => { chTab = t === 'graphs' ? 'graphs' : t === 'match' ? 'match' : 'timeline'; };    // older links (Needs you, Flags...) land on the Timeline
onShow.changes = () => renderChanges({accounts: true});
