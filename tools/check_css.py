#!/usr/bin/env python3
"""Fail if app.css has a rule nested inside a plain selector, or unbalanced braces.

Why this exists: a patch inserted new rules directly after the line
`.dg-restore {`, which put them INSIDE that rule's declaration block. Browsers
recover from that by skipping to the matching `}`, so `.dg-restore` and every
rule in the inserted block silently stopped applying — the digest controls
rendered as raw OS buttons and nothing errored anywhere. It was only caught
because someone looked at the screen.

Nesting inside @media / @supports / @container is legal and expected; nesting
inside a plain selector is the bug this catches.

Run:  python tools/check_css.py
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGETS = [p for p in (os.path.join(ROOT, 'web', 'vendor', 'app.css'),
           os.path.join(ROOT, 'portfolio', 'web', 'css', 'app.css')) if os.path.exists(p)]

# Native CSS nesting is legal in modern browsers, but this stylesheet does not
# use it anywhere, so any nesting found is the accident described above.
AT_RULE = re.compile(r'^\s*@')


def strip_comments(css):
    return re.sub(r'/\*.*?\*/', lambda m: '\n' * m.group(0).count('\n'), css, flags=re.S)


def audit(css):
    """-> (nested, error). `nested` is [(outer, inner, line)]."""
    clean = strip_comments(css)
    stack, nested, line = [], [], 1
    i = 0
    while i < len(clean):
        ch = clean[i]
        if ch == '\n':
            line += 1
        elif ch == '{':
            head = clean[:i].rsplit('}', 1)[-1].rsplit('{', 1)[-1].rsplit(';', 1)[-1]
            opener = (head.strip().splitlines() or [''])[-1].strip()
            if stack and not AT_RULE.match(stack[-1][0]):
                nested.append((stack[-1][0][:60], opener[:60], line))
            stack.append((opener, line))
        elif ch == '}':
            if not stack:
                return nested, f'unbalanced closing brace at line {line}'
            stack.pop()
        i += 1
    if stack:
        return nested, f'unclosed block opened at line {stack[-1][1]}: {stack[-1][0][:60]!r}'
    return nested, None


def main():
    bad = False
    for path in TARGETS:
        if not os.path.exists(path):
            print(f'  skip (missing): {path}')
            continue
        css = open(path, encoding='utf-8').read()
        nested, err = audit(css)
        name = os.path.relpath(path, ROOT)
        rules = len(re.findall(r'\{', strip_comments(css)))
        if err:
            print(f'  FAIL {name}: {err}')
            bad = True
            continue
        if nested:
            print(f'  FAIL {name}: {len(nested)} rule(s) nested inside a plain selector '
                  f'— these silently stop applying:')
            for outer, inner, ln in nested[:10]:
                print(f'         line {ln}: {outer!r} contains {inner!r}')
            bad = True
            continue
        print(f'  ok   {name}: {rules} blocks, braces balanced, no accidental nesting')
    if bad:
        print('\nCSS check FAILED')
        return 1
    print('\nevery stylesheet parses as intended')
    return 0


if __name__ == '__main__':
    sys.exit(main())
