// Pure view-model functions: no DOM, no fetch. Checked by tools/check_model.js
// (run from pytest), and used by the page.
'use strict';

// "Sign-in expires in N days" and the pill class for an account.
function expiryLabel(acc) {
  if (!acc) return {text: '', cls: ''};
  switch (acc.expiry_state) {
    case 'needs_signin': return {text: 'Needs a new QR sign-in', cls: 'pill-bad'};
    case 'expired': return {text: 'Sign-in expired', cls: 'pill-bad'};
    case 'unknown': return {text: 'Expiry unknown', cls: ''};
  }
  const d = acc.days_left;
  const text = d === 0 ? 'Sign-in expires today'
    : `Sign-in expires in ${d} day${d === 1 ? '' : 's'}`;
  const cls = acc.expiry_state === 'soon' ? 'pill-bad' : acc.expiry_state === 'warn' ? 'pill-warn' : 'pill-ok';
  return {text, cls};
}

// Totals for the Portfolio header from /api/holdings rows.
function holdingsSummary(rows) {
  const out = {holdings: 0, items: 0, accounts: 0, drafts: 0};
  const accts = new Set();
  for (const h of rows || []) {
    out.holdings += 1;
    out.items += h.quantity || 0;
    if (h.status === 'draft') out.drafts += 1;
    accts.add(h.steamid);
  }
  out.accounts = accts.size;
  return out;
}

// ETA in words: the same rules as core/eta.py's text().
function etaText(secs) {
  if (secs === null || secs === undefined) return 'unknown';
  if (secs <= 0) return 'done';
  if (secs < 60) return 'under a minute';
  if (secs < 3600) return `about ${Math.round(secs / 60)} min`;
  if (secs < 48 * 3600) return `about ${Math.round(secs / 3600)} h`;
  return `about ${Math.round(secs / 86400)} days`;
}

// One Fetch status row -> the strings the panel shows.
function fetchRowView(r, now) {
  const h = r.hour || {}, d = r.day || {};
  const lat = r.latency_ms_avg == null ? '—'
    : `${r.latency_ms_avg} ms` + (r.latency_ms_max ? ` (slowest ${r.latency_ms_max} ms)` : '');
  let waiting = 'no';
  if (r.waiting) waiting = `until ${r.waiting.clock}` + (r.waiting.why ? ` — ${r.waiting.why}` : '');
  return {
    requests: `${h.sent || 0} this hour · ${d.sent || 0} in 24 h (${d.ok || 0} ok · ${d.refused || 0} refused · ${d.other || 0} other)`,
    refused: d.refused ? `${d.refused} in 24 h` : 'none',
    waiting,
    budget: r.budget ? r.budget.text : 'no limit',
    eta: r.eta ? `${r.eta.remaining} left · ${r.eta.text}` : '—',
    latency: lat,
    error: r.last_error ? `${r.last_error.title}${r.last_error.resolved ? ' (since recovered)' : ''}` : 'none',
    fix: r.last_error && !r.last_error.resolved ? r.last_error.fix : '',
    idle: !(d.sent || r.waiting || r.last_error || r.eta),
  };
}

// Merged app (spec Q18/Q24): inside the tracker, money is SHOWN in the tracker's
// display currency at today's rate (the tracker's pfDisplayFx); what is stored
// stays as it is. Alone, or with no rate for `cur`, nothing changes.
function displayFx(cur) {
  try {
    const P = window.parent;
    if (!P || P === window || typeof P.pfDisplayFx !== 'function') return null;
    const x = P.pfDisplayFx();
    if (!x || !x.cur || !x.rates || x.cur === cur) return null;
    const a = x.rates[cur], b = x.rates[x.cur];
    return a && b ? {k: b / a, cur: x.cur, sym: x.sym} : null;
  } catch (e) { return null; }
}

// Money: '£12.34', '$5.00', '12.34 PLN' (dp: decimals, 2 unless said).
function money(v, cur, dp) {
  if (v === null || v === undefined || isNaN(v)) return '—';
  const d = displayFx(cur || 'GBP');
  if (d) { v = Number(v) * d.k; cur = d.cur; }
  const sign = (d && d.sym) || {GBP: '£', USD: '$', EUR: '€'}[cur || 'GBP'];
  const k = dp == null ? 2 : dp;
  const n = Number(v).toLocaleString('en-GB', {minimumFractionDigits: k, maximumFractionDigits: k});
  return sign ? sign + n : `${n} ${cur}`;
}

