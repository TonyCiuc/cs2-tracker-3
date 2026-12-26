"""tools/diff_vendored.py -- compare every VENDORED.md entry with Track2.

    python -m tools.diff_vendored --track2 PATH_TO_TRACK2 [--since REV] [--diff]

Reads VENDORED.md (the Track2 commit line and the table), then for each entry
reads the Track2 file AT THE RECORDED COMMIT with `git show <commit>:<path>`
(read-only: nothing in the Track2 checkout is written, checked out or fetched)
and compares it with this app's copy:

  verbatim     must be identical (line endings ignored); a difference is DRIFT
               and makes the exit code 1
  adapted      similarity reported (0..1), never fails: the row says how it
               was changed ("Parsers verbatim", "Verbatim except ...", ...)
  rewritten / new / shape / uncommitted
               listed as skipped (no code to compare, or not in a commit)

A missing file on either side also gives exit code 1. `--since REV` also says
whether Track2 changed the source between the recorded commit and REV (e.g.
HEAD), i.e. whether a fix may need porting. Standard library only.
"""
import argparse
import difflib
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_COMMIT = re.compile(r'Track2 commit for every entry below:\s*`([0-9a-f]{7,40})`')
_TICK = re.compile(r'`([^`]+)`')
_PATHLIKE = re.compile(r'^[\w.\-/]+(\.\w+|/)$')


@dataclass
class Entry:
    app_path: str
    source_path: str | None
    kind: str          # verbatim | adapted | rewritten | new | shape | uncommitted
    how: str = ''


@dataclass
class Result:
    entry: Entry
    status: str        # same | drift | adapted | skipped | missing-app | missing-source
    similarity: float | None = None
    diff: str = ''
    upstream_changed: bool | None = None


@dataclass
class Report:
    commit: str
    results: list = field(default_factory=list)

    @property
    def ok(self):
        return not any(r.status in ('drift', 'missing-app', 'missing-source') for r in self.results)


def _paths(cell):
    out = []
    for tok in _TICK.findall(cell):
        tok = re.sub(r':\d[\d\-,]*$', '', tok.strip())      # skinport.py:50-51 -> skinport.py
        if '*' in tok or ' ' in tok or not _PATHLIKE.match(tok):
            continue
        out.append(tok)
    return out


def _kind(source_cell, how):
    h = how.strip().lstrip('*').lower()
    if 'uncommitted' in source_cell.lower():
        return 'uncommitted'
    if h.startswith('verbatim'):
        return 'adapted' if 'except' in how.lower() else 'verbatim'
    if h.startswith('shape only'):
        return 'shape'
    if h.startswith('new'):
        return 'new'
    if h.startswith('rewritten'):
        return 'rewritten'
    return 'adapted'


def _split_row(line):
    cells, buf, tick = [], '', False
    for ch in line.strip().strip('|'):
        if ch == '`':
            tick = not tick
        if ch == '|' and not tick:
            cells.append(buf.strip())
            buf = ''
        else:
            buf += ch
    cells.append(buf.strip())
    return cells


def parse(vendored_md):
    """-> (commit, [Entry]) from VENDORED.md."""
    with open(vendored_md, encoding='utf-8') as f:
        text = f.read()
    m = _COMMIT.search(text)
    if not m:
        raise ValueError('VENDORED.md has no "Track2 commit for every entry below" line')
    entries = []
    for line in text.splitlines():
        if not line.startswith('|') or line.startswith('|---'):
            continue
        cells = _split_row(line)
        if len(cells) < 3 or cells[0] == 'This app':
            continue
        app_cell, src_cell, how = cells[0], cells[1], ' '.join(cells[2:])
        kind = _kind(src_cell, how)
        apps, srcs = _paths(app_cell), _paths(src_cell)
        for i, a in enumerate(apps):
            if not srcs:
                s = None
            elif len(srcs) == 1 and srcs[0].endswith('/'):
                s = srcs[0] + a.rsplit('/', 1)[-1]
            elif len(srcs) == len(apps):
                s = srcs[i]
            else:
                s = srcs[0]
            entries.append(Entry(a, s, kind if s or kind != 'verbatim' else 'new', how))
    return m.group(1), entries


def _git_show(track2, rev, path):
    p = subprocess.run(['git', '-C', track2, 'show', f'{rev}:{path}'],
                       capture_output=True, timeout=60)
    return p.stdout.decode('utf-8', 'replace') if p.returncode == 0 else None


def _norm(text):
    return text.replace('\r\n', '\n').replace('\r', '\n')


def compare(entry, app_root, track2, commit, since=None):
    if entry.kind not in ('verbatim', 'adapted') or not entry.source_path:
        return Result(entry, 'skipped')
    app_file = os.path.join(app_root, entry.app_path)
    if not os.path.isfile(app_file):
        return Result(entry, 'missing-app')
    src = _git_show(track2, commit, entry.source_path)
    if src is None:
        return Result(entry, 'missing-source')
    with open(app_file, encoding='utf-8', errors='replace', newline='') as f:
        mine = _norm(f.read())
    src = _norm(src)
    upstream = None
    if since:
        later = _git_show(track2, since, entry.source_path)
        upstream = later is None or _norm(later) != src
    ratio = difflib.SequenceMatcher(None, src.splitlines(), mine.splitlines()).ratio()
    if entry.kind == 'verbatim':
        if mine == src:
            return Result(entry, 'same', 1.0, upstream_changed=upstream)
        diff = ''.join(difflib.unified_diff(src.splitlines(True), mine.splitlines(True),
                                            f'track2/{entry.source_path}', entry.app_path))
        return Result(entry, 'drift', ratio, diff, upstream)
    return Result(entry, 'adapted', ratio, upstream_changed=upstream)


def run(app_root, track2, since=None, vendored_md=None):
    commit, entries = parse(vendored_md or os.path.join(app_root, 'VENDORED.md'))
    report = Report(commit)
    for e in entries:
        report.results.append(compare(e, app_root, track2, commit, since))
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--track2', required=True, help='path to a Track2 git checkout (read only)')
    ap.add_argument('--app', default=ROOT, help='this app (default: this checkout)')
    ap.add_argument('--since', help='also report Track2 changes from the recorded commit to this rev')
    ap.add_argument('--diff', action='store_true', help='print the diff of every drifted verbatim file')
    a = ap.parse_args(argv)
    report = run(a.app, a.track2, a.since)
    print(f'Track2 commit {report.commit[:12]}')
    for r in report.results:
        e = r.entry
        sim = f' {r.similarity:.2f}' if r.similarity is not None and r.status != 'same' else ''
        up = ' (Track2 changed since)' if r.upstream_changed else ''
        print(f'  {r.status:<14} {e.kind:<11} {e.app_path} <- {e.source_path or "-"}{sim}{up}')
        if a.diff and r.diff:
            print(r.diff)
    bad = sum(r.status in ('drift', 'missing-app', 'missing-source') for r in report.results)
    print('ok' if report.ok else f'{bad} problem(s)')
    return 0 if report.ok else 1


if __name__ == '__main__':
    sys.exit(main())
