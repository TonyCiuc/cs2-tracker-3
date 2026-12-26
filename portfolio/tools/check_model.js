// node tools/check_model.js -- asserts on web/js/model.js's pure functions.
'use strict';
const assert = require('assert');
const {expiryLabel, holdingsSummary, etaText, fetchRowView, money, valuation, progressPct, historyEtaLine, tokenGroups,
  changesTabs, categoryOf, pfReturnTone, pfPanelModel, pfHoldingCells, pfSourceChoice, pfFxLine, pfReturnsNote, olderSalesHead, unboxRibbons, niceTicks, chartModel, chartTip, importSummary, withdrawnHead, pfFilterRows, pfSearchKey, pfSwitchSources, pfSourceStrip, agoText, pfPriceTable, chartLines, pfBoughtTags, csfloatFee, phoneBook, pbLetter, pfOriginTags} = require('../web/js/model.js');

assert.deepStrictEqual(expiryLabel({expiry_state: 'ok', days_left: 208}),
  {text: 'Sign-in expires in 208 days', cls: 'pill-ok'});
assert.deepStrictEqual(expiryLabel({expiry_state: 'warn', days_left: 12}),
  {text: 'Sign-in expires in 12 days', cls: 'pill-warn'});
assert.deepStrictEqual(expiryLabel({expiry_state: 'soon', days_left: 1}),
  {text: 'Sign-in expires in 1 day', cls: 'pill-bad'});
assert.deepStrictEqual(expiryLabel({expiry_state: 'soon', days_left: 0}),
  {text: 'Sign-in expires today', cls: 'pill-bad'});
assert.strictEqual(expiryLabel({expiry_state: 'needs_signin'}).cls, 'pill-bad');
assert.strictEqual(expiryLabel({expiry_state: 'expired'}).text, 'Sign-in expired');

assert.deepStrictEqual(holdingsSummary([
  {steamid: 'a', quantity: 3, status: 'draft'},
  {steamid: 'a', quantity: 1, status: 'draft'},
  {steamid: 'b', quantity: 2, status: 'confirmed'},
]), {holdings: 3, items: 6, accounts: 2, drafts: 2});
assert.deepStrictEqual(holdingsSummary([]), {holdings: 0, items: 0, accounts: 0, drafts: 0});

// ETA: the research note's worked numbers (96 pages at 10/h = 9.6 h).
assert.strictEqual(etaText(96 / 10 * 3600), 'about 10 h');
assert.strictEqual(etaText(0), 'done');
assert.strictEqual(etaText(30), 'under a minute');
assert.strictEqual(etaText(25 * 60), 'about 25 min');
assert.strictEqual(etaText(3 * 86400), 'about 3 days');
assert.strictEqual(etaText(null), 'unknown');

const v = fetchRowView({hour: {sent: 2}, day: {sent: 5, ok: 3, refused: 1, other: 1},
  waiting: {clock: '14:20', why: 'HTTP 429: Steam sent Retry-After 600s'},
  budget: {text: '28 of 30 left this hour'}, eta: {remaining: 96, text: 'about 10 h'},
  latency_ms_avg: 120, latency_ms_max: 900,
  last_error: {title: 'Rate limited', fix: 'Waiting until 14:20', resolved: false}});
assert.strictEqual(v.requests, '2 this hour · 5 in 24 h (3 ok · 1 refused · 1 other)');
assert.strictEqual(v.waiting, 'until 14:20 — HTTP 429: Steam sent Retry-After 600s');
assert.strictEqual(v.eta, '96 left · about 10 h');
assert.strictEqual(v.latency, '120 ms (slowest 900 ms)');
assert.strictEqual(v.fix, 'Waiting until 14:20');
assert.strictEqual(v.idle, false);
assert.strictEqual(fetchRowView({}).idle, true);
assert.strictEqual(fetchRowView({last_error: {title: 'Offline', fix: 'x', resolved: true}}).fix, '');

assert.strictEqual(money(12.3, 'GBP'), '£12.30');
assert.strictEqual(money(1234.5, 'USD'), '$1,234.50');
assert.strictEqual(money(5, 'PLN'), '5.00 PLN');
assert.strictEqual(money(null), '—');
assert.deepStrictEqual(valuation([
  {quantity: 2, value: {price: 13, currency: 'GBP'}},
  {quantity: 3, value: {price: 0.44, currency: 'GBP'}},
  {quantity: 1, value: null},
]), {valued: 2, of: 3, total: 27.32, currency: 'GBP'});

assert.strictEqual(progressPct({pages_read: 10, pages_total: 96}), 10);
assert.strictEqual(progressPct({pages_read: 96, pages_total: 96}), 98);      // the check page is still to come
assert.strictEqual(progressPct({complete: true}), 100);
assert.strictEqual(progressPct({pages_read: 0, pages_total: null}), 0);

// The progress card's ETA phrase: 'left' only after a real duration.
assert.strictEqual(historyEtaLine({complete: true, eta: {seconds: null, text: 'done'}}), 'done');
assert.strictEqual(historyEtaLine({eta: {seconds: 7200, text: 'about 2 h'}}), 'about 2 h left');
assert.strictEqual(historyEtaLine({eta: {seconds: null, text: 'after the first page'}}), 'ETA after the first page');

const tg = tokenGroups([
  {item_description: 'B', tokens: -100, cost_gbp: 0.75, owned: true, transaction_date: 10},
  {item_description: 'A', tokens: -250, refunded_tokens: 250, cost_gbp: 0, owned: false, transaction_date: 30},
  {item_description: 'B', tokens: -100, cost_gbp: 0.75, owned: false, transaction_date: 20},
], 'date');
assert.deepStrictEqual(tg.map(g => [g.name, g.copies, g.tokens, g.cost, g.owned]), [['A', 1, 0, 0, 0], ['B', 2, 200, 1.5, 1]]);
// A fully refunded redemption is counted as refunded, not as a 0-token copy.
assert.deepStrictEqual(tg.map(g => g.refunded), [1, 0]);

assert.deepStrictEqual(tokenGroups(tg.flatMap(g => g.rows), 'cost').map(g => g.name), ['B', 'A']);

// Platform step 4 (20 Oct 2026): Changes is your history only, two tabs, no counts.
assert.deepStrictEqual(changesTabs().map(t => [t.key, t.label]), [['timeline', 'Timeline'], ['graphs', 'Graphs']]);

// ── Slice 10: the Portfolio top panel, "Where your money is" ──────────────
// Ported from Track2's uncommitted slice A (tools/check_pf_panel.js), with the
// categories worked out here from the SAME rows the Best returns list ranks.

assert.strictEqual(categoryOf({market_hash_name: 'Sticker | Titan (Holo) | Katowice 2014', type: 'Remarkable Sticker'}), 'Stickers');
assert.strictEqual(categoryOf({market_hash_name: 'Kilowatt Case', type: 'Base Grade Container'}), 'Cases & Capsules');
assert.strictEqual(categoryOf({market_hash_name: 'AK-47 | Redline (Field-Tested)', type: 'Classified Rifle'}), 'Skins');
assert.strictEqual(categoryOf({market_hash_name: '★ Karambit | Doppler (Factory New)', type: '★ Covert Knife'}), 'Knives & Gloves');
assert.strictEqual(categoryOf({market_hash_name: 'Sir Bloody Darryl | The Professionals', type: 'Master Agent'}), 'Agents');
assert.strictEqual(categoryOf({market_hash_name: 'Service Medal 2024', type: 'Extraordinary Collectible'}), 'Other');

// A holding row as /api/portfolio sends it, valued by `src`.
const row = (name, type, invested, pct, extra) => {
  const value_total = pct == null ? null : Math.round(invested * (1 + pct / 100) * 100) / 100;
  return Object.assign({market_hash_name: name, type, quantity: 1, invested, pct,
    pl: pct == null ? null : Math.round(invested * pct) / 100,
    value: pct == null ? null : {price: value_total, source: 'skinport'}, value_total, net_total: value_total}, extra);
};
const ROWS = [
  row('Sticker | A', 'Sticker', 2, 300), row('Sticker | B', 'Sticker', 5, 40), row('Sticker | C', 'Sticker', 0.06, 9000),
  row('★ Knife', '★ Covert Knife', 200, 10), row('AK-47 | X', 'Classified Rifle', 100, -50),
  row('Case A', 'Base Grade Container', 1, -5), row('Case B', 'Base Grade Container', 3, null),
  row('Medal', 'Collectible', null, null, {value: {price: 4, source: 'skinport'}, value_total: 4, net_total: 3.68}),
];

const m = pfPanelModel(ROWS, 'skinport', null);
assert.deepStrictEqual(m.segments.map(s => s.category), ['Knives & Gloves', 'Skins', 'Stickers', 'Other', 'Cases & Capsules']);
assert.deepStrictEqual(m.segments.map(s => s.share), [74.47, 16.93, 6.93, 1.35, 0.32]);   // of £295.41
assert.deepStrictEqual([m.total.value, m.total.invested, m.total.pl, m.total.pct, m.total.count],
  [295.41, 308.06, -16.65, -5.4, 8]);                // return on what is both priced and costed
