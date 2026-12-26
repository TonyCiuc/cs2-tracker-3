#!/usr/bin/env python3
"""The Portfolio's pure page logic (portfolio/web/js/model.js), checked in Chromium.

portfolio/tools/check_model.js asserts on model.js and was written for node,
which the Pi does not have, so it never ran in the suite here. This runs the
same file in headless Chromium with a small stand-in for node's `assert`
(deepStrictEqual compares values, not key order, like node's) and `require`.

    python -X utf8 tools/test_model_browser.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cdp  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL = os.path.join(ROOT, 'portfolio', 'web', 'js', 'model.js')
CHECK = os.path.join(ROOT, 'portfolio', 'tools', 'check_model.js')

SHIM = r"""
function __same(a, b) {
  if (a === b) return a !== 0 || 1 / a === 1 / b;
  if (a !== a && b !== b) return true;
  if (typeof a !== 'object' || typeof b !== 'object' || a === null || b === null) return false;
  if (Object.getPrototypeOf(a) !== Object.getPrototypeOf(b)) return false;
  if (Array.isArray(a)) return a.length === b.length && a.every((x, i) => __same(x, b[i]));
  const ka = Object.keys(a), kb = Object.keys(b);
  return ka.length === kb.length && ka.every(k => Object.prototype.hasOwnProperty.call(b, k) && __same(a[k], b[k]));
}
const __show = v => { try { return JSON.stringify(v).slice(0, 400); } catch (e) { return String(v); } };
const __assert = {
  strictEqual(a, b, m) { if (!(a === b || (a !== a && b !== b))) throw new Error(`strictEqual: ${__show(a)} !== ${__show(b)} ${m || ''}`); },
  deepStrictEqual(a, b, m) { if (!__same(a, b)) throw new Error(`deepStrictEqual: ${__show(a)} vs ${__show(b)} ${m || ''}`); },
  ok(v, m) { if (!v) throw new Error(`ok: ${__show(v)} ${m || ''}`); },
};
"""


def run():
    model = open(MODEL, encoding='utf-8').read()
    check = open(CHECK, encoding='utf-8').read().replace("'use strict';", '', 1)
    p = cdp.Page()
    try:
        p.goto('about:blank', 0.5)
        n = p.eval('(function () { var module = {exports: {}};\n' + model + '\n;window.__M = module.exports; '
                   'return Object.keys(module.exports).length; })()')
        if not isinstance(n, int) or n == 0:
            return f'model.js did not load: {n}'
        out = p.eval('(function () {' + SHIM + "const require = n => n === 'assert' ? __assert : window.__M;"
                     'const console = {log: (...a) => { window.__out = a.join(" "); }};\n'
                     'try {\n' + check + "\n} catch (e) { return 'FAIL ' + e.message + ' | ' + "
                     "(e.stack || '').split('\\n').slice(1, 3).join(' | '); }\nreturn window.__out; })()")
        return out
    finally:
        p.close()


if __name__ == '__main__':
    if not cdp.available():
        sys.exit('FAIL: Chromium is not installed')
    out = run()
    print(f'  {out}')
    if out != 'check_model: ok':
        sys.exit(1)
    print('model.js checks: all passed')