// ── Phase U (2026-10-12): one way to write money, a % and a day ─────────
// A sign on every change (+, or a real minus), a % to one decimal, and a day
// as "Sat 10 Oct" (dayShort) or "Sat 10 Oct 2026" (dayLong). Days are the
// app's UTC days ("2026-10-10"), so a day never shifts with the time zone.
const MINUS = '\u2212';
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const DOWS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const DAY_MS = 86400000;
const dayMs = d => Date.UTC(+d.slice(0, 4), +d.slice(5, 7) - 1, +d.slice(8, 10));
function dayShort(day) { const t = new Date(dayMs(day)); return `${DOWS[t.getUTCDay()]} ${t.getUTCDate()} ${MONTHS[t.getUTCMonth()]}`; }
function dayLong(day) { return `${dayShort(day)} ${day.slice(0, 4)}`; }
// a timestamp's UTC day, "10 Oct 2026" (purchase dates, as before)
function tsDay(at) { const d = new Date(at * 1000); return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`; }
// +£1.20, −£1.20, £0.00 (a change that rounds to nothing has no sign)
function signedMoney(v, cur) {
  if (v == null || isNaN(v)) return '—';
  const r = Math.round(v * 100) / 100;
  return (r > 0 ? '+' : r < 0 ? MINUS : '') + money(Math.abs(r), cur);
}
// +1.2%, −1.2%, 0.0%
function pctText(v) {
  if (v == null || isNaN(v)) return '—';
  const r = Math.round(v * 10) / 10;
  return (r > 0 ? '+' : r < 0 ? MINUS : '') + Math.abs(r).toFixed(1) + '%';
}
const arrowOf = v => (Math.round(v * 100) > 0 ? '▲' : Math.round(v * 100) < 0 ? '▼' : '■');
const toneOf = v => (v == null || isNaN(v) ? '' : Math.round(v * 100) > 0 ? 'pos' : Math.round(v * 100) < 0 ? 'neg' : '');
// a price each: pence, or a tenth of a penny where pence would hide it (£0.024)
function eachMoney(v, cur) {
  if (v == null || isNaN(v)) return '—';
  return money(v, cur, Math.abs(v) < 1 && Math.abs(Math.round(v * 100) - v * 100) > 0.05 ? 3 : 2);
}

// Valued N of M and the total, from /api/holdings rows (each with .value per unit).
function valuation(rows) {
  let valued = 0, total = 0, cur = null;
  for (const h of rows || []) {
    if (!h.value) continue;
    valued += 1;
    total += h.value.price * (h.quantity || 0);
    cur = cur || h.value.currency;
  }
  return {valued, of: (rows || []).length, total: Math.round(total * 100) / 100, currency: cur || 'GBP'};
}

// The progress bar's percentage for the older-history read.
function progressPct(h) {
  if (!h) return 0;
  if (h.complete) return 100;
  if (!h.pages_total) return 0;
  return Math.max(0, Math.min(99, Math.floor(100 * h.pages_read / (h.pages_total + 1))));
}

// The progress card's ETA phrase: 'about 2 h left', 'done', or
// 'ETA after the first page' while there is no duration yet.
function historyEtaLine(h) {
  if (h.complete) return 'done';
  const e = h.eta || {};
  return e.seconds == null ? `ETA ${e.text || 'unknown'}` : `${e.text} left`;
}

// Token redemptions grouped by item name: copies, tokens (net of refunds),
// cost, how many of those copies are still here, sorted by 'date' | 'cost' | 'name'.
function tokenGroups(items, sort) {
  const by = new Map();
  for (const it of items || []) {
    const name = it.item_description || '?';
    let g = by.get(name);
    if (!g) { g = {name, copies: 0, refunded: 0, tokens: 0, cost: 0, owned: 0, latest: 0, icon: it.icon, value: it.value, rows: []}; by.set(name, g); }
    g.copies += 1;
    if (it.refunded_tokens && it.refunded_tokens >= Math.abs(it.tokens)) g.refunded += 1;
    g.tokens += Math.abs(it.tokens) - (it.refunded_tokens || 0);
    g.cost = Math.round((g.cost + (it.cost_gbp || 0)) * 100) / 100;
    if (it.owned) g.owned += 1;
    g.latest = Math.max(g.latest, it.transaction_date || 0);
    g.rows.push(it);
  }
  const out = [...by.values()];
  const cmp = {date: (a, b) => b.latest - a.latest, cost: (a, b) => b.cost - a.cost || a.name.localeCompare(b.name),
               name: (a, b) => a.name.localeCompare(b.name)}[sort || 'date'];
  return out.sort(cmp);
}

// The Changes area's tabs (the platform redesign, step 4, 20 Oct 2026):
// your history only. Nothing waits there for an answer, so no tab counts.
function changesTabs() {
  return [{key: 'timeline', label: 'Timeline'}, {key: 'graphs', label: 'Graphs'}];
}

// ── Slice 10: the Portfolio top panel, "Where your money is" ─────────────
// Ported from Track2's UNCOMMITTED slice A on top of 977c688
// (web/js/11-portfolio-insights.js pfReturnTone / pfPanelModel; see
// VENDORED.md). Track2 got its categories from the workbook's sheets and its
// returns list from the holdings table, which could be valued by different
// marketplaces. Here both come from the SAME /api/portfolio rows, and a row
// counts as priced only when the panel's own marketplace priced it.

// A category from the item's name and Steam type (Track2 used sheet names).
function categoryOf(h) {
  const name = (h && h.market_hash_name) || '', type = ((h && h.type) || '').toLowerCase();
  if (name.startsWith('★') || /knife|gloves/.test(type)) return 'Knives & Gloves';
  if (name.startsWith('Sticker |') || /sticker/.test(type)) return 'Stickers';
  if (/container|case$|capsule|package|terminal/i.test(type + ' ' + name)) return 'Cases & Capsules';
  if (/agent/.test(type)) return 'Agents';
  if (/rifle|pistol|smg|shotgun|machinegun|sniper/.test(type)) return 'Skins';
  // Phase U: a workbook item has no Steam type; a weapon skin's name still has "|"
  if (!type && name.includes('|') && !/^(Souvenir )?(Charm|Patch|Music Kit|Graffiti|Sealed Graffiti) \|/.test(name)) return 'Skins';
  return 'Other';
}

// v1.2 (Q2): the search box. A search term's words, folded: lower case, no
// accents ("Café" = "cafe"), punctuation ("Field-Tested") split into words.
function pfSearchKey(text) {
  return String(text == null ? '' : text).normalize('NFD').replace(/[̀-ͯ]/g, '')
    .toLowerCase().split(/[^a-z0-9★]+/).filter(Boolean);
}

// Everything a row can be found by: its name (so the skin after "|"), its wear,
// its Steam type and its category. Holdings, Unboxings rows (output, inputs,
// parts) and Changes items all carry some of these.
const PF_SEARCH_FIELDS = ['market_hash_name', 'name', 'item', 'item_description', 'exterior', 'type', 'skin_type', 'tournament', 'description'];
function pfSearchText(r) {
  if (!r || typeof r !== 'object') return '';
  const bits = PF_SEARCH_FIELDS.map(k => r[k]).filter(v => typeof v === 'string');
  for (const k of ['output', 'inputs', 'parts', 'missing']) {
    for (const o of [].concat(r[k] || [])) if (o && typeof o.name === 'string') bits.push(o.name);
  }
  for (const b of [].concat(r.bought || [])) if (b && typeof b.title === 'string') bits.push(b.title);   // v1.2 step 6
  for (const o of [].concat(r.came_from || [])) if (o && typeof o.label === 'string') bits.push(o.label);   // v1.3.0
  for (const p of [].concat(r.patterns || [])) if (Number.isFinite(p)) bits.push(String(p));   // Phase 7: a copy's pattern
  const nm = r.market_hash_name || r.name || r.item;
  if (nm || r.type) bits.push(categoryOf({market_hash_name: nm, type: r.type}));
  return pfSearchKey(bits.join(' ')).join(' ');
}

// v1.2 step 6: where and when a holding's copies were bought on a marketplace
// (imported from your own trades): one tag per marketplace and day, in UTC.
function pfBoughtTags(h) {
  return [].concat((h && h.bought) || []).map(b => ({source: b.source, text: `${b.title} · ${tsDay(b.at)}`}));
}

// v1.3.0: a holding's confirmed origins ("Where did this come from?"), one tag each.
function pfOriginTags(h) {
  return [].concat((h && h.came_from) || []).map(o => ({kind: o.kind, text: o.n > 1 ? `${o.label} ×${o.n}` : o.label}));
}

// v1.3.0 (owner): the phone book used below 600 px. A name's letter: accents
// folded, leading signs (★, quotes) skipped; no letter -> '#'.
function pbLetter(name) {
  const c = String(name == null ? '' : name).normalize('NFD').replace(/[̀-ͯ]/g, '')
    .replace(/^[^A-Za-z0-9]+/, '').charAt(0).toUpperCase();
  return /[A-Z]/.test(c) ? c : '#';
}
// rows -> [{letter, rows}], alphabetical by name (case and accents ignored),
// '#' last. Pure: nothing is dropped, every row lands under one letter.
function phoneBook(rows, nameOf) {
  const nm = nameOf || (r => r && (r.name || r.market_hash_name || r.item));
  const key = r => String(nm(r) || '').normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/^[^A-Za-z0-9]+/, '').toLowerCase();
  const out = new Map();
  for (const r of [...(rows || [])].sort((a, b) => key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0)) {
    const l = pbLetter(nm(r));
    if (!out.has(l)) out.set(l, []);
    out.get(l).push(r);
  }
  return [...out.keys()].sort((a, b) => (a === '#') - (b === '#') || (a < b ? -1 : a > b ? 1 : 0))
    .map(letter => ({letter, rows: out.get(letter)}));
}

// v1.2 step 7: CSFloat's sale fee as you type a price (marketplaces/fees.py:
// the percentage of the price in cents, rounded up to the cent). null: no price.
function csfloatFee(price, pct) {
  const p = Number(price);
  if (price === '' || price == null || !isFinite(p) || p <= 0) return null;
  const cents = Math.round(p * 100);
  const fee = Math.ceil(cents * pct / 100 - 1e-9);
  return {fee: fee / 100, net: (cents - fee) / 100};
}

// rows filtered by category (cat: a category, or 'all' / null) AND by the
// search term (q): every typed word must start a word in the row's text.
// Pure; the caller says how many the search hid (nothing is dropped unseen).
function pfFilterRows(rows, o) {
  const cat = o && o.cat && o.cat !== 'all' ? o.cat : null;
  const words = pfSearchKey(o && o.q);
  return (rows || []).filter(r => {
    if (cat && categoryOf(r) !== cat) return false;
    if (!words.length) return true;
    const hay = ' ' + pfSearchText(r);
    return words.every(w => hay.includes(' ' + w));
  });
}

// Track2 slice A, verbatim: a diverging scale for a category's return.
function pfReturnTone(pct) {
  if (pct == null || isNaN(pct)) return 'none';
  const a = Math.abs(pct);
  if (a < 2) return 'flat';
  return (pct > 0 ? 'up' : 'down') + (a >= 40 ? 3 : (a >= 10 ? 2 : 1));
}

// Track2's guard: a % return off something that cost under £1 is not one you can act on.
const PF_MOVED_MIN_VALUE = 1.0;

// rows: /api/portfolio holdings; market: the source valuing the panel;
// selectedCat: a category, or null / 'all'. Pure: touches only its arguments.
function pfPanelModel(rows, market, selectedCat) {
  const r2 = v => Math.round(v * 100) / 100;
  const scope = selectedCat && selectedCat !== 'all' ? selectedCat : null;
  // Best price values each holding at its own best marketplace: any valued row counts. 19 Nov 2026: so does an
  // item your primary has no price for, valued at another marketplace's price (value.fallback, labelled).
  const priced = h => !!(h.value && (market === 'best' || h.value.source === market || h.value.fallback) && h.value_total != null);
  const byCat = new Map();
  for (const h of rows || []) {
    const cat = categoryOf(h);
    let c = byCat.get(cat);
    if (!c) { c = {category: cat, count: 0, value: 0, invested: 0, priced: 0, invested_priced: 0, pl: 0}; byCat.set(cat, c); }
    c.count += h.quantity || 0;
    if (h.invested != null) c.invested += h.invested;
    if (!priced(h)) continue;
    c.priced += 1;
    c.value += h.value_total;
    if (h.pl != null && h.invested != null) { c.invested_priced += h.invested; c.pl += h.pl; }
  }
  const list = [...byCat.values()].map(c => Object.assign(c, {
    value: r2(c.value), invested: r2(c.invested), invested_priced: r2(c.invested_priced), pl: r2(c.pl),
    pct: c.invested_priced > 0 ? r2(c.pl / c.invested_priced * 100) : null}));
  const value = list.reduce((a, c) => a + c.value, 0);
  const invested = list.reduce((a, c) => a + c.invested_priced, 0);
  const pl = list.reduce((a, c) => a + c.pl, 0);
  const count = list.reduce((a, c) => a + c.count, 0);
  const ranked = list.filter(c => c.priced > 0 && c.pct != null);
  const best = ranked.length ? ranked.reduce((b, c) => (c.pct > b.pct ? c : b)).category : null;
  const chips = list.slice()
    .sort((a, b) => b.value - a.value || b.invested - a.invested || a.category.localeCompare(b.category))
    .map(c => ({
      category: c.category, count: c.count, value: c.value, invested: c.invested, priced: c.priced,
      pl: c.invested_priced > 0 ? c.pl : null, pct: c.pct,
      share: value > 0 ? r2(c.value / value * 100) : 0,
      tone: c.priced > 0 ? pfReturnTone(c.pct) : 'none',
      best: c.category === best, selected: c.category === scope,
    }));
  const segments = chips.filter(c => c.value > 0);
  const inScope = (rows || []).filter(h => !scope || categoryOf(h) === scope);
  const withReturn = inScope.filter(h => priced(h) && h.pl != null && h.pct != null);
  const pool = withReturn.filter(h => (h.invested || 0) >= PF_MOVED_MIN_VALUE);
  // Slice 9b: a 0% return is listed (last in Best), never dropped.
  const top = pool.filter(h => h.pct >= 0).sort((a, b) => b.pct - a.pct);
  const worst = pool.filter(h => h.pct < 0).sort((a, b) => a.pct - b.pct);
  const skipped = withReturn.filter(h => h.pct > 0).length - pool.filter(h => h.pct > 0).length;
  // Slice 9b (owner): what Best leaves out for costing under £1 is its own tab,
  // with its returns; a £0 cost has a P/L but no %, so it is listed last.
  const under = inScope.filter(h => priced(h) && h.pl != null && h.invested != null && h.invested < PF_MOVED_MIN_VALUE)
    .sort((a, b) => (b.pct == null ? -Infinity : b.pct) - (a.pct == null ? -Infinity : a.pct) || b.pl - a.pl);
  return {
    market, empty: !chips.length, best,
    total: {value: r2(value), invested: r2(invested), pl: r2(pl), pct: invested > 0 ? r2(pl / invested * 100) : null, count},
    segments, chips,
    roi: {scope, top, worst, skipped, under},
  };
}

// One holdings-table row's money cells, all PER COPY except P/L (the row's
// total, labelled so). `cur` is the currency the view is valued in.
function pfHoldingCells(h, cur) {
  const signed = v => v == null || isNaN(v) ? '—' : (v < 0 ? '-' : (v > 0 ? '+' : '')) + money(Math.abs(v), cur);
  return {
    valueEach: h && h.value ? money(h.value.price, h.value.currency || cur) : null,
    afterFeesEach: h && h.net_each != null ? money(h.net_each, cur) : '—',
    plTotal: h ? signed(h.pl) : '—',
    // Slice 12: a value converted from the marketplace's own currency keeps
    // that figure beside it ("$16.12"); null when nothing was converted.
    original: h && h.value && h.value.original_price != null ? money(h.value.original_price, h.value.original_currency) : null,
  };
}

// The line under the hero when the view was converted (slice 12): the rate,
// its date and where it came from; "old (flagged)" for a stale rate.
function pfFxLine(hero) {
  const f = hero && hero.fx;
  if (!f) return null;
  return `${hero.source_label} quotes in ${f.base}: converted at ${f.label}, from Frankfurter.`
    + (f.stale ? ' That rate is old (flagged).' : '');
}

// The marketplace valuing the Portfolio (hero, panel, Best returns AND the
// table): a saved choice while it is still offered, else the first source.
// v1.2 (Q3): only sources that have prices are offered (has_prices; older
// replies without it count as having them). With none priced, the first.
function pfSourceChoice(sources, saved) {
  const ids = pfSwitchSources(sources).map(s => s.id);
  if (ids.includes(saved)) return saved;
  return ids[0] || ((sources || [])[0] || {}).id || 'skinport';
}

// v1.2 (Q3): the marketplaces the Portfolio's switch offers: those with prices.
function pfSwitchSources(sources) {
  return (sources || []).filter(s => s.has_prices !== false);
}

// "5 min ago", for when a source's prices were read.
function agoText(secs) {
  if (secs == null || isNaN(secs)) return '';
  if (secs < 60) return 'just now';
  if (secs < 3600) return `${Math.floor(secs / 60)} min ago`;
  if (secs < 86400) return `${Math.floor(secs / 3600)} h ago`;
  const d = Math.floor(secs / 86400);
  return `${d} day${d === 1 ? '' : 's'} ago`;
}

// v1.2 (Q3): the status strip under the hero: every source (Steam included)
// with its state in a word or two, a detail, the plain fix and, where the page
// can do it, an action (go to Settings, or fetch now).
const PF_STATE = {ok: ['prices', 'ok'], no_key: ['no key', 'warn'], waiting: [null, 'warn'], off: ['off', 'bad'],
  never_fetched: ['not read yet', 'none'], not_set_up: ['not set up yet', 'none']};
function pfSourceStrip(strip, current, now) {
  return (strip || []).map(s => {
    const [label, cls] = PF_STATE[s.state] || [s.state, 'none'];
    const bits = [];
    if (s.state === 'ok' && s.last_at) bits.push('read ' + agoText(now - s.last_at));
    if (s.state === 'waiting' && s.waiting) bits.push(s.waiting.why);
    if (s.problem) bits.push('last try: ' + s.problem.title);
    return {
      id: s.id, title: s.title, state: s.state, current: s.id === current,
      label: s.state === 'waiting' ? (s.waiting && s.waiting.clock ? `waiting until ${s.waiting.clock}` : 'waiting') : label,
      cls: s.problem && cls === 'ok' ? 'warn' : cls,
      detail: bits.join(' · '),
      fix: s.fix || (s.problem ? s.problem.fix : null),
      // Steam (v1.2) is read by itself, never by a button; after refusals it
      // turned itself off and can be turned back on.
      action: s.state === 'no_key' ? {goto: 'settings', text: 'Settings'}
        : s.state === 'off' && s.off ? {resume: s.id, text: 'Turn back on'}
        : s.state === 'never_fetched' && s.id !== 'steam' ? {fetch: s.id, text: 'Fetch now'} : null,
    };
  });
}

// v1.2 step 4 (Q4): the item window's price on every marketplace, from
// /api/holding/prices. Priced sources first, the best after fees on top and
// marked; sources with no price listed apart, each with why.
function pfPriceTable(d, now) {
  const rows = (d && d.sources) || [];
  const priced = rows.filter(r => r.price != null).map(r => ({
    source: r.source, title: r.title, best: !!r.best && !r.wallet_only, undocumented: r.documented === false,
    walletOnly: !!r.wallet_only,
    price: money(r.price, r.currency),
    sub: r.original_price != null && r.fx ? `${money(r.original_price, r.original_currency)} at ${r.fx.label}` : null,
    net: money(r.net_each, r.currency),
    pl: r.pl == null ? '—' : (r.pl > 0 ? '+' : r.pl < 0 ? '−' : '') + money(Math.abs(r.pl), r.currency),
    plCls: r.pl == null ? '' : r.pl > 0 ? 'pos' : r.pl < 0 ? 'neg' : '',
    when: [r.basis, r.read_at ? 'read ' + agoText(now - r.read_at) : null, pfListingText(r.listing, r.currency, r.kind === 'ask' || r.capped)].filter(Boolean).join(' · '),
    note: r.note || null, flagged: (r.flags || []).length, netEach: r.net_each,
  }));
  priced.sort((a, b) => (b.best - a.best) || ((b.netEach == null ? -Infinity : b.netEach) - (a.netEach == null ? -Infinity : a.netEach)));
  const missing = rows.filter(r => r.price == null).map(r => ({source: r.source, title: r.title, why: r.missing}));
  return {priced, missing};
}

// 24 Oct 2026 (asking price step 4): the marketplace's cheapest listing
// beside its worth, or why it has none; only the count when the price
// already is that listing.
function pfListingText(l, cur, isListing) {
  if (!l) return null;
  if (l.why === 'none listed') return isListing ? null : 'none listed now';   // the basis says so already
  if (l.price == null) return null;
  const n = l.listed ? `${l.listed.toLocaleString('en-GB')} listed` : '';
  if (isListing) return n || null;
  return `cheapest listing ${money(l.price, cur)}${n ? ` (${n})` : ''}${l.why === 'out of date' ? ', out of date' : ''}`;
}

// The footnote under Best / Worst returns: "after X's fees" only when X's fee
// is known (Waxpeer's is per account; without it there are no returns).
function pfReturnsNote(hero) {
  const label = (hero && hero.source_label) || 'this marketplace';
  if (!hero || hero.net_total == null) {
    return `${label}’s fee isn’t known (check your ${label} key in Settings to read your account’s fee), so there is no after-fees value and no returns to list.`;
  }
  return hero.fee_basis === 'account' ? `After your ${label} account’s fee, the same prices as the panel.`
    : `After ${label}’s fees, the same prices as the panel.`;
}

// The header of the collapsed "Older sales" list (Changes, History).
function olderSalesHead(o) {
  if (!o || !o.count) return null;
  const paid = (o.totals || []).map(t => money(t.amount, t.currency)).join(' + ');
  return `Older sales (${o.count})${paid ? ` · ${paid} paid out` : ''}`;
}

// v1.1: every Unboxings tab's six ribbons (spent, opened, average, value
// now, P/L after fees, ROI). Unknown costs and items no longer held are
// counted in words; the marketplace that priced the values is named.
function unboxRibbons(v) {
  const r = v.ribbons, cur = v.currency || 'GBP', mk = v.source_label;
  const n = (k, one, many) => `${k} ${k === 1 ? one : many}`;
  const signed = x => x == null ? '—' : (x < 0 ? '-' : x > 0 ? '+' : '') + money(Math.abs(x), cur);
  const tone = x => x > 0 ? 'pos' : x < 0 ? 'neg' : '';
  const sub = parts => parts.filter(Boolean).join(' · ');
  const opened = {tradeups: 'Trade-ups', tokens: 'Redeemed', copies: 'Copies'}[v.tab] || 'Opened';
  return [
    {key: 'spent', title: 'Total spent', value: money(r.spent.amount || 0, cur), cls: '',
      // v1.1.1 (owner): known parts are included, and the label says so.
      sub: (v.parts_unknown || r.spent.unknown) ? 'known costs only; ' + sub([
        v.parts_unknown ? n(v.parts_unknown, 'part', 'parts') + ' unknown' : '',
        r.spent.unknown ? n(r.spent.unknown, v.parts_unknown ? 'opening cost' : 'cost', v.parts_unknown ? 'opening costs' : 'costs') + ' unknown' : '']) : ''},
    {key: 'opened', title: opened, value: String(r.opened.count), cls: '', sub: ''},
    {key: 'average', title: 'Average cost each', value: r.average.amount == null ? '—' : money(r.average.amount, cur), cls: '',
      sub: r.average.of ? (r.average.of === r.opened.count && !r.spent.unknown ? '' : `of ${r.average.of} with a known cost`) : 'no known costs yet'},
    {key: 'value', title: `Value now · ${mk}`, value: money(r.value.value_total || 0, cur), cls: '',
      sub: sub([r.value.net_total != null ? money(r.value.net_total, cur) + ' after fees' : '', r.value.items ? n(r.value.items, 'item', 'items') : '',
        r.value.not_held ? r.value.not_held + ' no longer held' : '', r.value.no_price ? n(r.value.no_price, 'item', 'items') + ' with no price' : ''])},
    {key: 'pl', title: `P/L after ${mk}’s fees`, value: signed(r.pl.amount), cls: tone(r.pl.amount),
      sub: sub([r.pl.items ? 'on ' + n(r.pl.items, 'item', 'items') : '', r.pl.cost_unknown ? n(r.pl.cost_unknown, 'cost', 'costs') + ' unknown' : '',
        r.pl.no_value ? n(r.pl.no_value, 'item', 'items') + ' with no value after fees' : ''])},
    {key: 'roi', title: 'ROI', value: r.roi.pct == null ? '—' : (r.roi.pct > 0 ? '+' : '') + r.roi.pct.toFixed(1) + '%', cls: tone(r.roi.pct),
      sub: r.roi.pct == null ? 'needs a cost and a value after fees' : `on ${money(r.roi.cost, cur)} of costs`},
  ];
}

// v1.1.1 (owner): proposals withdrawn because the holding went or changed
// are kept and listed under this heading (null when there are none).
function withdrawnHead(list) {
  return list && list.length ? `Withdrawn (${list.length}): these no longer apply to what you hold` : null;
}

// ── Slice 12b: price-history charts (hand-written SVG, no library) ──────

// Phase U: the x labels to draw, from the evenly picked indexes: a label closer
// than `gap` px to the one before it is dropped (the last one always stays),
// since days are placed by date and can bunch up on a narrow chart.
// 18 Nov 2026: widthOf(i) (a label's width in px) also keeps the drawn labels
// TICK_CLEAR px apart: the first starts at its day, the last ends at it, the
// rest are centred, so "10 Nov" 67 px before "18 Nov" sat on it.
const TICK_CLEAR = 8;
function spacedTicks(idx, xOf, gap, widthOf) {
  if (!gap || idx.length < 2) return idx;
  const w = i => (widthOf ? widthOf(i) : 0);
  const right = (i, first) => xOf(i) + (first ? w(i) : w(i) / 2);
  const apart = (a, aFirst, b, bLeft) => xOf(b) - xOf(a) >= gap && bLeft - right(a, aFirst) >= (widthOf ? TICK_CLEAR : 0);
  const last = idx[idx.length - 1], out = [];
  for (const i of idx.slice(0, -1))
    if (!out.length || apart(out[out.length - 1], out.length === 1, i, xOf(i) - w(i) / 2)) out.push(i);
  while (out.length && !apart(out[out.length - 1], out.length === 1, last, xOf(last) - w(last))) out.pop();
  return [...out, last];
}

// Round tick values covering [lo, hi] in about n steps (1, 2, 5 x 10^k).
function niceTicks(lo, hi, n) {
  if (lo === hi) { const pad = Math.abs(lo) * 0.2 || 1; lo -= pad; hi += pad; }
  const raw = (hi - lo) / Math.max(1, n);
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const err = raw / mag;
  const step = (err >= 7.5 ? 10 : err >= 3.5 ? 5 : err >= 1.5 ? 2 : 1) * mag;
  const out = [];
  for (let v = Math.floor(lo / step) * step; v <= Math.ceil(hi / step) * step + step / 2; v += step) out.push(Number(v.toFixed(10)));
  return out;
}

// a date label's width on the 13 px axis (.ch-axis), a little over: about 7.5 px a character
const tickWidth = s => String(s).length * 8;

const dayLabel = (d, year) => { const t = new Date(dayMs(d)); return `${t.getUTCDate()} ${MONTHS[t.getUTCMonth()]}${year ? ' ' + t.getUTCFullYear() : ''}`; };

// One line series by day -> screen geometry: x by date (gaps show as gaps
// in time), y on round ticks, the line and area paths, the flagged points,
// and nearest(px) for the hover crosshair.
function chartModel(points, o) {
  const key = o.key || 'price';
  const pts = (points || []).filter(p => p && p[key] != null && !isNaN(p[key]));
  if (!pts.length) return {empty: true, pts: [], yTicks: [], xTicks: [], flagged: [], line: '', area: '', nearest: () => -1};
  const L = o.padL || 0, R = o.width - (o.padR || 0), T = o.padT || 0, B = o.height - (o.padB || 0);
  const vals = pts.map(p => p[key]);
  const ticks = niceTicks(Math.min(...vals), Math.max(...vals), o.yTickCount || 4);
  const y0 = ticks[0], y1 = ticks[ticks.length - 1];
  const t0 = dayMs(pts[0].day), t1 = dayMs(pts[pts.length - 1].day);
  const X = d => t1 === t0 ? (L + R) / 2 : L + (dayMs(d) - t0) / (t1 - t0) * (R - L);
  const Y = v => B - (v - y0) / ((y1 - y0) || 1) * (B - T);
  const out = pts.map((p, i) => ({i, x: Number(X(p.day).toFixed(2)), y: Number(Y(p[key]).toFixed(2)), p}));
  const line = out.map((q, i) => `${i ? 'L' : 'M'}${q.x.toFixed(1)},${q.y.toFixed(1)}`).join('');
  const area = `${line}L${out[out.length - 1].x.toFixed(1)},${B.toFixed(1)}L${out[0].x.toFixed(1)},${B.toFixed(1)}Z`;
  const nx = Math.min(o.xTickCount || 5, out.length);
  const spanYears = pts[0].day.slice(0, 4) !== pts[pts.length - 1].day.slice(0, 4);
  const idx = spacedTicks(nx < 2 ? [0] : [...new Set(Array.from({length: nx}, (_, k) => Math.round(k * (out.length - 1) / (nx - 1))))],
    i => out[i].x, o.xTickGap, i => tickWidth(dayLabel(pts[i].day, spanYears)));
  return {
    empty: false, pts: out, line, area, min: Math.min(...vals), max: Math.max(...vals),
    yTicks: ticks.map(v => ({v, y: Number(Y(v).toFixed(2))})),
    xTicks: idx.map(i => ({i, x: out[i].x, label: dayLabel(pts[i].day, spanYears)})),
    flagged: out.filter(q => q.p.flagged),
    nearest(px) {
      let best = 0;
      for (const q of out) if (Math.abs(q.x - px) < Math.abs(out[best].x - px)) best = q.i;
      return best;
    },
  };
}

// v1.2 step 5: several marketplaces' lines on ONE price axis (never two
// y-scales), x by date over every line's days. Colour follows the source
// (its `slot`, fixed per marketplace), never its rank; legend in line order.
// at(i) lists each line's point on day i (null when it has none that day).
function chartLines(lines, o) {
  const ls = (lines || []).map(l => ({...l, points: (l.points || []).filter(p => p && p.price != null && !isNaN(p.price))}))
    .filter(l => l.points.length);
  const empty = {empty: true, lines: [], legend: [], days: [], yTicks: [], xTicks: [], nearest: () => -1, at: () => []};
  if (!ls.length) return empty;
  const L = o.padL || 0, R = o.width - (o.padR || 0), T = o.padT || 0, B = o.height - (o.padB || 0);
  const days = [...new Set(ls.flatMap(l => l.points.map(p => p.day)))].sort();
  const vals = ls.flatMap(l => l.points.map(p => p.price));
  const ticks = niceTicks(Math.min(...vals), Math.max(...vals), o.yTickCount || 4);
  const y0 = ticks[0], y1 = ticks[ticks.length - 1];
  const t0 = dayMs(days[0]), t1 = dayMs(days[days.length - 1]);
  const X = d => t1 === t0 ? (L + R) / 2 : L + (dayMs(d) - t0) / (t1 - t0) * (R - L);
  const Y = v => B - (v - y0) / ((y1 - y0) || 1) * (B - T);
  const out = ls.map(l => {
    const pts = l.points.map(p => ({x: Number(X(p.day).toFixed(2)), y: Number(Y(p.price).toFixed(2)), p}));
    return {source: l.source, market: l.market, slot: l.slot, pts,
      path: pts.map((q, i) => `${i ? 'L' : 'M'}${q.x.toFixed(1)},${q.y.toFixed(1)}`).join('')};
  });
  const dx = days.map(d => Number(X(d).toFixed(2)));
  const nx = Math.min(o.xTickCount || 5, days.length);
  const spanYears = days[0].slice(0, 4) !== days[days.length - 1].slice(0, 4);
  const idx = spacedTicks(nx < 2 ? [0] : [...new Set(Array.from({length: nx}, (_, k) => Math.round(k * (days.length - 1) / (nx - 1))))],
    i => dx[i], o.xTickGap, i => tickWidth(dayLabel(days[i], spanYears)));
  return {
    empty: false, lines: out, days, min: Math.min(...vals), max: Math.max(...vals),
    legend: out.map(l => ({source: l.source, label: l.market, slot: l.slot})),
    yTicks: ticks.map(v => ({v, y: Number(Y(v).toFixed(2))})),
    xTicks: idx.map(i => ({i, x: dx[i], label: dayLabel(days[i], spanYears)})),
    x: i => dx[i],
    nearest(px) {
      let best = 0;
      dx.forEach((x, i) => { if (Math.abs(x - px) < Math.abs(dx[best] - px)) best = i; });
      return best;
    },
    at(i) {
      return out.map(l => { const q = l.pts.find(q => q.p.day === days[i]); return {source: l.source, market: l.market, slot: l.slot, q: q || null, p: q ? q.p : null}; });
    },
  };
}

// The hover tooltip's words for one day (a holding's price, or the portfolio's value).
function chartTip(p, cur) {
  const lines = [];
  const isValue = p.value != null && p.price == null;
  const fxLine = () => {
    if (!p.original) return;
    const at = p.fx_day === undefined ? '' : p.fx_day ? `, at the rate of ${dayLabel(p.fx_day, true)}` : ', at today’s rate (none stored for that day)';
    lines.push(`${money(p.original.price, p.original.currency)} before conversion${at}`);
  };
  if (isValue) {
    if (p.market) lines.push(`${p.market} prices · what you own today at that day’s prices`);
    lines.push(`${p.valued} of ${p.of} holdings valued` + (p.carried ? ` · ${p.carried} at an earlier day’s price` : ''));
    if (p.flagged) lines.push(`Flagged: ${p.flagged} price${p.flagged === 1 ? '' : 's'} that day may be wrong (still counted)`);
  } else {
    let basis = p.basis;
    if (basis && p.market && basis.startsWith(p.market + ' ')) basis = `${p.market} · ${basis.slice(p.market.length + 1)}`;
    if (basis) lines.push(basis + (p.count > 1 && p.min != null ? ` · low ${money(p.min, cur)}, high ${money(p.max, cur)} (${p.count} reads)` : ''));
    fxLine();
    if (p.flagged) lines.push(`Flagged: ${p.flag_reason}`);
  }
  return {title: dayLabel(p.day, true), value: money(isValue ? p.value : p.price, cur), lines};
}

// The CSV import preview's one-line summary.
function importSummary(c) {
  const n = (c.ok || 0) + (c.check || 0);
  return [n ? `${n} will be proposed${c.check ? ` (${c.check} to check)` : ''}` : 'Nothing to propose',
    c.same ? `${c.same} already ha${c.same === 1 ? 's' : 've'} that cost` : '',
    c.problem ? `${c.problem} can’t be used: see why` : ''].filter(Boolean).join(' · ');
}

// v1.4 (owner): the sparkline in each skin row. series: [[day, price]] oldest
// first (/api/history/sparklines); the last `days` days up to `until`.
// x is spread by date over the points shown, y over their min..max (top = high).
function sparkModel(series, days, until, w, h) {
  const none = {n: 0, path: '', pct: null, trend: 'none', last: null, dot: null};
  if (!series || !series.length || !until) return none;
  const from = dayMs(until) - (days - 1) * DAY_MS;
  const pts = series.filter(p => dayMs(p[0]) >= from && dayMs(p[0]) <= dayMs(until) && p[1] != null && !isNaN(p[1]));
  if (!pts.length) return none;
  const t0 = dayMs(pts[0][0]), t1 = dayMs(pts[pts.length - 1][0]);
  const lo = Math.min(...pts.map(p => p[1])), hi = Math.max(...pts.map(p => p[1]));
  const r1 = v => Math.round(v * 10) / 10;
  const xy = p => [r1(t1 > t0 ? (dayMs(p[0]) - t0) / (t1 - t0) * w : w), r1(hi > lo ? (hi - p[1]) / (hi - lo) * h : h / 2)];
  const c = pts.map(xy);
  const first = pts[0][1], last = pts[pts.length - 1][1];
  const pct = pts.length > 1 && first > 0 ? Math.round((last - first) / first * 10000) / 100 : null;
  const trend = pct == null ? 'none' : pct > 0 ? 'up' : pct < 0 ? 'down' : 'flat';
  return {n: pts.length, path: c.map((q, i) => (i ? 'L' : 'M') + q[0] + ',' + q[1]).join(' '), pct, trend, last,
    dot: c[c.length - 1]};
}

// v1.4: the holdings list's sort. Largest first for money and change, newest
// purchase first, lowest float first, names A-Z; a row without the figure goes
// last; ties by value then name. Never sorts in place.
const PF_SORTS = ['value', 'price', 'pl', 'change', 'date', 'float', 'name'];
function pfSortRows(rows, key, changeByName) {
  const k = PF_SORTS.includes(key) ? key : 'value';
  const ch = changeByName || {};
  const get = {
    value: r => r.value_total, price: r => r.value ? r.value.price : null, pl: r => r.pl,
    change: r => ch[r.market_hash_name], date: r => r.purchased ? r.purchased.at : null,
    float: r => r.float != null ? -r.float : (r.floats && r.floats.length ? -r.floats[0] : null), name: () => 0,
  }[k];
  const num = v => v == null || isNaN(v) ? null : +v;
  return rows.slice().sort((a, b) => {
    if (k === 'name') return String(a.market_hash_name).localeCompare(String(b.market_hash_name));
    const x = num(get(a)), y = num(get(b));
    if (x == null || y == null) { if (x != null) return -1; if (y != null) return 1; }
    else if (x !== y) return y - x;
    return (b.value_total || 0) - (a.value_total || 0) || String(a.market_hash_name).localeCompare(String(b.market_hash_name));
  });
}

// v1.4: the float (Wear Rating) as the inventory gave it; else the wear name,
// saying the float isn't available (nothing is fetched for it).
function pfFloatText(h) {
  const fs = (h && h.floats) || [];
  if (h && h.float != null) return {text: Number(h.float).toFixed(4), note: null};
  if (fs.length === 1) return {text: fs[0].toFixed(4), note: null};
  if (fs.length > 1) return {text: `${fs[0].toFixed(4)}–${fs[fs.length - 1].toFixed(4)}`, note: `${fs.length} copies`};
  if (h && h.exterior) return {text: h.exterior, note: 'float not available'};
  return {text: null, note: null};
}

// v1.4: everything that isn't the lead figures, grouped for "More details".
// [{title, rows: [[label, text]]}]; a group with nothing in it is left out.
function pfDetailGroups(h, o) {
  const day = tsDay;
  const v = h.value || {}, opt = o || {};
  const groups = [
    {title: 'Value', rows: [
      v.basis ? ['Price basis', v.basis] : null,
      v.original_price != null ? ['In its own currency', `${v.original_price} ${v.original_currency}${v.fx ? ' · ' + v.fx.label : ''}`] : null,
      h.fee ? ['Fee', h.fee.basis] : null,
      v.corrected ? ['Your price', 'You typed this price (Corrections)'] : null,
      h.quantity > 1 ? ['Copies', String(h.quantity)] : null,
    ]},
    {title: 'Origin & purchase', rows: [
      opt.account ? ['Account', opt.account] : null,
      ...((h.bought || []).map(b => ['Bought on', `${b.title} · ${day(b.at)}`])),
      ...((h.came_from || []).map(c => ['Where from', c.n > 1 ? `${c.label} ×${c.n}` : c.label])),
      h.tokens ? ['From Tokens', `${h.tokens.proven} of ${h.quantity} copies proven by asset ID`] : null,
      h.tokens ? ['Redeemed on this account', `${h.tokens.redeemed_here}${h.tokens.tournament ? ` (${h.tokens.tournament})` : ''}${h.tokens.cost_each != null ? `, £${h.tokens.cost_each.toFixed(4)} each at the rate you paid` : ''}`] : null,
      h.purchased ? ['Date of purchase', `${day(h.purchased.at)} (${h.purchased.how})${h.purchased.n > 1 ? ` · earliest of ${h.purchased.n} copies` : ''}`] : null,
      h.cost_state ? ['Cost', {estimate: 'estimated', blank: 'left blank'}[h.cost_state] || h.cost_state] : null,
    ]},
    {title: 'Flags & checks', rows: [
      ...((h.flags || []).map(f => [{price: 'Check price', fee: 'Check fee'}[f.kind] || 'Check cost', f.reason])),
      h.in_storage ? ['Storage Units', `${h.in_storage} in storage`] : null,
      h.marketable === false ? ['Marketable', 'no'] : null,
      h.tradable === false ? ['Tradable', 'not now'] : null,
    ]},
    {title: 'Technical', rows: [
      (h.asset_ids || []).length ? ['Asset ids', h.asset_ids.join(', ')] : null,
      (h.floats || []).length > 1 ? ['Floats', h.floats.map(f => f.toFixed(4)).join(', ')] : null,
      (h.patterns || []).length ? [h.patterns.length > 1 ? 'Patterns' : 'Pattern', h.patterns.join(', ')] : null,
      h.steamid ? ['Steam id', h.steamid] : null,
      h.status ? ['Status', h.status] : null,
      h.type ? ['Type', h.type] : null,
    ]},
  ];
  return groups.map(g => ({title: g.title, rows: g.rows.filter(Boolean)})).filter(g => g.rows.length);
}

// v1.4.1 (owner): the item window's top figures (price, after fees, cost, P/L,
// float, bought, sparkline) from the SAME /api/holding/prices reply as its
// per-marketplace table, for the marketplace shown. Before that reply (d
// null) the list's figures, marked loading. A marketplace with no price
// shows none (never the list's older one).
// Best price: /api/holding/prices names the winning marketplace in `best`.
function itemSourceRow(d, source) {
  const id = source === 'best' ? d && d.best : source;
  return (d && id && (d.sources || []).find(x => x.source === id)) || null;
}

function itemSourceTitle(d, source) {
  const r = itemSourceRow(d, source);
  if (source === 'best') return r ? `Best price (${r.title})` : 'Best price';
  return r ? r.title : source;
}

// 19 Nov 2026: the marketplace an item window opens on. An item your primary
// has no price for (value.fallback, "Not on CSFloat · DMarket price") opens on
// the marketplace that priced it, so the window's figures are its row's.
function itemOpenSource(h, heroSource) {
  return h && h.value && h.value.fallback && h.value.source ? h.value.source : heroSource;
}
// ...and says why: "Waxpeer (CSFloat has no price)" while it shows that marketplace
function itemOpenTitle(h, d, source) {
  const t = itemSourceTitle(d, source);
  const v = h && h.value;
  return v && v.fallback && v.source === source && v.primary_label ? `${t} (${v.primary_label} has no price)` : t;
}

function itemLead(listH, d, source) {
  if (!d) return {loading: true, h: listH, spark: null};
  const r = itemSourceRow(d, source) || {};
  const q = (d.holding && d.holding.quantity) != null ? d.holding.quantity : d.quantity;
  const value = r.price != null ? {price: r.price, currency: r.currency, original_price: r.original_price,
    original_currency: r.original_currency, corrected: !!r.corrected} : null;
  const h = {...listH, ...(d.holding || {}), quantity: q, value,
    net_each: r.net_each != null ? r.net_each : null, pl: r.pl != null ? r.pl : null, pct: r.pct != null ? r.pct : null,
    value_total: value ? Math.round(value.price * q * 100) / 100 : null};
  const sp = d.spark || {};
  return {loading: false, h, spark: {until: sp.until || null, series: (sp.series && sp.series[r.source || source]) || []}};
}

// ── Phase U (2026-10-12): the Portfolio's first screen ──────────────────
// The figures come from /api/portfolio's `summary` (portfolio/summary.py);
// these only pick, slice and word them.

// The chart's ranges. A range keeps at least two days, so a line is drawn.
const PF_RANGES = [['1w', '1W', 7], ['1m', '1M', 30], ['3m', '3M', 90], ['1y', '1Y', 365], ['all', 'All', null]];
function pfRangePoints(points, range) {
  const pts = (points || []).filter(p => p && p.value != null);
  const r = PF_RANGES.find(x => x[0] === range);
  if (!r || r[2] == null || pts.length < 3) return pts;
  const from = dayMs(pts[pts.length - 1].day) - r[2] * DAY_MS;
  const got = pts.filter(p => dayMs(p.day) >= from);
  return got.length >= 2 ? got : pts.slice(-2);
}
// The change over the points shown: {amount, pct, from}.
function pfRangeChange(pts) {
  if (!pts || pts.length < 2) return null;
  const a = pts[0].value, b = pts[pts.length - 1].value;
  return {amount: Math.round((b - a) * 100) / 100, pct: a ? (b - a) / a * 100 : null, from: pts[0].day};
}
// The chart's read-out for one day: the value, the day, the change since the range starts.
function pfLineTip(p, first, cur) {
  const d = Math.round((p.value - first.value) * 100) / 100;
  return {title: dayLong(p.day), value: money(p.value, cur),
    lines: p.day === first.day ? ['the start of this range'] : [`${arrowOf(d)} ${signedMoney(d, cur)} since ${dayShort(first.day)}`]};
}

// "Where your money is": each category's worth after fees and its share,
// largest first; a category with nothing priced is left out.
function pfAlloc(rows) {
  const by = new Map();
  for (const h of rows || []) {
    if (h.net_total == null) continue;
    const c = categoryOf(h);
    const g = by.get(c) || {category: c, value: 0, count: 0};
    g.value += h.net_total; g.count += 1;
    by.set(c, g);
  }
  const total = [...by.values()].reduce((a, g) => a + g.value, 0);
  return [...by.values()].filter(g => g.value > 0)
    .map(g => ({...g, value: Math.round(g.value * 100) / 100, share: total > 0 ? g.value / total * 100 : 0}))
    .sort((a, b) => b.value - a.value || a.category.localeCompare(b.category));
}

// The holdings list: filtered by category and search, sorted (value, profit,
// change, name; a row without the figure goes last), and, with neither a
// search nor a category, the priced holdings worth under £1 folded into one
// row. -> {rows, small: {rows, n, value}, total}
const PF_LIST_SORTS = [['value', 'Value'], ['profit', 'Profit'], ['change', 'Change since your last look'], ['name', 'Name']];
const PF_SMALL = 1.0;
function pfListRows(rows, o) {
  const opt = o || {}, cat = opt.cat && opt.cat !== 'all' ? opt.cat : null;
  const found = pfFilterRows(rows, {cat, q: opt.q});
  const key = {value: h => h.net_total, profit: h => h.pl, change: h => h.change}[opt.sort] || null;
  const sorted = found.slice().sort((a, b) => {
    if (opt.sort === 'name') return String(a.market_hash_name).localeCompare(String(b.market_hash_name));
    const k = key || (h => h.net_total), x = k(a), y = k(b);
    if (x == null || y == null) { if (x != null) return -1; if (y != null) return 1; }
    else if (x !== y) return y - x;
    return (b.net_total || 0) - (a.net_total || 0) || String(a.market_hash_name).localeCompare(String(b.market_hash_name));
  });
  const fold = !cat && !pfSearchKey(opt.q).length;
  const isSmall = h => fold && h.net_total != null && h.net_total < PF_SMALL;
  const small = sorted.filter(isSmall);
  return {rows: sorted.filter(h => !isSmall(h)), total: found.length,
    small: {rows: small, n: small.length, value: Math.round(small.reduce((a, h) => a + h.net_total, 0) * 100) / 100}};
}

// Phase V: the holdings you hid from the list (by item name, every account)
// and the rest. n counts the hidden items you hold; value is their worth.
function pfSplitHidden(rows, hidden) {
  const set = hidden instanceof Set ? hidden : new Set(hidden || []);
  const shown = [], hid = [];
  for (const h of rows || []) (set.has(h.market_hash_name) ? hid : shown).push(h);
  const held = hid.filter(h => (h.quantity || 0) > 0);
  return {shown, hidden: hid, n: new Set(held.map(h => h.market_hash_name)).size,
    value: Math.round(held.reduce((a, h) => a + (h.net_total || 0), 0) * 100) / 100};
}

// ── Bulk: items held 10 or more of (user request, 12 Oct 2026) ───────────
// One row per item name (all accounts in view), with where to sell the
// stack, its break-even and whether that many can sell.
const BULK_MIN = 10;
// The item's kind, from its name (Steam's type is empty for workbook items).
function bulkKind(name) {
  const n = String(name || '');
  if (n.startsWith('Sticker |')) return 'Stickers';
  if (n.startsWith('Charm |') || n.startsWith('Souvenir Charm |')) return 'Charms';
  if (n.startsWith('Patch |')) return 'Patches';
  if (/Graffiti/.test(n)) return 'Graffiti';
  if (/Terminal/.test(n)) return 'Terminals';
  if (/Souvenir Package/.test(n)) return 'Souvenir packages';
  if (/Capsule/.test(n)) return 'Capsules';
  if (/\bCase$/.test(n)) return 'Cases';
  if (n.startsWith('★')) return 'Knives & Gloves';
  if (n.includes('|')) return 'Skins';
  return 'Other';
}
// How long N copies take to sell: Skinport's 30-day sales and Steam's daily
// volume, as days of sales. -> {speed: fast (a day or less) | steady (up to
// 14 days) | slow | none (no sales recorded: never guessed), days}
function sellSpeed(qty, v30, steamDay) {
  const daily = (v30 || 0) / 30 + (steamDay || 0);
  if (!daily) return {speed: 'none', days: null};
  const days = qty / daily;
  return {speed: days <= 1 ? 'fast' : days <= 14 ? 'steady' : 'slow', days: Math.round(days * 10) / 10};
}
const SELL_SPEED = {fast: ['Sells fast', '●'], steady: ['Sells in days', '◐'], slow: ['Slow to sell', '○'], none: ['No sales data', '–']};
// The price each that gets back what was paid, after a fee of feePct %.
function breakEven(paidEach, feePct) {
  if (paidEach == null || feePct == null || feePct >= 100) return null;
  return paidEach / (1 - feePct / 100);
}
// rows: /api/portfolio holdings; prices: /api/prices/all (by name);
// cashout: /api/cashout's items (by name). Largest worth first.
function bulkItems(rows, prices, cashout) {
  const by = new Map();
  for (const h of rows || []) {
    const n = h.market_hash_name;
    const b = by.get(n) || {mhn: n, name: h.name || n, icon: h.icon, id: h.id, kind: bulkKind(n), qty: 0, store: 0,
      net: null, paid: 0, paidExact: 0, pl: 0, costed: 0, plKnown: false, change: null, src: null, each: null, netEach: null, top: 0, fee: null};
    b.qty += h.quantity || 0;
    b.store += h.in_storage || 0;
    if (h.net_total != null) {
      b.net = (b.net || 0) + h.net_total;
      if (h.net_total >= b.top) {
        b.top = h.net_total; b.id = h.id; b.icon = h.icon || b.icon;
        b.src = h.value ? h.value.source : null; b.each = h.value ? h.value.price : null; b.netEach = h.net_each;
        b.fee = h.fee ? h.fee.pct : null;
      }
    }
    if (h.change != null) b.change = (b.change || 0) + h.change;
    if (h.invested != null && h.pl != null) {
      // 21 Oct 2026: paid each over the copies that have a cost, from the exact average (invested is rounded)
      const known = h.cost_known != null ? h.cost_known : (h.quantity || 0);
      b.paid += h.invested; b.pl += h.pl; b.costed += known; b.paidExact += (h.buy_price != null ? h.buy_price * known : h.invested);
      b.plKnown = true;
    }
    by.set(n, b);
  }
  const out = [];
  for (const b of by.values()) {
    if (b.qty < BULK_MIN) continue;
    const p = (prices && prices[b.mhn]) || {}, c = (cashout && cashout[b.mhn]) || {};
    const markets = (p.rows || []).filter(x => x.price != null).map(x => ({id: x.id, label: x.label, price: x.price, net: x.net,
      fee: x.fee_pct, cash: x.cash !== false, listed: x.listed == null ? null : x.listed, url: x.url || null, best: !!x.best}))
      .sort((x, y) => (y.net || 0) - (x.net || 0));
    const best = markets.find(x => x.best);
    const steam = (p.rows || []).find(x => x.id === 'steam');
    const sp = sellSpeed(b.qty, c.spVol30, steam && steam.volume);
    const paidEach = b.costed ? b.paidExact / b.costed : null;
    const fee = best ? best.fee : b.fee;
    const r2 = v => Math.round(v * 100) / 100;
    out.push({mhn: b.mhn, name: b.name, icon: b.icon, id: b.id, kind: b.kind, qty: b.qty, store: b.store,
      net: b.net == null ? null : r2(b.net), each: b.each, netEach: b.netEach,
      src: (markets.find(x => x.id === b.src) || {}).label || b.src,
      paid: b.costed ? r2(b.paid) : null, paidEach, pl: b.plKnown ? r2(b.pl) : null,
      pct: b.plKnown && b.paid ? b.pl / b.paid * 100 : null, change: b.change == null ? null : r2(b.change),
      fee, breakEven: breakEven(paidEach, fee), markets, v30: c.spVol30 || null, steamDay: steam && steam.volume || null,
      speed: sp.speed, days: sp.days, links: markets.filter(x => x.url).map(x => ({label: x.label, url: x.url}))});
  }
  return out.sort((a, b) => (b.net || 0) - (a.net || 0) || a.name.localeCompare(b.name));
}
// The kinds to pick from, largest worth first, with how many items each.
function bulkKinds(items) {
  const by = new Map();
  for (const b of items || []) {
    const k = by.get(b.kind) || {kind: b.kind, n: 0, net: 0};
    k.n += 1; k.net += b.net || 0;
    by.set(b.kind, k);
  }
  return [...by.values()].sort((a, b) => b.net - a.net || a.kind.localeCompare(b.kind));
}
// The summary for the kind picked: copies, worth, profit on what was paid,
// copies in Storage Units, and how many items sell at each speed.
function bulkSummary(items) {
  const s = {items: 0, copies: 0, net: 0, paid: 0, pl: 0, costed: false, store: 0, speeds: {fast: 0, steady: 0, slow: 0, none: 0}};
  for (const b of items || []) {
    s.items += 1; s.copies += b.qty; s.store += b.store; s.net += b.net || 0;
    if (b.pl != null) { s.pl += b.pl; s.paid += b.paid || 0; s.costed = true; }
    s.speeds[b.speed] += 1;
  }
  const r2 = v => Math.round(v * 100) / 100;
  return {...s, net: r2(s.net), paid: r2(s.paid), pl: r2(s.pl), pct: s.costed && s.paid ? s.pl / s.paid * 100 : null};
}
const BULK_SORTS = [['net', 'Worth'], ['qty', 'Copies'], ['pl', 'Profit'], ['speed', 'Sell speed']];
function bulkSort(items, key) {
  const order = {fast: 0, steady: 1, slow: 2, none: 3};
  return (items || []).slice().sort((x, y) => {
    if (key === 'speed') return order[x.speed] - order[y.speed] || (x.days || 0) - (y.days || 0) || x.name.localeCompare(y.name);
    const k = ['qty', 'pl'].includes(key) ? key : 'net';
    const a = x[k], b = y[k];
    if (a == null || b == null) { if (a != null) return -1; if (b != null) return 1; return x.name.localeCompare(y.name); }
    return b - a || x.name.localeCompare(y.name);
  });
}

// ── The Changes rework (20 Oct 2026): your trade history ────────────────
// /api/timeline's events -> what the timeline shows. Pure: tested in
// portfolio/tools/check_model.js.

// Events (newest first) into days, keeping their order. -> [{day, label, events}]
function tlDays(events) {
  const out = [];
  for (const e of events || []) {
    const d = new Date(e.ts * 1000);
    const day = `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}-${String(d.getUTCDate()).padStart(2, '0')}`;
    let g = out[out.length - 1];
    if (!g || g.day !== day) { g = {day, label: dayLong(day), events: []}; out.push(g); }
    g.events.push(e);
  }
  return out;
}

// ["A", "A", "B"] -> "A ×2, B"; more than `max` different names -> "A, B, C +2 more"
function tlNames(items, max) {
  const n = new Map();
  for (const it of items || []) { const k = typeof it === 'string' ? it : it.name; n.set(k, (n.get(k) || 0) + 1); }
  const parts = [...n].map(([k, c]) => c > 1 ? `${k} ×${c}` : k);
  const m = max || 3;
  return parts.length > m ? `${parts.slice(0, m).join(', ')} +${parts.length - m} more` : parts.join(', ');
}

// What changed hands, in one line: "gave → got" when both sides have items.
function tlItemsLine(e) {
  const ins = tlNames(e.items_in), outs = tlNames(e.items_out);
  if (ins && outs) return `${outs} → ${ins}`;
  return ins || outs || '';
}

// The money of one event: paid is negative, received positive. Tokens bought
// or spent say how many when there is no money. -> {text, tone: up | down | ''}
function tlAmount(e) {
  if (e.amount != null && !isNaN(e.amount)) {
    const r = Math.round(e.amount * 100) / 100;
    return {text: signedMoney(r, e.currency || 'GBP'), tone: r > 0 ? 'up' : r < 0 ? 'down' : ''};
  }
  const t = e.detail && e.detail.tokens;
  if (t) return {text: `${t < 0 ? MINUS : '+'}${Math.abs(t).toLocaleString('en-GB')} tokens`, tone: ''};
  return {text: '', tone: ''};
}

// A trade (or opening, trade-up) valued: what went out against what came in,
// at today's prices and on its day. -> {gave, got, diff, tone, line, note}
function tlTradeSummary(ev) {
  const out = ev.out || {}, inn = ev.in || {};
  const gave = out.now || 0, got = inn.now || 0, diff = Math.round((got - gave) * 100) / 100;
  const unpriced = (out.unpriced_now || 0) + (inn.unpriced_now || 0);
  const has = (out.items || []).length && (inn.items || []).length;
  const then = (inn.then || 0) - (out.then || 0);
  return {gave, got, diff, tone: diff > 0 ? 'up' : diff < 0 ? 'down' : '',
    line: has ? `You gave ${money(gave, 'GBP')} and got ${money(got, 'GBP')} at today's prices: ${signedMoney(diff, 'GBP')}` : '',
    then: has ? `On the day: ${signedMoney(Math.round(then * 100) / 100, 'GBP')}` : '',
    note: unpriced ? `${unpriced} item${unpriced === 1 ? ' has' : 's have'} no price, so ${unpriced === 1 ? "it isn't" : "they aren't"} counted.` : ''};
}