assert.strictEqual(m.best, 'Stickers');
assert.deepStrictEqual(m.chips.map(c => [c.category, c.best, c.tone]),
  [['Knives & Gloves', false, 'up2'], ['Skins', false, 'down3'], ['Stickers', true, 'up3'],
   ['Other', false, 'none'], ['Cases & Capsules', false, 'down1']]);
assert.strictEqual(m.market, 'skinport');
// Best returns: whole portfolio, ranked by %, buys under £1 left out and counted.
assert.deepStrictEqual(m.roi.top.map(r => r.market_hash_name), ['Sticker | A', 'Sticker | B', '★ Knife']);
assert.deepStrictEqual(m.roi.worst.map(r => r.market_hash_name), ['AK-47 | X', 'Case A']);
assert.strictEqual(m.roi.skipped, 1);
// Selecting a category filters the returns to it; 'all' is no filter.
const sel = pfPanelModel(ROWS, 'skinport', 'Stickers');
assert.deepStrictEqual(sel.roi.top.map(r => r.market_hash_name), ['Sticker | A', 'Sticker | B']);
assert.deepStrictEqual(sel.chips.filter(c => c.selected).map(c => c.category), ['Stickers']);
assert.strictEqual(pfPanelModel(ROWS, 'skinport', 'all').roi.scope, null);
// 19 Nov 2026: an item the primary has no price for, valued at another marketplace's (value.fallback), counts;
// a row priced by another marketplace WITHOUT that mark (a stray row) still doesn't.
const gap = [...ROWS, row('Sealed Graffiti | G', 'Base Grade Graffiti', 0.02, 150, {value: {price: 0.05, source: 'dmarket', fallback: true}}),
  row('Sticker | Stray', 'Sticker', 1, 100, {value: {price: 2, source: 'dmarket'}})];
const mg = pfPanelModel(gap, 'skinport', null);
assert.deepStrictEqual([mg.total.value, mg.total.invested], [295.46, 308.08]);
// Nothing is an empty model, not a crash.
const e = pfPanelModel(null, 'skinport', null);
assert.deepStrictEqual([e.empty, e.segments.length, e.roi.top.length, e.best], [true, 0, 0, null]);
// ONE price source for the panel AND its returns list (Track2 slice A's known
// issue): a row priced by another marketplace counts as unpriced in both.
const mixed = ROWS.concat([row('AWP | Other source', 'Covert Sniper Rifle', 10, 500,
  {value: {price: 60, source: 'csfloat'}})]);
const mm = pfPanelModel(mixed, 'skinport', null);
assert.ok(!mm.roi.top.some(r => r.market_hash_name === 'AWP | Other source'));
assert.strictEqual(mm.total.value, 295.41);
assert.strictEqual(mm.chips.find(c => c.category === 'Skins').priced, 1);
// Best price (the default view, final audit 2026-10-11): each holding is
// valued at its own best marketplace, so every valued row counts whichever
// marketplace won it. Before, nothing matched 'best' and the panel said £0.00.
const bm = pfPanelModel(mixed, 'best', null);
assert.deepStrictEqual([bm.total.value, bm.total.count], [355.41, 9]);
assert.strictEqual(bm.chips.find(c => c.category === 'Skins').priced, 2);
assert.ok(bm.roi.top.some(r => r.market_hash_name === 'AWP | Other source'));
assert.ok(!bm.empty);

// Slice 9b (owner, 2026-10-01): Best returns still leaves out buys under £1, but
// nothing is hidden: the "Under £1" tab lists them with their returns (a cost
// of £0 has a P/L but no %, listed last), and a 0% return over £1 is in Best.
const U = [row('Sticker | C', 'Sticker', 0.06, 9000), row('Case Z', 'Base Grade Container', 0.5, -20),
  row('Drop', 'Base Grade Container', 0, null, {pl: 0.4, value: {price: 0.4, source: 'skinport'}, value_total: 0.4}),
  row('Flat', 'Classified Rifle', 5, 0), row('Up', 'Classified Rifle', 5, 10)];
const um = pfPanelModel(U, 'skinport', null);
assert.deepStrictEqual(um.roi.under.map(r => [r.market_hash_name, r.pct]), [['Sticker | C', 9000], ['Case Z', -20], ['Drop', null]]);
assert.deepStrictEqual(um.roi.top.map(r => r.market_hash_name), ['Up', 'Flat']);
assert.strictEqual(um.roi.skipped, 1);
assert.deepStrictEqual(pfPanelModel(U, 'skinport', 'Stickers').roi.under.map(r => r.market_hash_name), ['Sticker | C']);

assert.strictEqual(pfReturnTone(null), 'none');
assert.strictEqual(pfReturnTone(1.5), 'flat');
assert.strictEqual(pfReturnTone(-45), 'down3');

// Slice 11 fix: the holdings table's money columns are all PER COPY. A qty-2
// Kilowatt Case at £0.44 each shows £0.40 each after Skinport's 8% (was £0.80,
// the total for both copies, beside a per-copy value).
const kw = {market_hash_name: 'Kilowatt Case', quantity: 2, value: {price: 0.44, currency: 'GBP', source: 'skinport'},
  net_each: 0.40, value_total: 0.88, net_total: 0.80, buy_price: 0.30, buy_currency: 'GBP', invested: 0.60, pl: 0.20, pct: 33.33};
const kc = pfHoldingCells(kw, 'GBP');
assert.strictEqual(kc.valueEach, '£0.44');
assert.strictEqual(kc.afterFeesEach, '£0.40');
assert.strictEqual(kc.plTotal, '+£0.20');
// Valued in dollars (a DMarket view): the cells say $, never £.
const usd = pfHoldingCells(Object.assign({}, kw, {value: {price: 0.52, currency: 'USD', source: 'dmarket'}, net_each: null, net_total: null, pl: null, pct: null}), 'USD');
assert.deepStrictEqual([usd.valueEach, usd.afterFeesEach, usd.plTotal], ['$0.52', '—', '—']);
assert.deepStrictEqual(pfHoldingCells({quantity: 1, value: null}, 'GBP').valueEach, null);
assert.strictEqual(usd.original, null);
// Slice 12: converted from dollars, the cell keeps the marketplace's own figure.
const fxv = {rate: 0.746, date: '2026-09-18', source: 'ECB', stale: false, base: 'USD', to: 'GBP', label: '$1 = £0.7460 (ECB, 2026-09-18)'};
const conv = pfHoldingCells(Object.assign({}, kw, {value: {price: 12.03, currency: 'GBP', original_price: 16.12, original_currency: 'USD', fx: fxv}, net_each: 10.82}), 'GBP');
assert.deepStrictEqual([conv.valueEach, conv.afterFeesEach, conv.original], ['£12.03', '£10.82', '$16.12']);
// The line under the hero: the rate and its date, and "old" when it is stale.
assert.strictEqual(pfFxLine(null), null);
assert.strictEqual(pfFxLine({fx: fxv, source_label: 'DMarket'}),
  'DMarket quotes in USD: converted at $1 = £0.7460 (ECB, 2026-09-18), from Frankfurter.');
assert.strictEqual(pfFxLine({fx: Object.assign({}, fxv, {stale: true}), source_label: 'DMarket'}),
  'DMarket quotes in USD: converted at $1 = £0.7460 (ECB, 2026-09-18), from Frankfurter. That rate is old (flagged).');

// Slice 11: the marketplace switch keeps a saved choice only while it is still offered.
const SRC = [{id: 'skinport', title: 'Skinport'}, {id: 'dmarket', title: 'DMarket'}];
assert.strictEqual(pfSourceChoice(SRC, 'dmarket'), 'dmarket');
assert.strictEqual(pfSourceChoice(SRC, 'csfloat'), 'skinport');
assert.strictEqual(pfSourceChoice(SRC, null), 'skinport');
assert.strictEqual(pfSourceChoice([], 'dmarket'), 'skinport');
// v1.2 (Q3): the switch offers only sources with prices; the strip lists every source with its state.
const SRC2 = [{id: 'skinport', title: 'Skinport', has_prices: false}, {id: 'dmarket', title: 'DMarket', has_prices: true},
  {id: 'waxpeer', title: 'Waxpeer', has_prices: true}];
