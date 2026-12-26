#!/usr/bin/env python3
"""Run the app for UI testing with NO network and NO writes to the real data.

* urllib.request.urlopen is blocked before the app is imported, so neither
  Steam, Skinport, CSFloat nor the FX feed can be reached from any module.
* cs2tracker.db is copied with the SQLite backup API and the app points at the
  copy, so nothing a test clicks can touch the live database.
* No background daemons start (no pruner, no syncs, no integrity writes).
* Port 5077, so it never collides with the real app on its own port.

    python -X utf8 tools/serve_offline.py
"""
import http.server
import os
import sqlite3
import sys
import tempfile
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


NET_TRIED = []      # every blocked attempt, for the request-count audit (GET /__net)


def _no_net(req, *a, **k):
    url = getattr(req, 'full_url', req)
    NET_TRIED.append(urllib.parse.urlsplit(str(url)).netloc + urllib.parse.urlsplit(str(url)).path)
    raise OSError('offline test server: network is blocked')


urllib.request.urlopen = _no_net

# OFFLINE_PF_DATA=<folder with cs2tracker.db and portfolio/>: a copy of real
# data (e.g. ~/phaseT/data, made by the phase's copy.sh) is shown instead of the
# fakes' empty Portfolio. It is copied first, so nothing a test clicks changes it.
REAL = os.environ.get('OFFLINE_PF_DATA', '').strip()
copy = os.path.join(tempfile.mkdtemp(prefix='cs2offline-'), 'copy.db')
_s = sqlite3.connect(f'file:{os.path.join(REAL or ROOT, "cs2tracker.db")}?mode=ro', uri=True)
_d = sqlite3.connect(copy)
_s.backup(_d)
_s.close()
_d.close()

os.chdir(ROOT)
sys.path.insert(0, os.path.join(ROOT, 'app'))
# The Portfolio app (/pf/): its fakes for Steam and every marketplace, and a
# throwaway data folder (its own DB and secrets), never data/portfolio. Its
# scheduler is not started here, like every other background job.
os.environ['TRACK2P_FAKE_STEAM'] = '1'
os.environ['TRACK2P_DATA'] = os.path.join(os.path.dirname(copy), 'portfolio-data')
if REAL:
    import shutil
    shutil.copytree(os.path.join(REAL, 'portfolio'), os.environ['TRACK2P_DATA'])
os.environ['CS2T_SPEED_DIR'] = os.path.dirname(copy)          # Request speed saves here, never data/
os.environ['CS2T_SECRETS_DIR'] = (os.environ.get('OFFLINE_SECRETS_DIR', '').strip()    # a test's own, made for it
                                 or os.path.join(os.path.dirname(copy), 'secrets'))   # never the real key store
import server  # noqa: E402

server.DB_PATH = copy
# Load the Portfolio app now and wire the shared data + limits exactly as the
# real start does (its scheduler is NOT started: no background work here).
if server.pf_bridge.load() is not None:
    server.wire_portfolio()
# csfloat_adapter keeps its OWN DB_PATH; without this it read and wrote the
# live database behind the copy's back.
import csfloat_adapter  # noqa: E402
csfloat_adapter.DB_PATH = copy
PORT = int(os.environ.get('OFFLINE_PORT', '5077'))


class OfflineHandler(server.Handler):
    """The app's own handler, plus one TEST-ONLY page.

    /__nocharts serves index.html with the Chart.js <script> tag removed, which
    is exactly what the page sees with no internet. Rewriting a live page with
    document.write is not a substitute: the old page's globals survive, the new
    script collides with them and never runs.
    """
    def do_GET(self):
        if self.path.split('?')[0] == '/__nocharts':
            import re
            # index.html is only the UI loader now; the page lives in /vendor/.
            html = open(os.path.join(ROOT, 'web', 'vendor', 'ui-new.html'), encoding='utf-8').read()
            html = re.sub(r'<script src="https://cdnjs\.cloudflare\.com/ajax/libs/Chart\.js[^"]*"></script>',
                          '<!-- Chart.js removed: simulating no internet -->', html)
            body = html.encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.split('?')[0] == '/__net':        # request-count audit: what would have gone out
            from collections import Counter
            return self.send_json({'ok': True, 'tried': len(NET_TRIED), 'by': dict(Counter(NET_TRIED).most_common())})
        return super().do_GET()


print(f'[OFFLINE] http://localhost:{PORT}  db copy: {copy}  network: blocked', flush=True)
print(f'[OFFLINE] http://localhost:{PORT}/__nocharts  = the page with no Chart.js', flush=True)
http.server.ThreadingHTTPServer(('127.0.0.1', PORT), OfflineHandler).serve_forever()