// Bars per month for one or two series, negative values below a zero line.
// months: [{month: 'YYYY-MM', ...}], keys: ['in', 'out'] -> geometry in
// pixels: {empty, bars: [{x, y, w, h, key, v, month, i}], yTicks: [{v, y}],
// xTicks: [{x, label}], zero}
function tlBars(months, keys, o) {
  const ms = months || [];
  if (!ms.length) return {empty: true, bars: [], yTicks: [], xTicks: [], zero: 0};
  const L = o.padL || 0, R = o.width - (o.padR || 0), T = o.padT || 0, B = o.height - (o.padB || 0);
  const vals = ms.flatMap(m => keys.map(k => Number(m[k]) || 0));
  const ticks = niceTicks(Math.min(0, ...vals), Math.max(0, ...vals), o.yTickCount || 4);
  const y0 = ticks[0], y1 = ticks[ticks.length - 1];
  const Y = v => B - (v - y0) / ((y1 - y0) || 1) * (B - T);
  const slot = (R - L) / ms.length, gap = Math.min(6, slot * 0.2), w = Math.max(1, (slot - gap) / keys.length);
  const bars = [];
  ms.forEach((m, i) => keys.forEach((k, j) => {
    const v = Number(m[k]) || 0, ya = Y(Math.max(v, 0)), yb = Y(Math.min(v, 0));
    bars.push({x: Number((L + i * slot + gap / 2 + j * w).toFixed(2)), y: Number(ya.toFixed(2)), w: Number(w.toFixed(2)),
      h: Number(Math.max(v ? 1 : 0, yb - ya).toFixed(2)), key: k, v, month: m.month, i});
  }));
  const n = Math.min(o.xTickCount || 6, ms.length);
  const lab = mo => `${MONTHS[Number(mo.slice(5, 7)) - 1]} ${mo.slice(0, 4)}`;
  // 18 Nov 2026: the first label starts at its bar's left edge and the last
  // ends at its bar's right edge (timeline.js anchors them start / end), the
  // rest are centred, and spacedTicks drops any that would touch: three months
  // on a phone had put the middle label across both ends.
  const cand = n < 2 ? [0] : [...new Set(Array.from({length: n}, (_, k) => Math.round(k * (ms.length - 1) / (n - 1))))];
  const xAt = (i, edge) => L + i * slot + (edge < 0 ? gap / 2 : edge > 0 ? slot - gap / 2 : slot / 2);
  const xOf = i => xAt(i, cand.length < 2 ? 0 : i === cand[0] ? -1 : i === cand[cand.length - 1] ? 1 : 0);
  const idx = spacedTicks(cand, xOf, o.xTickGap || 1, i => tickWidth(lab(ms[i].month)));
  return {empty: false, bars, zero: Number(Y(0).toFixed(2)),
    yTicks: ticks.map(v => ({v, y: Number(Y(v).toFixed(2))})),
    xTicks: idx.map(i => ({x: Number((idx.length < 2 ? xAt(i, 0) : xOf(i)).toFixed(2)), label: lab(ms[i].month)}))};
}

