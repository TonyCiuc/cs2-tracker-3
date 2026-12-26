// Slice 12b: CSV export links and the CSV import of costs. The import is a
// preview first (every row, with why a row can't be used), then proposals
// you Apply / Dismiss / Undo one by one: nothing is costed without a tap.
'use strict';

let csvOpen = false;
let csvText = '';
let csvPreview = null;
let csvMsg = '';
let csvKind = 'costs';       // v1.2 step 7: or 'sales' (CSFloat sales)

const CSV_STATUS = {ok: ['will be proposed', 'pill-ok'], check: ['check', 'pill-warn'], same: ['same cost', ''], problem: ['can’t use', 'pill-bad']};

function csvExports(source) {
  const s = encodeURIComponent(source || 'skinport');
  const a = (kind, label) => `<a class="btn btn-ghost btn-sm" href="api/export/${kind}.csv?source=${s}" download>${label}</a>`;
  return `<div class="csv-row"><strong>Export</strong> ${a('holdings', 'Holdings')} ${a('history', 'Price history')} ${a('changes', 'Historic Purchases answers')} ${a('unboxings', 'Unboxings')} ${a('duplicates', 'Confirmed duplicates (not counted)')}</div>
    <div class="muted csv-note">UTF-8 CSV that Excel opens with £ signs intact. Values by the marketplace picked above.</div>`;
}

function csvSalesTable(p) {
  const rows = p.rows.map(r => `<tr class="csv-${r.status}"><td class="num" data-label="Line">${r.line}</td>
      <td data-label="Item">${esc(r.item || '—')}${r.account ? `<div class="h-sub">${esc(r.account)}</div>` : ''}${r.asset_id ? `<div class="h-sub">asset ${esc(r.asset_id)}</div>` : ''}</td>
      <td class="num" data-label="Sale price">${r.price != null ? money(r.price, r.currency) : esc(r.raw_price || '—')}</td>
      <td data-label="Status"><span class="pill ${r.status === 'ok' ? 'pill-ok' : 'pill-bad'}">${r.status === 'ok' ? 'will be recorded' : 'can’t use'}</span>${r.reason ? `<div class="csv-reason">${esc(r.reason)}</div>` : ''}</td></tr>`).join('');
  const n = p.counts.ok || 0;
  return `<div class="csv-sum"><strong>Preview</strong> · ${n} to record · ${p.counts.problem || 0} can’t use</div>
    <div class="table-wrap"><table class="holdings csv-table"><thead><tr><th class="num">Line</th><th>Item</th><th class="num">Sale price</th><th>Status</th></tr></thead><tbody>${rows}</tbody></table></div>
    <div class="actions csv-actions"><button class="btn" data-csv-propose="1"${n ? '' : ' disabled'}>Record ${n} sale${n === 1 ? '' : 's'}</button>
      <span class="muted">Each sale can be undone in its event (Historic Purchases → Timeline).</span></div>`;
}

function csvPreviewTable(p) {
  if (!p) return '';
  if (p.kind === 'sales') return csvSalesTable(p);
  const rows = p.rows.map(r => {
    const [label, cls] = CSV_STATUS[r.status];
    const cost = r.cost != null ? money(r.cost, r.currency) + (r.currency !== 'GBP' && r.cost_gbp != null ? ` <span class="muted">= ${money(r.cost_gbp, 'GBP')}</span>` : '') : esc(r.raw_cost || '—');
    return `<tr class="csv-${r.status}"><td class="num" data-label="Line">${r.line}</td>
      <td data-label="Item">${esc(r.name || '—')}${r.account ? `<div class="h-sub">${esc(r.account)}</div>` : ''}</td>
      <td class="num" data-label="Cost per copy">${cost}${r.current != null ? `<div class="h-sub">now ${money(r.current, 'GBP')}</div>` : ''}</td>
      <td data-label="Status"><span class="pill ${cls}">${label}</span>${r.reason ? `<div class="csv-reason">${esc(r.reason)}</div>` : ''}</td></tr>`;
  }).join('');
  const n = (p.counts.ok || 0) + (p.counts.check || 0);
  return `<div class="csv-sum"><strong>Preview</strong> · ${esc(importSummary(p.counts))}</div>
    <div class="table-wrap"><table class="holdings csv-table"><thead><tr><th class="num">Line</th><th>Item</th><th class="num">Cost per copy</th><th>Status</th></tr></thead><tbody>${rows}</tbody></table></div>
    <div class="actions csv-actions"><button class="btn" data-csv-propose="1"${n ? '' : ' disabled'}>Propose ${n} cost${n === 1 ? '' : 's'}</button>
      <span class="muted">Proposals only: each one waits below for Apply or Dismiss.</span></div>`;
}