assert.deepStrictEqual(pfSwitchSources(SRC2).map(s => s.id), ['dmarket', 'waxpeer']);
assert.strictEqual(pfSourceChoice(SRC2, 'waxpeer'), 'waxpeer');
assert.strictEqual(pfSourceChoice(SRC2, 'skinport'), 'dmarket');          // a saved choice with no prices: the first that has
assert.strictEqual(pfSourceChoice(SRC2.map(s => ({...s, has_prices: false})), null), 'skinport');   // none has: the first
assert.strictEqual(agoText(30), 'just now');
assert.strictEqual(agoText(5 * 60), '5 min ago');
assert.strictEqual(agoText(3 * 3600 + 60), '3 h ago');
assert.strictEqual(agoText(2 * 86400), '2 days ago');
const NOW = 1790000000;
const strip = pfSourceStrip([
  {id: 'skinport', title: 'Skinport', state: 'ok', last_at: NOW - 600, fix: null},
  {id: 'dmarket', title: 'DMarket', state: 'no_key', fix: 'Add a DMarket key in Settings.'},
  {id: 'waxpeer', title: 'Waxpeer', state: 'waiting', waiting: {clock: '14:20', why: 'HTTP 429: Waxpeer sent Retry-After 600s'}, fix: 'x'},
  {id: 'csf', title: 'Elsewhere', state: 'never_fetched', fix: 'Pick Elsewhere and tap Update prices.'},
  {id: 'steam', title: 'Steam Market', state: 'not_set_up', fix: 'Not set up yet.'},
  {id: 'zz', title: 'Off one', state: 'off', fix: 'Turned off.'},
  {id: 'p', title: 'Problem', state: 'ok', last_at: NOW - 7200, problem: {title: 'Offline', fix: 'Check the connection.'}},
], 'skinport', NOW);
assert.deepStrictEqual(strip.map(r => [r.label, r.cls]), [['prices', 'ok'], ['no key', 'warn'], ['waiting until 14:20', 'warn'],
  ['not read yet', 'none'], ['not set up yet', 'none'], ['off', 'bad'], ['prices', 'warn']]);
assert.strictEqual(strip[0].detail, 'read 10 min ago');
assert.strictEqual(strip[0].current, true);
assert.strictEqual(strip[1].fix, 'Add a DMarket key in Settings.');
assert.deepStrictEqual(strip[1].action, {goto: 'settings', text: 'Settings'});
assert.strictEqual(strip[2].detail, 'HTTP 429: Waxpeer sent Retry-After 600s');
assert.deepStrictEqual(strip[3].action, {fetch: 'csf', text: 'Fetch now'});
assert.strictEqual(strip[4].action, null);
assert.strictEqual(strip[6].detail, 'read 2 h ago · last try: Offline');
assert.strictEqual(strip[6].fix, 'Check the connection.');

// v1.2 step 3: Steam's row. It is read by itself (no Fetch now), shows "off"
// with a Turn back on button after refusals, and "waiting" in Conserve.
const sstrip = pfSourceStrip([
  {id: 'steam', title: 'Steam Market', state: 'never_fetched', fix: 'Read by itself.'},
  {id: 'steam', title: 'Steam Market', state: 'off', off: {at: NOW, why: 'Steam refused 3 price reads in a row.'}, fix: 'x'},
  {id: 'steam', title: 'Steam Market', state: 'off', off: null, fix: 'Steam-off, set by you.'},
  {id: 'steam', title: 'Steam Market', state: 'waiting', waiting: {until: null, clock: null, why: 'Conserve.'}, fix: 'y'},
], 'skinport', NOW);
assert.strictEqual(sstrip[0].action, null);
assert.deepStrictEqual(sstrip[1].action, {resume: 'steam', text: 'Turn back on'});
assert.strictEqual(sstrip[2].action, null);
assert.strictEqual(sstrip[3].label, 'waiting');

// v1.2 step 4: the item window's per-marketplace table. Priced rows first,
// best after fees first and marked; missing sources listed with the reason.
const pt = pfPriceTable({currency: 'GBP', best: 'dmarket', sources: [
  {source: 'skinport', title: 'Skinport', price: 14, currency: 'GBP', basis: 'Skinport 7-day sale median', read_at: NOW - 600,
   net_each: 12.88, pl: 2.76, pct: 12, flags: [], best: false, documented: true},
  {source: 'dmarket', title: 'DMarket', price: 14.92, currency: 'GBP', original_price: 20, original_currency: 'USD',
   fx: {rate: 0.746, label: '$1 = £0.746 (ECB, 1 Oct)'}, basis: 'DMarket lowest ask', read_at: NOW - 1200,
   net_each: 13.43, pl: 3.86, pct: 16.78, flags: [{id: 1, kind: 'price', reason: 'Price looks wrong'}], best: true, documented: true},
  {source: 'waxpeer', title: 'Waxpeer', price: null, missing: 'Waxpeer prices have not been read yet.', best: false, documented: true},
  {source: 'steam', title: 'Steam Market', price: 15, currency: 'GBP', basis: 'Steam Market 24-hour sale median', read_at: NOW - 3600,
   net_each: null, pl: null, note: 'No fee.', flags: [], best: false, documented: false},
]}, NOW);
assert.deepStrictEqual(pt.priced.map(r => r.source), ['dmarket', 'skinport', 'steam']);
assert.strictEqual(pt.priced[0].best, true);
assert.strictEqual(pt.priced[0].price, '£14.92');
assert.strictEqual(pt.priced[0].sub, '$20.00 at $1 = £0.746 (ECB, 1 Oct)');
assert.strictEqual(pt.priced[0].net, '£13.43');
assert.strictEqual(pt.priced[0].pl, '+£3.86');
assert.strictEqual(pt.priced[0].flagged, 1);
assert.strictEqual(pt.priced[0].when, 'DMarket lowest ask · read 20 min ago');
assert.strictEqual(pt.priced[2].net, '—');
assert.strictEqual(pt.priced[2].note, 'No fee.');
assert.strictEqual(pt.priced[2].undocumented, true);
assert.deepStrictEqual(pt.missing, [{source: 'waxpeer', title: 'Waxpeer', why: 'Waxpeer prices have not been read yet.'}]);
assert.strictEqual(pfPriceTable({sources: []}, NOW).priced.length, 0);

// Slice 9c: the Best returns footnote names fees only when there is a fee model.
assert.strictEqual(pfReturnsNote({source_label: 'Skinport', net_total: 10}),
  'After Skinport’s fees, the same prices as the panel.');
assert.strictEqual(pfReturnsNote({source_label: 'Waxpeer', net_total: null, valued: 3}),
  'Waxpeer’s fee isn’t known (check your Waxpeer key in Settings to read your account’s fee), so there is no after-fees value and no returns to list.');
assert.strictEqual(pfReturnsNote({source_label: 'Waxpeer', net_total: 8.5, fee_basis: 'account'}),
  'After your Waxpeer account’s fee, the same prices as the panel.');

// Slice 9c: the collapsed Older sales list's header.
assert.strictEqual(olderSalesHead({count: 0, totals: []}), null);
assert.strictEqual(olderSalesHead({count: 1, totals: [{currency: 'GBP', amount: 0.99}]}),
  'Older sales (1) · £0.99 paid out');
assert.strictEqual(olderSalesHead({count: 130, totals: [{currency: 'EUR', amount: 2}, {currency: 'GBP', amount: 1234.5}]}),
  'Older sales (130) · €2.00 + £1,234.50 paid out');

// v1.1: every Unboxings tab's six ribbons; unknown costs are counted, never dropped,
// and the marketplace that priced the values is named.
const UB = {tab: 'cases', currency: 'GBP', source_label: 'Skinport', parts_unknown: 1, ribbons: {
  spent: {amount: 3.35, unknown: 1}, opened: {count: 3}, average: {amount: 1.68, of: 2},
  value: {value_total: 9, net_total: 8.28, items: 3, not_held: 0, no_price: 0},
  pl: {amount: 2.17, items: 2, cost_unknown: 1, no_value: 0}, roi: {pct: 64.78, cost: 3.35}}};
assert.deepStrictEqual(unboxRibbons(UB), [
  {key: 'spent', title: 'Total spent', value: '£3.35', cls: '', sub: 'known costs only; 1 part unknown · 1 opening cost unknown'},
  {key: 'opened', title: 'Opened', value: '3', cls: '', sub: ''},
  {key: 'average', title: 'Average cost each', value: '£1.68', cls: '', sub: 'of 2 with a known cost'},
  {key: 'value', title: 'Value now · Skinport', value: '£9.00', cls: '', sub: '£8.28 after fees · 3 items'},
  {key: 'pl', title: 'P/L after Skinport’s fees', value: '+£2.17', cls: 'pos', sub: 'on 2 items · 1 cost unknown'},
  {key: 'roi', title: 'ROI', value: '+64.8%', cls: 'pos', sub: 'on £3.35 of costs'}]);
const UB0 = {tab: 'tokens', currency: 'GBP', source_label: 'Waxpeer', ribbons: {
  spent: {amount: 0, unknown: 0}, opened: {count: 1}, average: {amount: null, of: 0},
  value: {value_total: 0, net_total: null, items: 0, not_held: 1, no_price: 0},
  pl: {amount: null, items: 0, cost_unknown: 0, no_value: 1}, roi: {pct: null, cost: 0}}};
assert.deepStrictEqual(unboxRibbons(UB0).map(r => [r.title, r.value, r.sub]), [
  ['Total spent', '£0.00', ''],
  ['Redeemed', '1', ''],
  ['Average cost each', '—', 'no known costs yet'],
  ['Value now · Waxpeer', '£0.00', '1 no longer held'],
  ['P/L after Waxpeer’s fees', '—', '1 item with no value after fees'],
  ['ROI', '—', 'needs a cost and a value after fees']]);
assert.strictEqual(unboxRibbons({...UB0, tab: 'tradeups'})[1].title, 'Trade-ups');
// v1.1.1 (owner): "Total spent" says it counts known costs only, with how many parts are unknown.
assert.strictEqual(unboxRibbons({...UB, parts_unknown: 3, ribbons: {...UB.ribbons, spent: {amount: 3.35, unknown: 0}}})[0].sub,
  'known costs only; 3 parts unknown');