// 20 Nov 2026 (stage 6): just after a restart a page shows the last saved
// figures at once (portfolio/saved.py) while the new ones are worked out.
// updating: {saved_at} (seconds); nowMs: Date.now(). -> the note, or ''.
function savedNote(updating, nowMs) {
  if (!updating || !updating.saved_at) return '';
  const d = new Date(updating.saved_at * 1000), now = new Date(nowMs);
  const hm = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  const same = d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
  const when = same ? hm : `${d.getDate()} ${MONTHS[d.getMonth()]} ${hm}`;
  return `Updating… these are your figures from ${when}, saved before the app restarted. The new ones replace them in a minute or two.`;
}

if (typeof module !== 'undefined') module.exports = {itemLead, itemSourceTitle, itemOpenSource, itemOpenTitle, sparkModel, pfSortRows, pfFloatText, pfDetailGroups, PF_SORTS, phoneBook, pbLetter, pfOriginTags, pfBoughtTags, csfloatFee, pfPriceTable, chartLines, pfSwitchSources, pfSourceStrip, agoText, pfFilterRows, pfSearchKey, pfSearchText, withdrawnHead, niceTicks, chartModel, chartTip, importSummary, unboxRibbons, olderSalesHead, pfReturnsNote, pfHoldingCells, pfSourceChoice, pfFxLine, expiryLabel, holdingsSummary, etaText, fetchRowView, money, valuation, progressPct, historyEtaLine, tokenGroups,
  changesTabs, categoryOf, pfReturnTone, pfPanelModel,
  signedMoney, pctText, arrowOf, toneOf, eachMoney, dayShort, dayLong, tsDay, pfRangePoints, pfRangeChange, pfLineTip, pfAlloc,
  pfListRows, pfSplitHidden, spacedTicks, bulkKind, sellSpeed, breakEven, bulkItems, bulkKinds, bulkSummary, bulkSort,
  tlDays, tlNames, tlItemsLine, tlAmount, tlTradeSummary, tlBars, savedNote};
