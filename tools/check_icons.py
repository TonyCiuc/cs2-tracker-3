#!/usr/bin/env python3
"""Fail if an interface uses an icon its icon font does not contain.

The interface and its font:

  web/vendor/ui-new.html  ->  tabler-icons-full.css  (the full set)

A `ti-*` the font lacks renders as nothing — silently, because a missing glyph
is not an error anywhere. That is how 11 icons once went blank (in the classic
look, removed in Phase U, whose font was a subset).

Two ways an icon reaches a page, and both are checked:

  * written out:   <i class="ti ti-refresh">
  * chosen in code: icon:'ti-activity'  ->  `<i class="ti ${icon}">`

A quoted 'ti-xxx' literal is treated as an icon UNLESS the interface's own
stylesheet defines it as a layout class, or it sits straight after class= on
its own — the trending rows reuse the prefix for their own classes (.ti-liq,
.ti-pat-slot, …), and neither classList.contains('ti-pat') nor
class="ti-sp-slot" is an icon.

Run after touching icons:  python tools/check_icons.py
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
V = os.path.join(ROOT, 'web', 'vendor')
TARGETS = [
    ('new', os.path.join(V, 'ui-new.html'), os.path.join(V, 'tabler-icons-full.css'),
     [os.path.join(V, 'app.css')]),
]


def read(p):
    return open(p, encoding='utf-8').read() if os.path.exists(p) else ''


bad = 0
for label, page, font_css, styles in TARGETS:
    idx, css = read(page), read(font_css)
    if not idx:
        print(f'[{label}] {os.path.basename(page)} not found — skipped')
        continue
    have = set(re.findall(r'\.ti-([a-z0-9-]+):before', css))
    layout = set()
    for s in styles:
        layout |= set(re.findall(r'\.ti-([a-z0-9-]+)\b', read(s)))
    layout -= have        # a real glyph name is never "just a layout class"
    written = set(re.findall(r'\bti\s+ti-([a-z0-9-]+)\b', idx))
    in_code = set(re.findall(r'''(?<!class=)['"`]ti-([a-z0-9-]+)['"`]''', idx)) - layout
    used = sorted(written | in_code)
    missing = [u for u in used if u not in have]
    print(f'[{label}] icons used: {len(used)} ({len(written)} written out, '
          f'{len(in_code)} chosen in code) · glyphs in its font: {len(have)}')
    if missing:
        bad += 1
        print(f'[{label}] MISSING — these will render as blank boxes:')
        for m in missing:
            how = 'written out' if m in written else 'chosen in code'
            print(f'   ti-{m}   ({how})')
if bad:
    print('\nFix: use a glyph the font has, then re-run.')
    sys.exit(1)
print('every icon the page uses is present')