assert.strictEqual(unboxRibbons({...UB, tab: 'tradeups', parts_unknown: 0})[0].sub, 'known costs only; 1 cost unknown');

// v1.1.1 (owner): withdrawn proposals are kept and shown, with a count.
assert.strictEqual(withdrawnHead([]), null);
assert.strictEqual(withdrawnHead(undefined), null);
assert.strictEqual(withdrawnHead([{id: 1}, {id: 2}]), 'Withdrawn (2): these no longer apply to what you hold');

// Slice 12b: the price-history chart's pure model (hand-written SVG).
assert.deepStrictEqual(niceTicks(0, 10, 5), [0, 2, 4, 6, 8, 10]);
assert.deepStrictEqual(niceTicks(9.7, 13.2, 4), [9, 10, 11, 12, 13, 14]);
assert.deepStrictEqual(niceTicks(5, 5, 4), [4, 4.5, 5, 5.5, 6]);       // a flat line still gets a scale
const CP = [{day: '2026-09-01', price: 10}, {day: '2026-09-02', price: 12, flagged: true, flag_reason: 'x'},
  {day: '2026-09-05', price: 11}];
const cm = chartModel(CP, {width: 300, height: 150, padL: 40, padR: 10, padT: 10, padB: 20, key: 'price'});
assert.strictEqual(cm.empty, false);
assert.deepStrictEqual(cm.pts.map(p => p.x), [40, 102.5, 290]);        // x by date: a 3-day gap is wider
assert.strictEqual(cm.pts[0].y > cm.pts[1].y, true);                   // higher price = higher on screen
assert.strictEqual(cm.yTicks[0].v, 10);
assert.strictEqual(cm.yTicks[cm.yTicks.length - 1].v, 12);
assert.ok(cm.yTicks.every(t => t.y >= 10 && t.y <= 130));
assert.ok(cm.line.startsWith('M40.0,') && cm.line.split('L').length === 3);
assert.ok(cm.area.endsWith('Z'));
assert.deepStrictEqual(cm.flagged.map(p => p.i), [1]);
assert.strictEqual(cm.nearest(0), 0);
assert.strictEqual(cm.nearest(110), 1);
assert.strictEqual(cm.nearest(250), 2);
assert.strictEqual(cm.nearest(999), 2);
assert.ok(cm.xTicks.length >= 2 && cm.xTicks.length <= 6 && cm.xTicks[0].label === '1 Sep');
assert.strictEqual(chartModel([], {width: 300, height: 150}).empty, true);
const one = chartModel([{day: '2026-09-01', price: 5}], {width: 300, height: 150, padL: 40, padR: 10, padT: 10, padB: 20, key: 'price'});
assert.strictEqual(one.pts[0].x, 165);                                 // one point sits in the middle
// The tooltip says the day, the value, and a flag in words.
assert.deepStrictEqual(chartTip({day: '2026-09-02', price: 12, min: 11, max: 13, count: 3, basis: 'Skinport lowest ask',
  flagged: true, flag_reason: 'Price looks wrong'}, 'GBP'),
  {title: '2 Sep 2026', value: '£12.00', lines: ['Skinport lowest ask · low £11.00, high £13.00 (3 reads)', 'Flagged: Price looks wrong']});
assert.deepStrictEqual(chartTip({day: '2026-09-03', value: 25, valued: 2, of: 3, carried: 1, flagged: 0}, 'GBP'),
  {title: '3 Sep 2026', value: '£25.00', lines: ['2 of 3 holdings valued · 1 at an earlier day’s price']});
assert.deepStrictEqual(chartTip({day: '2026-09-03', price: 15, original: {price: 20, currency: 'USD'}}, 'GBP').lines,
  ['$20.00 before conversion']);
// v1.1: the tooltip names the marketplace that priced the day, and which day's rate converted it.
assert.deepStrictEqual(chartTip({day: '2026-09-02', price: 12, basis: 'Skinport 7-day sale median', market: 'Skinport'}, 'GBP').lines,
  ['Skinport · 7-day sale median']);
assert.deepStrictEqual(chartTip({day: '2026-09-03', value: 25, valued: 3, of: 3, carried: 0, flagged: 0, market: 'Skinport'}, 'GBP').lines,
  ['Skinport prices · what you own today at that day’s prices', '3 of 3 holdings valued']);
assert.deepStrictEqual(chartTip({day: '2026-09-03', price: 15, basis: 'DMarket lowest ask', market: 'DMarket',
  original: {price: 20, currency: 'USD'}, fx_day: '2026-09-02'}, 'GBP').lines,
  ['DMarket · lowest ask', '$20.00 before conversion, at the rate of 2 Sep 2026']);
assert.deepStrictEqual(chartTip({day: '2026-09-03', price: 15, original: {price: 20, currency: 'USD'}, fx_day: null}, 'GBP').lines,
  ['$20.00 before conversion, at today’s rate (none stored for that day)']);
// v1.2 step 5: one line per marketplace on one axis, a legend entry each, colour by source (never by rank).
const LS = [{source: 'steam', market: 'Steam Market', slot: 3, points: [{day: '2026-09-01', price: 10}, {day: '2026-09-03', price: 14}]},
  {source: 'dmarket', market: 'DMarket', slot: 1, points: [{day: '2026-09-02', price: 12}]}];
const lm = chartLines(LS, {width: 300, height: 150, padL: 40, padR: 10, padT: 10, padB: 20});
assert.strictEqual(lm.empty, false);
assert.deepStrictEqual(lm.legend.map(l => [l.source, l.label, l.slot]), [['steam', 'Steam Market', 3], ['dmarket', 'DMarket', 1]]);
assert.deepStrictEqual(lm.days, ['2026-09-01', '2026-09-02', '2026-09-03']);       // every day of every line
assert.deepStrictEqual(lm.lines[0].pts.map(q => q.x), [40, 290]);                // shared x by date
assert.strictEqual(lm.lines[1].pts[0].x, 165);
assert.strictEqual(lm.yTicks[0].v, 10);                                          // one shared y axis
assert.strictEqual(lm.yTicks[lm.yTicks.length - 1].v, 14);
assert.strictEqual(lm.nearest(160), 1);
// Hovering a day lists each line's price that day, naming its source; a line with no price that day says so.
assert.deepStrictEqual(lm.at(1).map(r => [r.market, r.p ? r.p.price : null]), [['Steam Market', null], ['DMarket', 12]]);
assert.strictEqual(chartLines([], {width: 300, height: 150}).empty, true);
assert.strictEqual(chartLines([{source: 'x', market: 'X', slot: 0, points: []}], {width: 300, height: 150}).empty, true);
// The per-marketplace table: Steam's price is wallet credit only, never "best after fees".
const wt = pfPriceTable({sources: [{source: 'steam', title: 'Steam Market', price: 12, currency: 'GBP', net_each: 10.4,
  wallet_only: true, note: "Steam wallet credit only (can't be withdrawn).", flags: []}]}, 0);
assert.strictEqual(wt.priced[0].walletOnly, true);
assert.strictEqual(wt.priced[0].best, false);
// The CSV import preview's summary line.
assert.strictEqual(importSummary({ok: 2, check: 1, same: 0, problem: 3}),
  '3 will be proposed (1 to check) · 3 can’t be used: see why');
assert.strictEqual(importSummary({ok: 0, check: 0, same: 2, problem: 0}), 'Nothing to propose · 2 already have that cost');

// v1.2 (Q2): the search box. Name, skin, wear and category; case and accents
// ignored; every word must match somewhere; used with the category filter.
const sr = [
  {id: 1, market_hash_name: 'AK-47 | Redline (Field-Tested)', exterior: 'Field-Tested', type: 'Classified Rifle'},
  {id: 2, market_hash_name: '★ Karambit | Fade (Factory New)', exterior: 'Factory New', type: '★ Covert Knife'},
  {id: 3, market_hash_name: 'Sticker | Café Crew (Holo)', type: 'High Grade Sticker'},
  {id: 4, market_hash_name: 'Recoil Case', type: 'Base Grade Container'},
  {id: 5, market_hash_name: 'AWP | Asiimov (Field-Tested)', exterior: 'Field-Tested', type: 'Covert Sniper Rifle'},
];
const ids = (o) => pfFilterRows(sr, o).map(h => h.id);
assert.deepStrictEqual(ids({}), [1, 2, 3, 4, 5]);                      // nothing typed: everything
assert.deepStrictEqual(ids({q: '  '}), [1, 2, 3, 4, 5]);
assert.deepStrictEqual(ids({q: 'redline'}), [1]);                      // the skin
assert.deepStrictEqual(ids({q: 'REDLINE'}), [1]);                      // case ignored
assert.deepStrictEqual(ids({q: 'field-tested'}), [1, 5]);              // the wear
assert.deepStrictEqual(ids({q: 'field tested'}), [1, 5]);              // words in any form
assert.deepStrictEqual(ids({q: 'cafe'}), [3]);                         // accents ignored (Café)
assert.deepStrictEqual(ids({q: 'café'}), [3]);
assert.deepStrictEqual(ids({q: 'knives'}), [2]);                       // the category
assert.deepStrictEqual(ids({q: 'cases'}), [4]);
assert.deepStrictEqual(ids({q: 'ak redline'}), [1]);                   // every word must match
assert.deepStrictEqual(ids({q: 'ak asiimov'}), []);
assert.deepStrictEqual(ids({q: 'field', cat: 'Skins'}), [1, 5]);      // with the category filter
assert.deepStrictEqual(ids({q: 'fade', cat: 'Skins'}), []);
assert.deepStrictEqual(ids({cat: 'all'}), [1, 2, 3, 4, 5]);
assert.deepStrictEqual(ids({cat: 'Stickers'}), [3]);
assert.deepStrictEqual(pfFilterRows(null, {q: 'x'}), []);
// Rows that are not holdings (an Unboxings drop, a change) search on whatever names they carry.
assert.deepStrictEqual(pfFilterRows([{name: 'Glock-18 | Fade (Minimal Wear)'}, {item: 'Revolution Case'}], {q: 'revolution'}),
  [{item: 'Revolution Case'}]);
