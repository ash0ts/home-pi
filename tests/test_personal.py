"""Owner-only lists over the real private socket. All media sources and queue calls are fake."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from unittest.mock import patch

from test_anime_server import AnimeServerFixture, server


READ, HOME = '/personal/read', '/personal/home'
BOOK = {'title': '雪の街\u3000春', 'kind': 'manhwa', 'place': 'Ch 11.5',
        'url': 'https://www.webtoons.com/en/fixture/list?title_no=17', 'notes': 'First\nSecond\u00a0line'}
TASK = {'title': 'Check receipt', 'kind': 'record', 'due': '2028-02-29'}


class PersonalTests(AnimeServerFixture):
    def setUp(self):
        super().setUp()
        self.headers = {'Content-Type': 'application/json', 'X-Home-Pi': self.http.nonce,
                        'Sec-Fetch-Site': 'same-origin'}

    def post(self, path, current, item, status=200):
        edit = dict(action='save', item=item, revision=current['revision'])
        code, response = self.request(path, edit, self.headers)
        self.assertEqual(code, status)
        return response

    def test_places_are_independent_of_home_and_watch_and_never_fetch_links(self):
        before = self.request('/api')
        reading, home = self.request(READ)[1], self.request(HOME)[1]
        self.assertEqual(reading['items'], [])
        self.assertEqual(reading['nonce'], self.http.nonce)
        self.assertFalse(self.http.sections[READ].path.exists())
        with patch('socket.getaddrinfo', side_effect=AssertionError), \
                patch.object(self.app, 'snapshot', side_effect=AssertionError), \
                patch.object(self.app, 'change', side_effect=AssertionError):
            reading = self.post(READ, reading, BOOK)
            home = self.post(HOME, home, TASK)
            reading = self.post(READ, reading, dict(BOOK, kind='manga', place='Vol 2'))
        manga, manhwa = reading['items']
        self.assertNotEqual(manga['id'], manhwa['id'])
        self.assertEqual(manhwa, dict(BOOK, id=manhwa['id'], done=False, due=''))
        reading = self.post(READ, reading, dict(manhwa, place='Ch 12', done=True))
        self.assertEqual(reading['items'], [dict(manhwa, place='Ch 12', done=True), manga])
        self.assertEqual(self.request(HOME)[1], home)
        self.assertEqual(self.request('/api'), before)
        self.assertFalse(self.app.path.exists())
        self.add.assert_not_called()
        self.listed.assert_not_called()

        # Persisted data survives a new server instance without persisting the session.
        path = self.http.sections[READ].path
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(self.http.nonce, path.read_text())
        self.http.sections[READ] = server.personal.Section(path.parent, 'read')
        self.assertEqual(self.request(READ)[1], reading)
        delete = dict(action='remove', id=manga['id'], revision=reading['revision'])
        self.assertEqual(self.request(READ, delete, self.headers)[1]['items'], [reading['items'][0]])
        self.assertEqual(self.request(READ, delete, self.headers)[0], 409)

    def test_same_revision_allows_only_one_concurrent_edit(self):
        revision = self.request(HOME)[1]['revision']
        saves = [dict(action='save', item=dict(TASK, title=title), revision=revision)
                 for title in ('One', 'Two')]
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda row: self.request(HOME, row, self.headers), saves))
        self.assertEqual(sorted(code for code, _ in responses), [200, 409])
        current = self.request(HOME)[1]
        self.assertEqual(current, next(r for code, r in responses if code == 200))
        self.assertEqual(len(current['items']), 1)
        self.post(HOME, current, dict(TASK, id='0' * 24), 409)
        self.assertEqual(self.request(HOME)[1], current)

    def test_exact_routes_and_same_owner_write_boundary(self):
        for path in ('/personal', READ + '/', HOME + '?q=foo', '/personal/owner.json', '/personal/../api'):
            self.assertEqual(self.request(path)[0], 404)
            self.assertEqual(self.request(path, {}, self.headers)[0], 403)
        for path, item in ((READ, BOOK), (HOME, TASK)):
            current = self.request(path)[1]
            save = dict(action='save', item=item, revision=current['revision'])
            for wrong in ({'Sec-Fetch-Site': 'cross-site'}, {'Sec-Fetch-Site': 'same-site'},
                          {'Content-Type': 'text/plain'}, {'X-Home-Pi': ''}, {'X-Home-Pi': 'wrong'}):
                self.assertEqual(self.request(path, save, {**self.headers, **wrong})[0], 403)
            self.assertEqual(self.request(path, b'', {**self.headers, 'Content-Length': '8193'})[0], 400)
            duplicate = b'{"action":"remove",' + json.dumps(save).encode()[1:]
            for bad in (duplicate, b'\xff', [], {}, dict(action='remove', id=None, revision=current['revision']),
                        dict(save, action='queue'), dict(save, token='extra'), dict(save, item=None)):
                self.assertEqual(self.request(path, bad, self.headers)[0], 400)
            self.assertEqual(self.request(path)[1], current)
        self.add.assert_not_called()

    def test_limits_types_dates_and_link_safety(self):
        start = self.request(READ)[1]
        for wrong in ({'id': None}, {'title': '   '}, {'title': 'x' * 141}, {'notes': 'x' * 1601},
                      {'title': 'bad\nname'}, {'place': 'p' * 81}, {'place': '\u202e'}, {'notes': '\x00'},
                      {'kind': 'task'}, {'kind': []}, {'done': 1}, {'done': 'yes'}, {'token': 'abc'},
                      {'url': 'x' * 513}, {'due': '2027-01-01'}, {'notes': '\ud800'}):
            with self.subTest(field=list(wrong)):
                self.post(READ, start, {**BOOK, **wrong}, 400)
        for url in ('javascript:alert(1)', 'http://example.com', 'file:///private', '//example.com',
                    'https://user:private@example.com/', 'https://example.com:8443/admin',
                    'https://site.local/', 'https://pi.tail.ts.net/', 'https://127.0.0.1/',
                    'https://[::1]/', 'https://example.com/../private', 'https://example.com/%0a',
                    'https://example.com/%2fprivate', 'https://example.com\\@elsewhere.org/',
                    'https://example.com/a?q=private', 'https://example.com/#private',
                    'https://example.com/token/private', BOOK['url'] + '&access_token=private'):
            response = self.post(READ, start, dict(BOOK, url=url), 409)
            self.assertNotIn('private', response['error'])
        self.assertEqual(self.request(READ)[1], start)
        for kind, url in [('article', 'https://doi.org/10.1234/paper.15'), ('paper', 'https://arxiv.org/abs/2401.12345'),
                          ('talk', 'https://www.youtube.com/watch?v=Abcde-123_4'),
                          ('manhwa', BOOK['url'] + '&episode_no=1')]:
            start = self.post(READ, start, dict(BOOK, kind=kind, url=url))
        home = self.request(HOME)[1]
        for wrong in ({'kind': 'manga'}, {'place': '2'}, {'url': BOOK['url']}, {'due': '2027-02-29'},
                      {'due': '20280101'}, {'due': '2027-W01-1'}, {'due': None}):
            self.post(HOME, home, {**TASK, **wrong}, 400)
        for kind in ('task', 'shopping', 'routine'):
            home = self.post(HOME, home, {'title': 'Check', 'kind': kind})
            saved = home['items'][0]
            self.assertFalse(saved['done'])
            self.assertFalse(any(saved[field] for field in ('due', 'notes', 'place', 'url')))
        home = self.post(HOME, home, TASK)
        with patch.object(server.personal, 'LIMIT', len(home['items'])):
            self.post(HOME, home, TASK, 409)
            self.post(HOME, home, dict(home['items'][0], done=True))

    def test_malformed_or_untrusted_state_is_never_overwritten_or_in_other_responses(self):
        reading = self.post(READ, self.request(READ)[1], BOOK)
        path = self.http.sections[READ].path
        valid = json.loads(path.read_text())

        def refused():
            self.assertEqual(self.request(READ)[0], 503)
            self.post(READ, reading, BOOK, 503)

        for path_name in ('/api', '/status', '/health'):
            with patch.object(self.http.sections[READ], 'request', side_effect=AssertionError):
                self.assertNotIn(BOOK['title'], str(self.request(path_name)))
        item = reading['items'][0]
        for corrupt in (dict(valid, items=[item, item]), dict(valid, version=2),
                        dict(valid, items=[dict(item, url='javascript:alert(1)')]),
                        dict(valid, items=[dict(item, done=0)]), dict(valid, revision=None), []):
            raw = json.dumps(corrupt)
            path.write_text(raw)
            refused()
            self.assertEqual(path.read_text(), raw)
        path.write_text(json.dumps(valid))
        path.chmod(0o644)
        refused()
        path.chmod(0o600)
        with patch.object(server.personal, 'MAX_BYTES', 40):
            refused()
        original = path.rename(path.with_suffix('.prior'))
        os.link(original, path)
        refused()
        path.unlink()
        path.symlink_to(original)
        refused()
        self.assertTrue(path.is_symlink())
        self.assertEqual(json.loads(original.read_text()), valid)
        self.post(HOME, self.request(HOME)[1], TASK)
        self.assertEqual(self.request('/health')[0], 200)

    def test_failed_atomic_write_keeps_previous_revision(self):
        home = self.post(HOME, self.request(HOME)[1], TASK)
        path = self.http.sections[HOME].path
        before = path.read_bytes()
        with patch('os.replace', side_effect=OSError('private detail')):
            result = self.post(HOME, home, dict(TASK, title='New'), 503)
        self.assertNotIn('private detail', str(result))
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.request(HOME)[1], home)
