#!/usr/bin/env python3
"""make_backup.py against a throwaway tree full of planted secrets: no key,
sign-in, .env or (in a shared copy) Portfolio data may get into a zip. Never
touches the real folder or database.

    python -X utf8 tools/test_zip.py
"""
import os, sqlite3, sys, tempfile, zipfile, glob, io, contextlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_backup as mb

T = tempfile.mkdtemp(prefix='ziptest-')
R = os.path.join(T, 'cs2tracker')
def put(rel, text='x'):
    p = os.path.join(R, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'w').write(text)
def db(rel):
    p = os.path.join(R, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
    c = sqlite3.connect(p); c.execute('CREATE TABLE t(x)'); c.execute("INSERT INTO t VALUES (1)"); c.commit(); c.close()

for rel in ('app/server.py', 'app/keystore.py', 'web/index.html', 'tools/make_backup.py', 'docs/a.md',
            'portfolio/app.py', 'portfolio/core/secure_file.py', 'portfolio/web/js/app.js', 'data/catalog.json'):
    put(rel)
PLANTED = ['.env', 'portfolio/.env', 'portfolio/.env.example', 'data/secrets/marketplace_keys.json.dpapi',
           'data/secrets/env-before-keystore-1.txt', 'data/portfolio/secrets/steam_auth.json',
           'data/portfolio/steam_auth_capture/1-qr.json', 'data/portfolio/backups/portfolio-1.db',
           'data/request_speed.json', 'portfolio/.venv/lib/x.py', 'app/__pycache__/server.cpython-312.pyc']
for rel in PLANTED:
    put(rel, 'SECRET')
db('cs2tracker.db'); db('data/portfolio/portfolio.db')
put('data/portfolio/portfolio.db-wal', 'wal')

mb.ROOT, mb.DB, mb.OUT_DIR, mb.PF_DB = R, os.path.join(R, 'cs2tracker.db'), T, os.path.join(R, 'data/portfolio/portfolio.db')
fails = []
for share in (False, True):
    sys.argv = ['make_backup.py'] + (['--share'] if share else [])
    with contextlib.redirect_stdout(io.StringIO()) as out:
        rc = mb.main()
    z = sorted(glob.glob(os.path.join(T, f"cs2tracker-{'share' if share else 'backup'}-*.zip")))[-1]
    names = zipfile.ZipFile(z).namelist()
    mode = 'share' if share else 'backup'
    leaked = [n for n in names if any(n.replace('\\', '/').endswith(p) or n.replace('\\', '/') == p for p in PLANTED)]
    want = {'app/server.py', 'app/keystore.py', 'portfolio/app.py', 'portfolio/core/secure_file.py', 'cs2tracker.db'}
    missing = sorted(w for w in want if w not in [n.replace('\\', '/') for n in names])
    has_pf = 'data/portfolio/portfolio.db' in [n.replace('\\', '/') for n in names]
    print(f'{mode}: rc={rc}, {len(names)} entries, leaked={leaked}, missing={missing}, portfolio db inside={has_pf}')
    if rc or leaked or missing or (has_pf == share):
        fails.append(mode)
        print(out.getvalue())
    # the independent check catches what the filter would miss
assert mb._leaks(['data/secrets/x.dpapi', 'portfolio/.env', 'data/portfolio/portfolio.db'], True) == \
    ['data/secrets/x.dpapi', 'portfolio/.env', 'data/portfolio/portfolio.db']
import shutil; shutil.rmtree(T, ignore_errors=True)
print('ZIP EXCLUSIONS VERIFIED' if not fails else f'FAILED: {fails}')
sys.exit(1 if fails else 0)