assert.strictEqual(pfFilterRows([{name: 'Sticker | Foo'}, {name: 'Recoil Case'}], {q: 'stickers'}).length, 1);   // a change's category
assert.strictEqual(pfSearchKey('  Café  CREW ').join(' '), 'cafe crew');

// v1.2 step 6: a holding's marketplace tag and bought date; search finds it.
assert.deepStrictEqual(pfBoughtTags({bought: [{source: 'skinport', title: 'Skinport', at: 1789041600}]}),
  [{source: 'skinport', text: 'Skinport · 10 Sep 2026'}]);
assert.deepStrictEqual(pfBoughtTags({}), []);
assert.strictEqual(pfFilterRows([{market_hash_name: 'Kilowatt Case', bought: [{source: 'skinport', title: 'Skinport', at: 1}]},
  {market_hash_name: 'Fracture Case'}], {q: 'skinport'}).length, 1);
// v1.2 step 7: CSFloat's fee shown as you type the price (2%, rounded up to the cent, as fees.py).
assert.deepStrictEqual(csfloatFee(10, 2), {fee: 0.2, net: 9.8});
assert.deepStrictEqual(csfloatFee(0.33, 2), {fee: 0.01, net: 0.32});
assert.strictEqual(csfloatFee('', 2), null);

// v1.3.0 (the owner's decision 3): the phone book. Alphabetical by item name, case
// and accents ignored, a leading ★ / StatTrak sign skipped for the letter;
// anything that does not start with a letter goes under '#', listed last.
assert.strictEqual(pbLetter('★ Karambit | Fade'), 'K');
assert.strictEqual(pbLetter('éclair'), 'E');
assert.strictEqual(pbLetter('9mm thing'), '#');
assert.strictEqual(pbLetter(''), '#');
const pb = phoneBook([{name: 'kilowatt Case'}, {name: 'AK-47 | Redline'}, {name: '★ Bayonet'}, {name: 'AWP | Asiimov'},
  {name: '2024 Pin'}, {name: 'Fracture Case'}]);
assert.deepStrictEqual(pb.map(s => [s.letter, s.rows.map(r => r.name)]),
  [['A', ['AK-47 | Redline', 'AWP | Asiimov']], ['B', ['★ Bayonet']], ['F', ['Fracture Case']],
   ['K', ['kilowatt Case']], ['#', ['2024 Pin']]]);
assert.deepStrictEqual(phoneBook([{item: 'Zeus'}], r => r.item).map(s => s.letter), ['Z']);
assert.deepStrictEqual(phoneBook(null), []);
// v1.3.0: a holding's confirmed origins as tags; search finds them.
assert.deepStrictEqual(pfOriginTags({came_from: [{kind: 'unboxed', label: 'Unboxed (case)', n: 2}, {kind: 'drop', label: 'Drop', n: 1}]}),
  [{kind: 'unboxed', text: 'Unboxed (case) ×2'}, {kind: 'drop', text: 'Drop'}]);
assert.deepStrictEqual(pfOriginTags({}), []);
assert.strictEqual(pfFilterRows([{market_hash_name: 'P250 | Sand Dune', came_from: [{kind: 'unboxed', label: 'Unboxed (case)', n: 1}]},
  {market_hash_name: 'P250 | Muertos'}], {q: 'unboxed'}).length, 1);

// v1.4: the sparkline in each skin row: geometry and % change over 7/30/90 days.
{
  const { sparkModel, pfSortRows, pfFloatText, pfDetailGroups } = require('../web/js/model.js');
  const ser = [['2026-09-01', 10], ['2026-09-25', 8], ['2026-09-28', 9], ['2026-10-02', 12]];
  const s7 = sparkModel(ser, 7, '2026-10-02', 60, 20);
  assert.strictEqual(s7.n, 2);                         // 26 Sep .. 2 Oct: 28 Sep and 2 Oct
  assert.strictEqual(s7.pct, 33.33);                   // 9 -> 12
  assert.strictEqual(s7.trend, 'up');
  assert.strictEqual(s7.path, 'M0,20 L60,0');
  assert.deepStrictEqual(s7.dot, [60, 0]);
  const s30 = sparkModel(ser, 30, '2026-10-02', 60, 20);
  assert.strictEqual(s30.n, 3);                        // 1 Sep is outside 30 days
  assert.strictEqual(s30.pct, 50);                     // 8 -> 12
  assert.strictEqual(s30.path, 'M0,20 L25.7,15 L60,0'); // spread by date: 25 Sep, 28 Sep, 2 Oct
  const s90 = sparkModel(ser, 90, '2026-10-02', 60, 20);
  assert.strictEqual(s90.pct, 20);
  assert.strictEqual(sparkModel([['2026-10-02', 5], ['2026-10-01', 5]].reverse(), 7, '2026-10-02', 60, 20).trend, 'flat');
  assert.strictEqual(sparkModel([['2026-09-30', 5], ['2026-10-02', 4]], 7, '2026-10-02', 60, 20).trend, 'down');
  const one = sparkModel([['2026-10-02', 5]], 7, '2026-10-02', 60, 20);
  assert.strictEqual(one.pct, null); assert.strictEqual(one.trend, 'none'); assert.strictEqual(one.n, 1);
  assert.deepStrictEqual(sparkModel(null, 7, '2026-10-02', 60, 20), {n: 0, path: '', pct: null, trend: 'none', last: null, dot: null});
  // a price of 0 at the start: no % (never Infinity)
  assert.strictEqual(sparkModel([['2026-10-01', 0], ['2026-10-02', 3]], 7, '2026-10-02', 60, 20).pct, null);

  const rows = [
    {market_hash_name: 'B', value_total: 5, value: {price: 5}, pl: 1, purchased: {at: 200}, float: 0.3},
    {market_hash_name: 'A', value_total: 50, value: {price: 25}, pl: -3, purchased: null, float: null},
    {market_hash_name: 'C', value_total: null, value: null, pl: null, purchased: {at: 100}, float: 0.01},
  ];
  const names = r => r.map(x => x.market_hash_name).join('');
  assert.strictEqual(names(pfSortRows(rows, 'value')), 'ABC');
  assert.strictEqual(names(pfSortRows(rows, 'price')), 'ABC');
  assert.strictEqual(names(pfSortRows(rows, 'pl')), 'BAC');
  assert.strictEqual(names(pfSortRows(rows, 'change', {A: -2, B: 7})), 'BAC');   // no history last
  assert.strictEqual(names(pfSortRows(rows, 'date')), 'BCA');                    // newest first, none last
  assert.strictEqual(names(pfSortRows(rows, 'float')), 'CBA');                   // lowest float first
  assert.strictEqual(names(pfSortRows(rows, 'name')), 'ABC');
  assert.strictEqual(names(pfSortRows(rows, 'nonsense')), 'ABC');               // falls back to value
  assert.strictEqual(rows[0].market_hash_name, 'B');                             // not sorted in place

  assert.deepStrictEqual(pfFloatText({float: 0.25123, exterior: 'Field-Tested'}), {text: '0.2512', note: null});
  assert.deepStrictEqual(pfFloatText({floats: [0.09, 0.12], quantity: 2, exterior: 'Minimal Wear'}),
    {text: '0.0900–0.1200', note: '2 copies'});
  assert.deepStrictEqual(pfFloatText({floats: [], exterior: 'Factory New'}),
    {text: 'Factory New', note: 'float not available'});
  assert.deepStrictEqual(pfFloatText({floats: []}), {text: null, note: null});    // a case: no wear at all

  const g = pfDetailGroups({steamid: '7', asset_ids: ['1', '2'], came_from: [{kind: 'drop', label: 'Drop', n: 1}],
    bought: [{title: 'Skinport', at: 0}], flags: [{kind: 'price', reason: 'odd'}], in_storage: 1,
    value: {basis: 'Skinport lowest ask'}, fee: {basis: 'Skinport 8%'}, paint_seed: null}, {account: 'Main'});
  assert.deepStrictEqual(g.map(x => x.title), ['Value', 'Origin & purchase', 'Flags & checks', 'Technical']);
  assert.ok(g[3].rows.some(r => r[0] === 'Asset ids' && r[1] === '1, 2'));
  assert.ok(g[1].rows.some(r => r[0] === 'Account' && r[1] === 'Main'));
  assert.ok(g[2].rows.some(r => r[1].includes('odd')));
  assert.ok(!g[3].rows.some(r => r[0].startsWith('Pattern')));                    // no patterns, no row

  // Phase 7: a holding's patterns (Pattern Template, or a charm's pattern from
  // the workbook) show in the item window and can be searched for.
  const onePattern = pfDetailGroups({steamid: '7', patterns: [661]}, {});
  assert.ok(onePattern.find(x => x.title === 'Technical').rows.some(r => r[0] === 'Pattern' && r[1] === '661'));
  const manyPatterns = pfDetailGroups({steamid: '7', patterns: [649, 2677, 70415]}, {});
  assert.ok(manyPatterns.find(x => x.title === 'Technical').rows
    .some(r => r[0] === 'Patterns' && r[1] === '649, 2677, 70415'));
  const {pfSearchText: searchText} = require('../web/js/model.js');
  assert.ok(searchText({market_hash_name: 'Charm | Disco MAC', patterns: [70415]}).split(' ').includes('70415'));
  assert.ok(!searchText({market_hash_name: 'Charm | Disco MAC'}).includes('70415'));
}

