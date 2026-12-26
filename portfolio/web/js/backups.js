// Settings, Backups (v1.1, owner 2026-10-01; Phase 9, 2026-10-09): the app
// copies its database into data/backups, and cs2tracker.db into the backups
// folder beside it, and checks every copy. Since 22 Oct 2026 (owner): every 2
// weeks, the newest 6 kept; "Back up now" at the top, beside the next date.
// One line per database (red when its newest copy is over d.stale_days old or
// failed its check), then the Portfolio's copies. Backups never include the
// secrets folder.
// Phase D (2026-10-13): copies are gzipped; the SD card's free space shows
// here (red under 5 GB), and so does a copy that failed (e.g. not enough space).
// 1 Nov 2026 (owner: "an option ... I can delete or download the backups"): every
// file in each database's backups folder, each with Download and Delete (asked
// first); the newest copy of each stays.
'use strict';

let bkNotice = '';

function bkSize(n) {
  return n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB';
}

function bkGb(n) {
  return (n / 1073741824).toFixed(1) + ' GB';
}

async function renderBackupsCard() {
  const card = $('#bkCard');
  if (!card) return;
  let d;
  try { d = (await api('/api/backups')).data; } catch (e) {
    card.innerHTML = `<h2>Backups</h2><div class="notice bad">${esc(e.message)}</div>`; return;
  }
  const when = t => new Date(t * 1000).toLocaleString('en-GB', {day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit'});
  const every = d.every_days % 7 ? `${d.every_days} days` : d.every_days === 7 ? 'week' : `${d.every_days / 7} weeks`;
  const next = d.next * 1000 <= Date.now() ? 'within the hour'   // the day starts in UTC: show that day
    : new Date(d.next * 1000).toLocaleDateString('en-GB', {weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC'}) + ', overnight';
  const sets = (d.sets || []).map(s => {
    const n = s.newest;
    const bad = s.stale || s.error || (n && s.check && s.check !== 'ok');
    const what = n
      ? `last copy ${esc(when(n.at))} · ${bkSize(n.size)} · ${s.check === 'ok' ? 'checked: ok' : s.check ? 'check failed: ' + esc(s.check) : 'not checked yet'}`
      : 'no copy yet';
    return `<li class="${bad ? 'bad' : ''}"><span><b>${esc(s.label)}</b> <span class="mono muted">${esc(s.folder)}</span></span>`
      + `<span class="${bad ? '' : 'muted'}">${what}${s.stale ? ` · <b>over ${d.stale_days} days old</b>` : ''} · ${s.count} kept`
      + `${s.error ? ` · <b>last try failed: ${esc(s.error)}</b>` : ''}</span></li>`;
  }).join('');
  const disk = d.disk;
  const low = disk && disk.low
    ? `<div class="notice bad">The SD card is nearly full: ${bkGb(disk.free)} free. Backups pause rather than fill it. Delete old files you no longer need, or ask for help.</div>` : '';
  const warn = (d.sets || []).some(s => s.stale || s.error || (s.newest && s.check && s.check !== 'ok'))
    ? `<div class="notice bad">A backup is missing, over ${d.stale_days} days old, or failed. Tap Back up now; if it fails again, the line below says why, and so does the service log (journalctl -u cs2tracker).</div>` : '';
  const diskLine = disk
    ? `<li class="${disk.low ? 'bad' : ''}"><span><b>SD card</b></span><span class="${disk.low ? '' : 'muted'}">${bkGb(disk.free)} free of ${bkGb(disk.total)}</span></li>` : '';
  const file = (s, f) => `<li class="bk-file"><span class="bk-fn"><span class="mono">${esc(f.name)}</span>
      <span class="muted">${esc(when(f.at))} · ${bkSize(f.size)}${f.auto ? '' : ' · not one of the scheduled copies'}${f.newest ? ' · the newest, always kept' : ''}</span></span>
      <span class="bk-acts"><a class="btn btn-ghost btn-sm" download href="api/backups/download?set=${encodeURIComponent(s.set)}&amp;name=${encodeURIComponent(f.name)}">Download</a>${f.newest ? ''
        : `<button class="btn btn-danger btn-sm" data-bk-del="${esc(s.set)}" data-bk-name="${esc(f.name)}" data-bk-size="${f.size}">Delete</button>`}</span></li>`;
  const list = (d.files || []).map(s => `<h3>${esc(s.label)} copies <span class="muted bk-tot">${s.files.length} · ${bkSize(s.size)}</span></h3>
    ${s.files.length ? `<ul class="bk-list">${s.files.map(f => file(s, f)).join('')}</ul>`
      : '<p class="muted">No backups yet. The first is made within an hour of starting the app.</p>'}`).join('');
  card.innerHTML = `<h2>Backups</h2>
    <div class="bk-now"><span>Automatic: every ${esc(every)} · next <b>${esc(next)}</b></span>
      <button class="btn" data-bk-now="1">Back up now</button></div>
    ${bkNotice ? `<div class="notice">${esc(bkNotice)}</div>` : ''}
    ${low}${warn}
    <p class="muted">Every ${esc(every)} the app copies both its databases, compressed, and keeps ${esc(d.keep)} of each; older ones are deleted by themselves. Back up now makes a copy at any time, for example before a big change; it counts as one of them, and the next automatic copy comes ${esc(every)} after it. Every copy is checked. A copy needs free space on the SD card, so a full card never fills further. Your Steam sign-ins and keys are never in a backup.</p>
    ${sets || diskLine ? `<ul class="bk-list">${sets}${diskLine}</ul>` : ''}
    <p class="muted">To restore one on the Pi: <span class="mono">sudo systemctl stop cs2tracker</span>, unpack the copy over the database it came from with <span class="mono">sudo sh -c 'gunzip -c COPY &gt; DATABASE'</span> (Portfolio: <span class="mono">data/portfolio/portfolio.db</span>; Market data: <span class="mono">cs2tracker.db</span>, both under <span class="mono">/opt/cs2tracker</span>; a copy ending <span class="mono">.sqlite3</span> is copied over as it is), delete any <span class="mono">-wal</span> / <span class="mono">-shm</span> file beside it, then <span class="mono">sudo systemctl start cs2tracker</span>.</p>
    <p class="muted">Download saves a copy on this device; Delete removes it from the Pi for good. The newest copy of each database always stays.</p>
    ${list}`;
}

document.addEventListener('click', async e => {
  const t = e.target.closest('[data-bk-del]');
  if (!t) return;
  const name = t.dataset.bkName;
  if (!confirm(`Delete ${name} (${bkSize(+t.dataset.bkSize)}) from the Pi? This can't be undone.`)) return;
  t.disabled = true;
  try {
    const r = (await api('/api/backups/delete', {body: {set: t.dataset.bkDel, name}})).data;
    bkNotice = `Deleted ${name}: ${bkSize(r.freed)} freed.`;
  } catch (err) { bkNotice = err.message; }
  renderBackupsCard();
});

document.addEventListener('click', async e => {
  const t = e.target.closest('[data-bk-now]');
  if (!t) return;
  t.disabled = true;
  t.textContent = 'Backing up…';
  try {
    const r = (await api('/api/backups/now', {body: {}})).data;
    bkNotice = (r.databases || [{label: 'Portfolio', name: r.name, ok: r.ok}])
      .map(x => `${x.label}: ${x.ok ? 'backed up (' + x.name + ')' : 'FAILED (' + (x.check || 'unknown') + ')'}`).join(' · ');
  } catch (err) { bkNotice = err.message; }
  renderBackupsCard();
});

window.renderBackupsCard = renderBackupsCard;
