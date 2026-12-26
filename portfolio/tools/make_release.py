"""tools/make_release.py -- build the release zip a friend downloads.

    python -m tools.make_release [--out DIR]

Builds track2-portfolio-<VERSION>.zip from `git archive HEAD` (committed files
only: never data/, .venv, .env, secrets, databases or caches, which are not
tracked), with a top folder track2-portfolio-<VERSION>/, then writes
<zip>.sha256 ("<hex>  <name>", the sha256sum format). Files marked
export-ignore in .gitattributes (the tests, but not tests/fixtures,
which the offline demo TRACK2P_FAKE_STEAM=1 needs) are left out. The zip is checked
afterwards: a forbidden path or a missing required file is an error and no
zip is left behind. Default --out: ../Track2-Portfolio-release (outside the
repo). Standard library and git only; nothing is sent anywhere.
"""
import argparse
import hashlib
import os
import re
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REQUIRED = ('app.py', 'VERSION', 'README.txt', 'FRIEND-GUIDE.md', 'README.md', 'start.bat',
            'start.sh', 'install-pi.sh', 'deploy/track2-portfolio.service', 'requirements.txt',
            'requirements-optional.txt', 'core/config.py', 'web/index.html')
_FORBIDDEN = re.compile(
    r'(^|/)(data|secrets|\.venv|__pycache__|\.pytest_cache|\.steam_auth_capture)/|^tests/(?!fixtures/|$)'
    r'|(^|/)\.env$|\.db(-wal|-shm)?$|\.pyc$|\.xlsx$'
    r'|(^|/)(steam_auth|profiles|catalog)\.json$|(^|/)app\.lock$')


class ReleaseError(RuntimeError):
    pass


def forbidden(rel):
    return bool(_FORBIDDEN.search(rel.replace(os.sep, '/')))


def read_version(repo):
    with open(os.path.join(repo, 'VERSION'), encoding='utf-8') as f:
        return f.read().strip()


def build(repo, out_dir, required=REQUIRED):
    version = read_version(repo)
    name = f'track2-portfolio-{version}'
    os.makedirs(out_dir, exist_ok=True)
    zpath = os.path.join(out_dir, f'{name}.zip')
    tmp = zpath + '.part'
    subprocess.run(['git', '-C', repo, 'archive', '--format=zip', f'--prefix={name}/',
                    '-o', tmp, 'HEAD'], check=True, capture_output=True)
    try:
        with zipfile.ZipFile(tmp) as z:
            rel = [n[len(name) + 1:] for n in z.namelist()]
        bad = [n for n in rel if forbidden(n)]
        missing = [r for r in required if r not in rel]
        if bad or missing:
            raise ReleaseError(f'forbidden: {bad}  missing: {missing}')
    except BaseException:
        os.remove(tmp)
        raise
    os.replace(tmp, zpath)
    with open(zpath, 'rb') as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    sha_path = zpath + '.sha256'
    with open(sha_path, 'w', encoding='ascii', newline='\n') as f:
        f.write(f'{digest}  {os.path.basename(zpath)}\n')
    return zpath, sha_path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--out', default=os.path.join(os.path.dirname(ROOT), 'Track2-Portfolio-release'))
    a = ap.parse_args(argv)
    zpath, sha_path = build(ROOT, a.out)
    print(f'{zpath}  {os.path.getsize(zpath)} bytes')
    print(open(sha_path, encoding='ascii').read().strip())
    return 0


if __name__ == '__main__':
    sys.exit(main())
