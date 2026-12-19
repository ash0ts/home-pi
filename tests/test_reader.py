"""Owner reader wire contract on a temporary Unix socket. All chapter replies are synthetic."""
from http.client import HTTPResponse
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_anime_server import APP, AnimeServerFixture, server
from test_books import JPEG, cbz, png
from test_chapters import SERIES, VIEWER


TITLE = 'Private fixture 雪'
ARCHIVE = cbz(('p10.jpg', JPEG), ('p2.png', png(2, 12)))
ROWS = [dict(number=7, title='Part 7', url=VIEWER + '7')]


def upload(header=None, content=ARCHIVE):
    if header is None:
        header = dict(title=TITLE, mode='scroll')
    if not isinstance(header, bytes):
        header = json.dumps(header, ensure_ascii=False).encode()
    return header.ljust(server.reader.PREFIX, b' ') + content


class ReaderTests(AnimeServerFixture):
    def setUp(self):
        super().setUp()
        self.headers = {'Content-Type': 'application/json', 'X-Home-Pi': self.http.nonce,
                        'Sec-Fetch-Site': 'same-origin'}
        self.binary = {**self.headers, 'Content-Type': 'application/octet-stream'}
        disk = patch.object(server.reader.books.shutil, 'disk_usage',
                            return_value=SimpleNamespace(total=100 << 30, free=50 << 30))
        disk.start()
        self.addCleanup(disk.stop)
        rpc = patch.object(server.reader.bridge_client, '_call', return_value=ROWS)
        self.rpc = rpc.start()
        self.addCleanup(rpc.stop)

    def fetch(self, path, expected, mime, attachment=None):
        for method in ('GET', 'HEAD'):
            with server.ipc.connect(self.socket, 2) as conn:
                conn.sendall(f'{method} {path} HTTP/1.0\r\nSec-Fetch-Site: same-origin\r\n\r\n'.encode())
                with HTTPResponse(conn) as response:
                    response.begin()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.getheader('Content-Length'), str(len(expected)))
                    self.assertEqual(response.getheader('Content-Type'), mime)
                    self.assertEqual(response.getheader('Content-Disposition'), attachment)
                    self.assertEqual(response.getheader('Cache-Control'), 'no-store')
                    self.assertEqual(response.getheader('X-Content-Type-Options'), 'nosniff')
                    self.assertIn("frame-ancestors 'none'", response.getheader('Content-Security-Policy'))
                    self.assertEqual(response.fp.read(), expected if method == 'GET' else b'')

    def test_private_book_layout_pages_original_progress_and_explicit_removal(self):
        self.assertEqual(self.request('/books'), (200, dict(books=[], nonce=self.http.nonce)))
        self.assertFalse(self.http.reader.books.root.exists())
        code, book = self.request('/books/upload', upload(), self.binary)
        self.assertEqual(code, 200)
        self.assertEqual((book['title'], book['pages'], book['mode']), (TITLE, 2, 'scroll'))
        self.assertEqual(self.request('/books')[1], dict(books=[book], nonce=self.http.nonce))
        key = book['id']
        base = '/books/' + key + '/'
        self.assertEqual(self.request(base + 'layout'), (200, {'dimensions': [[2, 12], [4, 6]]}))
        self.fetch(base + '1', png(2, 12), 'image/png')
        self.fetch(base + '2', JPEG, 'image/jpeg')
        self.fetch(base + 'download', ARCHIVE, 'application/vnd.comicbook+zip',
                   f'attachment; filename="comic-{key[:8]}.cbz"')
        save = dict(action='progress', id=key, revision=book['revision'], page=2, mode='rtl', offset=1520)
        code, changed = self.request('/books', save, self.headers)
        self.assertEqual(code, 200)
        self.assertEqual(changed, dict(book, page=2, mode='rtl', offset=1520, revision=changed['revision']))
        self.assertNotEqual(book['revision'], changed['revision'])
        self.assertEqual(self.request('/books', save, self.headers)[0], 409)
        remove = dict(action='remove', id=key, revision=book['revision'])
        self.assertEqual(self.request('/books', remove, self.headers)[0], 409)
        self.assertEqual(self.request('/books')[1]['books'], [changed])
        for route in ('/health', '/status', '/api', '/personal/read', '/personal/home'):
            response = str(self.request(route))
            for private in (TITLE, key, changed['revision']):
                self.assertNotIn(private, response)
        state = self.http.reader.books.root / key / 'state.json'
        self.assertNotIn(self.http.nonce, state.read_text())
        remove.update(revision=changed['revision'])
        self.assertEqual(self.request('/books', remove, self.headers), (200, {'removed': True}))
        for endpoint in ('layout', '1', 'download'):
            self.assertEqual(self.request(base + endpoint)[0], 404)
        self.assertEqual(self.request('/books')[1]['books'], [])
        self.assertFalse(self.app.path.exists())
        self.rpc.assert_not_called()
        self.add.assert_not_called()
        self.listed.assert_not_called()

    def test_owner_nonce_same_origin_exact_routes_and_upload_framing(self):
        for path, body, headers in (('/books', {}, self.headers), ('/books/upload', upload(), self.binary)):
            for override in ({'Sec-Fetch-Site': 'same-site'}, {'Sec-Fetch-Site': 'cross-site'},
                             {'X-Home-Pi': ''}, {'X-Home-Pi': 'wrong'}, {'Content-Type': 'text/plain'}):
                self.assertEqual(self.request(path, body, {**headers, **override})[0], 403)
            for field, value in (('content-length', '1'), ('Transfer-Encoding', 'chunked'),
                                 ('Content-Length', '-1'), ('Content-Length', 'xyz')):
                self.assertEqual(self.request(path, body, {**headers, field: value})[0], 400)
            self.assertEqual(self.request(path + '?q=fixture', body, headers)[0], 403)
        for site in ('cross-site', 'same-site'):
            for path in ('/books', '/books/' + 'a' * 32 + '/download'):
                self.assertEqual(self.request(path, headers={'Sec-Fetch-Site': site})[0], 403)
        for path in ('/books/', '/books/upload', '/books/../owner.json', '/books?foo', '/books/abc/1',
                     '/books/' + 'a' * 32 + '/01', '/books/' + 'a' * 32 + '/state.json'):
            self.assertEqual(self.request(path)[0], 404)
        cap = server.reader.PREFIX + server.reader.books.MAX_UPLOAD
        for value in (0, server.reader.PREFIX, cap + 1):
            headers = {**self.binary, 'Content-Length': str(value)}
            self.assertEqual(self.request('/books/upload', b'', headers)[0], 409)
        with self.http.reader._upload:
            self.assertEqual(self.request('/books/upload', upload(), self.binary)[0], 409)
        self.assertFalse(self.http.reader.books.root.exists())
        self.rpc.assert_not_called()

    def test_malformed_or_ambiguous_claims_never_publish_a_book(self):
        for meta in (b'\xff', b'{', [], {}, {'mode': 'ltr', 'title': TITLE, 'path': '/private'},
                     b'{"mode":"rtl","title":"one","title":"two"}'):
            self.assertEqual(self.request('/books/upload', upload(meta), self.binary)[0], 400)
        for bad in (upload(dict(title='', mode='rtl')), upload(dict(title=TITLE, mode='sideways')),
                    upload(content=b'private details')):
            code, response = self.request('/books/upload', bad, self.binary)
            self.assertEqual(code, 409)
            self.assertNotIn('private details', str(response))
        self.assertEqual(self.request('/books', b'', {**self.headers, 'Content-Length': '8193'})[0], 400)
        for body in ([], {}, b'{', dict(action='remove', id='0', revision='a', extra=True),
                     b'{"action":"progress","action":"remove","id":"x","revision":"y"}'):
            self.assertEqual(self.request('/books', body, self.headers)[0], 400)
        self.assertEqual(self.request('/books')[1]['books'], [])
        self.rpc.assert_not_called()

    def test_storage_errors_are_private_and_previous_progress_survives(self):
        _, book = self.request('/books/upload', upload(), self.binary)
        base = '/books/' + book['id'] + '/'
        save = dict(action='progress', id=book['id'], revision=book['revision'], page=2, mode='ltr', offset=15)
        with patch.object(server.reader.books, '_commit', side_effect=OSError('private detail')):
            code, reply = self.request('/books', save, self.headers)
            self.assertEqual(code, 503)
            self.assertNotIn('private detail', str(reply))
        self.assertEqual(self.request('/books')[1]['books'], [book])
        with patch.object(self.http.reader.books, '_read', side_effect=OSError('private detail')):
            for path in ('/books', base + 'layout', base + '1', base + 'download'):
                code, reply = self.request(path)
                self.assertEqual(code, 503)
                self.assertNotIn('private detail', str(reply))
            self.assertEqual(self.request('/health')[0], 200)
        self.rpc.assert_not_called()

    def save_series(self, kind='manhwa', url=SERIES):
        current = self.request('/personal/read')[1]
        item = dict(kind=kind, url=url, title=TITLE, notes='private note')
        save = dict(action='save', item=item, revision=current['revision'])
        code, saved = self.request('/personal/read', save, self.headers)
        self.assertEqual(code, 200)
        return dict(action='chapters', id=saved['items'][0]['id'], revision=saved['revision'])

    def test_only_explicit_current_saved_manga_or_manhwa_series_can_request_chapters(self):
        for body in (self.save_series('article'), self.save_series(url='https://example.org/series')):
            self.assertEqual(self.request('/books', body, self.headers)[0], 409)
        action = self.save_series('manga', SERIES.replace('www.', 'm.'))
        for extra in ('url', 'token', 'title', 'notes'):
            self.assertEqual(self.request('/books', {**action, extra: SERIES}, self.headers)[0], 400)
        self.assertEqual(self.request('/books', dict(action, id='0' * 24), self.headers)[0], 409)
        self.assertEqual(self.request('/books', dict(action, revision='stale'), self.headers)[0], 409)
        with self.http.reader._lookup:
            self.assertEqual(self.request('/books', action, self.headers)[0], 409)
        self.rpc.assert_not_called()
        self.assertEqual(self.request('/books', action, self.headers)[1]['episodes'], ROWS)
        self.rpc.assert_called_once_with('chapters', url=SERIES)
        self.save_series()
        self.assertEqual(self.request('/books', action, self.headers)[0], 409)
        self.rpc.assert_called_once()
        self.add.assert_not_called()

    def test_chapter_cache_limits_repeat_taps_and_rejects_unsafe_bridge_replies(self):
        action = self.save_series()
        clock = Mock()
        clock.time.return_value = 1800000000
        expected = (200, dict(episodes=ROWS, checked=1800000000))
        with patch.object(server.reader, 'time', clock):
            for instant in (100, 699):
                clock.monotonic.return_value = instant
                self.assertEqual(self.request('/books', action, self.headers), expected)
            self.rpc.assert_called_once_with('chapters', url=SERIES)
            self.rpc.return_value = [dict(ROWS[0], url='https://private.invalid/')]
            for instant in (700, 759):
                clock.monotonic.return_value = instant
                code, response = self.request('/books', action, self.headers)
                self.assertEqual(code, 409)
                self.assertNotIn('private', str(response))
            self.assertEqual(self.rpc.call_count, 2)
            self.rpc.return_value = ROWS
            clock.monotonic.return_value = 760
            self.assertEqual(self.request('/books', action, self.headers), expected)
            self.assertEqual(self.rpc.call_count, 3)
        self.assertNotIn('Part 7', str(self.request('/personal/read')))

    def test_gateway_keeps_reader_owner_only_and_only_streams_the_upload_route(self):
        config = (APP / 'nginx.conf').read_text()
        shared, routes = config.split('location = /health {')
        health, routes = routes.split('location = /books/upload {')
        ingest, default = routes.split('location / {')
        self.assertIn('auth_basic "Media owner";', shared)
        self.assertIn('auth_basic_user_file /run/secrets/media_owner_auth;', shared)
        self.assertIn('auth_basic off;', health)
        self.assertEqual(config.count('auth_basic off;'), 1)
        self.assertIn('proxy_pass_request_headers off;', shared)
        self.assertIn('proxy_set_header X-Home-Pi $http_x_home_pi;', shared)
        self.assertIn('proxy_set_header Sec-Fetch-Site $http_sec_fetch_site;', shared)
        self.assertIn('client_max_body_size 8k;', shared)
        self.assertEqual(config.count('client_max_body_size '), 2)
        cap = server.reader.PREFIX + server.reader.books.MAX_UPLOAD
        self.assertIn(f'client_max_body_size {cap};', ingest)
        self.assertIn('proxy_request_buffering off;', ingest)
        self.assertIn('limit_except POST { deny all; }', ingest)
        self.assertIn('proxy_pass http://owner/books/upload;', ingest)
        for route in (ingest, default):
            self.assertNotIn('auth_basic', route)
            self.assertIn('^(cross-site|same-site)$', route)
