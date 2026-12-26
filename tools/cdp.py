"""A small Chrome DevTools Protocol client (stdlib only) for the browser checks.

Starts headless Chromium with a throwaway profile, opens one page, and lets a
check evaluate JS, size the screen like a phone, take screenshots and collect
script errors. The Pi has Chromium but no node, so the JS checks run here.

The browser is told to send everything except this computer through a proxy
that does not exist (127.0.0.1:9), so a check never reaches the internet; the
DevTools connection itself ignores HTTP_PROXY (the test suite sets it).
"""
import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request

_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))
START_S = float(os.environ.get('CDP_START_S', '120'))


def available():
    return shutil.which('chromium') or shutil.which('chromium-browser')


class Page:
    def __init__(self, width=1400, height=900):
        self.prof = tempfile.mkdtemp(prefix='cdp-prof-')
        self.proc = subprocess.Popen(
            [available(), '--headless=new', '--remote-debugging-port=0', '--no-first-run',
             '--password-store=basic', f'--user-data-dir={self.prof}', '--disable-gpu',
             f'--window-size={width},{height}', '--proxy-server=http://127.0.0.1:9',
             '--proxy-bypass-list=127.0.0.1;localhost', 'about:blank'],
            stdout=subprocess.DEVNULL, stderr=open(os.path.join(self.prof, 'stderr.log'), 'wb'))
        # 20 Nov 2026: on time, not tries. 30 s was too short on a busy Pi (swap full, the
        # offline copy loading): "chromium did not start" failed a walk that was otherwise fine.
        ws, t0 = None, time.monotonic()
        while time.monotonic() - t0 < START_S and self.proc.poll() is None:
            try:
                with open(os.path.join(self.prof, 'DevToolsActivePort')) as f:
                    port = int(f.readline())
                tabs = json.load(_DIRECT.open(f'http://127.0.0.1:{port}/json', timeout=1))
                ws = next(t['webSocketDebuggerUrl'] for t in tabs if t.get('type') == 'page')
                break
            except Exception:
                time.sleep(0.2)
        if ws is None:
            try:
                err = open(os.path.join(self.prof, 'stderr.log'), errors='replace').read()[-600:]
            except OSError:
                err = ''
            why = (f'exited {self.proc.returncode}' if self.proc.poll() is not None
                   else f'no answer in {time.monotonic() - t0:.0f} s')
            self.close()
            raise RuntimeError(f'chromium did not start ({why})' + (f': {err.strip()}' if err.strip() else ''))
        self._connect(ws)
        self.n = 0
        self.events = []
        self.send('Runtime.enable')
        self.send('Log.enable')
        self.send('Page.enable')

    # ── websocket ──
    def _connect(self, url):
        hostport, path = url.split('://', 1)[1].split('/', 1)
        host, port = hostport.split(':')
        self.sock = socket.create_connection((host, int(port)))
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f'GET /{path} HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\n'
                           f'Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n'
                           'Sec-WebSocket-Version: 13\r\n\r\n').encode())
        buf = b''
        while b'\r\n\r\n' not in buf:
            buf += self.sock.recv(4096)
        self._buf = buf.split(b'\r\n\r\n', 1)[1]

    def _send_frame(self, data):
        payload = data.encode()
        hdr = bytearray([0x81])
        n = len(payload)
        if n < 126:
            hdr.append(0x80 | n)
        elif n < 65536:
            hdr.append(0x80 | 126)
            hdr += struct.pack('>H', n)
        else:
            hdr.append(0x80 | 127)
            hdr += struct.pack('>Q', n)
        mask = os.urandom(4)
        hdr += mask
        self.sock.sendall(bytes(hdr) + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def _read(self, n):
        while len(self._buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError('closed')
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def _recv_frame(self):
        msg = b''
        while True:
            b1, b2 = self._read(2)
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack('>H', self._read(2))[0]
            elif n == 127:
                n = struct.unpack('>Q', self._read(8))[0]
            msg += self._read(n)
            if b1 & 0x80:
                return json.loads(msg.decode('utf-8', 'replace'))

    # ── protocol ──
    def send(self, method, params=None, timeout=60):
        self.n += 1
        mid = self.n
        self._send_frame(json.dumps({'id': mid, 'method': method, 'params': params or {}}))
        self.sock.settimeout(timeout)
        while True:
            m = self._recv_frame()
            if m.get('id') == mid:
                return m.get('result', m.get('error'))
            self._event(m)

    def _event(self, m):
        meth = m.get('method')
        p = m.get('params') or {}
        if meth == 'Runtime.exceptionThrown':
            d = p['exceptionDetails']
            ex = d.get('exception') or {}
            self.events.append(('exception', (ex.get('description') or d.get('text') or '')[:400],
                                d.get('url', '') + ':' + str(d.get('lineNumber'))))
        elif meth == 'Runtime.consoleAPICalled' and p.get('type') in ('error', 'assert'):
            args = ' '.join(str(a.get('value', a.get('description', ''))) for a in p.get('args', []))
            self.events.append(('console.' + p['type'], args[:400], ''))
        elif meth == 'Log.entryAdded':
            e = p['entry']
            if e.get('level') == 'error':
                self.events.append(('log', e.get('text', '')[:400], e.get('url', '')))

    def pump(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            self.sock.settimeout(max(0.05, end - time.time()))
            try:
                self._event(self._recv_frame())
            except (socket.timeout, TimeoutError):
                break

    def eval(self, expr, timeout=60):
        r = self.send('Runtime.evaluate', {'expression': expr, 'returnByValue': True, 'awaitPromise': True}, timeout)
        if (r or {}).get('exceptionDetails'):
            d = r['exceptionDetails']
            return {'__error__': (d.get('exception') or {}).get('description') or d.get('text')}
        return ((r or {}).get('result') or {}).get('value')

    def goto(self, url, settle=4):
        self.send('Page.navigate', {'url': url})
        self.pump(settle)

    def size(self, width, height, scale=1, mobile=False):
        self.send('Emulation.setDeviceMetricsOverride',
                  {'width': width, 'height': height, 'deviceScaleFactor': scale, 'mobile': mobile})
        if mobile:
            self.send('Emulation.setTouchEmulationEnabled', {'enabled': True, 'maxTouchPoints': 5})

    def screenshot(self, path):
        r = self.send('Page.captureScreenshot', {'format': 'png'})
        with open(path, 'wb') as f:
            f.write(base64.b64decode(r['data']))

    def close(self):
        try:
            if getattr(self, 'sock', None):
                self.send('Browser.close', timeout=5)
        except Exception:
            pass
        try:
            self.proc.wait(5)
        except Exception:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except Exception:
                self.proc.kill()
        shutil.rmtree(self.prof, True)          # /tmp is RAM on the Pi
