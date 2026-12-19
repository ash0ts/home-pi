"""Owner requests arrive over the private gateway socket."""
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import secrets
import threading
import time
import sys

import ipc

from library import Library, Problem


ASSETS = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'),
          '/shelf.js': ('shelf.js', 'text/javascript'), '/app.css': ('app.css', 'text/css')}
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
          "base-uri 'none'; frame-ancestors 'none'; form-action 'none'; object-src 'none'")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _reply(self, status, data, mime='application/json'):
        if not isinstance(data, bytes):
            data = json.dumps(data, separators=(',', ':')).encode()
        self.send_response(status)
        self.send_header('Content-Security-Policy', POLICY)
        self.send_header('Content-Type', mime + '; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(data)

    def _state(self):
        self._reply(200, dict(self.server.library.snapshot(), nonce=self.server.nonce))

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if self.path in ASSETS:
            name, mime = ASSETS[self.path]
            self._reply(200, Path(__file__).with_name(name).read_bytes(), mime)
        elif self.path == '/health':
            state = self.server.library.status()
            starting = state['last_poll'] is None and time.monotonic() - self.server.started < 210
            healthy = self.server.worker.is_alive() and (starting or state['healthy'])
            self._reply(200 if healthy else 503, {'protocol': 2})
        elif self.path == '/status':
            self._reply(200, self.server.library.status())
        elif self.path.startswith('/summary/'):
            summary = self.server.library.summary(self.path.removeprefix('/summary/'))
            self._reply(200 if summary is not None else 404, summary or {})
        elif self.path == '/api':
            self._state()
        else:
            self._reply(404, {})

    def do_POST(self):
        if (self.path != '/api' or self.headers.get_content_type() != 'application/json'
                or self.headers.get('Sec-Fetch-Site', 'same-origin') != 'same-origin'
                or not secrets.compare_digest(self.headers.get('X-Home-Pi', '').encode(), self.server.nonce.encode())):
            return self._reply(403, {'error': 'Reopen the library to renew this session.'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 8192 or 'Transfer-Encoding' in self.headers:
                raise ValueError()
            payload = json.loads(self.rfile.read(length).decode())
            if not isinstance(payload, dict):
                raise ValueError()
            self.server.library.change(payload)
        except Problem as exc:
            return self._reply(409, {'error': str(exc)})
        except (ValueError, RecursionError):
            return self._reply(400, {'error': 'Check the form and try again.'})
        except OSError:
            return self._reply(503, {'error': 'Could not save. Check Pi storage and Media queue before retrying.'})
        self._state()


class Server(ipc.PrivateServer):
    def __init__(self, library, path=ipc.WEB):
        super().__init__(path, Handler)
        self.started = time.monotonic()
        self.library = library
        self.nonce = secrets.token_urlsafe()
        self.worker = threading.Thread(target=library.work, daemon=True)


def probe(path):
    connection = HTTPConnection('localhost', timeout=3)
    try:
        connection.sock = ipc.connect(ipc.WEB, 3)
        connection.request('GET', path)
        response = connection.getresponse()
        if response.status != 200:
            return False
        body = json.loads(response.read(2048))
        if path == '/health':
            return body == {'protocol': 2}
        return all(not state['active'] or
                   (state['checked'] and not state['failed'] and
                    0 <= body['now'] - state['checked'] <= 2 * Library.intervals[name])
                   for name, state in body['sources'].items())
    finally:
        connection.close()


if __name__ == '__main__':
    os.umask(0o077)
    if sys.argv[1:] in (['--health'], ['--sources']):
        sys.exit(0 if probe('/health' if sys.argv[1] == '--health' else '/status') else 1)
    with Server(Library(Path('/data/owner.json'))) as server:
        server.worker.start()
        server.serve_forever()