// v1.4.1 (owner): the item window's top figures come from the same
// /api/holding/prices read as its table; the list's copy only while loading.
{
  const {itemLead} = require('../web/js/model.js');
  const listH = {id: 4, market_hash_name: 'AK', quantity: 1, buy_price: 10, buy_currency: 'GBP', cost_state: 'set',
    float: 0.3, floats: [0.3], purchased: {at: 1, how: 'old'}, value: {price: 12, currency: 'GBP'}, net_each: 11,
    pl: 1, pct: 10, value_total: 12, flags: []};
  const loading = itemLead(listH, null, 'skinport');
  assert.strictEqual(loading.loading, true);
  assert.strictEqual(loading.h.value.price, 12);                     // the list's figures meanwhile
  assert.strictEqual(loading.spark, null);
  const d = {quantity: 2, currency: 'GBP', holding: {quantity: 2, buy_price: 9, buy_currency: 'GBP', cost_state: 'set',
      float: null, floats: [0.1, 0.2], exterior: 'Field-Tested', purchased: {at: 5, how: 'Skinport'}},
    sources: [
      {source: 'skinport', price: 15, currency: 'GBP', net_each: 13.8, net_total: 27.6, pl: 9.6, pct: 53.33,
        original_price: null, original_currency: null, corrected: false},
      {source: 'dmarket', price: 14.92, currency: 'GBP', net_each: 13.43, net_total: 26.86, pl: 8.86, pct: 49.22,
        original_price: 20, original_currency: 'USD', corrected: false},
      {source: 'waxpeer', price: null, currency: 'GBP', net_each: null, pl: null, pct: null}],
    spark: {until: '2026-10-02', series: {skinport: [['2026-10-01', 14], ['2026-10-02', 15]]}}};
  const sp = itemLead(listH, d, 'skinport');
  assert.strictEqual(sp.loading, false);
  assert.deepStrictEqual([sp.h.value.price, sp.h.net_each, sp.h.pl, sp.h.pct, sp.h.quantity, sp.h.buy_price],
    [15, 13.8, 9.6, 53.33, 2, 9]);
  assert.deepStrictEqual([sp.h.floats, sp.h.float, sp.h.purchased.how], [[0.1, 0.2], null, 'Skinport']);
  assert.strictEqual(sp.h.value_total, 30);
  assert.deepStrictEqual(sp.spark, {until: '2026-10-02', series: [['2026-10-01', 14], ['2026-10-02', 15]]});
  assert.strictEqual(sp.h.market_hash_name, 'AK');                   // identity stays the list's
  const dm = itemLead(listH, d, 'dmarket');                          // switching marketplace: same read
  assert.deepStrictEqual([dm.h.value.price, dm.h.value.original_price, dm.h.value.original_currency, dm.h.pl],
    [14.92, 20, 'USD', 8.86]);
  assert.deepStrictEqual(dm.spark, {until: '2026-10-02', series: []});
  const wx = itemLead(listH, d, 'waxpeer');                          // no price there: no stale list price
  assert.deepStrictEqual([wx.h.value, wx.h.net_each, wx.h.pl], [null, null, null]);
  assert.strictEqual(itemLead(listH, d, 'nope').h.value, null);
  // Best price (final audit 2026-10-11): /api/holding/prices names the winner
  // in d.best and has no 'best' row, so the header said "no price".
  const bp = itemLead(listH, Object.assign({}, d, {best: 'skinport'}), 'best');
  assert.deepStrictEqual([bp.h.value.price, bp.h.net_each, bp.h.pl, bp.h.value_total], [15, 13.8, 9.6, 30]);
  assert.deepStrictEqual(bp.spark.series, [['2026-10-01', 14], ['2026-10-02', 15]]);
  assert.strictEqual(itemLead(listH, Object.assign({}, d, {best: null}), 'best').h.value, null);   // priced nowhere
  // 19 Nov 2026: an item the primary has no price for opens on the marketplace that priced it, and says why
  const {itemOpenSource, itemOpenTitle} = require('../web/js/model.js');
  const filledH = {value: {price: 0.24, source: 'waxpeer', fallback: true, primary_label: 'CSFloat', basis: 'Not on CSFloat · Waxpeer price'}};
  assert.strictEqual(itemOpenSource(filledH, 'csfloat'), 'waxpeer');
  assert.strictEqual(itemOpenSource({value: {price: 1, source: 'csfloat'}}, 'csfloat'), 'csfloat');
  assert.strictEqual(itemOpenSource({value: null}, 'csfloat'), 'csfloat');
  const wd = {sources: [{source: 'waxpeer', title: 'Waxpeer', price: 0.24}, {source: 'csfloat', title: 'CSFloat', price: null}]};
  assert.strictEqual(itemOpenTitle(filledH, wd, 'waxpeer'), 'Waxpeer (CSFloat has no price)');
  assert.strictEqual(itemOpenTitle(filledH, wd, 'csfloat'), 'CSFloat');          // switched back to the primary: plain
  assert.strictEqual(itemOpenTitle({value: {source: 'csfloat'}}, wd, 'csfloat'), 'CSFloat');
  const {itemSourceTitle} = require('../web/js/model.js');
  const titled = {best: 'dmarket', sources: [{source: 'skinport', title: 'Skinport'}, {source: 'dmarket', title: 'DMarket'}]};
  assert.strictEqual(itemSourceTitle(titled, 'best'), 'Best price (DMarket)');
  assert.strictEqual(itemSourceTitle({best: null, sources: []}, 'best'), 'Best price');
  assert.strictEqual(itemSourceTitle(null, 'best'), 'Best price');
  assert.strictEqual(itemSourceTitle(titled, 'skinport'), 'Skinport');
}

