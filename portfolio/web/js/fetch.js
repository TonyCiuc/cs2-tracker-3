// Fetch status: the top-bar chip and the Settings card (per source:
// requests, 429s, waits and why, budget, ETA, latency, last error + fix),
// the fetch mode and the Steam budget, and the troubleshooting map.
'use strict';

let fetchState = null;

function fetchChipRender(s) {
  const chip = $('#fetchChip');
  if (!s) { chip.hidden = true; return; }
  chip.textContent = s.chip.text;
  chip.className = `chip chip-${s.chip.level}`;
  chip.title = `Fetch mode: ${s.mode.label} (${s.mode.source}). Open Settings for details.`;
  chip.hidden = false;
}

async function loadFetchStatus() {
  try {
    fetchState = (await api('/api/fetch/status')).data;
  } catch (e) {
    fetchState = null;
  }
  fetchChipRender(fetchState);
  return fetchState;
}

function fetchRowHtml(r) {
  const v = fetchRowView(r);
  const cell = (label, value, cls = '') => `<div class="fs-cell${cls}"><span class="fs-k">${label}</span><span class="fs-v">${value}</span></div>`;
  return `<div class="fs-row${v.idle ? ' idle' : ''}${r.waiting ? ' waiting' : ''}">
    <div class="fs-name">${esc(r.label)}${r.waiting ? ' <span class="pill pill-warn">waiting</span>' : ''}
      ${r.last_error && !r.last_error.resolved ? ' <span class="pill pill-bad">error</span>' : ''}</div>
    <div class="fs-grid">
      ${cell('Requests', esc(v.requests))}
      ${cell('429s', esc(v.refused))}
      ${cell('Waiting', esc(v.waiting))}
      ${cell('Budget left', esc(v.budget))}
      ${cell('ETA', esc(v.eta))}
      ${cell('Latency', esc(v.latency))}
      ${cell('Last error', esc(v.error))}
    </div>
    ${v.fix ? `<div class="fs-fix"><strong>What to do:</strong> ${esc(v.fix)}</div>` : ''}
  </div>`;
}

async function renderFetchCard() {
  const host = $('#fetchCard');
  if (!host) return;
  const s = await loadFetchStatus();
  if (!s) { host.innerHTML = '<h2>Fetch status</h2><p class="muted">Could not load the fetch status.</p>'; return; }
  const m = s.mode;
  const reasons = (m.source === 'override' ? [{text: 'Set by you in Settings.'}] : m.automatic.reasons)
    .map(r => `<li>${esc(r.text)}</li>`).join('');
  host.innerHTML = `<h2>Fetch status</h2>
    <div class="fs-mode">
      <div><span class="pill ${m.mode === 'normal' ? 'pill-ok' : m.mode === 'conserve' ? 'pill-warn' : 'pill-bad'}">${esc(m.label)}</span>
        <span class="muted">${m.source === 'override' ? 'set by you' : 'automatic'}</span></div>
      <ul class="fs-reasons">${reasons}</ul>
      <div class="fs-controls">
        <span class="muted">How hard the app may use Steam is one setting: Settings → Updates &amp; Steam speed.</span>
        <button class="btn btn-ghost btn-sm" id="fsRefresh">Refresh</button>
      </div>
    </div>
    <div class="fs-list">${s.sources.map(fetchRowHtml).join('')}</div>
    <details class="fs-map"><summary>Troubleshooting map</summary>
      <div class="table-wrap"><table class="fetch-table"><thead><tr><th>Symptom</th><th>What it is</th><th>What to do</th></tr></thead>
      <tbody>${s.troubleshooting.map(t => `<tr><td>${esc(t.symptom)}</td><td>${esc(t.title)}</td><td>${esc(t.fix)}</td></tr>`).join('')}</tbody></table></div>
    </details>`;
}

document.addEventListener('click', async e => {
  if (e.target.id === 'fsRefresh') return renderFetchCard();
  if (e.target.id === 'fetchChip') { location.hash = '#settings'; setTimeout(() => { const c = $('#fetchCard'); if (c) c.scrollIntoView(); }, 50); }
});

document.addEventListener('DOMContentLoaded', () => {
  loadFetchStatus();
  setInterval(() => { if (!document.hidden) { if (location.hash.startsWith('#settings')) renderFetchCard(); else loadFetchStatus(); } }, 30000);
});
window.renderFetchCard = renderFetchCard;
