// The Moves tab (22 Nov 2026; owner, 19 Nov, "Yes to all"): every item you hold as a card, searched and
// filtered like Market Search (/api/moves_list, portfolio/moves_list.py).
//   * Spans: First seen (the default: since the app first found it) / 24 h / 7 days / 30 days.
//   * All / Rising / Falling; sort by the move in £ (default), %, price, worth, name, newest first seen.
//   * Search box, Sort and Filters (Market Search's bar); the filters on the left (a desktop) or above the
//     cards (a phone), the ones in use as chips with Clear all. 24 cards, then Show more.
//   * A card: Market Search's (tags, picture, gun, skin, collection, price now on its marketplace), then
//     the move (£ and %, from what, when first seen), a small graph, your copies and their worth.
//     Click or tap: the item's chart window. A mouse over it: the bigger graph (js/moves.js's).
//   * The span, Rising/Falling, sort and filters are remembered on this device (not the words typed).
// Home's "Biggest moves" card is js/moves.js, unchanged.
'use strict';

(function () {
  const M = window.Moves;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const SPANS = [['first', 'First seen'], ['24h', '24 h'], ['7d', '7 days'], ['30d', '30 days']];
  const SORTS = [['money', 'Biggest move (£)'], ['pct', 'Biggest move (%)'], ['price', 'Highest price'],
    ['worth', 'Most worth'], ['name', 'Name'], ['first', 'Newest first seen']];
  const TYPES = {rifles: 'Rifles', pistols: 'Pistols', smgs: 'SMGs', heavy: 'Heavy', knives: 'Knives', gloves: 'Gloves',
    zeus: 'Zeus x27', agents: 'Agents', containers: 'Containers', stickers: 'Stickers', charms: 'Charms',
    patches: 'Patches', graffiti: 'Graffiti', music: 'Music kits', collectibles: 'Collectibles', other: 'Other'};
  const CATS = [['', 'All'], ['normal', 'Normal'], ['stattrak', 'StatTrak™'], ['souvenir', 'Souvenir'], ['star', '★']];
  const WEARS = {FN: 'Factory New', MW: 'Minimal Wear', FT: 'Field-Tested', WW: 'Well-Worn', BS: 'Battle-Scarred'};
  const SETS = ['types', 'guns', 'wears', 'collections', 'cases', 'rarities', 'phases', 'accounts', 'how', 'costs'];
  const VALS = ['cat', 'place', 'trade', 'flo', 'fhi', 'pattern', 'lo', 'hi', 'mlo', 'mhi'];
  const KEY = 'mvl.state';
  const PAGE = 24;
  const day = ts => new Date(ts * 1000).toLocaleDateString('en-GB', {day: 'numeric', month: 'short', year: 'numeric'});
  const shortDay = ts => new Date(ts * 1000).toLocaleDateString('en-GB', {day: 'numeric', month: 'short'});

  function load() {
    try { return JSON.parse(localStorage.getItem(KEY) || '{}') || {}; } catch (e) { return {}; }
  }
  function keep(st) {
    try {
      const f = {};
      SETS.forEach(k => { if (st.f[k].size) f[k] = [...st.f[k]]; });
      VALS.forEach(k => { if (st.f[k] !== '') f[k] = st.f[k]; });
      localStorage.setItem(KEY, JSON.stringify({span: st.span, dir: st.dir, sort: st.sort, f}));
    } catch (e) { /* not kept */ }
  }

  function mount(host, opts) {
    opts = opts || {};
    const was = load();
    const st = {span: SPANS.some(s => s[0] === was.span) ? was.span : 'first',
      dir: ['all', 'up', 'down'].includes(was.dir) ? was.dir : 'all',
      sort: SORTS.some(s => s[0] === was.sort) ? was.sort : 'money',
      q: '', f: {}, items: [], data: null, err: '', seq: 0, busy: false, open: false, timer: 0, updT: 0};
    SETS.forEach(k => { st.f[k] = new Set(Array.isArray((was.f || {})[k]) ? was.f[k] : []); });
    VALS.forEach(k => { st.f[k] = (was.f || {})[k] != null ? String(was.f[k]) : ''; });
    host.mvl = st;
    host.classList.add('mvl');

    host.innerHTML = `<div class="mvl-head"><div><h2 class="mvl-title"><i class="ti ti-chart-line"></i> Price moves</h2>
        <p class="mvl-note" id="mvlNote"></p></div></div>
      <div class="k-filters mvl-bar">
        <label class="k-find mvl-find"><i class="ti ti-search"></i>
          <input type="search" autocomplete="off" data-mvl="q" aria-label="Search your items" placeholder="Search your items"></label>
        <select class="k-select" data-mvl="sort" aria-label="Sort">${SORTS.map(([k, l]) =>
          `<option value="${k}"${st.sort === k ? ' selected' : ''}>${l}</option>`).join('')}</select>
        <button class="k-chip mvl-fbtn" type="button" data-mvl="filters" aria-expanded="false"><i class="ti ti-adjustments-horizontal"></i> Filters<span class="mvl-nf"></span></button>
      </div>
      <div class="mvl-row">
        <div class="mvl-seg" role="group" aria-label="Over">${SPANS.map(([k, l]) =>
          `<button type="button" class="k-chip" data-mvl-span="${k}" aria-pressed="${st.span === k}">${l}</button>`).join('')}</div>
        <div class="mvl-seg mvl-dirs" role="group" aria-label="Rising or falling"></div>
      </div>
      <div class="mvl-active" hidden></div>
      <div class="mvl-body">
        <aside class="mvl-filters" aria-label="Filters" hidden></aside>
        <div class="mvl-main">
          <div class="mvl-grid" aria-live="polite"></div>
          <div class="mvl-foot" hidden><span class="mvl-count"></span>
            <button class="k-btn k-ghost" type="button" data-mvl="more"><i class="ti ti-chevron-down"></i> Show more</button></div>
          <p class="mvl-basis"></p>
        </div>
      </div>`;
    const $ = s => host.querySelector(s);

    function query(offset, limit) {
      const f = {};
      if (st.q.trim()) f.q = st.q.trim();
      SETS.forEach(k => { if (st.f[k].size) f[k] = [...st.f[k]]; });
      VALS.forEach(k => { if (st.f[k] !== '') f[k] = st.f[k]; });
      const p = new URLSearchParams({span: st.span, dir: st.dir, sort: st.sort, offset: String(offset), limit: String(limit),
        f: JSON.stringify(f)});
      const sid = opts.steamid && opts.steamid();
      if (sid) p.set('steamid', sid);
      return `api/moves_list?${p}`;
    }

    async function run(more) {
      const seq = ++st.seq;
      st.busy = true;
      paintNote();
      const offset = more ? st.items.length : 0;
      try {
        const r = await fetch(query(offset, PAGE), {cache: 'no-store'});
        const j = await r.json();
        if (seq !== st.seq) return;
        if (!j.ok) throw new Error(j.error || 'Your items could not be read.');
        st.data = j.data;
        st.items = more ? st.items.concat(j.data.items) : j.data.items;
        st.err = '';
        clearTimeout(st.updT);
        if (j.data.updating) st.updT = setTimeout(() => { if (host.isConnected && st.data && st.data.updating) run(); }, 15000);
      } catch (e) {
        if (seq !== st.seq) return;
        st.err = e.message || 'Your items could not be read.';
      }
      st.busy = false;
      paint(more);
    }
    // a whole new list: the words, a filter, the span, the sort
    function again() { keep(st); run(false); }
    function soon() { clearTimeout(st.timer); st.timer = setTimeout(again, 250); }

    function count() {
      return SETS.reduce((n, k) => n + st.f[k].size, 0) + (st.f.cat ? 1 : 0) + (st.f.place ? 1 : 0) + (st.f.trade ? 1 : 0)
        + (st.f.flo !== '' || st.f.fhi !== '' ? 1 : 0) + (st.f.pattern !== '' ? 1 : 0)
        + (st.f.lo !== '' || st.f.hi !== '' ? 1 : 0) + (st.f.mlo !== '' || st.f.mhi !== '' ? 1 : 0);
    }

    function paintNote() {
      const d = st.data, el = $('#mvlNote');
      if (!el) return;
      el.innerHTML = st.busy && !d ? 'Reading your items…'
        : d ? `${d.held.toLocaleString('en-GB')} items you hold · prices on the marketplace that values each in your Portfolio (${esc(d.market)} first)${
          d.updating ? '<br><span role="status">Updating… this is the list saved before the app restarted. The new one replaces it in a minute or two.</span>' : ''}`
          : esc(st.err);
      host.classList.toggle('mvl-busy', st.busy);
    }

    function paintDirs() {
      const c = (st.data && st.data.counts) || {};
      const n = v => (v == null ? '' : ` <span class="mvl-n">${v.toLocaleString('en-GB')}</span>`);
      $('.mvl-dirs').innerHTML = [['all', 'All', c.all, ''], ['up', 'Rising', c.up, 'ti-trending-up'], ['down', 'Falling', c.down, 'ti-trending-down']]
        .map(([k, l, v, ic]) => `<button type="button" class="k-chip${k === 'up' ? ' mvl-upc' : k === 'down' ? ' mvl-downc' : ''}" data-mvl-dir="${k}" aria-pressed="${st.dir === k}">${
          ic ? `<i class="ti ${ic}"></i> ` : ''}${l}${n(v)}</button>`).join('');
    }

    // the filters in use, each a chip that takes it off
    function paintActive() {
      const el = $('.mvl-active'), fa = (st.data && st.data.facets) || {};
      const chips = [];
      const label = (k, v) => k === 'types' ? TYPES[v] || v : k === 'wears' ? v
        : k === 'accounts' ? ((fa.accounts || []).find(a => a.id === v) || {}).label || v
        : k === 'how' ? ((fa.how || []).find(a => a.id === v) || {}).label || v : v;
      SETS.forEach(k => st.f[k].forEach(v => chips.push([`${k}:${v}`, label(k, v)])));
      if (st.f.cat) chips.push(['cat:', (CATS.find(c => c[0] === st.f.cat) || [])[1]]);
      if (st.f.place) chips.push(['place:', st.f.place === 'storage' ? 'In Storage Units' : 'In inventory']);
      if (st.f.trade) chips.push(['trade:', st.f.trade === 'locked' ? 'Trade locked' : 'Tradable']);
      if (st.f.flo !== '' || st.f.fhi !== '') chips.push(['float:', `Float ${st.f.flo || '0'}–${st.f.fhi || '1'}`]);
      if (st.f.pattern !== '') chips.push(['pattern:', `Pattern ${st.f.pattern}`]);
      if (st.f.lo !== '' || st.f.hi !== '') chips.push(['price:', `Price ${st.f.lo || '0'}–${st.f.hi || 'any'}`]);
      if (st.f.mlo !== '' || st.f.mhi !== '') chips.push(['move:', `Move ${st.f.mlo || 'any'}% to ${st.f.mhi || 'any'}%`]);
      el.hidden = !chips.length;
      el.innerHTML = chips.map(([k, l]) => `<button type="button" class="k-chip on" data-mvl-off="${esc(k)}" aria-label="Remove the filter ${esc(l)}">${esc(l)} <i class="ti ti-x"></i></button>`).join('')
        + (chips.length ? '<button type="button" class="k-btn k-ghost mvl-clear" data-mvl="clear"><i class="ti ti-restore"></i> Clear all</button>' : '');
      $('.mvl-nf').textContent = count() ? ` (${count()})` : '';
    }

    function paintFilters() {
      const box = $('.mvl-filters');
      if (box.hidden || !st.data) return;
      const fa = st.data.facets || {};
      const chip = (kind, v, l, on, n) => `<button type="button" class="k-chip" data-mvl-set="${esc(kind)}" data-v="${esc(v)}" aria-pressed="${on}">${esc(l)}${n != null ? ` <span class="mvl-n">${n}</span>` : ''}</button>`;
      const group = (title, inner, cls) => inner ? `<div class="mvl-group${cls ? ' ' + cls : ''}"><h3>${title}</h3>${inner}</div>` : '';
      const chips = (kind, list, lab) => list && list.length ? `<div class="mvl-chips">${list.map(x =>
        chip(kind, x.id, lab ? lab(x) : x.label || x.id, st.f[kind].has(x.id), x.n)).join('')}</div>` : '';
      const one = (kind, list) => `<div class="mvl-chips">${list.map(([v, l, n]) => chip(kind, v, l, st.f[kind] === v, n)).join('')}</div>`;
      const range = (a, b, pa, pb, step, lab) => `<div class="mvl-range">
        <input type="number" inputmode="decimal" step="${step}" data-mvl-val="${a}" placeholder="${pa}" aria-label="${lab} from" value="${esc(st.f[a])}">
        <span aria-hidden="true">–</span>
        <input type="number" inputmode="decimal" step="${step}" data-mvl-val="${b}" placeholder="${pb}" aria-label="${lab} to" value="${esc(st.f[b])}"></div>`;
      const cats = fa.cats || {};
      const sym = {GBP: '£', USD: '$', EUR: '€'}[st.data.currency] || '';
      // a long list (collections, cases) scrolls inside its own box
      const long = (kind, title, list) => list && list.length ? group(title, `<div class="mvl-chips${list.length > 12 ? ' mvl-long' : ''}">${list.map(x =>
        chip(kind, x.id, x.id, st.f[kind].has(x.id), x.n)).join('')}</div>`) : '';
      box.innerHTML = group('Type', chips('types', fa.types, x => TYPES[x.id] || x.id))
        + (fa.guns && fa.guns.length ? group('Gun', chips('guns', fa.guns)) : '')
        + group('Category', one('cat', CATS.map(([v, l]) => [v, l, v ? cats[v] : null])))
        + (fa.wears && fa.wears.length ? group('Exterior', `<div class="mvl-chips">${fa.wears.map(x =>
          `<button type="button" class="k-chip" data-mvl-set="wears" data-v="${x.id}" aria-pressed="${st.f.wears.has(x.id)}" title="${WEARS[x.id]}">${x.id} <span class="mvl-n">${x.n}</span></button>`).join('')}</div>`) : '')
        + long('collections', 'Collection', fa.collections) + long('cases', 'Case', fa.cases)
        + (fa.rarities && fa.rarities.length ? group('Rarity', chips('rarities', fa.rarities)) : '')
        + (fa.phases && fa.phases.length ? group('Phase', chips('phases', fa.phases)) : '')
        + (fa.floats ? group('Float', range('flo', 'fhi', 'from 0', 'to 1', '0.001', 'Float')
          + '<p class="mvl-hint">Items with a copy in this range.</p>') : '')
        + (fa.patterns ? group('Pattern', `<div class="mvl-range"><input type="number" inputmode="numeric" min="0" step="1" data-mvl-val="pattern" placeholder="Pattern number" aria-label="Pattern" value="${esc(st.f.pattern)}"></div>`) : '')
        + group('Price now', range('lo', 'hi', `${sym} min`, `${sym} max`, '0.01', 'Price'))
        + group('Move', range('mlo', 'mhi', '% from', '% to', '1', 'Move in percent') + '<p class="mvl-hint">Over the span picked above, e.g. 10 to 100.</p>')
        + ((fa.accounts || []).length > 1 ? group('Account', chips('accounts', fa.accounts)) : '')
        + group('Where', one('place', [['', 'Anywhere', null], ['inventory', 'Inventory', (fa.places || {}).inventory], ['storage', 'Storage Units', (fa.places || {}).storage]]))
        + group('Trade', one('trade', [['', 'Any', null], ['tradable', 'Tradable', (fa.trades || {}).tradable], ['locked', 'Locked', (fa.trades || {}).locked]]))
        + group('How you got it', chips('how', fa.how))
        + group('Cost', chips('costs', fa.costs))
        + `<button type="button" class="k-btn k-ghost" data-mvl="clear"${count() ? '' : ' disabled'}><i class="ti ti-restore"></i> Clear filters</button>`;
    }

    function cardHtml(c, i) {
      const cur = (st.data && st.data.currency) || 'GBP', m = c.move;
      const tags = [c.wear ? `<span class="mvl-tag" title="${esc(WEARS[c.wear] || c.wear)}">${c.wear}</span>` : '',
        c.stattrak ? '<span class="mvl-tag mvl-st">StatTrak™</span>' : '', c.souvenir ? '<span class="mvl-tag mvl-sv">Souvenir</span>' : '',
        c.star ? '<span class="mvl-tag mvl-star">★</span>' : '',
        c.storage ? `<span class="mvl-tag" title="${c.storage} in Storage Units">Storage</span>` : ''].join('');
      const top = c.weapon || TYPES[c.type] || '';
      const skin = c.skin && c.weapon ? c.skin : c.name;
      // 13 Dec 2026 (owner): the Portfolio's price text. Then (yellow "Tracked" for First seen, the value when the
      // app first tracked it) and Now, green above it or red below; the card tinted the same.
      const k = st.span === 'first' ? 'Tracked' : `${(SPANS.find(s => s[0] === st.span) || [])[1] || ''} ago`;
      const each = c.quantity > 1 ? '<span class="pu-each">each</span>' : '';
      const move = m ? `<span class="pu-figs2 mvl-figs">
            <span class="pu-fx"><span class="pu-k">${k}</span><span class="pu-then${st.span === 'first' ? ' tracked' : ' past'}">${M.money(m.from_price, cur)}${each}</span></span>
            <span class="pu-fx"><span class="pu-k">Now</span><span class="pu-v${m.amount ? (m.amount > 0 ? ' pc-up' : ' pc-down') : ''}">${M.money(m.to_price, cur)}${each}</span></span></span>
          <span class="mvl-move ${M.tone(m.amount)}"><b>${M.signed(m.amount, cur)}</b> ${M.pct(m.pct)}${c.quantity > 1 ? ` on ×${c.quantity.toLocaleString('en-GB')}` : ''}</span>
          <span class="mvl-from">${M.money(m.from_price, cur)}${m.from_ts ? ` on ${esc(shortDay(m.from_ts))}` : ''} → ${M.money(m.to_price, cur)}</span>`
        : `<span class="mvl-move mvl-flat">${c.price == null ? 'No price' : c.odd ? 'Price held back' : 'No move'}</span>
          <span class="mvl-from">${c.price == null ? 'No marketplace prices it' : c.odd ? 'Its latest price looks wrong: not used'
            : st.span === 'first' ? 'No price recorded since it was first seen' : 'No price read in this span'}</span>`;
      const tone = m && m.amount ? (m.amount > 0 ? 'up' : 'down') : 'none';
      return `<article class="mvl-card pu-cd-${tone}">
        <button type="button" class="mvl-open" data-mvl-k="${i}" aria-label="Open ${esc(c.name)}">
          <span class="mvl-tags">${tags}</span>
          <span class="mvl-pic">${opts.pic ? opts.pic(c) : ''}</span>
          <span class="mvl-weapon">${esc(top)}</span>
          <span class="mvl-skin" title="${esc(c.market_hash_name)}">${esc(skin)}</span>
          <span class="mvl-col"${c.collections[0] ? ` title="${esc(c.collections.join(', '))}"` : ''}>${esc(c.collections[0] || c.cases[0] || '')}</span>
          <span class="mvl-best">${c.price != null ? `<b>${M.money(c.price, cur)}</b> on ${esc(c.market || '')}` : 'No price'}</span>
          ${c.fallback ? `<span class="mvl-fb">${esc(c.fallback)}</span>` : ''}
          <span class="mvl-mv">${move}${m && (m.points || []).length > 1 ? M.graph({...m, amount: m.amount}, 150, 30, false) : ''}</span>
          <span class="mvl-own"><span>×${c.quantity.toLocaleString('en-GB')} · worth ${M.money(c.worth, cur)}</span>
            <span>${c.first_seen ? `First seen ${esc(day(c.first_seen))}` : ''}</span></span>
        </button></article>`;
    }

    function paint(more) {
      paintNote(); paintDirs(); paintActive();
      if (!$('.mvl-filters').contains(document.activeElement)) paintFilters();   // a box being typed in keeps its focus
      M.hidePop();
      const grid = $('.mvl-grid'), foot = $('.mvl-foot'), d = st.data;
      $('.mvl-basis').textContent = d ? `${d.basis} Click an item for its chart.` : '';
      if (!d) { grid.innerHTML = st.err ? `<div class="k-empty"><h2>Not read</h2><p>${esc(st.err)}</p></div>` : ''; foot.hidden = true; return; }
      if (!st.items.length) {
        grid.innerHTML = `<div class="k-empty mvl-empty"><div class="k-empty-ic"><i class="ti ti-search"></i></div><h2>Nothing found</h2>
          <p>${count() || st.q.trim() ? 'None of your items matches these words and filters. Clear a filter or try other words.'
            : st.dir === 'up' ? 'Nothing you hold rose in this span.' : st.dir === 'down' ? 'Nothing you hold fell in this span.' : 'No items.'}</p></div>`;
        foot.hidden = true;
        return;
      }
      if (more) grid.insertAdjacentHTML('beforeend', st.items.slice(grid.children.length).map((c, k) => cardHtml(c, grid.children.length + k)).join(''));
      else grid.innerHTML = st.items.map(cardHtml).join('');
      foot.hidden = false;
      $('.mvl-count').textContent = `${st.items.length.toLocaleString('en-GB')} of ${d.total.toLocaleString('en-GB')} items`;
      const b = host.querySelector('[data-mvl="more"]');
      b.hidden = !d.more; b.disabled = false;
    }

    host.addEventListener('input', e => {
      const t = e.target;
      if (t.dataset.mvl === 'q') { st.q = t.value; soon(); return; }
      if (t.dataset.mvlVal) { st.f[t.dataset.mvlVal] = t.value.trim(); paintActive(); soon(); }
    });
    host.addEventListener('change', e => { if (e.target.dataset.mvl === 'sort') { st.sort = e.target.value; again(); } });
    host.addEventListener('click', e => {
      const b = e.target.closest('button');
      if (!b || !host.contains(b)) return;
      if (b.dataset.mvlSpan) { st.span = b.dataset.mvlSpan; host.querySelectorAll('[data-mvl-span]').forEach(x => x.setAttribute('aria-pressed', String(x === b))); return again(); }
      if (b.dataset.mvlDir) { st.dir = b.dataset.mvlDir; return again(); }
      if (b.dataset.mvlSet) {
        const k = b.dataset.mvlSet, v = b.dataset.v;
        if (st.f[k] instanceof Set) { st.f[k].has(v) ? st.f[k].delete(v) : st.f[k].add(v); } else st.f[k] = st.f[k] === v ? '' : v;
        return again();
      }
      if (b.dataset.mvlOff) {
        const [k, v] = [b.dataset.mvlOff.slice(0, b.dataset.mvlOff.indexOf(':')), b.dataset.mvlOff.slice(b.dataset.mvlOff.indexOf(':') + 1)];
        if (st.f[k] instanceof Set) st.f[k].delete(v);
        else if (k === 'float') st.f.flo = st.f.fhi = '';
        else if (k === 'price') st.f.lo = st.f.hi = '';
        else if (k === 'move') st.f.mlo = st.f.mhi = '';
        else st.f[k] = '';
        return again();
      }
      const what = b.dataset.mvl;
      if (what === 'filters') {
        const box = $('.mvl-filters');
        box.hidden = !box.hidden;
        b.setAttribute('aria-expanded', String(!box.hidden));
        $('.mvl-body').classList.toggle('mvl-with-filters', !box.hidden);
        paintFilters();
        return;
      }
      if (what === 'clear') { SETS.forEach(k => st.f[k].clear()); VALS.forEach(k => { st.f[k] = ''; }); return again(); }
      if (what === 'more') { b.disabled = true; return run(true); }
      if (b.dataset.mvlK != null) { const c = st.items[+b.dataset.mvlK]; if (c && opts.open) { M.hidePop(); opts.open(c); } }
    });
    // the bigger graph: a mouse over a card, or a card with keyboard focus
    const popFor = b => {
      const c = st.items[+b.dataset.mvlK];
      if (!c || !c.move || (c.move.points || []).length < 2) return;
      const pop = M.popEl();
      pop.innerHTML = M.popHtml({...c.move, name: c.name, quantity: c.quantity, worth: c.worth}, st.data.currency || 'GBP', c.market || '');
      pop.hidden = false;
      const r = b.getBoundingClientRect(), pw = pop.offsetWidth, ph = pop.offsetHeight;
      const vw = document.documentElement.clientWidth, vh = document.documentElement.clientHeight;
      let left = r.right + 8 + pw <= vw - 8 ? r.right + 8 : r.left - 8 - pw >= 8 ? r.left - 8 - pw : Math.max(8, Math.min(vw - pw - 8, r.left));
      let top = left === r.right + 8 || left === r.left - 8 - pw ? r.top : (r.bottom + 6 + ph <= vh - 8 ? r.bottom + 6 : r.top - 6 - ph);
      pop.style.left = `${Math.round(left)}px`;
      pop.style.top = `${Math.round(Math.max(8, Math.min(vh - ph - 8, top)))}px`;
    };
    host.addEventListener('pointerover', e => {
      if (e.pointerType !== 'mouse') return;
      const b = e.target.closest('.mvl-open');
      if (b && host.contains(b)) popFor(b);
    });
    host.addEventListener('pointerout', e => { const b = e.target.closest('.mvl-open'); if (b && !b.contains(e.relatedTarget)) M.hidePop(); });
    host.addEventListener('focusin', e => { const b = e.target.closest('.mvl-open'); if (b && b.matches(':focus-visible')) popFor(b); });
    host.addEventListener('focusout', () => M.hidePop());

    run(false);
    return {reload: () => run(false), state: st};
  }

  window.MovesList = {mount};
})();