// ── Phase U (2026-10-12): the first screen ──────────────────────────────
{
  const U = require('../web/js/model.js');
  // x labels never bunch up: closer than the gap to the one before is dropped, the last stays
  const X = {0: 0, 1: 10, 2: 150, 3: 230, 4: 240};
  assert.deepStrictEqual(U.spacedTicks([0, 1, 2, 3, 4], i => X[i], 64), [0, 2, 4]);
  assert.deepStrictEqual(U.spacedTicks([0, 2, 4], i => X[i], 0), [0, 2, 4]);
  assert.deepStrictEqual(U.spacedTicks([0, 1], i => X[i], 64), [1]);
  assert.deepStrictEqual(U.spacedTicks([0], i => X[i], 64), [0]);
  const narrow = U.chartModel([{day: '2026-09-12', value: 1}, {day: '2026-10-05', value: 2}, {day: '2026-10-13', value: 3}],
    {width: 250, height: 100, padL: 60, padR: 12, key: 'value', xTickCount: 3, xTickGap: 64});
  assert.deepStrictEqual(narrow.xTicks.map(t => t.label), ['12 Sep', '13 Oct']);   // "5 Oct" sat on "13 Oct"
  // 18 Nov 2026: 67 px apart passed the 64 px gap, but the last label ends at its day (it reaches left)
  // and the middle one is centred, so "10 Nov" sat on "18 Nov". The labels' own widths count now.
  const wide = U.chartModel([{day: '2026-10-18', value: 1}, {day: '2026-11-10', value: 2}, {day: '2026-11-18', value: 3}],
    {width: 330, height: 100, padL: 60, padR: 12, key: 'value', xTickCount: 3, xTickGap: 64});
  assert.deepStrictEqual(wide.xTicks.map(t => t.label), ['18 Oct', '18 Nov']);
  // the first label starts at its day (it reaches right): one 60 px on still sits on it
  assert.deepStrictEqual(U.spacedTicks([0, 1, 2], i => [0, 60, 300][i], 40, () => 48), [0, 2]);
  // with room either side, all three stay
  assert.deepStrictEqual(U.spacedTicks([0, 1, 2], i => [0, 150, 300][i], 64, () => 48), [0, 1, 2]);
  // a label's box, by where it is drawn: the first from its day, the last up to it, the rest centred
  {
    const xs = [0, 20, 90, 170, 250, 330], w = () => 48;
    for (let gap of [0, 40, 64]) {
      const kept = U.spacedTicks([0, 1, 2, 3, 4, 5], i => xs[i], gap, w);
      const box = (i, k) => kept.length < 2 ? [xs[i] - 24, xs[i] + 24] : k === 0 ? [xs[i], xs[i] + 48]
        : k === kept.length - 1 ? [xs[i] - 48, xs[i]] : [xs[i] - 24, xs[i] + 24];
      if (gap) for (let k = 1; k < kept.length; k++) assert.ok(box(kept[k], k)[0] - box(kept[k - 1], k - 1)[1] >= 8, `gap ${gap}: ${kept}`);
    }
  }
  // one way to write money, a % and a day
  assert.strictEqual(U.signedMoney(12.3, 'GBP'), '+£12.30');
  assert.strictEqual(U.signedMoney(-9.81, 'GBP'), '−£9.81');
  assert.strictEqual(U.signedMoney(-0.004, 'GBP'), '£0.00');          // rounds to nothing: no sign
  assert.strictEqual(U.signedMoney(null, 'GBP'), '—');
  assert.strictEqual(U.pctText(-0.57), '−0.6%');
  assert.strictEqual(U.pctText(14.79), '+14.8%');
  assert.strictEqual(U.pctText(0.04), '0.0%');
  assert.strictEqual(U.pctText(null), '—');
  assert.strictEqual(U.arrowOf(3), '▲'); assert.strictEqual(U.arrowOf(-0.2), '▼'); assert.strictEqual(U.arrowOf(0.001), '■');
  assert.strictEqual(U.toneOf(-1), 'neg'); assert.strictEqual(U.toneOf(0), ''); assert.strictEqual(U.toneOf(null), '');
  assert.strictEqual(U.dayShort('2026-10-10'), 'Sat 10 Oct');
  assert.strictEqual(U.dayLong('2026-10-10'), 'Sat 10 Oct 2026');
  assert.strictEqual(U.tsDay(Date.UTC(2026, 7, 5, 12) / 1000), '5 Aug 2026');
  assert.strictEqual(U.eachMoney(0.024, 'GBP'), '£0.024');            // a tenth of a penny where pence would hide it
  assert.strictEqual(U.eachMoney(0.6, 'GBP'), '£0.60');
  assert.strictEqual(U.eachMoney(12.345, 'GBP'), '£12.35');           // a pound or more: pence
  assert.strictEqual(U.money(1.5, 'GBP', 3), '£1.500');

  // the chart's ranges keep at least two days; the change is over what is shown
  const pts = ['2026-09-01', '2026-10-01', '2026-10-06', '2026-10-09', '2026-10-12'].map((day, i) => ({day, value: 100 + i * 10}));
  assert.deepStrictEqual(U.pfRangePoints(pts, '1w').map(p => p.day), ['2026-10-06', '2026-10-09', '2026-10-12']);
  assert.deepStrictEqual(U.pfRangePoints(pts, '1m').map(p => p.day), ['2026-10-01', '2026-10-06', '2026-10-09', '2026-10-12']);
  assert.strictEqual(U.pfRangePoints(pts, 'all').length, 5);
  assert.deepStrictEqual(U.pfRangePoints(pts.slice(0, 1).concat([{day: '2026-10-12', value: 5}]), '1w').length, 2);
  const two = [{day: '2026-09-01', value: 1}, {day: '2026-09-02', value: 2}, {day: '2026-10-12', value: 3}];
  assert.deepStrictEqual(U.pfRangePoints(two, '1w').map(p => p.day), ['2026-09-02', '2026-10-12']);   // only one day in range: the last two
  assert.deepStrictEqual(U.pfRangeChange(U.pfRangePoints(pts, '1w')), {amount: 20, pct: 20 / 120 * 100, from: '2026-10-06'});
  assert.strictEqual(U.pfRangeChange([pts[0]]), null);
  const tip = U.pfLineTip(pts[4], pts[2], 'GBP');
  assert.deepStrictEqual(tip, {title: 'Mon 12 Oct 2026', value: '£140.00', lines: ['▲ +£20.00 since Tue 6 Oct']});
  assert.deepStrictEqual(U.pfLineTip(pts[2], pts[2], 'GBP').lines, ['the start of this range']);

  // where the money is: worth after fees by category, largest first, unpriced left out
  const H = [
    {id: 1, market_hash_name: 'Fever Case', type: 'Base Grade Container', quantity: 500, net_total: 270, pl: 10, change: 4},
    {id: 2, market_hash_name: 'AK-47 | Redline (Field-Tested)', type: '', quantity: 1, net_total: 23.5, pl: 5, change: -1},
    {id: 3, market_hash_name: 'Sticker | susp (Foil, Ranked) | Cologne 2026', type: 'Sticker', quantity: 13, net_total: 0.4, pl: 0.01, change: null},
    {id: 4, market_hash_name: 'Charm | Lil Ava', type: '', quantity: 1, net_total: null, pl: null, change: null},
    {id: 5, market_hash_name: 'Music Kit | Darude, Moments CS:GO', type: '', quantity: 1, net_total: 0.9, pl: -2, change: 0.1},
  ];
  assert.strictEqual(U.categoryOf(H[1]), 'Skins');                    // a workbook skin (no Steam type)
  assert.strictEqual(U.categoryOf(H[3]), 'Other');                    // a charm is not a skin
  assert.deepStrictEqual(U.pfAlloc(H).map(c => [c.category, c.value, c.count]),
    [['Cases & Capsules', 270, 1], ['Skins', 23.5, 1], ['Other', 0.9, 1], ['Stickers', 0.4, 1]]);
  assert.ok(Math.abs(U.pfAlloc(H).reduce((a, c) => a + c.share, 0) - 100) < 1e-9);

  // the list: holdings under £1 fold into one row, unless searching or in a category
  let L = U.pfListRows(H, {sort: 'value'});
  assert.deepStrictEqual(L.rows.map(h => h.id), [1, 2, 4]);          // no price yet: shown, last
  assert.deepStrictEqual([L.small.n, L.small.value, L.small.rows.map(h => h.id)], [2, 1.3, [5, 3]]);
  assert.strictEqual(L.total, 5);
  assert.deepStrictEqual(U.pfListRows(H, {sort: 'change'}).rows.map(h => h.id), [1, 2, 4]);
  assert.deepStrictEqual(U.pfListRows(H, {sort: 'profit', q: 'a'}).rows.map(h => h.id), [1, 2, 3, 5, 4].filter(i => U.pfFilterRows(H, {q: 'a'}).some(h => h.id === i)));
  assert.deepStrictEqual(U.pfListRows(H, {sort: 'name', cat: 'Stickers'}).rows.map(h => h.id), [3]);   // a category: nothing folded
  assert.strictEqual(U.pfListRows(H, {sort: 'value', q: 'music'}).small.n, 0);

  // Bulk: 10 or more copies of one item (all accounts in view)
  assert.strictEqual(U.bulkKind('Sticker | Natus Vincere (Holo) | Cologne 2026'), 'Stickers');
  assert.strictEqual(U.bulkKind('Souvenir Charm | Cologne 2026 Highlight | mezii Molotov Kill'), 'Charms');
  assert.strictEqual(U.bulkKind('Cologne 2026 Legends Sticker Capsule'), 'Capsules');
  assert.strictEqual(U.bulkKind('Fever Case'), 'Cases');
  assert.strictEqual(U.bulkKind('Recoil Case Key'), 'Other');
  assert.strictEqual(U.bulkKind('Glove Case Terminal'), 'Terminals');
  assert.deepStrictEqual(U.sellSpeed(500, 3528, 37563), {speed: 'fast', days: 0});
  assert.deepStrictEqual(U.sellSpeed(100, 300, 0), {speed: 'steady', days: 10});   // 10 a day
  assert.deepStrictEqual(U.sellSpeed(500, 300, 0), {speed: 'slow', days: 50});
  assert.deepStrictEqual(U.sellSpeed(500, 30, 0), {speed: 'slow', days: 500});
  assert.deepStrictEqual(U.sellSpeed(13, null, null), {speed: 'none', days: null});   // never guessed
  assert.ok(Math.abs(U.breakEven(0.52, 10) - 0.5777777) < 1e-6);
  assert.strictEqual(U.breakEven(null, 10), null);
  const rows = [
    {id: 11, steamid: 'A', market_hash_name: 'Fever Case', name: 'Fever Case', quantity: 300, in_storage: 300, net_total: 162,
      invested: 156, pl: 6, change: 2, net_each: 0.54, value: {price: 0.6, source: 'dmarket'}, fee: {pct: 10}},
    {id: 12, steamid: 'B', market_hash_name: 'Fever Case', name: 'Fever Case', quantity: 200, in_storage: 0, net_total: 108,
      invested: 104, pl: 4, change: 1, net_each: 0.54, value: {price: 0.6, source: 'dmarket'}, fee: {pct: 10}},
    {id: 13, steamid: 'A', market_hash_name: 'Sticker | susp (Foil, Ranked) | Cologne 2026', name: 'Sticker | susp (Foil, Ranked) | Cologne 2026',
      quantity: 13, in_storage: 13, net_total: 0.39, invested: null, pl: null, change: null, net_each: 0.03, value: {price: 0.03, source: 'skinport'}},
    {id: 14, steamid: 'A', market_hash_name: 'AK-47 | Redline (Field-Tested)', name: 'AK-47 | Redline (Field-Tested)', quantity: 1, net_total: 23.5},
  ];
  const prices = {'Fever Case': {rows: [
    {id: 'steam', label: 'Steam', cash: false, fee_pct: 15, price: 0.62, net: 0.54, volume: 37563, url: 'https://steamcommunity.com/x'},
    {id: 'dmarket', label: 'DMarket', cash: true, fee_pct: 10, price: 0.6, net: 0.54, listed: 1200, url: 'https://dmarket.com/x', best: true},
    {id: 'skinport', label: 'Skinport', cash: true, fee_pct: 8, price: 0.55, net: 0.51, listed: 300, url: null},
    {id: 'csfloat', label: 'CSFloat', cash: true, fee_pct: 2, price: null, net: null}]}};
  const cash = {'Fever Case': {spVol30: 3528}};
  const B = U.bulkItems(rows, prices, cash);
  assert.deepStrictEqual(B.map(b => [b.name, b.qty, b.store, b.kind]), [['Fever Case', 500, 300, 'Cases'],
    ['Sticker | susp (Foil, Ranked) | Cologne 2026', 13, 13, 'Stickers']]);   // the AK (1 copy) is not bulk
  const f = B[0];
  assert.deepStrictEqual([f.net, f.paid, f.pl, f.change, f.src, f.fee, f.speed], [270, 260, 10, 3, 'DMarket', 10, 'fast']);
  assert.ok(Math.abs(f.breakEven - 0.52 / 0.9) < 1e-9 && Math.abs(f.pct - 10 / 260 * 100) < 1e-9);
  assert.deepStrictEqual(f.markets.map(m => m.label), ['Steam', 'DMarket', 'Skinport']);   // priced only, best after fees first
  assert.deepStrictEqual(f.links.map(l => l.label), ['Steam', 'DMarket']);
  assert.deepStrictEqual([f.steamDay, f.v30], [37563, 3528]);
  const s = B[1];
  assert.deepStrictEqual([s.paid, s.pl, s.pct, s.breakEven, s.speed, s.markets], [null, null, null, null, 'none', []]);
  assert.deepStrictEqual(U.bulkKinds(B).map(k => [k.kind, k.n]), [['Cases', 1], ['Stickers', 1]]);
  const sum = U.bulkSummary(B);
  assert.deepStrictEqual([sum.items, sum.copies, sum.net, sum.paid, sum.pl, sum.store, sum.speeds],
    [2, 513, 270.39, 260, 10, 313, {fast: 1, steady: 0, slow: 0, none: 1}]);
  assert.deepStrictEqual(U.bulkSort(B, 'qty').map(b => b.qty), [500, 13]);
  assert.deepStrictEqual(U.bulkSort(B, 'speed').map(b => b.speed), ['fast', 'none']);
  assert.deepStrictEqual(U.bulkSort(B, 'pl').map(b => b.qty), [500, 13]);   // no profit known: last
}

