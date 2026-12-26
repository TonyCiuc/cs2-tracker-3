// The Unboxing Value table (new interface) formats money and percentages with
// its own small helpers; the card view uses the classic roiCardHtml. Both must
// print exactly the same figures for the same container, or switching views
// would show two different numbers for one thing.
//
// Runs the real functions out of web/vendor/ui-new.html under node — no app,
// no server, no requests.
//
//     node tools/test_opps_ui.js
const fs = require('fs');
const path = require('path');
const src = fs.readFileSync(path.join(__dirname, '..', 'web', 'vendor', 'ui-new.html'), 'utf8')
  .replace(/\r\n/g, '\n');

function grab(name) {
  const one = src.match(new RegExp('\\n(function\\s+' + name + '\\s*\\([^\\n]*\\}) *\\n'));
  if (one) return one[1];                       // a one-line function
  const m = src.match(new RegExp('\\n((?:async\\s+)?function\\s+' + name + '\\s*\\([\\s\\S]*?\\n})\\n'));
  if (!m) throw new Error('not found: ' + name);
  return m[1];
}
function grabConst(name) {
  const m = src.match(new RegExp('\\n(const ' + name + ' = [\\s\\S]*?;)\\n'));
  if (!m) throw new Error('not found: ' + name);
  return m[1];
}

const code = ['escHtml', 'escQ', 'roiTier', 'roiCardHtml', 'roiMoney', 'roiPct', 'roiRowHtml']
  .map(grab).join('\n') + '\n' + grabConst('ROI_RIBBON') +
  '\nmodule.exports = { roiCardHtml, roiRowHtml, roiTier };';
const mod = { exports: {} };
new Function('module', 'exports', code)(mod, mod.exports);
const { roiCardHtml, roiRowHtml } = mod.exports;

const strip = h => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
const figures = h => (strip(h).match(/(US\$|¥)[\d,]+\.\d\d|-?[\d,]+\.\d\d%|—/g) || []).sort();

let fails = 0;
const cases = [
  { rank: 1, name: 'Kilowatt Case', source: 'Steam', price: 1.23, keyCost: 2.49, unboxRoi: 72.22,
    profit: 12.5, investRoi: 20.27, horizon: '1Y', listings: 123456, dropType: 'Active Drop', kind: 'Case', urlName: 'kilowatt-case' },
  { rank: 7, name: 'Some Capsule', source: 'CSFloat', price: 1234.5, keyCost: 0, unboxRoi: -3.1,
    profit: null, investRoi: -45.678, horizon: '3M', listings: 0, dropType: 'Discontinued', noContainer: true },
  { rank: 400, name: 'The Assault Collection', source: 'Skinport', price: null, keyCost: 0, unboxRoi: null,
    profit: null, investRoi: null, horizon: '1M', listings: 0, dropType: 'Armory' },
];
for (const c of cases) {
  const a = figures(roiCardHtml(c)), b = figures(roiRowHtml(c));
  const ok = JSON.stringify(a) === JSON.stringify(b);
  console.log(`  ${ok ? 'ok  ' : 'FAIL'} ${c.name}: ${b.join(' ')}`);
  if (!ok) { fails++; console.log('       card:', a.join(' ')); }
  const tierOk = roiRowHtml(c).includes(`tier-${mod.exports.roiTier(c.unboxRoi)}`);
  if (!tierOk) { fails++; console.log('  FAIL tier class missing for', c.name); }
  const nb = !!c.noContainer === roiRowHtml(c).includes('not buyable');
  if (!nb) { fails++; console.log('  FAIL not-buyable tag wrong for', c.name); }
}
console.log(fails ? `\n*** ${fails} FAILURES ***` : '\nUNBOXING VIEWS AGREE');
process.exit(fails ? 1 : 0);
