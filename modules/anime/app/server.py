"""Owner requests arrive over the private gateway socket."""
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import secrets
import shutil
import threading
import time
import sys

import chat
import ipc
import personal
import reader

from library import Library, Problem


ASSETS = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'),
          '/personal.js': ('personal.js', 'text/javascript'), '/personal.css': ('personal.css', 'text/css'),
          '/reader.js': ('reader.js', 'text/javascript'), '/reader.css': ('reader.css', 'text/css'),
          '/travel.js': ('travel.js', 'text/javascript'),
          '/chat.js': ('chat.js', 'text/javascript'),
          '/shelf.js': ('shelf.js', 'text/javascript'), '/app.css': ('app.css', 'text/css')}
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' blob:; "
          "base-uri 'none'; frame-ancestors 'none'; form-action 'none'; object-src 'none'")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _headers(self, status, length, mime, filename=None):
        self.send_response(status)
        self.send_header('Content-Security-Policy', POLICY)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Type', mime if filename or mime.startswith('image/') else mime + '; charset=utf-8')
        self.send_header('Content-Length', str(length))
        if filename:
            self.send_header('Content-Disposition', f'attachment; filename="{filename}"')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()

    def _reply(self, status, data, mime='application/json'):
        if not isinstance(data, bytes):
            data = json.dumps(data, separators=(',', ':')).encode()
        self._headers(status, len(data), mime)
        if self.command != 'HEAD':
            self.wfile.write(data)

    def _book(self):
        store = self.server.reader.books
        match = reader.FILE.fullmatch(self.path)
        try:
            if self.path == '/books':
                return self._reply(200, dict(store.list(), nonce=self.server.nonce))
            if not match:
                return self._reply(404, {})
            key, part = match.groups()
            if part == 'layout':
                return self._reply(200, {'dimensions': store.dimensions(key)})
            if part != 'download':
                data, mime = store.page(key, int(part))
                return self._reply(200, data, mime)
            archive, length = store.download(key)
        except Problem as exc:
            return self._reply(404, {'error': str(exc)})
        except OSError:
            return self._reply(503, {'error': 'Could not verify this book. Check Pi storage.'})
        with archive:
            self._headers(200, length, 'application/vnd.comicbook+zip', f'comic-{key[:8]}.cbz')
            if self.command != 'HEAD':
                shutil.copyfileobj(archive, self.wfile, 65536)

    def _state(self):
        self._reply(200, dict(self.server.library.snapshot(), nonce=self.server.nonce))

    def _personal(self, body=None):
        try:
            state = self.server.sections[self.path].request(body)
        except Problem as exc:
            return self._reply(409, {'error': str(exc)})
        except (ValueError, RecursionError):
            return self._reply(400, {'error': 'Check the form and try again.'})
        except OSError:
            return self._reply(503, {'error': 'Could not verify this list. Check Pi storage before retrying.'})
        self._reply(200, dict(state, nonce=self.server.nonce))

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if self.headers.get('Sec-Fetch-Site') in ('cross-site', 'same-site'):
            return self._reply(403, {})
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
        elif self.path == '/chat':
            self._reply(200, {'available': chat.available(), 'nonce': self.server.nonce})
        elif self.path in self.server.sections:
            self._personal()
        elif self.path == '/books' or self.path.startswith('/books/'):
            self._book()
        else:
            self._reply(404, {})

    def do_POST(self):
        upload = self.path == '/books/upload'
        if ((self.path not in ('/api', '/queue-check', '/books', '/chat') and not upload and self.path not in self.server.sections)
                or self.headers.get_content_type() != ('application/octet-stream' if upload else 'application/json')
                or self.headers.get('Sec-Fetch-Site', 'same-origin') != 'same-origin'
                or not secrets.compare_digest(self.headers.get('X-Home-Pi', '').encode(), self.server.nonce.encode())):
            return self._reply(403, {'error': 'Reopen the library to renew this session.'})
        try:
            lengths = self.headers.get_all('Content-Length', [])
            if len(lengths) != 1 or not lengths[0].isdecimal() or 'Transfer-Encoding' in self.headers:
                raise ValueError()
            length = int(lengths[0])
            if upload:
                return self._reply(200, self.server.reader.upload(self.rfile, length))
            if not 0 < length <= 8192:
                raise ValueError()
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError()
            if self.path in self.server.sections:
                return self._personal(body)
            payload = json.loads(body.decode(), object_pairs_hook=personal._unique)
            if not isinstance(payload, dict):
                raise ValueError()
            if self.path == '/queue-check':
                return self._reply(200, {'listed': self.server.library.in_queue(payload)})
            if self.path == '/books':
                return self._reply(200, self.server.reader.action(payload))
            if self.path == '/chat':
                return self._reply(200, self.server.chat.answer(payload))
            self.server.library.change(payload)
        except Problem as exc:
            return self._reply(409, {'error': str(exc)})
        except (ValueError, RecursionError):
            return self._reply(400, {'error': 'Check the form and try again.'})
        except OSError:
            if self.path.startswith('/books'):
                return self._reply(503, {'error': 'Check Pi storage and reopen Read before retrying.'})
            return self._reply(503, {'error': 'Could not save. Check Pi storage and Media queue before retrying.'})
        self._state()


class Server(ipc.PrivateServer):
    # A cold page requests nine assets together. Queue that burst at the
    # gateway socket without raising the 12-handler limit in PrivateServer.
    request_queue_size = 12

    def __init__(self, library, path=ipc.WEB):
        super().__init__(path, Handler)
        self.started = time.monotonic()
        self.library = library
        self.sections = {'/personal/' + name: personal.Section(library.path.parent, name)
                         for name in ('read', 'home')}
        self.reader = reader.Reader(library.path.parent, self.sections['/personal/read'])
        self.chat = chat.Chat()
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