// Phase V: hidden items leave the list (every account), counted once each
{
  const U = require('../web/js/model.js');
  const rows = [{market_hash_name: 'A', quantity: 2, net_total: 1.5}, {market_hash_name: 'B', quantity: 1, net_total: 3},
    {market_hash_name: 'A', quantity: 1, net_total: 0.75}, {market_hash_name: 'C', quantity: 0, net_total: null}];
  const s = U.pfSplitHidden(rows, ['A', 'C']);
  assert.deepStrictEqual(s.shown.map(h => h.market_hash_name), ['B']);
  assert.deepStrictEqual([s.hidden.length, s.n, s.value], [3, 1, 2.25]);
  assert.deepStrictEqual(U.pfSplitHidden(rows, new Set()).hidden, []);
}

// The Changes rework (20 Oct 2026): the trade history's words and shapes
{
  const U = require('../web/js/model.js');
  const e = (ts, extra) => ({ts, items_in: [], items_out: [], amount: null, currency: 'GBP', ...extra});
  const days = U.tlDays([e(1792420000), e(1792410000), e(1792300000)]);
  assert.deepStrictEqual(days.map(d => [d.day, d.label, d.events.length]),
    [['2026-10-19', 'Mon 19 Oct 2026', 2], ['2026-10-18', 'Sun 18 Oct 2026', 1]]);
  assert.strictEqual(U.tlNames(['A', 'A', {name: 'B'}]), 'A ×2, B');
  assert.strictEqual(U.tlNames(['A', 'B', 'C', 'D', 'E']), 'A, B, C +2 more');
  assert.strictEqual(U.tlItemsLine(e(0, {items_out: [{name: 'Revolution Case'}, {name: 'Revolution Case Key'}],
    items_in: [{name: 'Glock-18 | Fade (Factory New)'}]})), 'Revolution Case, Revolution Case Key → Glock-18 | Fade (Factory New)');
  assert.strictEqual(U.tlItemsLine(e(0, {items_in: [{name: 'X'}, {name: 'X'}]})), 'X ×2');
  assert.deepStrictEqual(U.tlAmount(e(0, {amount: -0.88})), {text: '−£0.88', tone: 'down'});
  assert.deepStrictEqual(U.tlAmount(e(0, {amount: 74})), {text: '+£74.00', tone: 'up'});
  assert.deepStrictEqual(U.tlAmount(e(0, {detail: {tokens: -5}})), {text: '−5 tokens', tone: ''});
  assert.deepStrictEqual(U.tlAmount(e(0)), {text: '', tone: ''});
  const t = U.tlTradeSummary({out: {items: [{}, {}], now: 0.5, then: 1, unpriced_now: 1}, in: {items: [{}], now: 300, then: 600, unpriced_now: 0}});
  assert.strictEqual(t.line, "You gave £0.50 and got £300.00 at today's prices: +£299.50");
  assert.strictEqual(t.then, 'On the day: +£599.00');
  assert.strictEqual(t.note, "1 item has no price, so it isn't counted.");
  assert.strictEqual(t.tone, 'up');
  assert.strictEqual(U.tlTradeSummary({out: {items: [{}]}, in: {items: []}}).line, '');
  const b = U.tlBars([{month: '2026-08', profit: 4}, {month: '2026-09', profit: -2}], ['profit'],
    {width: 200, height: 100, padL: 20, padR: 0, padT: 0, padB: 20});
  assert.strictEqual(b.bars.length, 2);
  assert.ok(b.bars[0].y < b.zero && b.bars[1].y === b.zero, 'a loss hangs below the zero line');
  assert.deepStrictEqual(b.xTicks.map(x => x.label), ['Aug 2026', 'Sep 2026']);
  assert.ok(U.tlBars([], ['in'], {width: 1, height: 1}).empty);
  // 18 Nov 2026: three months on a phone (the 260 px card, as tlBarSvg draws it)
  // put "Oct 2024" across both its neighbours; the middle one has to go.
  const phone = {width: 260, height: 180, padL: 56, padR: 8, padT: 10, padB: 26, yTickCount: 3, xTickCount: 3};
  const mos = n => Array.from({length: n}, (_, i) => ({month: `20${24 + Math.floor((i + 8) / 12)}-${String((i + 8) % 12 + 1).padStart(2, '0')}`, in: i + 1}));
  assert.deepStrictEqual(U.tlBars(mos(3), ['in'], phone).xTicks.map(x => x.label), ['Sep 2024', 'Nov 2024']);
  // any width, any number of months: the drawn labels (first from its x, last
  // ending at it, the rest centred, 8 px a character) never touch
  for (const width of [260, 300, 360, 480, 600, 900])
    for (let n = 1; n <= 40; n++) {
      const xt = U.tlBars(mos(n), ['in', 'out'], {...phone, width, xTickCount: width < 480 ? 3 : 6}).xTicks;
      const box = (t, k) => { const w = t.label.length * 8;
        return xt.length < 2 ? [t.x - w / 2, t.x + w / 2] : k === 0 ? [t.x, t.x + w] : k === xt.length - 1 ? [t.x - w, t.x] : [t.x - w / 2, t.x + w / 2]; };
      assert.ok(xt.length >= 1, `${width}px ${n} months: a label is drawn`);
      assert.ok(box(xt[0], 0)[0] >= phone.padL && box(xt[xt.length - 1], xt.length - 1)[1] <= width - phone.padR, `${width}px ${n} months: labels stay over the bars`);
      if (width >= 300 && n >= 2) assert.ok(xt.length >= 2, `${width}px ${n} months: both ends are labelled`);
      for (let k = 1; k < xt.length; k++)
        assert.ok(box(xt[k], k)[0] - box(xt[k - 1], k - 1)[1] >= 8, `${width}px ${n} months: ${xt[k - 1].label} and ${xt[k].label} touch`);
    }
}

console.log('check_model: ok');
