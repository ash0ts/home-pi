"""Exercise only a simulated TorrServer. No sockets, feeds or peer traffic."""
from http.client import BadStatusLine
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import MagicMock, call, patch

APP = Path(__file__).resolve().parents[1] / 'modules/anime/app'
spec = importlib.util.spec_from_file_location('anime_queue_client', APP / 'queue_client.py')
queue = importlib.util.module_from_spec(spec)
spec.loader.exec_module(queue)

HASH = '0123456789abcdef' * 2 + '01234567'


def response(data, status=200):
    reply = MagicMock(status=status)
    reply.__enter__.return_value = reply
    reply.read.return_value = data if isinstance(data, bytes) else json.dumps(data).encode()
    return reply


class AnimeQueueTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(queue, 'HTTPConnection')
        self.connect = patcher.start()
        self.addCleanup(patcher.stop)
        self.conn = self.connect.return_value

    def requests(self):
        return [json.loads(item.kwargs['body']) for item in self.conn.request.call_args_list]

    def test_strict_v1_hash_required_before_any_request(self):
        for bad in (None, 1, HASH.encode(), '', HASH[1:], HASH + '0', HASH.upper(), 'z' * 40,
                    HASH + '\n', '０' * 40, 'magnet:?xt=urn:btih:' + HASH, HASH + '&tr=https://example.invalid'):
            with self.subTest(value=bad), self.assertRaises(queue.QueueError):
                queue.add(bad)
        self.connect.assert_not_called()

    def test_movie_add_preserves_an_existing_category_and_only_sends_the_hash(self):
        self.conn.getresponse.side_effect = [
            response([{'hash': HASH, 'category': 'tv'}]), response([]), response({'hash': HASH}),
        ]
        queue.add(HASH, category='movie')
        queue.add(HASH, category='movie')
        self.assertEqual(self.requests(), [
            {'action': 'list'}, {'action': 'list'},
            {'action': 'add', 'link': 'magnet:?xt=urn:btih:' + HASH, 'category': 'movie', 'save_to_db': True},
        ])

    def test_rejects_other_categories_before_any_request(self):
        for category in (None, [], 'series', 'movies', 'tv/', 'movie\n', 'other', 'music'):
            with self.subTest(category=category), self.assertRaises(queue.QueueError):
                queue.add(HASH, category=category)
        self.connect.assert_not_called()

    def test_only_local_queue_receives_bare_hash_magnet_and_persistence_request(self):
        listing = response([{'hash': 'b' * 40, 'title': 'unrelated'}])
        added = response({'hash': HASH, 'stat': 0})
        self.conn.getresponse.side_effect = [listing, added]
        self.assertIsNone(queue.add(HASH))
        self.assertEqual(self.connect.call_args_list, [call('127.0.0.1', 8090, timeout=4)] * 2)
        self.assertEqual(self.requests(), [
            {'action': 'list'},
            {'action': 'add', 'link': 'magnet:?xt=urn:btih:' + HASH, 'category': 'tv', 'save_to_db': True},
        ])
        for request in self.conn.request.call_args_list:
            self.assertEqual(request.args, ('POST', '/torrents'))
            self.assertEqual(request.kwargs['headers'], {'Content-Type': 'application/json'})
        for reply in (listing, added):
            reply.read.assert_called_once_with(queue._MAX_RESPONSE + 1)
        self.assertEqual(self.conn.close.call_count, 2)

    def test_manual_or_pending_duplicate_is_left_untouched(self):
        self.conn.getresponse.side_effect = [
            response([{'hash': HASH, 'category': 'other', 'title': 'manual', 'stat': 5}]),
            response([{'hash': HASH, 'category': 'tv', 'stat': 1}]),
        ]
        queue.add(HASH)
        queue.add(HASH)
        self.assertEqual(self.requests(), [{'action': 'list'}] * 2)

    def test_retry_after_lost_add_response_checks_queue_first(self):
        self.conn.getresponse.side_effect = [
            response([]), TimeoutError('private response'), response([{'hash': HASH}]),
        ]
        with self.assertRaises(queue.QueueError) as caught:
            queue.add(HASH)
        self.assertNotIn('private', str(caught.exception))
        queue.add(HASH)
        self.assertEqual([item['action'] for item in self.requests()], ['list', 'add', 'list'])

    def test_bad_list_fails_closed_without_redirects_or_private_details(self):
        for reply in (response({}, 302), response({'error': 'private'}, 500), BadStatusLine('private'),
                      response(b'\xff'), response(b'private'), response(b' ' * queue._MAX_RESPONSE + b'[]'),
                      response(None), response([None]), response([{}]), response([{'hash': 'private'}])):
            with self.subTest(reply=reply):
                self.conn.reset_mock()
                self.conn.getresponse.side_effect = [reply]
                with self.assertRaises(queue.QueueError) as caught:
                    queue.add(HASH)
                self.assertNotIn('private', str(caught.exception))
                self.assertEqual(self.requests(), [{'action': 'list'}])
                self.conn.close.assert_called_once()

    def test_rejects_unconfirmed_or_wrong_add(self):
        for reply in (response([]), response({'hash': 'b' * 40}), response({'error': HASH}, 400)):
            with self.subTest(reply=reply):
                self.conn.getresponse.side_effect = [response([]), reply]
                with self.assertRaises(queue.QueueError) as caught:
                    queue.add(HASH)
                self.assertNotIn(HASH, str(caught.exception))