async function csvProposals() {
  let d;
  try { d = (await api('/api/import/costs')).data; } catch (e) { return `<div class="notice bad">${esc(e.message)}</div>`; }
  if (!d.pending.length && !d.applied.length && !(d.withdrawn || []).length) return '';
  const row = (c, applied) => `<div class="corr-row"><div class="corr-main"><strong>${esc(c.name)}</strong>
      <div class="muted corr-sub">${c.current_buy_price != null ? money(c.current_buy_price, 'GBP') + ' → ' : ''}${money(c.suggested_buy_price, 'GBP')} each · ${c.total_count} cop${c.total_count === 1 ? 'y' : 'ies'}${c.source_note ? ' · ' + esc(c.source_note) : ''}</div></div>
      <div class="corr-actions">${applied ? `<button class="btn btn-ghost btn-sm" data-csv-undo="${c.id}">Undo</button>`
        : `<button class="btn btn-sm" data-csv-apply="${c.id}">Apply</button> <button class="btn btn-ghost btn-sm" data-csv-dismiss="${c.id}">Dismiss</button>`}</div></div>`;
  return `<div class="csv-props"><strong>Costs from your CSV</strong> <span class="muted">${d.pending.length} waiting · ${d.applied.length} applied</span>
    ${d.pending.map(c => row(c, false)).join('')}${d.applied.map(c => row(c, true)).join('')}${withdrawnBlock(d.withdrawn)}</div>`;
}

async function csvRender(source) {
  const el = $('#pfCsv');
  if (!el) return;
  if (!csvOpen) { el.innerHTML = ''; return; }
  el.innerHTML = `<div class="card csv-card">
    <div class="ch-head"><h2>CSV</h2><button class="btn btn-ghost btn-sm" data-csv-toggle="1">Close</button></div>
    ${csvExports(source)}
    <div class="csv-import"><strong>Import</strong>
      <select class="input" id="csvKind" aria-label="What the CSV holds"><option value="costs"${csvKind === 'costs' ? ' selected' : ''}>Costs</option><option value="sales"${csvKind === 'sales' ? ' selected' : ''}>Sales (CSFloat)</option></select>
      <div class="muted csv-note">${csvKind === 'sales'
        ? 'Columns: <span class="mono">Item, Account, Price, Currency, Asset id</span>. One row per copy sold on CSFloat. Each row records the sale of a copy traded away from a CSFloat account (by asset id, or the oldest of that name), CSFloat’s fee taken off. A blank currency is GBP. Each sale can be undone in its event (Historic Purchases → Timeline).'
        : 'Columns: <span class="mono">Item, Account, Cost per copy, Currency</span>. Account can be blank when only one account holds the item; a blank currency is GBP. Our own Holdings export reads back in.'}</div>
      <div class="csv-row"><input type="file" id="csvFile" accept=".csv,text/csv" aria-label="Choose a CSV file">
        <button class="btn btn-ghost btn-sm" data-csv-preview="1">Preview</button></div>
      <textarea id="csvBox" class="csv-box" rows="4" placeholder="…or paste the CSV here" aria-label="CSV text">${esc(csvText)}</textarea>
      ${csvMsg ? `<div class="notice">${csvMsg}</div>` : ''}
      <div id="csvPrev">${csvPreviewTable(csvPreview)}</div>
      <div id="csvProps"></div></div></div>`;
  $('#csvProps').innerHTML = await csvProposals();
}

document.addEventListener('change', async e => {
  if (e.target.id === 'csvKind') {
    csvKind = e.target.value; csvPreview = null; csvMsg = '';
    return csvRender(window.pfCurrentSource ? window.pfCurrentSource() : 'skinport');
  }
  if (e.target.id !== 'csvFile' || !e.target.files[0]) return;
  csvText = await e.target.files[0].text();
  $('#csvBox').value = csvText;
});
document.addEventListener('input', e => { if (e.target.id === 'csvBox') csvText = e.target.value; });

document.addEventListener('click', async e => {
  const t = e.target.closest('[data-csv-toggle],[data-csv-preview],[data-csv-propose],[data-csv-apply],[data-csv-dismiss],[data-csv-undo]');
  if (!t) return;
  const d = t.dataset, src = window.pfCurrentSource ? window.pfCurrentSource() : 'skinport';
  csvMsg = '';
  try {
    if (d.csvToggle) { csvOpen = !csvOpen; }
    else if (d.csvPreview) { csvPreview = {...(await api(`/api/import/${csvKind}/preview`, {body: {csv: csvText}})).data, kind: csvKind}; }
    else if (d.csvPropose && csvKind === 'sales') {
      const r = (await api('/api/import/sales/propose', {body: {csv: csvText}})).data;
      csvPreview = null;
      csvMsg = esc(`${r.proposed} sale${r.proposed === 1 ? '' : 's'} recorded${r.counts.problem ? `, ${r.counts.problem} not` : ''}. Each can be undone in its event (Historic Purchases → Timeline).`);
    }
    else if (d.csvPropose) {
      const r = (await api('/api/import/costs/propose', {body: {csv: csvText}})).data;
      csvPreview = null;
      csvMsg = esc(`${r.proposed + r.updated} cost${r.proposed + r.updated === 1 ? '' : 's'} proposed. Apply or dismiss each below.`);
    }
    else if (d.csvApply) await api('/api/corrections/apply', {body: {id: +d.csvApply}});
    else if (d.csvDismiss) await api('/api/corrections/dismiss', {body: {id: +d.csvDismiss}});
    else if (d.csvUndo) await api('/api/corrections/revert', {body: {id: +d.csvUndo}});
  } catch (err) { csvMsg = esc(err.message); }
  await csvRender(src);
  if ((d.csvApply || d.csvUndo) && window.renderPortfolio) window.renderPortfolio();
});

window.csvRender = csvRender;
window.csvIsOpen = () => csvOpen;
